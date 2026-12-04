"""Static pages next to deals.json: one page per route (all flights on sale, price calendar),
a route index, an RSS feed of current deals, sitemap.xml and robots.txt.

    python scripts/build_pages.py [--out web/public] [--database-url URL]

Run after export_deals.py (CI: .github/workflows/web.yml); the feed is read from its deals.json.
Pages are plain HTML so search engines see prices without JS; route.js adds the calendar.
Everything written here is generated and gitignored.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sys
from collections import defaultdict
from datetime import UTC, date, datetime
from email.utils import format_datetime
from html import escape
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from export_deals import ORIGINS, route_slug

from ingest import store
from ingest.config import load_settings

log = logging.getLogger("pages")

DEFAULT_OUT = REPO_ROOT / "web" / "public"
# Absolute URLs in sitemap and feed. shortcut: vercel.app default, set SITE_URL once a domain exists.
SITE_URL = os.environ.get("SITE_URL", "https://charter-flight-deals.vercel.app").rstrip("/")
OPERATORS = {"r_pl": "r.pl", "itaka": "Itaka", "tui": "TUI", "exim": "Exim Tours", "anex": "Anex Tour"}
# shortcut: Itaka booking links are ~800 chars; skipping long ones keeps big route pages small.
# Upgrade if Itaka offers a short per-flight URL.
MAX_URL = 300
MONTHS = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień",
          "wrzesień", "październik", "listopad", "grudzień"]
MONTHS_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
              "września", "października", "listopada", "grudnia"]

# Every flight on sale today (latest snapshot) that passes the sensible-stay filter, same as deals.
_FLIGHTS = """
select e.origin_iata, e.dest_iata, coalesce(dest.name, e.dest_iata) as dest_name,
       dest.country as dest_country, e.operator, e.outbound_date, e.return_date, e.stay_days,
       s.price_last as price, f.offer_url, f.flight_no,
       exists (select 1 from deals d where d.flight_key = e.flight_key and d.as_of = %(as_of)s)
           as is_deal
from eligible_flights e
join flights f on f.flight_key = e.flight_key
join price_snapshots s on s.flight_key = e.flight_key and s.snapshot_date = %(as_of)s
left join destinations dest on dest.iata = e.dest_iata
where e.outbound_date > %(as_of)s
order by e.origin_iata, e.dest_iata, e.outbound_date, s.price_last
"""


def origin_name(code: str) -> str:
    return ORIGINS.get(code) or code


def op_name(code: str) -> str:
    return OPERATORS.get(code) or code


def plural(n: int, one: str, few: str, many: str) -> str:
    """plural(2, "trasa", "trasy", "tras") -> "2 trasy"."""
    word = one if n == 1 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many
    return f"{n} {word}"


def zl(v: float) -> str:
    return f"{round(v):,}".replace(",", " ") + " zł"


def day(d: date) -> str:
    return f"{d.day} {MONTHS_GEN[d.month - 1]} {d.year}"


def short(d: date) -> str:
    return f"{d.day} {MONTHS_GEN[d.month - 1][:3]}"


def stay(n: int | None) -> str:
    return "" if n is None else f"{n} {'dzień' if n == 1 else 'dni'}"


def page(title: str, description: str, canonical: str, body: str, scripts: str = "") -> str:
    return f"""<!doctype html>
<html lang="pl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <meta name="description" content="{escape(description)}">
  <link rel="canonical" href="{escape(canonical)}">
  <meta property="og:type" content="website">
  <meta property="og:locale" content="pl_PL">
  <meta property="og:title" content="{escape(title)}">
  <meta property="og:description" content="{escape(description)}">
  <link rel="alternate" type="application/rss+xml" title="Czarterowe okazje" href="/feed.xml">
  <link rel="preconnect" href="https://fonts.bunny.net">
  <link rel="stylesheet" href="https://fonts.bunny.net/css?family=atkinson-hyperlegible:400,700&display=swap">
  <link rel="stylesheet" href="/styles.css">
{scripts}  <script defer src="/_vercel/insights/script.js"></script>
</head>
<body>
  <div class="topbar">
    <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"></span>Czarterowe okazje</a>
    <nav class="topnav" aria-label="Sekcje"><a href="/trasy/">Wszystkie trasy</a><a href="/#jak-liczymy">Jak liczymy</a></nav>
  </div>
{body}
  <footer class="foot">
    <p>Niezależny projekt, niezwiązany z biurami podróży. Ceny pochodzą z ich stron, są za osobę dorosłą w obie strony i mogą się zmienić. Przed zakupem sprawdź aktualną cenę u organizatora.</p>
  </footer>
</body>
</html>
"""


def _link(r: dict[str, Any]) -> str | None:
    url = r.get("offer_url")
    return url if isinstance(url, str) and url.startswith("https://") and len(url) <= MAX_URL else None


def render_route(slug: str, rows: list[dict[str, Any]], as_of: date) -> str:
    """One route page. `rows`: today's flights on the route, any order."""
    r0 = rows[0]
    origin = origin_name(r0["origin_iata"])
    dest, country = r0["dest_name"], r0["dest_country"]
    rows = sorted(rows, key=lambda r: (r["price"], r["outbound_date"]))
    cheapest = rows[0]
    ops = sorted({op_name(r["operator"]) for r in rows})
    deals = [r for r in rows if r["is_deal"]]

    by_month: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_month[(r["outbound_date"].year, r["outbound_date"].month)].append(r)
    best_month = min(by_month, key=lambda m: min(r["price"] for r in by_month[m]))

    title = f"Loty czarterowe {origin} – {dest}: od {zl(cheapest['price'])} | Czarterowe okazje"
    desc = (f"Wszystkie loty czarterowe bez hotelu {origin} – {dest}"
            f"{f' ({country})' if country else ''}: {plural(len(rows), "termin", "terminy", "terminów")} od {zl(cheapest['price'])} "
            f"w {', '.join(ops)}. Kalendarz cen, ceny z {day(as_of)}.")

    def flight_row(r: dict[str, Any]) -> str:
        op = escape(op_name(r["operator"]))
        link = _link(r)
        op_cell = f'<a href="{escape(link)}" rel="noopener" target="_blank">{op}</a>' if link else op
        ret = f" – {short(r['return_date'])}" if r["return_date"] else ""
        badge = ' <span class="badge">okazja</span>' if r["is_deal"] else ""
        return (f"<tr><td>{short(r['outbound_date'])}{ret} {r['outbound_date'].year}<small>{stay(r['stay_days'])}</small></td>"
                f"<td>{op_cell}</td><td>{zl(r['price'])}{badge}</td></tr>")

    months = "".join(
        f"<tr><td>{MONTHS[m - 1]} {y}</td><td>{zl(min(r['price'] for r in rs))}</td>"
        f"<td>{zl(sum(r['price'] for r in rs) / len(rs))}</td><td>{len(rs)}</td></tr>"
        for (y, m), rs in sorted(by_month.items()))
    deal_list = "".join(
        f"<li><a href=\"/#{escape(deal_anchor(r))}\">{short(r['outbound_date'])} – "
        f"{short(r['return_date'])}, {stay(r['stay_days'])}, {escape(op_name(r['operator']))}: "
        f"{zl(r['price'])}</a></li>" for r in deals[:10])
    data = {"as_of": as_of.isoformat(), "ops": OPERATORS, "flights": [
        [r["outbound_date"].isoformat(), r["return_date"].isoformat() if r["return_date"] else None,
         r["operator"], float(r["price"]), 1 if r["is_deal"] else 0, _link(r)] for r in rows]}
    # "</" can't end the script element inside JSON
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    body = f"""  <main class="route">
    <p class="kicker">Loty czarterowe bez hotelu{f' · {escape(country)}' if country else ''}</p>
    <h1>{escape(origin)} – {escape(dest)}</h1>
    <p class="lede">Na dziś ({day(as_of)}) mamy {plural(len(rows), "termin", "terminy", "terminów")} w obie strony w {escape(', '.join(ops))}.
      Najtaniej: <b>{zl(cheapest['price'])}</b> za osobę, wylot {day(cheapest['outbound_date'])},
      {stay(cheapest['stay_days'])} ({escape(op_name(cheapest['operator']))}).
      Najtańszy miesiąc wylotu: {MONTHS[best_month[1] - 1]} {best_month[0]}.</p>
    {f'<section><h2>Okazje na tej trasie</h2><ul class="route-deals">{deal_list}</ul></section>' if deals else ''}
    <section>
      <h2>Kalendarz cen</h2>
      <p class="meta">Najniższa cena za osobę w obie strony dla każdego dnia wylotu. Wybierz dzień, żeby zobaczyć wszystkie loty.</p>
      <div id="calendar" class="calendar"><p class="meta">Kalendarz wymaga JavaScriptu; poniżej te same ceny w tabelach.</p></div>
    </section>
    <section>
      <h2>Ceny według miesiąca wylotu</h2>
      <div class="table-wrap"><table class="archive-table">
        <thead><tr><th scope="col">Miesiąc</th><th scope="col">Od</th><th scope="col">Średnio</th><th scope="col">Terminów</th></tr></thead>
        <tbody>{months}</tbody>
      </table></div>
    </section>
    <section>
      <h2>Najtańsze terminy</h2>
      <div class="table-wrap"><table class="archive-table">
        <thead><tr><th scope="col">Termin</th><th scope="col">Biuro</th><th scope="col">Cena za osobę</th></tr></thead>
        <tbody>{''.join(flight_row(r) for r in rows[:20])}</tbody>
      </table></div>
    </section>
  </main>
  <script type="application/json" id="route-data">{data_json}</script>
"""
    return page(title, desc, f"{SITE_URL}/trasy/{slug}", body, '  <script defer src="/route.js"></script>\n')


def deal_anchor(r: dict[str, Any]) -> str:
    """Same card id as app.js cardId(); only for flights that are deals today.
    shortcut: a deal merged into another operator's card (one_per_flight) has no card of its own,
    so the link lands on the "expired" note; upgrade by linking via the card's own flight_key."""
    key = "|".join([r["operator"], r["origin_iata"], r["dest_iata"], r["outbound_date"].isoformat(),
                    r["return_date"].isoformat() if r["return_date"] else ""]
                   + ([r["flight_no"]] if r.get("flight_no") else []))
    return "lot-" + re.sub(r"[^A-Za-z0-9-]", "_", key)


def render_index(routes: dict[str, list[dict[str, Any]]], as_of: date) -> str:
    by_origin: dict[str, list[tuple[str, dict[str, Any], float]]] = defaultdict(list)
    for slug, rows in routes.items():
        r0 = rows[0]
        by_origin[origin_name(r0["origin_iata"])].append(
            (slug, r0, min(float(r["price"]) for r in rows)))
    sections = "".join(
        f"<section><h2>Z lotniska {escape(origin)}</h2><ul class=\"route-index\">"
        + "".join(f'<li><a href="/trasy/{slug}">{escape(r0["dest_name"])}</a>'
                  f'{f" <small>{escape(r0['dest_country'])}</small>" if r0["dest_country"] else ""}'
                  f" od {zl(p)}</li>"
                  for slug, r0, p in sorted(items, key=lambda x: x[1]["dest_name"]))
        + "</ul></section>"
        for origin, items in sorted(by_origin.items()))
    body = f"""  <main class="route">
    <p class="kicker">Loty czarterowe bez hotelu</p>
    <h1>Wszystkie trasy</h1>
    <p class="lede">{plural(len(routes), "trasa", "trasy", "tras")} z cenami z {day(as_of)}. Każda strona pokazuje wszystkie terminy w sprzedaży i kalendarz cen.</p>
{sections}
  </main>
"""
    return page("Loty czarterowe: wszystkie trasy i ceny | Czarterowe okazje",
                f"Loty czarterowe bez hotelu z polskich lotnisk: {plural(len(routes), 'trasa', 'trasy', 'tras')}, ceny z {day(as_of)}.",
                f"{SITE_URL}/trasy/", body)


def render_feed(payload: dict[str, Any]) -> str:
    """RSS 2.0: today's deals, newest first; guid changes when a flight becomes a deal again."""
    items = []
    deals = sorted(payload.get("deals", []), key=lambda d: d.get("deal_since") or "", reverse=True)
    for d in deals[:100]:
        since = datetime.fromisoformat(d.get("deal_since") or d["as_of"]).replace(hour=6, tzinfo=UTC)
        title = (f"{d['origin_name']} – {d['dest_name']} za {zl(d['current_price'])} "
                 f"(−{d['discount_pct']:.0f}%)")
        anchor = "lot-" + re.sub(r"[^A-Za-z0-9-]", "_", d["flight_key"])
        desc = (f"Wylot {d['outbound_date']}, powrót {d['return_date']}, {stay(d['stay_days'])}, "
                f"{op_name(d['operator'])}. {zl(d['current_price'])} ≤ "
                f"{1 - payload['params']['discount_threshold']:.2f} × {zl(d['baseline_used'])} "
                f"(średnia z {d['baseline_flights']} lotów).")
        items.append(f"""  <item>
    <title>{escape(title)}</title>
    <link>{SITE_URL}/#{escape(anchor)}</link>
    <guid isPermaLink="false">{escape(d['flight_key'])}|{escape(d.get('deal_since') or '')}</guid>
    <pubDate>{format_datetime(since)}</pubDate>
    <description>{escape(desc)}</description>
  </item>""")
    built = datetime.fromisoformat(payload["generated_at"])
    return f"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0">
<channel>
  <title>Czarterowe okazje</title>
  <link>{SITE_URL}/</link>
  <description>Loty czarterowe bez hotelu, co najmniej 15% tańsze niż zwykle, z wyliczeniem rabatu.</description>
  <language>pl</language>
  <lastBuildDate>{format_datetime(built)}</lastBuildDate>
{chr(10).join(items)}
</channel>
</rss>
"""


def render_sitemap(slugs: list[str], as_of: date) -> str:
    urls = [f"{SITE_URL}/", f"{SITE_URL}/trasy/"] + [f"{SITE_URL}/trasy/{s}" for s in sorted(slugs)]
    body = "".join(f"<url><loc>{escape(u)}</loc><lastmod>{as_of.isoformat()}</lastmod></url>" for u in urls)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')


def group_routes(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    routes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        routes[route_slug(r["origin_iata"], r["dest_name"], r["dest_iata"])].append(r)
    return dict(routes)


def build(out: Path, rows: list[dict[str, Any]], payload: dict[str, Any], as_of: date) -> int:
    routes = group_routes(rows)
    trasy = out / "trasy"
    shutil.rmtree(trasy, ignore_errors=True)  # routes that ended must not linger
    trasy.mkdir(parents=True)
    for slug, rs in routes.items():
        (trasy / f"{slug}.html").write_text(render_route(slug, rs, as_of), encoding="utf-8")
    (trasy / "index.html").write_text(render_index(routes, as_of), encoding="utf-8")
    (out / "feed.xml").write_text(render_feed(payload), encoding="utf-8")
    (out / "sitemap.xml").write_text(render_sitemap(list(routes), as_of), encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n",
                                    encoding="utf-8")
    return len(routes)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build route pages, feed and sitemap.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--database-url", help="override DATABASE_URL")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    url = args.database_url or load_settings().database_url
    if not url:
        log.error("DATABASE_URL is not set")
        return 2
    payload = json.loads((args.out / "deals.json").read_text(encoding="utf-8"))
    as_of = date.fromisoformat(payload["as_of"])
    with store.connect(url) as conn, conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(_FLIGHTS, {"as_of": as_of}).fetchall()
    n = build(args.out, rows, payload, as_of)
    log.info("wrote %d route pages, feed (%d deals) and sitemap as of %s",
             n, len(payload.get("deals", [])), as_of)
    return 0


if __name__ == "__main__":
    sys.exit(main())
