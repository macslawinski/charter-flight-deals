# Plan: more charter operators (after r.pl and Itaka)

Drafted 2026-12-02. One operator at a time, same pattern as Itaka (`ingest/sources/itaka.py`, migration 007).
No schema change needed: segments are already per operator (migration 006).

**Status 2026-12-02: plan done.** TUI (#88), Exim (#89) and Anex (#90) are merged and on production;
Coral and Grecos rejected. The first TUI and Exim deals were checked on 2026-12-13;
Anex has none, because its prices never change (`ROADMAP.md`). Left: permission e-mails.

## Candidates
| Order | Operator | Flight-only sale | Status |
|---|---|---|---|
| 1 | **TUI Poland** (tui.pl) | Yes: "Bilety czarterowe" search at `/wyszukiwarka-lotow` | **done** (2026-12-02, `ingest/sources/tui.py`) |
| 2 | **Coral Travel** (coraltravel.pl) | No: `booking.coraltravel.pl` is a GDS for scheduled and low-cost airlines (Ryanair, Wizz…), no charter seats sold alone; only a timetable without prices | **rejected** (2026-12-02) |
| 3 | **Exim Tours** (exim.pl) | Yes: "Bilety lotnicze" = BlueVendo widget `aff.exim.pl` | **done** (2026-12-02, `ingest/sources/exim.py`) |
| 4 | **Anex Tour Poland** (anextour.com.pl) | Yes: `/search/avia`, "Czarter" tab, own airline (Mavi Gök) | **done** (2026-12-02, `ingest/sources/anex.py`, via the public SAMO ticket search) |
| 5 | Grecos (grecos.pl) | No: only a flight timetable, no flight-only sale (Itaka group) | **rejected** (2026-12-02) |
| – | Enter Air | Airline; sells only seats an operator releases, its terms warn against resellers | skip |
| – | fly.pl, wakacje.pl | Aggregators of the operators above, no own inventory | skip |

## Market check, departures from Poland (2026-12-23)
All ~45 organizers listed on wyszukiwarkawakacji.pl plus the airlines were considered. Coach, ski, pilgrimage and
city-break organizers and travel agents (wakacje.pl, EasyGo) have no charter offer of their own.

**Flight-only: nobody new.** The five operators already on the site are the ones that sell charter seats alone
through a public search.

**Last-minute packages** (skill `last-minute-providers`):

| Operator | Verdict |
|---|---|
| r.pl | live |
| Itaka, Exim Tours, Sun & Fun (Blue Style) | switched on 2026-12-24 (`ingest/sources/{itaka,exim,sunfun}_lm.py`) |
| Join UP! | no: ticket search needs a login; robots.txt forbids addresses with a query, so no package search |
| TUI | coded (`tui_lm.py`): charter packages from the same API as its flights. robots.txt forbids `/api/`, for both; the user decided on 2026-12-24 to fetch packages like the flights. Ask for both in the permission e-mail |
| Anex Tour | coded (`anex_lm.py`), runs from Home Assistant: search.anextour.com.pl, like the flights (that host has no robots.txt; the one of anextour.com.pl forbids addresses with a query) |
| Coral Travel (also Wezyr) | no: anti-bot page for our client |
| Nekera (Enter Air group) | no: 13 one-way flights sold by phone; robots.txt forbids its offer pages |
| Grecos | not now: its certificate chain does not verify; Greece and Cyprus, so little to sell in winter |
| Enter Air | no: sells only seats an operator gives back, and warns against tickets found through search engines |
| Best Reisen, ETI, Prima Holiday, Ecco Holiday, OnHolidays | no working site or search with charters found |

## TUI discovery notes (2026-12-02)
- `POST https://www.tui.pl/api/www/search/offers/charter`, JSON body:
  `{"offerType":"CHARTER","childrenBirthdays":[],"departuresCodes":[],"destinationsCodes":["AYT_CTR"],
  "numberOfAdults":2,"durationFrom":"1","durationTo":"30","site":"wyszukiwarka-lotow",
  "metaData":{"page":1,"pageSize":10,"sorting":"price"},"filters":[]}`.
- Works from Python with our User-Agent, **no cookie and no API key** (the browser also sends a public
  `tui-api-key` header; not needed, don't store it).
- Response: `pagination{page,pageSize,totalResults,pagesCount}`, `offers[]` with `departureFlight` /
  `returnFlight` (`flightNumber`, `airLineCode`, `departure/arrival.{date "dd.mm.yyyy",time,airportCode}`),
  `duration` (nights), `price.discountPerPersonPrice` (string, PLN per person), `offerCode`.
- `totalResults` is capped at 1500 without a destination filter, so crawl per destination code (`XXX_CTR`).
- **Pagination is broken** (solved): `page` is 0-based and pages p>0 are shifted, so offers get skipped
  (the site's own UI asks for page 1 and loses the first 9). Fix: one request per departure airport
  with `pageSize` 1500 (= the result cap), no paging. 12 requests per run, ~99.8% of reported offers.
- Origins with flights on 2026-12-02: WAW, KTW, POZ, WRO, GDN, BZG, RZE, KRK (~2200 offers, 17
  destinations; only SSH was missing from `destinations`, migration 019).
- One-way offers: none seen for AYT; check other destinations.

## Exim discovery notes (2026-12-02)
- `GET https://aff.exim.pl/index.php?affaction=flightticket&cmd=results&vars[ticketkind][]=3&...`
  (the iframe behind https://www.exim.pl/bilety-lotnicze). No cookie or token needed; `page` is ignored,
  one request returns every round trip in `startdatefrom..startdateto` (~600 rows, ~2 MB HTML).
- `ticketkind` 3 = round trip, 1 = one-way (7 positioning legs; skipped). Price is per person and the
  same for 1 and 2 adults (checked on 115 flights).
- Detail block per row has IATA codes and flight numbers; `FID_places` / `FID_dates` list the
  arrival side first (it is floated right). Parser rejects a non-Polish departure in case it flips.
- Winter 2026/27: WAW, KTW, GDN, KRK, POZ, WRO → HRG, RMF, DJE, SSH (all already in `destinations`).

## Anex discovery notes (2026-12-02)
- Metadata from the JSON API `https://webapi.anextour.com.pl/Ticket/...` (no cookie or key):
  `Sources?withCharter=true` (origins; Polish ones have `stateISO` "PL"), `Targets?source=<id>`,
  `Checkins` / `Checkouts?freightBack=true&source=&target=` (bitmap of valid dates from `startDate`).
- The webapi `Prices` endpoint answers **401** to a non-browser client (works in the browser), so it
  is **not used**: spoofing browser headers would disguise the scraper.
- Prices instead come from Anex's public SAMO booking front end, which answers our honest
  User-Agent: `GET https://search.anextour.com.pl/tickets?samo_action=PRICES&TOWNFROMINC=&PORTFROMINC=
  &TOWNTOINC=&PORTTOINC=&CHECKIN=YYYYMMDD&CHECKOUT=YYYYMMDD&CHECKIN_DELTA=2&CHECKOUT_DELTA=2&ADULT=1...`
  -> a jQuery script with the result HTML (`.ehtml("...")`); `data-cat-price` is per person in PLN
  (1 adult 1 320 zl = the site's 2 640 zl for 2 adults). `*_DELTA=2` covers +-2 days on both dates.
- Crawl (user's choice): outbound dates within 60 days, 5-day windows, ~7 and ~14 nights each.
  First run: 164 requests (36 metadata + 128 prices), 8 min, 876 round trips; in winter only Egypt
  (HRG, RMF, SSH) from GDN/KTW/POZ/WAW, Turkey starts in April. All destinations were already seeded.
- Still include Anex in the permission e-mails before going public.

## Steps per operator
Record of how TUI, Exim and Anex were added (2026-12-02). For a new operator follow the skill `add-operator`,
which is kept current: the CI jobs and shared parser helpers have changed since.

1. [x] **Discovery** (skill `rpl-discover`, Claude in Chrome, new tab): find the flight-only search endpoint in
   network requests; note pagination, request count for a full crawl, required cookies/headers.
   Save a trimmed sample response as `tests/fixtures/<op>_sample.json`.
   Go/no-go: stop if it needs login, a captcha or anything that would mean disguising the scraper.
2. [x] **Config**: `[<op>]` section in `config/sources.toml` (URL, method, headers, payload template, request cap,
   delays). Cookies/tokens only in `.env` + GitHub secrets.
3. [x] **Parser**: `ingest/sources/<op>.py` with the same interface as `itaka.py` (`crawl`, `parse` → `FlightOffer`,
   loud `ParseError` on unexpected shape); register in `PARSERS` in `ingest/run.py`.
   `flight_key` uses the operator name, e.g. `tui|KTW|AYT|2027-05-10|2027-05-17`.
4. [x] **Tests**: `tests/test_<op>.py`: fixture → offers mapping, dedupe within a run, one-way handling.
5. [x] **Destinations**: (TUI: migration 019; Exim, Anex: nothing missing) new migration seeding IATA codes missing from `destinations` (zone by median flight time,
   same rule as 003/007); otherwise they fall back to `default_min_stay_days` (3).
   Query after the first dry run: destinations in the parsed offers without a row.
6. [x] **Workflow**: own job in `.github/workflows/ingest.yml` with `continue-on-error`, like `itaka`;
   add it to the deploy job's `needs`. Frontend: per-operator `staleAfterHours` in `web/public/app.js`.
7. [x] **Verify**: `python -m ingest.run --source <op> --dry-run`, one real run, `ruff check .`, `pyright`,
   `pytest`; after ~7 days of history run `check-deals` (cold start: no deals for this operator before that).
8. [x] **Docs**: CLAUDE.md scope line + data source note; this file's status column.

## Cross-cutting
- **Actions minutes**: repo is public since ~end of Nov 2026, so standard runners are free. Itaka back to
  2×/day: **done** (2026-12-02).
- **Same physical flight, several operators**: TUI, Coral, r.pl and Itaka often sell seats on the same
  Enter Air flight. Baselines are per operator, so no double counting; the page groups them into one card
  (question 1 below), and `/ten-sam-lot` compares the prices.
- **Legal** (still to do): same as r.pl: ask each operator for permission or an official feed before promoting the site.
  The repo being public makes this more pressing.
- **Politeness**: one request at a time per site, random delay, cap per run, stop on 403.

## Open questions (user)
1. ~~Grouping duplicates across operators on the page: yes/no?~~ **Answered (2026-12-02):** yes. Match = same route, dates **and** flight number (route+dates alone is often another flight); one card per flight (cheapest deal), other operators' prices listed under it (`also` in deals.json).
2. ~~Frequency for new operators: 1×/day enough, or 2×/day like Itaka?~~ **Answered:** 2×/day (all new operators run 2×/day).
