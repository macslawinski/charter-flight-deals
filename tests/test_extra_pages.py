"""Pages across operators and routes, on synthetic rows (no database)."""

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import extra_pages
from psycopg.rows import dict_row
from test_build_pages import AS_OF, row
from test_transform import D, db, flight, price  # noqa: F401  (db is a fixture)

from ingest.baggage import bag_fee

OUT = date(2027, 1, 10)


def test_bag_fee_only_tui_and_unknown_stays_unknown():
    assert [bag_fee(op, "medium") for op in ("r_pl", "itaka", "exim", "anex", "tui")] == [0, 0, 0, 0, 140]
    assert bag_fee("tui", "exotic") == 430
    assert bag_fee("tui", None) is None and bag_fee("new_operator", "short") is None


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
    assert curve[28] == (4, 1.0) and curve[1] == (3, 0.9)


def test_wait_page_hides_small_samples():
    base = {"operator": "r_pl", "weeks": 4, "cheaper": 20, "similar": 10, "dearer": 0, "gone": 10,
            "first_day": date(2026, 11, 1), "last_day": AS_OF}
    curve = [{"operator": "r_pl", "lead": n, "n": 40, "ratio": 0.5 + n / 56} for n in range(1, 29)]
    html = extra_pages.render_wait([{**base, "n": 40}, {**base, "operator": "tui", "n": 29}], curve, AS_OF)
    assert "Na 100 takich lotów 50 staniało" in html and "Za mało lotów, żeby coś powiedzieć (29)" in html
    assert "<title>1 dzień przed wylotem: r.pl 52%</title>" in html
    assert "za mało lotów, które obserwowaliśmy" in extra_pages.render_wait([], [], AS_OF)
