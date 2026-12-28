"""Report isolation across unit changes, throttling, midnight and diagnostic tests."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.cloud import CloudError, CloudReader
from custom_components.melcloud_diagnostics.core.energy import DayEnergy
from custom_components.melcloud_diagnostics.core.models import DataError
from custom_components.melcloud_diagnostics.core.reports import EnergyReports

from .conftest import UNIT
from .test_cloud import session_for

ZONE = ZoneInfo("Europe/Rome")
NOW = datetime(2026, 12, 12, 22, 59, tzinfo=UTC)
SECOND = "22222222-2222-4222-8222-222222222222"


@pytest.mark.parametrize(
    "extra",
    [
        {"UnitId": SECOND},
        {"unitId": "invalid"},
        {"period": "Weekly"},
        {"TotalConsumedEnergyForPeriod": 3},
        {
            "datasets": [
                {"id": "interval_energy_consumed", "data": [{"x": "2026-12-10T01:00", "y": 2}]}
            ]
        },
    ],
)
async def test_report_for_wrong_scope_never_reaches_unit_cache(auth, extra):
    raw = {"totalConsumedEnergyForPeriod": 1, "totalProducedEnergyForPeriod": 3, **extra}
    with pytest.raises(DataError):
        await CloudReader(session_for(raw), auth).energy_day(UNIT, NOW.date(), ZONE)


async def test_midnight_and_repeated_correction_are_scoped_to_unit_and_day():
    amount = 10
    reader = AsyncMock()
    reader.energy_day.side_effect = lambda unit, day, zone: DayEnergy(
        day, amount if unit == UNIT else 5, 33
    )
    reports = EnergyReports(reader, ZONE)
    units = {unit: Mock(capabilities={}) for unit in (UNIT, SECOND)}
    await reports.refresh(units, NOW, lambda: False)
    amount = 11
    for _ in range(2):
        await reports.refresh(units, NOW + timedelta(minutes=2), lambda: False)
    assert reports.get(UNIT, NOW.date()).consumed == 11
    assert reports.get(SECOND, NOW.date()).consumed == 5
    assert len(reports.values) == len(reports.timestamps) == 4
    await reports.refresh({}, NOW, lambda: False)
    assert not any((reports.values, reports.updated, reports.timestamps, reports.status))


async def test_test_session_activating_in_flight_suspends_follow_up():
    reader = AsyncMock()
    reader.energy_day.return_value = DayEnergy(NOW.date(), 1, 4)
    reports = EnergyReports(reader, ZONE)
    await reports.refresh({UNIT: Mock(capabilities={})}, NOW, lambda: reader.energy_day.called)
    reader.energy_day.assert_awaited_once()
    assert not reports.values


@pytest.mark.parametrize("status", [401, 403, 429, 503])
async def test_failed_optional_report_recovers_on_a_later_poll(auth, status, monkeypatch):
    session = session_for({}, status)
    reader = CloudReader(session, auth)
    with pytest.raises(CloudError):
        await reader.energy_day(UNIT, NOW.date(), ZONE)
    session.request.assert_called_once()
    reader._session = session_for({"totalConsumedEnergyForPeriod": 1})
    if status == 429:
        with pytest.raises(CloudError):
            await reader.energy_day(UNIT, NOW.date(), ZONE)
        reader._session.request.assert_not_called()
        monkeypatch.setattr(reader, "_energy_retry", 0)
    assert (await reader.energy_day(UNIT, NOW.date(), ZONE)).consumed == 1
    reader._session.request.assert_called_once()


async def test_invalid_days_have_distinct_reasons_and_no_raw_error():
    from custom_components.melcloud_diagnostics.core.energy import parse_day

    point = {"x": "2026-12-12T08:00:00", "y": 2}
    bad = {"datasets": [{"id": "interval_energy_consumed", "data": [point, point]}]}
    reader = AsyncMock()
    reader.energy_day.side_effect = lambda unit, day, zone: parse_day(
        bad if day == NOW.date() else {"period": "private"}, day, zone
    )
    reports = EnergyReports(reader, ZONE)
    await reports.refresh({UNIT: Mock(capabilities={})}, NOW, lambda: False)
    assert reports.failures == {
        (UNIT, NOW.date()): "ambiguous_hours",
        (UNIT, NOW.date() - timedelta(days=1)): "invalid_report",
    }


async def test_scheduled_refresh_is_suspended_when_due_and_cancelled_on_unload(monkeypatch):
    import asyncio

    from custom_components.melcloud_diagnostics import energy

    clock = Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(energy, "datetime", clock)
    coordinator = Mock(data={UNIT: object()}, last_update_success=True)
    coordinator.test_manager.active = False
    entry, reports = Mock(), AsyncMock()
    tasks = []

    def create(hass, coro, name):
        tasks.append(asyncio.create_task(coro))
        return tasks[-1]

    entry.async_create_background_task.side_effect = create
    energy.start_reports(None, entry, coordinator, reports, 30, "test")
    schedule = coordinator.async_add_listener.call_args.args[0]
    close = entry.async_on_unload.call_args_list[0].args[0]
    await tasks[0]
    clock.now.return_value += timedelta(minutes=31)
    coordinator.test_manager.active = True
    schedule()
    assert len(tasks) == 1
    coordinator.test_manager.active = False
    schedule()
    assert len(tasks) == 2
    close()
    with pytest.raises(asyncio.CancelledError):
        await tasks[1]
    clock.now.return_value += timedelta(minutes=31)
    schedule()
    assert len(tasks) == 2 and reports.refresh.await_count == 1
