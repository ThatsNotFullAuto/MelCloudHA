"""Synthetic attribution tests. No network activity or control of a heat pump."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.balance import (
    Activity,
    DirectEnergy,
    daily_balance,
    merge_activities,
    observed_interval,
)
from custom_components.melcloud_diagnostics.core.energy import DayEnergy, EnergyHour, day_window
from custom_components.melcloud_diagnostics.core.models import DataError, Snapshot

from .conftest import UNIT

OTHER = "22222222-2222-4222-8222-222222222222"
DAY = date(2026, 1, 21)
START = datetime(2026, 1, 21, tzinfo=UTC)
END = START + timedelta(days=1)
ROME = ZoneInfo("Europe/Rome")


def at(minutes):
    return START + timedelta(minutes=minutes)


def activity(mode, first, last, unit=UNIT, source="annotation"):
    return Activity(unit, at(first), at(last), mode, source)


def sample():
    return DayEnergy(
        DAY,
        10,
        32,
        hours=(EnergyHour(at(0), 6, 24), EnergyHour(at(60), 2, 5), EnergyHour(at(120), 2, 3)),
    )


def test_service_cop_and_energy_balance():
    rows = (
        activity("heating", 0, 60),
        activity("dhw", 60, 135),
        activity("heating", 135, 180),
        activity("cooling", 0, 180, OTHER),
    )
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert sample().cop == 3.2 and b.heating.cop == 4 and b.dhw.cop == 2.5
    assert (b.heating.consumed, b.heating.produced, b.heating.method) == (6, 24, "estimated")
    assert b.dhw.hours == 1 and b.coverage == 80
    assert b.residual_consumed == 2 and b.residual_produced == 3
    assert [h.mode for h in b.timeline[:4]] == ["heating", "dhw", "mixed", "unknown"]
    assert b.timeline[2].consumed == 2 and b.timeline[2].produced == 3
    assert b.timeline[3].consumed is None
    other = daily_balance(OTHER, sample(), UTC, rows)
    assert other.heating.cop is None and other.timeline[0].mode == "cooling"


def test_ratio_of_sums_standby_and_residual():
    rows = (activity("heating", 0, 90), activity("standby", 90, 180))
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert b.heating.cop == 29 / 8 and b.heating.hours == 2
    assert b.heating.standby_included and b.timeline[1].standby_included
    assert b.timeline[2].mode == "standby" and b.dhw.cop is None
    assert b.coverage == 80 and b.residual_produced == 3


def test_crossing_an_hour_is_not_mixed_by_itself():
    rows = [activity("dhw", 17 * 60 + 29, 18 * 60 + 13)]
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert b.timeline[17].mode == b.timeline[18].mode == "unknown"
    rows += [activity("heating", 17 * 60, 17 * 60 + 29), activity("heating", 18 * 60 + 13, 19 * 60)]
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert b.timeline[17].mode == b.timeline[18].mode == "mixed"


def test_observed_transitions_leave_mixed_hours_even_with_poll_gaps(raw_unit):
    polls = []
    for minute in range(17 * 60, 19 * 60 + 1):
        mode = "HotWater" if 17 * 60 + 29 <= minute < 18 * 60 + 13 else "Heating"
        polls.append(
            replace(Snapshot.parse(raw_unit, at(minute)), settings={"OperationMode": mode})
        )
    rows = [row for a, b in zip(polls, polls[1:]) if (row := observed_interval(a, b))]
    day = DayEnergy(DAY, 4, 12, hours=(EnergyHour(at(1020), 2, 6), EnergyHour(at(1080), 2, 6)))
    b = daily_balance(UNIT, day, UTC, rows)
    for h in b.timeline[17:19]:
        assert h.mode == "mixed" and h.quality == "partial" and h.seconds == 3540
    assert b.heating.cop is b.dhw.cop is None
    assert b.residual_consumed == 4 and b.residual_produced == 12


def test_union_of_intervals_is_idempotent_and_preserves_a_gap():
    first = activity("heating", -20, 45)
    second = activity("heating", 20, 60)
    observed = activity("heating", 10, 59, source="observed")
    rows = (first, second, observed, first, second, activity("heating", 61, 120))
    merged = merge_activities(rows, START)
    assert len(merged) == 3 and merged[0] == activity("heating", 0, 60)
    assert merge_activities(merged + merged, START) == merged
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert b.timeline[0].seconds == 3600 and b.timeline[0].source == "combined"
    assert b.timeline[1].seconds == 3540 and b.timeline[1].quality == "partial"
    assert b.heating.hours == 1 and b.coverage == 60


def test_conflicting_standby_never_relabels_a_whole_hour():
    rows = (activity("heating", 0, 60), activity("standby", 10, 20, source="observed"))
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert b.timeline[0].mode == "unknown" and b.heating.cop is None
    assert b.residual_consumed == 10 and b.residual_produced == 32


@pytest.mark.parametrize("mode", ["freeze", "legionella", "cooling"])
def test_other_modes_are_visible_in_residual(mode):
    b = daily_balance(UNIT, sample(), UTC, [activity(mode, 0, 180)])
    assert b.timeline[0].mode == mode and b.heating.cop is None and b.dhw.cop is None
    assert b.coverage == 0 and b.residual_consumed == 10 and b.residual_produced == 32


def test_open_hour_and_missing_reading():
    d = replace(sample(), hours=(EnergyHour(at(0), 6, None), *sample().hours[1:]))
    b = daily_balance(UNIT, d, UTC, [activity("dhw", 0, 180)], now=at(90))
    assert len(b.timeline) == 2 and b.dhw.cop is None
    assert b.timeline[1].seconds == 1800 and b.timeline[1].mode == "unknown"
    b = daily_balance(UNIT, d, UTC, [activity("dhw", 0, 180)], now=at(120))
    assert b.dhw.cop == 2.5 and b.residual_consumed == 8 and b.residual_produced == 27


def test_denominators_and_totals_only():
    b = daily_balance(UNIT, DayEnergy(DAY, 3, 12), UTC, [activity("heating", 0, 60)])
    assert b.heating.reason == "totals_only" and b.heating.cop is None
    assert b.residual_consumed == 3 and b.residual_produced == 12 and b.coverage == 0
    for consumed in (0, None):
        b = daily_balance(UNIT, DayEnergy(DAY, consumed, 2), UTC)
        assert b.coverage is None
    d = DayEnergy(DAY, 0, 0, hours=(EnergyHour(at(0), 0, 0),))
    b = daily_balance(UNIT, d, UTC, [activity("heating", 0, 60)])
    assert b.heating.consumed == 0 and b.heating.reason == "zero_consumption"
    assert b.heating.cop is None and b.coverage is None


def test_no_negative_residual_on_reconciliation_failure():
    b = daily_balance(UNIT, replace(sample(), produced=20), UTC, [activity("heating", 0, 180)])
    assert b.reason == "exceeds_totals" and b.heating.cop is None
    assert b.residual_consumed == 10 and b.residual_produced == 20


@pytest.mark.parametrize(("day", "hours"), [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)])
def test_local_calendar_and_non_repeating_utc_slots(day, hours):
    start, end = day_window(day, ROME)
    rows = [Activity(UNIT, start.astimezone(ROME), end.astimezone(ROME), "heating")]
    b = daily_balance(UNIT, DayEnergy(day, 1, 4), ROME, rows)
    assert len(b.timeline) == len({h.start for h in b.timeline}) == hours
    assert b.timeline[0].start == start and b.timeline[-1].end == end
    assert all(h.day == day and h.unit == UNIT and h.mode == "heating" for h in b.timeline)
    assert len(daily_balance(OTHER, DayEnergy(day, 1, 4), UTC, rows).timeline) == 24


def test_actual_mode_only_between_same_unit_consecutive_observations(raw_unit):
    first = Snapshot.parse(raw_unit, START)
    second = replace(first, observed_at=at(1))
    row = observed_interval(first, second)
    assert row == activity("heating", 0, 1, source="observed")
    assert row.quality == "estimated"
    assert daily_balance(UNIT, sample(), UTC, [row]).heating.cop is None
    assert observed_interval(None, first) is None
    for different in (
        replace(second, id=OTHER),
        replace(second, connected=False),
        replace(second, observed_at=at(2)),
        replace(second, observed_at=START),
        replace(second, settings={"OperationMode": "HotWater"}),
    ):
        assert observed_interval(first, different) is None
    for settings in ({"OperationModeZone1": "HeatCurve"}, {"OperationMode": "private"}):
        assert (
            observed_interval(replace(first, settings=settings), replace(second, settings=settings))
            is None
        )
    assert observed_interval(first, replace(second, observed_at=at(1.5))).end == at(1.5)


def test_full_hour_of_polls_and_a_break(raw_unit):
    polls = [Snapshot.parse(raw_unit, at(i)) for i in range(61)]
    rows = [observed_interval(a, b) for a, b in zip(polls, polls[1:])]
    b = daily_balance(UNIT, sample(), UTC, rows)
    assert b.heating.cop == 4 and b.timeline[0].quality == "estimated"
    b = daily_balance(UNIT, sample(), UTC, rows[:30] + rows[31:])
    assert b.heating.cop is None and b.timeline[0].seconds == 3540


def test_reject_invalid_interval():
    with pytest.raises(DataError):
        activity("private", 0, 60)
    with pytest.raises(DataError):
        activity("dhw", 60, 0)
    with pytest.raises(DataError):
        Activity(UNIT, START.replace(tzinfo=None), END, "heating")


DIRECT = DirectEnergy(
    UNIT, "heating", START, END, 6, 24, "melcloud_home", "unit", "estimated", "measured"
)


def test_direct_pairs_reconcile_without_double_counting_activity():
    dhw = replace(DIRECT, service="dhw", consumed=2, produced=5)
    b = daily_balance(UNIT, sample(), UTC, [activity("dhw", 0, 180)], direct=[DIRECT, dhw])
    assert b.heating.consumption_type == "estimated" and b.heating.production_type == "measured"
    assert b.heating.method == b.dhw.method == "direct"
    assert b.heating.cop == 4 and b.dhw.cop == 2.5 and b.coverage == 80
    assert b.residual_consumed == 2 and b.residual_produced == 3
    b = daily_balance(
        UNIT, sample(), UTC, [activity("dhw", 0, 180)], direct=[DIRECT, replace(dhw, unit=OTHER)]
    )
    assert b.heating.cop == 4 and b.dhw.reason == "missing_service_pair"
    assert b.residual_consumed == 4 and b.residual_produced == 8


@pytest.mark.parametrize(
    "invalid",
    [
        {"start": at(1)},
        {"end": at(1500)},
        {"service": "other"},
        {"perimeter": "auxiliary"},
        {"source": "other"},
        {"production_type": "private"},
        {"consumed": True},
        {"consumed": float("inf")},
        {"produced": -1},
        {"consumed": None},
    ],
)
def test_direct_contract_rejects_mismatches(invalid):
    b = daily_balance(UNIT, sample(), UTC, direct=[replace(DIRECT, **invalid)])
    assert b.reason == "invalid_service_pair" and b.heating.cop is None


def test_direct_duplicate_and_overflow():
    b = daily_balance(UNIT, sample(), UTC, direct=[DIRECT, DIRECT])
    assert b.reason == "invalid_service_pair"
    b = daily_balance(UNIT, sample(), UTC, direct=[DIRECT, replace(DIRECT, service="dhw")])
    assert b.reason == "exceeds_totals" and b.dhw.cop is None
