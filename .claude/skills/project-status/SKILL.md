---
name: project-status
description: Quick read-only status of charter-flight-deals - did the crawls run, is every operator's data fresh and complete, how many deals today, is the page deployed, open PRs, what is due in ROADMAP.md. Use whenever the user asks "sprawdź stan projektu", "jak tam projekt", "co dziś", "sprawdź czy wszystko ok", "jaki mamy status", "co dalej". To check that the deals themselves are computed correctly use check-deals instead.
---

# Project status

Two calls, one short answer. Change nothing; if something is broken, say what and propose the fix.

## 1. Runs, PRs, working copy
```bash
gh run list --workflow ingest.yml --limit 7 --json databaseId,createdAt,conclusion --jq '.[] | "\(.databaseId) \(.createdAt) \(.conclusion)"'
gh run list --workflow web.yml --limit 2 --json createdAt,conclusion,event --jq '.[] | "web \(.createdAt) \(.conclusion) \(.event)"'
gh pr list --json number,title,isDraft --jq '.[] | "PR \(.number) \(.title) draft=\(.isDraft)"'
git status -sb
```
Scheduled runs: 00:17, 08:17 (r.pl only) and 16:17 UTC; extra ones in between are hourly retries. The page is
deployed inside `ingest.yml`, so `web.yml` lists only pushes and manual runs. For a failed run see which job it was:
`gh run view <id> --json jobs --jq '.jobs[] | "\(.name) \(.conclusion)"'`. A crawl that failed does not fail the
run (`continue-on-error`), so trust the query below, not the green mark.

## 2. Data (Supabase connector, `execute_sql`)
```sql
with today as (select (now() at time zone 'Europe/Warsaw')::date as d),
fetches as (
    select operator,
           max(fetched_at) filter (where parse_ok and not coalesce((response->>'truncated')::boolean, false)) as last_ok,
           count(*) filter (where parse_ok is not true or (response->>'truncated')::boolean) as failed_48h
    from raw_fetches where fetched_at > now() - interval '48 hours' group by 1),
daily as (
    select f.operator, s.snapshot_date, count(*) as n
    from price_snapshots s join flights f using (flight_key), today
    where s.snapshot_date > today.d - 8 group by 1, 2),
flights_n as (
    select operator, max(n) filter (where snapshot_date = today.d) as today,
           percentile_cont(0.5) within group (order by n) filter (where snapshot_date < today.d) as median_7d
    from daily, today group by 1),
deals_n as (
    select f.operator, count(*) as deals from deals d join flights f using (flight_key), today
    where d.as_of = today.d group by 1)
select operator, round(extract(epoch from now() - last_ok) / 3600) as hours_since_ok, failed_48h,
       today as flights_today, median_7d, deals,
       pg_database_size(current_database()) / 1024 / 1024 as db_mb
from fetches full join flights_n using (operator) full join deals_n using (operator) order by 1;
```

| Problem | Sign |
|---|---|
| Stale operator | `hours_since_ok` over 20 (r.pl) or 30 (the others), or an operator missing from the result |
| Crawl incomplete | `flights_today` more than 20% under `median_7d`, or `failed_48h` > 0 with no later success |
| Database filling up | `db_mb` over 400 (free plan 500 MB, shared with Product B): time for `compact_old_prices` |

Normal, don't report as a problem: Anex has no deals (fixed prices); `r_pl_lm` and `travelpayouts` have no flights;
no numbers for today before the first run of the day (~01:45 Warsaw).

A failed fetch: `select operator, fetched_at, parse_error, response->>'fetch_error' from raw_fetches where ...`
with a `LIMIT`. Site changed: skill `rpl-discover`. 403: stop, don't re-run.

## 3. What is due
`ROADMAP.md`, sections Ongoing and Next: name items whose date has passed or falls within 7 days.

## Report (Polish, short)
First line: all fine, or what is broken. Then a table (operator, last good fetch, flights today, deals) and, if
any, open PRs, dates that are due and one suggested next step.
