"""Pages across operators and routes, on synthetic rows (no database)."""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import extra_pages
from page_base import OPERATORS
from psycopg.rows import dict_row
from test_build_pages import AS_OF, row
from test_transform import D, db, flight, price  # noqa: F401  (db is a fixture)

from ingest.baggage import bag_fee

OUT = date(2027, 1, 10)


def test_bag_fee_only_tui_and_unknown_stays_unknown():
    assert [bag_fee(op, "medium") for op in ("r_pl", "itaka", "exim", "anex", "tui")] == [0, 0, 0, 0, 140]
    assert bag_fee("tui", "exotic") == 430
    # A new operator must be checked first (ingest/baggage.py), or its flights are left out of comparisons.
    assert all(bag_fee(op, "medium") is not None for op in OPERATORS)
    assert bag_fee("tui", None) is None and bag_fee("new_operator", "short") is None


def test_bag_fees_table_matches_the_amounts_on_the_pages(db):  # noqa: F811
    table = {(op, zone): fee for op, zone, fee in db.execute("select operator, zone, fee_pln from bag_fees")}
    zones = [z for (z,) in db.execute("select zone from zones")]
    for op in OPERATORS:
        assert [table.get((op, z), 0) for z in zones] == [bag_fee(op, z) for z in zones], op


def test_same_flight_compares_with_bag_and_skips_unknown_operators():
    rows = [row(OUT, "1000", op="tui"), row(OUT, "1100"), row(OUT, "1500"), row(OUT, "500", op="new_operator"),
            row(date(2027, 1, 11), "900")]  # another day: not the same flight
    [fares] = extra_pages.same_flights(rows)
    assert [(r["operator"], extra_pages.total(r)) for r in fares] == [("r_pl", 1100.0), ("tui", 1140.0)]
    assert extra_pages.gap(fares) == 40.0


def test_same_flight_page_lists_big_gaps_and_escapes_links():
    rows = [row(OUT, "1000", url="https://r.pl/x?a=1&b=2"), row(OUT, "1800", op="tui", url="javascript:alert(1)"),
            row(date(2027, 2, 1), "1000", dest="SSH", name="Szarm"), row(date(2027, 2, 1), "1050", op="exim", dest="SSH", name="Szarm")]
    html = extra_pages.render_same_flight(rows, AS_OF)
    assert html.count('<li class="offer"') == 1  # the 50 zł difference is counted but not listed
    assert "2 loty można kupić" in html and "<b>940\xa0zł</b>" in html and "w tym 140\xa0zł za bagaż" in html
    assert 'href="https://r.pl/x?a=1&amp;b=2"' in html and "javascript:" not in html


def test_same_flight_page_without_any_pair():
    assert "Dziś żaden lot" in extra_pages.render_same_flight([row(OUT, "1000")], AS_OF)


def test_shares_add_up_to_100():
    assert extra_pages.shares({"n": 3, "cheaper": 1, "similar": 1, "dearer": 1, "gone": 0}) == {
        "cheaper": 34, "similar": 33, "dearer": 33, "gone": 0}
    assert extra_pages.shares({"n": 429, "cheaper": 239, "similar": 85, "dearer": 10, "gone": 95}) == {
        "cheaper": 56, "similar": 20, "dearer": 2, "gone": 22}


def test_wait_outcomes_follow_departed_flights_and_skip_crawl_gaps(db):  # noqa: F811
    left = D - timedelta(days=1)
    ago = lambda n: left - timedelta(days=n)
    for n, last in enumerate((800, 900, 1100, None)):  # cheaper, similar, dearer, gone
        k = flight(db, n, dep=left)
        price(db, k, ago(28), 1000)
        for lead in (3, 2, 1):
            if last:
                price(db, k, ago(lead), last)
    # Not gone but renumbered: the same trip went on under a new flight number.
    old, new = flight(db, 7, dep=left), flight(db, 8, dep=left)
    db.execute("update flights set return_date = return_date + 1 where flight_key = any(%s)", ([old, new],))
    db.execute("update flights set first_seen_at = last_seen_at + interval '1 hour' where flight_key = %s", (new,))
    price(db, old, ago(28), 1000)
    price(db, new, ago(2), 1000)
    other = left - timedelta(days=20)  # nothing at all was collected in this flight's last days
    price(db, flight(db, 9, dep=other), other - timedelta(days=25), 1000)

    def rows(sql):
        with db.cursor(row_factory=dict_row) as cur:
            return [r for r in cur.execute(sql, {"as_of": D}).fetchall() if r["operator"] == "test"]

    [o] = rows(extra_pages.WAIT_OUTCOMES)
    assert (o["weeks"], o["n"]) == (4, 4)
    assert [o[k] for k, _ in extra_pages.OUTCOMES] == [1, 1, 1, 1]
    assert o["first_day"] == o["last_day"] == left
    curve = {r["lead"]: (r["n"], r["ratio"]) for r in rows(extra_pages.WAIT_CURVE)}
    assert curve[28] == (5, 1.0) and curve[1] == (3, 0.9)


def test_wait_page_hides_small_samples():
    base = {"operator": "r_pl", "weeks": 4, "cheaper": 20, "similar": 10, "dearer": 0, "gone": 10,
            "first_day": date(2026, 11, 1), "last_day": AS_OF}
    curve = [{"operator": "r_pl", "lead": n, "n": 40, "ratio": 0.5 + n / 56} for n in range(1, 29)]
    html = extra_pages.render_wait([{**base, "n": 40}, {**base, "operator": "tui", "n": 29}], curve, AS_OF)
    assert "Na 100 takich lotów 50 staniało" in html and "Za mało lotów, żeby coś powiedzieć (29)" in html
    assert "<title>1 dzień przed wylotem: r.pl 52%</title>" in html
    assert "za mało lotów, które obserwowaliśmy" in extra_pages.render_wait([], [], AS_OF)


def test_best_deals_one_per_destination_not_too_soon():
    def deal(off: float, dest: str, out: date) -> dict:
        return {"flight_key": f"r_pl|KTW|{dest}|{out}", "operator": "r_pl", "origin_name": "Katowice", "dest_iata": dest, "dest_name": dest,
                "outbound_date": out.isoformat(), "return_date": (out + timedelta(days=7)).isoformat(), "stay_days": 7,
                "discount_pct": off, "current_price": 1000.0, "baseline_used": 2000.0, "bag_fee": 0}
    soon, later = AS_OF + timedelta(days=2), AS_OF + timedelta(days=3)
    deals = [deal(20, "HRG", later), deal(60, "HRG", soon), deal(30, "HRG", later), deal(25, "SSH", later)]
    best = extra_pages.best_deals({"deals": deals}, AS_OF)
    assert [(d["dest_iata"], d["discount_pct"]) for d in best] == [("HRG", 30), ("SSH", 25)]
    assert f'href="/#lot-r_pl_KTW_HRG_{later}"' in extra_pages.render_best(best, AS_OF)
    assert "Dziś nie ma okazji" in extra_pages.render_best([], AS_OF)


def package(price: float, out: date = OUT, name: str = "Hotel") -> dict:
    return {"name": name, "place": "Egipt, Hurghada", "nights": 7, "board": "All Inclusive", "airports": ["Katowice"],
            "url": f"https://www.tui.pl/{name}", "price": price, "trip": ("KTW", "HRG", out, out + timedelta(days=7))}


def test_hotel_is_compared_with_the_cheapest_flight_with_a_bag_on_the_same_days():
    rows = [row(OUT, "1000", op="tui"), row(OUT, "1200"), row(OUT, "100", op="new_operator"),
            row(OUT + timedelta(days=1), "500")]
    packages = [package(1840, name="exactly-100-a-night"), package(1841, name="over"), package(1100, name="cheaper"),
                package(900, OUT + timedelta(days=2), "no-flight")]
    found = extra_pages.hotel_extras(rows, packages)
    assert [(x, p["name"], r["operator"]) for x, p, r in found] == [
        (-40.0, "cheaper", "tui"), (700.0, "exactly-100-a-night", "tui")]
    html = extra_pages.render_last_minute(rows, packages, AS_OF).replace("\u00a0", " ")
    assert "mamy 2 wycieczki" in html and "Tańsze niż sam lot: 1." in html
    assert "lot i hotel w TUI</small><b>1 100 zł</b><small>za osobę przy 2 dorosłych" in html  # the price is the big number, not the saving
    assert "<li>Z hotelem 40 zł mniej niż sam lot</li>" in html and "<li>Z hotelem 700 zł więcej niż sam lot</li>" in html
    assert "hotel za" not in html.lower()  # the difference is not a price
    assert "<b>1 140 zł</b> <small>w tym 140 zł za bagaż" in html


def test_last_minute_page_without_packages_says_so():
    for packages, text in ((None, "nie mamy jeszcze cen wycieczek"), ([], "każda wycieczka jest droższa")):
        html = extra_pages.render_last_minute([row(OUT, "1000")], packages, AS_OF)
        assert text in html and "/list.js" not in html


def test_tui_sample_gives_the_trip_of_each_package():
    sample = json.loads((Path(__file__).parent / "fixtures/packages_sample.json").read_text("utf-8"))["tui_lm"]
    assert [(p["trip"], p["price"]) for p in extra_pages.read_packages(sample)] == [
        (("KTW", "HRG", date(2026, 12, 31), date(2027, 1, 10)), 2805.0),
        (("WAW", "FUE", date(2026, 12, 31), date(2027, 1, 11)), float(sample["days"]["2026-12-31"]["offers"][1]["discountPerPersonPrice"]))]


def test_written_pages_have_the_sections_app_js_fills():
    pages = extra_pages.written_pages()
    assert all(f'id="{x}"' in pages["/wycieczki"] for x in ("wycieczki", "lm-status", "lm-list"))
    assert 'id="archiwum"' in pages["/archiwum"] and 'id="archive-summary"' in pages["/archiwum"]
    assert 'id="jak-liczymy"' in pages["/jak-liczymy"] and "Częste pytania" in pages["/jak-liczymy"]
    assert 'id="prywatnosc"' in pages["/jak-liczymy"] and 'id="kontakt" hidden' in pages["/jak-liczymy"]
    assert all("/app.js" in html and html.count("<h1>") == 1 for html in pages.values())
