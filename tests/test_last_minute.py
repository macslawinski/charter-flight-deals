"""Last-minute packages: r.pl mapping on a real sample, and the "really cheaper" rule on planted data."""

import copy
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_transform import D, db  # noqa: F401  (db is a fixture)

from ingest import last_minute as lm
from ingest.config import load_settings
from ingest.http_client import BlockedError
from ingest.models import ParseError

SAMPLE = json.loads((Path(__file__).parent / "fixtures/r_pl_lm_sample.json").read_text("utf-8"))
SOURCE = load_settings().sources[lm.SOURCE]


@pytest.fixture
def bundle():
    return copy.deepcopy(SAMPLE["bundle"])


def test_parse_sample(bundle):
    offers = lm.parse(bundle)
    assert len(offers) == 2 and len({o.key for o in offers}) == 2
    o = next(o for o in offers if o.raw["Id"] == SAMPLE["block"]["Klucz"])
    assert (o.departure, o.price) == (date(2026, 12, 24), Decimal(4633))
    assert o.key.startswith("r_pl|1352_EHU|2026-12-24|8|")


def test_parse_keeps_the_cheaper_duplicate(bundle):
    rows = bundle["days"]["2026-12-24"]["Wynik"]
    rows[1] = {**rows[0], "Cena": rows[0]["Cena"] - 100}
    assert [o.price for o in lm.parse(bundle)] == [Decimal(rows[1]["Cena"])]


@pytest.mark.parametrize(("change", "message"), [
    (lambda d: d.update(CzyCenaZaOsobe=False), "not per person"),
    (lambda d: d.update(Count=3), "paging needed"),
    (lambda d: d["Wynik"][0].update(Cena=0), "bad price"),
    (lambda d: d["Wynik"][0].update(TerminWyjazdu="2026-12-30T00:00:00Z"), "not the day asked for"),
    (lambda d: d["Wynik"][0].pop("KluczGrupy"), "KluczGrupy"),
])
def test_unexpected_response_fails_loudly(bundle, change, message):
    change(bundle["days"]["2026-12-24"])
    with pytest.raises(ParseError, match=message):
        lm.parse(bundle)


def test_details_and_operator_low_must_be_per_person():
    shown, low = lm.parse_details(SAMPLE["block"])
    assert low == Decimal(4423)
    assert (shown["name"], shown["nights"]) == ("Cleopatra Luxury Resort Makadi Bay", 7)
    assert shown["airports"] and shown["url"].startswith("https://r.pl/")
    total = {**SAMPLE["block"], "Cena": {**SAMPLE["block"]["Cena"], "CzyCenaZaOsobe": False}}
    with pytest.raises(ParseError, match="not per person"):
        lm.parse_details(total)


def test_crawl_stops_on_403_and_keeps_earlier_days(bundle):
    calls = []

    class Client:
        def fetch(self, source, payload, **_):
            calls.append(payload["Atrybuty"]["DataWylotu"])
            if len(calls) == 2:
                raise BlockedError("403 from x; stopping run")
            return SimpleNamespace(json=lambda: bundle["days"]["2026-12-24"])

    got = lm.crawl(Client(), SOURCE, date(2026, 12, 23))  # pyright: ignore[reportArgumentType]
    assert calls == [["2026-12-24"], ["2026-12-25"]]
    assert got["truncated"] and "403" in got["fetch_error"]
    assert len(lm.parse(got)) == 2


# ---------- the rule ----------

def plant(db, key, today_price, history, departs_in=5):  # noqa: F811
    """`history`: prices of the previous days, yesterday first."""
    for i, price in enumerate([today_price, *history]):
        db.execute("insert into package_prices values (%s, %s, %s, %s)",
                   (key, D + timedelta(days=departs_in), D - timedelta(days=i), price))


@pytest.mark.parametrize(("today_price", "history", "departs_in", "is_deal"), [
    (800, [1000] * 7, 5, True),
    (850, [1000] * 7, 5, True),               # exactly 15%
    (900, [1000] * 7, 5, False),              # only 10%
    (800, [1000] * 6, 5, False),              # too little history
    (800, [1000] * 7, 14, True),
    (800, [1000] * 7, 15, False),             # not last minute
    (800, [1000] * 7, 0, False),              # leaves today
    (800, [1000] * 9 + [790], 5, False),      # was cheaper within the window
    (800, [1000] * 30 + [500], 5, True),      # cheaper, but before the window
])
def test_rule(db, today_price, history, departs_in, is_deal):  # noqa: F811
    plant(db, "test", today_price, history, departs_in)
    rows = db.execute("select * from compute_last_minute(%s) where offer_key = 'test'", (D,)).fetchall()
    assert bool(rows) is is_deal
    if today_price == 800 and is_deal:
        assert rows[0][2:8] == (800, 1000, 1000, 850, 20, min(len(history), 30))


def test_refresh_drops_offers_above_the_operators_own_low(db, bundle):  # noqa: F811
    offers = lm.parse(bundle)
    fake, real = (next(o for o in offers if (o.raw["Id"] == SAMPLE["block"]["Klucz"]) is x)
                  for x in (True, False))
    for o in (fake, real):
        plant(db, o.key, o.price, [o.price * 2] * 7)
    real_block = {**SAMPLE["block"], "Klucz": real.raw["Id"],
                  "Cena": {"CzyCenaZaOsobe": True}}  # no operator low stated

    class Client:
        def fetch(self, source, payload, **_):
            assert len(payload["Parametry"]) == 2
            return SimpleNamespace(json=lambda: [SAMPLE["block"], real_block])

    for _ in range(2):  # a rerun replaces the day
        assert lm.refresh(db, Client(), SOURCE, offers, D) == 1  # pyright: ignore[reportArgumentType]
    rows = db.execute("select offer_key, discount_pct from last_minute_deals where as_of = %s", (D,))
    assert rows.fetchall() == [(real.key, 50)]


def test_save_prices_keeps_the_latest_and_prunes_departed(db, bundle):  # noqa: F811
    offers = lm.parse(bundle)
    lm.save_prices(db, offers, date(2026, 12, 23))
    lm.save_prices(db, offers, date(2026, 12, 23))
    count = "select count(*) from package_prices where offer_key = any(%s)"
    keys = [o.key for o in offers]
    assert db.execute(count, (keys,)).fetchone() == (2,)
    lm.save_prices(db, [], date(2026, 12, 24) + timedelta(days=lm.KEEP_DAYS + 1))
    assert db.execute(count, (keys,)).fetchone() == (0,)
