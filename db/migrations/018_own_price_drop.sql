-- 018_own_price_drop.sql: a deal must also be a drop of the flight's own price.
-- On 2026-12-02, 45 of 133 deals had an unchanged price for 28 days: they were only cheaper than
-- the segment average (e.g. a 24 Dec departure vs New Year trips in the same month). The page
-- promises "at least 15% less than usual", so the flight's own window average must also be
-- beaten by discount_threshold. own_avg uses the same window and price column (price_last) as the
-- baseline; a flight with no own snapshots in the window has no own_avg and yields no deal.
-- The segment baseline, stay filter and history rules are unchanged (see 010_min_history_days.sql).

alter table deals
    add column own_avg      numeric(10, 2),  -- null only on rows written before this migration
    add column own_drop_pct numeric(5, 2);

drop function compute_deals(date);  -- return type changes, create or replace cannot do that

create function compute_deals(p_as_of date)
returns table (
    as_of            date,
    flight_key       text,
    current_price    numeric,
    baseline_avg     numeric,
    baseline_median  numeric,
    baseline_used    numeric,
    threshold_price  numeric,
    discount_pct     numeric,
    baseline_flights integer,
    baseline_obs     integer,
    window_start     date,
    window_end       date,
    own_avg          numeric,
    own_drop_pct     numeric
)
language sql
stable
set search_path = public
as $$
    with p as (
        select * from pipeline_params
    ),
    cur as (
        select e.flight_key, e.operator, e.origin_iata, e.dest_iata, e.dep_month,
               s.price_last as price
        from eligible_flights e
        join price_snapshots s on s.flight_key = e.flight_key and s.snapshot_date = p_as_of
        where e.outbound_date > p_as_of
    ),
    in_window as (
        select e.operator, e.origin_iata, e.dest_iata, e.dep_month, e.flight_key,
               s.snapshot_date, s.price_last, s.n_obs
        from eligible_flights e
        join price_snapshots s on s.flight_key = e.flight_key
        cross join p
        where s.snapshot_date between p_as_of - p.window_days and p_as_of - 1
    ),
    per_flight as (
        select operator, origin_iata, dest_iata, dep_month, flight_key,
               avg(price_last) as avg_price,
               sum(n_obs)      as n_obs
        from in_window
        group by operator, origin_iata, dest_iata, dep_month, flight_key
    ),
    seg_days as (
        select operator, origin_iata, dest_iata, dep_month,
               count(distinct snapshot_date)::integer as n_days
        from in_window
        group by operator, origin_iata, dest_iata, dep_month
    ),
    seg as (
        select operator, origin_iata, dest_iata, dep_month,
               avg(avg_price)                                                  as b_avg,
               percentile_cont(0.5) within group (order by avg_price)::numeric as b_median,
               count(*)::integer                                               as n_flights,
               sum(n_obs)::integer                                             as n_obs
        from per_flight
        group by operator, origin_iata, dest_iata, dep_month
    ),
    scored as (
        select c.flight_key, c.price, seg.b_avg, seg.b_median, seg.n_flights, seg.n_obs, sd.n_days,
               case when p.baseline_stat = 'median' then seg.b_median else seg.b_avg end as used,
               own.avg_price as own_avg,
               p.discount_threshold, p.window_days, p.min_baseline_flights, p.min_history_days
        from cur c
        join seg using (operator, origin_iata, dest_iata, dep_month)
        join seg_days sd using (operator, origin_iata, dest_iata, dep_month)
        join per_flight own on own.flight_key = c.flight_key  -- no own history, no deal
        cross join p
    )
    select p_as_of,
           flight_key,
           price,
           round(b_avg, 2),
           round(b_median, 2),
           round(used, 2),
           round(used * (1 - discount_threshold), 2),
           round(100 * (1 - price / used), 2),
           n_flights,
           n_obs,
           p_as_of - window_days,
           p_as_of - 1,
           round(own_avg, 2),
           round(100 * (1 - price / own_avg), 2)
    from scored
    where n_flights >= min_baseline_flights
      and n_days >= min_history_days
      and price <= used * (1 - discount_threshold)
      and price <= own_avg * (1 - discount_threshold)
$$;

create or replace function refresh_deals(p_as_of date)
returns integer
language plpgsql
set search_path = public
as $$
declare
    n integer;
begin
    delete from deals where deals.as_of = p_as_of;
    insert into deals (as_of, flight_key, current_price, baseline_avg, baseline_median,
                       baseline_used, threshold_price, discount_pct, baseline_flights,
                       baseline_obs, window_start, window_end, own_avg, own_drop_pct)
    select * from compute_deals(p_as_of);
    get diagnostics n = row_count;
    return n;
end;
$$;

-- A new function starts with execute granted to public; lock both down again.
revoke execute on function compute_deals(date), refresh_deals(date) from public;
do $$
begin
    if exists (select 1 from pg_roles where rolname = 'anon') then  -- Supabase only
        revoke execute on function compute_deals(date), refresh_deals(date) from anon, authenticated;
    end if;
end;
$$;
