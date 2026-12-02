# Plan: more charter operators (after r.pl and Itaka)

Drafted 2026-12-02. One operator at a time, same pattern as Itaka (`ingest/sources/itaka.py`, migration 007).
No schema change needed: segments are already per operator (migration 006).

## Candidates
| Order | Operator | Flight-only sale | Status |
|---|---|---|---|
| 1 | **TUI Poland** (tui.pl) | Yes: "Bilety czarterowe" search at `/wyszukiwarka-lotow` | **done** (2026-12-02, `ingest/sources/tui.py`) |
| 2 | **Coral Travel** (coraltravel.pl) | No: `booking.coraltravel.pl` is a GDS for scheduled and low-cost airlines (Ryanair, Wizz…), no charter seats sold alone; only a timetable without prices | **rejected** (2026-12-02) |
| 3 | **Exim Tours** (exim.pl) | Yes: "Bilety lotnicze" = BlueVendo widget `aff.exim.pl` | **done** (2026-12-02, `ingest/sources/exim.py`) |
| 4 | **Anex Tour Poland** (anextour.com.pl) | Yes: `/search/avia`, "Czarter" tab, own airline (Mavi Gök) | **blocked** (2026-12-02): `Prices` answers 401 to a non-browser client; ask Anex for permission/feed |
| 5 | Grecos (grecos.pl) | No: only a flight timetable, no flight-only sale (Itaka group) | **rejected** (2026-12-02) |
| – | Enter Air | Airline; sells only seats an operator releases, its terms warn against resellers | skip |
| – | fly.pl, wakacje.pl | Aggregators of the operators above, no own inventory | skip |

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

## Anex discovery notes (2026-12-02): blocked
- JSON API `https://webapi.anextour.com.pl/Ticket/...`, no cookie or key: `Sources?withCharter=true`
  (origins; Polish ones have `stateISO` "PL"), `Targets?source=<id>` (destinations), `Checkins` /
  `Checkouts?freightBack=true&source=&target=` (bitmap of valid dates from `startDate`, no prices),
  `Prices?source=&target=&checkin=YYYYMMDD&checkout=YYYYMMDD&adult=1&withCharter=true&withRegular=false
  &currencyInc=4&classId=0&child=0&ages=false&directFlight=false` -> `Tickets_PRICES[]` with IATA
  codes, flight numbers (`FreightName` "4M 872"), `TotalCost`.
- `Prices` only answers an **exact** checkin/checkout pair (a wide range returns `[]`).
- 19 routes from 8 Polish airports (GDN, KTW, KRK, POZ, RDO, RZE, WAW, WRO) to AYT, HRG, RMF, SSH,
  BJV, DLM, ADB; 1472 outbound dates in the bitmaps, 317 within 120 days, 141 within 60 days.
- Full crawl = one request per (route, outbound, return) = thousands per run; even 120 days with
  7/14-night returns is ~650 requests (Itaka: ~300). The user picked a 60-day window with 7/14-night
  stays (~300 requests).
- **Blocked:** from Python with our honest User-Agent, `Sources`/`Checkins` answer 200 but `Prices`
  answers **401** (the same URL works from the browser without cookies, so it gates on browser
  headers such as Origin/Referer or User-Agent). Spoofing those would disguise the scraper, which the
  project rules out. Next step: include Anex in the permission e-mails and ask for a feed or for
  access with our User-Agent.

## Steps per operator
1. **Discovery** (skill `rpl-discover`, Claude in Chrome, new tab): find the flight-only search endpoint in
   network requests; note pagination, request count for a full crawl, required cookies/headers.
   Save a trimmed sample response as `tests/fixtures/<op>_sample.json`.
   Go/no-go: stop if it needs login, a captcha or anything that would mean disguising the scraper.
2. **Config**: `[<op>]` section in `config/sources.toml` (URL, method, headers, payload template, request cap,
   delays). Cookies/tokens only in `.env` + GitHub secrets.
3. **Parser**: `ingest/sources/<op>.py` with the same interface as `itaka.py` (`crawl`, `parse` → `FlightOffer`,
   loud `ParseError` on unexpected shape); register in `PARSERS` in `ingest/run.py`.
   `flight_key` uses the operator name, e.g. `tui|KTW|AYT|2027-05-10|2027-05-17`.
4. **Tests**: `tests/test_<op>.py`: fixture → offers mapping, dedupe within a run, one-way handling.
5. **Destinations**: new migration seeding IATA codes missing from `destinations` (zone by median flight time,
   same rule as 003/007); otherwise they fall back to `default_min_stay_days` (3).
   Query after the first dry run: destinations in the parsed offers without a row.
6. **Workflow**: own job in `.github/workflows/ingest.yml` with `continue-on-error`, like `itaka`;
   add it to the deploy job's `needs`. Frontend: per-operator `staleAfterHours` in `web/public/app.js`.
7. **Verify**: `python -m ingest.run --source <op> --dry-run`, one real run, `ruff check .`, `pyright`,
   `pytest`; after ~7 days of history run `check-deals` (cold start: no deals for this operator before that).
8. **Docs**: CLAUDE.md scope line + data source note; this file's status column.

## Cross-cutting
- **Actions minutes**: repo is public since ~end of Nov 2026, so standard runners are free. Itaka back to
  2×/day (done with this plan's PR).
- **Same physical flight, several operators**: TUI, Coral, r.pl and Itaka often sell seats on the same
  Enter Air flight. Baselines are per operator, so no double counting; the page may show the same flight
  2–3×. Open decision: group by (origin, dest, dates, flight_no) and show the cheapest operator + others.
- **Legal**: same as r.pl: ask each operator for permission or an official feed before promoting the site.
  The repo being public makes this more pressing.
- **Politeness**: one request at a time per site, random delay, cap per run, stop on 403.

## Open questions (user)
1. Grouping duplicates across operators on the page: yes/no?
2. Frequency for new operators: 1×/day enough, or 2×/day like Itaka?
