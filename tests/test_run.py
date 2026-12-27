"""ingest.run end to end: a normal run, and whatever goes wrong leaves a raw_fetches row."""

import json
import sys
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from test_store import conn  # noqa: F401  (fixture)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from ingest import run, store
from ingest.config import load_settings
from ingest.http_client import BlockedError
from ingest.sources import exim


@pytest.fixture
def db(monkeypatch) -> MagicMock:
    """Stands in for ingest.store: no database, records the calls."""
    fake = MagicMock()
    fake.save_raw_fetch.return_value = 1
    monkeypatch.setattr(run, "store", fake)
    return fake


ARGS = ["--source", "exim", "--database-url", "postgresql://unused"]


def test_crawl_exception_is_recorded_as_failed_fetch(db, monkeypatch):
    def crawl(*_):
        raise KeyError("Destynacje")

    monkeypatch.setattr(exim, "crawl", crawl)
    assert run.main(ARGS) == 1
    saved = db.save_raw_fetch.call_args.args[3]
    assert saved["truncated"] is True and saved["fetch_error"] == "KeyError: 'Destynacje'"
    assert db.mark_parse_result.call_args.args[2] == "KeyError: 'Destynacje'"
    db.upsert_offers.assert_not_called()


def test_blocked_before_any_offer_is_not_a_successful_run(db, monkeypatch):
    class Client:
        def fetch(self, *_, **__):
            raise BlockedError("403 from x; stopping run")

    real_crawl = exim.crawl
    monkeypatch.setattr(exim, "crawl", lambda _, source, today: real_crawl(Client(), source, today))
    assert run.main(ARGS) == 1
    # The retry function looks for this text in the saved bundle to stop retrying.
    assert "403 from " in db.save_raw_fetch.call_args.args[3]["fetch_error"]
    assert db.mark_parse_result.call_args.args[2] == "nothing fetched: 403 from x; stopping run"
    db.refresh_deals.assert_not_called()


@pytest.fixture
def local_db(conn, monkeypatch):  # noqa: F811
    """main() against cfd_local, inside the test's transaction: nothing is committed."""
    monkeypatch.setattr(conn, "commit", lambda: None)
    monkeypatch.setattr(store, "connect", lambda _url: nullcontext(conn))
    conn.execute("delete from raw_fetches")
    return conn


FIXTURE = Path(__file__).parent / "fixtures" / "exim_sample.json"


def raw_rows(c) -> list[tuple]:
    return c.execute("select operator, parse_ok, parse_error, request->>'code_version' "
                     "from raw_fetches").fetchall()


def test_normal_run_writes_raw_offers_and_deals(local_db):
    version = run.code_version(load_settings().sources["exim"])
    assert run.main([*ARGS, "--from-file", str(FIXTURE)]) == 0
    assert raw_rows(local_db) == [("exim", True, None, version)]
    n = local_db.execute("select count(*) from price_snapshots s join flights f using (flight_key) "
                         "where f.operator = 'exim' and s.last_observed_at > now() - interval '1 hour'"
                         ).fetchone()[0]
    assert n == len(exim.parse(json.loads(FIXTURE.read_text(encoding="utf-8")), datetime.now(UTC)))


def test_parse_error_keeps_the_raw_row_and_exits_1(local_db, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"bundle_version": 99}), encoding="utf-8")
    assert run.main([*ARGS, "--from-file", str(bad)]) == 1
    ((operator, ok, error, _),) = raw_rows(local_db)
    assert (operator, ok) == ("exim", False) and "not a valid exim bundle" in error


def test_code_version_differs_per_source():
    sources = load_settings().sources
    assert run.code_version(sources["anex"]) == run.code_version(sources["anex"])
    assert run.code_version(sources["anex"]) != run.code_version(sources["exim"])


def test_check_anex_reports_stale_data_and_old_code(local_db):
    from check_anex import problems

    now = datetime.now(UTC)

    def fetch(hours_ago: int, version: str, response: dict) -> None:
        raw_id = store.save_raw_fetch(local_db, "anex", {"code_version": version}, response, 200,
                                      now - timedelta(hours=hours_ago))
        store.mark_parse_result(local_db, raw_id, None)

    assert len(problems(local_db, now, "new")) == 2  # never ran
    fetch(40, "old", {})
    fetch(12, "old", {"truncated": True})  # incomplete: doesn't count as fresh
    stale, old = problems(local_db, now, "new")
    assert "no complete Anex crawl" in stale and "used code old" in old
    fetch(1, "new", {})
    assert problems(local_db, now, "new") == []


def test_stale_reports_each_operator_without_a_recent_complete_crawl(local_db):
    from check_anex import stale

    now = datetime.now(UTC)

    def fetch(operator: str, hours_ago: int, response: dict, error: str | None = None) -> None:
        raw_id = store.save_raw_fetch(local_db, operator, {}, response, 200, now - timedelta(hours=hours_ago))
        store.mark_parse_result(local_db, raw_id, error)

    assert len(stale(local_db, now)) == 3  # never ran
    fetch("itaka", 29, {})
    fetch("tui", 31, {})
    fetch("tui", 1, {"truncated": True})  # incomplete: doesn't count as fresh
    fetch("exim", 31, {})
    fetch("exim", 1, {}, "unexpected shape")
    found = stale(local_db, now)
    assert len(found) == 2 and "TUI" in found[0] and "Exim" in found[1]


def test_database_size_is_reported_only_above_the_limit(local_db):
    from check_anex import too_big

    assert too_big(local_db) == []
    [found] = too_big(local_db, max_mb=0)
    assert "compact_old_prices" in found
