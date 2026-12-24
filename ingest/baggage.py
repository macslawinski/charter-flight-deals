"""Is a checked bag in the listed ticket price? Used for display and like-for-like comparison. The deal
rule counts the same surcharge from table bag_fees (migration 032): change both together, a test in
tests/test_extra_pages.py compares them.

Checked by hand in each operator's own booking flow on CHECKED_ON:
- r.pl, Itaka, Exim, Anex: included (15-23 kg, stated next to the flight).
- TUI: not included. The next booking step adds it by itself; it can only be removed by phone
  ("W kolejnym kroku zostanie doliczona cena za bagaż rejestrowany"). 13 of 13 flights tried
  (Enter Air, LOT, Smartwings, Wizz Air): 430 zł to destinations in our 'exotic' zone, 140 zł to all others.
The amounts are also written out in the FAQ of web/pages/jak-liczymy.html.
Check again when TUI changes its price list or an operator is added.
"""

from datetime import date

CHECKED_ON = date(2026, 12, 23)
_INCLUDED = {"r_pl", "itaka", "exim", "anex"}


def bag_fee(operator: str, zone: str | None) -> int | None:
    """PLN per person, both ways, on top of the listed price; 0 = included, None = not checked."""
    if operator in _INCLUDED:
        return 0
    if operator == "tui" and zone:
        return 430 if zone == "exotic" else 140
    return None
