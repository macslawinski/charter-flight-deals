"""Anex Tour last-minute packages, from the same public SAMO front end as its flights (anex.py).

Discovered 2026-12-24 on https://search.anextour.com.pl/search_tour. ``samo_action=PRICES`` answers with a
script whose ``.ehtml("...")`` argument is an HTML table, 100 rows a page, cheapest first; one request
covers a departure city, a country and the whole range of dates. The price is for the whole room (2 adults),
converted from USD by the site. ``FREIGHT=1`` leaves only offers with free seats on the plane. Tours named
"(REGULAR)" use scheduled flights and are left out. GitHub's runners get 403: it runs from home, after the
flights (homeassistant-addon/run.sh).
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from itertools import product
from typing import Any
from urllib.parse import urlencode

from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import ParseError
from ingest.sources._common import FETCH_ERRORS, check_bundle, make_bundle, req
from ingest.sources._packages import (
    SHAPE_ERRORS,
    Details,
    PackageOffer,
    as_price,
    cheapest,
    offer_key,
)
from ingest.sources.anex import _EHTML, PLN

SOURCE = "anex_lm"
VERSION = 1
SITE = "https://search.anextour.com.pl/search_tour"
ADULTS = 2
ONE_PER_HOTEL = 224  # the form's "Grupuj wyniki": cheapest room per hotel, date and nights
NO_FLIGHTS = "Search in the chosen direction is temporarily unavailable"  # also a city without any tours

_ROW = re.compile(r"<tr\b[^>]*\bdata-checkin=.*?</tr>", re.DOTALL)
_CELL = re.compile(r"<td\b.*?</td>", re.DOTALL)
_NOISE = re.compile(r"<script.*?</script>|<[^>]+>", re.DOTALL)
_PAGE = re.compile(r'data-page="(\d+)"')
_HOTEL = re.compile(r"(.+?)(?: \d\+?\*+)? \(([^()]*)\)")  # "Sun & Sea 3*** (Hurghada)"
_ATTRS = ("checkin", "nights", "hotel", "room", "htplace", "meal", "currency", "converted-price-number")


def _search(town: str, state: str, first: date, last: date, nights: tuple[int, int],
            **more: object) -> dict[str, str]:
    q = {"TOWNFROMINC": town, "STATEINC": state, "CHECKIN_BEG": f"{first:%Y%m%d}",
         "CHECKIN_END": f"{last:%Y%m%d}", "NIGHTS_FROM": nights[0], "NIGHTS_TILL": nights[1],
         "ADULT": ADULTS, "CHILD": 0, "CURRENCY": PLN, "FREIGHT": 1, "FILTER": 1, **more}
    return {k: str(v) for k, v in q.items()}


def _text(fragment: str) -> str:
    return " ".join(html.unescape(_NOISE.sub(" ", fragment)).split())


def _row(tr: str) -> dict[str, str]:
    cells = [_text(c) for c in _CELL.findall(tr)]
    out = {}
    for a in _ATTRS:
        m = re.search(f'\\bdata-{a}="([^"]*)"', tr)
        if m is None:
            raise ParseError(f"no data-{a} in a result row")
        out[a] = m[1]
    return out | {"tour": cells[2], "hotel_name": cells[4], "board": cells[6]}


def _page(text: str) -> tuple[list[dict[str, str]], int]:
    """The rows of one PRICES answer and the number of the last page."""
    m = _EHTML.search(text)
    if m is None:
        if NO_FLIGHTS in text:
            return [], 1
        raise ParseError("no .ehtml(...) result in the PRICES response")
    table = json.loads(m[1])
    rows = [_row(tr) for tr in _ROW.findall(table)]
    if not rows and "No data" not in table:
        raise ParseError("a result without rows")
    return rows, max(map(int, _PAGE.findall(table)), default=1)


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    """The raw bundle: every page for each departure city and country, until one fails."""
    p = source.payload
    last_day = today + timedelta(days=int(p["horizon_days"]))
    searches: dict[str, list[dict[str, str]]] = {}
    error: str | None = None
    for town, state in product(p["towns"], p["states"]):
        rows = searches[f"{town}.{state}"] = []
        page = last = 1
        try:
            while page <= last:
                q = _search(town, state, today + timedelta(days=1), last_day,
                            (int(p["nights_from"]), int(p["nights_to"])), samo_action="PRICES", PRICEPAGE=page,
                            PARTITION_PRICE=ONE_PER_HOTEL)
                found, pages = _page(client.fetch(source, params=list(q.items())).text)
                rows += [r for r in found if "REGULAR" not in r["tour"]]
                page, last = page + 1, max(last, pages)
        except (*FETCH_ERRORS, *SHAPE_ERRORS) as e:  # keep what we have
            error = f"{town}.{state} page {page}: {type(e).__name__}: {e}"
            break
    return make_bundle(SOURCE, VERSION, ADULTS, today, truncated=error is not None, fetch_error=error,
                       towns=p["towns"], states=p["states"], searches=searches)


def _offers(bundle: dict[str, Any]) -> Iterator[PackageOffer]:
    for name, rows in bundle["searches"].items():
        town, state = name.split(".")
        for i, row in enumerate(rows):
            path = f"{name}[{i}]"
            try:
                departure = datetime.strptime(row["checkin"], "%Y%m%d").date()
                city, country = bundle["towns"][town], bundle["states"][state]
                key = offer_key("anex", int(row["hotel"]), departure, row["nights"], city,
                                f"{row['room']}-{row['htplace']}.{row['meal']}")
                total, currency = int(row["converted-price-number"]), row["currency"]
            except SHAPE_ERRORS as e:
                raise ParseError(f"{path}: unexpected shape: {e!r}") from e
            if currency != PLN:
                raise ParseError(f"{path}: price in currency {currency}")
            yield PackageOffer(key, departure, as_price(total, path) / ADULTS,
                               {**row, "town": town, "state": state, "city": city, "country": country})


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    return cheapest(req(bundle, "searches", "$"), _offers(bundle))


def _details(o: PackageOffer) -> Details:
    row = o.raw
    m = _HOTEL.fullmatch(row["hotel_name"])
    name, place = m.groups() if m else (row["hotel_name"], "")
    nights = int(row["nights"])
    # The site's own search for this hotel and date (checked 2026-12-24: it lists the offer at our price).
    query = _search(row["town"], row["state"], o.departure, o.departure, (nights, nights),
                    HOTELS_ANY=0, HOTELS=row["hotel"], PRICEPAGE=1, DOLOAD=1)
    return {
        "name": name,
        "place": ", ".join(filter(None, (row["country"], place))),
        "nights": nights,
        "board": row["board"],
        "airports": [row["city"]],
        "url": f"{SITE}?{urlencode(query)}",
    }, None


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, Details]:
    return {o.key: _details(o) for o in offers}  # the search has it all, no request
