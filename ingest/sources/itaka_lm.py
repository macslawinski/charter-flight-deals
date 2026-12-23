"""Itaka last-minute packages, from the listing page https://www.itaka.pl/last-minute/tanie/.

The page (Next.js, discovered 2026-12-23) embeds its search result as JSON in ``__NEXT_DATA__``: one
cheapest rate per hotel or tour, 15 per page. ``bookingConditions=ITAKANonSmart`` is what the site
itself adds: Itaka's own packages, without those built on the fly from scheduled flights (~1500 a day).
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from datetime import date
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

SOURCE = "itaka_lm"
VERSION = 1
SITE = "https://www.itaka.pl"
PAGE_SIZE = 15

_NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
_OFFER_LINK = re.compile(r'href="(/[^"?]+,([A-Z0-9]+)/?\?[^"]+)"')


def extract_page(text: str, day: date) -> tuple[int, list[dict[str, Any]]]:
    """Number of offers on that day, and this page's offers without photos and descriptions."""
    m = _NEXT_DATA.search(text)
    if not m:
        raise ParseError(f"no __NEXT_DATA__ in the page (starts {text[:120]!r})")
    queries = json.loads(m[1])["props"]["pageProps"]["initialQueryState"]["queries"]
    query = next(q for q in queries if q["queryKey"][0] == "rates")
    asked = query["queryKey"][1]["rateParams"]
    # A filter the site no longer understands is dropped silently: the page then lists everything.
    if asked.get("departureDate") != {"from": str(day), "to": str(day)} or asked.get("isSmart") is not False:
        raise ParseError(f"filters not applied: {asked}")
    found = query["state"]["data"]["main"]["multiRoomRates"]
    links = {code: html.unescape(url) for url, code in _OFFER_LINK.findall(text)}
    if found["list"] and not links:
        raise ParseError("no offer links in the page")
    return found["ratesCount"], [_trim(r, links.get(r["supplierObjectId"])) for r in found["list"]]


def _trim(rate: dict[str, Any], url: str | None) -> dict[str, Any]:
    out = {k: rate[k] for k in ("supplierObjectId", "currency", "duration", "participantGroups")}
    out["segments"] = [
        {**s, "content": {k: s["content"][k] for k in ("title", "geographicalIdentifiers")}}
        if "content" in s else s for s in rate["segments"]]
    return out | {"url": url}


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    def fetch_day(day: date) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        page = 1
        while True:
            resp = client.fetch(source, params=[
                ("departureDate", f"{day:%d.%m.%Y}"), ("bookingConditions", "ITAKANonSmart"),
                ("page", str(page))])
            count, found = extract_page(resp.text, day)
            rows += found
            if page * PAGE_SIZE >= count or not found:
                return rows
            page += 1

    return crawl_days(SOURCE, VERSION, 2, source, today, fetch_day)  # the page prices 2 adults


def _offers(days: dict[str, Any]) -> Iterator[PackageOffer]:
    for day, rows in days.items():
        for i, row in enumerate(rows):
            path = f"{day}[{i}]"
            try:
                flight, stay = row["segments"][:2]
                if flight["type"] != "flight":  # by coach
                    continue
                start, currency = flight["beginDate"], row["currency"]
                what = stay["participantGroups"][0]
                key = offer_key("itaka", row["supplierObjectId"], day, row["duration"]["days"],
                                flight["departure"]["title"], f"{what['room']['id']}.{what['meal']['id']}")
                price = row["participantGroups"][0]["participants"][0]["price"]
            except SHAPE_ERRORS as e:
                raise ParseError(f"{path}: unexpected shape: {e!r}") from e
            if start != day or currency != "PLN":
                raise ParseError(f"{path}: departs {start}, price in {currency}")
            yield PackageOffer(key, date.fromisoformat(day), as_price(price, path) / 100, row)


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    days = req(bundle, "days", "$")
    return cheapest(days, _offers(days))


def _details(row: dict[str, Any]) -> Details:
    flight, stay = row["segments"][:2]
    low = row["participantGroups"][0]["omnibusFirstAdultPrice"]  # null when there is no promotion
    return {
        "name": stay["content"]["title"],
        "place": ", ".join(g["title"] for g in stay["content"]["geographicalIdentifiers"]),
        "nights": row["duration"]["nights"],
        "board": stay["participantGroups"][0]["meal"]["title"],
        "airports": [flight["departure"]["title"]],
        "url": offer_url(SITE, row["url"]) if row["url"] else None,  # the page then shows no button
    }, None if low is None else as_price(low, "omnibusFirstAdultPrice") / 100


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, Details]:
    return {o.key: _details(o.raw) for o in offers}  # the search has it all, no request
