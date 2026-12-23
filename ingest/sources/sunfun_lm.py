"""Sun & Fun (Blue Style) last-minute packages, from the GraphQL search behind https://www.sunfun.pl.

Discovered 2026-12-23. One cheapest offer per hotel, 10 per page (the size cannot be changed). ``dateTo``
is the latest return. A window without flights answers with the error "Search failed".
``todayYouWillSave`` is measured from a list price, not from a past one, so it is not used.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlencode

from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import ParseError
from ingest.sources._common import check_bundle, req
from ingest.sources._packages import (
    SHAPE_ERRORS,
    Details,
    PackageOffer,
    as_price,
    cheapest,
    crawl_days,
    offer_key,
    offer_url,
)

SOURCE = "sunfun_lm"
VERSION = 1
SITE = "https://www.sunfun.pl"
ADULTS = 2
NO_FLIGHTS = "Search failed"  # a real failure looks the same; parse() fails when every day is empty

_QUERY = """query SearchResults($request: SearchV3RequestInput!) { searchV3(request: $request) {
 error
 pagination { pageCount }
 hotels {
  idHotel name url countryName destinationName
  rooms { variants { isSelected pricePerRoom board { key value } room { key } } }
  defaultSearchTerm { airlineName arrCity currency days departureName depCity flightDate nights }
 } } }"""


def search_body(day: date, nights: int, page: int) -> dict[str, Any]:
    return {"operationName": "SearchResults", "query": _QUERY, "variables": {"request": {
        "depCity": [], "arrCity": [], "dateFrom": f"{day}T00:00:00.000Z",
        "dateTo": f"{day + timedelta(days=nights)}T00:00:00.000Z",
        "rooms": [{"adults": ADULTS, "children": []}], "durations": [], "specification": {},
        "page": page, "searchId": None, "periodSearch": False}}}


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    def fetch_day(day: date) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page = 1
        while True:
            answer = client.fetch(source, search_body(day, int(source.payload["nights"]), page),
                                  params=[("lang", "pl")]).json()
            if "errors" in answer:
                raise ParseError(f"GraphQL: {str(answer['errors'])[:300]}")
            found = answer["data"]["searchV3"]
            if found["error"] == NO_FLIGHTS and page == 1:
                return rows
            if found["error"]:
                raise ParseError(f"page {page}: {found['error']}")
            rows += found["hotels"]
            if page >= found["pagination"]["pageCount"]:
                return rows
            page += 1

    return crawl_days(SOURCE, VERSION, ADULTS, source, today, fetch_day)


def _variant(row: dict[str, Any]) -> dict[str, Any]:
    return next(v for v in row["rooms"][0]["variants"] if v["isSelected"])


def _offers(days: dict[str, Any]) -> Iterator[PackageOffer]:
    for day, rows in days.items():
        for i, row in enumerate(rows):
            path = f"{day}[{i}]"
            try:
                term, variant = row["defaultSearchTerm"], _variant(row)
                # A shorter stay can also start later in the window: its own date counts.
                departure = date.fromisoformat(term["flightDate"])
                key = offer_key("sunfun", row["idHotel"], departure, term["days"], term["departureName"],
                                f"{variant['room']['key']}.{variant['board']['key']}")
                total, currency = variant["pricePerRoom"], term["currency"]
            except SHAPE_ERRORS as e:
                raise ParseError(f"{path}: unexpected shape: {e!r}") from e
            if currency != "PLN":
                raise ParseError(f"{path}: price in {currency}")
            yield PackageOffer(key, departure, as_price(total, path) / ADULTS, row)


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    days = req(bundle, "days", "$")
    return cheapest(days, _offers(days))


def _details(row: dict[str, Any]) -> Details:
    term = row["defaultSearchTerm"]
    query = urlencode({"date": term["flightDate"], "duration": term["nights"], "depCity": term["depCity"],
                       "arrCity": term["arrCity"], "airline": term["airlineName"]})
    return {
        "name": row["name"].strip(),
        "place": ", ".join(dict.fromkeys(filter(None, (row["countryName"], row["destinationName"])))),
        "nights": term["nights"],
        "board": _variant(row)["board"]["value"],
        "airports": [term["departureName"]],
        "url": f"{offer_url(SITE, row['url']).partition('?')[0]}?{query}",
    }, None


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, Details]:
    return {o.key: _details(o.raw) for o in offers}  # the search has it all, no request
