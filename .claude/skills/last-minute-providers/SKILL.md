---
name: last-minute-providers
description: Fetch, check, switch on or off, repair or add a provider of last-minute packages (flight + hotel) in charter-flight-deals - r.pl, Itaka, Exim, Sun & Fun, TUI, Anex (ingest/sources/*_lm.py). Use when the user says "pobierz oferty z Itaki", "włącz last minute z ...", "wyłącz Sun & Fun", "sprawdź dostawcę", "last minute nie działa", "dodaj biuro do last minute". For flight-only operators use add-operator; for flight deals use check-deals.
---

# Last-minute package providers

One module per provider in `ingest/sources/<code>_lm.py` (`SOURCE`, `crawl`, `parse`, `fetch_details`),
registered in `PROVIDERS` in `ingest/last_minute.py`, config in `config/sources.toml`. The deal rule is
shared and lives in SQL (`compute_last_minute`, migration 029): never put provider rules there.

| Source | Where the data comes from | One run (2026-12-23) | Own 30-day low |
|---|---|---|---|
| `r_pl_lm` | JSON API | 28 requests, 2406 offers | yes, in the details request |
| `itaka_lm` | JSON inside the listing page | 65 requests, ~6 min, 808 offers | yes, on most offers |
| `exim_lm` | JSON search API, charters only | 21 requests, ~2 min, 352 offers | no |
| `sunfun_lm` | GraphQL search | 60 requests, ~6 min, 437 offers | no |
| `tui_lm` | JSON search API of the flights, charters only | 21 requests, ~3 min, 2636 offers (2026-12-24) | no |
| `anex_lm` | HTML table of the SAMO search, charters with free seats only | 30 requests, ~2 min, 640 offers (2026-12-24, all from Poznań) | no |

## Fetch by hand (writes nothing)
`python -m ingest.last_minute --source itaka_lm --dry-run --save-raw <file outside the repo>`
Then `--from-file <file>` parses the saved bundle again without any request: use it while fixing a parser.
Don't repeat full crawls to debug; one is enough.

## Switch on / off in production
r.pl always runs. The others run only when the GitHub repository variable `LAST_MINUTE_SOURCES` names
them; without the variable none does. It changes production, so do it only when the user asks for it:
- on: `gh variable set LAST_MINUTE_SOURCES --body "itaka_lm exim_lm sunfun_lm tui_lm"` (list only those wanted)
- off: `gh variable delete LAST_MINUTE_SOURCES`
- state: `gh variable list`
- `anex_lm` ignores the variable: GitHub gets 403, so it runs in the Home Assistant add-on after the flights.
  On / off = `enabled` in `config/sources.toml`, then `homeassistant-addon/deploy.ps1` + Rebuild (skill `merge-pr`).

The module must be on `main` first. The next full run picks it up (00:17 or 16:17 UTC). Nothing else changes:
no migration, no deploy. First deals appear after 7 days of history; say so, don't fake them.

After the first run read the step's log, not only the job result (`continue-on-error` keeps it green):
`gh run view <id> --log | grep last_minute`, and expect about as many offers as in the table.
Exit codes: 1 = the site's format changed, 2 = disabled or no database, 3 = incomplete: stopped early (403, cap) or an odd day skipped.

## Repair
`ParseError` names the day, row and field. Save one bundle, compare with
`tests/fixtures/packages_sample.json` (`scripts/json_shape.py --diff`), fix the module, refresh the fixture.
403, captcha or a login page: stop, switch the provider off, tell the user. Never work around a block.

## Add a provider
1. Go / no-go: no login, captcha or anti-bot page for our own User-Agent; `robots.txt` allows the address;
   packages with flights from Poland. If not, note the reason in `docs/operators-plan.md` and stop.
2. Find one request per departure day (`rpl-discover` has the browser steps). Check on the site that the
   price is **per person for 2 adults, in PLN**, and that the built link opens the same offer and price.
3. Copy the closest module. The key is `operator|hotel|departure|days|airport|room.board`, so that a cheaper
   room or another airport is another offer, not a price drop. Drop photos and texts before saving raw data.
4. Watch what the site does on a day without flights: Exim lists later dates, Sun & Fun returns an error.
5. Config block, row in `PROVIDERS`, two real rows in the fixture, tests, `CONFIG.operators` in `app.js` if
   the operator is new, and the table above. Operators with a flights job run in it (`crawl.yml`); a
   packages-only one needs a job like `sunfun` in `ingest.yml`.
