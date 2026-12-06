"""Exim BlueVendo HTML -> FlightOffer mapping on saved real rows (trimmed), plus the crawl request."""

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
from ingest.sources import exim

SAMPLE: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "exim_sample.json").read_text(encoding="utf-8")
)
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)
SOURCE = SourceConfig(name="exim", operator="exim", enabled=True, method="GET",
                      url="https://example.test/", payload={"adults": 1, "horizon_days": 365})

# One row as the site serves it (styles, labels and float:right markers included).
PAGE_ROW = """<ul class="content-row item-row" id='content-0'>
 <li><div class="show-xs lab">Miejsce wylotu</div><strong>Warszawa</strong><br />Polska.</li>
 <li><div class="show-xs lab">Trasa</div>Polska. - Egipt
  <div id="1_2" class="FlightInfo" ><img src="images/sys_exim/info.png" /></div>
  <div id="fd_1_2" class="FlightInfoDetails"><div class="FID_Div" style="width:401px">
   <div class="Departure">
    <div class="FID_title"><span>Wylot:&nbsp;</span><span style='color:#2a2a2a'><b>SM 3022</b></span></div>
    <div class='FID_time'><div style='float:right;'><b>13:45</b></div><div><b>08:30</b></div></div>
    <div class='FID_places'><div style='float:right;'>HRG</div><div>WAW</div></div>
    <div class='FID_dates'><div style='float:right;'>2026-12-03</div><div>2026-12-03</div></div>
   </div>
   <div class="Arrival">
    <div class="FID_title"><span>Powrót:&nbsp;</span><span><b>SM 3021</b></span></div>
    <div class='FID_time'><div style='float:right;'><b>07:30</b></div><div><b>04:00</b></div></div>
    <div class='FID_places'><div style='float:right;'>WAW</div><div>HRG</div></div>
    <div class='FID_dates'><div style='float:right;'>2026-12-10</div><div>2026-12-10</div></div>
   </div>
   <div class="Summation"><div class="SummationDiv"><span>20kg</span></div></div>
  </div></div>
 </li>
 <li><div class="show-xs lab">Cena za osobę</div>
  <div class="Price">1 099<sup> PLN</sup>&nbsp;&nbsp;</div>
  <div class="ReserveButton" flightid="1_2">Rezerwuj</div></li>
</ul>"""


def test_maps_sample_offers():
    offers = exim.parse(SAMPLE, NOW)
    assert len(offers) == 5
    o = offers[0]
    assert (o.operator, o.origin_iata, o.dest_iata) == ("exim", "WAW", "HRG")
    assert (o.outbound_date, o.return_date, o.stay_days) == (date(2026, 12, 3), date(2026, 12, 10), 7)
    assert o.price_pln == Decimal("1099.00")
    assert o.flight_key == "exim|WAW|HRG|2026-12-03|2026-12-10|SM3022/SM3021"
    assert offers[1].flight_no == "0S7101/0S7100"
    assert o.offer_url == exim.BOOKING_URL + "1286864_1286892"


def test_extract_rows_trims_to_legs_and_price():
    page = "<html>" + PAGE_ROW + PAGE_ROW.replace("1_2", "3_4") + "</html>"
    rows = exim.extract_rows(page)
    assert len(rows) == 2
    assert rows[0].startswith('<div class="Departure">') and "Summation" not in rows[0]
    assert "style=" not in rows[0] and "Miejsce wylotu" not in rows[0]
    b = {"bundle_version": 1, "operator": "exim", "passengers": 1, "rows": rows}
    o = exim.parse(b, NOW)[0]
    assert (o.origin_iata, o.dest_iata, o.price_pln) == ("WAW", "HRG", Decimal("1099.00"))


def test_row_without_detail_block_is_kept_whole_and_fails_parse():
    broken = PAGE_ROW.replace('<div class="Departure">', '<div class="Outbound">')
    rows = exim.extract_rows(broken)
    assert "Miejsce wylotu" not in rows[0] and "flightid" in rows[0]
    with pytest.raises(ParseError, match="flightid 1_2.*no Departure"):
        exim.parse({"bundle_version": 1, "operator": "exim", "passengers": 1, "rows": rows}, NOW)


def mutated(old: str, new: str) -> dict[str, Any]:
    b = copy.deepcopy(SAMPLE)
    assert old in b["rows"][0]
    b["rows"][0] = b["rows"][0].replace(old, new, 1)
    return b


def test_swapped_columns_fail_instead_of_reversing_routes():
    b = mutated("<div>HRG</div> <div>WAW</div>", "<div>WAW</div> <div>HRG</div>")
    with pytest.raises(ParseError, match="not a Polish airport"):
        exim.parse(b, NOW)


def test_open_jaw_offer_is_skipped():
    b = mutated("<div>WAW</div> <div>HRG</div>", "<div>WAW</div> <div>RMF</div>")
    assert len(exim.parse(b, NOW)) == 4


@pytest.mark.parametrize("old, new, msg", [
    ("1099<sup>", "od 1099<sup>", "no Price"),
    ("<b>SM 3022</b>", "<b>?</b>", "bad flight number"),
    ("<div>2026-12-10</div> <div>2026-12-10</div>", "<div>10.12.2026</div> <div>10.12.2026</div>",
     "bad date"),
    ("<div>2026-12-10</div> <div>2026-12-10</div>", "<div>2026-12-01</div> <div>2026-12-01</div>",
     "before outbound"),
])
def test_unexpected_shape_fails_loudly(old, new, msg):
    with pytest.raises(ParseError, match=msg):
        exim.parse(mutated(old, new), NOW)


def test_bundle_error_fails_parse():
    b = {**SAMPLE, "error": "no result rows and no 'Brak wyników' marker: layout changed?"}
    with pytest.raises(ParseError, match="layout changed"):
        exim.parse(b, NOW)


class FakeClient:
    def __init__(self, response: Any):
        self.response, self.calls = response, []

    def fetch(self, source, payload=None, *, path="", params=None):
        self.calls.append(dict(params or []))
        if isinstance(self.response, Exception):
            raise self.response
        return httpx.Response(200, text=self.response)


def test_crawl_one_request_for_the_whole_range():
    client = FakeClient("<html>" + PAGE_ROW + "</html>")
    bundle = exim.crawl(client, SOURCE, date(2026, 12, 2))
    (p,) = client.calls
    assert (p["vars[startdatefrom]"], p["vars[startdateto]"]) == ("02.12.2026", "02.12.2027")
    assert p["vars[ticketkind][]"] == "3" and p["vars[adultnum]"] == "1"
    assert bundle["error"] is None and len(exim.parse(bundle, NOW)) == 1


def test_crawl_empty_result_is_fine_but_unknown_page_is_an_error():
    ok = exim.crawl(FakeClient("<p>Brak wyników</p>"), SOURCE, date(2026, 12, 2))
    assert exim.parse(ok, NOW) == []
    bad = exim.crawl(FakeClient("<p>Przerwa techniczna</p>"), SOURCE, date(2026, 12, 2))
    with pytest.raises(ParseError, match="layout changed"):
        exim.parse(bad, NOW)


def test_crawl_fetch_error_marks_truncation():
    bundle = exim.crawl(FakeClient(BlockedError("403")), SOURCE, date(2026, 12, 2))
    assert bundle["truncated"] is True and bundle["rows"] == []
