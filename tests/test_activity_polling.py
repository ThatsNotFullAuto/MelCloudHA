"""Ordinary status samples must not retroactively label an unobserved hour."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from custom_components.melcloud_diagnostics.core.energy import parse_day
from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.core.water import WaterReports

from .conftest import UNIT

START = datetime(2026, 12, 8, 8, tzinfo=UTC)
DAY = START.date()
ZONE = ZoneInfo("Europe/Rome")


def chart():
    return parse_day(
        {
            "datasets": [
                {"id": "interval_energy_" + kind, "data": [{"x": START.isoformat(), "y": y}]}
                for kind, y in (("consumed", 1.5), ("produced", 6))
            ]
        },
        DAY,
        ZONE,
    )


def test_attribution_needs_a_full_hour_and_a_closed_chart_bucket(raw_unit):
    cache = EnergyReports(None, ZONE)
    cache.values[UNIT, DAY] = chart()
    cache.timestamps[UNIT, DAY] = START + timedelta(minutes=45)
    for minute in range(61):
        instant = START + timedelta(minutes=minute)
        snapshot = Snapshot.parse(raw_unit, instant)
        cache.observe({UNIT: snapshot}, instant)
        cache.observe({UNIT: snapshot}, instant)
    assert cache.balance(UNIT, DAY).heating.cop is None
    cache.timestamps[UNIT, DAY] = instant
    total = cache.balance(UNIT, DAY)
    assert len(cache.activities[UNIT]) == 1
    assert total.heating.cop == 4 and total.coverage == 100
    assert total.dhw.cop is None and total.residual_consumed == 0


def test_restart_or_failed_poll_never_infills_activity(raw_unit):
    cache = EnergyReports(None, ZONE)
    cache.values[UNIT, DAY] = chart()
    for minute in range(61):
        instant = START + timedelta(minutes=minute)
        if minute == 15:
            cache.observe({}, instant - timedelta(seconds=1))
        cache.observe({UNIT: Snapshot.parse(raw_unit, instant)}, instant)
    cache.timestamps[UNIT, DAY] = instant
    total = cache.balance(UNIT, DAY)
    assert total.heating.cop is None and total.residual_consumed == 1.5
    assert total.timeline[-1].seconds == 3540 and total.timeline[-1].mode == "unknown"


async def test_conflicting_declared_timezone_is_not_silently_interpreted_as_ha(raw_unit):
    unit = Snapshot.parse({**raw_unit, "timeZone": "America/New_York"}, START)
    reader = AsyncMock()
    cache = EnergyReports(reader, ZONE)
    water = WaterReports(reader, ZONE)
    await cache.refresh({UNIT: unit}, START, lambda: False)
    await water.refresh({UNIT: unit}, START, lambda: False)
    reader.energy_day.assert_not_called()
    reader.water_report.assert_not_called()
    assert cache.status[UNIT] == "timezone_mismatch" and UNIT in water.failed


def test_unattributed_hours_cannot_hide_consumption_in_excess_of_total():
    from dataclasses import replace

    from custom_components.melcloud_diagnostics.core.balance import Activity, daily_balance

    report = chart()
    later = START + timedelta(hours=1)
    report = replace(
        report, method="totals", hours=(*report.hours, replace(report.hours[0], start=later))
    )
    balance = daily_balance(UNIT, report, ZONE, [Activity(UNIT, START, later, "heating")])
    assert balance.reason == "exceeds_totals" and balance.coverage is None
    assert balance.heating.cop is None and balance.residual_consumed == 1.5


def test_contradictory_power_or_standby_does_not_count_as_heating(raw_unit):
    for field, value in (("Power", "False"), ("InStandbyMode", "True")):
        cache = EnergyReports(None, ZONE)
        for i in range(2):
            stamp = START + timedelta(minutes=i)
            unit = Snapshot.parse(raw_unit, stamp)
            unit.settings[field] = value
            cache.observe({UNIT: unit}, stamp)
        assert not cache.activities[UNIT]
