"""export_deals.build_payload on a planted synthetic deal (local Postgres, rolled back)."""

import json
import sys
from datetime import UTC, datetime, timedelta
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
    assert d["deal_since"] == D.isoformat()
    assert d["dest_name"] == "Test long" and d["origin_name"] == "XXO"
    assert d["stay_days"] == 7 and d["outbound_date"] == "2027-03-10"
    assert payload["status"]["segments_with_baseline"] >= 1
    assert payload["params"]["discount_threshold"] == 0.15

    # Chart history: 10 window days at 1600 + today, flight vs. segment average per day.
    h = d["history"]
    assert len(h) == 11 and h[0]["date"] == "2027-01-05" and h[-1]["date"] == D.isoformat()
    assert h[0] == {"date": h[0]["date"], "price": 1600.0, "segment_avg": 1600.0, "segment_flights": 6}
    assert h[-1]["price"] == 1249.0 and h[-1]["segment_avg"] == round((1249 + 5 * 1600) / 6, 2)


def test_last_minute_deals_only_for_the_day_shown(db):  # noqa: F811
    key = flight(db, 1)
    price(db, key, D, 1600)  # the page's date comes from flights
    for i in range(8):
        db.execute("insert into package_prices values ('p', %s, %s, 1000)",
                   (D + timedelta(days=3), D - timedelta(days=i)))
    for as_of in (D, D - timedelta(days=1)):
        db.execute("""insert into last_minute_deals values
                      (%s, 'p', %s, 800, 1000, 900, 850, 20, 7, %s, %s, '{"name": "Hotel"}')""",
                   (as_of, D + timedelta(days=3), D - timedelta(days=30), D - timedelta(days=1)))
    lm = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))["last_minute"]
    json.dumps(lm)
    assert [(x["as_of"], x["name"], x["current_price"]) for x in lm["deals"]] == [
        (D.isoformat(), "Hotel", 800.0)]
    s = lm["status"]
    assert (s["last_snapshot_date"], s["offers"], s["max_days"]) == (D.isoformat(), 1, 14)
    assert s["operators"] == ["p"] and lm["deals"][0]["operator"] == "p"
    assert s["history_days"] >= 7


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
    assert op["complete"] is True
    assert "travelpayouts" not in {o["operator"] for o in payload["status"]["operators"]}


def test_an_interrupted_crawl_is_not_a_check(db):  # noqa: F811
    price(db, flight(db, 0), D, 1600)
    for day, response in ((14, {}), (15, {"truncated": True})):
        store.save_raw_fetch(db, "test", {}, response, 200, datetime(2027, 1, day, 6, tzinfo=UTC))
    db.execute("update raw_fetches set parse_ok = true where operator = 'test'")
    [op] = [o for o in export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))["status"]["operators"]
            if o["operator"] == "test"]
    assert op["last_successful_fetch"] == "2027-01-14T06:00:00Z" and op["complete"] is False


def test_a_new_day_is_shown_only_with_half_of_the_usual_prices(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D - timedelta(days=1)))
    db.execute("select refresh_deals(%s)", (D - timedelta(days=1),))
    nxt = D + timedelta(days=1)

    def shown():
        payload = export_deals.build_payload(db, datetime(2027, 1, 16, 12, tzinfo=UTC))
        [op] = [o for o in payload["status"]["operators"] if o["operator"] == "test"]
        [old] = [a for a in payload["archive"]["deals"] if a["flight_key"] == keys[0]]
        return (payload["as_of"], op["last_snapshot_date"], old["last_seen"], payload["status"]["flights_priced"],
                payload["last_minute"]["status"]["last_snapshot_date"])

    for day in (D, nxt):
        db.execute("insert into package_prices values ('p', %s, %s, 1000)", (nxt + timedelta(days=3), day))
    for k in keys[:2]:  # only the first, small operator is in
        price(db, k, nxt, 1600)
    today = D.isoformat()
    assert shown() == (today, today, today, 6, today)
    price(db, keys[2], nxt, 1600)
    today = nxt.isoformat()
    assert shown() == (today, today, today, 3, today)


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
    assert d["also"] == [{"operator": "test2", "price": 1199.0, "offer_url": None, "is_deal": False,
                          "bag_fee": None}]


def test_both_operators_flag_same_flight_one_card_cheapest_kept(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D))
    # test2 sells the same flight, spelled with the other airline code, cheaper.
    db.execute("update flights set flight_no = 'SVI7101/SVI7100' where flight_key = %s", (keys[0],))
    db.execute("""insert into flights (flight_key, operator, origin_iata, dest_iata, outbound_date,
                                       return_date, flight_no)
                  select 'test2|a', 'test2', origin_iata, dest_iata, outbound_date, return_date, '0S7101/0S7100'
                  from flights where flight_key = %s""", (keys[0],))
    price(db, "test2|a", D, 1199)
    db.execute("select refresh_deals(%s)", (D,))
    # test2 has no baseline of its own here; plant its deal row directly.
    db.execute("""insert into deals (as_of, flight_key, current_price, baseline_avg, baseline_median,
                  baseline_used, threshold_price, discount_pct, baseline_flights, baseline_obs,
                  window_start, window_end)
                  select as_of, 'test2|a', 1199, baseline_avg, baseline_median,
                  baseline_used, threshold_price, discount_pct + 3, baseline_flights, baseline_obs,
                  window_start, window_end from deals where flight_key = %s""", (keys[0],))

    payload = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))
    cards = [d for d in payload["deals"] if d["flight_key"] in (keys[0], "test2|a")]
    assert [d["flight_key"] for d in cards] == ["test2|a"]
    assert cards[0]["also"] == [{"operator": "test", "price": 1249.0, "offer_url": None, "is_deal": True,
                                 "bag_fee": None}]


def test_same_flight_normalizes_spelling():
    sf = export_deals.same_flight
    assert sf("SVI7101/SVI7100") == sf("0S7101/0S7100") == "0S7101/0S7100"
    assert sf("TVP7106/LO6284") == sf("3Z7106/LO6284")
    assert sf("LO071/LO72") == sf("lo 71/LO72") == "LO71/LO72"
    assert sf("ENT1001/ENT1002") == "ENT1001/ENT1002" and sf("W61461/W61462") == "W61461/W61462"
    assert sf("ENT1687/3Z7111") != sf("ENT1687/ENT7352")


def test_one_per_flight_keeps_cheapest_and_never_merges_numberless():
    base = {"origin_iata": "KTW", "dest_iata": "AYT", "outbound_date": "2027-03-10",
            "return_date": None}
    deals = [
        {**base, "flight_key": "a", "flight_no": "ENT1/ENT2", "current_price": 1300.0},
        {**base, "flight_key": "b", "flight_no": "ENT01/ENT2", "current_price": 1200.0},
        {**base, "flight_key": "c", "flight_no": None, "current_price": 1000.0},
        {**base, "flight_key": "d", "flight_no": None, "current_price": 1000.0},
    ]
    assert [d["flight_key"] for d in export_deals.one_per_flight(deals)] == ["b", "c", "d"]


def test_one_per_flight_tie_prefers_direct_link_then_flight_key():
    base = {"origin_iata": "WAW", "dest_iata": "LPA", "outbound_date": "2026-12-15",
            "return_date": "2026-12-22", "flight_no": "ENT7557/ENT7558", "current_price": 1099.0}
    tied = [{**base, "flight_key": "tui|x"}, {**base, "flight_key": "r_pl|x"}]
    assert [d["flight_key"] for d in export_deals.one_per_flight(tied)] == ["r_pl|x"]
    assert [d["flight_key"] for d in export_deals.one_per_flight(tied[::-1])] == ["r_pl|x"]
    linked = [{**tied[1]}, {**tied[0], "offer_url": "https://www.tui.pl/x"}]
    assert [d["flight_key"] for d in export_deals.one_per_flight(linked)] == ["tui|x"]


def test_one_per_flight_compares_prices_with_a_checked_bag():
    base = {"origin_iata": "WAW", "dest_iata": "LPA", "outbound_date": "2026-12-15",
            "return_date": "2026-12-22", "flight_no": "ENT7557/ENT7558"}
    cards = [{**base, "flight_key": "tui|x", "current_price": 1000.0, "bag_fee": 140},
             {**base, "flight_key": "r_pl|x", "current_price": 1099.0, "bag_fee": 0}]
    assert [d["flight_key"] for d in export_deals.one_per_flight(cards)] == ["r_pl|x"]


def test_archive_lists_yesterdays_deal_with_what_happened_next(db):  # noqa: F811
    from datetime import timedelta
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D))
    db.execute("select refresh_deals(%s)", (D,))
    nxt = D + timedelta(days=1)
    for k in keys:  # next day the deal is gone: back at the usual price
        price(db, k, nxt, 1600)
    db.execute("select refresh_deals(%s)", (nxt,))

    payload = export_deals.build_payload(db, datetime(2027, 1, 16, 12, tzinfo=UTC))
    assert payload["as_of"] == nxt.isoformat()
    assert not [d for d in payload["deals"] if d["flight_key"] == keys[0]]
    [a] = [a for a in payload["archive"]["deals"] if a["flight_key"] == keys[0]]
    assert (a["current_price"], a["discount_pct"]) == (1249.0, 21.94)
    assert a["first_day"] == a["last_day"] == D.isoformat()
    assert (a["last_price"], a["last_seen"]) == (1600.0, nxt.isoformat())
    assert a["origin_name"] == "XXO" and a["dest_name"] == "Test long"


def test_archive_applies_todays_own_drop_rule_to_pre_018_rows(db):  # noqa: F811
    from datetime import timedelta
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D))
    db.execute("select refresh_deals(%s)", (D,))
    # Pre-018 rows: no own_avg. keys[0] really dropped (kept); keys[1] never moved (dropped).
    db.execute("update deals set own_avg = null, own_drop_pct = null where as_of = %s", (D,))
    db.execute("create temp table fake as select * from deals where flight_key = %s and as_of = %s",
               (keys[0], D))
    db.execute("update fake set flight_key = %s, current_price = 1600", (keys[1],))
    db.execute("insert into deals select * from fake")
    nxt = D + timedelta(days=1)
    for k in keys:
        price(db, k, nxt, 1600)
    db.execute("select refresh_deals(%s)", (nxt,))

    archived = {a["flight_key"] for a in export_deals.build_payload(
        db, datetime(2027, 1, 16, 12, tzinfo=UTC))["archive"]["deals"]}
    assert keys[0] in archived and keys[1] not in archived


def test_deal_carries_leave_days_and_lowest_earlier_price(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    price(db, keys[0], D - timedelta(days=50), 1200)  # older than the 30-day window, still counts
    db.execute("update price_snapshots set price_last = 1249 where flight_key = %s and "
               "snapshot_date = %s", (keys[0], D))
    db.execute("select refresh_deals(%s)", (D,))
    payload = export_deals.build_payload(db, datetime(2027, 1, 15, 12, tzinfo=UTC))
    [d] = [d for d in payload["deals"] if d["flight_key"] == keys[0]]
    assert (d["lowest_before"], d["tracked_since"]) == (1200.0, (D - timedelta(days=50)).isoformat())
    assert d["leave_days"] == 6  # Wed 10 March - Wed 17 March 2027
    assert {"iata": "XXO", "name": "XXO"} in payload["origins"]


def test_after_deal_counts_outcomes_and_ignores_days_without_a_crawl(db):  # noqa: F811
    keys = [flight(db, i) for i in range(6)]
    for k in keys:
        history(db, k, 1600)
        price(db, k, D, 1600)
    db.execute("update price_snapshots set price_last = 1249 where flight_key = any(%s) and "
               "snapshot_date = %s", (keys[:4], D))
    db.execute("select refresh_deals(%s)", (D,))

    def after(as_of):
        db.execute("delete from price_snapshots where snapshot_date > %s", (as_of,))
        rows = export_deals.build_payload(db, datetime(2027, 2, 1, tzinfo=UTC))["after_deal"]
        return [r for r in rows if r["operator"] == "test"]

    for k in keys[3:]:
        price(db, k, D + timedelta(days=4), 1600)  # nothing collected on day 3
    assert after(D + timedelta(days=4)) == []
    for k, p in zip(keys[:3], (1249, 1300, 1100), strict=True):  # keys[3] is gone
        price(db, k, D + timedelta(days=3), p)
    assert after(D + timedelta(days=3)) == [
        {"operator": "test", "days": 3, "n": 4, "gone": 1, "dearer": 1, "same": 1, "cheaper": 1}]
    new = flight(db, 9)  # keys[3] is not gone after all: the operator changed its flight number
    db.execute("update flights set first_seen_at = last_seen_at + interval '1 hour' where flight_key = %s", (new,))
    price(db, new, D + timedelta(days=3), 1249)
    assert after(D + timedelta(days=3)) == [
        {"operator": "test", "days": 3, "n": 3, "gone": 0, "dearer": 1, "same": 1, "cheaper": 1}]
