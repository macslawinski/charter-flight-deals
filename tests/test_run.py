"""Run-level failure handling: whatever goes wrong while crawling leaves a raw_fetches row."""

from unittest.mock import MagicMock

import pytest

from ingest import run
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
