"""Synthetic daily reports for COP source selection, temporal alignment and DST."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.energy import (
    DayEnergy,
    day_window,
    parse_day,
)
from custom_components.melcloud_diagnostics.core.models import DataError

ROME = ZoneInfo("Europe/Rome")
DAY = date(2026, 1, 21)
SPRING = date(2026, 3, 29)
AUTUMN = date(2026, 10, 25)


def report(consumed=(), produced=(), *, electric=None, thermal=None):
    return {
        "totalConsumedEnergyForPeriod": electric,
        "totalProducedEnergyForPeriod": thermal,
        "datasets": [
            {
                "id": f"interval_energy_{direction}",
                "data": [{"x": stamp, "y": value} for stamp, value in series],
            }
            for direction, series in (("consumed", consumed), ("produced", produced))
        ],
    }


def test_three_argument_constructor_and_zero_production():
    sample = DayEnergy(DAY, 19.08, 31.38)
    assert sample.cop == 31.38 / 19.08
    assert sample.quality == "complete" and sample.reason is None
    d = parse_day(report(electric=1.5, thermal=0), DAY, ROME)
    assert d.method == "totals" and d.cop == 0
    d = parse_day(report(electric=0, thermal=0), DAY, ROME)
    assert d.consumed == d.produced == 0
    assert d.cop is None and d.reason == "zero_consumption"


@pytest.mark.parametrize("reverse", [True, False])
@pytest.mark.parametrize("marker", [None, "invalid", -1, True])
def test_each_series_needs_local_evidence_when_points_belong_to_another_day(reverse, marker):
    wrong = [("2026-01-20T23:00", 10), ("2026-01-21T00:00", marker)]
    local = [("2026-01-21T09:00", 32)]
    consumed, produced = (local, wrong) if reverse else (wrong, local)
    data = report(consumed, produced, electric=10, thermal=32)
    with pytest.raises(DataError, match="Unexpected daily chart"):
        parse_day(data, DAY, ROME)


def test_null_midnight_cannot_authorize_totals_for_yesterdays_charts():
    points = [("2026-01-20T23:00", 10), ("2026-01-21T00:00", None)]
    data = report(points, points, electric=10, thermal=32)
    with pytest.raises(DataError, match="Unexpected daily chart"):
        parse_day(data, DAY, ROME)


def test_boundaries_and_true_zero_in_charts_without_dates():
    points = [("2026-01-20T23:00", 5), ("2026-01-21T00:00", 0), ("2026-01-22T00:00", 3)]
    day = parse_day(report(points, points, electric=0, thermal=0), DAY, ROME)
    assert day.paired_hours == 1 and day.consumed == day.produced == 0
    assert day.reason == "zero_consumption"


@pytest.mark.parametrize(
    ("electric", "thermal", "reason"),
    [(None, 3, "missing_consumption"), (2, None, "missing_production")],
)
def test_missing_direction_is_not_zero(electric, thermal, reason):
    d = parse_day(report(electric=electric, thermal=thermal), DAY, ROME)
    assert (d.consumed, d.produced) == (electric, thermal)
    assert d.cop is None and d.quality == "unavailable" and d.reason == reason


@pytest.mark.parametrize("difference", [0.05, 0.051, 0.05101])
def test_prefer_both_totals_and_record_discrepancy(difference):
    stamp = "2026-01-21T05:00:00"
    data = report([(stamp, 1)], [(stamp, 4)], electric=1 + difference, thermal=4.01)
    d = parse_day(data, DAY, ROME)
    assert d.method == "totals"
    assert (d.consumed, d.produced, d.cop) == (1 + difference, 4.01, 4.01 / (1 + difference))
    if difference > 0.051:
        assert d.quality == "anomalous" and d.reason == "inconsistent_totals"
    else:
        assert d.quality == "complete" and d.anomalies == ()


def test_positive_hourly_production_contradicts_zero_total():
    stamp = "2026-01-21T05:00:00"
    data = report([(stamp, 1)], [(stamp, 4)], electric=1, thermal=0)
    d = parse_day(data, DAY, ROME)
    assert d.cop is None and d.reason == "inconsistent_totals"


def test_identical_utc_hours_use_hourly_pair_despite_single_total():
    data = report(
        [("2026-01-21T06:00", 0), ("2026-01-21T05:00", 1.23456789)],
        [("2026-01-21T04:00Z", 5), ("2026-01-21T05:00Z", 0)],
        electric=1.23,
    )
    d = parse_day(data, DAY, ROME)
    assert d.method == "hourly" and d.cop == 5 / 1.23456789
    assert d.quality == "partial" and d.reason == "partial_hours"
    assert d.consumed_hours == d.produced_hours == d.paired_hours == 2
    assert d.hours[0].start == datetime(2026, 1, 21, 4, tzinfo=UTC)
    assert d.hours[0].end == d.hours[1].start


def test_single_total_and_other_hourly_series_are_not_a_pair():
    data = report(produced=[("2026-01-21T06:00", 6)], electric=2)
    d = parse_day(data, DAY, ROME)
    assert d.consumed == 2 and d.produced == 6 and d.cop is None
    assert d.method == "unpaired" and d.reason == "mixed_sources"


def test_gaps_preserve_independent_kwh_and_counters_can_rescue_cop():
    data = report(
        [("2026-01-21T05:00", 1), ("2026-01-21T06:00", 0)],
        [("2026-01-21T05:00", 4), ("2026-01-21T06:00", None)],
    )
    d = parse_day(data, DAY, ROME)
    assert d.consumed == 1 and d.produced == 4 and d.cop is None
    assert d.reason == "unaligned_hours"
    assert d.consumed_hours == 2 and d.paired_hours == d.produced_hours == 1
    data.update(totalConsumedEnergyForPeriod=1, totalProducedEnergyForPeriod=4)
    d = parse_day(data, DAY, ROME)
    assert d.cop == 4 and d.method == "totals" and "unaligned_hours" in d.anomalies


@pytest.mark.parametrize(("day", "count"), [(SPRING, 23), (AUTUMN, 25)])
def test_dst_full_day_utc_offsets_and_next_midnight(day, count):
    start, end = day_window(day, ROME)
    assert (end - start) == timedelta(hours=count)
    electric = []
    thermal = []
    for i in range(count):
        stamp = start + timedelta(hours=i)
        electric.append((stamp.isoformat(), 1))
        thermal.append((stamp.astimezone(ROME).isoformat(), 3))
    electric.extend([(end.isoformat(), 90), ((start - timedelta(hours=1)).isoformat(), 80)])
    data = report(electric, thermal)
    data.update({"from": f"{day}T00:00:00", "to": f"{day}T23:59:59"})
    d = parse_day(data, day, ROME)
    assert d.paired_hours == d.expected_hours == d.consumed == count
    assert d.method == "hourly" and d.quality == "complete" and d.cop == 3
    assert d.hours[0].start == start and d.hours[-1].end == end


@pytest.mark.parametrize("day", [SPRING, AUTUMN])
def test_ambiguous_or_nonexistent_local_time_requires_totals(day):
    data = report([(f"{day}T02:00", 1)], [(f"{day}T03:00", 4)])
    d = parse_day(data, day, ROME)
    assert d.cop is None and d.reason == "ambiguous_hours"
    data.update(totalConsumedEnergyForPeriod=1.5, totalProducedEnergyForPeriod=4.5)
    d = parse_day(data, day, ROME)
    assert d.cop == 3 and d.method == "totals"
    assert d.quality == "anomalous" and d.reason == "ambiguous_hours"


@pytest.mark.parametrize("duplicate_series", [True, False])
def test_duplicate_utc_reading_or_series_is_not_summed(duplicate_series):
    stamp = "2026-01-21T06:00"
    data = report([(stamp, 2)], [(stamp, 6)])
    if duplicate_series:
        data["datasets"].append(data["datasets"][0])
    else:
        data["datasets"][0]["data"].append({"x": "2026-01-21T05:00Z", "y": 2})
    d = parse_day(data, DAY, ROME)
    assert d.consumed is None and d.produced == 6 and d.cop is None
    assert d.reason == "ambiguous_hours"
    data.update(totalConsumedEnergyForPeriod=2, totalProducedEnergyForPeriod=6)
    d = parse_day(data, DAY, ROME)
    assert d.method == "totals" and d.cop == 3 and d.paired_hours == 0


@pytest.mark.parametrize(
    ("key", "value"),
    [("from", "2026-01-21T01:00"), ("to", "2026-01-21T22:00"), ("to", "bad")],
)
def test_wrong_report_period_is_rejected(key, value):
    with pytest.raises(DataError):
        parse_day({**report(electric=1, thermal=4), key: value}, DAY, ROME)


@pytest.mark.parametrize("bad", [True, -1, "nan", float("inf"), {}, "private"])
def test_invalid_hourly_value_cannot_poison_totals_or_leak_data(bad):
    stamp = "2026-01-21T06:00"
    d = parse_day(report([(stamp, bad)], [(stamp, 4)], electric=1, thermal=4), DAY, ROME)
    assert d.method == "totals" and d.cop == 4
    assert d.quality == "anomalous" and d.reason == "invalid_report"
    assert "private" not in repr(d)
