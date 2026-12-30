"""Pages that look across all operators and routes, written by build_pages.py next to route pages."""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable
from datetime import date, timedelta
from html import escape
from itertools import pairwise
from pathlib import Path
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
from ingest.sources import tui_lm

LIST_JS = '  <script type="module" src="/list.js"></script>\n'
APP_JS = '  <script type="module" src="/app.js"></script>\n'
PAGES = Path(__file__).resolve().parent.parent / "web" / "pages"  # hand-written page bodies, filled in by app.js
SHOWN = 30  # items visible at first; list.js pages through the rest
SHOWN_HOTELS = 10  # fewer: another list follows on the same page
MIN_GAP = 100  # zł per person: smaller differences are not worth a second website
MAX_PER_NIGHT = 100  # zł per person: what a hotel may add to the price of the flight to be listed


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


def list_block(filters: str, sorts: list[tuple[str, str]], items: list[str], step: int = SHOWN) -> str:
    """Filter bar (shown by list.js), the list itself and its "show more" button."""
    opts = "".join(f'<option value="{v}">{t}</option>' for v, t in sorts)
    return f"""    <div class="toolbar" id="filters" hidden>{filters}<label>Kolejność<select id="sort">{opts}</select></label></div>
    <p class="found" id="count" aria-live="polite"></p>
    <ul class="offers" id="list" data-step="{step}">{"".join(items)}</ul>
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


def _bag_note(r: dict[str, Any]) -> str:
    fee = bag_fee(r["operator"], r["zone"])
    return f" <small>w tym {zl(fee)} za bagaż</small>" if fee else ""


def _fare(r: dict[str, Any], best: bool) -> str:
    # The cheapest fare always gets its link, however long (Itaka); the others only a short one.
    url = r["offer_url"] if best and str(r["offer_url"]).startswith("https://") else short_link(r)
    name = escape(op_name(r["operator"]))
    if url:
        name = f'<a href="{escape(url)}" rel="noopener" target="_blank">{name}</a>'
    return f'<li{" class=best" if best else ""}>{name} <b>{zl(total(r))}</b>{_bag_note(r)}</li>'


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


# ---------- flight + hotel for (almost) the price of the flight, and the other hand-written pages ----------

# Only TUI: its site says a charter package includes a checked bag (6 destinations checked on 2026-12-24), like
# the flight prices it is compared with. Exim does not say it for charters, the others give no airport codes.
PACKAGES = """
select response from raw_fetches
where operator = 'tui_lm' and parse_ok and (fetched_at at time zone 'Europe/Warsaw')::date = %(as_of)s
order by fetched_at desc limit 1
"""


def read_packages(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**tui_lm._details(o.raw)[0], "trip": tui_lm.trip(o), "price": float(o.price)}
            for o in tui_lm.parse(bundle)]


def hotel_extras(rows: list[dict[str, Any]], packages: list[dict[str, Any]],
                 ) -> list[tuple[float, dict[str, Any], dict[str, Any]]]:
    """(what the hotel adds, package, cheapest flight alone at any operator on the same days), cheapest first."""
    flights: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in rows:
        if r["return_date"] and bag_fee(r["operator"], r["zone"]) is not None:
            key = (r["origin_iata"], r["dest_iata"], r["outbound_date"], r["return_date"])
            if key not in flights or total(r) < total(flights[key]):
                flights[key] = r
    found = [(p["price"] - total(flights[p["trip"]]), p, flights[p["trip"]]) for p in packages if p["trip"] in flights]
    return sorted((x for x in found if x[0] <= MAX_PER_NIGHT * x[1]["nights"]),
                  key=lambda x: (x[0], x[1]["price"], x[1]["url"]))


def _hotel_item(rank: int, extra: float, p: dict[str, Any], r: dict[str, Any]) -> str:
    nights = plural(p["nights"], "noc", "noce", "nocy")
    # The hotel cannot be bought for the difference, so never word it as a price ("hotel za 79 zł").
    hotel = f"Z hotelem {zl(abs(extra))} {'mniej' if extra < 0 else 'więcej'} niż sam lot"
    return (f'<li class="offer" data-z="{r["origin_iata"]}" data-kraj="{escape(r["dest_country"] or "")}" data-rank="{rank}" '
            f'data-d="{r["outbound_date"].isoformat()}" data-cena="{p["price"]:.0f}"{" hidden" if rank >= SHOWN_HOTELS else ""}>'
            f'<div><h3><a href="{escape(p["url"])}" rel="noopener" target="_blank">{escape(p["name"])}</a>, {escape(p["place"])}</h3>'
            f'<p class="when">Wylot z: {escape(origin_name(r["origin_iata"]))}, {short(r["outbound_date"])} – {short(r["return_date"])} '
            f'{r["return_date"].year}, {nights}, {escape(p["board"])}</p>'
            f'<ul class="fares"><li>Najtańszy sam lot: {escape(op_name(r["operator"]))} <b>{zl(total(r))}</b>{_bag_note(r)}</li>'
            f'<li>{hotel}</li></ul></div>'
            f'<p class="gap"><small>lot i hotel w TUI</small><b>{zl(p["price"])}</b><small>za osobę przy 2 dorosłych</small></p></li>')


def render_last_minute(rows: list[dict[str, Any]], packages: list[dict[str, Any]] | None, as_of: date) -> str:
    """`packages`: from read_packages, None = no crawl today."""
    found = hotel_extras(rows, packages or [])
    if packages is None:
        summary = "Dziś nie mamy jeszcze cen wycieczek, więc nie ma czego porównać."
    elif not found:
        summary = f"Dziś każda wycieczka jest droższa od samego lotu o ponad {zl(MAX_PER_NIGHT)} za noc."
    else:
        cheaper = sum(x[0] < 0 for x in found)
        summary = (f"Dziś ({day(as_of)}) mamy {plural(len(found), 'wycieczkę', 'wycieczki', 'wycieczek')}, "
                   f"{'która kosztuje' if len(found) == 1 else 'które kosztują'} najwyżej o {zl(MAX_PER_NIGHT)} za noc więcej niż sam lot "
                   "w tych samych dniach. Duża cena na karcie to całość: lot i hotel."
                   + (f" <b>Tańsze niż sam lot: {cheaper}.</b>" if cheaper else ""))
    flights = [r for _, _, r in found]
    block = list_block(origin_select(flights) + country_select(flights),
                       [("rank:asc", "najbliżej ceny lotu"), ("cena:asc", "najniższa cena"), ("d:asc", "najbliższy wylot")],
                       [_hotel_item(i, *x) for i, x in enumerate(found)], SHOWN_HOTELS) if found else ""
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), ("Last minute z hotelem", "/last-minute")])}    <h1>Last minute z hotelem</h1>
    <h2>Lot z hotelem niewiele droższy niż sam lot</h2>
    <p class="lede">{summary}</p>
    <p class="meta">Porównujemy wycieczki TUI (czarter i hotel, wylot w ciągu 3 tygodni) z najtańszym samym lotem we wszystkich naszych biurach:
      to samo lotnisko, ten sam kierunek, te same dni wylotu i powrotu. Obie ceny są z bagażem rejestrowanym, ale limit kilogramów bywa inny.
      Cena wycieczki to połowa rachunku dla 2 dorosłych; TUI czasem pokazuje wyższą „za osobę”, bo druga osoba płaci mniej.
      Przejazd z lotniska do hotelu jest zwykle dodatkowo płatny. Ceny mogły się zmienić od ostatniego sprawdzenia.</p>
    <p class="meta">Szukasz obniżek? Zobacz <a href="/wycieczki">wycieczki, które naprawdę staniały</a>.</p>
{block}  </main>
"""
    return page("Last minute z hotelem: cena całości i samego lotu | Czarterowe okazje",
                "Wycieczki last minute niewiele droższe niż sam lot czarterowy w tych samych dniach.",
                f"{SITE_URL}/last-minute", body, LIST_JS if found else "")


def written_pages() -> dict[str, str]:
    """The pages written by hand in web/pages/; app.js fills in today's numbers."""
    texts = {
        "wycieczki": ("Wycieczki, które naprawdę staniały", "Wycieczki z przelotem z Polski, które kosztują co najmniej 15% mniej niż średnia cena tej samej oferty."),
        "archiwum": ("Archiwum okazji", "Okazje na loty czarterowe, które już się skończyły, i co stało się potem z ich ceną."),
        "jak-liczymy": ("Jak liczymy", "Jak sprawdzamy, czy lot czarterowy jest naprawdę tańszy niż zwykle, przykład krok po kroku i częste pytania."),
    }
    return {f"/{name}": page(f"{title} | Czarterowe okazje", desc, f"{SITE_URL}/{name}",
                             f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), (title, f"/{name}")])}{(PAGES / f"{name}.html").read_text(encoding="utf-8")}  </main>
""", APP_JS) for name, (title, desc) in texts.items()}


# ---------- buy now or wait: flights that have already left, followed to their last days on sale ----------

# Only flights whose operator was crawled on each of the last three days before departure: a gap in
# our data must not look like a sold-out flight (Itaka, November 2026).
_DEPARTED = """
with crawled as materialized (
    select distinct f.operator, s.snapshot_date from price_snapshots s join flights f using (flight_key)
    where s.snapshot_date >= %(as_of)s - 63
),
departed as materialized (
    select e.flight_key, e.operator, e.outbound_date
    from eligible_flights e
    join crawled c on c.operator = e.operator
                  and c.snapshot_date between e.outbound_date - 3 and e.outbound_date - 1
    where e.outbound_date between %(as_of)s - 60 and %(as_of)s
    group by e.flight_key, e.operator, e.outbound_date
    having count(*) = 3
),
seen as materialized (
    select d.*, d.outbound_date - s.snapshot_date as lead, s.price_last::float as price
    from departed d
    join price_snapshots s on s.flight_key = d.flight_key
                          and s.snapshot_date between d.outbound_date - 28 and d.outbound_date - 1
),
followed as (  -- price about `weeks` before departure and the last price in the final three days
    select operator, flight_key, outbound_date, weeks,
           (array_agg(price order by lead desc) filter (where lead between lo and hi))[1] as p0,
           (array_agg(price order by lead) filter (where lead <= 3))[1]                  as p1
    from seen cross join (values (4, 22, 28), (2, 13, 15), (1, 6, 8)) w(weeks, lo, hi)
    group by operator, flight_key, outbound_date, weeks
)
"""
# Not gone: the operator changed the flight number, so the same trip went on under a new flight_key.
_RENUMBERED = """
    select old.flight_key from departed d join flights old using (flight_key)
    join flights new on (new.operator, new.origin_iata, new.dest_iata, new.outbound_date, new.return_date)
                      = (old.operator, old.origin_iata, old.dest_iata, old.outbound_date, old.return_date)
                    and new.first_seen_at > old.last_seen_at
    join price_snapshots s on s.flight_key = new.flight_key
                          and s.snapshot_date between new.outbound_date - 3 and new.outbound_date - 1
"""
WAIT_OUTCOMES = _DEPARTED + """
select operator, weeks, count(*) as n,
       count(*) filter (where p1 <= p0 * (1 - discount_threshold))             as cheaper,
       count(*) filter (where p1 > p0 * (1 - discount_threshold) and p1 <= p0) as similar,
       count(*) filter (where p1 > p0)                                         as dearer,
       count(*) filter (where p1 is null)                                      as gone,
       min(outbound_date) as first_day, max(outbound_date) as last_day
from followed cross join pipeline_params
where p0 is not null and (p1 is not null or flight_key not in (""" + _RENUMBERED + """))
group by operator, weeks order by operator, weeks desc
"""
WAIT_CURVE = _DEPARTED + """
select s.operator, s.lead, count(*) as n,
       percentile_cont(0.5) within group (order by s.price / f.p0) as ratio
from seen s join followed f on f.flight_key = s.flight_key and f.weeks = 4 and f.p0 is not null
group by s.operator, s.lead order by s.operator, s.lead desc
"""
MIN_FOLLOWED = 30  # fewer flights say nothing about the next one
OUTCOMES = [("cheaper", "staniał o co najmniej 15%"), ("similar", "bez zmian albo mniej niż 15% taniej"),
            ("dearer", "podrożał"), ("gone", "zniknął z oferty")]
WEEKS = {4: "4 tygodnie", 2: "2 tygodnie", 1: "tydzień"}


def shares(o: dict[str, Any]) -> dict[str, int]:
    """Whole percentages that add up to 100 (largest remainder)."""
    exact = {k: 100 * o[k] / o["n"] for k, _ in OUTCOMES}
    out = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: out[k] - exact[k])[:100 - sum(out.values())]:
        out[k] += 1
    return out


def _outcome_bar(o: dict[str, Any]) -> str:
    x, parts = 0, []
    for key, label in OUTCOMES:
        pct = shares(o)[key]
        if pct:
            parts.append(f'<rect class="o-{key}" x="{x}%" width="{pct}%" height="28"><title>{label}: {pct}%</title></rect>')
            if pct >= 8:
                parts.append(f'<text class="o-{key}" x="{x + pct / 2}%" y="19" text-anchor="middle">{pct}%</text>')
        x += pct
    return f'<svg class="outcome" width="100%" height="28" aria-hidden="true">{"".join(parts)}</svg>'


def _curve(points: list[dict[str, Any]]) -> str:
    """Median price against the price four weeks before departure, one line per operator. Percent
    coordinates instead of a viewBox keep the text size on phones; short labels sit outside the plot."""
    lines = {op: {p["lead"]: p["ratio"] for p in points if p["operator"] == op and p["n"] >= MIN_FOLLOWED}
             for op in dict.fromkeys(p["operator"] for p in points)}
    lines = {op: r for op, r in lines.items() if 1 in r and len(r) >= 20}
    if not lines:
        return ""
    values = [v for r in lines.values() for v in r.values()]
    lo, hi, height = min(0.4, int(min(values) * 10) / 10), max(1.0, max(values)), 220
    x = lambda lead: f"{(28 - lead) / 27 * 100:.2f}%"
    y = lambda v: round(10 + (hi - v) / (hi - lo) * (height - 20), 1)
    grid = "".join(f'<line class="grid" x1="0" x2="100%" y1="{y(t / 10)}" y2="{y(t / 10)}"/>'
                   f'<text class="tick" x="-8" y="{y(t / 10) + 4}" text-anchor="end">{t * 10}%</text>'
                   for t in range(2, 13, 2) if lo <= t / 10 <= hi)
    days = "".join(f'<text class="tick" x="{x(lead)}" y="{height + 16}" text-anchor="{a}">{t}</text>'
                   for lead, t, a in ((28, "28 dni przed", "start"), (14, "14", "middle"), (7, "7", "middle"), (1, "1", "end")))
    drawn, label_y = "", 0.0
    for op, r in sorted(lines.items(), key=lambda kv: -kv[1][1]):  # top line first, labels 16 px apart
        leads = sorted(r, reverse=True)
        drawn += "".join(f'<line class="s-{op}" x1="{x(a)}" y1="{y(r[a])}" x2="{x(b)}" y2="{y(r[b])}"/>'
                         for a, b in pairwise(leads) if a - b <= 2)
        label_y = max(y(r[1]) + 4, label_y + 16)
        drawn += f'<circle class="s-{op}" cx="100%" cy="{y(r[1])}" r="4"/><text class="name" x="100%" dx="10" y="{label_y}">{op_name(op)} {r[1]:.0%}</text>'
    hits = "".join(
        f'<rect class="hit" x="{(28 - lead - 0.5) / 27 * 100:.2f}%" width="{100 / 27:.2f}%" height="{height}"><title>'
        f'{plural(lead, "dzień", "dni", "dni")} przed wylotem: '
        + ", ".join(f"{op_name(op)} {r[lead]:.0%}" for op, r in lines.items() if lead in r) + "</title></rect>"
        for lead in range(28, 0, -1))
    rows = "".join(f"<tr><td>{lead}</td>" + "".join(f"<td>{f'{r[lead]:.0%}' if lead in r else '–'}</td>" for r in lines.values()) + "</tr>"
                   for lead in (28, 21, 14, 10, 7, 5, 3, 1))
    legend = "".join(f'<span><svg width="18" height="10" aria-hidden="true"><line class="s-{op}" x1="0" x2="18" y1="5" y2="5"/></svg> {op_name(op)}</span>'
                     for op in lines)
    return f"""    <section>
      <h2>Kiedy cena zaczyna spadać</h2>
      <p>Cena 28 dni przed wylotem to 100%. Linia pokazuje medianę: połowa lotów była tańsza, połowa droższa.
        Liczymy tylko loty, które danego dnia były jeszcze w sprzedaży.</p>
      <figure class="wait-chart"><figcaption>{legend}</figcaption>
        <div class="plot"><svg width="100%" height="{height + 22}" role="img" aria-label="Wykres ceny w ostatnich 28 dniach przed wylotem; liczby w tabeli poniżej">{grid}{days}{drawn}{hits}</svg></div></figure>
      <details class="more"><summary>Te same liczby w tabeli</summary><div class="table-wrap"><table class="archive-table">
        <thead><tr><th scope="col">Dni do wylotu</th>{"".join(f'<th scope="col">{op_name(op)}</th>' for op in lines)}</tr></thead><tbody>{rows}</tbody></table></div></details>
    </section>
"""


def render_wait(outcomes: list[dict[str, Any]], curve: list[dict[str, Any]], as_of: date) -> str:
    enough = [o for o in outcomes if o["n"] >= MIN_FOLLOWED]
    path, title = "/kupic-czy-czekac", "Kupić teraz czy poczekać?"
    if not enough:
        content = "    <p>Mamy jeszcze za mało lotów, które obserwowaliśmy aż do wylotu. Wróć za kilka tygodni.</p>\n"
    else:
        key = "".join(f'<span><i class="o-{k}"></i> {label}</span>' for k, label in OUTCOMES)
        content = (_curve(curve) + "    <section>\n      <h2>Co stało się z lotami</h2>\n"
                   f'      <p class="outcome-key">{key}</p>\n    </section>\n')
        for weeks, words in WEEKS.items():
            rows = [o for o in outcomes if o["weeks"] == weeks]
            if not any(o["n"] >= MIN_FOLLOWED for o in rows):
                continue
            content += f'    <section>\n      <h3 class="weeks">Do wylotu zostało: {words}</h3>\n      <ul class="outcomes">\n'
            for o in rows:
                name, p = escape(op_name(o["operator"])), shares(o)
                if o["n"] < MIN_FOLLOWED:
                    content += f"        <li><h4>{name}</h4><p class=\"meta\">Za mało lotów, żeby coś powiedzieć ({o['n']}).</p></li>\n"
                    continue
                content += (f"        <li><h4>{name} <small>{plural(o['n'], 'lot', 'loty', 'lotów')}</small></h4>{_outcome_bar(o)}"
                            f"<p>Na 100 takich lotów {p['cheaper']} staniało przed wylotem o co najmniej 15%, {p['similar']} staniało mniej albo wcale, "
                            f"{p['dearer']} podrożało, a {p['gone']} zniknęło z oferty.</p></li>\n")
            content += "      </ul>\n    </section>\n"
    span = (f"Odloty od {day(min(o['first_day'] for o in outcomes))} do {day(max(o['last_day'] for o in outcomes))}. " if outcomes else "")
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), (title, path)])}    <h1>{title}</h1>
    <p class="lede">Śledzimy ceny lotów aż do dnia wylotu. Tu widać, co stało się z cenami lotów, które już odleciały: ile z nich
      staniało w ostatnich dniach, a ile zniknęło z oferty.</p>
{content}    <section>
      <h2>Jak to czytać</h2>
      <ul class="notes">
        <li>To opis tego, co było, a nie prognoza. {span}Święta, ferie i lato mogą wyglądać inaczej.</li>
        <li>„Zniknął” znaczy, że w ostatnich trzech dniach przed wylotem nie było go już w ofercie: bilety się skończyły albo biuro je wycofało.</li>
        <li>Jeśli musisz lecieć w konkretnym terminie, patrz na to, ile lotów zniknęło. Jeśli możesz zmienić termin albo kierunek, patrz na to, ile staniało.</li>
        <li>Pomijamy dni, w których nie udało nam się sprawdzić cen, żeby brak danych nie udawał braku miejsc.</li>
      </ul>
    </section>
  </main>
"""
    return page(f"{title} Ceny czarterów przed wylotem | Czarterowe okazje",
                "Co dzieje się z cenami lotów czarterowych w ostatnich tygodniach przed wylotem: ile lotów tanieje, a ile znika. "
                f"Nasze dane, stan na {day(as_of)}.", f"{SITE_URL}{path}", body)


# ---------- the day's best deals, with a picture to share ----------

BEST, BEST_LEAD = 5, 3  # how many, and the earliest departure (days ahead) that is still worth sharing


def best_deals(payload: dict[str, Any], as_of: date) -> list[dict[str, Any]]:
    """Biggest discount first, one per destination. The rule is printed on the page; never pick by hand."""
    first = (as_of + timedelta(days=BEST_LEAD)).isoformat()
    seen: set[str] = set()
    ranked = sorted((d for d in payload.get("deals", []) if d["outbound_date"] >= first),
                    key=lambda d: (-d["discount_pct"], d["current_price"], d["flight_key"]))
    return [d for d in ranked if not (d["dest_iata"] in seen or seen.add(d["dest_iata"]))][:BEST]


def best_dates(d: dict[str, Any]) -> str:
    out, back = date.fromisoformat(d["outbound_date"]), d["return_date"] and date.fromisoformat(d["return_date"])
    return f"{short(out)} – {short(back)} {back.year}, {stay(d['stay_days'])}" if back else f"{short(out)} {out.year}"


def render_best(best: list[dict[str, Any]], as_of: date) -> str:
    title, path = "Pięć najlepszych okazji dnia", "/najlepsze-okazje"
    items = "".join(
        f'<li class="offer"><div><h2><a href="/#lot-{re.sub("[^A-Za-z0-9-]", "_", d["flight_key"])}">{escape(d["origin_name"])} – {escape(d["dest_name"])}</a></h2>'
        f'<p class="when">{best_dates(d)}, {escape(op_name(d["operator"]))}</p>'
        f'<p class="fares"><span>zwykle {zl(d["baseline_used"] + (d.get("bag_fee") or 0))}{" z bagażem" if d.get("bag_fee") else ""}</span>'
        f'{f"<span>+ {zl(d['bag_fee'])} za bagaż rejestrowany</span>" if d.get("bag_fee") else ""}</p></div>'
        f'<p class="gap"><small>−{d["discount_pct"]:.0f}%</small><b>{zl(d["current_price"])}</b><small>za osobę</small></p></li>'
        for d in best)
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), (title, path)])}    <h1>{title}</h1>
    <p class="lede">{f"Stan na {day(as_of)}. Wybiera je reguła, nie człowiek: największy rabat względem zwykłej ceny, jedna okazja na kierunek, wylot najwcześniej za {BEST_LEAD} dni." if best else "Dziś nie ma okazji z wylotem za co najmniej 3 dni."}</p>
    <ol class="offers">{items}</ol>
    <p><a href="{path}.png" download>Pobierz obrazek do udostępnienia</a> · <a href="/">Wszystkie okazje z wyliczeniem</a></p>
  </main>
"""
    return page(f"{title}: {day(as_of)} | Czarterowe okazje",
                f"Największe rabaty na loty czarterowe z Polski, {day(as_of)}: " + ", ".join(f"{d['dest_name']} za {zl(d['current_price'])}" for d in best) + ".",
                f"{SITE_URL}{path}", body, image=f"{path}.png")
