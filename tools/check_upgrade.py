"""Exercise trusted HACS packages on disposable Home Assistant instances with synthetic units."""

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath
from types import MappingProxyType
from unittest.mock import AsyncMock, patch
from zipfile import ZipFile

DOMAIN = "melcloud_diagnostics"
UNITS = ["11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"]
DATA = {"email": "synthetic@example.invalid", "password": "synthetic", "unit_ids": UNITS}
OPTIONS = {"allow_control": False}
CUSTOM_ID = "sensor.ecodan_synthetic_water"


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def install(package, directory):
    component = directory / "custom_components" / DOMAIN
    with ZipFile(package) as archive:
        names = archive.namelist()
        check(
            {"manifest.json", "__init__.py", "const.py"} <= set(names)
            and len({name.casefold() for name in names}) == len(names)
            and all(
                not PureWindowsPath(name).anchor
                and "\\" not in name
                and ".." not in name.split("/")
                and not name.startswith("custom_components/")
                for name in names
            ),
            "Expected a root-level HACS package with distinct, relative file names",
        )
        manifest = json.loads(archive.read("manifest.json"))
        check(manifest["domain"] == DOMAIN, "Wrong integration")
        component.mkdir(parents=True)
        archive.extractall(component)
    return manifest["version"]


def entry_for(domain, data, options, minor_version):
    from homeassistant import config_entries

    return config_entries.ConfigEntry(
        domain=domain,
        title="Synthetic Ecodan",
        data=data,
        options=options,
        source=config_entries.SOURCE_USER,
        unique_id="synthetic",
        version=1,
        minor_version=minor_version,
        discovery_keys=MappingProxyType({}),
        subentries_data=None,
    )


async def setup_official(hass):
    from aiomelcloudhome import ATWUnit, MELCloudHome, MELCloudHomeWebSocket, UserContext
    from homeassistant.config_entries import ConfigEntryState

    units = [
        ATWUnit(id=unit, name=f"Synthetic Ecodan {index}") for index, unit in enumerate(UNITS, 1)
    ]
    context = UserContext(buildings=[{"id": "synthetic", "name": "Test", "airToWaterUnits": units}])
    entry = entry_for(
        "melcloud_home", {"email": DATA["email"], "password": DATA["password"]}, {}, 2
    )
    with (
        patch.object(MELCloudHome, "get_context", return_value=context),
        patch.object(MELCloudHomeWebSocket, "listen", new=AsyncMock(), create=True),
        patch("homeassistant.helpers.aiohttp_client.async_create_clientsession"),
    ):
        await hass.config_entries.async_add(entry)
        await hass.async_block_till_done()
        check(entry.state is ConfigEntryState.LOADED, "Official integration failed to load")
        check(set(entry.runtime_data.coordinator.atw_units) == set(UNITS), "Official unit mismatch")
        return entry


async def exercise(directory, stage, version, official=False):
    from homeassistant import bootstrap, config_entries, loader
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers import entity_registry as er

    from custom_components.melcloud_diagnostics.const import VERSION
    from custom_components.melcloud_diagnostics.core.cloud import CloudReader, SetpointWriter
    from custom_components.melcloud_diagnostics.core.energy import parse_day
    from custom_components.melcloud_diagnostics.core.models import Fault, Snapshot
    from custom_components.melcloud_diagnostics.dashboard import dashboard_for_entry

    check(VERSION == version, "Manifest and component versions disagree")

    async def discover(reader, now):
        return {
            unit: Snapshot.parse(
                {
                    "id": unit,
                    "givenDisplayName": f"Synthetic Ecodan {index}",
                    "isConnected": True,
                    "isInError": False,
                    "settings": [{"name": "TankWaterTemperature", "value": str(40 + index)}],
                },
                now,
            )
            for index, unit in enumerate(UNITS, 1)
        }

    async def history(reader, unit):
        return (
            [Fault(datetime.now(UTC) - timedelta(hours=1), "P1", "Synthetic", None)]
            if unit == UNITS[0] and stage == "base"
            else []
        )

    async def energy(unit, day, zone):
        return parse_day(
            {
                "totalConsumedEnergyForPeriod": 2,
                "totalProducedEnergyForPeriod": 6 if unit == UNITS[0] else 8,
            },
            day,
            zone,
        )

    hass = HomeAssistant(str(directory))
    hass.config.skip_pip = True
    # The integration declares zeroconf, but the exercise has no network discovery.
    hass.config.components.add("zeroconf")
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    check(await bootstrap.async_load_base_functionality(hass), "Cannot load HA registries")
    try:
        with (
            patch("homeassistant.helpers.aiohttp_client.async_get_clientsession"),
            patch.object(CloudReader, "discover", discover),
            patch.object(CloudReader, "history", history),
            patch.object(CloudReader, "energy_day", side_effect=energy) as daily,
            patch.object(CloudReader, "water_report", return_value={}) as water,
            patch.object(SetpointWriter, "write") as writer,
        ):
            if official:
                official_entry = await setup_official(hass)
            if stage == "base":
                entry = entry_for(DOMAIN, DATA, OPTIONS, 1)
                await hass.config_entries.async_add(entry)
            else:
                (entry,) = hass.config_entries.async_entries(DOMAIN)
                check(await hass.config_entries.async_setup(entry.entry_id), "Restart failed")
            check(entry.state is config_entries.ConfigEntryState.LOADED, "Setup failed")
            await hass.async_block_till_done()
            runtime = entry.runtime_data
            if hasattr(runtime, "energy_history"):
                archive = runtime.energy_history.archive
                async with asyncio.timeout(30):
                    while getattr(runtime.energy, "updating_history", False) or any(
                        len(archive.days(unit)) < 2 for unit in UNITS
                    ):
                        check(not archive.error, "Energy archive not readable")
                        await asyncio.sleep(0.02)
                for unit, expected in zip(UNITS, (3, 4), strict=True):
                    days = archive.days(unit)
                    check(
                        len(days) == 2 and all(d.cop == expected for d in days), "Archive mismatch"
                    )
            check(entry.data == DATA and entry.options == OPTIONS, "Account or options changed")
            check(runtime.gate.writer is None, "Unexpected writer")
            check(set(runtime.data) == set(UNITS), "Unit selection changed")
            if hasattr(runtime, "meters"):
                check(not runtime.meters.mappings, "Local source enabled without authorization")
            registry = er.async_get(hass)
            if stage == "base":
                old_id = registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{UNITS[0]}_TankWaterTemperature"
                )
                registry.async_update_entity(old_id, new_entity_id=CUSTOM_ID)
                await hass.async_block_till_done()
            entities = {
                item.unique_id: item.entity_id
                for item in er.async_entries_for_config_entry(registry, entry.entry_id)
            }
            for unit, expected_cop in zip(UNITS, (3, 4), strict=True):
                sensor = hass.states.get(entities[f"{unit}_report_cop_0"])
                check(sensor is not None and float(sensor.state) == expected_cop, "Wrong unit COP")
                if hasattr(runtime, "insights"):
                    gap = hass.states.get(entities[f"{unit}_rule_data_gap"])
                    check(gap and gap.state == "clear", f"Unexpected data gap in {stage}")
                    cop = hass.states.get(entities[f"{unit}_rule_cop_heating"])
                    check(cop and cop.state == "suspended", "Insufficient evidence for a COP rule")
                    check(not runtime.insights.enabled, "Notifications unexpectedly enabled")
            dashboard = dashboard_for_entry(hass, entry)
            targets = dashboard_entities(dashboard)
            check(CUSTOM_ID in targets, "Dashboard lost a renamed entity")
            check(targets <= set(entities.values()), "Dashboard references an unknown entity")
            from custom_components.melcloud_diagnostics import dashboard as views

            if hasattr(views, "view_for_entry"):
                for index, unit in enumerate(UNITS):
                    for kind in views.VIEW_KINDS:
                        view = views.view_for_entry(hass, entry, unit, kind, "it")
                        check(view and view["sections"], "Requested view missing")
                        check("button." not in str(view), "Unexpected control in a read-only view")
                        for key, entity_id in entities.items():
                            if key.startswith(f"{UNITS[1 - index]}_"):
                                check(entity_id not in str(view), "View crossed unit boundaries")
                        if kind == "overview" and index == 0:
                            check(CUSTOM_ID in dashboard_entities(view), "View lost renamed sensor")
            manager = runtime.test_manager
            if stage == "base":
                await manager.async_start(UNITS[0], controls_enabled=False)
                if hasattr(views, "view_for_entry"):
                    from custom_components.melcloud_diagnostics.config_flow import (
                        DiagnosticOptionsFlow,
                    )

                    flow = DiagnosticOptionsFlow()
                    flow.hass, flow.handler, flow.flow_id = hass, entry.entry_id, "synthetic"
                    for language, expected in (("en", "Collecting"), ("it", "Acquisizione in corso")):
                        with patch.object(flow, "_language", return_value=language):
                            menu = await flow.async_step_test_status()
                        labels = menu["description_placeholders"]
                        check(labels["status"] == expected, "Untranslated diagnostic status")
                        check(labels["reason"] == "—", "Unexpected stop reason for active test")
                if hasattr(runtime, "insights"):
                    for unit in UNITS:
                        gap = hass.states.get(entities[f"{unit}_rule_data_gap"])
                        check(gap.attributes["reason"] == "paused", "Test pause not reported")
                daily.reset_mock()
                water.reset_mock()
                await runtime.async_refresh()
                daily.assert_not_called()
                water.assert_not_called()
                await manager.async_stop()
                await manager.async_wait_stopped()
                if hasattr(views, "view_for_entry"):
                    with patch.object(flow, "_language", return_value="de"):
                        menu = await flow.async_step_test_status()
                    labels = menu["description_placeholders"]
                    check(labels["cloud"] == "Connected", "English cloud fallback missing")
                    check(labels["reason"] == "Stopped by user", "English reason fallback missing")
            check(manager.available and manager.unit_id == UNITS[0], "Missing test session")
            report = await manager.async_export()
            check(report["acquisition"]["successful"] == 1, "Missing test observation")
            faults = [
                [fault.serialize() for fault in runtime.journal.faults(unit)] for unit in UNITS
            ]
            check([len(row) for row in faults] == [1, 0], "Faults were lost or crossed units")
            state = {
                "entry_id": entry.entry_id,
                "entities": entities,
                "dashboard": sorted(targets),
                "faults": faults,
                "report": report,
            }
            if hasattr(runtime, "energy_history"):
                state["energy"] = [
                    [
                        (row.day.isoformat(), row.consumed, row.produced)
                        for row in archive.days(unit)
                    ]
                    for unit in UNITS
                ]
            if stage == "candidate":
                check(
                    (await hass.config_entries.async_remove(entry.entry_id))["require_restart"]
                    is False,
                    "Removal requires restart",
                )
                check(not hass.config_entries.async_entries(DOMAIN), "Entry still present")
            else:
                check(await hass.config_entries.async_unload(entry.entry_id), "Unload failed")
            await hass.async_block_till_done()
            check(
                not runtime._listeners
                and runtime._unsub_refresh is None
                and not entry._background_tasks
                and manager._task is None
                and manager._timer is None,
                "Background tasks or listeners still active",
            )
            if official:
                check(
                    official_entry.state is config_entries.ConfigEntryState.LOADED,
                    "Official entry unloaded",
                )
                check(
                    await hass.config_entries.async_unload(official_entry.entry_id),
                    "Official unload failed",
                )
            writer.assert_not_called()
            return state
    finally:
        await hass.async_stop(force=True)


def dashboard_entities(node):
    if isinstance(node, dict):
        return {node["entity"]} if "entity" in node else dashboard_entities(list(node.values()))
    if isinstance(node, list):
        return set().union(*(dashboard_entities(item) for item in node))
    return set()


def verify(initial, state, stage):
    for key in ("entry_id", "report", "faults"):
        check(initial[key] == state[key], f"{stage}: {key} changed")
    if "energy" in initial:
        check(initial["energy"] == state.get("energy"), f"{stage}: energy history changed")
    check(initial["entities"].items() <= state["entities"].items(), f"{stage}: entity IDs changed")
    check(set(initial["dashboard"]) <= set(state["dashboard"]), f"{stage}: dashboard lost entities")
    if stage == "rollback":
        check(initial == state, "Rollback changed the saved state")


def worker(stage, version, official):
    from custom_components import melcloud_diagnostics as integration

    directory = Path.cwd()
    expected = directory / "custom_components" / DOMAIN / "__init__.py"
    check(
        Path(integration.__file__).resolve() == expected, "Loaded integration outside the sandbox"
    )
    result = asyncio.run(exercise(directory, stage, version, official == "True"))
    Path("result.json").write_text(json.dumps(result), encoding="utf-8")


def run_stage(directory, stage, version, official=False):
    # A new interpreter prevents imports or HA caches leaking across simulated restarts.
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import runpy, sys; runpy.run_path(sys.argv[1])['worker'](*sys.argv[2:])",
            str(Path(__file__).resolve()),
            stage,
            version,
            str(official),
        ],
        cwd=directory,
        check=True,
    )
    return json.loads((directory / "result.json").read_text(encoding="utf-8"))


def check_upgrade(base, candidate, official=False):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        clean = root / "clean"
        clean_version = install(candidate, clean)
        run_stage(clean, "base", clean_version, official)
        print(f"clean {clean_version}: isolated install, start and unload OK")
        source, updated, restored = (root / stage for stage in ("base", "candidate", "rollback"))
        base_version = install(base, source)
        initial = run_stage(source, "base", base_version)
        backup = root / "backup"
        shutil.copytree(source / ".storage", backup)
        for stage, package, directory in (
            ("candidate", candidate, updated),
            ("rollback", base, restored),
        ):
            version = install(package, directory)
            shutil.copytree(backup, directory / ".storage")
            state = run_stage(directory, stage, version, official and stage == "candidate")
            verify(initial, state, stage)
            print(
                f"{stage} {version}: configuration, IDs, dashboard, faults and diagnostic test OK"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument(
        "--official",
        action="store_true",
        help="Load MELCloud Home alongside the candidate with the installed client and synthetic responses",
    )
    args = parser.parse_args()
    check_upgrade(args.base, args.candidate, args.official)
