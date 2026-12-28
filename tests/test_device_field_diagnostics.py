"""Exercise per-device diagnostics with synthetic snapshots and a mocked HTTP session."""

import json
from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from custom_components.melcloud_diagnostics import diagnostics
from custom_components.melcloud_diagnostics.const import DOMAIN
from custom_components.melcloud_diagnostics.core.cloud import API_BASE, CloudReader
from custom_components.melcloud_diagnostics.core.models import Snapshot

from .conftest import NOW, UNIT
from .test_cloud import session_for

OTHER = "22222222-2222-4222-8222-222222222222"
PRIVATE = "synthetic-person@example.invalid"
SECRET = "private-free-text"


@pytest.fixture
def device_entry(raw_unit, auth, monkeypatch):
    clock = Mock()
    clock.now.return_value = NOW
    monkeypatch.setattr(diagnostics, "datetime", clock)
    raw_unit["settings"].append({"name": SECRET, "value": PRIVATE})
    raw_unit["capabilities"]["owner"] = OTHER
    raw_unit["email"] = PRIVATE
    monitor = deepcopy(raw_unit)
    session = session_for(monitor)
    runtime = SimpleNamespace(
        data={UNIT: Snapshot.parse(raw_unit, NOW)},
        test_manager=None,
        last_update_success=True,
        reader=CloudReader(session, auth),
    )
    entry = SimpleNamespace(data={"unit_ids": [UNIT]}, runtime_data=runtime)
    device = SimpleNamespace(identifiers={(DOMAIN, UNIT)})
    return entry, device, session, monitor


async def device_report(entry, device):
    report = await diagnostics.async_get_device_diagnostics(None, entry, device)
    assert isinstance(report, dict)
    text = json.dumps(report, allow_nan=False)
    for private in (UNIT, OTHER, PRIVATE, SECRET, "Synthetic Ecodan", "synthetic-token", API_BASE):
        assert private not in text
    return report


def assert_monitor_read(session):
    session.request.assert_called_once()
    assert session.request.call_args.args == ("GET", f"{API_BASE}/monitor/atwunit/{UNIT}")


@pytest.mark.parametrize(("context_count", "monitor_count"), [(0, 0), (1, 2), (2, 0)])
async def test_context_and_monitor_fields_are_independent(
    device_entry, raw_unit, context_count, monitor_count
):
    entry, device, session, monitor = device_entry
    settings = [
        {"name": "FlowRate", "value": "12.5"},
        {"name": "BoosterHeater1Status", "value": "True"},
    ]
    raw_unit["settings"].extend(settings[:context_count])
    entry.runtime_data.data[UNIT] = Snapshot.parse(raw_unit, NOW)
    monitor["settings"].extend(settings[:monitor_count])

    report = await device_report(entry, device)

    assert_monitor_read(session)
    assert "reports" in report
    for source, count in (("context", context_count), ("monitor", monitor_count)):
        assert report[source]["status"] == "ok"
        assert isinstance(report[source]["fields"], list)
        assert len(report[source]["fields"]) == count


async def test_active_diagnostic_test_prevents_monitor_request(device_entry):
    entry, device, session, _ = device_entry
    entry.runtime_data.test_manager = SimpleNamespace(active=True)
    report = await device_report(entry, device)
    session.request.assert_not_called()
    assert report["monitor"]["status"] == "test_active"


async def test_consecutive_downloads_share_one_monitor_request(device_entry):
    entry, device, session, _ = device_entry
    first = await device_report(entry, device)
    second = await device_report(entry, device)

    assert_monitor_read(session)
    assert first["monitor"]["status"] == "ok"
    assert second["monitor"]["status"] == "cooldown"
    assert second["monitor"]["fields"] == []


async def test_stale_context_prevents_monitor_request(device_entry):
    entry, device, session, _ = device_entry
    entry.runtime_data.last_update_success = False

    report = await device_report(entry, device)

    session.request.assert_not_called()
    assert report["context"]["status"] == "stale"
    assert report["monitor"]["status"] == "unavailable"
    assert report["monitor"]["fields"] == []


@pytest.mark.parametrize(
    ("delta", "connected", "status"),
    [
        (-181, True, "stale"),
        (1, True, "stale"),
        (0, False, "offline"),
        (0, None, "connection_unknown"),
    ],
)
async def test_context_time_and_connection(device_entry, raw_unit, delta, connected, status):
    entry, device, session, _ = device_entry
    raw_unit["isConnected"] = connected
    entry.runtime_data.data[UNIT] = Snapshot.parse(raw_unit, NOW + timedelta(seconds=delta))
    report = await device_report(entry, device)
    assert report["context"]["status"] == status
    session.request.assert_not_called()


@pytest.mark.parametrize("stage", ["auth", "response"])
async def test_new_test_during_download_is_isolated(device_entry, auth, stage):
    entry, device, session, monitor = device_entry
    runtime = entry.runtime_data
    runtime.test_manager = SimpleNamespace(active=False)
    observer = runtime.reader.schema_observer = Mock()

    async def begin_test(**kwargs):
        runtime.test_manager.active = True
        return "synthetic-token" if stage == "auth" else monitor

    if stage == "auth":
        auth.async_get_access_token.side_effect = begin_test
    else:
        session.request.return_value.__aenter__.return_value.json.side_effect = begin_test
    report = await device_report(entry, device)
    if stage == "auth":
        session.request.assert_not_called()
        assert report["monitor"]["status"] == "test_active"
    else:
        assert_monitor_read(session)
        assert report["monitor"]["status"] == "ok"
    observer.assert_not_called()
    assert runtime.reader.schema_observer is observer


async def test_monitor_response_for_another_unit_is_discarded(device_entry):
    entry, device, session, monitor = device_entry
    monitor["id"] = OTHER
    monitor["settings"].append({"name": "FlowRate", "value": "12.5"})

    report = await device_report(entry, device)

    assert_monitor_read(session)
    assert report["context"]["status"] == "ok"
    assert report["monitor"]["status"] == "unavailable"
    assert report["monitor"]["fields"] == []


async def test_sensitive_candidate_names_and_values_are_filtered(device_entry, raw_unit):
    entry, device, session, monitor = device_entry
    candidates = [
        {"name": "FlowRate", "value": PRIVATE},
        {"name": "BoosterHeater1Status", "value": OTHER},
        {"name": f"WaterFlow{SECRET}", "value": UNIT},
    ]
    raw_unit["settings"].extend(candidates)
    entry.runtime_data.data[UNIT] = Snapshot.parse(raw_unit, NOW)
    monitor["settings"].extend(candidates)

    report = await device_report(entry, device)

    assert_monitor_read(session)
    for source in ("context", "monitor"):
        assert report[source]["status"] == "ok"
        assert len(report[source]["fields"]) >= 2


@pytest.mark.parametrize(
    ("identifiers", "selected"),
    [
        ({(DOMAIN, UNIT)}, [OTHER]),
        ({(DOMAIN, OTHER)}, [UNIT]),
        ({(DOMAIN, "invalid-id")}, [UNIT]),
        ({("another_domain", UNIT)}, [UNIT]),
    ],
)
async def test_unrelated_device_never_triggers_a_request(device_entry, identifiers, selected):
    entry, device, session, _ = device_entry
    device.identifiers = identifiers
    entry.data["unit_ids"] = selected
    report = await device_report(entry, device)
    session.request.assert_not_called()
    for source in ("context", "monitor"):
        assert report.get(source, {}).get("status") != "ok"


@pytest.mark.parametrize("status", [401, 429, 500])
async def test_http_failure_preserves_context_without_exposing_error(device_entry, status):
    entry, device, session, _ = device_entry
    response = session.request.return_value.__aenter__.return_value
    response.status = status
    response.reason = SECRET

    report = await device_report(entry, device)

    assert_monitor_read(session)
    assert report["context"]["status"] == "ok"
    assert report["monitor"]["status"] != "ok"
    assert report["monitor"]["fields"] == []
    assert f"HTTP {status}" not in json.dumps(report)
