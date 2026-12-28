"""Report isolation across unit changes, throttling, midnight and diagnostic tests."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.cloud import CloudError, CloudReader
from custom_components.melcloud_diagnostics.core.energy import DayEnergy
from custom_components.melcloud_diagnostics.core.reports import EnergyReports

from .conftest import UNIT
from .test_cloud import session_for

ZONE = ZoneInfo("Europe/Rome")
NOW = datetime(2026, 12, 12, 22, 59, tzinfo=UTC)
SECOND = "22222222-2222-4222-8222-222222222222"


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
