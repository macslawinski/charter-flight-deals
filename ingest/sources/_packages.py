"""Shared by the last-minute package sources (*_lm.py): the offer, the day-by-day crawl, checks."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from ingest.config import SourceConfig
from ingest.models import ParseError
from ingest.sources._common import FETCH_ERRORS, MAX_SHAPE_ERRORS, SHAPE_ERRORS, make_bundle


@dataclass(frozen=True, slots=True)
class PackageOffer:
    key: str  # operator|hotel or tour|departure|length|airport, room and board
    departure: date
    price: Decimal  # PLN per person, 2 adults
    raw: dict[str, Any]  # the search row, for fetch_details


# Display fields of an offer (last_minute_deals.details) and the lowest 30-day price per person the
# operator itself states, if any.
Details = tuple[dict[str, Any], Decimal | None]


def as_price(value: Any, path: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        raise ParseError(f"bad price at {path}: {value!r}")
    return Decimal(str(value))


def offer_key(operator: str, *parts: object) -> str:
    return "|".join((operator, *(str(p).replace("|", "/") for p in parts)))


def offer_url(site: str, path: Any) -> str:
    """The offer's address, on the operator's own host: "https://r.pl" + ".evil.com" is another site."""
    if not isinstance(path, str) or not path.startswith("/"):
        raise ParseError(f"unexpected offer URL: {path!r}")
    return site + path


def crawl_each(keys: Iterable[str], fetch: Callable[[str], Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """`fetch` for each key: (answers, bundle fields saying what is missing). A key with an odd answer is
    skipped; a failed request or MAX_SHAPE_ERRORS odd answers stop the crawl (`stopped`)."""
    got: dict[str, Any] = {}
    errors: list[str] = []
    stopped = False
    for key in keys:
        try:
            got[key] = fetch(key)
        except (*FETCH_ERRORS, *SHAPE_ERRORS) as e:
            errors.append(f"{key}: {type(e).__name__}: {e}")
            stopped = isinstance(e, FETCH_ERRORS) or len(errors) >= MAX_SHAPE_ERRORS
            if stopped:
                break
    return got, {"truncated": bool(errors), "fetch_error": "; ".join(errors) or None, "stopped": stopped}


def crawl_days(name: str, version: int, passengers: int, source: SourceConfig, today: date,
               fetch_day: Callable[[date], Any]) -> dict[str, Any]:
    """The raw bundle: `fetch_day` for each departure day of the horizon (see crawl_each)."""
    keys = ((today + timedelta(days=i)).isoformat() for i in range(1, int(source.payload["horizon_days"]) + 1))
    days, missing = crawl_each(keys, lambda key: fetch_day(date.fromisoformat(key)))
    return make_bundle(name, version, passengers, today, **missing, days=days)


def cheapest(days: dict[str, Any], offers: Iterable[PackageOffer]) -> list[PackageOffer]:
    """One offer per key. Days were fetched but hold no offer at all = the site changed."""
    best: dict[str, PackageOffer] = {}
    for o in offers:
        if o.key not in best or o.price < best[o.key].price:
            best[o.key] = o
    if days and not best:
        raise ParseError(f"no offers in any of {len(days)} days")
    return list(best.values())
