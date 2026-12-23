"""Anex SAMO ticket HTML -> FlightOffer mapping on a saved real result, plus the crawl plan."""

import copy
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from ingest.config import SourceConfig
from ingest.http_client import BlockedError
from ingest.models import ParseError
from ingest.sources import anex

SAMPLE: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "anex_sample.json").read_text(encoding="utf-8")
)
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)
SOURCE = SourceConfig(name="anex", operator="anex", enabled=True, method="GET",
                      url="https://example.test/tickets",
                      payload={"meta_url": "https://example.test/Ticket", "adults": 1,
                               "horizon_days": 60, "stays": [7, 14]})


def test_maps_sample_offers():
    offers = anex.parse(SAMPLE, NOW)
    assert len(offers) == 4
    o = offers[0]
    assert (o.operator, o.origin_iata, o.dest_iata) == ("anex", "WAW", "AYT")
    assert (o.outbound_date, o.return_date, o.stay_days) == (date(2027, 4, 10), date(2027, 4, 17), 7)
    assert o.price_pln == Decimal("1320.00")
    assert o.flight_key == "anex|WAW|AYT|2027-04-10|2027-04-17|4M872/4M871"
    assert o.offer_url is not None and "airTo=1179.5&airFrom=1885.6" in o.offer_url
    assert "CHECKIN_BEG=20270410&CHECKIN_END=20270417" in o.offer_url and "ADULT=1" in o.offer_url
    assert anex.offer_url({"source": "1885.6", "target": "x&y"}, date(2027, 4, 10), date(2027, 4, 17)) is None


def mutated(old: str, new: str) -> dict[str, Any]:
    b = copy.deepcopy(SAMPLE)
    flights = b["requests"][0]["flights"]
    assert old in flights[0]
    flights[0] = flights[0].replace(old, new, 1)
    return b


def test_open_jaw_itinerary_is_skipped():
    b = copy.deepcopy(SAMPLE)
    f = b["requests"][0]["flights"]
    i = f[0].index('class="info-block right"')  # inbound leg departs from another airport
    f[0] = f[0][:i] + f[0][i:].replace('<span class="abbr">AYT</span>', '<span class="abbr">GZP</span>', 1)
    assert len(anex.parse(b, NOW)) == 3


def test_connecting_itinerary_is_skipped():
    assert len(anex.parse(mutated('class="no-stops"', 'class="stops"'), NOW)) == 3


def test_all_skipped_is_an_error():
    b = copy.deepcopy(SAMPLE)
    b["requests"][0]["flights"] = [f.replace('class="no-stops"', 'class="x"')
                                   for f in b["requests"][0]["flights"]]
    with pytest.raises(ParseError, match="layout changed"):
        anex.parse(b, NOW)


@pytest.mark.parametrize("old, new, msg", [
    ('data-cat-currency="4"', 'data-cat-currency="1"', "bad price"),
    ('data-cat-price="1320"', 'data-cat-price="od 1320"', "bad price"),
    ("4M 872 (Y)", "? (Y)", "bad flight number"),
    ('<span class="day-date">17.04.2027</span>', '<span class="day-date">2027-04-17</span>', "bad date"),
    ('<span class="day-date">17.04.2027</span>', '<span class="day-date">01.04.2027</span>',
     "before outbound"),
    ('<span class="abbr">WAW</span>', '<span class="abbr">Warsaw</span>', "IATA"),
])
def test_unexpected_shape_fails_loudly(old, new, msg):
    with pytest.raises(ParseError, match=msg):
        anex.parse(mutated(old, new), NOW)


def test_not_an_anex_bundle_and_bundle_error():
    with pytest.raises(ParseError, match="not a valid anex bundle"):
        anex.parse({**SAMPLE, "operator": "exim"}, NOW)
    with pytest.raises(ParseError, match="boom"):
        anex.parse({**SAMPLE, "error": "boom"}, NOW)


def test_windows_cover_every_date():
    outs = [date(2026, 12, d) for d in (3, 4, 7, 8, 20)]
    centres = anex.windows(outs)
    assert centres == [date(2026, 12, 5), date(2026, 12, 10), date(2026, 12, 22)]
    assert all(any(abs((d - c).days) <= anex.DELTA for c in centres) for d in outs)


START = date(2026, 12, 2)


def bitmap(days: list[date]) -> dict[str, str]:
    bits = ["0"] * 120
    for d in days:
        bits[(d - START).days] = "2"
    return {"validDates": "".join(bits), "startDate": START.strftime("%Y%m%d")}


class FakeClient:
    def __init__(self, prices: Any):
        self.prices, self.calls = prices, []

    def fetch(self, source, payload=None, *, path="", params=None):
        self.calls.append((source.url, path, dict(params or [])))
        if path == "Sources":
            return httpx.Response(200, json={"Tickets_SOURCES": [
                {"id": "1885.6", "stateISO": "PL"}, {"id": "1176.7", "stateISO": "EGY"}]})
        if path == "Targets":
            return httpx.Response(200, json={"Tickets_TARGETS": [{"id": "1179.5"}]})
        if path == "Checkins":  # 1 Mar is beyond the 60-day horizon
            return httpx.Response(200, json={"Tickets_CHECKINS": bitmap([date(2026, 12, 10),
                                                                         date(2027, 3, 1)])})
        if path == "Checkouts":
            return httpx.Response(200, json={"Tickets_CHECKOUTS": bitmap([date(2026, 12, 19)])})
        if isinstance(self.prices, Exception):
            raise self.prices
        return httpx.Response(200, text=self.prices)


def script(flights: list[str]) -> str:
    return "<script>samo.jQuery(x).ehtml(" + json.dumps(" ".join(flights)) + ");</script>"


def test_crawl_plan_and_bundle():
    client = FakeClient(script(SAMPLE["requests"][0]["flights"]))
    bundle = anex.crawl(client, SOURCE, START)
    # one window centred on 12 Dec; only the 7-night return (19 Dec +-2) has flights back
    ((_, _, p),) = [c for c in client.calls if c[0] == SOURCE.url]
    assert (p["CHECKIN"], p["CHECKOUT"], p["CHECKIN_DELTA"], p["ADULT"]) == \
        ("20261212", "20261219", "2", "1")
    assert (p["TOWNFROMINC"], p["PORTFROMINC"], p["TOWNTOINC"], p["PORTTOINC"]) == ("1885", "6", "1179", "5")
    assert all(c[0] == "https://example.test/Ticket" for c in client.calls if c[1])
    assert [c[2]["source"] for c in client.calls if c[1] == "Targets"] == ["1885.6"]  # Polish only
    assert bundle["error"] is None and len(anex.parse(bundle, NOW)) == 4


def test_crawl_fetch_error_marks_truncation():
    bundle = anex.crawl(FakeClient(BlockedError("403")), SOURCE, START)
    assert bundle["truncated"] is True and bundle["requests"] == []


class RoutesClient(FakeClient):
    """Several destinations; PRICES of those listed in `bad` answer with an unknown page."""

    def __init__(self, targets: list[str], bad: set[str]):
        super().__init__(script(SAMPLE["requests"][0]["flights"]))
        self.targets, self.bad = targets, bad

    def fetch(self, source, payload=None, *, path="", params=None):
        resp = super().fetch(source, payload, path=path, params=params)
        if path == "Targets":
            return httpx.Response(200, json={"Tickets_TARGETS": [{"id": t} for t in self.targets]})
        if not path and dict(params or [])["TOWNTOINC"] in self.bad:
            return httpx.Response(200, text="<p>Przerwa techniczna</p>")
        return resp


def test_one_bad_route_is_skipped_and_marks_truncation():
    bundle = anex.crawl(RoutesClient(["1.5", "2.5", "3.5"], {"2"}), SOURCE, START)
    assert [r["target"] for r in bundle["requests"]] == ["1.5", "3.5"]
    assert bundle["truncated"] is True and "ehtml" in bundle["fetch_error"]
    assert bundle["error"] is None and len(anex.parse(bundle, NOW)) == 8


def test_several_bad_routes_stop_the_crawl_and_fail_parse():
    client = RoutesClient(["1.5", "2.5", "3.5", "4.5"], {"1", "2", "3", "4"})
    bundle = anex.crawl(client, SOURCE, START)
    assert len([c for c in client.calls if c[0] == SOURCE.url]) == 3
    with pytest.raises(ParseError, match="ehtml"):
        anex.parse(bundle, NOW)
