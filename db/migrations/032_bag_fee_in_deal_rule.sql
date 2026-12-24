-- 032_bag_fee_in_deal_rule.sql: count a mandatory checked-bag surcharge in the deal rule.
-- TUI's listed price excludes the bag its next booking step adds by itself, so a 15% drop of the
-- listed price is a smaller drop of what people pay: 8 of 69 TUI deals on 2026-12-23 were under 15%
-- with the bag. The surcharge is the same for every flight of a segment (one operator, one
-- destination), so it is simply added to both sides of both comparisons.
--
-- Stored prices stay as the operator lists them. threshold_price is the highest LISTED price that is
-- still a deal; discount_pct and own_drop_pct are with the bag. Operators with the bag in the price
-- get the same results as before. Deals already stored are not recomputed.

create table bag_fees (  -- no row = the bag is in the listed price, or nobody checked
    operator text    not null,
    zone     text    not null references zones (zone),
    fee_pln  integer not null check (fee_pln > 0),  -- per person, both ways
    primary key (operator, zone)
);
alter table bag_fees enable row level security;

-- Checked by hand 2026-12-23. ingest/baggage.py has the same amounts for the pages; a test compares them.
insert into bag_fees (operator, zone, fee_pln) values
    ('tui', 'short', 140), ('tui', 'medium', 140), ('tui', 'long', 140), ('tui', 'exotic', 430);

create or replace function compute_deals(p_as_of date)  -- same return type: keeps the revoked grants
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
               s.price_last as price, coalesce(b.fee_pln, 0) as bag
        from eligible_flights e
        join price_snapshots s on s.flight_key = e.flight_key and s.snapshot_date = p_as_of
        left join destinations d on d.iata = e.dest_iata
        left join bag_fees b on b.operator = e.operator and b.zone = d.zone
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
        select c.flight_key, c.price, c.bag, seg.b_avg, seg.b_median, seg.n_flights, seg.n_obs, sd.n_days,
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
           round((used + bag) * (1 - discount_threshold) - bag, 2),
           round(100 * (1 - (price + bag) / (used + bag)), 2),
           n_flights,
           n_obs,
           p_as_of - window_days,
           p_as_of - 1,
           round(own_avg, 2),
           round(100 * (1 - (price + bag) / (own_avg + bag)), 2)
    from scored
    where n_flights >= min_baseline_flights
      and n_days >= min_history_days
      and price + bag <= (used + bag) * (1 - discount_threshold)
      and price + bag <= (own_avg + bag) * (1 - discount_threshold)
$$;
