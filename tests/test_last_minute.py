"""Last-minute packages: mapping of each provider on real samples, and the "really cheaper" rule on planted data."""

import copy
import json
from contextlib import nullcontext
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_transform import D, db  # noqa: F401  (db is a fixture)

from ingest import last_minute as lm
from ingest.config import load_settings
from ingest.http_client import BlockedError
from ingest.models import ParseError
from ingest.sources import _packages, anex_lm, exim_lm, itaka_lm, r_pl_lm, sunfun_lm, tui_lm

SAMPLE = json.loads((Path(__file__).parent / "fixtures/r_pl_lm_sample.json").read_text("utf-8"))
PACKAGES = json.loads((Path(__file__).parent / "fixtures/packages_sample.json").read_text("utf-8"))
SOURCES = load_settings().sources
SOURCE = SOURCES[r_pl_lm.SOURCE]


@pytest.fixture
def bundle():
    return copy.deepcopy(SAMPLE["bundle"])


def test_parse_sample(bundle):
    offers = r_pl_lm.parse(bundle)
    assert len(offers) == 2 and len({o.key for o in offers}) == 2
    o = next(o for o in offers if o.raw["Id"] == SAMPLE["block"]["Klucz"])
    assert (o.departure, o.price) == (date(2026, 12, 24), Decimal(4633))
    assert o.key.startswith("r_pl|1352_EHU|2026-12-24|8|")


def test_parse_keeps_the_cheaper_duplicate(bundle):
    rows = bundle["days"]["2026-12-24"]["Wynik"]
    rows[1] = {**rows[0], "Cena": rows[0]["Cena"] - 100}
    assert [o.price for o in r_pl_lm.parse(bundle)] == [Decimal(rows[1]["Cena"])]


@pytest.mark.parametrize(("change", "message"), [
    (lambda d: d.update(CzyCenaZaOsobe=False), "not per person"),
    (lambda d: d.update(Count=3), "paging needed"),
    (lambda d: d["Wynik"][0].update(Cena=0), "bad price"),
    (lambda d: d["Wynik"][0].update(TerminWyjazdu="2026-12-30T00:00:00Z"), "not the day asked for"),
    (lambda d: d["Wynik"][0].pop("KluczGrupy"), "KluczGrupy"),
])
def test_unexpected_response_fails_loudly(bundle, change, message):
    change(bundle["days"]["2026-12-24"])
    with pytest.raises(ParseError, match=message):
        r_pl_lm.parse(bundle)


def test_details_and_operator_low_must_be_per_person():
    shown, low = r_pl_lm.parse_details(SAMPLE["block"])
    assert low == Decimal(4423)
    assert (shown["name"], shown["nights"]) == ("Cleopatra Luxury Resort Makadi Bay", 7)
    assert shown["airports"] and shown["url"].startswith("https://r.pl/")
    total = {**SAMPLE["block"], "Cena": {**SAMPLE["block"]["Cena"], "CzyCenaZaOsobe": False}}
    with pytest.raises(ParseError, match="not per person"):
        r_pl_lm.parse_details(total)


def test_crawl_stops_on_403_and_keeps_earlier_days(bundle):
    calls = []

    class Client:
        def fetch(self, source, payload, **_):
            calls.append(payload["Atrybuty"]["DataWylotu"])
            if len(calls) == 2:
                raise BlockedError("403 from x; stopping run")
            return SimpleNamespace(json=lambda: bundle["days"]["2026-12-24"])

    got = r_pl_lm.crawl(Client(), SOURCE, date(2026, 12, 23))  # pyright: ignore[reportArgumentType]
    assert calls == [["2026-12-24"], ["2026-12-25"]]
    assert got["truncated"] and got["stopped"] and "403" in got["fetch_error"]
    assert len(r_pl_lm.parse(got)) == 2


def test_an_odd_day_is_skipped_and_three_stop_the_crawl(bundle):
    good, odd = bundle["days"]["2026-12-24"], ParseError("page 6: offers on null")
    asked = []

    def crawl(*answers):
        asked.clear()

        def fetch_day(day):
            asked.append(day)
            answer = answers[len(asked) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer

        source = replace(SOURCE, payload={**SOURCE.payload, "horizon_days": len(answers)})
        return _packages.crawl_days(r_pl_lm.SOURCE, 1, 2, source, date(2026, 12, 23), fetch_day)

    got = crawl(good, odd, StopIteration(), good)
    assert list(got["days"]) == ["2026-12-24", "2026-12-27"] and len(asked) == 4
    assert got["truncated"] and not got["stopped"] and "2026-12-25: ParseError" in got["fetch_error"]
    got = crawl(good, odd, odd, odd, good)
    assert len(asked) == 4 and got["stopped"]


@pytest.mark.parametrize(("stopped", "refreshed"), [(False, 1), (True, 0)])
def test_deals_are_refreshed_unless_the_crawl_was_stopped(monkeypatch, bundle, stopped, refreshed):
    calls = []
    got = {**bundle, "truncated": True, "fetch_error": "x", "stopped": stopped}
    conn = SimpleNamespace(commit=lambda: None)
    monkeypatch.setattr(r_pl_lm, "crawl", lambda *_: got)
    monkeypatch.setattr(lm.store, "connect", lambda _url: nullcontext(conn))
    monkeypatch.setattr(lm.store, "save_raw_fetch", lambda *_: 1)
    monkeypatch.setattr(lm.store, "mark_parse_result", lambda *_: None)
    monkeypatch.setattr(lm, "save_prices", lambda *_: None)
    monkeypatch.setattr(lm, "refresh", lambda *a: calls.append(a) or 0)
    assert lm.main(["--database-url", "postgresql://unused"]) == 3
    assert len(calls) == refreshed


# ---------- the other providers ----------

def fake(*responses) -> tuple[Any, list[Any]]:
    """A client that gives these answers in turn and records what it was asked."""
    asked = []

    class Client:
        def fetch(self, source, payload=None, *, params=None, **_):
            asked.append(payload or dict(params or []))
            r = responses[len(asked) - 1]
            return SimpleNamespace(text=r, json=lambda: r)
    return Client(), asked


def one_day(name):
    source = SOURCES[name]
    return replace(source, payload={**source.payload, "horizon_days": 1})


@pytest.mark.parametrize(("name", "key", "price", "low", "shown"), [
    ("itaka_lm", "itaka|DJEEDEN|2027-01-07|8|Katowice|DBL.A", 1199, 1399,
     ("Hotel Eden Stars", "Tunezja, Zarzis", 7, "All inclusive", ["Katowice"])),
    ("exim_lm", "exim|422817|2026-12-31|8|KTW|DBL Standard.5", 2189, None,
     ("DJERBA SUN BEACH EX SUN CLUB", "Tunezja, Djerba, Midoun", 7, "All inclusive", ["Katowice"])),
    ("sunfun_lm", "sunfun|161868|2027-01-07|8|Warszawa|SRPV.AI", 2611, None,
     ("Albatros Aqua Park Hurghada", "Egipt, Hurghada", 7, "ALL INCLUSIVE", ["Warszawa"])),
    ("tui_lm", "tui|HRG11015|2026-12-31|10|KTW|DZZ1.A", 2805, None,
     ("Royal Lagoons Aqua Park Resort & Spa", "Egipt, Hurghada", 10, "All Inclusive", ["Katowice"])),
    ("anex_lm", "anex|2867|2027-01-05|7|Poznań|4-4.6", Decimal("1699.5"), None,
     ("Empire Hotel Aqua Park (Ex. Triton Empire Hotel Hurghada)", "Egipt, Hurghada", 7, "All Inclusive",
      ["Poznań"])),
])
def test_provider_sample(name, key, price, low, shown):
    provider: Any = lm.PROVIDERS[name]
    offers = provider.parse(PACKAGES[name])
    assert len(offers) == 2  # Itaka's coach trip and Exim's scheduled flight are left out
    o = next(o for o in offers if o.key == key)
    assert (o.price, str(o.departure)) == (price, key.split("|")[2])
    details, stated_low = provider.fetch_details(None, None, [o])[key]
    assert stated_low == low
    assert tuple(details[k] for k in ("name", "place", "nights", "board", "airports")) == shown
    assert details["url"].startswith(("https://www.", anex_lm.SITE + "?"))


@pytest.mark.parametrize(("name", "change", "message"), [
    ("itaka_lm", lambda r: r.update(currency="EUR"), "price in EUR"),
    ("itaka_lm", lambda r: r["segments"][0].update(beginDate="2027-02-01"), "departs 2027-02-01"),
    ("itaka_lm", lambda r: r.pop("participantGroups"), "participantGroups"),
    ("exim_lm", lambda r: r["tour"]["price"].update(currencyCode="CZK"), "price in CZK"),
    ("exim_lm", lambda r: r["tour"].update(rooms=[]), "unexpected shape"),
    ("sunfun_lm", lambda r: r["defaultSearchTerm"].update(currency="CZK"), "price in CZK"),
    ("sunfun_lm", lambda r: r["rooms"][0].update(variants=[]), "unexpected shape"),
    ("tui_lm", lambda r: r.update(currency="€"), "price in €"),
    ("tui_lm", lambda r: r.update(departureDate="01.01.2027"), "departs 01.01.2027"),
    ("tui_lm", lambda r: r.update(discountPerPersonPrice=""), "bad price"),
    ("tui_lm", lambda r: r.update(offerCode=r["offerCode"][:-2] + "MM"), "not a charter"),
    ("anex_lm", lambda r: r.update(currency="3"), "price in currency 3"),
    ("anex_lm", lambda r: r.update(hotel="1&x=2"), "unexpected shape"),
])
def test_provider_fails_loudly(name, change, message):
    bundle = copy.deepcopy(PACKAGES[name])
    day = next(iter(bundle["searches" if name == "anex_lm" else "days"].values()))
    change(day[{"exim_lm": "tours", "tui_lm": "offers"}[name]][0] if isinstance(day, dict) else day[0])
    with pytest.raises(ParseError, match=message):
        lm.PROVIDERS[name].parse(bundle)


@pytest.mark.parametrize(("name", "field"), [
    ("itaka_lm", "url"), ("exim_lm", "detailUrl"), ("sunfun_lm", "url"), ("tui_lm", "offerUrl")])
def test_offer_link_stays_on_the_operators_site(name, field):
    provider: Any = lm.PROVIDERS[name]
    offer = provider.parse(PACKAGES[name])[0]
    for bad in (".evil.example/x", "@evil.example/x", "https://evil.example/x"):
        with pytest.raises(ParseError, match="unexpected offer URL"):
            provider.fetch_details(None, None, [replace(offer, raw={**offer.raw, field: bad})])


def test_a_crawl_without_any_offer_is_an_error_not_an_empty_day():
    bundle = {**PACKAGES["sunfun_lm"], "days": {"2027-01-07": [], "2027-01-08": []}}
    with pytest.raises(ParseError, match="no offers in any of 2 days"):
        sunfun_lm.parse(bundle)


def itaka_page(rows, count, smart=False, day="2027-01-07"):
    query = {"queryKey": ["rates", {"rateParams": {"departureDate": {"from": day, "to": day},
                                                   "isSmart": smart}}],
             "state": {"data": {"main": {"multiRoomRates": {"ratesCount": count, "list": rows}}}}}
    data = {"props": {"pageProps": {"initialQueryState": {"queries": [query]}}}}
    # Itaka leaves out the slash after some names (those with a dot).
    links = "".join(f'<a href="/wczasy/x,{r["supplierObjectId"]}{"/" * (i % 2)}?id=1&amp;b=2">'
                    for i, r in enumerate(rows))
    return f'{links}<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def test_itaka_reads_every_page_of_a_day():
    rows = PACKAGES["itaka_lm"]["days"]["2027-01-07"]
    client, asked = fake(itaka_page(rows[:1], 16), itaka_page(rows[1:2], 16))
    got = itaka_lm.crawl(client, one_day("itaka_lm"), date(2027, 1, 6))
    assert [(a["departureDate"], a["page"]) for a in asked] == [("07.01.2027", "1"), ("07.01.2027", "2")]
    assert not got["truncated"]
    assert [r["url"] for r in got["days"]["2027-01-07"]] == [
        "/wczasy/x,DJEEDEN?id=1&b=2", "/wczasy/x,DJEBLUE?id=1&b=2"]


@pytest.mark.parametrize("page", ["<html>new site</html>", itaka_page([], 0, smart=True),
                                  itaka_page([], 0, day="2027-01-09")])
def test_itaka_stops_when_the_page_or_its_filters_change(page):
    client, asked = fake(page)
    got = itaka_lm.crawl(client, one_day("itaka_lm"), date(2027, 1, 6))
    assert got["truncated"] and "ParseError" in got["fetch_error"] and len(asked) == 1


def test_exim_day_without_flights_is_empty():
    """The site then lists later dates instead."""
    later = {"tour": {"date": {"from": "2027-01-14"}}}
    client, asked = fake({"toursCount": 218, "tours": [later]})
    got = exim_lm.crawl(client, one_day("exim_lm"), date(2027, 1, 6))
    assert got["days"] == {"2027-01-07": {"count": 0, "tours": []}} and not got["truncated"]
    assert (asked[0]["dd"], asked[0]["rd"], asked[0]["pstg"]) == ("2027-01-07", "2027-01-14", "0")


def test_sunfun_pages_and_days_without_flights():
    rows = PACKAGES["sunfun_lm"]["days"]["2027-01-07"]

    def answer(hotels, pages, error=None):
        return {"data": {"searchV3": {"error": error, "hotels": hotels, "pagination": pages}}}
    client, asked = fake(answer(rows[:1], {"pageCount": 2}), answer(rows[1:], {"pageCount": 2}))
    got = sunfun_lm.crawl(client, one_day("sunfun_lm"), date(2027, 1, 6))
    assert [a["variables"]["request"]["page"] for a in asked] == [1, 2]
    assert got["days"]["2027-01-07"] == rows
    client, _ = fake(answer([], None, "Search failed"))
    got = sunfun_lm.crawl(client, one_day("sunfun_lm"), date(2027, 1, 7))
    assert got["days"] == {"2027-01-08": []} and not got["truncated"]
    client, _ = fake(answer([], None, "Something else"))
    assert sunfun_lm.crawl(client, one_day("sunfun_lm"), date(2027, 1, 7))["truncated"]


def test_tui_asks_for_charters_of_one_day_on_one_page():
    row = PACKAGES["tui_lm"]["days"]["2026-12-31"]["offers"][0]
    offer = {**row, "breadcrumbs": [{"label": x} for x in row["place"]], "gallery": ["photo"],
             "departureFlight": {"departure": {"airportCode": row["origin"]}}}
    client, asked = fake({"pagination": {"totalResults": 1}, "offers": [offer]})
    got = tui_lm.crawl(client, one_day("tui_lm"), date(2026, 12, 30))
    assert got["days"] == {"2026-12-31": {"count": 1, "offers": [row]}} and not got["truncated"]
    assert (asked[0]["departureDateFrom"], asked[0]["departureDateTo"]) == ("31.12.2026", "31.12.2026")
    assert asked[0]["filters"] == [{"filterId": "flight_category", "selectedValues": ["GT03#TUZ-CHART"]}]
    got["days"]["2026-12-31"]["count"] = 2
    with pytest.raises(ParseError, match="got 1 of 2"):
        tui_lm.parse(got)


def anex_page(rows, pages=1):
    """The site's markup, cut to what is read."""
    trs = "".join(
        '<tr class="price_info" ' + " ".join(f'data-{a}="{r[a]}"' for a in anex_lm._ATTRS[:-2]) + ">"
        f'<td></td><td>15:05</td><td class="tour"> {r["tour"]} </td><td>{r["nights"]}</td>'
        f'<td><a href="x">{r["hotel_name"].replace(" (Hurghada)", "</a> (Hurghada)")}</td><td></td>'
        f'<td> {r["board"]} </td><td>Room <script type="text/html"><p>26 m2</p></script></td>'
        f'<td><span data-converted-price-number="{r["converted-price-number"]}" data-currency="4">3</span></td></tr>'
        for r in rows)
    pager = "".join(f'<span class="page" data-page="{n}">{n}</span>' for n in range(1, pages + 1))
    return f"samo.jQuery('#x').ehtml({json.dumps(f'<table>{trs}</table>{pager}' if rows else 'No data')});"


def test_anex_reads_every_page_and_skips_scheduled_flights():
    rows = PACKAGES["anex_lm"]["searches"]["1889.10"]
    source = one_day("anex_lm")
    source = replace(source, payload={**source.payload, "towns": {"1889": "Poznań", "1886": "Łódź"}})
    client, asked = fake(anex_page(rows[:1], 2),
                         anex_page([rows[1], {**rows[0], "tour": "POZNAN-HURGHADA (REGULAR)"}], 2),
                         anex_page([]), f'args":["{anex_lm.NO_FLIGHTS}.",""]', anex_page([]))
    got = anex_lm.crawl(client, source, date(2027, 1, 4))
    assert not got["truncated"]
    assert got["searches"] == {"1889.10": rows, "1889.9": [], "1886.10": [], "1886.9": []}
    assert [(a["TOWNFROMINC"], a["STATEINC"], a["PRICEPAGE"]) for a in asked] == [
        ("1889", "10", "1"), ("1889", "10", "2"), ("1889", "9", "1"), ("1886", "10", "1"), ("1886", "9", "1")]
    assert (asked[0]["CHECKIN_BEG"], asked[0]["CHECKIN_END"], asked[0]["FREIGHT"]) == ("20270105", "20270105", "1")


@pytest.mark.parametrize("answer", ["<html>new site</html>", 'x.ehtml("<table></table>")'])
def test_anex_stops_when_the_page_changes(answer):
    client, asked = fake(answer, answer, answer)
    got = anex_lm.crawl(client, one_day("anex_lm"), date(2027, 1, 4))
    assert got["truncated"] and got["stopped"] and "ParseError" in got["fetch_error"] and len(asked) == 3


# ---------- the rule ----------

def plant(db, key, today_price, history, departs_in=5):  # noqa: F811
    """`history`: prices of the previous days, yesterday first."""
    for i, price in enumerate([today_price, *history]):
        db.execute("insert into package_prices values (%s, %s, %s, %s)",
                   (key, D + timedelta(days=departs_in), D - timedelta(days=i), price))


@pytest.mark.parametrize(("today_price", "history", "departs_in", "is_deal"), [
    (800, [1000] * 7, 5, True),
    (850, [1000] * 7, 5, True),               # exactly 15%
    (900, [1000] * 7, 5, False),              # only 10%
    (800, [1000] * 6, 5, False),              # too little history
    (800, [1000] * 7, 14, True),
    (800, [1000] * 7, 15, False),             # not last minute
    (800, [1000] * 7, 0, False),              # leaves today
    (800, [1000] * 9 + [790], 5, False),      # was cheaper within the window
    (800, [1000] * 30 + [500], 5, True),      # cheaper, but before the window
])
def test_rule(db, today_price, history, departs_in, is_deal):  # noqa: F811
    plant(db, "test", today_price, history, departs_in)
    rows = db.execute("select * from compute_last_minute(%s) where offer_key = 'test'", (D,)).fetchall()
    assert bool(rows) is is_deal
    if today_price == 800 and is_deal:
        assert rows[0][2:8] == (800, 1000, 1000, 850, 20, min(len(history), 30))


def test_refresh_drops_offers_above_the_operators_own_low(db, bundle):  # noqa: F811
    offers = r_pl_lm.parse(bundle)
    fake, real = (next(o for o in offers if (o.raw["Id"] == SAMPLE["block"]["Klucz"]) is x)
                  for x in (True, False))
    for o in (fake, real):
        plant(db, o.key, o.price, [o.price * 2] * 7)
    real_block = {**SAMPLE["block"], "Klucz": real.raw["Id"],
                  "Cena": {"CzyCenaZaOsobe": True}}  # no operator low stated

    class Client:
        def fetch(self, source, payload, **_):
            assert len(payload["Parametry"]) == 2
            return SimpleNamespace(json=lambda: [SAMPLE["block"], real_block])

    for _ in range(2):  # a rerun replaces the day
        assert lm.refresh(db, Client(), SOURCE, offers, D) == 1  # pyright: ignore[reportArgumentType]
    rows = db.execute("select offer_key, discount_pct from last_minute_deals where as_of = %s", (D,))
    assert rows.fetchall() == [(real.key, 50)]


def test_refresh_touches_only_its_own_provider_and_departures_from_poland(db):  # noqa: F811
    offers = {n: lm.PROVIDERS[n].parse(copy.deepcopy(PACKAGES[n])) for n in ("itaka_lm", "sunfun_lm")}
    d = date(2026, 12, 30)
    abroad = offers["sunfun_lm"][1]
    abroad.raw["defaultSearchTerm"]["departureName"] = "Praga"
    for o in (x for found in offers.values() for x in found):
        for i in range(8):
            db.execute("insert into package_prices values (%s, %s, %s, %s)",
                       (o.key, o.departure, d - timedelta(days=i), o.price * (1 if i == 0 else 2)))
    client, asked = fake()
    assert lm.refresh(db, client, SOURCES["itaka_lm"], offers["itaka_lm"], d) == 2
    assert lm.refresh(db, client, SOURCES["sunfun_lm"], offers["sunfun_lm"], d) == 1
    assert not asked  # their search already has the details
    got = db.execute("select offer_key from last_minute_deals where as_of = %s order by 1", (d,)).fetchall()
    assert {k for k, in got} == {o.key for found in offers.values() for o in found} - {abroad.key}


def test_save_prices_keeps_the_latest_and_prunes_departed(db, bundle):  # noqa: F811
    offers = r_pl_lm.parse(bundle)
    lm.save_prices(db, offers, date(2026, 12, 23))
    lm.save_prices(db, offers, date(2026, 12, 23))
    count = "select count(*) from package_prices where offer_key = any(%s)"
    keys = [o.key for o in offers]
    assert db.execute(count, (keys,)).fetchone() == (2,)
    lm.save_prices(db, [], date(2026, 12, 24) + timedelta(days=lm.KEEP_DAYS + 1))
    assert db.execute(count, (keys,)).fetchone() == (0,)
