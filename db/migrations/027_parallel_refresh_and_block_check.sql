-- 027_parallel_refresh_and_block_check.sql: two fixes for parallel and failed ingest runs.
--
-- 1. refresh_deals: operator jobs run in parallel and each ends with refresh_deals for the same
--    day. Overlapping refreshes both inserted the same (as_of, flight_key): the second one failed
--    on the primary key and rolled back its operator's prices too, or it overwrote the day's deals
--    without seeing the other's prices. They now queue on a lock held until commit, and the
--    statements after the lock see everything committed before it.
-- 2. ingest_retry_due: "blocked" is BlockedError's text "403 from <url>", not any "403": request
--    URLs in other errors contain ids and dates (pakietId=..., CHECKIN=20270403).
--
-- `create or replace` keeps the existing grants (execute stays revoked from public/anon).

create or replace function refresh_deals(p_as_of date)
returns integer
language plpgsql
set search_path = public
as $$
declare
    n integer;
begin
    perform pg_advisory_xact_lock(hashtext('refresh_deals'));
    delete from deals where deals.as_of = p_as_of;
    insert into deals (as_of, flight_key, current_price, baseline_avg, baseline_median,
                       baseline_used, threshold_price, discount_pct, baseline_flights,
                       baseline_obs, window_start, window_end, own_avg, own_drop_pct)
    select * from compute_deals(p_as_of);
    get diagnostics n = row_count;
    return n;
end;
$$;

create or replace function public.ingest_retry_due(p_now timestamptz)
returns text[]
language sql
stable
set search_path = ''
as $$
  with ops(op, hours) as (
    values ('r_pl', array[0, 8, 16]), ('itaka', array[0, 16]),
           ('tui', array[0, 16]), ('exim', array[0, 16])
  ),
  slot as (  -- latest slot that started at least 55 min ago (runs time out after 30)
    select op, max(s) as slot_at
    from ops, unnest(hours) h, generate_series(0, 1) back,
         lateral (select ((date_trunc('day', p_now at time zone 'UTC') - back * interval '1 day'
                           + h * interval '1 hour' + interval '17 minutes')
                          at time zone 'UTC') as s) t
    where s <= p_now - interval '55 minutes'
    group by op
  )
  select coalesce(array_agg(op order by op), '{}')
  from slot
  where not exists (  -- clean fetch since the slot: done
          select 1 from public.raw_fetches r
          where r.operator = slot.op and r.fetched_at >= slot.slot_at - interval '5 minutes'
            and r.fetched_at <= p_now
            and r.parse_ok and not coalesce((r.response->>'truncated')::boolean, false))
    and not exists (  -- blocked since the slot: stop until the next scheduled run
          select 1 from public.raw_fetches r
          where r.operator = slot.op and r.fetched_at >= slot.slot_at - interval '5 minutes'
            and r.fetched_at <= p_now
            and r.response->>'fetch_error' like '%403 from %');
$$;
