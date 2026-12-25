"""The cheapest trips across all routes and operators: by budget, and around public holidays.
Written by build_pages.py next to the pages of extra_pages.py, with the same list and filters."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from html import escape
from typing import Any

from export_deals import origin_name, route_slug
from extra_pages import (
    LIST_JS,
    SHOWN,
    country_select,
    dates,
    list_block,
    month_select,
    origin_select,
    select,
    total,
)
from leave_days import holidays, leave_days
from page_base import (
    SITE_URL,
    breadcrumbs,
    day,
    op_name,
    origin_gen,
    page,
    plural,
    short_link,
    stay,
    zl,
)

from ingest.baggage import bag_fee

BREAKS = {  # slug (stable from year to year): (name, public holidays that make it)
    "trzech-kroli": ("Trzech Króli", ["Trzech Króli"]),
    "wielkanoc": ("Wielkanoc", ["Poniedziałek Wielkanocny"]),
    "majowka": ("Majówka", ["Święto Pracy", "Święto Konstytucji 3 Maja"]),
    "boze-cialo": ("Boże Ciało", ["Boże Ciało"]),
    "sierpien": ("Długi weekend w sierpniu", ["Wniebowzięcie NMP"]),
    "wszystkich-swietych": ("Wszystkich Świętych", ["Wszystkich Świętych"]),
    "11-listopada": ("Święto Niepodległości", ["Święto Niepodległości"]),
    "boze-narodzenie": ("Boże Narodzenie", ["Wigilia", "Boże Narodzenie", "drugi dzień Bożego Narodzenia"]),
    "nowy-rok": ("Sylwester i Nowy Rok", ["Nowy Rok"]),
}
WEEKDAYS = ["w poniedziałek", "we wtorek", "w środę", "w czwartek", "w piątek"]


def leave(r: dict[str, Any]) -> int:
    return leave_days(r["outbound_date"], r["return_date"])


def leave_text(n: int) -> str:
    return plural(n, "dzień urlopu", "dni urlopu", "dni urlopu")


def best_trips(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per route and month: the cheapest trip, then dearer ones only if they take less leave.
    Cheapest first over the whole list. No sorting by date on top: nearer, dearer trips are not here."""
    groups: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        if r["return_date"]:
            groups[r["origin_iata"], r["dest_iata"], r["outbound_date"].isoformat()[:7]].append(r)
    out = []
    for g in groups.values():
        least = 999
        for r in sorted(g, key=lambda r: (total(r), leave(r), r["flight_key"])):
            if leave(r) < least:
                least = leave(r)
                out.append(r)
    return sorted(out, key=lambda r: (total(r), r["flight_key"]))


def _item(r: dict[str, Any], hidden: bool, off: list[date]) -> str:
    """`off`: holidays the page is about; the item says how much leave they save."""
    n, fee, url = leave(r), bag_fee(r["operator"], r["zone"]), short_link(r)
    saved = sum(r["outbound_date"] <= d <= r["return_date"] for d in off)
    country = f", {escape(r['dest_country'])}" if r["dest_country"] else ""
    name = escape(op_name(r["operator"]))
    if url:
        name = f'<a href="{escape(url)}" rel="noopener" target="_blank">{name}</a>'
    return (f'<li class="offer" data-group="{r["dest_iata"]}" data-z="{r["origin_iata"]}" data-m="{r["outbound_date"].isoformat()[:7]}" '
            f'data-kraj="{escape(r["dest_country"] or "")}" data-cena="{total(r):.0f}" data-urlop="{n}"{" hidden" if hidden else ""}>'
            f'<div><h3><a href="/trasy/{route_slug(r["origin_iata"], r["dest_name"], r["dest_iata"])}">{escape(r["dest_name"])}</a>{country}</h3>'
            f'<p class="when">z {escape(origin_gen(r["origin_iata"]))}, {dates(r)}</p>'
            f'<p class="fares"><span>{leave_text(n)}{f" zamiast {n + saved}" if saved else ""}</span><span>{name}</span></p></div>'
            f'<p class="gap"><small>od</small><b>{zl(total(r))}</b><small>{f"w tym {zl(fee)} za bagaż" if fee else "za osobę"}</small></p></li>')


def _block(rows: list[dict[str, Any]], off: list[date], months: bool) -> str:
    trips = best_trips(rows)
    leaves = [(str(n), f"najwyżej {leave_text(n)}") for n in sorted({leave(r) for r in trips})[:-1]]
    filters = (origin_select(trips) + (month_select(trips) if months else "") + country_select(trips)
               + '<label>Budżet na osobę<input type="number" inputmode="numeric" min="0" step="100" placeholder="np. 1500" data-filter="cena" data-op="max"></label>'
               + select("Urlop", "urlop", leaves, "bez znaczenia").replace("<select ", '<select data-op="max" ', 1))
    first: set[str] = set()  # one item per destination without JavaScript too
    items = [_item(r, r["dest_iata"] in first or len(first) >= SHOWN or bool(first.add(r["dest_iata"])), off) for r in trips]
    return list_block(filters, [("cena:asc", "najniższa cena"), ("urlop:asc", "najmniej urlopu")], items)


NOTE = """    <p class="meta">Dla każdego kierunku pokazujemy najtańszy lot, który pasuje do wyboru. Cena za osobę w obie strony, z bagażem rejestrowanym.
      Urlop liczymy dla pracy od poniedziałku do piątku, razem z dniem wylotu i powrotu. Pomijamy pobyty zbyt krótkie jak na długość lotu.</p>
"""


def render_budget(rows: list[dict[str, Any]], as_of: date) -> str:
    title, path = "Gdzie polecę za tyle, ile mam?", "/gdzie-polece"
    trips = best_trips(rows)
    if not trips:
        lede, block = "Dziś nie mamy żadnych lotów w sprzedaży.", ""
    else:
        r = trips[0]
        n = lambda limit: len({t["dest_iata"] for t in trips if total(t) <= limit})
        lede = (f"Wpisz budżet, a zobaczysz, dokąd latają czartery w tej cenie. Dziś ({day(as_of)}) do 1500 zł z bagażem polecisz w "
                f"<b>{plural(n(1500), 'miejsce', 'miejsca', 'miejsc')}</b>, a do 2500 zł w <b>{plural(n(2500), 'miejsce', 'miejsca', 'miejsc')}</b>. "
                f"Najtaniej: {escape(origin_name(r['origin_iata']))} – {escape(r['dest_name'])} za <b>{zl(total(r))}</b>.")
        block = _block(rows, [], months=True)
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), (title, path)])}    <h1>{title}</h1>
    <p class="lede">{lede}</p>
{NOTE}{block}    <p>Masz mało urlopu? Zobacz <a href="/dlugie-weekendy">loty na długie weekendy</a>.</p>
  </main>
"""
    return page("Gdzie polecieć za 1000, 1500 albo 2000 zł? Loty czarterowe z Polski | Czarterowe okazje",
                f"Wpisz budżet i lotnisko, a zobaczysz najtańsze loty czarterowe bez hotelu z pięciu biur podróży. Ceny z {day(as_of)}.",
                f"{SITE_URL}{path}", body, LIST_JS)


def next_break(names: list[str], as_of: date) -> list[date]:
    """The next occurrence that has a working day off: its holidays on Mon-Fri. Empty if none within two years."""
    for year in range(as_of.year, as_of.year + 3):
        off = sorted(d for d, name in holidays(year).items() if name in names and d.weekday() < 5)
        if off and off[-1] > as_of:
            return off
    return []


def breaks(rows: list[dict[str, Any]], as_of: date) -> list[tuple[str, str, list[date], list[dict[str, Any]]]]:
    """(slug, name, days off, trips that include at least one of them), soonest first; only those with flights."""
    out = []
    for slug, (name, names) in BREAKS.items():
        off = next_break(names, as_of)
        trips = [r for r in rows if r["return_date"] and any(r["outbound_date"] <= d <= r["return_date"] for d in off)]
        if trips:
            out.append((slug, f"{name} {off[0].year}", off, trips))
    return sorted(out, key=lambda b: b[2][0])


def _when(off: list[date]) -> str:
    return " i ".join(f"{WEEKDAYS[d.weekday()]} {day(d)}" for d in off)


def render_break(slug: str, name: str, off: list[date], rows: list[dict[str, Any]], as_of: date) -> str:
    best, least = best_trips(rows)[0], min(rows, key=lambda r: (leave(r), total(r)))
    path = f"/dlugi-weekend/{slug}"
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), ("Długie weekendy", "/dlugie-weekendy"), (name, path)])}    <p class="kicker">Loty czarterowe bez hotelu</p>
    <h1>{escape(name)}: dokąd polecieć</h1>
    <p class="lede">{'Dni wolne wypadają' if len(off) > 1 else 'Dzień wolny wypada'} {_when(off)}. Jeśli wtedy polecisz, zużyjesz mniej urlopu.
      Najtańszy wyjazd: {escape(origin_name(best['origin_iata']))} – {escape(best['dest_name'])}, {dates(best)}, za <b>{zl(total(best))}</b>.
      Najmniej urlopu: <b>{stay(leave(least))}</b> ({escape(origin_name(least['origin_iata']))} – {escape(least['dest_name'])}, {zl(total(least))}).</p>
{NOTE}{_block(rows, off, months=False)}  </main>
"""
    return page(f"{name}: loty czarterowe od {zl(total(best))} | Czarterowe okazje",
                f"Dokąd polecieć: {name}. Loty czarterowe bez hotelu z polskich lotnisk od {zl(total(best))}, już od {leave_text(leave(least))}. Ceny z {day(as_of)}.",
                f"{SITE_URL}{path}", body, LIST_JS)


def render_breaks(found: list[tuple[str, str, list[date], list[dict[str, Any]]]], as_of: date) -> str:
    items = ""
    for slug, name, off, rows in found:
        best = best_trips(rows)[0]
        items += (f'<li class="offer"><div><h2><a href="/dlugi-weekend/{slug}">{escape(name)}</a></h2>'
                  f'<p class="when">wolne {_when(off)}</p>'
                  f'<p class="fares"><span>{plural(len({r["dest_iata"] for r in rows}), "kierunek", "kierunki", "kierunków")}</span>'
                  f'<span>od {leave_text(min(leave(r) for r in rows))}</span></p></div>'
                  f'<p class="gap"><small>od</small><b>{zl(total(best))}</b><small>za osobę</small></p></li>')
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), ("Długie weekendy", "/dlugie-weekendy")])}    <p class="kicker">Loty czarterowe bez hotelu</p>
    <h1>Długie weekendy: więcej wyjazdu, mniej urlopu</h1>
    <p class="lede">{"Wyjazdy, w których wypada dzień ustawowo wolny od pracy. Pokazujemy tylko święta od poniedziałku do piątku, na które są już loty w sprzedaży."
                     if items else "Na najbliższe święta nie ma jeszcze lotów w sprzedaży."}</p>
    <ul class="offers">{items}</ul>
  </main>
"""
    return page("Długie weekendy: loty czarterowe z Polski | Czarterowe okazje",
                f"Majówka, Boże Ciało i inne długie weekendy: najtańsze loty czarterowe bez hotelu i ile urlopu na nie potrzeba. Ceny z {day(as_of)}.",
                f"{SITE_URL}/dlugie-weekendy", body)


def trip_pages(rows: list[dict[str, Any]], as_of: date) -> dict[str, str]:
    """Path -> HTML. Prices include a bag, so a flight whose bag fee is unknown would look too cheap."""
    rows = [r for r in rows if bag_fee(r["operator"], r["zone"]) is not None]
    found = breaks(rows, as_of)
    return {"/gdzie-polece": render_budget(rows, as_of), "/dlugie-weekendy": render_breaks(found, as_of),
            **{f"/dlugi-weekend/{slug}": render_break(slug, name, off, trips, as_of) for slug, name, off, trips in found}}
