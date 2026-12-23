"""Per-source delay override in the polite client."""

from dataclasses import replace

import pytest

from ingest.config import load_settings
from ingest.http_client import delay_range


def test_source_without_override_uses_defaults():
    s = load_settings()
    assert delay_range(s, s.sources["itaka"]) == (s.min_delay_seconds, s.max_delay_seconds)


def test_travelpayouts_has_short_delays():
    s = load_settings()
    lo, hi = delay_range(s, s.sources["travelpayouts"])
    assert 0 < lo <= hi < s.min_delay_seconds


def test_bad_override_is_rejected():
    s = load_settings()
    src = replace(s.sources["itaka"], min_delay_seconds=5.0, max_delay_seconds=1.0)
    with pytest.raises(ValueError, match="bad delay range"):
        delay_range(s, src)


def test_transient_transport_error_is_retried(monkeypatch):
    import httpx

    from ingest import http_client

    monkeypatch.setattr(http_client.time, "sleep", lambda _s: None)
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectTimeout("handshake timed out", request=request)
        return httpx.Response(200, json={"ok": True})

    s = load_settings()
    with http_client.PoliteClient(s) as c:
        c._client = httpx.Client(transport=httpx.MockTransport(handler))
        resp = c.fetch(replace(s.sources["itaka"], url="https://example.test/"))
    assert resp.json() == {"ok": True} and len(calls) == 2


def _fetch_429(monkeypatch, retry_after: str | None) -> tuple[list[float], int]:
    """Always answer 429; returns (sleeps before retries, requests sent). Expects giving up."""
    import httpx

    from ingest import http_client

    sleeps, calls = [], []
    monkeypatch.setattr(http_client.time, "sleep", sleeps.append)
    monkeypatch.setattr(http_client.random, "uniform", lambda _lo, _hi: 0)

    def handler(request):
        calls.append(request)
        return httpx.Response(429, headers={"Retry-After": retry_after} if retry_after else {})

    s = replace(load_settings(), max_retries=2)
    with http_client.PoliteClient(s) as c:
        c._client = httpx.Client(transport=httpx.MockTransport(handler))
        with pytest.raises(RuntimeError, match="giving up"):
            c.fetch(replace(s.sources["itaka"], url="https://example.test/"))
    return [x for x in sleeps if x], len(calls)


def test_no_sleep_after_the_last_attempt(monkeypatch):
    assert _fetch_429(monkeypatch, "7") == ([7, 7], 3)
    assert _fetch_429(monkeypatch, None) == ([5, 10], 3)


def test_long_retry_after_ends_the_run_instead_of_waiting_or_retrying_early(monkeypatch):
    assert _fetch_429(monkeypatch, "3600") == ([], 1)


def test_retry_after_http_date():
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    import httpx

    from ingest.http_client import _retry_after

    def wait(value: str) -> float | None:
        return _retry_after(httpx.Response(429, headers={"Retry-After": value}))

    in_a_minute = format_datetime(datetime.now(UTC) + timedelta(seconds=60), usegmt=True)
    assert wait(in_a_minute) == pytest.approx(60, abs=3)
    assert wait("Wed, 21 Oct 2015 07:28:00 GMT") == 0
    assert wait("soon") is None
