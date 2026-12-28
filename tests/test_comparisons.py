"""Synthetic daily service comparisons, with no transport or HA instance."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.archive import ArchivedDay
from custom_components.melcloud_diagnostics.core.balance import ServiceEnergy
from custom_components.melcloud_diagnostics.core.comparisons import (
    ComparisonSettings,
    compare_service,
)
from custom_components.melcloud_diagnostics.core.energy import HOUR, day_window
from custom_components.melcloud_diagnostics.core.models import DataError

TODAY = date(2026, 3, 31)
ZONE = ZoneInfo("Europe/Rome")
HEAT = ServiceEnergy(
    6,
    24,
    "estimated",
    hours=3,
    standby_included=False,
    consumption_type="measured",
    production_type="estimated",
)
DHW = replace(HEAT, consumed=2, produced=5, hours=1)


def _row(age, heat=4, dhw=2.5, *, today=TODAY, **changes):
    day = today - timedelta(days=age)
    start, end = day_window(day, ZONE)
    consumed = 800 / (changes.get("coverage") or 80)
    row = ArchivedDay(
        day,
        consumed,
        6 * heat + 2 * dhw + 3,
        end + timedelta(minutes=5),
        outside=4,
        flow=33,
        coverage=80,
        paired_hours=5,
        expected_hours=(end - start) // HOUR,
        heating=replace(HEAT, produced=6 * heat),
        dhw=replace(DHW, produced=2 * dhw),
        consumption_type="measured",
        production_type="estimated",
        residual_consumed=consumed - 8,
        residual_produced=3,
    )
    return replace(row, **changes)


BASE = (_row(5, 3), _row(4, 4), _row(3, 8))
RECENT = (_row(2, 2), _row(1, 1.5, outside=5, flow=34, coverage=85))


def test_median_of_distinct_prior_days_and_service_specific_evidence():
    rows = BASE + RECENT + (_row(0, 7), _row(-1, 7), _row(31, 7))
    result = compare_service(reversed(rows), "heating", TODAY)
    assert result.ready and result.reason is None and result.service == "heating"
    assert result.baseline_days == tuple(row.day for row in BASE)
    assert result.recent_days == tuple(row.day for row in RECENT)
    assert result.baseline_cop == 4 and result.recent_cops == (2, 1.5)
    assert result.recent_coverage == (80, 85)
    assert result.recent_outside == (4, 5) and result.recent_flow == (33, 34)
    assert result.source == "melcloud_home" and result.method == "estimated"
    assert result.consumption_type == "measured" and result.production_type == "estimated"
    hot_water = compare_service(rows, "dhw", TODAY)
    assert hot_water.ready and hot_water.baseline_cop == 2.5
    assert hot_water.recent_cops == (2.5, 2.5)


@pytest.mark.parametrize(("today", "length"), [(TODAY, 23), (date(2026, 10, 27), 25)])
def test_local_calendar_dates_across_dst(today, length):
    rows = [
        replace(row, method="hourly", paired_hours=row.expected_hours)
        for row in (_row(age, today=today) for age in range(1, 6))
    ]
    assert rows[1].expected_hours == length
    assert rows[1].acquired_at.date() == rows[1].day
    result = compare_service(rows, "heating", today)
    assert result.ready and result.recent_days == (rows[1].day, rows[0].day)
    rows[1] = replace(rows[1], paired_hours=length - 1)
    assert compare_service(rows, "heating", today).reason == "partial_day"


def test_recent_dates_cannot_be_substituted_or_joined_to_the_reference():
    for rows in ((), (*BASE, _row(6), _row(1)), (*BASE, _row(6), _row(2)), (_row(0),)):
        result = compare_service(rows, "heating", TODAY)
        assert not result.ready and result.reason == "insufficient_history"
        assert not result.recent_cops and result.baseline_cop is None
    result = compare_service(BASE[1:] + RECENT, "heating", TODAY)
    assert not result.ready and result.baseline_cop is None
    assert len(result.baseline_days) == 2 and result.recent_cops == (2, 1.5)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"closed": False}, "partial_day"),
        ({"quality": "partial"}, "partial_day"),
        ({"method": "unpaired"}, "partial_day"),
        ({"produced": None}, "partial_day"),
        ({"heating": ServiceEnergy()}, "missing_service"),
        ({"heating": replace(HEAT, consumed=0)}, "missing_service"),
        ({"heating": replace(HEAT, produced=float("inf"))}, "missing_service"),
        ({"heating": replace(HEAT, produced=None)}, "missing_service"),
        ({"outside": None}, "missing_conditions"),
        ({"flow": float("nan")}, "missing_conditions"),
        ({"coverage": 79.99}, "low_coverage"),
        ({"coverage": None}, "low_coverage"),
        ({"source": "esphome"}, "source_changed"),
        ({"heating": replace(HEAT, method="direct", hours=0)}, "method_changed"),
        ({"heating": replace(HEAT, consumption_type="estimated")}, "method_changed"),
        ({"heating": replace(HEAT, production_type="measured")}, "method_changed"),
        ({"heating": replace(HEAT, standby_included=True)}, "method_changed"),
        ({"consumption_type": "unspecified"}, "method_changed"),
        ({"outside": 6.01}, "conditions_changed"),
        ({"flow": 36.01}, "conditions_changed"),
        ({"coverage": 90.01}, "conditions_changed"),
    ],
)
def test_unusable_recent_day_suspends_and_bad_history_is_excluded(changes, reason):
    result = compare_service((*BASE, _row(2), _row(1, **changes)), "heating", TODAY)
    assert not result.ready and result.reason == reason and result.baseline_cop is None
    result = compare_service((*BASE[1:], _row(5, **changes), *RECENT), "heating", TODAY)
    assert not result.ready and result.reason == "insufficient_history"
    assert result.baseline_days == (BASE[1].day, BASE[2].day)


def test_each_reference_day_must_match_both_days_including_tolerance_boundaries():
    rows = [
        _row(30, 5, coverage=90, outside=6, flow=36),
        _row(8, outside=2),  # Matches the first day only.
        _row(7, flow=37),  # Matches the second day only.
        _row(6, coverage=95),
        *BASE,
        *RECENT,
    ]
    result = compare_service(rows, "heating", TODAY)
    assert result.ready and result.baseline_cop == 4.5
    assert result.baseline_days == (rows[0].day, *(row.day for row in BASE))
    settings = ComparisonSettings(lookback_days=29, min_days=4)
    assert not compare_service(rows, "heating", TODAY, settings).ready
    settings = ComparisonSettings(min_coverage=85)
    assert compare_service(rows, "heating", TODAY, settings).reason == "low_coverage"
    settings = ComparisonSettings(coverage_tolerance=0, outside_tolerance=0, flow_tolerance=0)
    assert compare_service(rows, "heating", TODAY, settings).reason == "conditions_changed"


def test_corrections_duplicates_and_conflicts_are_order_independent():
    changed = replace(_row(4, 5), acquired_at=BASE[1].acquired_at + HOUR)
    rows = (*BASE, *RECENT, BASE[2], changed, BASE[1])
    result = compare_service(rows, "heating", TODAY)
    assert result.ready and result.baseline_cop == 5
    assert result == compare_service(reversed(rows), "heating", TODAY)
    for conflict in (
        replace(changed, outside=5),
        replace(changed, source="esphome"),
        replace(changed, acquired_at=changed.acquired_at + HOUR, outside=None),
    ):
        result = compare_service((*rows, conflict), "heating", TODAY)
        assert not result.ready and changed.day not in result.baseline_days


def test_zero_heat_is_a_real_cop_but_a_zero_reference_cannot_define_a_relative_drop():
    result = compare_service((*BASE, _row(2, 0), _row(1, 0)), "heating", TODAY)
    assert result.ready and result.recent_cops == (0, 0)
    rows = (_row(5, 0), _row(4, 0), _row(3, 2), *RECENT)
    result = compare_service(rows, "heating", TODAY)
    assert not result.ready and result.baseline_cop is None


def test_direct_pairs_keep_their_own_nature_and_do_not_mix_with_estimates():
    pair = ServiceEnergy(6, 18, "direct", consumption_type="estimated", production_type="measured")
    rows = [_row(age, heat=3, heating=pair) for age in range(1, 6)]
    result = compare_service([*rows, _row(6)], "heating", TODAY)
    assert result.ready and result.baseline_cop == 3 and result.method == "direct"
    assert len(result.baseline_days) == 3
    assert result.consumption_type == "estimated" and result.production_type == "measured"


def test_unknown_kwh_nature_is_never_promoted_to_measured():
    pair = replace(HEAT, consumption_type="unspecified", production_type="unspecified")
    rows = [
        _row(age, heating=pair, consumption_type="unspecified", production_type="unspecified")
        for age in range(1, 6)
    ]
    result = compare_service([*rows, _row(6)], "heating", TODAY)
    assert result.ready and len(result.baseline_days) == 3
    assert result.consumption_type == result.production_type == "unspecified"


@pytest.mark.parametrize(
    "values",
    [
        {"lookback_days": 4},
        {"min_days": 0},
        {"min_days": True},
        {"min_coverage": 101},
        {"outside_tolerance": -1},
        {"flow_tolerance": float("inf")},
        {"coverage_tolerance": float("nan")},
    ],
)
def test_invalid_settings(values):
    with pytest.raises(DataError):
        ComparisonSettings(**values)


def test_invalid_service_or_calendar_date():
    with pytest.raises(DataError):
        compare_service([], "cooling", TODAY)
    with pytest.raises(DataError):
        compare_service([], "dhw", datetime(2026, 3, 31, tzinfo=UTC))
