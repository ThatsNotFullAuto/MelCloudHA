"""Exercise an opted-in local pair through the real HA config entry and state machine."""

import asyncio
import shutil
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import ANY, call, patch

import pytest
from homeassistant import bootstrap, config_entries, loader
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.melcloud_diagnostics import local
from custom_components.melcloud_diagnostics.core import cloud
from custom_components.melcloud_diagnostics.core.energy import parse_day
from custom_components.melcloud_diagnostics.core.health import DiagnosticHealth
from custom_components.melcloud_diagnostics.core.models import Snapshot
from tools.check_upgrade import DATA, DOMAIN, OPTIONS, entry_for

from .conftest import UNIT
from .test_local_adapter import CONFIG, KEY, attrs


@pytest.fixture
async def hass(tmp_path):
    component = Path("custom_components") / DOMAIN
    shutil.copytree(component, tmp_path / component, ignore=shutil.ignore_patterns("__pycache__"))
    instance = HomeAssistant(str(tmp_path))
    instance.config.skip_pip = True
    instance.config.components.add("zeroconf")  # No network discovery.
    loader.async_setup(instance)
    instance.config_entries = config_entries.ConfigEntries(instance, {})
    try:
        assert await bootstrap.async_load_base_functionality(instance)
        yield instance
    finally:
        await instance.async_stop(force=True)


async def test_local_pair_during_repeated_cloud_failures_and_removal(hass, raw_unit):
    def discover(now):
        return {UNIT: Snapshot.parse(raw_unit, now)}

    def energy(unit, day, zone):
        return parse_day(
            {"totalConsumedEnergyForPeriod": 10, "totalProducedEnergyForPeriod": 32}, day, zone
        )

    def publish(direction, value):
        hass.states.async_set(CONFIG[direction], value, attrs(datetime.now(UTC), direction))

    publish("consumed", "6")
    publish("produced", "24")
    options = {**OPTIONS, local.OPTION: {KEY: CONFIG}}
    entry = entry_for(DOMAIN, {**DATA, "unit_ids": [UNIT]}, options, 1)
    with (
        patch("homeassistant.helpers.aiohttp_client.async_get_clientsession"),
        patch.object(cloud, "CloudReader", autospec=True) as reader_factory,
        patch.object(cloud, "SetpointWriter") as writer,
    ):
        reader = reader_factory.return_value
        reader.health = DiagnosticHealth()
        reader.discover.side_effect = discover
        reader.history.return_value = []
        reader.energy_day.side_effect = energy
        reader.water_report.return_value = {}
        await hass.config_entries.async_add(entry)
        assert entry.state is config_entries.ConfigEntryState.LOADED
        async with asyncio.timeout(30):
            await hass.async_block_till_done(wait_background_tasks=True)
        runtime = entry.runtime_data
        registry = er.async_get(hass)
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{UNIT}_selected_cop_total")
        assert entity_id

        def check(cop, source, reason):
            state = hass.states.get(entity_id)
            assert state is not None
            if cop is None:
                assert state.state == STATE_UNKNOWN
            else:
                assert float(state.state) == cop
            assert state.attributes["source"] == source
            assert state.attributes["reason"] == reason
            return state.attributes

        assert check(3.2, "melcloud_home", "cloud_preferred")["conflict"] is True
        archived = runtime.energy_history.archive.days(UNIT)
        reader.reset_mock()
        reader.discover.side_effect = cloud.CloudError("synthetic outage")
        await runtime.async_refresh()
        check(4, "esphome", "fallback_local")
        await runtime.async_refresh()
        assert not runtime.last_update_success

        # HA suppresses coordinator notifications on consecutive errors. Only the
        # selected state events can update the published COP from here on.
        publish("produced", STATE_UNAVAILABLE)
        await hass.async_block_till_done()
        missing = check(None, None, "unavailable")
        assert missing["direction_issues"] == {"produced": "missing"}
        publish("produced", "18")
        await hass.async_block_till_done()
        check(3, "esphome", "fallback_local")
        publish("consumed", "4")
        await hass.async_block_till_done()
        check(4.5, "esphome", "fallback_local")
        assert reader.method_calls == [call.discover(ANY), call.discover(ANY)]
        assert runtime.energy_history.archive.days(UNIT) == archived

        reader.discover.side_effect = discover
        await runtime.async_refresh()
        restored = check(3.2, "melcloud_home", "cloud_preferred")
        assert restored["local"]["consumed"]["kwh"] == 4
        assert restored["local"]["produced"]["kwh"] == 18
        assert runtime.energy_history.archive.days(UNIT) == archived
        # A correction replaces the current local pair, preserving earlier changes of source.
        changes = runtime.meters.history.records(UNIT, "total")
        assert [(row.source, row.cop) for row in changes[-5:]] == [
            ("melcloud_home", 3.2),
            ("esphome", 4),
            (None, None),
            ("esphome", 4.5),
            ("melcloud_home", 3.2),
        ]

        reader.reset_mock()
        result = await hass.config_entries.async_remove(entry.entry_id)
        assert not result["require_restart"]
        await hass.async_block_till_done()
        with patch.object(local, "reading", wraps=local.reading) as read:
            publish("produced", "21")
            hass.states.async_remove(CONFIG["consumed"])
            await hass.async_block_till_done()
            read.assert_not_called()
        assert hass.states.get(entity_id) is None
        assert not runtime._listeners and not entry._background_tasks
        assert not reader.method_calls
        writer.assert_not_called()
