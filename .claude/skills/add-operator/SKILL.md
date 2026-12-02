---
name: add-operator
description: Add a new Polish charter tour operator (TUI, Coral Travel, Exim, Anex, Grecos, ...) to charter-flight-deals end to end - verify it sells flight-only seats, discover its endpoint in Chrome, then config, parser module, tests, destinations migration, GitHub Actions job, frontend operator entry and docs. Use whenever the user wants another operator or charter source ("dodaj TUI", "dodaj operatora", "nowe biuro podróży", "zacznij od Coral", "kolejny touroperator", "rozszerz o ..."), or picks the next row of docs/operators-plan.md. For fixing an operator that is already wired in, use rpl-discover instead.
---

# Add a charter operator

Goal: a new operator that the cron crawls politely, whose offers land in `flights` / `price_snapshots`
under its own `operator` code, and that shows up on the page. The plan and status table live in
`docs/operators-plan.md`; r.pl and Itaka are the working examples (`ingest/sources/r_pl.py`,
`ingest/sources/itaka.py`, migration `007_seed_itaka_destinations.sql`).

No schema change is needed: segments and baselines are already per operator (migration 006), so a new
operator never mixes into another's averages.

## Pick a code first
Short snake_case, used everywhere: `OPERATOR` in the module, `--source`, `flight_key` prefix, the
`[sources.<code>]` block, `CONFIG.operators` in the frontend, fixture names. E.g. `tui`, `coral`, `exim`.
Changing it later means rewriting stored keys, so settle it before the first real run.

## Step 0 – go / no-go (before writing code)
Open the operator's site in Chrome (load `anthropic-skills:chrome-browser`, new tab) and check:
- there is a **flight-only** search ("tylko lot", "bilety lotnicze", "przeloty"), not just packages;
- results come without login, captcha or anti-bot challenge.

If either fails, stop, mark the row in `docs/operators-plan.md` as `rejected: <reason>` and report.
The legal plan is to ask operators for permission; a scraper that has to hide or fight the site would
undermine that, so a block is an answer, not an obstacle.

## Step 1 – discovery, fixture, parser
Follow the `rpl-discover` skill steps 2–7 with the operator's names substituted (it holds the
politeness rules, secret handling, `json_shape.py` usage and fixture trimming). Specifics:
- Module `ingest/sources/<code>.py` with the same interface as the others: `OPERATOR = "<code>"`,
  `crawl(client, source, today) -> dict` (the raw bundle; keep within `max_requests_per_run`) and
  `parse(data, observed_at) -> list[FlightOffer]` that raises `ParseError` with the path on surprises.
  Copy the small `_req` / `_iata` / `_date` helpers pattern from `itaka.py` rather than inventing a
  shared abstraction; two near-copies are cheaper than a premature base class.
- Register it in `PARSERS` in `ingest/run.py`.
- Note the request count for a full crawl and the time per request: it sets the job timeout.
- Prices must be **per person in PLN**. Check against the site with 2 passengers; many operators show
  the total.
- Flight number: include it in `flight_key` if the source gives one (same as r.pl), so two flights on
  the same day and route stay separate.

Tests in `tests/test_<code>.py`, modelled on `tests/test_itaka.py`: mapping from the fixture, one-way
handling, `flight_key`, dedupe within a run, a malformed input raising `ParseError`.

## Step 2 – destinations
Do one real `--dry-run` with `--save-raw` to a gitignored path, then list destination IATA codes in
the parsed offers that have no row in `destinations` (Supabase, `select iata from destinations`).
Without a row a destination falls back to `default_min_stay_days` (3), so a 3-day long-haul trip would
pass the sensible-stay filter.
Seed them with a new migration via the `apply-migration` skill, same layout as 007: zone by median
outbound flight time from Poland (short ≤3 h, medium ≤5.5 h, long ≤8 h, exotic >8 h), Polish names,
a comment with the duration and sample size per row.

## Step 3 – schedule and page
- `.github/workflows/ingest.yml`: a job copied from `itaka` (own job = parallel and one request at a
  time per site), `continue-on-error: true` on the crawl step, `timeout-minutes` ≈ 1.5× the measured
  crawl, the same `if:` schedule pattern, and add the job to the `web` job's `needs`. Secrets only if
  the cookie turned out to be required.
- `web/public/app.js`, `CONFIG.operators`: `<code>: { name, url (the operator's flight-only page),
  staleAfterHours }`. `staleAfterHours` ≈ the gap between its runs + ~6 h.
- The repo is public, so Actions minutes are free; frequency is a politeness choice (default 2×/day).

## Step 4 – verify and document
- `ruff check .`, `pyright`, `pytest` (full suite).
- One real run (`python -m ingest.run --source <code>`), then counts in Supabase: rows in `flights`
  and today's `price_snapshots` for the operator, and how many fall to the stay filter.
- Deals only appear after `min_history_days` (7) of history: say so, don't fake it. Suggest running
  `check-deals` in about a week.
- Update `CLAUDE.md` (scope item 1 and the scheduling row) and the status column in
  `docs/operators-plan.md`.
- Branch `feat/<code>-source`, one PR; after merge give the prod link (memory: always-preview-link).

## Report to the user (Polish, short)
- go / no-go and why,
- endpoint (method + path, no secrets), cookie required yes/no, requests and minutes per run,
- offers parsed, destinations added, first-run counts,
- PR link and when the first deals can appear.
