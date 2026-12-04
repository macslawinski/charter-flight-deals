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

`scripts/build_pages.py` (also in CI, after the export) writes the generated route pages
`public/trasy/`, `feed.xml`, `sitemap.xml` and `robots.txt` (gitignored). Route pages use absolute
paths, so preview them with `python -m http.server 8766 -d web/public` and open
`/trasy/<slug>.html`. `SITE_URL` (default the vercel.app domain) sets absolute URLs.

Each route page has its own preview image `public/trasy/og/<slug>.png` (route, lowest price,
today's deals), drawn by `scripts/og_image.py` with Pillow (`pip install -e ".[site]"`) and the
Atkinson Hyperlegible font in `scripts/fonts/` (SIL OFL). `public/og.png` is the 1200x630 link-preview image; its source is `og/og.html` (not deployed):
open it in a 1200x630 viewport and screenshot. `index.html` has its absolute URL hardcoded, so
change it together with `SITE_URL` when the site gets a domain.

`dev/` holds synthetic preview data and is excluded from deploys (`.vercelignore`).
Donation link: set `CONFIG.donateUrl` in `public/app.js` (hidden while `null`).
