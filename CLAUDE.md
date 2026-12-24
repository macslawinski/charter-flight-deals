# CLAUDE.md — Charter Flight Deals (PoC)

## Project in one paragraph
A free web app that tracks **flight-only charter prices** (no hotels, no packages) from Polish tour
operators and flags flights that are *genuinely* cheap, with a verifiable proof of the discount.
Current phase: **proof of concept with r.pl (Rainbow Tours), Itaka, TUI, Exim Tours and Anex Tour**. Monetization: free site,
optional "buy me a coffee" link and ads. Running costs must stay close to zero.

## Communication
- Talk to the user in **Polish**. Code, identifiers, comments, commit messages and docs in **English**.
- Keep explanations short; the user wants working results, not essays.
- Ask before anything hard to undo (dropping tables, deleting data, changing production config).

## Token economy (how to work in this repo)
- Don't recap diffs or restate what the user can see; report outcome + anything surprising.
- Locate with Grep/Glob first, then Read only the needed range. Don't read whole large files.
- **Raw API responses / JSON samples can be huge**: inspect them with
  `python scripts/json_shape.py <file>` (structure only; `--diff other.json` to compare) instead of
  reading the file.
- Never read generated or vendored files (`node_modules`, `dist`, `.venv`, `coverage`, lockfiles).
- Trim noisy command output (`-q`, `--tb=short`, `| Select-Object -First 50`); run targeted tests
  (`pytest tests/test_x.py -k name`) while iterating, the full suite before calling something done.
- SQL exploration: `LIMIT` and aggregate queries; never `SELECT *` on `raw_fetches` or snapshot tables.
- Don't spawn subagents unless asked.

## Scope of the PoC
In scope:
1. Ingestion of r.pl flight-only offers from their (undocumented) JSON endpoint, and (since
   2026-11-04) Itaka's from the RSC payload of their listing page (`ingest/sources/itaka.py`,
   ~150 requests, twice a day), and (since 2026-12-02) TUI's from its JSON search API
   (`ingest/sources/tui.py`, 12 requests, twice a day), and Exim's from the server-rendered HTML of
   its BlueVendo booking widget (`ingest/sources/exim.py`, 1 request, twice a day), and Anex's from
   its public SAMO ticket search (`ingest/sources/anex.py`, ~165 requests, twice a day). Same legal note
   as r.pl applies to all of them.
   More operators: skill `add-operator`, plan in `docs/operators-plan.md`.
2. Storage of raw responses + normalized flights + daily price snapshots in Postgres.
3. Transformation: rolling baseline, 15% deal rule, sensible-stay filter.
4. A minimal public page listing current deals with the "math proof".

5. Regular-airline reference price next to each deal (**display-only**, never changes the deal
   rule): Travelpayouts / Aviasales Data API, `python -m ingest.market`, tables `market_fares`,
   `market_fetches`, `airlines`, function `market_reference(as_of)`. Legal sources only: no
   scraping of Ryanair / Wizz / Google Flights.

6. PoC (2026-12-23): r.pl **last-minute packages** (flight + hotel), `python -m ingest.last_minute`, tables
   `package_prices`, `last_minute_deals`, function `compute_last_minute(as_of)` (migration 029). Never mixed
   with flights or their baseline. A deal = departs within `last_minute_days` (14), price <= the same offer's
   own average * (1 - discount_threshold) with `min_history_days` of history, not above its lowest price in the
   window, and not above the operator's own stated 30-day low.
   Itaka, Exim and Sun & Fun packages are coded but **off in production** until the user sets the repository
   variable `LAST_MINUTE_SOURCES`: skill `last-minute-providers`.

Out of scope (for now): operators not yet added via `add-operator`, user accounts, alerts/notifications,
other hotels/packages, mobile app.

## Tech stack
| Layer | Choice | Notes |
|---|---|---|
| Ingestion | Python 3.12, `httpx` or `requests`, stdlib `tomllib` | One script, CLI entry point |
| Scheduling | Supabase pg_cron → GitHub Actions `workflow_dispatch` (migration 020; GitHub `schedule` was unreliable): r.pl 3×/day, Itaka, TUI and Exim 2×/day in parallel jobs; Anex 2×/day from a Home Assistant add-on at home (`homeassistant-addon/`, its API 403s GitHub runners; deploy `homeassistant-addon/deploy.ps1`) | Public repo: Actions minutes are free; keep runs polite (one request at a time per site) |
| Database | Supabase (Postgres, free tier) | Schema via SQL migration files in repo |
| Transform | Plain SQL (views / SQL functions) in Postgres | No dbt/Airflow in the PoC |
| Frontend | Static site (Astro or plain HTML + JS) on Vercel | Reads an exported `deals.json`; no public DB access |
| Secrets | `.env` locally, GitHub/Vercel secrets in CI | Never commit secrets, cookies or tokens |
| Analytics | Vercel Web Analytics (free tier) | No product-analytics tools (Amplitude etc.) in the PoC |

Hosting: Vercel. If the user switches to Cloudflare Pages, use the Cloudflare API MCP server
(`https://mcp.cloudflare.com/mcp`); the old "Cloudflare Developer Platform" connector is deprecated and
disabled for this project.

## Repository layout (target)
```
ingest/            # Python package: config, http client, source parsers, db store, run.py
  sources/r_pl.py  # r.pl request building + JSON → FlightOffer mapping (one module per operator)
  sources/_common.py  # shared validation, bundle header, failure policy
config/            # sources.toml (URL, method, headers, payload template) — no secrets
db/migrations/     # 001_schema.sql, 002_seed_zones.sql, 003_transform.sql, ...
scripts/           # export_deals.py (DB → deals.json), helpers
web/               # frontend
tests/             # unit tests (parser) + SQL tests on synthetic data
.github/workflows/ # ingest.yml (dispatched by pg_cron; crawl.yml = one operator), web.yml, tests.yml
```

## Data source rules (r.pl)
- The endpoint is undocumented. Discover it with Claude in Chrome (network requests on r.pl flight
  search), then store URL/payload/headers in `config/sources.toml`; put cookies/tokens in `.env`.
- Be polite: low frequency, random delay between requests, cap requests per run, exponential backoff
  on 429/5xx honoring `Retry-After`, **stop the run on 403** (likely blocked) instead of retrying.
- Always save the raw JSON response (`raw_fetches` table, ~14-day retention) so data can be reparsed
  when the mapping changes.
- Expect the API shape to change without notice: parsing must fail loudly and log, never write garbage.
- Legal note: this is for a PoC. Before going public, the user plans to ask Rainbow for permission
  or an official feed. Don't build features that hide or disguise the scraper.

## Data model (essentials)
- `flights` — one row per distinct flight offer. Natural key `flight_key` =
  `operator|origin_iata|dest_iata|outbound_date|return_date[|flight_no]`.
  `stay_days = return_date - outbound_date`; one-way flights have `return_date = NULL`.
- `price_snapshots` — one row per flight per day (`snapshot_date` in Europe/Warsaw), upserted on each
  run: `price_last`, `price_min`, `seats_left`, `n_obs`, first/last observation timestamps.
  Prices are **per person, in PLN**.
- `destinations` (IATA → name, country, zone, optional `min_stay_override`) and
  `zones` (zone → `min_sensible_stay_days`).
- `pipeline_params` — single-row config: `window_days` (30), `discount_threshold` (0.15),
  `min_baseline_flights` (5), `min_history_days` (7), `baseline_stat` ('avg' | 'median'), `default_min_stay_days`,
  `include_one_way` (false).
- `deals` — materialized result per `as_of` date, used for export and deal history.

## Business logic (must stay exactly like this unless the user changes it)
**Segment** = same operator + same origin airport + same destination airport + same departure month.
(Per operator since 2026-11-04, migration 006: r.pl, Itaka, TUI, Exim and Anex sell seats on the same physical
flights, so a shared baseline would count one flight twice.)

**Sensible stay filter** (applied in the transform layer, before anything else):
- Resolve min stay: destination override → zone value → `default_min_stay_days`.
- Drop flights with `stay_days < min_stay`. Drop one-way flights unless `include_one_way`.
- Filtered-out flights do not count toward the baseline either.
- Seed zones roughly by flight time from Poland: short (≤3 h) 3 days, medium (3–5.5 h) 5 days,
  long (5.5–8 h) 7 days, exotic (>8 h) 7 days (was 9 until migration 024: weekly rotations). Values live in the table, not in code.

**Baseline (rolling average)** for a flight on date D:
- Use snapshots of flights in the same segment from `[D - window_days, D - 1]` — today's prices never
  pull the baseline down.
- **One vote per flight**: average each flight's prices over the window first, then aggregate across
  flights (avg, plus median shown alongside). A flight seen 30 times must not outweigh one seen once.
- No baseline (and no deal) if the segment has fewer than `min_baseline_flights` distinct flights,
  or fewer than `min_history_days` (7) distinct snapshot dates in the window (since 2026-11-05,
  migration 010: one day of history is a cross-section of other flights, not a price drop).

**Deal rule**: `current_price <= baseline * (1 - discount_threshold)` and the flight departs after D,
**and** the flight's own price dropped too: `current_price <= own_avg * (1 - discount_threshold)`, where
`own_avg` is the same flight's average over the same window; no own history = no deal (since 2026-12-02,
migration 018: 45 of 133 deals were flights whose price never moved, only cheaper than the month's mix).
A checked-bag surcharge the operator adds to every booking (only TUI: table `bag_fees`, same amounts in
`ingest/baggage.py`) is added to all prices on both sides of both comparisons (since 2026-12-24, migration
032). Stored prices stay as listed; `threshold_price` is the highest listed price that is still a deal.

**Proof** shown for every deal: current price, baseline (avg and median), threshold price,
discount %, number of flights and observations in the baseline, window dates. Example:
`1 249 zł ≤ 0.85 × 1 612 zł = 1 370 zł → 22.5% below average (14 flights, 312 obs, 2026-10-05…2026-11-03)`.

Cold start is expected: the first deals appear only after enough history accumulates. Don't fake them.

## Tools available in this environment
- **Claude in Chrome** — API discovery on r.pl (read network requests). Work in a new tab.
- **Supabase connector** — inspect tables before changing schema; apply migrations from
  `db/migrations/` files (keep repo and DB in sync); check advisors/logs when debugging.
  Prefer testing SQL locally (local Postgres or Supabase CLI) before applying to the remote project.
- **Vercel connector** — deployments and logs for the frontend.
- **Data plugin skills** — `data:sql-queries` / `data:write-query` for SQL, `data:explore-data` and
  `data:validate-data` for checking ingested data, `data:statistical-analysis` for tuning the
  threshold/window once there are 2–3 weeks of data.
- **dataviz** skill — the price-vs-baseline chart; **frontend-design** plugin — the deals page.
- **context7** plugin — current docs for Astro, Supabase, httpx, psycopg; use it instead of guessing APIs.
- **pyright-lsp** plugin — type errors on edit; config in `pyproject.toml` (`[tool.pyright]`, uses `.venv`).
- **Local Postgres 18** (scoop; superuser `postgres`, no password, localhost only). Start with
  `pg_ctl start -D "$env:USERPROFILE\scoop\apps\postgresql\current\data" -w`, then
  `python scripts/db_local.py` recreates `cfd_local` and applies all migrations. Default place to test SQL.
- **Supabase CLI** (`supabase`, v3) is installed for linking/diffs; no Docker, so no `supabase start`.

## Working conventions
- Every schema change = a new numbered migration file; never edit an applied migration.
- SQL logic must be testable with an `as_of` date parameter (no hidden `now()` inside core logic).
- Keep business parameters in `pipeline_params` / reference tables, not hardcoded.
- Write tests for: JSON → FlightOffer mapping (with a saved sample response), dedupe within a run,
  and the transform on synthetic data (planted deal is found; 3-day long-haul flight is dropped;
  segment with too few flights yields no deal; a 10% drop is not flagged).
- After merging a change to code Anex runs on (`ingest/run.py`, `http_client.py`, `store.py`, `config.py`,
  `models.py`, `sources/_common.py`, `sources/anex.py`): `homeassistant-addon/deploy.ps1` + Rebuild in HA. The
  `anex-health` job in `ingest.yml` fails until then.
- Ingestion supports `--dry-run` and `--from-file sample.json` for testing without the network/DB.
- Before calling something done: `ruff check .`, `pyright`, `pytest`, and for SQL changes run them against real data
  in Supabase and sanity-check a few results by hand.

## Product B lives elsewhere
Product B ("Pieluchy i paszporty", parents' service) moved on 2026-11-09 to its own private repo
`macslawinski/pieluchy-i-paszporty` (local `C:\Users\Lubcio\pieluchy-i-paszporty`) with its own Supabase project
and Vercel project. Its tables were dropped from this DB in migration 017. Don't add B code or tables here.

## Definition of done for the PoC
- Cron run collects r.pl flight-only offers reliably for 2+ weeks without manual fixes.
- Deals view returns plausible results with the proof fields filled.
- Public page shows current deals and their proof; donation link and ad slot in place.
