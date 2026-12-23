"""Polish public holidays and how many days of leave a trip takes. Pure date arithmetic, no data source."""

from __future__ import annotations

from datetime import date, timedelta
from functools import cache


def easter(year: int) -> date:
    """Easter Sunday, Gregorian calendar (Meeus/Jones/Butcher algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    x = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * x) // 451
    month, day = divmod(h + x - 7 * m + 114, 31)
    return date(year, month, day + 1)


@cache
def holidays(year: int) -> dict[date, str]:
    """Days off by law in Poland (ustawa o dniach wolnych od pracy; Christmas Eve since 2025)."""
    e = easter(year)
    return {
        date(year, 1, 1): "Nowy Rok",
        date(year, 1, 6): "Trzech Króli",
        e: "Wielkanoc",
        e + timedelta(days=1): "Poniedziałek Wielkanocny",
        date(year, 5, 1): "Święto Pracy",
        date(year, 5, 3): "Święto Konstytucji 3 Maja",
        e + timedelta(days=49): "Zielone Świątki",
        e + timedelta(days=60): "Boże Ciało",
        date(year, 8, 15): "Wniebowzięcie NMP",
        date(year, 11, 1): "Wszystkich Świętych",
        date(year, 11, 11): "Święto Niepodległości",
        date(year, 12, 24): "Wigilia",
        date(year, 12, 25): "Boże Narodzenie",
        date(year, 12, 26): "drugi dzień Bożego Narodzenia",
    }


def leave_days(outbound: date, back: date) -> int:
    """Mon-Fri days without a public holiday, both travel days included: flight times are unknown,
    so this is the most leave the trip can take for a Mon-Fri job."""
    days = (outbound + timedelta(days=i) for i in range((back - outbound).days + 1))
    return sum(1 for d in days if d.weekday() < 5 and d not in holidays(d.year))
