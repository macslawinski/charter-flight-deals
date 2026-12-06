"""Anex Tour Poland charter flights: SAMO ticket search (HTML) -> FlightOffers.

Discovered 2026-12-02. Anex's own site prices flights via ``webapi.anextour.com.pl/Ticket/Prices``,
which answers 401 to non-browser clients, so we don't use it. Its public SAMO booking front end
``https://search.anextour.com.pl/tickets`` answers our User-Agent normally:

    GET /tickets?samo_action=PRICES&TOWNFROMINC=1885&PORTFROMINC=6&TOWNTOINC=1179&PORTTOINC=5
        &CHECKIN=20270410&CHECKOUT=20270417&CHECKIN_DELTA=2&CHECKOUT_DELTA=2&ADULT=1&...

returns a jQuery script whose ``.ehtml("...")`` argument (a JSON string) is the result HTML: one
``<div class="flight ...">`` per itinerary with an outbound and an inbound ``info-block`` (date
``dd.mm.yyyy``, flight number "4M 872 (Y)", IATA codes in ``<span class="abbr">``) and the price
per person in ``data-cat-price`` (``data-cat-currency="4"`` = PLN). ``*_DELTA=2`` widens both dates
by +-2 days, so one request covers up to 25 date pairs.

Which requests to send comes from the open metadata endpoints of the same webapi (200 for us):
``Sources`` (origins; Polish ones), ``Targets`` (destinations per origin), ``Checkins`` /
``Checkouts`` (bitmaps of dates with flights, one character per day from ``startDate``).

One run (the user's choice, 2026-12-02): outbound dates within ``horizon_days`` (60), grouped into
5-day windows, and per window one request for ~7 and one for ~14 nights (+-2 days each way) when
the return bitmap has a flight in that range. ~300 requests.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx

from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import FlightOffer, ParseError

OPERATOR = "anex"
BUNDLE_VERSION = 1
DELTA = 2  # the SAMO form's only +-days option

_EHTML = re.compile(r'\.ehtml\(("(?:[^"\\]|\\.)*")\)', re.DOTALL)
_WS = re.compile(r"\s+")
# The parts parse reads; everything else (names, logos, popups, ~90% of the HTML) is dropped.
_KEEP = re.compile(r'<span class="day-date">[^<]*</span>|<div class="air-info">[^<]*|class="no-stops"'
                   r'|<span class="abbr">[^<]*</span>|<div class="info-block right">'
                   r'|data-cat-price="[^"]*"|data-cat-currency="[^"]*"')
_FLIGHT = re.compile(r'(?=<div class="flight[ "])')
_LEG = re.compile(
    r'<span class="day-date">([^<]*)</span>.*?<div class="air-info">\s*([^<(]*)'
    r'.*?<span class="abbr">([^<]*)</span>.*?<span class="abbr">([^<]*)</span>', re.DOTALL)
_PRICE = re.compile(r'data-cat-price="([^"]*)"[^>]*data-cat-currency="([^"]*)"')
_IATA = re.compile(r"^[A-Z]{3}$")
_FLIGHT_NO = re.compile(r"^[A-Z0-9]{2,3}\s?\d{1,4}[A-Z]?$")
_CITY_ID = re.compile(r"^\d+\.\d+$")  # SAMO city id, e.g. "1885.6"
PLN = "4"

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- crawling


def _meta(client: Fetcher, source: SourceConfig, path: str, params: dict[str, str],
          key: str) -> Any:
    meta = dataclasses.replace(source, url=source.payload["meta_url"])
    obj = client.fetch(meta, None, path=path, params=list(params.items())).json()
    if not isinstance(obj, dict) or key not in obj:
        raise ParseError(f"{path}: no {key} in response")
    return obj[key]


def bitmap_dates(obj: Any, path: str) -> list[date]:
    """{"validDates": "0012...", "startDate": "20261202"} -> the dates whose character isn't 0."""
    try:
        start = datetime.strptime(obj["startDate"], "%Y%m%d").date()
        bits = obj["validDates"]
    except (TypeError, KeyError, ValueError) as e:
        raise ParseError(f"{path}: bad date bitmap") from e
    if not isinstance(bits, str):
        raise ParseError(f"{path}: bad date bitmap")
    return [start + timedelta(days=i) for i, b in enumerate(bits) if b != "0"]


def windows(outbound: list[date]) -> list[date]:
    """Greedy centres of (2*DELTA+1)-day windows covering every outbound date."""
    centres: list[date] = []
    for d in sorted(outbound):
        if not centres or d > centres[-1] + timedelta(days=DELTA):
            centres.append(d + timedelta(days=DELTA))
    return centres


def price_params(src: str, trg: str, checkin: date, checkout: date, adults: int) -> list[tuple[str, str]]:
    (town_from, port_from), (town_to, port_to) = src.split("."), trg.split(".")
    return [
        ("samo_action", "PRICES"), ("TOWNFROMINC", town_from), ("PORTFROMINC", port_from),
        ("TOWNTOINC", town_to), ("PORTTOINC", port_to),
        ("CHECKIN", checkin.strftime("%Y%m%d")), ("CHECKOUT", checkout.strftime("%Y%m%d")),
        ("CHECKIN_DELTA", str(DELTA)), ("CHECKOUT_DELTA", str(DELTA)),
        ("ADULT", str(adults)), ("CHILD", "0"), ("CLASS", "0"), ("CURRENCYINC", PLN),
        ("AIRLINE", "0"), ("YESPLACES", "0"), ("DIRECT_FLIGHT", "0"),
        ("ONEWAY", "1"), ("FREIGHTBACK", "1"), ("flightType", "1"),
    ]


def extract_flights(text: str) -> list[str]:
    """PRICES script -> one compact string per itinerary: only the fragments parse reads."""
    m = _EHTML.search(text)
    if not m:
        raise ParseError("no .ehtml(...) result in the PRICES response")
    html = json.loads(m.group(1))
    return ['<div class="flight"> ' + _WS.sub(" ", " ".join(_KEEP.findall(b)))
            for b in _FLIGHT.split(html) if b.startswith('<div class="flight')]


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    """Metadata, then one PRICES request per (route, 5-day window, stay); the raw bundle."""
    p = source.payload
    adults, horizon = int(p.get("adults", 1)), int(p.get("horizon_days", 60))
    stays = [int(n) for n in p.get("stays", [7, 14])]
    until = today + timedelta(days=horizon)
    requests: list[dict[str, Any]] = []
    truncated, fetch_error, error = False, None, None
    try:
        sources = _meta(client, source, "Sources", {"withCharter": "true", "withRegular": "false"},
                        "Tickets_SOURCES")
        origins = [s for s in sources if isinstance(s, dict) and s.get("stateISO") == "PL"]
        if not origins:
            raise ParseError("Sources: no Polish origins")
        for s in origins:
            targets = _meta(client, source, "Targets", {"source": s["id"], "withCharter": "true",
                            "withRegular": "false"}, "Tickets_TARGETS")
            for t in targets:
                route = {"source": s["id"], "target": t["id"]}
                q = {"freightBack": "true", "source": s["id"], "target": t["id"]}
                outs = [d for d in bitmap_dates(_meta(client, source, "Checkins", q, "Tickets_CHECKINS"),
                                                f"Checkins {route}") if today < d <= until]
                if not outs:
                    continue
                backs = set(bitmap_dates(_meta(client, source, "Checkouts", q, "Tickets_CHECKOUTS"),
                                         f"Checkouts {route}"))
                for c in windows(outs):
                    for n in stays:
                        r = c + timedelta(days=n)
                        if not any(r + timedelta(days=k) in backs for k in range(-DELTA, DELTA + 1)):
                            continue
                        text = client.fetch(source, None,
                                            params=price_params(s["id"], t["id"], c, r, adults)).text
                        requests.append({**route, "checkin": c.isoformat(), "checkout": r.isoformat(),
                                         "flights": extract_flights(text)})
    except (RuntimeError, httpx.HTTPError) as e:  # RequestCapReached, BlockedError, give-up
        log.error("anex crawl stopped: %s", e)
        truncated, fetch_error = True, str(e)
    except (ParseError, KeyError, TypeError, AttributeError, ValueError) as e:
        log.error("anex crawl: unexpected shape: %s", e)
        error = f"{type(e).__name__}: {e}"
    log.info("anex: %d price requests, %d itineraries", len(requests),
             sum(len(r["flights"]) for r in requests))
    return {
        "bundle_version": BUNDLE_VERSION,
        "operator": OPERATOR,
        "passengers": adults,
        "fetched_for": today.isoformat(),
        "truncated": truncated,
        "fetch_error": fetch_error,
        "error": error,
        "requests": requests,
    }


# --------------------------------------------------------------------------- parsing


def _iata(value: str, path: str) -> str:
    value = value.strip()
    if not _IATA.match(value):
        raise ParseError(f"bad IATA code at {path}: {value!r}")
    return value


def _date(value: str, path: str) -> date:
    try:
        return datetime.strptime(value.strip(), "%d.%m.%Y").date()
    except ValueError as e:
        raise ParseError(f"bad date at {path}: {value!r}") from e


def _flight_no(value: str, path: str) -> str:
    value = value.strip()
    if not _FLIGHT_NO.match(value):
        raise ParseError(f"bad flight number at {path}: {value!r}")
    return value.replace(" ", "")


def parse(data: Any, observed_at: datetime) -> list[FlightOffer]:
    """Map one raw bundle to round-trip FlightOffers. Raise ParseError on unexpected shape."""
    if not isinstance(data, dict) or data.get("bundle_version") != BUNDLE_VERSION \
            or data.get("operator") != OPERATOR:
        got = list(data)[:8] if isinstance(data, dict) else type(data).__name__
        raise ParseError(f"not an anex bundle v{BUNDLE_VERSION} (got {got})")
    if data.get("passengers") != 1:
        raise ParseError(f"expected a 1-adult crawl, got passengers={data.get('passengers')!r}")
    if data.get("error"):
        raise ParseError(f"$: {data['error']}")
    reqs = data.get("requests")
    if not isinstance(reqs, list):
        raise ParseError("$.requests: expected a list")
    offers: list[FlightOffer] = []
    skipped = total = 0
    for ri, req in enumerate(reqs):
        flights = req.get("flights") if isinstance(req, dict) else None
        if not isinstance(flights, list):
            raise ParseError(f"$.requests[{ri}].flights: expected a list")
        for fi, block in enumerate(flights):
            total += 1
            offer = _offer(block, f"$.requests[{ri}].flights[{fi}]", observed_at, req)
            if offer is None:
                skipped += 1
            else:
                offers.append(offer)
    if total and skipped == total:
        raise ParseError(f"all {total} itineraries skipped as connecting/open-jaw: layout changed?")
    if skipped:
        log.info("anex: %d connecting or open-jaw itineraries skipped", skipped)
    return offers


def offer_url(req: dict[str, Any], outbound: date, inbound: date) -> str | None:
    """The public search page for exactly this route and these dates (checked 2026-12-06: it lists
    just this itinerary at our price). Uses the SAMO city ids of the request that found it."""
    src, tgt = req.get("source"), req.get("target")
    if not (isinstance(src, str) and _CITY_ID.match(src) and isinstance(tgt, str) and _CITY_ID.match(tgt)):
        return None
    return (f"https://anextour.com.pl/search/avia?airTo={tgt}&airFrom={src}&AIR_TICKETS_SORT=1"
            f"&isCharter=1&CHECKIN_BEG={outbound:%Y%m%d}&CHECKIN_END={inbound:%Y%m%d}"
            f"&classId=0&CURRENCY=4&ADULT=1&CHILD=0&direction=0")


def _offer(block: Any, path: str, observed_at: datetime, req: dict[str, Any]) -> FlightOffer | None:
    if not isinstance(block, str):
        raise ParseError(f"{path}: expected an HTML string")
    if block.count('class="no-stops"') != 2:
        return None  # a leg with stops: its second IATA code would be the stopover
    legs = _LEG.findall(block)
    prices = _PRICE.findall(block)
    if len(legs) != 2 or not prices:
        raise ParseError(f"{path}: expected 2 legs and a price, got {len(legs)} legs, "
                         f"{len(prices)} prices")
    (out_d, out_no, origin, dest), (ret_d, ret_no, ret_from, ret_to) = legs
    origin, dest = _iata(origin, f"{path}.out.from"), _iata(dest, f"{path}.out.to")
    if _iata(ret_from, f"{path}.back.from") != dest or _iata(ret_to, f"{path}.back.to") != origin:
        return None  # open-jaw
    outbound, inbound = _date(out_d, f"{path}.out.date"), _date(ret_d, f"{path}.back.date")
    if inbound < outbound:
        raise ParseError(f"{path}: return {inbound} before outbound {outbound}")
    amounts = []
    for value, currency in prices:  # several fares per itinerary: keep the cheapest
        if currency != PLN or not value.isdigit() or int(value) <= 0:
            raise ParseError(f"{path}: bad price {value!r} (currency {currency!r})")
        amounts.append(int(value))
    return FlightOffer(
        operator=OPERATOR,
        origin_iata=origin,
        dest_iata=dest,
        outbound_date=outbound,
        return_date=inbound,
        price_pln=Decimal(min(amounts)).quantize(Decimal("0.01")),
        observed_at=observed_at,
        flight_no=f"{_flight_no(out_no, f'{path}.out.flight')}/"
                  f"{_flight_no(ret_no, f'{path}.back.flight')}",
        offer_url=offer_url(req, outbound, inbound),
    )
