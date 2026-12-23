"""Fail when Anex data is stale or its Home Assistant add-on runs old code (ingest.yml, anex-health).

    python scripts/check_anex.py [--database-url URL]

Anex is crawled from home by a hand-deployed copy of this repo (homeassistant-addon/), outside the
hourly retry, so nothing else notices when it stops or falls behind. GitHub emails the failed job.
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


def main() -> int:
    ap = argparse.ArgumentParser(description="Check the Anex add-on's freshness and code version.")
    ap.add_argument("--database-url", help="override DATABASE_URL")
    args = ap.parse_args()
    settings = load_settings()
    url = args.database_url or settings.database_url
    if not url:
        print("DATABASE_URL is not set")
        return 2
    with store.connect(url) as conn:
        found = problems(conn, datetime.now(UTC), code_version(settings.sources["anex"]))
    for p in found:
        print(f"::error::{p}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
