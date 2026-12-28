"""Exercise opt-in, removal and switching without access to any device."""

import json
import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from custom_components.melcloud_diagnostics.archive import ArchivedDay
from custom_components.melcloud_diagnostics.config_flow import DiagnosticOptionsFlow
from custom_components.melcloud_diagnostics.core.energy import day_window
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.local import OPTION, LocalMeters, SelectedCOP, reading

from .conftest import UNIT

CONFIG = {
    "consumed": "sensor.synthetic_input",
    "produced": "sensor.synthetic_output",
    "prefer_local": False,
    "cloud_scope": "included",
}
KEY = f"{UNIT}_total"
OTHER = "22222222-2222-4222-8222-222222222222"


def attrs(now, direction):
    start, end = day_window(now.date() - timedelta(days=1), UTC)
    return {
        "unit_of_measurement": "kWh",
        "source": "esphome",
        "source_instance": "private",
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "origin_at": end.isoformat(),
        "direction": direction,
        "service": "total",
        "point": "unit",
        "auxiliaries": True,
        "energy_kind": "measured",
        "reset": False,
        "interval_type": "increment",
    }


@pytest.fixture
async def setup(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    now = datetime.now(UTC)
    for k, v in (("consumed", "6"), ("produced", "24")):
        hass.states.async_set(CONFIG[k], v, attrs(now, k))
    runtime = MagicMock(
        hass=hass, data={UNIT: MagicMock(), OTHER: MagicMock()}, last_update_success=True
    )
    runtime.energy = EnergyReports(None, UTC)
    history = runtime.energy_history
    history.zone = UTC
    history.archive.error = None
    history.paused.return_value = False
    history.ignored = set()
    history.archive.days.return_value = (ArchivedDay(now.date() - timedelta(days=1), 10, 32, now),)
    runtime.meters = LocalMeters(runtime, {OPTION: {KEY: CONFIG}})
    return runtime


@pytest.fixture
async def observing(setup):
    """Keep the real coordinator's repeated-error suppression and HA state events."""
    poll = AsyncMock(side_effect=UpdateFailed("synthetic outage"))
    runtime = DataUpdateCoordinator(
        setup.hass,
        logging.getLogger(__name__),
        name="synthetic",
        config_entry=None,
        update_method=poll,
    )
    runtime.data = setup.data
    runtime.energy, runtime.energy_history = setup.energy, setup.energy_history
    runtime.meters = LocalMeters(runtime, {OPTION: {KEY: CONFIG}})
    sensor = SelectedCOP(runtime, UNIT, "total")
    sensor.hass = setup.hass
    sensor.entity_id = "sensor.synthetic_choice"
    writes = []
    with patch.object(
        sensor, "async_write_ha_state", side_effect=lambda: writes.append(sensor.native_value)
    ):
        await sensor.async_added_to_hass()
        try:
            yield runtime, sensor, writes
        finally:
            sensor.add_to_platform_abort()
            await runtime.async_shutdown()


async def test_local_changes_survive_consecutive_cloud_errors(observing):
    runtime, sensor, writes = observing
    hass = runtime.hass
    assert sensor.native_value == 3.2
    await runtime.async_refresh()
    assert writes == [4]
    hass.states.async_set(CONFIG["produced"], "unavailable")
    await hass.async_block_till_done()
    await runtime.async_refresh()
    assert writes[-1] is None
    hass.states.async_set(CONFIG["produced"], "18", attrs(datetime.now(UTC), "produced"))
    await hass.async_block_till_done()
    assert writes[-1] == 3 and sensor.extra_state_attributes["source"] == "esphome"
    assert runtime.update_method.await_count == 2
    count = len(writes)
    hass.states.async_set("sensor.unrelated", "42")
    await hass.async_block_till_done()
    assert len(writes) == count
    runtime.energy_history.paused.return_value = True
    hass.states.async_remove(CONFIG["consumed"])
    await hass.async_block_till_done()
    assert len(writes) == count
    runtime.energy_history.paused.return_value = False
    runtime.async_update_listeners()
    assert writes[-1] is None
    sensor.add_to_platform_abort()
    count = len(writes)
    hass.states.async_set(CONFIG["consumed"], "6", attrs(datetime.now(UTC), "consumed"))
    await hass.async_block_till_done()
    assert len(writes) == count
    assert runtime.update_method.await_count == 2


async def test_local_revocation_during_cloud_batch_uses_only_confirmed_day(observing):
    runtime, sensor, writes = observing
    runtime.meters.mappings[UNIT, "total"] = {**CONFIG, "prefer_local": True}
    runtime.async_update_listeners()
    assert writes[-1] == 4
    runtime.energy.updating_history = True
    now = datetime.now(UTC)
    runtime.energy_history.archive.days.return_value = (
        ArchivedDay(now.date() - timedelta(days=1), 10, 28, now),
    )
    runtime.hass.states.async_set(CONFIG["produced"], "unavailable")
    await runtime.hass.async_block_till_done()
    assert writes[-1] == 3.2 and sensor.extra_state_attributes["reason"] == "fallback_cloud"
    runtime.energy.updating_history = False
    runtime.async_update_listeners()
    assert writes[-1] == 2.8
    runtime.update_method.assert_not_called()


async def test_rollover_during_cloud_outage_is_local_and_unsubscribes(setup):
    runtime = setup
    runtime.last_update_success = False
    sensor = SelectedCOP(runtime, UNIT, "total")
    sensor.hass = runtime.hass
    now = datetime.now(UTC)
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    with (
        patch("custom_components.melcloud_diagnostics.local.async_track_time_change") as timer,
        patch.object(sensor, "async_write_ha_state") as write,
    ):
        await sensor.async_added_to_hass()
        assert sensor.native_value == 4
        assert timer.call_args.kwargs == {"hour": 0, "minute": 0, "second": 0}
        with patch("custom_components.melcloud_diagnostics.local.datetime") as clock:
            clock.now.return_value = tomorrow
            timer.call_args.args[1](tomorrow)
            write.assert_called_once()
            assert sensor.native_value is None
            assert sensor.extra_state_attributes["day"] == now.date().isoformat()
            assert sensor.extra_state_attributes["local_reason"] == "wrong_period"
        sensor.add_to_platform_abort()
        timer.return_value.assert_called_once()
        runtime.async_update_listeners.assert_not_called()


@pytest.mark.parametrize("failure", ["snapshot", "batch", "report", "timezone", "storage"])
async def test_provenance_after_outage_and_return(setup, failure):
    runtime = setup
    meters = runtime.meters
    sensor = SelectedCOP(runtime, UNIT, "total")
    meters.refresh()
    assert sensor.native_value == 3.2 and sensor.extra_state_attributes["conflict"]
    assert "private" not in json.dumps(sensor.extra_state_attributes)
    assert UNIT not in json.dumps(sensor.extra_state_attributes)
    if failure in ("snapshot", "batch"):
        runtime.last_update_success = False
        runtime.energy.updating_history = failure == "batch"
    if failure == "report":
        runtime.energy.failures[UNIT, datetime.now(UTC).date() - timedelta(days=1)] = "unavailable"
    if failure == "timezone":
        runtime.energy.status[UNIT] = "timezone_mismatch"
    if failure == "storage":
        runtime.energy_history.archive.error = "invalid"
    meters.refresh()
    assert sensor.available and sensor.native_value == 4
    assert sensor.extra_state_attributes["reason"] == "fallback_local"
    assert sensor.extra_state_attributes["conflict"] is None
    runtime.energy_history.archive.error = None
    runtime.last_update_success = True
    runtime.energy = EnergyReports(None, UTC)
    meters.refresh()
    assert [r.source for r in meters.history.records(UNIT, "total")] == [
        "melcloud_home",
        "esphome",
        "melcloud_home",
    ]
    assert not meters.history.records(OTHER, "total")
    runtime.energy_history.paused.return_value = True
    meters.refresh()
    assert sensor.native_value is None
    assert sensor.extra_state_attributes["reason"] == "paused"


async def test_local_preference_requires_both_directions(setup):
    runtime = setup
    runtime.meters = LocalMeters(runtime, {OPTION: {KEY: {**CONFIG, "prefer_local": True}}})
    sensor = SelectedCOP(runtime, UNIT, "total")
    runtime.meters.refresh()
    assert sensor.native_value == 4
    runtime.hass.states.async_set(CONFIG["produced"], "unavailable")
    runtime.meters.refresh()
    assert sensor.native_value == 3.2
    assert sensor.extra_state_attributes["reason"] == "fallback_cloud"
    assert sensor.extra_state_attributes["direction_issues"] == {"produced": "missing"}
    runtime.hass.states.async_remove(CONFIG["consumed"])
    runtime.last_update_success = False
    runtime.meters.refresh()
    assert sensor.native_value is None and sensor.extra_state_attributes["reason"] == "unavailable"


@pytest.mark.parametrize(
    "invalid",
    [
        {"unit_id": OTHER},
        {"source": "melcloud_home"},
        {"source": None},
        {"direction": "produced"},
        {"service": "dhw"},
        {"origin_at": None},
        {"source_instance": ""},
        {"state_class": "total_increasing"},
    ],
)
def test_never_relabel_an_incompatible_sensor(invalid):
    state = State(CONFIG["consumed"], "6", {**attrs(datetime.now(UTC), "consumed"), **invalid})
    assert reading(state, UNIT, "total", "consumed") is None


@pytest.mark.parametrize("direction", ["consumed", "produced"])
async def test_inputs_already_assigned_on_another_entry_are_reserved(setup, direction):
    entry = setup.config_entry
    entry.entry_id = "first"
    entry.data = {"unit_ids": [UNIT]}
    entry.options = {}
    entry.runtime_data = setup
    other = MagicMock(entry_id="second")
    other.options = {OPTION: {f"{OTHER}_total": {**CONFIG, direction: "sensor.other"}}}
    registry = MagicMock()
    registry.async_get_known_entry.return_value = entry
    registry.async_entries.return_value = [entry, other]
    with patch.object(setup.hass, "config_entries", registry):
        assert not LocalMeters(setup, {OPTION: {KEY: CONFIG}}).mappings
        flow = DiagnosticOptionsFlow()
        flow.hass = setup.hass
        flow.handler, flow.flow_id = "first", "flow"
        await flow.async_step_local_target({"unit_id": UNIT, "service": "total"})
        conflict = await flow.async_step_local_inputs({**CONFIG, "enabled": True})
        assert conflict["errors"]["base"] == "local_reuse"
        assert not entry.options


async def test_configured_unit_can_appear_after_setup(setup):
    setup.config_entry.data = {"unit_ids": [UNIT, OTHER]}
    absent = setup.data.pop(UNIT)
    meters = LocalMeters(setup, {OPTION: {KEY: CONFIG}})
    meters.refresh()
    assert not meters.history.records(UNIT, "total")
    setup.data[UNIT] = absent
    meters.refresh()
    assert meters.history.records(UNIT, "total")[-1].local.electric.kwh == 6


async def test_options_no_implicit_source_or_reuse_and_reversible(setup):
    runtime = setup
    assert not LocalMeters(runtime, {}).mappings
    assert not LocalMeters(runtime, {OPTION: {KEY: CONFIG, f"{OTHER}_total": CONFIG}}).mappings
    entry = runtime.config_entry
    entry.runtime_data = runtime
    entry.options = {"allow_control": True}
    flow = DiagnosticOptionsFlow()
    flow.hass = MagicMock()
    flow.hass.config_entries.async_get_known_entry.return_value = entry
    flow.handler, flow.flow_id = "entry", "flow"
    form = await flow.async_step_local_target({"unit_id": UNIT, "service": "total"})
    assert form["step_id"] == "local_inputs" and not form["data_schema"]({})["enabled"]
    result = await flow.async_step_local_inputs({**CONFIG, "enabled": True})
    entry.options = result["data"]
    assert entry.options[OPTION] == {KEY: CONFIG}
    await flow.async_step_local_target({"unit_id": OTHER, "service": "total"})
    conflict = await flow.async_step_local_inputs({**CONFIG, "enabled": True})
    assert conflict["errors"]["base"] == "local_reuse"
    await flow.async_step_local_target({"unit_id": UNIT, "service": "total"})
    disabled = await flow.async_step_local_inputs({"enabled": False})
    assert disabled["data"] == {"allow_control": True}
