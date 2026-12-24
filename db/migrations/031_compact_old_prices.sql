-- 031_compact_old_prices.sql: 95% of daily price rows only repeat the day before (2026-12-23), and
-- they fill the free plan's 500 MB. This function folds each run of equal daily prices older than
-- p_keep_days into its first row: snapshot_date = first day, last_observed_at = last time seen,
-- n_obs = sum. No price change and no gap in sales is lost.
--
-- It DELETES rows. Creating it changes nothing: it runs only when called, by hand.
--     select compact_old_prices(current_date);
--
-- Left alone, because other queries need their daily rows: the last 35 days (30-day baseline
-- window), the last 28 days before departure (/kupic-czy-czekac) and flights that were ever a deal
-- (archive, outcomes after a deal).
create function compact_old_prices(p_as_of date, p_keep_days integer default 35)
returns integer
language sql
set search_path = public
as $$
    with old as (
        select s.flight_key, s.snapshot_date, s.n_obs, s.last_observed_at,
               s.price_last = lag(s.price_last) over w and s.price_min = lag(s.price_min) over w
               -- the previous row may be a folded run itself: it ends on its last_observed_at
               and s.snapshot_date = (lag(s.last_observed_at) over w at time zone 'Europe/Warsaw')::date + 1
                   as repeats
        from price_snapshots s
        join flights f using (flight_key)
        where s.snapshot_date < p_as_of - greatest(p_keep_days, 35)
          and s.snapshot_date < f.outbound_date - 28
          and not exists (select 1 from deals d where d.flight_key = s.flight_key)
        window w as (partition by s.flight_key order by s.snapshot_date)
    ),
    numbered as (
        select *, count(*) filter (where repeats is not true)
                      over (partition by flight_key order by snapshot_date) as run
        from old
    ),
    runs as (
        select flight_key, min(snapshot_date) as first_day, max(snapshot_date) as last_day,
               sum(n_obs)::integer as n_obs, max(last_observed_at) as last_observed_at
        from numbered
        group by flight_key, run
        having count(*) > 1
    ),
    folded as (
        update price_snapshots s set n_obs = r.n_obs, last_observed_at = r.last_observed_at
        from runs r
        where s.flight_key = r.flight_key and s.snapshot_date = r.first_day
    ),
    gone as (
        delete from price_snapshots s using runs r
        where s.flight_key = r.flight_key and s.snapshot_date > r.first_day and s.snapshot_date <= r.last_day
        returning 1
    )
    select count(*)::integer from gone
$$;

revoke execute on function compact_old_prices(date, integer) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then  -- Supabase only
        revoke execute on function compact_old_prices(date, integer) from anon, authenticated;
    end if;
end;
$$;
