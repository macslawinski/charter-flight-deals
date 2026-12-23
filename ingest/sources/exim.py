"""Exim Tours charter flights ("Bilety lotnicze"): server-rendered HTML list -> FlightOffers.

Discovered 2026-12-02. https://www.exim.pl/bilety-lotnicze embeds an iframe from the BlueVendo
booking system; its list is a plain GET to ``https://aff.exim.pl/index.php`` (no cookie, no token,
no paging: one request returns the whole date range, ~600 round trips / ~2 MB for the winter season).

Each result is ``<ul class="content-row item-row">`` with a hidden detail block per leg::

    <div class="Departure"> ... <b>SM 3022</b> ...
      <div class='FID_places'><div style='float:right;'>HRG</div><div>WAW</div></div>
      <div class='FID_dates'><div style='float:right;'>2026-12-03</div><div>2026-12-03</div></div>
    <div class="Arrival"> ... (the return leg, same layout)
    <div class="Price">1099<sup> PLN</sup>  (per person)

The floated-right ``div`` comes first in the HTML but is the arrival (right-hand) side: places and
dates are ``[arrival, departure]``. Only round trips are requested (``ticketkind`` 3); one-way
offers are a handful of positioning legs.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ingest.airports import POLISH_AIRPORTS
from ingest.config import SourceConfig
from ingest.http_client import Fetcher
from ingest.models import FlightOffer, ParseError
from ingest.sources._common import FETCH_ERRORS, as_flight_no, as_iata, check_bundle, make_bundle

OPERATOR = "exim"
BUNDLE_VERSION = 1

_ROW_START = re.compile(r'<ul class="content-row item-row"')
_WS = re.compile(r"\s+")
# Dropped from stored rows: inline styles, mobile labels, the info icon (~60% of the row).
_NOISE = re.compile(r"""\s(?:style)=(?:'[^']*'|"[^"]*")|<div class="show-xs lab">[^<]*</div>|<img [^>]*>""")
_LEG = (r'<div class="{kind}">.*?<b>([^<]*)</b>'
        r""".*?FID_places'>\s*<div[^>]*>([^<]*)</div>\s*<div>([^<]*)</div>"""
        r""".*?FID_dates'>\s*<div[^>]*>([^<]*)</div>\s*<div>([^<]*)</div>""")
_OUT = re.compile(_LEG.format(kind="Departure"), re.DOTALL)
_RET = re.compile(_LEG.format(kind="Arrival"), re.DOTALL)
_PRICE = re.compile(r'<div class="Price">\s*([\d\s ]+)<sup>\s*PLN', re.DOTALL)
_FLIGHT_ID = re.compile(r'flightid="([^"]+)"')
_SAFE_ID = re.compile(r"^\d+_\d+$")
# The "Rezerwuj" button's target (checked 2026-12-06: opens this flight's booking form, no token).
BOOKING_URL = ("https://aff.exim.pl/index.php?fun=16&affaction=flightticket&cmd=fticketbooking1"
               "&vars[adultnum]=1&vars[infants]=0&flightid=")

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- crawling


def request_params(source: SourceConfig, today: date) -> list[tuple[str, str]]:
    p = source.payload
    until = date.fromordinal(today.toordinal() + int(p.get("horizon_days", 365)))
    return [
        ("fun", "16"), ("affaction", "flightticket"), ("cmd", "results"),
        ("vars[ticketkind][]", "3"),  # round trip
        ("vars[departurecityid]", "0"), ("vars[nodeid]", "0"),
        ("vars[startdatefrom]", today.strftime("%d.%m.%Y")),
        ("vars[startdateto]", until.strftime("%d.%m.%Y")),
        ("vars[adultnum]", str(int(p.get("adults", 1)))), ("vars[infants]", "0"),
        ("page", "0"), ("vars[transporttypeid]", "0"),
    ]


def extract_rows(text: str) -> list[str]:
    """Split the page into result rows and keep only what parse reads: the flight detail block
    (legs) and the price, minus styling noise, whitespace collapsed (~0.6 KB per row). The raw
    bundle keeps this HTML, so a changed mapping can still be reparsed."""
    starts = [m.start() for m in _ROW_START.finditer(text)]
    rows = []
    for i, s in enumerate(starts):
        end = text.find("</ul>", s)
        if end < 0 or (i + 1 < len(starts) and end > starts[i + 1]):
            raise ParseError(f"row {i}: no closing </ul>")
        row = text[s:end]
        legs = row.find('<div class="Departure">')
        summary = row.find('<div class="Summation">')
        price = row.find('<div class="Price">')
        if min(legs, summary, price) < 0:
            # Keep the whole row: parse raises on it with the flightid, layout changes stay visible.
            rows.append(_WS.sub(" ", _NOISE.sub("", row)))
            continue
        rows.append(_WS.sub(" ", _NOISE.sub("", row[legs:summary] + row[price:])))
    return rows


def crawl(client: Fetcher, source: SourceConfig, today: date) -> dict[str, Any]:
    """One GET for the whole date range; returns the raw bundle (JSON-serializable)."""
    rows: list[str] = []
    error = fetch_error = None
    truncated = False
    try:
        text = client.fetch(source, None, params=request_params(source, today)).text
        rows = extract_rows(text)
        if not rows and "Brak wyników" not in text:
            error = "no result rows and no 'Brak wyników' marker: layout changed?"
    except FETCH_ERRORS as e:
        log.error("exim crawl failed: %s", e)
        truncated, fetch_error = True, str(e)
    except ParseError as e:
        error = str(e)
    log.info("exim: %d rows", len(rows))
    return make_bundle(OPERATOR, BUNDLE_VERSION, int(source.payload.get("adults", 1)), today,
                       truncated=truncated, fetch_error=fetch_error, error=error, rows=rows)


# --------------------------------------------------------------------------- parsing


def _date(value: str, path: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as e:
        raise ParseError(f"bad date at {path}: {value!r}") from e


def parse_price(value: str, path: str) -> Decimal:
    digits = re.sub(r"[\s ]", "", value)
    if not digits.isdigit() or int(digits) <= 0:
        raise ParseError(f"bad price at {path}: {value!r}")
    return Decimal(digits).quantize(Decimal("0.01"))


def parse(data: Any, observed_at: datetime) -> list[FlightOffer]:
    """Map one raw bundle to round-trip FlightOffers. Raise ParseError on unexpected shape."""
    check_bundle(data, OPERATOR, BUNDLE_VERSION)
    if data.get("passengers") != 1:
        raise ParseError(f"expected a 1-adult crawl, got passengers={data.get('passengers')!r}")
    if data.get("error"):
        raise ParseError(f"$: {data['error']}")
    rows = data.get("rows")
    if not isinstance(rows, list):
        raise ParseError("$.rows: expected a list")

    offers: list[FlightOffer] = []
    open_jaw = 0
    for i, row in enumerate(rows):
        offer = _offer(row, f"$.rows[{i}]", observed_at)
        if offer is None:
            open_jaw += 1
        else:
            offers.append(offer)
    if open_jaw:
        log.info("exim: %d open-jaw offers skipped", open_jaw)
    return offers


def _offer(row: Any, path: str, observed_at: datetime) -> FlightOffer | None:
    if not isinstance(row, str):
        raise ParseError(f"{path}: expected an HTML string")
    out_m, ret_m, price_m = _OUT.search(row), _RET.search(row), _PRICE.search(row)
    if not out_m or not ret_m or not price_m:
        missing = [n for n, m in (("Departure", out_m), ("Arrival", ret_m), ("Price", price_m)) if not m]
        fid = _FLIGHT_ID.search(row)
        raise ParseError(f"{path} (flightid {fid.group(1) if fid else '?'}): no {', '.join(missing)} block")
    out_no, out_to, out_from, _, out_date = out_m.groups()
    ret_no, ret_to, ret_from, _, ret_date = ret_m.groups()
    origin = as_iata(out_from.strip(), f"{path}.Departure.from")
    # Exim sells flights from Poland only. Stored rows lose the float:right marker that tells arrival
    # from departure, so a swapped column order would silently reverse routes: fail instead.
    if origin not in POLISH_AIRPORTS:
        raise ParseError(f"{path}: departure {origin!r} is not a Polish airport (column order changed?)")
    dest = as_iata(out_to.strip(), f"{path}.Departure.to")
    if as_iata(ret_from.strip(), f"{path}.Arrival.from") != dest \
            or as_iata(ret_to.strip(), f"{path}.Arrival.to") != origin:
        return None  # open-jaw: doesn't fit one origin/destination segment
    outbound = _date(out_date, f"{path}.Departure.date")
    inbound = _date(ret_date, f"{path}.Arrival.date")
    if inbound < outbound:
        raise ParseError(f"{path}: return {inbound} before outbound {outbound}")
    fid = _FLIGHT_ID.search(row)
    return FlightOffer(
        operator=OPERATOR,
        origin_iata=origin,
        dest_iata=dest,
        outbound_date=outbound,
        return_date=inbound,
        price_pln=parse_price(price_m.group(1), f"{path}.Price"),
        observed_at=observed_at,
        flight_no=f"{as_flight_no(out_no, f'{path}.Departure.flight')}/"
                  f"{as_flight_no(ret_no, f'{path}.Arrival.flight')}",
        offer_url=BOOKING_URL + fid.group(1) if fid and _SAFE_ID.match(fid.group(1)) else None,
    )
