from datetime import datetime

import pytest

from backend.recurring_service import advance_occurrence


def test_daily_schedule_advances_one_day():
    assert advance_occurrence(datetime(2026, 1, 1, 9), "DAILY") == datetime(2026, 1, 2, 9)


def test_weekly_schedule_advances_seven_days():
    assert advance_occurrence(datetime(2026, 1, 1, 9), "WEEKLY") == datetime(2026, 1, 8, 9)


def test_monthly_schedule_clamps_end_of_month():
    assert advance_occurrence(datetime(2026, 1, 31, 9), "MONTHLY") == datetime(2026, 2, 28, 9)


def test_leap_year_monthly_schedule():
    assert advance_occurrence(datetime(2024, 1, 31, 9), "MONTHLY") == datetime(2024, 2, 29, 9)


def test_unknown_frequency_is_rejected():
    with pytest.raises(ValueError):
        advance_occurrence(datetime(2026, 1, 1), "YEARLY")
