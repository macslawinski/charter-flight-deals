"""r.pl last-minute packages. API (discovered 2026-12-23): one search per departure day, details on demand."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any

from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import ParseError
from ingest.sources._common import check_bundle, req
from ingest.sources._packages import (
    Details,
    PackageOffer,
    as_price,
    cheapest,
    crawl_days,
    offer_key,
)

SOURCE = "r_pl_lm"
VERSION = 1
SITE = "https://r.pl"
SEARCH = "wyszukiwarka/v5.0/wyszukaj"
DETAILS = "bloczki/v5.0/pobierz-bloczki"
# shortcut: one page per departure day (busiest seen: 115 offers); parse() fails when a day has more,
# add paging then.
PAGE_SIZE = 500
DETAILS_BATCH = 50


def search_body(birth_dates: list[str], day: date) -> dict[str, Any]:
    return {
        "Sortowanie": "termin-asc", "CzyWeekendowka": False, "OfertySortowanie": None,
        "PowrotNaInneLotnisko": False, "Strona": 1, "Limit": PAGE_SIZE,
        "Atrybuty": {
            "Promocja": ["last-minute"], "Lokalizacje_HoteloProdukt": [], "Miasta": [],
            "DataWylotu": [day.isoformat()], "DlugoscPobytu": ["*-*"], "Cena": ["avg"],
            "OcenaKlientow": ["*-*"], "OdlegloscLotnisko": ["*-*"],
            "TypTransportu": ["AIR", "dreamliner"],
        },
        "DatyUrodzenia": birth_dates, "LiczbaPokoi": 1, "CzyPotwierdzone": None,
    }


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    birth = source.payload["birth_dates"]
    return crawl_days(SOURCE, VERSION, len(birth), source, today, lambda day: client.fetch(
        source, search_body(birth, day), path=SEARCH).json())


def _per_person(obj: Any, path: str) -> None:
    # The same field holds the total for all passengers when this flag is off.
    if req(obj, "CzyCenaZaOsobe", path) is not True:
        raise ParseError(f"{path}: price is not per person")


def _offers(days: dict[str, Any]) -> Iterator[PackageOffer]:
    for day, data in days.items():
        rows = req(data, "Wynik", day)
        if len(rows) < req(data, "Count", day):
            raise ParseError(f"{day}: got {len(rows)} of {data['Count']} offers, paging needed")
        if rows:
            _per_person(data, day)
        for i, row in enumerate(rows):
            path = f"{day}[{i}]"
            if not str(req(row, "TerminWyjazdu", path)).startswith(day):
                raise ParseError(f"{path}: departure {row['TerminWyjazdu']} is not the day asked for")
            people = req(req(row, "PodzialNaPokoje", path), "Klienci", path)
            rooms = sorted({f"{req(p, 'TypPokojuId', path)}.{req(p, 'TypWyzywieniaId', path)}"
                            for p in people})
            key = offer_key("r_pl", req(row, "KluczGrupy", path), day, req(row, "LiczbaDni", path),
                            "+".join(rooms))
            yield PackageOffer(key, date.fromisoformat(day),
                               as_price(req(row, "Cena", path), f"{path}.Cena"), row)


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    days = req(bundle, "days", "$")
    return cheapest(days, _offers(days))


def parse_details(block: Any) -> Details:
    """Display fields of one offer, and the lowest 30-day price the operator states (if any)."""
    info, cost = req(block, "BazoweInformacje", "block"), req(block, "Cena", "block")
    _per_person(cost, "block.Cena")
    url = req(info, "OfertaUrl", "block")
    if not url.startswith("/"):
        raise ParseError(f"unexpected offer URL: {url!r}")
    low = cost.get("CenaOmnibus")
    return {
        "name": req(info, "OfertaNazwa", "block").strip(),
        "place": req(info, "Lokalizacje", "block"),
        "nights": req(info, "LiczbaNocy", "block"),
        "board": ", ".join(b["Nazwa"] for b in block.get("Wyzywienia") or []),
        "airports": [req(p, "Nazwa", "block") for p in req(block, "Przystanki", "block")],
        "url": SITE + url,
    }, None if low is None else as_price(low, "block.Cena.CenaOmnibus")


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, Details]:
    found = {}
    for i in range(0, len(offers), DETAILS_BATCH):
        batch = offers[i:i + DETAILS_BATCH]
        blocks = client.fetch(source, {
            "Parametry": [o.raw for o in batch], "CzyCenaZaOsobe": True, "CzyZmienicZdjecia": False,
            "DatyUrodzenia": source.payload["birth_dates"], "LiczbaPokoi": 1, "Route": "/szukaj",
        }, path=DETAILS).json()
        by_id = {req(b, "Klucz", "block"): b for b in blocks}
        found |= {o.key: parse_details(by_id[o.raw["Id"]]) for o in batch if o.raw["Id"] in by_id}
    return found
