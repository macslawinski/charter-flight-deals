"""Last-minute packages that are really cheaper (PoC, r.pl): python -m ingest.last_minute [--dry-run].

Stores one price per offer per day; compute_last_minute (migration 029) compares each offer with its
own history. Hotel details are fetched only for the deals found. Separate from ingest.run on purpose:
packages never mix with flights, and Anex's hand-deployed copy of ingest/ stays valid.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from ingest import store
from ingest.config import SourceConfig, load_settings
from ingest.http_client import Fetcher, PoliteClient
from ingest.models import ParseError
from ingest.sources._common import FETCH_ERRORS, check_bundle, make_bundle, req

SOURCE = "r_pl_lm"
VERSION = 1
SITE = "https://r.pl"
SEARCH = "wyszukiwarka/v5.0/wyszukaj"
DETAILS = "bloczki/v5.0/pobierz-bloczki"
# shortcut: one page per departure day (busiest seen: 115 offers); parse() fails when a day has more,
# add paging then.
PAGE_SIZE = 500
DETAILS_BATCH = 50
KEEP_DAYS = 7  # after departure

log = logging.getLogger("last_minute")


@dataclass(frozen=True, slots=True)
class PackageOffer:
    key: str
    departure: date
    price: Decimal  # PLN per person
    raw: dict[str, Any]  # the search row; the details request needs it back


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
    days: dict[str, Any] = {}
    error: str | None = None
    for i in range(1, int(source.payload["horizon_days"]) + 1):
        day = today + timedelta(days=i)
        try:
            days[day.isoformat()] = client.fetch(source, search_body(birth, day), path=SEARCH).json()
        except FETCH_ERRORS as e:  # keep the days we have
            error = str(e)
            break
    return make_bundle(SOURCE, VERSION, len(birth), today, truncated=error is not None,
                       fetch_error=error, days=days)


def _per_person(obj: Any, path: str) -> None:
    # The same field holds the total for all passengers when this flag is off.
    if req(obj, "CzyCenaZaOsobe", path) is not True:
        raise ParseError(f"{path}: price is not per person")


def _price(value: Any, path: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        raise ParseError(f"bad price at {path}: {value!r}")
    return Decimal(str(value))


def parse(bundle: Any) -> list[PackageOffer]:
    check_bundle(bundle, SOURCE, VERSION)
    offers: dict[str, PackageOffer] = {}
    for day, data in req(bundle, "days", "$").items():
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
            key = "|".join(("r_pl", str(req(row, "KluczGrupy", path)), day,
                            str(req(row, "LiczbaDni", path)), "+".join(rooms)))
            offer = PackageOffer(key, date.fromisoformat(day),
                                 _price(req(row, "Cena", path), f"{path}.Cena"), row)
            if key not in offers or offer.price < offers[key].price:
                offers[key] = offer
    return list(offers.values())


def parse_details(block: Any) -> tuple[dict[str, Any], Decimal | None]:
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
    }, None if low is None else _price(low, "block.Cena.CenaOmnibus")


def fetch_details(client: Fetcher, source: SourceConfig,
                  offers: list[PackageOffer]) -> dict[str, tuple[dict[str, Any], Decimal | None]]:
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


def save_prices(conn: psycopg.Connection[Any], offers: list[PackageOffer], today: date) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """insert into package_prices (offer_key, departure_date, snapshot_date, price)
               values (%s, %s, %s, %s)
               on conflict (offer_key, snapshot_date) do update set price = excluded.price""",
            [(o.key, o.departure, today, o.price) for o in offers])
    conn.execute("delete from package_prices where departure_date < %s",
                 (today - timedelta(days=KEEP_DAYS),))


def refresh(conn: psycopg.Connection[Any], client: Fetcher, source: SourceConfig,
            offers: list[PackageOffer], today: date) -> int:
    """Replace today's last_minute_deals. Only offers seen in this run count."""
    by_key = {o.key: o for o in offers}
    rows = [r for r in conn.execute("select * from compute_last_minute(%s)", (today,)).fetchall()
            if r[0] in by_key]
    details = fetch_details(client, source, [by_key[r[0]] for r in rows])
    conn.execute("delete from last_minute_deals where as_of = %s", (today,))
    n = 0
    for r in rows:
        shown, operator_low = details.get(r[0], (None, None))
        if shown is None:
            log.warning("no details for %s, skipped", r[0])
        elif operator_low is not None and r[2] > operator_low:
            log.info("%s: %s is above the operator's own 30-day low %s, not a deal",
                     r[0], r[2], operator_low)
        else:
            conn.execute("insert into last_minute_deals values (%s, " + "%s, " * 10 + "%s)",
                         (today, *r, Jsonb(shown)))
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Track last-minute package prices (r.pl).")
    ap.add_argument("--dry-run", action="store_true", help="fetch, parse and report, write nothing")
    ap.add_argument("--from-file", type=Path, help="parse a saved bundle (implies --dry-run)")
    ap.add_argument("--save-raw", type=Path, help="write the fetched raw bundle to this file")
    ap.add_argument("--database-url", help="override DATABASE_URL (e.g. local Postgres)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.from_file:
        log.info("parsed %d offers", len(parse(json.loads(args.from_file.read_text("utf-8")))))
        return 0
    settings = load_settings()
    source = settings.sources[SOURCE]
    database_url = args.database_url or settings.database_url
    if not source.enabled or not (args.dry_run or database_url):
        log.error("source %s is disabled or DATABASE_URL is not set", SOURCE)
        return 2
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/Warsaw")).date()

    with PoliteClient(settings) as client:
        bundle = crawl(client, source, today)
        log.info("%d requests sent", client.request_count)
        if args.save_raw:
            args.save_raw.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        if bundle["truncated"]:
            log.error("crawl stopped early (%s); data is incomplete", bundle["fetch_error"])
        if args.dry_run:
            log.info("parsed %d offers (dry run, nothing written)", len(parse(bundle)))
            return 3 if bundle["truncated"] else 0
        assert database_url is not None
        with store.connect(database_url) as conn:
            raw_id = store.save_raw_fetch(conn, SOURCE, {"source": SOURCE}, bundle, 200, now)
            conn.commit()  # raw first: kept for reparsing when the shape changes
            try:
                offers = parse(bundle)
            except ParseError as e:
                store.mark_parse_result(conn, raw_id, str(e))
                conn.commit()
                log.error("run failed, raw_fetches.id=%d kept: %s", raw_id, e)
                return 1
            store.mark_parse_result(conn, raw_id, None)
            save_prices(conn, offers, today)
            conn.commit()  # a failed details request must not lose the day's prices
            if bundle["truncated"]:  # maybe blocked: no more requests
                return 3
            n = refresh(conn, client, source, offers, today)
            conn.commit()
    log.info("raw_fetches.id=%d: %d offers, %d real last-minute deals for %s",
             raw_id, len(offers), n, today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
