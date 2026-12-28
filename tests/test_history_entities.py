"""Exercise the local archive through the same options and entity paths as HA."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.melcloud_diagnostics.config_flow import DiagnosticOptionsFlow
from custom_components.melcloud_diagnostics.core.energy import DayEnergy
from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.core.water import WaterReports
from custom_components.melcloud_diagnostics.history import HISTORY_SENSORS, History, HistorySensor

from .conftest import UNIT


@pytest.fixture
async def setup(tmp_path, raw_unit):
    hass = HomeAssistant(str(tmp_path))
    assert hass.config.time_zone == "UTC"
    now = datetime.now(UTC)
    snapshot = Snapshot.parse(raw_unit, now)
    runtime = MagicMock(hass=hass, data={UNIT: snapshot}, last_update_success=True)
    runtime.test_manager.active = False
    runtime.energy = EnergyReports(None, UTC)
    runtime.water = WaterReports(None, UTC)
    entry = runtime.config_entry
    entry.entry_id = "synthetic"
    entry.runtime_data = runtime
    entry.options = {"allow_control": True, "energy_rates": "2020-01-01 0,25 EUR"}
    entry.async_create_background_task.side_effect = lambda _, task, name: asyncio.create_task(task)
    history = runtime.energy_history = History(hass, entry, runtime)
    assert await history.archive.async_load()
    flow = DiagnosticOptionsFlow()
    flow.hass = MagicMock()
    flow.hass.config.time_zone = "UTC"
    flow.hass.config_entries.async_get_known_entry.return_value = entry
    flow.handler, flow.flow_id = "entry", "flow"
    return flow, runtime, now


async def test_archive_survives_cloud_outage_and_reports_last_usable_time(setup):
    flow, runtime, now = setup
    history = runtime.energy_history
    sensors = {d.key: HistorySensor(runtime, UNIT, d) for d in HISTORY_SENSORS}
    assert sensors["energy_archive"].native_value == "empty"
    await history.record(runtime.data[UNIT], DayEnergy(now.date(), 8, 24), now)
    assert sensors["period_month"].native_value == 3
    assert sensors["month_cost"].native_value == 2
    assert sensors["month_cost"].native_unit_of_measurement == "EUR"
    assert sensors["month_coverage"].native_value == 0
    assert sensors["period_month"].extra_state_attributes["quality"] == "partial"
    assert sensors["energy_archive"].native_value == "available"
    runtime.last_update_success = False
    assert sensors["energy_archive"].native_value == "stale"
    assert sensors["period_month"].available
    assert sensors["month_consumed"].native_value == 8
    assert sensors["month_consumed"].extra_state_attributes["last_acquisition"] == now.isoformat()
    assert history.status(UNIT, now + timedelta(days=1))[0] == "stale"
    path = Path(history.archive.store._store.path)
    path.write_text("invalid", encoding="utf-8")
    assert not await history.archive.async_load()
    assert sensors["period_month"].native_value is None
    assert sensors["energy_archive"].native_value == "storage_error"
    assert path.read_text() == "invalid"


@pytest.mark.parametrize(
    "data",
    [
        {"period_start": "2024-01-01"},
        {"period_end": "2099-01-01"},
        {"energy_rates": "2023-02-01 nan EUR"},
        {"energy_rates": "2023-02-01 1 EUR\n2023-02-01 2 EUR"},
    ],
)
async def test_invalid_tariff_or_dates_keep_old_options(setup, data):
    flow, runtime, _ = setup
    result = await flow.async_step_energy_settings(data)
    assert result["errors"] == {"base": "energy_schedule"}
    assert runtime.config_entry.options["allow_control"] is True


async def test_period_options_can_be_set_and_cleared_preserving_permissions(setup):
    flow, runtime, _ = setup
    assert (await flow.async_step_energy_settings())["step_id"] == "energy_settings"
    values = {"period_start": "2024-01-01", "period_end": "2024-01-31"}
    result = await flow.async_step_energy_settings(values)
    assert result["data"] == {**values, "allow_control": True}
    assert (await flow.async_step_energy_settings({}))["data"] == {"allow_control": True}


async def test_manual_recovery_refuses_test_or_unknown_unit_and_cancels_on_unload(setup):
    flow, runtime, _ = setup
    runtime.test_manager.active = True
    args = {"unit_id": UNIT}
    assert (await flow.async_step_energy_recover(args))["reason"] == "energy_busy"
    runtime.test_manager.active = False
    assert (await flow.async_step_energy_recover({"unit_id": "unselected"}))[
        "reason"
    ] == "energy_busy"
    started = asyncio.Event()

    async def blocked(*args):
        started.set()
        await asyncio.Event().wait()

    runtime.reader.energy_day = AsyncMock(side_effect=blocked)
    assert (await flow.async_step_energy_recover(args))["reason"] == "energy_started"
    await asyncio.wait_for(started.wait(), 2)
    assert (await flow.async_step_energy_recover(args))["reason"] == "energy_busy"
    history = runtime.energy_history
    history.close()
    with pytest.raises(asyncio.CancelledError):
        await history._task
    runtime.reader.energy_day.assert_awaited_once()
    runtime.async_update_listeners.assert_not_called()
