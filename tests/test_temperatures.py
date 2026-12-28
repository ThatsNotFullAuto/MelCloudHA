"""Independent chart timestamps, water sample timing, allowlisted annotations."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.balance import Activity
from custom_components.melcloud_diagnostics.core.energy import parse_day
from custom_components.melcloud_diagnostics.core.models import DataError
from custom_components.melcloud_diagnostics.core.water import (
    WATER_FIELDS,
    WaterReports,
    delta_t,
    parse_water,
)

from .conftest import UNIT

NOW = datetime(2026, 1, 21, 2, 1, tzinfo=UTC)
ROME = ZoneInfo("Europe/Rome")
DAY = NOW.date()
T = int(NOW.timestamp()) - 60
OTHER = "22222222-2222-4222-8222-222222222222"
PREFIX = "REPORT.COMFORT_GRAPH.OVERLAY_KEY."


def test_independent_outside_series_and_known_fields_only():
    data = {
        "totalConsumedEnergyForPeriod": 1,
        "totalProducedEnergyForPeriod": 4,
        "private": "private",
        "datasets": [
            {"id": "interval_energy_consumed", "data": [{"x": "2026-01-21T02:00", "y": 1}]},
            {"id": "interval_energy_produced", "data": [{"x": "2026-01-21T02:00", "y": 4}]},
            {"id": "private", "data": [{"x": "private", "y": "private"}]},
            {
                "id": "outside_temperature",
                "data": [
                    {"x": "2026-01-21T03:00", "y": "0"},
                    {"x": "2026-01-21T02:30", "y": -3.2},
                    {"x": "2026-01-22T00:00", "y": 50},
                ],
            },
        ],
    }
    day = parse_day(data, DAY, ROME)
    assert day.outside == ((T - 1800, -3.2), (T, 0))
    assert day.paired_hours == 1 and day.cop == 4 and day.quality == "complete"
    assert day.inventory == {
        "service_fields": "unverified",
        "interval_energy_consumed": "available",
        "interval_energy_consumed_points": 1,
        "interval_energy_produced": "available",
        "interval_energy_produced_points": 1,
        "paired_hours": 1,
        "outside_temperature": "available",
        "outside_temperature_points": 2,
        "total_consumed": "available",
        "total_produced": "available",
    }
    assert "private" not in repr(day)


def test_partial_inventory_and_outside_without_energy():
    data = {
        "totalConsumedEnergyForPeriod": None,
        "totalProducedEnergyForPeriod": True,
        "datasets": [
            {"id": "interval_energy_consumed", "data": []},
            {"id": "outside_temperature", "data": [{"x": "2026-01-21T02:00Z", "y": 1}]},
        ],
    }
    day = parse_day(data, DAY, ROME)
    assert day.cop is day.consumed is day.produced is None
    assert day.inventory["interval_energy_consumed"] == "empty"
    assert day.inventory["interval_energy_produced"] == "absent"
    assert day.inventory["total_consumed"] == "empty"
    assert day.inventory["total_produced"] == "invalid"
    assert day.outside == ((T, 1),)


def test_bad_outside_point_and_conflicting_duplicates_are_isolated():
    data = {
        "totalConsumedEnergyForPeriod": 1,
        "totalProducedEnergyForPeriod": 4,
        "datasets": [
            {
                "id": "outside_temperature",
                "data": [
                    {"x": "2026-01-21T03:00", "y": True},
                    {"x": "2026-01-21T02:30", "y": -3.2},
                    {"x": "2026-01-21T02:30", "y": 8},
                    {"x": "2026-01-21T01:00", "y": "nan"},
                    {"x": "2026-01-21T02:00", "y": -2},
                    {"x": "private", "y": -2},
                ],
            }
        ],
    }
    day = parse_day(data, DAY, ROME)
    assert day.outside == ((T - 3600, -2),)
    assert day.inventory["outside_temperature"] == "invalid"
    assert day.inventory["outside_temperature_points"] == 1
    assert day.quality == "complete" and "private" not in repr(day)
    data["datasets"].append(data["datasets"][0])
    day = parse_day(data, DAY, ROME)
    assert day.outside == () and day.inventory["outside_temperature"] == "invalid"


@pytest.mark.parametrize(
    ("flow", "return_", "expected"),
    [
        ((T, 30), (T - 14 * 60, 25), None),
        ((T, 30), (T - 300, 25), 5),
        ((T, 30), (T - 301, 25), None),
        ((T, 20), (T + 30, 25), -5),
        ((T, 30), (T, 30), 0),
        ((T, 20), (T + 61, 25), None),
        ((T - 5400, 30), (T - 5400, 25), None),
        (None, (T, 25), None),
        ((T, 30), None, None),
    ],
)
def test_delta_t_uses_recent_comparable_samples_only(flow, return_, expected):
    assert delta_t(flow, return_, NOW) == expected


def band(label, start="01:00", end="02:00"):
    return {"xMin": f"2026-01-21T{start}", "xMax": f"2026-01-21T{end}", "label": label}


def test_only_explicit_activity_labels_and_exclude_gaps():
    data = {
        "datasets": [],
        "annotations": [
            band(PREFIX + "HEATING"),
            band(PREFIX + "HEATING"),
            band(None, "01:15", "01:30"),
            band("HEATING"),
            band(PREFIX + "PRIVATE"),
            band(PREFIX + "HOT_WATER", "02:00", "04:00"),
            band(PREFIX + "HEATING", "04:00", "05:00"),
            {"xMin": "private"},
        ],
    }
    assert parse_water(data, NOW, ROME) == {}
    result = parse_water(data, NOW, ROME, identifier=UNIT)
    start = NOW.replace(hour=0, minute=0)
    assert result["activities"] == (
        Activity(UNIT, start, start + timedelta(minutes=15), "heating"),
        Activity(UNIT, start + timedelta(minutes=30), start + timedelta(hours=1), "heating"),
        Activity(UNIT, start + timedelta(hours=1), NOW, "dhw"),
    )
    assert "private" not in repr(result).lower()
    with pytest.raises(DataError):
        parse_water({**data, "unitId": OTHER}, NOW, ROME, UNIT)


@pytest.mark.parametrize(
    ("label", "mode"),
    [("COOLING", "cooling"), ("FREEZE_STAT", "freeze"), ("LEGIONELLA", "legionella")],
)
def test_special_activities_remain_distinct(label, mode):
    raw = {"datasets": [], "annotations": [band(PREFIX + label)]}
    result = parse_water(raw, NOW, ROME, identifier=UNIT)
    assert result["activities"][0].mode == mode


async def test_cache_delta_t_and_overlapping_windows_by_unit():
    flow, return_ = WATER_FIELDS
    activity = Activity(UNIT, NOW - timedelta(hours=1), NOW, "heating")
    first = {flow: [(T, 30)], return_: [(T - 60, 25)], "activities": (activity,)}
    second = {flow: [(T, 32)], return_: [(T - 60, 25)]}
    reader = AsyncMock()
    reader.water_report.side_effect = [first, second, first, RuntimeError("private"), {}]
    cache = WaterReports(reader, ROME)
    await cache.refresh({UNIT: True, OTHER: True}, NOW, lambda: False)
    assert cache.delta_t(UNIT, NOW) == 5 and cache.delta_t(OTHER, NOW) == 7
    assert OTHER not in cache.activities
    await cache.refresh({UNIT: True}, NOW, lambda: False)
    assert cache.activities[UNIT] == (activity,)
    await cache.refresh({UNIT: True}, NOW, lambda: False)
    assert cache.delta_t(UNIT, NOW) is None
    await cache.refresh({UNIT: True}, NOW + timedelta(days=2), lambda: False)
    assert cache.delta_t(UNIT, NOW + timedelta(days=2)) is None
    assert not cache.activities.get(UNIT)


@pytest.mark.parametrize(
    "extra", [{"UnitId": OTHER}, {"unitId": UNIT, "UnitId": OTHER}, {"Period": "Daily"}]
)
def test_water_rejects_mismatched_metadata(extra):
    with pytest.raises(DataError):
        parse_water(
            {"datasets": [], "annotations": [band(PREFIX + "HEATING")], **extra}, NOW, ROME, UNIT
        )


async def test_later_explicit_gap_supersedes_cached_annotation():
    raw = {"datasets": [], "annotations": [band(PREFIX + "HEATING")]}
    reader = AsyncMock()
    before = parse_water(raw, NOW, ROME, UNIT)
    raw["annotations"].append(band(None, "01:15", "01:35"))
    reader.water_report.side_effect = [before, parse_water(raw, NOW, ROME, UNIT)]
    cache = WaterReports(reader, ROME)
    for seconds in (3600, 2400):
        await cache.refresh({UNIT: True}, NOW, lambda: False)
        assert sum((a.end - a.start).total_seconds() for a in cache.activities[UNIT]) == seconds


@pytest.mark.parametrize("values", [(35, 43), (43, 35), (43, 35, 43)])
def test_contradictory_temperature_duplicates_are_never_order_dependent(values):
    points = [{"x": "2026-01-21T01:42", "y": n} for n in values]
    raw = {"to": NOW.isoformat(), "datasets": [{"id": WATER_FIELDS[0], "data": points}]}
    assert not parse_water(raw, NOW, ROME)[WATER_FIELDS[0]]


async def test_conflict_revokes_warm_cache_and_subsequent_correction_restores_it():
    def report(values):
        rows = [
            {
                "id": field,
                "data": [
                    {"x": datetime.fromtimestamp(T - 12, UTC).isoformat(), "y": n} for n in numbers
                ],
            }
            for field, numbers in zip(WATER_FIELDS, (values, [31]), strict=True)
        ]
        return parse_water({"to": NOW.isoformat(), "datasets": rows}, NOW, ROME, UNIT)

    reader = AsyncMock()
    reader.water_report.side_effect = [report([43]), report([43, 35]), report([35])]
    cache = WaterReports(reader, ROME)
    for expected in [12, None, 4]:
        await cache.refresh({UNIT: True}, NOW, lambda: False)
        assert cache.delta_t(UNIT, NOW) == expected
        assert cache.invalid_flow[UNIT] == ({T - 12} if expected is None else set())
