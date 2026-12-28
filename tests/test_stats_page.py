"""Price statistics: the queries on planted prices, the pages on synthetic rows."""

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import stats_page
from psycopg.rows import dict_row
from test_build_pages import AS_OF, row
from test_transform import DEP, D, db, flight, price  # noqa: F401  (db is a fixture)

NONE: dict[str, list[dict]] = {name: [] for name in stats_page.QUERIES}


def test_queries_on_planted_prices(db):  # noqa: F811
    ago = lambda n: D - timedelta(days=n)
    cheaper, dearer, new, folded = (flight(db, n) for n in range(4))
    for key, before, now in ((cheaper, 1000, 800), (dearer, 1000, 1100)):
        price(db, key, ago(31), before)  # no crawl exactly 30 days ago
        price(db, key, ago(1), before)
        price(db, key, D, now)
    price(db, new, D, 500)  # was not on sale 30 days ago
    price(db, folded, ago(60), 2000)  # one row for three days (compact_old_prices)
    db.execute("update price_snapshots set last_observed_at = last_observed_at + interval '2 days' where flight_key = %s", (folded,))

    def rows(name):
        with db.cursor(row_factory=dict_row) as cur:
            return cur.execute(stats_page.QUERIES[name], {"as_of": D}).fetchall()

    [moved] = [r for r in rows("moved") if r["dest_iata"] == "XXL"]
    assert (moved["n"], moved["cheaper"], moved["dearer"]) == (2, 1, 1)
    history = {r["day"]: (r["low"], r["price"]) for r in rows("history") if r["dest_iata"] == "XXL"}
    assert history == {ago(60): (2000, 2000), ago(59): (2000, 2000), ago(58): (2000, 2000),
                       ago(31): (1000, 1000), ago(1): (1000, 1000), D: (500, 800)}
    today = next(r for r in rows("daily") if r["day"] == D)
    assert today["cheaper"] >= 1 and today["dearer"] >= 1  # cfd_local may hold real prices too
    db.execute("insert into deals (as_of, flight_key, current_price, baseline_avg, baseline_median, baseline_used, threshold_price, discount_pct,"
               " baseline_flights, baseline_obs, window_start, window_end) values (%s, %s, 800, 1000, 1000, 1000, 850, 20, 5, 5, %s, %s)",
               (D, cheaper, ago(30), ago(1)))
    assert [r["n"] for r in rows("deals") if r["operator"] == "test"] == [1]
    assert DEP > D


def points(op: str, days: range, value: float) -> list[dict]:
    return [{"dest_iata": "HRG", "operator": op, "day": AS_OF - timedelta(days=n), "price": value + n, "low": value} for n in days]


def test_history_breaks_at_gaps_and_adds_the_bag():
    html = stats_page.price_history(points("r_pl", range(10), 2000) + points("tui", range(8), 1000) + points("itaka", range(3), 900), "medium")
    assert "Najniższa cena w tym czasie: 1 140 zł (TUI" in html.replace("\xa0", " ")  # 1000 + 140 for the bag
    assert html.count('<line class="s-r_pl"') == 9 and "Itaka" not in html  # three days are not a history
    gap = stats_page.price_history(points("r_pl", range(4), 2000) + points("r_pl", range(6, 10), 2000), "medium")
    assert gap.count('<line class="s-r_pl"') == 6 and "brak danych" in gap
    assert stats_page.price_history([], None) == ""


def test_stats_page_lists_places_and_escapes_names():
    flights = {"hurghada-hrg": {"a": [row(date(2027, 1, 10), "1000", op="tui"), row(date(2027, 1, 11), "2000")]},
               "x-ssh": {"b": [row(date(2027, 1, 10), "900", dest="SSH", name="<b>Szarm")]}}
    daily = [{"day": AS_OF - timedelta(days=n), "cheaper": n, "dearer": 0} for n in reversed(range(8))]
    deals = [{"day": AS_OF, "operator": "r_pl", "n": 3}, {"day": AS_OF - timedelta(days=2), "operator": "tui", "n": 2}]
    html = stats_page.render_stats(flights, {**NONE, "daily": daily, "deals": deals,
                                             "moved": [{"dest_iata": "HRG", "n": 200, "cheaper": 25, "dearer": 2}]}, AS_OF).replace("\xa0", " ")
    assert "12,5% kosztuje dziś mniej, a 1,0% więcej" in html and "12,5%<small>25 z 200</small>" in html
    assert "<td>1 140 zł</td><td>1 570 zł</td><td>2</td>" in html  # TUI with its bag
    assert "&lt;b&gt;Szarm" in html and "<b>Szarm" not in html
    assert html.index("/loty-do/hurghada-hrg") < html.index("/loty-do/x-ssh")  # compared places first
    assert "NaN" not in html and 'height="-' not in html
    assert "pojawi się, gdy zbierzemy dość danych" in stats_page.render_stats(flights, NONE, AS_OF)
