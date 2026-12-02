"""export_deals.build_payload on a planted synthetic deal (local Postgres, rolled back)."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import export_deals
from test_transform import D, db, flight, history, price  # noqa: F401  (db is a fixture)

from ingest import store


def test_payload_contains_deal_with_proof_fields(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D))
    db.execute("select refresh_deals(%s)", (D,))

    payload = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))
    json.dumps(payload)  # must be serializable as-is

    assert payload["as_of"] == D.isoformat()
    deals = [d for d in payload["deals"] if d["flight_key"].startswith("test|")]
    assert len(deals) == 1
    d = deals[0]
    assert d["current_price"] == 1249.0
    assert d["baseline_avg"] == 1600.0 and d["threshold_price"] == 1360.0
    assert d["discount_pct"] == 21.94
    assert (d["baseline_flights"], d["baseline_obs"]) == (6, 60)
    assert (d["own_avg"], d["own_drop_pct"]) == (1600.0, 21.94)
    assert d["dest_name"] == "Test long" and d["origin_name"] == "XXO"
    assert d["stay_days"] == 7 and d["outbound_date"] == "2027-03-10"
    assert payload["status"]["segments_with_baseline"] >= 1
    assert payload["params"]["discount_threshold"] == 0.15

    # Chart history: 10 window days at 1600 + today, flight vs. segment average per day.
    h = d["history"]
    assert len(h) == 11 and h[0]["date"] == "2027-01-05" and h[-1]["date"] == D.isoformat()
    assert h[0] == {"date": h[0]["date"], "price": 1600.0, "segment_avg": 1600.0, "segment_flights": 6}
    assert h[-1]["price"] == 1249.0 and h[-1]["segment_avg"] == round((1249 + 5 * 1600) / 6, 2)


def test_history_has_null_price_on_days_the_flight_was_missing(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys[1:]:
        history(db, k, 1600)
        price(db, k, D, 1600)
    history(db, keys[0], 1600, days=3)  # deal flight appeared only 3 days ago
    price(db, keys[0], D, 1249)
    db.execute("select refresh_deals(%s)", (D,))

    payload = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))
    [d] = [d for d in payload["deals"] if d["flight_key"] == keys[0]]
    prices = [p["price"] for p in d["history"]]
    assert prices == [None] * 7 + [1600.0] * 3 + [1249.0]


def test_status_is_reported_per_operator(db):  # noqa: F811
    k = flight(db, 0)
    price(db, k, D, 1600)
    t_ok, t_market = datetime(2027, 1, 15, 6, tzinfo=UTC), datetime(2027, 1, 15, 9, tzinfo=UTC)
    store.save_raw_fetch(db, "test", {}, {}, 200, t_ok)
    db.execute("update raw_fetches set parse_ok = true where operator = 'test'")
    # A later successful reference-price fetch must not count as an operator check.
    store.save_raw_fetch(db, "travelpayouts", {}, {}, 200, t_market)
    db.execute("update raw_fetches set parse_ok = true where operator = 'travelpayouts' "
               "and fetched_at = %s", (t_market,))

    payload = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))
    [op] = [o for o in payload["status"]["operators"] if o["operator"] == "test"]
    assert op["last_successful_fetch"] == "2027-01-15T06:00:00Z"
    assert op["last_snapshot_date"] == D.isoformat() and op["last_failed_parse"] is None
    assert "travelpayouts" not in {o["operator"] for o in payload["status"]["operators"]}


def test_same_flight_at_other_operator_is_listed_in_also(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D))
    # Same flight no. "0" at test2 (two fares), and a different flight on the same route and dates.
    for key, no, p in [("test2|a", "0", 1199), ("test2|b", "0", 1299), ("test2|c", "9", 999)]:
        db.execute("""insert into flights (flight_key, operator, origin_iata, dest_iata, outbound_date,
                                           return_date, flight_no)
                      select %s, 'test2', origin_iata, dest_iata, outbound_date, return_date, %s
                      from flights where flight_key = %s""", (key, no, keys[0]))
        price(db, key, D, p)
    db.execute("select refresh_deals(%s)", (D,))

    payload = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))
    [d] = [d for d in payload["deals"] if d["flight_key"] == keys[0]]
    assert d["also"] == [{"operator": "test2", "price": 1199.0, "is_deal": False}]
