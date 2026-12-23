"""TUI charter JSON -> FlightOffer mapping on a saved real response (trimmed), plus crawl paging."""

import copy
import dataclasses
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest

from ingest.config import SourceConfig
from ingest.http_client import BlockedError, RequestCapReached
from ingest.models import ParseError
from ingest.sources import tui

SAMPLE: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "tui_sample.json").read_text(encoding="utf-8")
)
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)
SOURCE = SourceConfig(name="tui", operator="tui", enabled=True, method="POST",
                      url="https://example.test/",
                      payload={"adults": 1, "origins": ["WAW", "KTW"]})


def test_maps_sample_offers():
    offers = tui.parse(SAMPLE, NOW)
    assert len(offers) == 5
    o = offers[0]
    assert (o.operator, o.origin_iata, o.dest_iata) == ("tui", "WAW", "AYT")
    assert (o.outbound_date, o.return_date, o.stay_days) == (date(2026, 12, 5), date(2026, 12, 12), 7)
    assert o.price_pln == Decimal("700.00")
    assert o.flight_key == "tui|WAW|AYT|2026-12-05|2026-12-12|LO6341/LO6342"
    assert {x.origin_iata for x in offers} == {"WAW", "KTW"}
    assert offers[-1].flight_no == "ENT7019/ENT7020"


@pytest.mark.parametrize("text, value", [("700", "700.00"), ("1190", "1190.00"), ("999,50", "999.50")])
def test_parse_price(text, value):
    assert tui.parse_price(text, "$") == Decimal(value)


@pytest.mark.parametrize("bad", ["", "0", "1 190", "1190 zł", 1190, None, "-5"])
def test_parse_price_rejects(bad):
    with pytest.raises(ParseError):
        tui.parse_price(bad, "$")


def first_offer(b: dict[str, Any]) -> dict[str, Any]:
    return b["pages"][0]["offers"][0]


def test_open_jaw_offer_is_skipped():
    b = copy.deepcopy(SAMPLE)
    first_offer(b)["returnFlight"]["departure"]["airportCode"] = "GZP"
    assert len(tui.parse(b, NOW)) == 4


def test_one_way_offer_has_no_return_date():
    b = copy.deepcopy(SAMPLE)
    del first_offer(b)["returnFlight"]
    o = tui.parse(b, NOW)[0]
    assert o.return_date is None and o.flight_no == "LO6341"


@pytest.mark.parametrize("mutate, msg", [
    (lambda o: o["price"].update(currency="EUR"), "currency"),
    (lambda o: o["price"].pop("discountPerPersonPrice"), "discountPerPersonPrice"),
    (lambda o: o["departureFlight"]["departure"].update(date="2026-12-05"), "bad date"),
    (lambda o: o["departureFlight"]["arrival"].update(airportCode="Antalya"), "IATA"),
    (lambda o: o["participants"].update(numberOfAdults=2), "adults"),
    (lambda o: o["returnFlight"]["departure"].update(date="01.12.2026"), "before outbound"),
])
def test_unexpected_shape_fails_loudly(mutate, msg):
    b = copy.deepcopy(SAMPLE)
    mutate(first_offer(b))
    with pytest.raises(ParseError, match=msg):
        tui.parse(b, NOW)


def test_one_error_page_is_skipped_but_only_error_pages_fail():
    b = copy.deepcopy(SAMPLE)
    b["pages"].append({"origin": "WRO", "error": "totalResults 1500 at the 1500 cap"})
    assert len(tui.parse(b, NOW)) == 5
    b["pages"] = b["pages"][-1:]
    with pytest.raises(ParseError, match="1 of 1 origins failed, first WRO"):
        tui.parse(b, NOW)


class FakeClient:
    """Serves offers per origin; `responses` overrides an origin with an exception or raw object."""

    def __init__(self, by_origin: dict[str, list[Any]], cap: int = 100,
                 responses: dict[str, Any] | None = None, total: int | None = None):
        self.by_origin, self.cap, self.responses, self.total = by_origin, cap, responses or {}, total
        self.calls: list[dict[str, Any]] = []

    def fetch(self, source, payload=None, *, path="", params=None):
        assert payload is not None
        if len(self.calls) >= self.cap:
            raise RequestCapReached("cap")
        self.calls.append(payload)
        origin = payload["departuresCodes"][0]
        special = self.responses.get(origin)
        if isinstance(special, Exception):
            raise special
        if special is not None:
            return httpx.Response(200, json=special)
        items = self.by_origin.get(origin, [])
        total = self.total if self.total is not None else len(items)
        return httpx.Response(200, json={
            "pagination": {"page": 0, "pageSize": 1500, "totalResults": total, "pagesCount": 1},
            "offers": items})


def sample_offers() -> dict[str, list[Any]]:
    return {p["origin"]: p["offers"] for p in SAMPLE["pages"]}


def test_crawl_one_request_per_origin():
    client = FakeClient(sample_offers())
    bundle = tui.crawl(client, SOURCE, date(2026, 12, 2))
    assert [c["departuresCodes"] for c in client.calls] == [["WAW"], ["KTW"]]
    assert all(c["metaData"] == {"page": 0, "pageSize": 1500, "sorting": "price"}
               and c["numberOfAdults"] == 1 and c["destinationsCodes"] == [] for c in client.calls)
    assert bundle["truncated"] is False and bundle["passengers"] == 1
    assert len(tui.parse(bundle, NOW)) == 5


def test_result_cap_is_an_error():
    bundle = tui.crawl(FakeClient(sample_offers(), total=1500), SOURCE, date(2026, 12, 2))
    assert "cap" in bundle["pages"][-1]["error"]
    with pytest.raises(ParseError, match="cap"):
        tui.parse(bundle, NOW)


def test_one_origin_with_changed_shape_keeps_the_others():
    client = FakeClient(sample_offers(), responses={"WAW": {"results": []}})
    bundle = tui.crawl(client, SOURCE, date(2026, 12, 2))
    assert bundle["truncated"] is True and bundle["fetch_error"].startswith("WAW: unexpected shape")
    assert {o.origin_iata for o in tui.parse(bundle, NOW)} == {"KTW"}


def test_changed_shape_everywhere_stops_crawl():
    source = dataclasses.replace(SOURCE, payload={**SOURCE.payload, "origins": list("ABCDE")})
    client = FakeClient({}, responses={o: {"results": []} for o in "ABCDE"})
    bundle = tui.crawl(client, source, date(2026, 12, 2))
    assert len(client.calls) == 3
    with pytest.raises(ParseError, match="unexpected shape"):
        tui.parse(bundle, NOW)


@pytest.mark.parametrize(("total", "ok"), [(105, True), (106, False)])
def test_fewer_offers_than_reported(total, ok):
    # The API is routinely 1-2 short; far fewer means the page size was reduced.
    client = FakeClient({"WAW": [{}] * 100}, total=total)
    source = dataclasses.replace(SOURCE, payload={**SOURCE.payload, "origins": ["WAW"]})
    assert tui.crawl(client, source, date(2026, 12, 2))["truncated"] is not ok


@pytest.mark.parametrize("error", [
    BlockedError("403 from x; stopping run"),
    RuntimeError("giving up on x after 5 attempts"),
    httpx.ConnectTimeout("timeout"),
])
def test_fetch_error_keeps_pages_already_fetched(error):
    client = FakeClient(sample_offers(), responses={"KTW": error})
    bundle = tui.crawl(client, SOURCE, date(2026, 12, 2))
    assert bundle["truncated"] is True and bundle["fetch_error"].startswith("KTW:")
    assert len(tui.parse(bundle, NOW)) == 3


def test_request_cap_marks_truncation():
    bundle = tui.crawl(FakeClient(sample_offers(), cap=1), SOURCE, date(2026, 12, 2))
    assert bundle["truncated"] is True and len(tui.parse(bundle, NOW)) == 3


def test_not_a_tui_bundle():
    with pytest.raises(ParseError, match="not a valid tui bundle"):
        tui.parse({"bundle_version": 1, "operator": "itaka", "pages": []}, NOW)


def test_offer_url_only_from_tui():
    data = copy.deepcopy(SAMPLE)
    first = data["pages"][0]["offers"][0]
    first["checkoutUrl"] = "https://www.tui.pl/pz/rezerwacja/X1?promoted=false"
    assert tui.parse(data, NOW)[0].offer_url == "https://www.tui.pl/pz/rezerwacja/X1?promoted=false"
    first["checkoutUrl"] = "https://evil.test/x"
    assert tui.parse(data, NOW)[0].offer_url is None
