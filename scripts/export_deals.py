"""Export current deals from Postgres to web/public/deals.json (consumed by the static site).

    python scripts/export_deals.py [--out web/public/deals.json] [--database-url URL]

The page never talks to the database; this file is the whole public interface. It also carries a
small `status` block so the page can explain the cold start honestly instead of showing nothing.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import unicodedata
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from leave_days import leave_days

from ingest import store
from ingest.airports import POLISH_AIRPORTS
from ingest.baggage import bag_fee
from ingest.config import load_settings

DEFAULT_OUT = REPO_ROOT / "web" / "public" / "deals.json"
SCHEMA_VERSION = 1

log = logging.getLogger("export")


def origin_name(code: str) -> str:
    return POLISH_AIRPORTS[code][0] if code in POLISH_AIRPORTS else code


def slugify(text: str) -> str:
    text = text.replace("ł", "l").replace("Ł", "L")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def route_slug(origin_iata: str, dest_name: str, dest_iata: str) -> str:
    """URL slug of a route page (build_pages.py), e.g. 'katowice-hurghada-hrg'; IATA keeps it unique."""
    return f"{slugify(origin_name(origin_iata))}-{slugify(dest_name)}-{dest_iata.lower()}"

_DEALS = """
select d.as_of, d.flight_key, f.operator, f.origin_iata, f.dest_iata,
       dest.name as dest_name, dest.country as dest_country, dest.zone,
       f.outbound_date, f.return_date, f.stay_days, f.flight_no, f.offer_url,
       d.current_price, d.baseline_avg, d.baseline_median, d.baseline_used, d.threshold_price,
       d.discount_pct, d.baseline_flights, d.baseline_obs, d.window_start, d.window_end,
       d.own_avg, d.own_drop_pct,
       -- first day this flight was a deal (for "newest" sorting); shortcut: ignores gaps between
       -- deal days, upgrade to the current streak if re-flagged deals should count as new
       (select min(d2.as_of) from deals d2 where d2.flight_key = d.flight_key) as deal_since,
       -- every earlier price we have of this flight, also older than the baseline window
       before.lowest as lowest_before, before.since as tracked_since
from deals d
join flights f using (flight_key)
left join destinations dest on dest.iata = f.dest_iata
left join lateral (
    select min(s.price_min) as lowest, min(s.snapshot_date) as since from price_snapshots s
    where s.flight_key = d.flight_key and s.snapshot_date < d.as_of
) before on true
where d.as_of = %(as_of)s
order by d.discount_pct desc, d.current_price
"""

# The page shows last_snapshot_date: the newest day with at least half of the previous day's prices. Until
# r.pl (3 of 4 flights) is in, a new day has only a few operators and most routes would vanish.
_STATUS = """
with days as (
    select snapshot_date, count(*) as n, lag(count(*)) over (order by snapshot_date) as before
    from price_snapshots group by snapshot_date
),
shown as (
    select * from days where n * 2 >= coalesce(before, 0) order by snapshot_date desc limit 1
)
select (select snapshot_date from shown)     as last_snapshot_date,
       (select min(snapshot_date) from days) as first_snapshot_date,
       (select count(*) from days)           as history_days,
       (select n from shown)                 as flights_priced
"""

# Per-operator freshness: one operator's outage must not hide behind the other's fresh data. An interrupted
# crawl is not a check. complete = checked on the page's own date: only then is a missing flight really gone.
_OPERATORS = """
with checks as (
    select operator, max(fetched_at) as last,
           bool_or((fetched_at at time zone 'Europe/Warsaw')::date = %(as_of)s) as on_day
    from raw_fetches
    where parse_ok and operator in (select operator from flights)
      and not coalesce((response->>'truncated')::boolean, false)
    group by operator
)
select f.operator,
       max(s.snapshot_date)                                         as last_snapshot_date,
       count(*) filter (where s.snapshot_date = %(as_of)s)          as flights_priced,
       (select c.last from checks c where c.operator = f.operator)  as last_successful_fetch,
       coalesce((select c.on_day from checks c where c.operator = f.operator), false) as complete,
       (select max(r.fetched_at) from raw_fetches r
         where r.operator = f.operator and r.parse_ok is false)     as last_failed_parse
from price_snapshots s
join flights f on f.flight_key = s.flight_key
where s.snapshot_date <= %(as_of)s
group by f.operator
order by f.operator
"""

# Upcoming segments (operator + origin + destination + departure month) and how many already have
# a baseline.
_SEGMENTS = """
with p as (select * from pipeline_params),
seg as (
    select e.operator, e.origin_iata, e.dest_iata, e.dep_month,
           count(distinct s.flight_key) filter (
               where s.snapshot_date between %(as_of)s - p.window_days and %(as_of)s - 1
           ) as baseline_flights,
           count(distinct s.snapshot_date) filter (
               where s.snapshot_date between %(as_of)s - p.window_days and %(as_of)s - 1
           ) as baseline_days
    from eligible_flights e
    cross join p
    left join price_snapshots s on s.flight_key = e.flight_key
    where e.outbound_date > %(as_of)s
    group by e.operator, e.origin_iata, e.dest_iata, e.dep_month
)
select count(*) as segments,
       count(*) filter (where baseline_flights >= (select min_baseline_flights from p)
                          and baseline_days >= (select min_history_days from p)) as ready
from seg
"""


# Price history behind each deal, for the chart: per day from window_start to as_of, this flight's
# price (null on days it was not offered) and the plain average of all eligible flights in the
# segment that day. Same price column (price_last) and segment as compute_deals; display only.
_HISTORY = """
with dl as (
    select d.flight_key, d.window_start, e.operator, e.origin_iata, e.dest_iata, e.dep_month
    from deals d
    join eligible_flights e on e.flight_key = d.flight_key
    where d.as_of = %(as_of)s
)
select dl.flight_key, s.snapshot_date as date,
       max(s.price_last) filter (where s.flight_key = dl.flight_key) as price,
       round(avg(s.price_last), 2)                                   as segment_avg,
       count(*)::integer                                             as segment_flights
from dl
join eligible_flights e
  on (e.operator, e.origin_iata, e.dest_iata, e.dep_month)
   = (dl.operator, dl.origin_iata, dl.dest_iata, dl.dep_month)
join price_snapshots s
  on s.flight_key = e.flight_key and s.snapshot_date between dl.window_start and %(as_of)s
group by dl.flight_key, s.snapshot_date
order by dl.flight_key, s.snapshot_date
"""

# Fares of other operators on the same route and dates today, per flight number; build_payload
# keeps those whose flight number is the same flight (same_flight), cheapest per operator.
# is_deal says whether that operator's own baseline flags it too. Display only.
_ALSO = """
with dl as (
    select f.* from deals d join flights f using (flight_key)
    where d.as_of = %(as_of)s and f.flight_no is not null
)
select dl.flight_key, o.operator, o.flight_no, min(s.price_last) as price,
       (array_agg(o.offer_url order by s.price_last) filter (where o.offer_url is not null))[1]
                                          as offer_url,
       bool_or(od.flight_key is not null) as is_deal
from dl
join flights o
  on o.operator <> dl.operator and o.flight_no is not null
 and (o.origin_iata, o.dest_iata, o.outbound_date) = (dl.origin_iata, dl.dest_iata, dl.outbound_date)
 and o.return_date is not distinct from dl.return_date
join price_snapshots s on s.flight_key = o.flight_key and s.snapshot_date = %(as_of)s
left join deals od on od.flight_key = o.flight_key and od.as_of = %(as_of)s
group by dl.flight_key, o.operator, o.flight_no
"""

# Operators name the same airline differently (ICAO vs IATA): Itaka "SVI7101" is Exim "0S7101"
# (28 shared route+dates on 2026-12-02); TVP is Smartwings Poland's ICAO code for 3Z.
_AIRLINE_ALIASES = {"SVI": "0S", "TVP": "3Z"}
_LEG = re.compile(r"([A-Z0-9]{2}[A-Z]?)(\d+)")


def same_flight(flight_no: str) -> str:
    """Comparable form of 'ENT1001/ENT1002': upper case, no spaces, one code per airline,
    no leading zeros ('LO071' = 'LO71'). Only for matching; flight_no itself is part of flight_key."""
    legs = []
    for leg in flight_no.upper().replace(" ", "").split("/"):
        m = _LEG.fullmatch(leg)
        legs.append(f"{_AIRLINE_ALIASES.get(m[1], m[1])}{int(m[2])}" if m else leg)
    return "/".join(legs)


def _flight_id(d: dict[str, Any]) -> str:
    """One physical flight: route, dates and normalized number; deals without a number stay apart."""
    if not d.get("flight_no"):
        return d["flight_key"]
    route = "|".join(str(d[k]) for k in ("origin_iata", "dest_iata", "outbound_date", "return_date"))
    return f"{route}|{same_flight(d['flight_no'])}"


def one_per_flight(deals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """When several operators flag the same flight keep the cheapest card (its also-list names
    the others), checked bag included. A price tie goes to the card with a direct flight link, then to the lowest
    flight_key, so the choice doesn't depend on export order. Order is otherwise preserved."""
    def rank(d: dict[str, Any]) -> tuple[Any, ...]:
        return (d["current_price"] + (d.get("bag_fee") or 0), not d.get("offer_url"), d["flight_key"])

    best: dict[str, dict[str, Any]] = {}
    for d in deals:
        k = _flight_id(d)
        if k not in best or rank(d) < rank(best[k]):
            best[k] = d
    keep = {id(d) for d in best.values()}
    return [d for d in deals if id(d) in keep]


# Rows of `deals` written before migration 018 have no own_avg: the flight's own drop is recomputed
# here the same way (avg price_last over the row's window) so past deals follow today's rule.
_RULE = """
    select d.*,
           coalesce(d.own_avg, (select avg(s.price_last) from price_snapshots s
                                where s.flight_key = d.flight_key
                                  and s.snapshot_date between d.window_start and d.window_end)) as own
    from deals d
"""

# What a deal's flight cost `k` days after we first showed it, per operator. Only flights that had
# not left by then, and only days on which that operator was crawled: a gap in our data must not
# look like a sold-out flight. Nor must a new flight number (a new flight_key for the same trip).
_AFTER_DEAL = """
with rule as (""" + _RULE + """
    where d.as_of between %(as_of)s - 60 and %(as_of)s
),
first as (
    select distinct on (flight_key) flight_key, as_of, current_price as price from rule
    where current_price <= own * (1 - (select discount_threshold from pipeline_params))
    order by flight_key, as_of
),
crawled as (
    select distinct f.operator, s.snapshot_date from price_snapshots s join flights f using (flight_key)
    where s.snapshot_date > %(as_of)s - 60
)
select f.operator, k.days, count(*) as n,
       count(*) filter (where s.price_last is null)          as gone,
       count(*) filter (where s.price_last > first.price)    as dearer,
       count(*) filter (where s.price_last = first.price)    as same,
       count(*) filter (where s.price_last < first.price)    as cheaper
from first
join flights f using (flight_key)
cross join (values (3), (7)) k(days)
join crawled c on c.operator = f.operator and c.snapshot_date = first.as_of + k.days
left join price_snapshots s on s.flight_key = first.flight_key and s.snapshot_date = c.snapshot_date
where f.outbound_date > c.snapshot_date
  and (s.flight_key is not null or not exists (
      select 1 from flights o
      join price_snapshots n on n.flight_key = o.flight_key and n.snapshot_date = c.snapshot_date
      where (o.operator, o.origin_iata, o.dest_iata, o.outbound_date, o.return_date)
          = (f.operator, f.origin_iata, f.dest_iata, f.outbound_date, f.return_date)
        and o.first_seen_at > f.last_seen_at))
group by f.operator, k.days
order by f.operator, k.days
"""

# Airports with any flight on sale today, so a visitor can pick theirs also when it has no deal.
_ORIGINS = """
select distinct f.origin_iata as iata from price_snapshots s join flights f using (flight_key)
where s.snapshot_date = %(as_of)s order by 1
"""

# Deals of the last `days` days that are not deals today, one row per flight at its cheapest deal
# day, with what happened next: the flight's latest price and the day it was last seen on sale.
_ARCHIVE = """
with rule as (""" + _RULE + """
    where d.as_of >= %(as_of)s - %(days)s and d.as_of < %(as_of)s
),
past as (
    select distinct on (d.flight_key) d.flight_key, d.as_of, d.current_price, d.discount_pct,
           d.baseline_used,
           min(d.as_of) over w as first_day, max(d.as_of) over w as last_day
    from rule d
    where d.current_price <= d.own * (1 - (select discount_threshold from pipeline_params))
      and not exists (select 1 from deals t where t.flight_key = d.flight_key and t.as_of = %(as_of)s)
    window w as (partition by d.flight_key)
    order by d.flight_key, d.current_price, d.as_of
)
select past.*, f.operator, f.origin_iata, f.dest_iata, dest.name as dest_name,
       dest.country as dest_country, f.outbound_date, f.return_date, f.stay_days, f.flight_no,
       l.snapshot_date as last_seen, l.price_last as last_price
from past
join flights f using (flight_key)
left join destinations dest on dest.iata = f.dest_iata
left join lateral (
    select s.snapshot_date, s.price_last from price_snapshots s
    where s.flight_key = past.flight_key and s.snapshot_date <= %(as_of)s
    order by s.snapshot_date desc limit 1
) l on true
order by past.last_day desc, past.discount_pct desc
"""
ARCHIVE_DAYS = 30


# Last-minute packages (migration 029), only for the page's own date: when their crawl fails the
# list is empty instead of old. history_days = days of prices collected before as_of.
_LAST_MINUTE_STATUS = """
select max(snapshot_date) as last_snapshot_date,
       count(distinct snapshot_date) filter (where snapshot_date < %(as_of)s) as history_days,
       count(*) filter (where snapshot_date = %(as_of)s
                          and departure_date between %(as_of)s + 1 and %(as_of)s + p.max_days) as offers,
       coalesce(array_agg(distinct split_part(offer_key, '|', 1))
                filter (where snapshot_date = %(as_of)s), '{}') as operators,
       p.max_days
from (select last_minute_days as max_days from pipeline_params) p
left join package_prices on snapshot_date <= %(as_of)s
group by p.max_days
"""
_LAST_MINUTE = """
select *, split_part(offer_key, '|', 1) as operator
from last_minute_deals where as_of = %(as_of)s order by discount_pct desc, current_price
"""


# Regular-airline reference per deal (display-only; 005_market_fares.sql).
_MARKET = "select * from market_reference(%(as_of)s)"
AVIASALES = "https://www.aviasales.com"


def _market(r: dict[str, Any] | None) -> dict[str, Any] | None:
    """None = segment not checked recently; price None = checked, no direct regular fare."""
    if r is None:
        return None
    m = _row(r)
    m.pop("flight_key", None)
    link = m.pop("link", None)
    m["url"] = f"{AVIASALES}{link}" if isinstance(link, str) and link.startswith("/") else None
    if m.get("origin_airport"):
        m["origin_airport_name"] = origin_name(m["origin_airport"])
    m["airline_name"] = m.get("airline_name") or m.get("airline")
    return m


def _jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(v, date):
        return v.isoformat()
    return v


def _row(r: dict[str, Any]) -> dict[str, Any]:
    return {k: _jsonable(v) for k, v in r.items()}


def build_payload(conn: psycopg.Connection[Any], generated_at: datetime) -> dict[str, Any]:
    with conn.cursor(row_factory=dict_row) as cur:
        status = cur.execute(_STATUS).fetchone() or {}
        params = cur.execute(
            """select window_days, discount_threshold, min_baseline_flights, min_history_days,
                      baseline_stat,
                      default_min_stay_days, include_one_way, market_stay_tolerance_days,
                      market_max_age_days from pipeline_params"""
        ).fetchone() or {}
        as_of = status.get("last_snapshot_date")
        operators = [_row(r) for r in cur.execute(_OPERATORS, {"as_of": as_of}).fetchall()]
        deals: list[dict[str, Any]] = []
        market: dict[str, dict[str, Any]] = {}
        history: dict[str, list[dict[str, Any]]] = {}
        also: dict[str, list[dict[str, Any]]] = {}
        segments: dict[str, Any] = {"segments": 0, "ready": 0}
        archive: list[dict[str, Any]] = []
        after_deal: list[dict[str, Any]] = []
        origins: list[dict[str, Any]] = []
        last_minute: dict[str, Any] | None = None
        if as_of is not None:
            last_minute = {
                "status": _row(cur.execute(_LAST_MINUTE_STATUS, {"as_of": as_of}).fetchone() or {}),
                "deals": [_row(r) | r["details"] for r in
                          cur.execute(_LAST_MINUTE, {"as_of": as_of}).fetchall()],
            }
            for x in last_minute["deals"]:
                del x["details"]
            archive = [_row(r) for r in cur.execute(
                _ARCHIVE, {"as_of": as_of, "days": ARCHIVE_DAYS}).fetchall()]
            deals = [_row(r) for r in cur.execute(_DEALS, {"as_of": as_of}).fetchall()]
            after_deal = cur.execute(_AFTER_DEAL, {"as_of": as_of}).fetchall()
            origins = cur.execute(_ORIGINS, {"as_of": as_of}).fetchall()
            segments = cur.execute(_SEGMENTS, {"as_of": as_of}).fetchone() or segments
            market = {r["flight_key"]: r for r in cur.execute(_MARKET, {"as_of": as_of}).fetchall()}
            for r in cur.execute(_HISTORY, {"as_of": as_of}).fetchall():
                history.setdefault(r.pop("flight_key"), []).append(_row(r))
            nos = {d["flight_key"]: same_flight(d["flight_no"]) for d in deals if d["flight_no"]}
            for r in cur.execute(_ALSO, {"as_of": as_of}).fetchall():
                if same_flight(r.pop("flight_no")) != nos.get(r["flight_key"]):
                    continue
                ops = also.setdefault(r.pop("flight_key"), [])
                o = next((o for o in ops if o["operator"] == r["operator"]), None)
                if o is None:
                    ops.append(_row(r))
                else:  # same flight under two spellings at one operator
                    if r["price"] < o["price"]:
                        o["price"], o["offer_url"] = float(r["price"]), r["offer_url"] or o["offer_url"]
                    o["is_deal"] = o["is_deal"] or r["is_deal"]
        zones = cur.execute(
            "select zone, min_sensible_stay_days from zones order by min_sensible_stay_days"
        ).fetchall()

    for d in deals:
        d["origin_name"] = origin_name(d["origin_iata"])
        d["dest_name"] = d["dest_name"] or d["dest_iata"]
        d["leave_days"] = d["return_date"] and leave_days(
            date.fromisoformat(d["outbound_date"]), date.fromisoformat(d["return_date"]))
        d["market"] = _market(market.get(d["flight_key"]))
        d["history"] = history.get(d["flight_key"], [])
        zone = d.pop("zone")
        d["bag_fee"] = bag_fee(d["operator"], zone)
        for o in also.get(d["flight_key"], []):
            o["bag_fee"] = bag_fee(o["operator"], zone)
        d["also"] = sorted(also.get(d["flight_key"], []),
                           key=lambda o: (o["price"] + (o["bag_fee"] or 0), o["operator"]))
        d["route_slug"] = route_slug(d["origin_iata"], d["dest_name"], d["dest_iata"])
    deals = one_per_flight(deals)
    for a in archive:
        a["origin_name"] = origin_name(a["origin_iata"])
        a["dest_name"] = a["dest_name"] or a["dest_iata"]
    archive = one_per_flight(archive)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _jsonable(generated_at),
        "as_of": _jsonable(as_of),
        "status": {
            **_row(status),
            "segments_upcoming": segments["segments"],
            "segments_with_baseline": segments["ready"],
            "operators": operators,
        },
        "params": _row(params),
        "zones": [_row(z) for z in zones],
        "origins": [{**o, "name": origin_name(o["iata"])} for o in origins],
        "after_deal": after_deal,
        "deals": deals,
        "archive": {"days": ARCHIVE_DAYS, "deals": archive},
        "last_minute": last_minute,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export current deals to deals.json.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--database-url", help="override DATABASE_URL")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    url = args.database_url or load_settings().database_url
    if not url:
        log.error("DATABASE_URL is not set")
        return 2
    with store.connect(url) as conn:
        # Until the next autoanalyze the planner expects 1 row for a new day; build_pages.py, which runs right
        # after this script, then hit the statement timeout (2026-12-29 and 2026-12-30).
        conn.execute("analyze price_snapshots")
        payload = build_payload(conn, datetime.now(UTC))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    s = payload["status"]
    log.info("wrote %s: %d deals as of %s (%s history days, %s/%s segments with baseline)",
             args.out, len(payload["deals"]), payload["as_of"], s.get("history_days"),
             s["segments_with_baseline"], s["segments_upcoming"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
