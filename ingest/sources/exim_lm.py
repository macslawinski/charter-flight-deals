"""Exim Tours last-minute packages, from the search API behind https://www.exim.pl/wyszukanie.

Discovered 2026-12-23. ``nn`` = nights, ``dd`` / ``rd`` = earliest departure and latest return, ``to`` =
departure airports, ``d`` = destinations (without it the answer is a list of countries with their ids),
``pstg`` / ``pitg`` = first item and number of items. One cheapest offer per hotel. Most offers use
scheduled flights; only those on a charter count here (the site labels exactly these "last minute").
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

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

SOURCE = "exim_lm"
VERSION = 1
SITE = "https://www.exim.pl"
ADULTS = 2
PAGE_SIZE = 200  # the site asks for 20


def _params(source: SourceConfig, day: date, start: int) -> list[tuple[str, str]]:
    nights = int(source.payload["nights"])
    return [("ac1", str(ADULTS)), ("tt", "1"), ("sc", "residential"), ("nn", str(nights)),
            ("dd", str(day)), ("rd", str(day + timedelta(days=nights))),
            ("to", source.payload["airports"]), ("d", source.payload["destinations"]),
            ("pstg", str(start)), ("pitg", str(PAGE_SIZE))]


def _trim(item: dict[str, Any]) -> dict[str, Any]:
    """Without photos and descriptions (17 KB per offer)."""
    hotel, tour = item["hotel"], item["tour"]
    return {
        "hotel": {k: hotel[k] for k in ("id", "name", "breadcrumbs")},
        "detailUrl": item["detailUrl"],
        "tour": {k: tour[k] for k in ("date", "daysCount", "nightsCount", "price", "isLastMinute")}
        | {"rooms": [{k: r[k] for k in ("name", "meal", "mealId")} for r in tour["rooms"]],
           "segments": tour["flight"]["departure"]["segments"]},
    }


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    def fetch_day(day: date) -> dict[str, Any]:
        tours: list[dict[str, Any]] = []
        while True:
            found = client.fetch(source, params=_params(source, day, len(tours))).json()
            if found["tours"] and found["tours"][0]["tour"]["date"]["from"] != str(day):
                return {"count": 0, "tours": []}  # no flights that day: the site offers later dates
            tours += [_trim(t) for t in found["tours"]]
            if len(tours) >= found["toursCount"] or not found["tours"]:
                return {"count": found["toursCount"], "tours": tours}

    return crawl_days(SOURCE, VERSION, ADULTS, source, today, fetch_day)


def _offers(days: dict[str, Any]) -> Iterator[PackageOffer]:
    for day, data in days.items():
        rows = req(data, "tours", day)
        if len(rows) < req(data, "count", day):
            raise ParseError(f"{day}: got {len(rows)} of {data['count']} offers")
        for i, row in enumerate(rows):
            path = f"{day}[{i}]"
            try:
                tour = row["tour"]
                if any(s["flightType"] != "samolot czarterowy" for s in tour["segments"]):
                    continue
                start, currency = tour["date"]["from"], tour["price"]["currencyCode"]
                room = tour["rooms"][0]
                key = offer_key("exim", row["hotel"]["id"], day, tour["daysCount"],
                                tour["segments"][0]["airport"]["fromIATA"], f"{room['name']}.{room['mealId']}")
                total = tour["price"]["total"]  # adultPrice is the first adult's, others can pay less
            except SHAPE_ERRORS as e:
                raise ParseError(f"{path}: unexpected shape: {e!r}") from e
            if start != day or currency != "PLN":
                raise ParseError(f"{path}: departs {start}, price in {currency}")
            yield PackageOffer(key, date.fromisoformat(day), as_price(total, path) / ADULTS, row)


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    days = req(bundle, "days", "$")
    return cheapest(days, _offers(days))


def _details(row: dict[str, Any]) -> Details:
    crumbs, tour = row["hotel"]["breadcrumbs"], row["tour"]
    return {
        "name": row["hotel"]["name"],
        "place": ", ".join(dict.fromkeys(filter(None, (crumbs["country"], crumbs["destination"],
                                                       crumbs["area"])))),
        "nights": tour["nightsCount"],
        "board": tour["rooms"][0]["meal"],
        "airports": [tour["segments"][0]["airport"]["from"]],
        "url": offer_url(SITE, row["detailUrl"]),
    }, None  # price.lowestPrice was null in all 871 offers seen, so its unit is unknown: not used


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, Details]:
    return {o.key: _details(o.raw) for o in offers}  # the search has it all, no request
