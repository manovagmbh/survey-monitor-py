from datetime import date

import pytest

from survey_monitor.periods import Window, build_periods


@pytest.mark.parametrize("anchor,start,stop,previous", [
    ("2026-11-11", "2026-11-02", "2026-11-09", "2026-10-26"),
    ("2026-11-09", "2026-11-02", "2026-11-09", "2026-10-26"),
    ("2026-01-01", "2025-12-22", "2025-12-29", "2025-12-15"),
])
def test_complete_weeks(anchor, start, stop, previous):
    result = build_periods("week", date.fromisoformat(anchor))
    assert result.current == Window(date.fromisoformat(start), date.fromisoformat(stop))
    assert result.previous.start == date.fromisoformat(previous)
    assert result.year.start.weekday() == result.current.start.weekday()
    assert (result.current.start - result.year.start).days == 364


@pytest.mark.parametrize("anchor,start,stop,year_start,year_stop", [
    ("2026-11-11", "2026-10-01", "2026-11-01", "2025-10-01", "2025-11-01"),
    ("2025-03-01", "2025-02-01", "2025-03-01", "2024-02-01", "2024-03-01"),
    ("2024-03-01", "2024-02-01", "2024-03-01", "2023-02-01", "2023-03-01"),
    ("2026-01-01", "2025-12-01", "2026-01-01", "2024-12-01", "2025-01-01"),
])
def test_complete_months(anchor, start, stop, year_start, year_stop):
    result = build_periods("month", date.fromisoformat(anchor))
    assert result.current == Window(date.fromisoformat(start), date.fromisoformat(stop))
    assert result.previous.stop == result.current.start
    assert result.year == Window(date.fromisoformat(year_start), date.fromisoformat(year_stop))


def test_custom_range_end_is_inclusive_and_previous_is_equal_length():
    result = build_periods("custom", date(2026, 11, 11), start=date(2026, 10, 15), end=date(2026, 10, 20))
    assert result.current.stop == date(2026, 10, 21)
    assert result.previous == Window(date(2026, 10, 9), date(2026, 10, 15))
    assert result.year == Window(date(2025, 10, 15), date(2025, 10, 21))


def test_february_29_custom_single_day():
    result = build_periods("custom", date(2024, 3, 1), start=date(2024, 2, 29), end=date(2024, 2, 29))
    assert result.year == Window(date(2023, 2, 28), date(2023, 3, 1))


def test_rolling_month_clamps_short_months():
    result = build_periods("month", date(2026, 3, 31), rolling=True)
    assert result.current == Window(date(2026, 2, 28), date(2026, 3, 31))
    assert result.previous == Window(date(2026, 1, 28), date(2026, 2, 28))


def test_rolling_week_and_calendar_year_override():
    result = build_periods("week", date(2026, 11, 11), rolling=True, year_alignment="calendar")
    assert result.current == Window(date(2026, 11, 4), date(2026, 11, 11))
    assert result.year == Window(date(2025, 11, 4), date(2025, 11, 11))


@pytest.mark.parametrize("kwargs", [{}, {"start": date(2026, 1, 1)}, {"start": date(2026, 2, 1), "end": date(2026, 1, 1)}, {"start": date(2026, 1, 1), "end": date(2026, 1, 2), "rolling": True}])
def test_invalid_custom_ranges(kwargs):
    with pytest.raises(ValueError):
        build_periods("custom", date(2026, 11, 11), **kwargs)


def test_noncustom_rejects_custom_dates():
    with pytest.raises(ValueError):
        build_periods("week", date(2026, 11, 11), start=date(2026, 1, 1))


def test_configured_week_start_selects_previous_complete_week():
    result = build_periods("week", date(2026, 11, 11), week_start=6)
    assert result.current == Window(date(2026, 11, 1), date(2026, 11, 8))


@pytest.mark.parametrize("week_start", [0, 2, 6])
def test_fixed_cutoff_ignores_weekday_and_matches_seven_day_example(week_start):
    result = build_periods("week", date(2026, 11, 11), cutoff=date(2026, 1, 8), window_days=7, week_start=week_start)
    assert result.current == Window(date(2026, 1, 1), date(2026, 1, 8))
    assert result.previous == Window(date(2025, 12, 25), date(2026, 1, 1))


def test_inclusive_cutoff_still_contains_exactly_seven_days():
    result = build_periods("week", date(2026, 11, 11), cutoff=date(2026, 1, 8), cutoff_inclusive=True)
    assert result.current == Window(date(2026, 1, 2), date(2026, 1, 9))


def test_arbitrary_day_window_and_previous_range():
    result = build_periods("days", date(2026, 11, 11), window_days=10)
    assert result.current == Window(date(2026, 11, 1), date(2026, 11, 11))
    assert result.previous == Window(date(2026, 10, 22), date(2026, 11, 1))


def test_month_cutoff_overrides_week_start():
    result = build_periods("month", date(2026, 11, 11), cutoff=date(2026, 4, 1), week_start=6)
    assert result.current == Window(date(2026, 3, 1), date(2026, 4, 1))


@pytest.mark.parametrize("pipeline,start_month", [("samon_winter", 11), ("samon_sommer", 5), ("tmona", 11)])
def test_season_uses_calendar_dates_while_weekly_year_window_still_uses_52_weeks(pipeline, start_month):
    periods = build_periods("week", date(2025, 12, 8))
    windows = dict(periods.report_items(pipeline))
    assert windows["current"] == Window(date(2025, 12, 1), date(2025, 12, 8))
    assert windows["year"] == Window(date(2024, 12, 2), date(2024, 12, 9))
    assert windows["season"] == Window(date(2025, start_month, 1), date(2025, 12, 8))
    assert windows["season_year"] == Window(date(2024, start_month, 1), date(2024, 12, 8))


@pytest.mark.parametrize("pipeline,season_start", [("samon_winter", date(2025, 11, 1)), ("samon_sommer", date(2025, 5, 1))])
def test_season_rolls_over_on_the_reporting_end_day(pipeline, season_start):
    until_start = dict(build_periods("week", season_start, cutoff=season_start).report_items(pipeline))
    assert until_start["season"] == Window(season_start.replace(year=2024), season_start)
    including_start = dict(build_periods("week", season_start, cutoff=season_start, cutoff_inclusive=True).report_items(pipeline))
    assert including_start["season"].start == season_start
    assert including_start["season"].end == season_start
    assert including_start["season_year"].end == season_start.replace(year=2024)


def test_leap_day_season_comparison_ends_on_february_28_in_the_prior_year():
    periods = build_periods("week", date(2024, 2, 29), cutoff=date(2024, 2, 29), cutoff_inclusive=True)
    windows = dict(periods.report_items("tmona"))
    assert windows["season"].end == date(2024, 2, 29)
    assert windows["season_year"].end == date(2023, 2, 28)
