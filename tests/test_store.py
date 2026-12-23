"""DB tests against local Postgres (scripts/db_local.py). Skipped when it is not reachable.

Each test runs in a transaction that is rolled back, so cfd_local stays clean.
"""

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
import pytest

from ingest import store
from ingest.models import FlightOffer

DSN = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@localhost:5432/cfd_local")
T0 = datetime(2026, 11, 4, 8, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 4, 14, 0, tzinfo=UTC)
D = date(2026, 11, 4)


@pytest.fixture
def conn() -> Iterator[psycopg.Connection[Any]]:
    try:
        c = store.connect(DSN)
    except psycopg.OperationalError:
        pytest.skip("local Postgres not available (run scripts/db_local.py)")
    try:
        yield c
    finally:
        c.rollback()
        c.close()


def offer(price: str, observed_at: datetime = T0, dest: str = "AYT") -> FlightOffer:
    # Operator "test_store" and a fake flight number keep keys disjoint from real data that may
    # have been loaded into cfd_local (the tests roll back, but real rows are committed).
    return FlightOffer(operator="test_store", origin_iata="WAW", dest_iata=dest,
                       outbound_date=date(2026, 12, 5), return_date=date(2026, 12, 12),
                       price_pln=Decimal(price), observed_at=observed_at,
                       flight_no="TST1/TST2")


def snapshot(conn, key: str, d: date = D) -> tuple[Any, ...]:
    row = conn.execute(
        """select price_last, price_min, n_obs, first_observed_at, last_observed_at
           from price_snapshots where flight_key = %s and snapshot_date = %s""", (key, d),
    ).fetchone()
    assert row is not None
    return row


def test_upsert_creates_flight_and_snapshot(conn):
    o = offer("1099")
    assert store.upsert_offers(conn, [o], D) == 1
    f = conn.execute("select origin_iata, dest_iata, stay_days, flight_no from flights "
                     "where flight_key = %s", (o.flight_key,)).fetchone()
    assert f == ("WAW", "AYT", 7, "TST1/TST2")
    assert snapshot(conn, o.flight_key) == (Decimal("1099.00"), Decimal("1099.00"), 1, T0, T0)


def test_second_run_same_day_updates_last_and_min(conn):
    store.upsert_offers(conn, [offer("1099", T0)], D)
    store.upsert_offers(conn, [offer("1199", T1)], D)
    assert snapshot(conn, offer("1").flight_key) == (
        Decimal("1199.00"), Decimal("1099.00"), 2, T0, T1)


def test_late_reparse_of_older_observation_does_not_override_last_price(conn):
    store.upsert_offers(conn, [offer("1199", T1)], D)
    store.upsert_offers(conn, [offer("999", T0)], D)  # e.g. reparse of an earlier raw fetch
    last, low, n, first, last_at = snapshot(conn, offer("1").flight_key)
    assert (last, low, n, first, last_at) == (Decimal("1199.00"), Decimal("999.00"), 2, T0, T1)


def test_next_day_gets_its_own_snapshot(conn):
    store.upsert_offers(conn, [offer("1099", T0)], D)
    store.upsert_offers(conn, [offer("899", T0 + timedelta(days=1))], D + timedelta(days=1))
    n = conn.execute("select count(*) from price_snapshots where flight_key = %s",
                     (offer("1").flight_key,)).fetchone()
    assert n == (2,)
    seen = conn.execute("select first_seen_at, last_seen_at from flights where flight_key = %s",
                        (offer("1").flight_key,)).fetchone()
    assert seen == (T0, T0 + timedelta(days=1))


def test_upsert_rejects_duplicates_within_batch(conn):
    with pytest.raises(ValueError, match="deduped"):
        store.upsert_offers(conn, [offer("1099"), offer("999")], D)


def test_raw_fetch_roundtrip_and_parse_flag(conn):
    raw_id = store.save_raw_fetch(conn, "r_pl", {"source": "r_pl"}, {"bundle_version": 1},
                                  200, T0)
    store.mark_parse_result(conn, raw_id, "missing required field $.x")
    row = conn.execute("select http_status, response->>'bundle_version', parse_ok, parse_error "
                       "from raw_fetches where id = %s", (raw_id,)).fetchone()
    assert row == (200, "1", False, "missing required field $.x")


def test_prune_keeps_recent_raw_fetches(conn):
    old = store.save_raw_fetch(conn, "r_pl", {}, {}, 200, T0 - timedelta(days=15))
    new = store.save_raw_fetch(conn, "r_pl", {}, {}, 200, T0 - timedelta(days=13))
    store.prune_raw_fetches(conn, T0, keep_days=14)
    ids = {r[0] for r in conn.execute("select id from raw_fetches where id in (%s, %s)",
                                      (old, new)).fetchall()}
    assert ids == {new}


def test_offer_url_latest_run_wins_and_survives_missing(conn):
    import dataclasses
    o = offer("1099", T0)
    store.upsert_offers(conn, [dataclasses.replace(o, offer_url="https://a.test/1")], D)
    store.upsert_offers(conn, [dataclasses.replace(offer("1199", T1), offer_url="https://a.test/2")], D)
    store.upsert_offers(conn, [offer("1299", T1)], D)  # no link this run: keep the last one
    url = conn.execute("select offer_url from flights where flight_key = %s", (o.flight_key,)).fetchone()
    assert url == ("https://a.test/2",)


def test_ingest_retry_due_picks_failed_operators_only(conn):
    # Far future, so real rows loaded into cfd_local can't interfere.
    slot = datetime(2030, 1, 10, 0, 17, tzinfo=UTC)
    m = timedelta(minutes=1)

    def fetch(op: str, response: dict[str, Any], error: str | None) -> None:
        store.mark_parse_result(conn, store.save_raw_fetch(conn, op, {}, response, 200, slot + m),
                                error)

    fetch("tui", {"pages": []}, "$.pages: expected a non-empty list")  # failed: retry
    fetch("exim", {}, None)                                             # clean: done
    fetch("itaka", {"truncated": True, "fetch_error": "page 3: 403 from x; stopping run"}, None)
    # "403" inside a URL is not a block: retry
    fetch("r_pl", {"truncated": True, "fetch_error": "404 for url 'https://x/?pakietId=1_4035'"}, None)

    def due(now: datetime) -> list[str]:
        return conn.execute("select public.ingest_retry_due(%s)", (now,)).fetchone()[0]

    assert due(slot + 63 * m) == ["r_pl", "tui"]
    store.mark_parse_result(conn, store.save_raw_fetch(conn, "tui", {}, {}, 200, slot + 64 * m),
                            None)  # the 01:17 retry succeeded
    assert due(slot + 123 * m) == ["r_pl"]


def test_refresh_deals_waits_for_a_concurrent_refresh(conn):
    # Parallel operator jobs: without the lock both would insert the same (as_of, flight_key).
    far = date(2030, 1, 10)  # no rows for this date, so only the lock can make the second one wait
    store.refresh_deals(conn, far)
    with store.connect(DSN) as other:
        other.execute("set lock_timeout = '200ms'")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            store.refresh_deals(other, far)
        other.rollback()
        conn.rollback()  # first job done: lock released
        assert store.refresh_deals(other, far) == 0
        other.rollback()
