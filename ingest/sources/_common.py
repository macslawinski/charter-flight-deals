"""Helpers shared by the source modules: field validation, the bundle header, failure policy."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import httpx

from ingest.models import ParseError

# What PoliteClient.fetch raises when a request can't be completed: RequestCapReached, BlockedError
# and giving up after retries are RuntimeErrors. Crawls stop on these and keep what they have.
FETCH_ERRORS = (RuntimeError, httpx.HTTPError)
# What an unexpected response raises while it is being read. ParseError is a ValueError too.
SHAPE_ERRORS = (KeyError, IndexError, TypeError, AttributeError, ValueError, StopIteration)
# One odd route, airport or day is skipped and the run marked incomplete; this many mean the site
# changed: stop asking and fail the run.
MAX_SHAPE_ERRORS = 3

_IATA = re.compile(r"[A-Z]{3}")
_FLIGHT_NO = re.compile(r"[A-Z0-9]{2,3}\s?\d{1,4}[A-Z]?")


def req(obj: Any, key: str, path: str) -> Any:
    if not isinstance(obj, dict) or key not in obj or obj[key] is None:
        raise ParseError(f"missing required field {path}.{key}")
    return obj[key]


def as_iata(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IATA.fullmatch(value):
        raise ParseError(f"bad IATA code at {path}: {value!r}")
    return value


def as_flight_no(value: str, path: str) -> str:
    """'4M 872' -> '4M872'."""
    value = value.strip()
    if not _FLIGHT_NO.fullmatch(value):
        raise ParseError(f"bad flight number at {path}: {value!r}")
    return value.replace(" ", "")


def make_bundle(operator: str, version: int, passengers: int, today: date, *, truncated: bool,
                fetch_error: str | None, **data: Any) -> dict[str, Any]:
    """The raw bundle of one run. run.py and SQL (migration 027) read truncated and fetch_error."""
    return {"bundle_version": version, "operator": operator, "passengers": passengers,
            "fetched_for": today.isoformat(), "truncated": truncated, "fetch_error": fetch_error,
            **data}


def check_bundle(data: Any, operator: str, version: int) -> None:
    if not isinstance(data, dict) or data.get("bundle_version") != version \
            or data.get("operator") != operator:
        got = list(data)[:8] if isinstance(data, dict) else type(data).__name__
        raise ParseError(f"not a valid {operator} bundle v{version} (got {got})")
