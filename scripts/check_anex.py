"""Fail when an operator's flights are stale, the Anex add-on runs old code or the database is nearly full
(ingest.yml, data-health).

    python scripts/check_anex.py [--database-url URL]

Anex is crawled from home by a hand-deployed copy of this repo (homeassistant-addon/), outside the
hourly retry, so nothing else notices when it stops or falls behind. A failed Itaka, TUI or Exim crawl
leaves its run green (continue-on-error). GitHub emails the failed job.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingest import store
from ingest.config import load_settings
from ingest.run import code_version

MAX_AGE = timedelta(hours=30)  # two runs a day; same limit as staleAfterHours in web/public/app.js
# r.pl is not here: its crawl fails the run itself.
ON_GITHUB = {"itaka": "Itaka", "tui": "TUI", "exim": "Exim"}
MAX_DB_MB = 400  # the free plan allows 500 MB, then writes stop; it grows by up to ~10 MB a day


def problems(conn: psycopg.Connection[Any], now: datetime, expected_version: str) -> list[str]:
    row = conn.execute(
        """select max(fetched_at) filter (
                      where parse_ok and not coalesce((response->>'truncated')::boolean, false)),
                  (array_agg(request->>'code_version' order by fetched_at desc))[1]
           from raw_fetches where operator = 'anex' and fetched_at <= %s""", (now,)).fetchone()
    assert row is not None
    last_clean, version = row
    found = []
    if last_clean is None or now - last_clean > MAX_AGE:
        found.append(f"no complete Anex crawl since {last_clean or 'the oldest kept fetch'}: "
                     "check the add-on's log in Home Assistant")
    if version != expected_version:
        found.append(f"the last Anex run used code {version}, this repo has {expected_version}: run "
                     "homeassistant-addon/deploy.ps1 and Rebuild the add-on (if you just did, this "
                     "clears after its next run)")
    return found


def stale(conn: psycopg.Connection[Any], now: datetime) -> list[str]:
    clean = dict(conn.execute(
        """select operator, max(fetched_at) from raw_fetches
           where operator = any(%s) and fetched_at <= %s
             and parse_ok and not coalesce((response->>'truncated')::boolean, false)
           group by operator""", (list(ON_GITHUB), now)).fetchall())
    return [f"no complete {name} crawl since {clean.get(op) or 'the oldest kept fetch'}: see parse_error and "
            "response->>'fetch_error' in raw_fetches (403 = blocked, don't re-run)"
            for op, name in ON_GITHUB.items() if op not in clean or now - clean[op] > MAX_AGE]


def too_big(conn: psycopg.Connection[Any], max_mb: int = MAX_DB_MB) -> list[str]:
    row = conn.execute("select pg_database_size(current_database()) / 1024 / 1024").fetchone()
    assert row is not None
    if row[0] <= max_mb:
        return []
    return [f"the database has {row[0]} MB of the free plan's 500: run compact_old_prices (migration 031, ask first)"]


def main() -> int:
    ap = argparse.ArgumentParser(description="Check data freshness, the Anex add-on's code version and the database size.")
    ap.add_argument("--database-url", help="override DATABASE_URL")
    args = ap.parse_args()
    settings = load_settings()
    url = args.database_url or settings.database_url
    if not url:
        print("DATABASE_URL is not set")
        return 2
    with store.connect(url) as conn:
        now = datetime.now(UTC)
        found = problems(conn, now, code_version(settings.sources["anex"])) + stale(conn, now) + too_big(conn)
    for p in found:
        print(f"::error::{p}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
