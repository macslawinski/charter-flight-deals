"""Budget page and long weekends, on synthetic rows (no database)."""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import page_base
import trip_pages
from test_build_pages import AS_OF, row

THU = date(2027, 5, 20)  # a week later is Corpus Christi


def test_best_trips_keep_dearer_ones_only_when_they_take_less_leave():
    mon, sat = date(2027, 2, 1), date(2027, 2, 6)  # 7 days from Monday: 6 days of leave, from Saturday: 5
    rows = [row(mon, "1000"), row(mon, "1200"), row(sat, "1100"), row(date(2027, 3, 6), "3000"),
            row(sat, "1090", op="tui")]  # 1230 with a bag
    assert [(float(r["price"]), trip_pages.leave(r)) for r in trip_pages.best_trips(rows)] == [
        (1000.0, 6), (1100.0, 5), (3000.0, 5)]


def test_next_break_skips_weekends_and_past_years():
    names = lambda slug: trip_pages.BREAKS[slug][1]
    assert trip_pages.next_break(names("majowka"), AS_OF) == [date(2027, 5, 3)]  # 1 May 2027 is a Saturday
    assert trip_pages.next_break(names("sierpien"), AS_OF) == [date(2028, 8, 15)]  # Sunday in 2027
    assert trip_pages.next_break(names("boze-narodzenie"), date(2026, 12, 23)) == [date(2026, 12, 24), date(2026, 12, 25)]
    assert trip_pages.next_break(names("nowy-rok"), date(2026, 12, 23)) == [date(2027, 1, 1)]


def test_break_page_lists_only_trips_with_the_day_off():
    rows = [row(THU, "1500", url="https://r.pl/x?a=1&b=2"), row(date(2027, 5, 28), "900")]  # the second leaves a day late
    [(slug, name, off, trips)] = trip_pages.breaks(rows, AS_OF)
    assert (slug, name, off, len(trips)) == ("boze-cialo", "Boże Ciało 2027", [date(2027, 5, 27)], 1)
    html = trip_pages.render_break(slug, name, off, trips, AS_OF)
    assert "w czwartek 27 maja 2027" in html and "5 dni urlopu zamiast 6" in html
    assert 'href="https://r.pl/x?a=1&amp;b=2"' in html and html.count('<li class="offer"') == 1
    assert 'href="/dlugi-weekend/boze-cialo"' in trip_pages.trip_pages(rows, AS_OF)["/dlugie-weekendy"]


def test_budget_page_shows_one_item_per_destination_and_survives_no_flights():
    rows = [row(THU, "1000"), {**row(THU, "1400"), "origin_iata": "WAW"}, row(THU, "2000", dest="SSH", name="Szarm")]
    html = trip_pages.render_budget(rows, AS_OF)
    assert "do 1500 zł z bagażem polecisz w <b>1 miejsce</b>" in html and "2500 zł w <b>2 miejsca</b>" in html
    assert html.count('<li class="offer"') == 3 and html.count(" hidden><div>") == 1
    assert "nie mamy żadnych lotów" in trip_pages.render_budget([], AS_OF)
    unknown_bag = {**row(THU, "100", op="tui"), "zone": None}  # must not pass for a price with a bag
    assert trip_pages.trip_pages([*rows, unknown_bag], AS_OF) == trip_pages.trip_pages(rows, AS_OF)


def test_home_page_menu_has_every_page_of_the_generated_menu():
    home = (Path(__file__).resolve().parent.parent / "web" / "public" / "index.html").read_text(encoding="utf-8")
    menu = page_base.page("t", "d", "c", "").split('aria-label="Sekcje">')[1].split("</nav>")[0]
    links = [a.split("</a>")[0] for a in menu.split('<a href="')[1:]]
    assert len(links) == 10 and all(f'<a href="{a}</a>' in home for a in links if not a.startswith('/"'))
