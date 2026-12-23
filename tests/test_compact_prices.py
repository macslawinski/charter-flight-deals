"""compact_old_prices (migration 031) on synthetic data in local Postgres; rolled back per test."""

from datetime import date, timedelta

from test_transform import D, db, flight, price  # noqa: F401  (db is a fixture)

FAR = date(2027, 9, 1)
ago = lambda n: D - timedelta(days=n)


def rows(db, key):  # noqa: F811
    return [(D - r[0]).days for r in db.execute(
        "select snapshot_date from price_snapshots where flight_key = %s order by 1", (key,)).fetchall()]


def compact(db, as_of=D):  # noqa: F811
    db.execute("select compact_old_prices(%s)", (as_of,))


def test_folds_runs_but_keeps_changes_gaps_and_recent_days(db):  # noqa: F811
    k = flight(db, 1, dep=FAR)
    for n in range(60, 30, -1):  # daily; dearer from day 50, not on sale on days 45-44
        if n not in (45, 44):
            price(db, k, ago(n), 1000 if n > 50 else 1200)
    compact(db)
    assert rows(db, k) == [60, 50, 43, 35, 34, 33, 32, 31]  # start of each run, then every recent day
    n_obs, last = db.execute("""select n_obs, (last_observed_at at time zone 'Europe/Warsaw')::date from price_snapshots
                                where flight_key = %s and snapshot_date = %s""", (k, ago(60))).fetchone()
    assert (n_obs, last) == (10, ago(51))

    compact(db)  # nothing left to do
    assert len(rows(db, k)) == 8
    compact(db, D + timedelta(days=10))  # later the last run grows into the folded row
    assert rows(db, k) == [60, 50, 43]


def test_leaves_last_weeks_before_departure_and_past_deals_alone(db):  # noqa: F811
    soon, was_deal = flight(db, 1, dep=ago(20)), flight(db, 2, dep=FAR)
    for k in (soon, was_deal):
        for n in range(60, 36, -1):
            price(db, k, ago(n), 1000)
    db.execute("""insert into deals (as_of, flight_key, current_price, baseline_avg, baseline_median, baseline_used, threshold_price,
                                     discount_pct, baseline_flights, baseline_obs, window_start, window_end)
                  values (%s, %s, 1000, 2000, 2000, 2000, 1700, 50, 5, 50, %s, %s)""", (ago(40), was_deal, ago(70), ago(41)))
    compact(db)
    assert rows(db, soon) == [60, *range(48, 36, -1)]  # 28 days before departure = day 48
    assert len(rows(db, was_deal)) == 24
