"""Pages across operators and routes, on synthetic rows (no database)."""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import extra_pages
from test_build_pages import AS_OF, row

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
