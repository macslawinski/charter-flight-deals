"""Price statistics: the page /statystyki and the price history on destination pages (/loty-do/)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from datetime import date, timedelta
from html import escape
from itertools import pairwise
from typing import Any, LiteralString

from page_base import OPERATORS, SITE_URL, breadcrumbs, day, op_name, page, short, zl

from ingest.baggage import bag_fee

QUERIES: dict[str, LiteralString] = {
    # Median and lowest price of the flights on sale, per day. A row folded by compact_old_prices (migration 031)
    # stands for every day until its last_observed_at.
    "history": """
with px as (
    select e.operator, e.dest_iata, s.price_last::float as price, greatest(s.snapshot_date, %(as_of)s - 89) as d1,
           least((s.last_observed_at at time zone 'Europe/Warsaw')::date, %(as_of)s) as d2
    from eligible_flights e join price_snapshots s using (flight_key)
    where s.snapshot_date <= %(as_of)s and s.snapshot_date < e.outbound_date
)
select dest_iata, operator, g::date as day, min(price) as low,
       percentile_cont(0.5) within group (order by price) as price
from px cross join lateral generate_series(d1, d2, interval '1 day') g
group by dest_iata, operator, g order by dest_iata, operator, g
""",
    # The same flights now and 30 days ago (up to three days earlier, for a day without a crawl).
    "moved": """
with before as (
    select distinct on (flight_key) flight_key, price_last from price_snapshots
    where snapshot_date between %(as_of)s - 33 and %(as_of)s - 30 order by flight_key, snapshot_date desc
)
select e.dest_iata, count(*) as n, count(*) filter (where s.price_last < b.price_last) as cheaper,
       count(*) filter (where s.price_last > b.price_last) as dearer
from eligible_flights e
join price_snapshots s on s.flight_key = e.flight_key and s.snapshot_date = %(as_of)s
join before b on b.flight_key = e.flight_key
where e.outbound_date > %(as_of)s group by e.dest_iata
""",
    "daily": """
with x as materialized (
    select snapshot_date as day, price_last, lag(price_last) over w as prev, lag(snapshot_date) over w as prev_day
    from price_snapshots where snapshot_date between %(as_of)s - 30 and %(as_of)s
    window w as (partition by flight_key order by snapshot_date)
)
select day, count(*) filter (where price_last < prev) as cheaper, count(*) filter (where price_last > prev) as dearer
from x where prev_day = day - 1 group by day order by day
""",
    "deals": """
select d.as_of as day, f.operator, count(*) as n from deals d join flights f using (flight_key)
where d.as_of between %(as_of)s - 29 and %(as_of)s group by d.as_of, f.operator order by d.as_of, f.operator
""",
}
Rows = list[dict[str, Any]]
HEIGHT = 220
MIN_DAYS = 7  # fewer days are not a history


def pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.1f}%".replace(".", ",")


def _ticks(lo: float, hi: float) -> range:
    """At most six round values between lo and hi."""
    step = next(s for e in range(9) for m in (1, 2, 5) if (s := m * 10**e) * 5 >= hi - lo)
    return range(math.ceil(lo / step) * step, math.floor(hi) + 1, step)


def _days(rows: Rows) -> list[date]:
    first, last = min(r["day"] for r in rows), max(r["day"] for r in rows)
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _chart(days: list[date], lo: float, hi: float, unit: Callable[[float], str], label: str, legend: str,
           draw: Callable[[Callable[[date], float], Callable[[float], float]], str], tip: Callable[[date], str], css: str = "") -> str:
    """One band per day. Percent coordinates like in extra_pages._curve: the text keeps its size on phones."""
    band = 100 / len(days)
    x = lambda d: round((d - days[0]).days * band, 2)
    y = lambda v: round(10 + (hi - v) / (hi - lo) * (HEIGHT - 20), 1)
    grid = "".join(f'<line class="grid" x1="0" x2="100%" y1="{y(t)}" y2="{y(t)}"/>'
                   f'<text class="tick" x="-8" y="{y(t) + 4}" text-anchor="end">{unit(t)}</text>' for t in _ticks(lo, hi))
    axis = "".join(f'<text class="tick" x="{k * 50}%" y="{HEIGHT + 16}" text-anchor="{a}">{short(days[k * (len(days) - 1) // 2])}</text>'
                   for k, a in enumerate(("start", "middle", "end")))
    hits = "".join(f'<rect class="hit" x="{x(d)}%" width="{band:.2f}%" height="{HEIGHT}"><title>{short(d)}: {tip(d) or "brak danych"}</title></rect>'
                   for d in days)
    return (f'      <figure class="wait-chart {css}"><figcaption>{legend}</figcaption>\n'
            f'        <div class="plot"><svg width="100%" height="{HEIGHT + 22}" role="img" aria-label="{label}; liczby w tabeli poniżej">'
            f'{grid}{axis}{draw(x, y)}{hits}</svg></div></figure>\n')


def _table(head: list[str], rows: list[list[str]]) -> str:
    ths = "".join(f'<th scope="col">{h}</th>' for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return (f'<div class="table-wrap"><table class="archive-table"><thead><tr>{ths}</tr></thead><tbody>{trs}</tbody></table></div>')


def _details(head: list[str], rows: list[list[str]]) -> str:
    return f'      <details class="more"><summary>Te same liczby w tabeli</summary>{_table(head, rows)}</details>\n'


def _swatch(css: str, name: str) -> str:
    return f'<span><i class="{css}"></i> {name}</span>'


def price_history(rows: Rows, zone: str | None) -> str:
    """The section for one destination: a line per operator, broken where a day has no prices."""
    lines: dict[str, dict[date, dict[str, float]]] = {}
    for r in rows:
        bag = bag_fee(r["operator"], zone) or 0
        lines.setdefault(r["operator"], {})[r["day"]] = {"price": r["price"] + bag, "low": r["low"] + bag}
    lines = {op: lines[op] for op in OPERATORS if len(lines.get(op, {})) >= MIN_DAYS}
    if not lines:
        return ""
    days = _days([{"day": d} for r in lines.values() for d in r])
    values = [p["price"] for r in lines.values() for p in r.values()]
    pad = max(50.0, (max(values) - min(values)) * 0.08)
    low, low_day, low_op = min((p["low"], d, op) for op, r in lines.items() for d, p in r.items())

    def draw(x: Callable[[date], float], y: Callable[[float], float]) -> str:
        mid = lambda d: f"{x(d) + 50 / len(days):.2f}%"
        out, label_y = "", 0.0
        for op, r in sorted(lines.items(), key=lambda kv: -kv[1][max(kv[1])]["price"]):  # labels 16 px apart, as in _curve
            out += "".join(f'<line class="s-{op}" x1="{mid(a)}" y1="{y(r[a]["price"])}" x2="{mid(b)}" y2="{y(r[b]["price"])}"/>'
                           for a, b in pairwise(sorted(r)) if (b - a).days == 1)
            last = max(r)
            out += f'<circle class="s-{op}" cx="{mid(last)}" cy="{y(r[last]["price"])}" r="4"/>'
            if last == days[-1]:
                label_y = max(y(r[last]["price"]) + 4, label_y + 16)
                out += f'<text class="name" x="100%" dx="10" y="{label_y}">{op_name(op)}</text>'
        return out

    said = lambda p: f"{zl(p['price'])} (od {zl(p['low'])})"
    return ("    <section>\n      <h2>Historia cen</h2>\n"
            f"      <p>Linia pokazuje medianę cen wszystkich lotów, które danego dnia były w sprzedaży: połowa była tańsza, połowa droższa. "
            f"Najniższa cena w tym czasie: {zl(low)} ({op_name(low_op)}, {day(low_day)}).</p>\n"
            + _chart(days, min(values) - pad, max(values) + pad, zl, "Wykres mediany cen dzień po dniu, osobno dla każdego biura",
                     "".join(_swatch(f"s-{op}", op_name(op)) for op in lines), draw,
                     lambda d: ", ".join(f"{op_name(op)} {said(r[d])}" for op, r in lines.items() if d in r), "prices")
            + _details(["Dzień", *(op_name(op) for op in lines)],
                       [[short(d), *(said(r[d]) if d in r else "–" for r in lines.values())] for d in days[::-7]])
            + '      <p class="meta">Ceny TUI są z bagażem rejestrowanym, bo biuro dolicza go do każdej rezerwacji. '
              "Mediana zmienia się też wtedy, gdy część lotów już odleciała. Przerwa w linii to dni bez pobranych cen.</p>\n    </section>\n")


def _daily_section(daily: Rows) -> str:
    if len(daily) < MIN_DAYS:
        return ""
    days, by_day = _days(daily), {r["day"]: r for r in daily}
    width = 80 / len(days)

    def draw(x: Callable[[date], float], y: Callable[[float], float]) -> str:
        return "".join(
            f'<rect class="o-dearer" x="{x(d)}%" width="{width:.2f}%" y="{y(r["dearer"])}" height="{y(0) - y(r["dearer"]):.1f}"/>'
            f'<rect class="o-cheaper" x="{x(d)}%" width="{width:.2f}%" y="{y(0)}" height="{y(-r["cheaper"]) - y(0):.1f}"/>'
            for d, r in by_day.items())

    return ("    <section>\n      <h2>Ile lotów taniało i drożało każdego dnia</h2>\n"
            "      <p>Cenę każdego lotu porównujemy z jego ceną z poprzedniego dnia.</p>\n"
            + _chart(days, -max(1, *(r["cheaper"] for r in daily)), max(1, *(r["dearer"] for r in daily)), lambda v: f"{abs(v):.0f}",
                     "Wykres liczby lotów, które podrożały (w górę) i staniały (w dół)",
                     _swatch("o-dearer", "podrożało (w górę)") + _swatch("o-cheaper", "staniało (w dół)"), draw,
                     lambda d: f"staniało {by_day[d]['cheaper']}, podrożało {by_day[d]['dearer']}" if d in by_day else "", "bars")
            + _details(["Dzień", "Staniało", "Podrożało"],
                       [[short(r["day"]), str(r["cheaper"]), str(r["dearer"])] for r in reversed(daily)])
            + "    </section>\n")


def _deals_section(deals: Rows) -> str:
    if not deals:
        return ""
    days = _days(deals)
    count = {(r["day"], r["operator"]): r["n"] for r in deals}
    ops = [op for op in OPERATORS if any(r["operator"] == op for r in deals)]
    total = lambda d: sum(count.get((d, op), 0) for op in ops)

    def draw(x: Callable[[date], float], y: Callable[[float], float]) -> str:
        out = ""
        for d in days:
            base = 0
            for op in ops:
                n = count.get((d, op), 0)
                out += f'<rect class="s-{op}" x="{x(d)}%" width="{80 / len(days):.2f}%" y="{y(base + n)}" height="{y(base) - y(base + n):.1f}"/>' if n else ""
                base += n
        return out

    return ("    <section>\n      <h2>Ile okazji było każdego dnia</h2>\n"
            '      <p>Okazja to lot wyraźnie tańszy od podobnych i od własnej wcześniejszej ceny. <a href="/jak-liczymy">Jak to liczymy</a></p>\n'
            + _chart(days, 0, max(1, *(total(d) for d in days)), lambda v: f"{v:.0f}", "Wykres liczby okazji dzień po dniu, z podziałem na biura",
                     "".join(_swatch(f"s-{op}", op_name(op)) for op in ops), draw,
                     lambda d: ", ".join(f"{op_name(op)} {count[d, op]}" for op in ops if (d, op) in count), "bars")
            + _details(["Dzień", *(op_name(op) for op in ops), "Razem"],
                       [[short(d), *(str(count.get((d, op), 0)) for op in ops), str(total(d))] for d in reversed(days)])
            + "    </section>\n")


def render_stats(by_dest: dict[str, dict[str, Rows]], stats: dict[str, Rows], as_of: date) -> str:
    """`by_dest`: flights on sale per destination page and route (build_pages), `stats`: rows of QUERIES."""
    path, title = "/statystyki", "Statystyki cen"
    moved = {r["dest_iata"]: r for r in stats["moved"]}
    n, cheaper, dearer = (sum(r[k] for r in moved.values()) for k in ("n", "cheaper", "dearer"))
    places = []
    for dslug, routes in by_dest.items():
        rows = [r for rs in routes.values() for r in rs]
        prices = [float(r["price"]) + (bag_fee(r["operator"], r["zone"]) or 0) for r in rows]
        m = moved.get(rows[0]["dest_iata"])
        share = lambda k, m=m: f"{pct(m[k], m['n'])}<small>{m[k]} z {m['n']}</small>" if m else "–"
        places.append((-(m["cheaper"] / m["n"]) if m else 1, -len(rows), [
            f'<a href="/loty-do/{dslug}">{escape(rows[0]["dest_name"])}</a><small>{escape(rows[0]["dest_country"] or "")}</small>',
            zl(min(prices)), zl(statistics.median(prices)), str(len(rows)), share("cheaper"), share("dearer")]))
    lede = (f"Z lotów, które sprzedawano już 30 dni temu, {pct(cheaper, n)} kosztuje dziś mniej, a {pct(dearer, n)} więcej. Pozostałe mają tę samą cenę."
            if n else "Porównanie z cenami sprzed 30 dni pojawi się, gdy zbierzemy dość danych.")
    body = f"""  <main class="route">
{breadcrumbs([("Czarterowe okazje", "/"), (title, path)])}    <h1>{title}</h1>
    <p class="lede">{lede}</p>
{_daily_section(stats["daily"])}{_deals_section(stats["deals"])}    <section>
      <h2>Ceny według kierunku</h2>
      <p>Na górze są kierunki, w których przez ostatnie 30 dni staniała największa część lotów. Kliknij kierunek, żeby zobaczyć historię jego cen.</p>
      {_table(["Kierunek", "Najtaniej", "Mediana", "Lotów", "Staniało", "Podrożało"], [p[2] for p in sorted(places, key=lambda p: p[:2])])}
    </section>
    <section>
      <h2>Jak to czytać</h2>
      <ul class="notes">
        <li>Ceny są za osobę w obie strony. Do cen TUI doliczamy bagaż rejestrowany, bo biuro dolicza go do każdej rezerwacji.</li>
        <li>„Staniało” i „podrożało” liczymy tylko dla lotów, które były w sprzedaży i dziś, i 30 dni temu.</li>
        <li>Przy małej liczbie lotów procenty łatwo skaczą, dlatego obok podajemy, ile lotów porównaliśmy.</li>
      </ul>
    </section>
  </main>
"""
    return page(f"{title} lotów czarterowych | Czarterowe okazje",
                f"Które loty czarterowe tanieją, a które drożeją: ceny według kierunku i zmiany dzień po dniu. Nasze dane, stan na {day(as_of)}.",
                f"{SITE_URL}{path}", body)
