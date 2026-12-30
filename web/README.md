# web

Static deals page: plain HTML + CSS + JS in `public/`, no build step. It reads `public/deals.json`,
which `scripts/export_deals.py` writes in CI (`.github/workflows/web.yml`) right before each Vercel
deploy; the file is gitignored and the browser never talks to the database.

Local preview:

```powershell
python scripts/export_deals.py                       # real data (needs DATABASE_URL)
python -m http.server 8765 -d web --bind 127.0.0.1
# http://127.0.0.1:8765/public/                       real data
# http://127.0.0.1:8765/public/?src=../dev/sample-deals.json   synthetic deals (localhost only)
```

`scripts/build_pages.py` (also in CI, after the export) writes the generated pages, `feed.xml`,
`sitemap.xml`, `robots.txt` and `404.html` (all gitignored):

| Page | Written by | What it shows |
|---|---|---|
| `/trasy/`, `/loty-z/`, `/loty-do/` | `build_pages.py` | routes, departure airports, destinations (the last two with their own RSS) |
| `/last-minute` | `extra_pages.py` | TUI packages at most 100 zł a night dearer than the cheapest flight alone on the same days (the full price is the big number) |
| `/wycieczki`, `/archiwum`, `/jak-liczymy` | `extra_pages.py` + `pages/*.html` | packages that got cheaper (the top three also on the home page); ended deals; the method, today's example and the FAQ |
| `/ten-sam-lot` | `extra_pages.py` | the same flight at different operators, checked bag included (`ingest/baggage.py`) |
| `/kupic-czy-czekac` | `extra_pages.py` | what happened to the price of flights that have already left |
| `/statystyki`, price history on `/loty-do/*` | `stats_page.py` | flights that got cheaper or dearer, deals per day, prices per destination |
| `/najlepsze-okazje` + `.png` | `extra_pages.py`, `og_image.py` | five best deals by a fixed rule, with a picture to share |
| `/gdzie-polece`, `/dlugie-weekendy`, `/dlugi-weekend/*` | `trip_pages.py` | cheapest trips by budget and around public holidays (`leave_days.py`) |

Shared page shell and formats: `scripts/page_base.py`. In the browser: `lib.js` (helpers), `list.js`
(filters of the generated lists), `watch.js` (watch list), `route.js` (price calendar), `app.js` (home and the pages
written by hand in `pages/`).
The visitor's filters (`filtry`) and watch list (`obserwowane`) stay in localStorage.

Preview of a branch on Vercel, with real data: `gh workflow run web.yml --ref <branch>`.
Locally: `python -m http.server 8766 -d web/public`, then `/trasy/<slug>.html` (the pages use absolute paths). `SITE_URL` (default the vercel.app domain; in CI the repository variable of that name) sets absolute URLs, also those written in `index.html`.

Each route page has its own preview image `public/trasy/og/<slug>.png` (route, lowest price,
today's deals), drawn by `scripts/og_image.py` with Pillow (`pip install -e ".[site]"`) and the
Atkinson Hyperlegible font in `scripts/fonts/` (SIL OFL). `public/og.png` is the 1200x630 link-preview image; its source is `og/og.html` (not deployed):
open it in a 1200x630 viewport and screenshot.

`dev/` holds synthetic preview data and is excluded from deploys (`.vercelignore`).
Donation link: set `CONFIG.donateUrl` in `public/app.js` (hidden while `null`).
Contact address: `CONFIG.contactEmail` in the same file; while `null`, the "Zła cena?" link on the cards and the
contact line in `/jak-liczymy#prywatnosc` stay hidden.
