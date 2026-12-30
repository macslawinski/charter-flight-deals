"""Shared parts of the generated static pages: page shell, breadcrumbs, Polish formatting."""

from __future__ import annotations

import json
import os
from datetime import date
from html import escape
from typing import Any

from ingest.airports import POLISH_AIRPORTS

# Address in canonical links, sitemap, feeds and preview images. CI passes the repository variable SITE_URL,
# which is an empty string until the site has a domain.
DEFAULT_SITE_URL = "https://charter-flight-deals.vercel.app"
SITE_URL = (os.environ.get("SITE_URL") or DEFAULT_SITE_URL).rstrip("/")
OPERATORS = {"r_pl": "r.pl", "itaka": "Itaka", "tui": "TUI", "exim": "Exim Tours", "anex": "Anex Tour"}
# shortcut: Itaka booking links are ~800 chars; skipping long ones keeps big route pages small.
# Upgrade if Itaka offers a short per-flight URL.
MAX_URL = 300
MONTHS = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień",
          "wrzesień", "październik", "listopad", "grudzień"]
MONTHS_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia",
              "września", "października", "listopada", "grudnia"]


def breadcrumbs(items: list[tuple[str, str]]) -> str:
    """Visible trail plus schema.org BreadcrumbList; `items` = (name, absolute path), last = this page."""
    links = " › ".join(
        f'<a href="{escape(path)}">{escape(name)}</a>' if i < len(items) - 1 else escape(name)
        for i, (name, path) in enumerate(items))
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": name, "item": f"{SITE_URL}{path}"}
        for i, (name, path) in enumerate(items)]}
    ld_json = json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")
    return (f'    <nav class="crumbs" aria-label="Ścieżka">{links}</nav>\n'
            f'    <script type="application/ld+json">{ld_json}</script>\n')


def op_name(code: str) -> str:
    return OPERATORS.get(code) or code


def origin_gen(code: str) -> str:
    """Genitive: "z Katowic"."""
    return POLISH_AIRPORTS[code][1] if code in POLISH_AIRPORTS else code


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


def page(title: str, description: str, canonical: str, body: str, scripts: str = "",
         image: str = "/og.png", feed: str = "/feed.xml") -> str:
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
  <meta property="og:image" content="{SITE_URL}{image}">
  <meta property="og:image:width" content="1200">
  <meta property="og:image:height" content="630">
  <meta property="og:image:alt" content="{escape(title)}">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="alternate" type="application/rss+xml" title="Czarterowe okazje" href="{feed}">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="icon" href="/icon-192.png">
  <link rel="apple-touch-icon" href="/icon-192.png">
  <link rel="preconnect" href="https://fonts.bunny.net">
  <link rel="stylesheet" href="https://fonts.bunny.net/css?family=atkinson-hyperlegible:400,700&display=swap">
  <link rel="stylesheet" href="/styles.css">
{scripts}  <script defer src="/_vercel/insights/script.js"></script>
</head>
<body>
  <div class="topbar">
    <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"></span>Czarterowe okazje</a>
    <nav class="topnav" aria-label="Sekcje"><a href="/">Okazje</a><a href="/last-minute">Last minute z hotelem</a><a href="/wycieczki">Tańsze wycieczki</a><a href="/gdzie-polece">Gdzie polecę</a><a href="/ten-sam-lot">Ten sam lot taniej</a><a href="/kupic-czy-czekac">Kiedy kupić</a><a href="/statystyki">Statystyki</a><a href="/trasy/">Trasy</a><a href="/archiwum">Archiwum</a><a href="/jak-liczymy">Jak liczymy</a></nav>
  </div>
{body}
  <footer class="foot">
    <p>Niezależny projekt, niezwiązany z biurami podróży. Ceny pochodzą z ich stron, są za osobę dorosłą w obie strony i mogą się zmienić. Przed zakupem sprawdź aktualną cenę u organizatora. <a href="/jak-liczymy#prywatnosc">Prywatność</a></p>
  </footer>
</body>
</html>
"""


def short_link(r: dict[str, Any]) -> str | None:
    url = r.get("offer_url")
    return url if isinstance(url, str) and url.startswith("https://") and len(url) <= MAX_URL else None
