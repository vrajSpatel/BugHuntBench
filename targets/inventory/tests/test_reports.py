from datetime import date, datetime, timezone

import pytest

from inventory.models import Product
from inventory.reports import (
    Movement,
    business_date,
    daily_net_movement,
    days_of_cover,
    fill_rate,
    group_by_tag,
    weekly_totals,
)


def ts(*args) -> float:
    return datetime(*args, tzinfo=timezone.utc).timestamp()


def test_business_date_in_utc():
    assert business_date(ts(2026, 3, 1, 2, 30)) == date(2026, 3, 1)


def test_daily_net_movement():
    moves = [
        Movement("A", -3, ts(2026, 3, 1, 9)),
        Movement("A", +10, ts(2026, 3, 1, 17)),
        Movement("B", -1, ts(2026, 3, 2, 8)),
    ]
    assert daily_net_movement(moves) == {date(2026, 3, 1): 7, date(2026, 3, 2): -1}


def test_weekly_totals_full_weeks():
    assert weekly_totals([1] * 14) == [7, 7]


def test_weekly_totals_short_last_week():
    assert weekly_totals(list(range(10))) == [21, 24]


def test_fill_rate():
    assert fill_rate(3, 4) == 0.75
    assert fill_rate(0, 0) == 1.0


def test_days_of_cover():
    now = ts(2026, 3, 10)
    moves = [
        Movement("A", -7, now - 3600),
        Movement("A", -7, now - 3 * 86_400),
        Movement("A", +50, now - 3600),
        Movement("A", -100, now - 30 * 86_400),  # outside the window
    ]
    assert days_of_cover(20, moves, now=now) == pytest.approx(10.0)
    assert days_of_cover(5, [], now=now) is None


def test_group_by_tag():
    products = [
        Product("A", "a", 1, tags=["red"]),
        Product("B", "b", 1, tags=["big", "red"]),
        Product("C", "c", 1),
    ]
    assert group_by_tag(products) == {"red": ["A", "B"], "big": ["B"], "untagged": ["C"]}
