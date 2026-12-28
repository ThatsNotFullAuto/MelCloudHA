"""Rule sensors, HA notifications and opt-in support summaries."""

import asyncio
import json
from datetime import UTC, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.melcloud_diagnostics.config_flow import DiagnosticOptionsFlow
from custom_components.melcloud_diagnostics.core.energy import DayEnergy
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.energy import start_reports
from custom_components.melcloud_diagnostics.insights import RULE_SENSORS, Insights, RuleSensor

from .conftest import NOW, UNIT
from .test_rules import history, poll


@pytest.fixture
def setup():
    runtime = MagicMock(data={UNIT: poll(NOW)}, last_update_success=True)
    entry = runtime.config_entry
    entry.entry_id = "synthetic"
    entry.options = {"allow_control": True, "energy_rates": "personal"}
    entry.runtime_data = runtime
    local = runtime.energy_history
    local.zone = UTC
    local.ignored = set()
    local.paused.return_value = False
    local.archive.error = None
    local.archive.days.return_value = history()
    runtime.energy = EnergyReports(None, UTC)
    runtime.energy.updated[UNIT] = NOW
    runtime.insights = Insights(runtime, entry.options)
    runtime.insights.update(NOW)
    flow = DiagnosticOptionsFlow()
    flow.hass = runtime.hass
    flow.hass.config_entries.async_get_known_entry.return_value = entry
    flow.handler, flow.flow_id = "entry", "flow"
    return flow, runtime


def test_explanation_and_deduplication_across_pause(setup):
    _, runtime = setup
    service = runtime.insights
    assert not service.enabled and not service.open_ids
    sensor = RuleSensor(runtime, UNIT, RULE_SENSORS[0])
    assert sensor.native_value == "alert"
    assert sensor.extra_state_attributes["evidence"]["baseline_cop"] == 4
    with patch("custom_components.melcloud_diagnostics.insights.persistent_notification") as ui:
        service.enabled = True
        service.update(NOW)
        service.update(NOW)
        ui.async_create.assert_called_once()
        key = ui.async_create.call_args.args[-1]
        assert UNIT not in key
        runtime.energy_history.paused.return_value = True
        service.pause_changed()
        runtime.async_update_listeners.assert_called_once()
        service.update(NOW)
        assert sensor.native_value == "suspended"
        assert sensor.extra_state_attributes["reason"] == "paused"
        ui.async_dismiss.assert_not_called()
        runtime.energy_history.paused.return_value = False
        runtime.energy_history.archive.days.return_value = history([4] * 5)
        service.update(NOW)
        service.update(NOW)
        assert sensor.native_value == "clear"
        ui.async_dismiss.assert_called_once_with(runtime.hass, key)
        runtime.energy_history.archive.days.return_value = history()
        service.update(NOW + timedelta(seconds=10))
        service.close()
        ui.async_create.assert_called_once()
        ui.async_dismiss.assert_called_once()


def test_concurrent_listener_during_history_revision_cannot_open_an_event(setup):
    _, runtime = setup
    service = runtime.insights = Insights(runtime, {"rule_notifications": True})
    runtime.energy.updating_history = True
    with patch("custom_components.melcloud_diagnostics.insights.persistent_notification") as ui:
        service.update(NOW)
        runtime.energy_history.archive.days.return_value = history([4] * 5)
        runtime.energy.updating_history = False
        service.update(NOW)
        assert service.results[UNIT]["cop_heating"].state == "clear"
        assert not ui.mock_calls
        runtime.energy_history.archive.days.return_value = history()
        service.update(NOW + timedelta(seconds=1))
        ui.async_create.assert_called_once()


async def test_pause_between_two_writes_retries_before_evaluation(setup):
    _, runtime = setup
    entry = runtime.config_entry
    history_store = runtime.energy_history
    history_store.paused.side_effect = lambda: runtime.test_manager.active
    runtime.test_manager.active = False
    reader = AsyncMock()
    reader.energy_day.side_effect = lambda unit, day, zone: DayEnergy(day, 10, 40)
    runtime.energy = EnergyReports(reader, UTC)
    service = runtime.insights = Insights(runtime, {"rule_notifications": True})
    tasks = []

    def create(_, coro, name):
        tasks.append(asyncio.create_task(coro))
        return tasks[-1]

    entry.async_create_background_task.side_effect = create

    async def record(snapshot, sample, now):
        if history_store.record.await_count == 1:
            runtime.test_manager.active = True
        elif sample.day < now.date():
            history_store.archive.days.return_value = history([4] * 5)
        service.update(NOW)

    history_store.record = AsyncMock(side_effect=record)
    runtime.async_update_listeners.side_effect = lambda: service.update(NOW)
    with (
        patch("custom_components.melcloud_diagnostics.energy.datetime") as clock,
        patch("custom_components.melcloud_diagnostics.insights.persistent_notification") as ui,
    ):
        clock.now.return_value = NOW
        start_reports(None, entry, runtime, runtime.energy, 30, "test")
        schedule = runtime.async_add_listener.call_args.args[0]
        await tasks[0]
        assert history_store.record.await_count == 1
        schedule()
        assert len(tasks) == 1
        runtime.test_manager.active = False
        service.update(NOW)
        schedule()
        assert len(tasks) == 2
        await tasks[1]
        assert history_store.record.await_count == 3
        assert service.results[UNIT]["cop_heating"].state == "clear"
        assert not ui.mock_calls


def test_gap_sensor_remains_available_during_cloud_failure(setup):
    _, runtime = setup
    sensor = RuleSensor(runtime, UNIT, RULE_SENSORS[-1])
    assert sensor.native_value == "clear"
    runtime.last_update_success = False
    runtime.insights.update(NOW)
    assert sensor.available and sensor.native_value == "alert"
    assert sensor.extra_state_attributes["reason"] == "snapshot_failed"
    assert sensor.extra_state_attributes["last_success"] == NOW.isoformat()
    assert runtime.insights.results[UNIT]["cop_heating"].state == "suspended"
    runtime.journal.assert_not_called()


async def test_settings_validate_and_keep_permissions_private(setup):
    flow, _ = setup
    form = await flow.async_step_rule_settings()
    values = form["data_schema"]({})
    assert not values["rule_notifications"]
    bad = await flow.async_step_rule_settings({**values, "cop_drop_pct": 101})
    assert bad["errors"]["base"] == "rule_settings"
    result = await flow.async_step_rule_settings(
        {**values, "short_count": 5, "rule_notifications": True}
    )
    assert result["data"]["allow_control"] and result["data"]["rule_notifications"]
    assert result["data"]["short_count"] == 5
    assert result["data"]["energy_rates"] == "personal"


async def test_summary_requires_explicit_selection_and_does_not_replace_test_export(setup):
    flow, runtime = setup
    args = {"unit_id": UNIT, "selected": ["cop_heating"]}
    for bad in (args, {**args, "authorized": "yes"}, {**args, "authorized": True, "selected": []}):
        result = await flow.async_step_rule_export(bad)
        assert result["errors"]["base"] == "rule_export"
    result = await flow.async_step_rule_export({**args, "authorized": True})
    text = result["description_placeholders"]["summary"]
    assert set(json.loads(text)["rules"]) == {"cop_heating"}
    assert all(v not in text for v in (UNIT, "Private name", "personal", "2026", "P1"))
    assert not runtime.test_manager.mock_calls
    assert (await flow.async_step_rule_summary({}))["reason"] == "rule_summary_closed"
