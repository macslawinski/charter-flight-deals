"""Pages that look across all operators and routes, written by build_pages.py next to route pages."""

from __future__ import annotations

import statistics
from collections.abc import Iterable
from datetime import date
from html import escape
from typing import Any

from export_deals import origin_name, route_slug, same_flight
from page_base import (
    MONTHS,
    SITE_URL,
    breadcrumbs,
    day,
    op_name,
    page,
    plural,
    short,
    short_link,
    stay,
    zl,
)

from ingest.baggage import CHECKED_ON, bag_fee

LIST_JS = '  <script type="module" src="/list.js"></script>\n'
SHOWN = 30  # items visible without JavaScript; list.js pages through the rest (its STEP)
MIN_GAP = 100  # zł per person: smaller differences are not worth a second website


def total(r: dict[str, Any]) -> float:
    """Price with a checked bag, so operators can be compared."""
    return float(r["price"]) + (bag_fee(r["operator"], r["zone"]) or 0)


def month_name(ym: str) -> str:
    return f"{MONTHS[int(ym[5:]) - 1]} {ym[:4]}"


def dates(r: dict[str, Any]) -> str:
    return f"{short(r['outbound_date'])} – {short(r['return_date'])} {r['return_date'].year}, {stay(r['stay_days'])}"


def select(label: str, name: str, options: Iterable[tuple[str, str]], any_label: str) -> str:
    opts = "".join(f'<option value="{escape(v)}">{escape(t)}</option>' for v, t in options)
    return (f'<label>{label}<select data-filter="{name}"><option value="">{any_label}</option>{opts}</select></label>')


def origin_select(rows: list[dict[str, Any]]) -> str:
    codes = {r["origin_iata"] for r in rows}
    return select("Wylot z", "z", sorted(((c, origin_name(c)) for c in codes), key=lambda x: x[1]), "wszystkie")


def month_select(rows: list[dict[str, Any]]) -> str:
    months = sorted({r["outbound_date"].isoformat()[:7] for r in rows})
    return select("Miesiąc wylotu", "m", [(m, month_name(m)) for m in months], "każdy")


def country_select(rows: list[dict[str, Any]]) -> str:
    return select("Kraj", "kraj", [(c, c) for c in sorted({r["dest_country"] for r in rows if r["dest_country"]})],
                  "wszystkie")


def list_block(filters: str, sorts: list[tuple[str, str]], items: list[str]) -> str:
    """Filter bar (shown by list.js), the list itself and its "show more" button."""
    opts = "".join(f'<option value="{v}">{t}</option>' for v, t in sorts)
    return f"""    <div class="toolbar" id="filters" hidden>{filters}<label>Kolejność<select id="sort">{opts}</select></label></div>
    <p class="found" id="count" aria-live="polite"></p>
    <ul class="offers" id="list">{"".join(items)}</ul>
    <button type="button" class="page-btn" id="more" hidden>Pokaż więcej</button>
"""


def same_flights(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Flights sold by two or more operators: the cheapest fare of each, cheapest operator first.
    Same flight = same airports, dates and flight numbers (operators spell airline codes differently)."""
    flights: dict[tuple[Any, ...], dict[str, dict[str, Any]]] = {}
    for r in rows:
        if not r["flight_no"] or not r["return_date"] or bag_fee(r["operator"], r["zone"]) is None:
            continue
        key = (r["origin_iata"], r["dest_iata"], r["outbound_date"], r["return_date"], same_flight(r["flight_no"]))
        ops = flights.setdefault(key, {})
        if r["operator"] not in ops or total(r) < total(ops[r["operator"]]):
            ops[r["operator"]] = r
    return [sorted(ops.values(), key=lambda r: (total(r), r["operator"])) for ops in flights.values() if len(ops) > 1]


def gap(fares: list[dict[str, Any]]) -> float:
    return total(fares[-1]) - total(fares[0])


def _fare(r: dict[str, Any], best: bool) -> str:
    # The cheapest fare always gets its link, however long (Itaka); the others only a short one.
    url = r["offer_url"] if best and str(r["offer_url"]).startswith("https://") else short_link(r)
    name = escape(op_name(r["operator"]))
    if url:
        name = f'<a href="{escape(url)}" rel="noopener" target="_blank">{name}</a>'
    fee = bag_fee(r["operator"], r["zone"])
    note = f" <small>w tym {zl(fee)} za bagaż</small>" if fee else ""
    return f'<li{" class=best" if best else ""}>{name} <b>{zl(total(r))}</b>{note}</li>'


def _same_flight_item(fares: list[dict[str, Any]], hidden: bool) -> str:
    r = fares[0]
    country = f", {escape(r['dest_country'])}" if r["dest_country"] else ""
    slug = route_slug(r["origin_iata"], r["dest_name"], r["dest_iata"])
    return (f'<li class="offer" data-z="{r["origin_iata"]}" data-kraj="{escape(r["dest_country"] or "")}" '
            f'data-m="{r["outbound_date"].isoformat()[:7]}" data-d="{r["outbound_date"].isoformat()}" '
            f'data-gap="{gap(fares):.0f}" data-cena="{total(r):.0f}"{" hidden" if hidden else ""}>'
            f'<div><h3><a href="/trasy/{slug}">{escape(origin_name(r["origin_iata"]))} – {escape(r["dest_name"])}</a>{country}</h3>'
            f'<p class="when">{dates(r)}, lot {escape(r["flight_no"].replace("/", " / "))}</p>'
            f'<ul class="fares">{"".join(_fare(f, i == 0) for i, f in enumerate(fares))}</ul></div>'
            f'<p class="gap"><small>różnica</small><b>{zl(gap(fares))}</b><small>za osobę</small></p></li>')


def render_same_flight(rows: list[dict[str, Any]], as_of: date) -> str:
    flights = same_flights(rows)
    listed = sorted((f for f in flights if gap(f) >= MIN_GAP), key=lambda f: (-gap(f), f[0]["flight_key"]))
    title = "Ten sam lot, inna cena: porównanie biur podróży | Czarterowe okazje"
    if not listed:
        summary = "Dziś żaden lot nie różni się ceną między biurami o więcej niż 100 zł."
        block = ""
    else:
        half = statistics.median(gap(f) for f in flights)
        summary = (f"Dziś ({day(as_of)}) {plural(len(flights), 'lot', 'loty', 'lotów')} można kupić w więcej niż jednym biurze. "
                   f"To ten sam samolot, te same daty i ten sam numer lotu. Połowa z nich różni się ceną o co najmniej "
                   f"<b>{zl(half)}</b> za osobę, a największa różnica to <b>{zl(gap(listed[0]))}</b>.")
        firsts = [f[0] for f in listed]
        block = list_block(origin_select(firsts) + country_select(firsts) + month_select(firsts),
                           [("gap:desc", "największa różnica"), ("cena:asc", "najniższa cena"), ("d:asc", "najbliższy wylot")],
                           [_same_flight_item(f, i >= SHOWN) for i, f in enumerate(listed)])
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), ("Ten sam lot, inna cena", "/ten-sam-lot")])}    <h1>Ten sam lot, inna cena</h1>
    <p class="lede">{summary}</p>
    <p class="meta">Porównujemy ceny za osobę w obie strony, z bagażem rejestrowanym. W TUI doliczyliśmy bagaż sami, bo biuro dodaje go dopiero przy rezerwacji
      ({zl(bag_fee("tui", "medium") or 0)}, na dalekich trasach {zl(bag_fee("tui", "exotic") or 0)}; sprawdzone {day(CHECKED_ON)}). Limit kilogramów bywa inny w każdym biurze, a ceny mogły się zmienić od ostatniego sprawdzenia.
      Pomijamy różnice mniejsze niż {zl(MIN_GAP)}.</p>
{block}  </main>
"""
    desc = (f"{plural(len(flights), 'lot czarterowy', 'loty czarterowe', 'lotów czarterowych')} w kilku biurach naraz: ten sam samolot, "
            "różne ceny. Porównanie r.pl, Itaka, TUI, Exim Tours i Anex Tour z bagażem.")
    return page(title, desc, f"{SITE_URL}/ten-sam-lot", body, LIST_JS)
