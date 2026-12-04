"""TUI Poland charter flights ("Bilety czarterowe"): JSON search API -> FlightOffers.

Discovered 2026-12-02 on https://www.tui.pl/wyszukiwarka-lotow. ``POST /api/www/search/offers/charter``
with a JSON body; works without cookies or API key. Response::

    {"pagination": {"page", "pageSize", "totalResults", "pagesCount"}, "offers": [...]}

Each offer has ``departureFlight`` / ``returnFlight`` legs (``airLineCode`` + ``flightNumber``,
``departure`` / ``arrival`` with ``airportCode`` and ``date`` as "dd.mm.yyyy"), ``duration`` (nights)
and ``price.discountPerPersonPrice`` (PLN per person, digits as a string).

Quirks (see docs/operators-plan.md):
- ``totalResults`` is capped at 1500, so one run = one query per departure airport (each < 1500).
- Paging is broken: ``page`` is 0-based and page p>0 is shifted (offers get skipped; the site's own
  UI asks for page 1 and silently loses the first 9). So: one page per origin, ``pageSize`` 1500.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import httpx

from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import FlightOffer, ParseError

OPERATOR = "tui"
BUNDLE_VERSION = 1
RESULT_CAP = 1500  # server-side cap on totalResults; also our page size (one page per origin)

_IATA = re.compile(r"^[A-Z]{3}$")
_DATE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
_PRICE = re.compile(r"^\d{1,6}(?:[.,]\d{1,2})?$")
_POINT_KEYS = ("airportCode", "date", "time")

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- crawling


def request_body(source: SourceConfig, origin: str) -> dict[str, Any]:
    p = source.payload
    return {
        "offerType": "CHARTER",
        "childrenBirthdays": [],
        "departuresCodes": [origin],
        "destinationsCodes": [],
        "numberOfAdults": int(p.get("adults", 1)),
        "durationFrom": str(p.get("duration_from", 1)),
        "durationTo": str(p.get("duration_to", 30)),
        "site": "wyszukiwarka-lotow",
        "metaData": {"page": 0, "pageSize": RESULT_CAP, "sorting": "price"},
        "filters": [],
    }


def _trim_leg(leg: Any) -> Any:
    if not isinstance(leg, dict):
        return leg
    out = {k: leg[k] for k in ("airLineCode", "flightNumber") if k in leg}
    for k in ("departure", "arrival"):
        if isinstance(leg.get(k), dict):
            out[k] = {pk: leg[k][pk] for pk in _POINT_KEYS if pk in leg[k]}
        elif k in leg:
            out[k] = leg[k]
    return out


def trim_offer(o: Any) -> Any:
    """Keep only what parse needs (offers carry checkout URLs, USPs, insurance texts)."""
    if not isinstance(o, dict):
        return o
    out: dict[str, Any] = {k: o[k] for k in ("offerCode", "duration", "checkoutUrl") if k in o}
    for k in ("departureFlight", "returnFlight"):
        if k in o:
            out[k] = _trim_leg(o[k])
    if isinstance(o.get("price"), dict):
        out["price"] = {k: o["price"][k] for k in ("discountPerPersonPrice", "currency")
                        if k in o["price"]}
    if isinstance(o.get("participants"), dict):
        out["participants"] = {"numberOfAdults": o["participants"].get("numberOfAdults")}
    return out


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    """One request per departure airport; returns the raw bundle (JSON-serializable).

    Unexpected shape or an origin at the result cap is recorded as an error page and stops the
    crawl (``parse`` then fails loudly). A fetch failure stops the crawl and marks it truncated,
    keeping the origins fetched so far.
    """
    pages: list[dict[str, Any]] = []
    truncated, fetch_error = False, None
    for origin in source.payload.get("origins", []):
        try:
            obj = client.fetch(source, request_body(source, origin)).json()
        except (RuntimeError, httpx.HTTPError) as e:  # RequestCapReached, BlockedError, give-up
            log.error("tui crawl stopped at %s: %s", origin, e)
            truncated, fetch_error = True, f"{origin}: {e}"
            break
        except ValueError as e:  # not JSON
            pages.append({"origin": origin, "error": f"not JSON: {e}"})
            break
        pag = obj.get("pagination") if isinstance(obj, dict) else None
        items = obj.get("offers") if isinstance(obj, dict) else None
        total = pag.get("totalResults") if isinstance(pag, dict) else None
        if not isinstance(items, list) or not isinstance(total, int):
            got = list(obj)[:8] if isinstance(obj, dict) else type(obj).__name__
            pages.append({"origin": origin, "error": f"unexpected shape: {got}"})
            break
        if total >= RESULT_CAP:
            pages.append({"origin": origin,
                          "error": f"totalResults {total} at the {RESULT_CAP} cap: split the query"})
            break
        log.info("tui %s: %d offers (%d reported)", origin, len(items), total)
        pages.append({"origin": origin, "total": total, "offers": [trim_offer(o) for o in items]})

    return {
        "bundle_version": BUNDLE_VERSION,
        "operator": OPERATOR,
        "passengers": int(source.payload.get("adults", 1)),
        "fetched_for": today.isoformat(),
        "truncated": truncated,
        "fetch_error": fetch_error,
        "pages": pages,
    }


# --------------------------------------------------------------------------- parsing


def _req(obj: Any, key: str, path: str) -> Any:
    if not isinstance(obj, dict) or key not in obj or obj[key] is None:
        raise ParseError(f"missing required field {path}.{key}")
    return obj[key]


def _iata(obj: Any, path: str) -> str:
    code = _req(obj, "airportCode", path)
    if not isinstance(code, str) or not _IATA.match(code):
        raise ParseError(f"bad IATA code at {path}.airportCode: {code!r}")
    return code


def _date(obj: Any, path: str) -> date:
    value = _req(obj, "date", path)
    if not isinstance(value, str) or not _DATE.match(value):
        raise ParseError(f"bad date at {path}.date: {value!r}")
    try:
        return datetime.strptime(value, "%d.%m.%Y").date()
    except ValueError as e:
        raise ParseError(f"bad date at {path}.date: {value!r}") from e


def _flight_no(leg: Any, path: str) -> str | None:
    airline, number = leg.get("airLineCode"), leg.get("flightNumber")
    if not airline or not number:
        return None
    if not isinstance(airline, str) or not isinstance(number, str):
        raise ParseError(f"bad flight number at {path}: {airline!r} {number!r}")
    return f"{airline}{number}"


def parse_price(value: Any, path: str) -> Decimal:
    """'1190' -> Decimal('1190.00'). Anything else (empty, formatted, <= 0) -> ParseError."""
    if not isinstance(value, str) or not _PRICE.match(value):
        raise ParseError(f"bad price at {path}: {value!r}")
    price = Decimal(value.replace(",", ".")).quantize(Decimal("0.01"))
    if price <= 0:
        raise ParseError(f"non-positive price at {path}: {value!r}")
    return price


def parse(data: Any, observed_at: datetime) -> list[FlightOffer]:
    """Map one raw bundle to FlightOffers. Raise ParseError on unexpected shape."""
    if not isinstance(data, dict) or data.get("bundle_version") != BUNDLE_VERSION \
            or data.get("operator") != OPERATOR:
        got = list(data)[:8] if isinstance(data, dict) else type(data).__name__
        raise ParseError(f"not a tui bundle v{BUNDLE_VERSION} (got {got})")
    passengers = data.get("passengers")
    if not isinstance(passengers, int) or passengers < 1:
        raise ParseError(f"bad passengers {passengers!r}")
    pages = _req(data, "pages", "$")
    if not isinstance(pages, list) or not pages:
        raise ParseError("$.pages: expected a non-empty list")

    offers: list[FlightOffer] = []
    open_jaw = 0
    for pi, page in enumerate(pages):
        ppath = f"$.pages[{pi}]"
        if not isinstance(page, dict):
            raise ParseError(f"{ppath}: expected an object")
        if "error" in page:
            raise ParseError(f"{ppath} ({page.get('origin')}): {page['error']}")
        items = _req(page, "offers", ppath)
        if not isinstance(items, list):
            raise ParseError(f"{ppath}.offers: expected a list")
        for oi, o in enumerate(items):
            offer = _offer(o, f"{ppath}.offers[{oi}]", observed_at, passengers)
            if offer is None:
                open_jaw += 1
            else:
                offers.append(offer)
    if open_jaw:
        log.info("tui: %d open-jaw offers skipped", open_jaw)
    return offers


def _checkout_url(o: dict[str, Any]) -> str | None:
    url = o.get("checkoutUrl")
    return url if isinstance(url, str) and url.startswith("https://www.tui.pl/") else None


def _offer(o: Any, path: str, observed_at: datetime, passengers: int) -> FlightOffer | None:
    """One offer -> FlightOffer; None for an open-jaw itinerary (skipped, counted by caller)."""
    if not isinstance(o, dict):
        raise ParseError(f"{path}: expected an object")
    price_obj = _req(o, "price", path)
    if price_obj.get("currency") != "zł":
        raise ParseError(f"{path}.price.currency: expected 'zł', got {price_obj.get('currency')!r}")
    adults = (o.get("participants") or {}).get("numberOfAdults")
    if adults is not None and adults != passengers:
        raise ParseError(f"{path}.participants: {adults} adults, crawl asked for {passengers}")
    op = f"{path}.departureFlight"
    out_leg = _req(o, "departureFlight", path)
    origin = _iata(_req(out_leg, "departure", op), f"{op}.departure")
    dest = _iata(_req(out_leg, "arrival", op), f"{op}.arrival")
    out_date = _date(_req(out_leg, "departure", op), f"{op}.departure")
    out_no = _flight_no(out_leg, op)
    price = parse_price(_req(price_obj, "discountPerPersonPrice", f"{path}.price"),
                        f"{path}.price.discountPerPersonPrice")

    ret_leg = o.get("returnFlight")
    if ret_leg is None:  # one-way (none seen on 2026-12-02; kept for include_one_way)
        return FlightOffer(operator=OPERATOR, origin_iata=origin, dest_iata=dest,
                           outbound_date=out_date, return_date=None, price_pln=price,
                           observed_at=observed_at, flight_no=out_no, offer_url=_checkout_url(o))
    rp = f"{path}.returnFlight"
    ret_from = _iata(_req(ret_leg, "departure", rp), f"{rp}.departure")
    ret_to = _iata(_req(ret_leg, "arrival", rp), f"{rp}.arrival")
    if ret_from != dest or ret_to != origin:
        return None  # open-jaw: doesn't fit one origin/destination segment
    ret_date = _date(_req(ret_leg, "departure", rp), f"{rp}.departure")
    if ret_date < out_date:
        raise ParseError(f"{path}: return {ret_date} before outbound {out_date}")
    ret_no = _flight_no(ret_leg, rp)
    return FlightOffer(
        operator=OPERATOR,
        origin_iata=origin,
        dest_iata=dest,
        outbound_date=out_date,
        return_date=ret_date,
        price_pln=price,
        observed_at=observed_at,
        flight_no=f"{out_no}/{ret_no}" if out_no and ret_no else None,
        offer_url=_checkout_url(o),
    )
