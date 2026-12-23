-- 029_last_minute.sql: last-minute packages (flight + hotel) that are really cheaper (PoC, r.pl only).
-- Filled by ingest/last_minute.py. Nothing here touches flights, their baseline or `deals`.

alter table pipeline_params
  add column last_minute_days integer not null default 14 check (last_minute_days > 0);

-- One row per offer per day. offer_key = operator|hotel+product|departure|days|room and board, so a
-- cheaper room or shorter stay is another offer, not a price drop.
create table package_prices (
    offer_key      text not null,
    departure_date date not null,
    snapshot_date  date not null,  -- Europe/Warsaw calendar day
    price          numeric(10, 2) not null check (price > 0),  -- PLN per person, 2 adults
    primary key (offer_key, snapshot_date)
);
create index package_prices_date_idx on package_prices (snapshot_date);
alter table package_prices enable row level security;

create table last_minute_deals (
    as_of           date not null,
    offer_key       text not null,
    departure_date  date not null,
    current_price   numeric(10, 2) not null,
    own_avg         numeric(10, 2) not null,
    own_min         numeric(10, 2) not null,
    threshold_price numeric(10, 2) not null,
    discount_pct    numeric(5, 2) not null,
    history_days    integer not null,
    window_start    date not null,
    window_end      date not null,
    details         jsonb not null,  -- display only: name, place, nights, board, airports, url
    primary key (as_of, offer_key)
);
alter table last_minute_deals enable row level security;

-- A real last-minute deal: leaves within last_minute_days, costs at least discount_threshold less
-- than the same offer's own average over the window, and was never cheaper in that window.
-- The operator's "last minute" label only means a near date: on 2026-12-23 none of r.pl's 17
-- discounted offers (of 688) was below the lowest 30-day price r.pl itself states.
create function compute_last_minute(p_as_of date)
returns table (offer_key text, departure_date date, current_price numeric, own_avg numeric,
               own_min numeric, threshold_price numeric, discount_pct numeric, history_days integer,
               window_start date, window_end date)
language sql stable
set search_path = ''
as $$
  select c.offer_key, c.departure_date, c.price, round(h.avg_price, 2), h.min_price,
         round(h.avg_price * (1 - p.discount_threshold), 2),
         round(100 * (1 - c.price / h.avg_price), 2),
         h.n_days, p_as_of - p.window_days, p_as_of - 1
  from public.package_prices c
  cross join public.pipeline_params p
  cross join lateral (
      select avg(s.price) as avg_price, min(s.price) as min_price, count(*)::integer as n_days
      from public.package_prices s
      where s.offer_key = c.offer_key
        and s.snapshot_date between p_as_of - p.window_days and p_as_of - 1  -- today never counts
  ) h
  where c.snapshot_date = p_as_of
    and c.departure_date between p_as_of + 1 and p_as_of + p.last_minute_days
    and h.n_days >= p.min_history_days
    and c.price <= h.avg_price * (1 - p.discount_threshold)
    and c.price <= h.min_price
$$;
