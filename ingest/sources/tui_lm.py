"""TUI last-minute packages, from the same JSON API as its charter flights (tui.py).

Discovered 2026-12-24 on https://www.tui.pl/last-minute. ``POST /api/www/search/offers``: one departure
day, one cheapest offer per hotel, everything on one page. The site itself now calls
``/api/services/tui-search/...``, which answers 401 without its key, so it is not used. Most packages use
scheduled flights; ``flight_category`` is the site's own "Przelot czarterowy" filter.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import ParseError
from ingest.sources._common import check_bundle, req
from ingest.sources._packages import (
    SHAPE_ERRORS,
    Details,
    PackageOffer,
    cheapest,
    crawl_days,
    offer_key,
    offer_url,
)
from ingest.sources.tui import RESULT_CAP, parse_price

SOURCE = "tui_lm"
VERSION = 1
SITE = "https://www.tui.pl"
ADULTS = 2
CHARTER = "YY"  # ends the code of all 2636 charter offers; if others come, the site dropped our filter

_KEEP = ("hotelCode", "hotelName", "offerCode", "offerUrl", "departureDate", "departureAirport", "duration",
         "boardCode", "boardType", "discountPerPersonPrice", "currency")


def search_body(source: SourceConfig, day: date) -> dict[str, Any]:
    p = source.payload
    return {
        "offerType": "BY_PLANE", "site": "last-minute", "numberOfAdults": ADULTS, "childrenBirthdays": [],
        "departuresCodes": [], "destinationsCodes": [],
        "departureDateFrom": f"{day:%d.%m.%Y}", "departureDateTo": f"{day:%d.%m.%Y}",
        "durationFrom": int(p["nights_from"]), "durationTo": int(p["nights_to"]),
        "metaData": {"page": 0, "pageSize": RESULT_CAP, "sorting": "price"},
        "filters": [{"filterId": "flight_category", "selectedValues": ["GT03#TUZ-CHART"]}],
    }


def _trim(o: dict[str, Any]) -> dict[str, Any]:
    """Without photos and ratings (15 KB per offer)."""
    return {k: o[k] for k in _KEEP} | {
        "place": [b["label"] for b in o["breadcrumbs"]],
        "origin": o["departureFlight"]["departure"]["airportCode"]}


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    def fetch_day(day: date) -> dict[str, Any]:
        found = client.fetch(source, search_body(source, day)).json()
        return {"count": found["pagination"]["totalResults"], "offers": [_trim(o) for o in found["offers"]]}

    return crawl_days(SOURCE, VERSION, ADULTS, source, today, fetch_day)


def _offers(days: dict[str, Any]) -> Iterator[PackageOffer]:
    for day, data in days.items():
        rows = req(data, "offers", day)
        if len(rows) < req(data, "count", day):
            raise ParseError(f"{day}: got {len(rows)} of {data['count']} offers")
        departure = date.fromisoformat(day)
        for i, row in enumerate(rows):
            path = f"{day}[{i}]"
            try:
                start, currency, price = row["departureDate"], row["currency"], row["discountPerPersonPrice"]
                code = row["offerCode"]
                # The room is only in the offer code: ...<hotel><room><board>A02RO...
                room = re.search(f"{re.escape(row['hotelCode'])}(\\w+?){re.escape(row['boardCode'])}A0{ADULTS}RO",
                                 code)
                if room is None or not code.endswith(CHARTER):
                    raise ParseError(f"no room or not a charter in offer code {code!r}")
                key = offer_key("tui", row["hotelCode"], day, row["duration"], row["origin"],
                                f"{room[1]}.{row['boardCode']}")
            except SHAPE_ERRORS as e:
                raise ParseError(f"{path}: unexpected shape: {e!r}") from e
            if start != f"{departure:%d.%m.%Y}" or currency != "zł":
                raise ParseError(f"{path}: departs {start}, price in {currency}")
            yield PackageOffer(key, departure, parse_price(price, path), row)


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    days = req(bundle, "days", "$")
    return cheapest(days, _offers(days))


def trip(o: PackageOffer) -> tuple[str, str, date, date]:
    """Airports, departure and return day: the same trip can be sold as a flight alone (extra_pages.py)."""
    # Offer code: from, to, departure day and hour, arrival day, return day and hour, nights, ...
    m = re.match(r"([A-Z]{3})([A-Z]{3})\d{8}\d{4}\d{8}(\d{8})\d{4}L", o.raw["offerCode"])
    if m is None:
        raise ParseError(f"no trip in offer code {o.raw['offerCode']!r}")
    return m[1], m[2], o.departure, datetime.strptime(m[3], "%Y%m%d").date()


def _details(row: dict[str, Any]) -> Details:
    return {
        "name": row["hotelName"].strip(),
        "place": ", ".join(dict.fromkeys(filter(None, row["place"]))),
        "nights": row["duration"],
        "board": row["boardType"],
        "airports": [row["departureAirport"]],
        "url": offer_url(SITE, row["offerUrl"]),
    }, None  # originalPerPersonPrice equals the price in all offers seen, no 30-day low is stated


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, Details]:
    return {o.key: _details(o.raw) for o in offers}  # the search has it all, no request
