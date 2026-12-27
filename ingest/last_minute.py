"""Last-minute packages that are really cheaper (PoC): python -m ingest.last_minute [--source itaka_lm].

One provider per run, one module per provider (ingest/sources/*_lm.py): SOURCE, crawl, parse,
fetch_details. Production runs r.pl, plus those named in the repository variable LAST_MINUTE_SOURCES
(.github/workflows/); unset = none. Anex runs from home, after its flights (homeassistant-addon/run.sh).

Stores one price per offer per day; compute_last_minute (migration 029) compares each offer with its
own history. Separate from ingest.run on purpose: packages never mix with flights.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import psycopg
from psycopg.types.json import Jsonb

from ingest import store
from ingest.config import SourceConfig, load_settings
from ingest.http_client import Fetcher, PoliteClient
from ingest.models import ParseError
from ingest.sources import anex_lm, exim_lm, itaka_lm, r_pl_lm, sunfun_lm, tui_lm
from ingest.sources._packages import PackageOffer

KEEP_DAYS = 7  # after departure
PROVIDERS = {m.SOURCE: m for m in (r_pl_lm, itaka_lm, exim_lm, sunfun_lm, tui_lm, anex_lm)}
# Departure cities as the operators spell them ("Warszawa-Okęcie", "Olsztyn-Mazury").
POLISH_CITIES = ("Bydgoszcz", "Gdańsk", "Katowice", "Kraków", "Lublin", "Łódź", "Olsztyn", "Poznań",
                 "Radom", "Rzeszów", "Szczecin", "Warszawa", "Wrocław", "Zielona Góra")

log = logging.getLogger("last_minute")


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
    details = PROVIDERS[source.name].fetch_details(client, source, [by_key[r[0]] for r in rows])
    conn.execute("delete from last_minute_deals where as_of = %s and split_part(offer_key, '|', 1) = %s",
                 (today, source.name.removesuffix("_lm")))
    n = 0
    for r in rows:
        shown, operator_low = details.get(r[0], (None, None))
        if shown is None:
            log.warning("no details for %s, skipped", r[0])
            continue
        shown["airports"] = [a for a in shown["airports"] if a.startswith(POLISH_CITIES)]
        if not shown["airports"]:
            log.info("%s: does not depart from Poland, skipped", r[0])
        elif operator_low is not None and r[2] > operator_low:
            log.info("%s: %s is above the operator's own 30-day low %s, not a deal",
                     r[0], r[2], operator_low)
        else:
            conn.execute("insert into last_minute_deals values (%s, " + "%s, " * 10 + "%s)",
                         (today, *r, Jsonb(shown)))
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Track last-minute package prices.")
    ap.add_argument("--source", choices=PROVIDERS, default=r_pl_lm.SOURCE)
    ap.add_argument("--dry-run", action="store_true", help="fetch, parse and report, write nothing")
    ap.add_argument("--from-file", type=Path, help="parse a saved bundle (implies --dry-run)")
    ap.add_argument("--save-raw", type=Path, help="write the fetched raw bundle to this file")
    ap.add_argument("--database-url", help="override DATABASE_URL (e.g. local Postgres)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    provider = PROVIDERS[args.source]
    if args.from_file:
        log.info("parsed %d offers", len(provider.parse(json.loads(args.from_file.read_text("utf-8")))))
        return 0
    settings = load_settings()
    source = settings.sources[args.source]
    database_url = args.database_url or settings.database_url
    if not source.enabled or not (args.dry_run or database_url):
        log.error("source %s is disabled or DATABASE_URL is not set", args.source)
        return 2
    now = datetime.now(UTC)
    today = now.astimezone(ZoneInfo("Europe/Warsaw")).date()

    with PoliteClient(settings) as client:
        bundle = provider.crawl(client, source, today)
        log.info("%d requests sent", client.request_count)
        if args.save_raw:
            args.save_raw.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        if bundle["truncated"]:
            log.error("data is incomplete (%s)", bundle["fetch_error"])
        if args.dry_run:
            log.info("parsed %d offers (dry run, nothing written)", len(provider.parse(bundle)))
            return 3 if bundle["truncated"] else 0
        assert database_url is not None
        with store.connect(database_url) as conn:
            raw_id = store.save_raw_fetch(conn, args.source, {"source": args.source}, bundle, 200, now)
            conn.commit()  # raw first: kept for reparsing when the shape changes
            try:
                offers = provider.parse(bundle)
            except ParseError as e:
                store.mark_parse_result(conn, raw_id, str(e))
                conn.commit()
                log.error("run failed, raw_fetches.id=%d kept: %s", raw_id, e)
                return 1
            store.mark_parse_result(conn, raw_id, None)
            save_prices(conn, offers, today)
            conn.commit()  # a failed details request must not lose the day's prices
            if bundle["stopped"]:  # maybe blocked: no more requests
                return 3
            n = refresh(conn, client, source, offers, today)
            conn.commit()
    log.info("raw_fetches.id=%d: %d offers, %d real last-minute deals for %s",
             raw_id, len(offers), n, today)
    return 3 if bundle["truncated"] else 0


if __name__ == "__main__":
    sys.exit(main())
