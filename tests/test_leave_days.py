import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from leave_days import easter, holidays, leave_days


def test_easter_and_movable_holidays():
    assert [easter(y) for y in (2024, 2025, 2026, 2027, 2038)] == [
        date(2024, 3, 31), date(2025, 4, 20), date(2026, 4, 5), date(2027, 3, 28), date(2038, 4, 25)]
    assert holidays(2027)[date(2027, 5, 27)] == "Boże Ciało"


def test_leave_days_counts_both_travel_days_and_skips_holidays():
    assert leave_days(date(2027, 1, 16), date(2027, 1, 23)) == 5  # Sat-Sat
    assert leave_days(date(2027, 1, 18), date(2027, 1, 25)) == 6  # Mon-Mon
    assert leave_days(date(2026, 12, 23), date(2026, 12, 30)) == 4  # Wed-Wed over Christmas
    assert leave_days(date(2027, 1, 2), date(2027, 1, 9)) == 4  # 6 January is a Wednesday
