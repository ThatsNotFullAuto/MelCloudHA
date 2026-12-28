"""Ordinary HA diagnostics must be shareable even with untrusted cloud and journal data."""

import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

from custom_components.melcloud_diagnostics.core.control import ConfirmationGate
from custom_components.melcloud_diagnostics.core.health import DiagnosticHealth
from custom_components.melcloud_diagnostics.core.journal import Journal
from custom_components.melcloud_diagnostics.core.models import Fault, Snapshot
from custom_components.melcloud_diagnostics.core.schema import validate_payload
from custom_components.melcloud_diagnostics.diagnostics import async_get_config_entry_diagnostics

from .conftest import NOW, UNIT

OTHER = "22222222-2222-4222-8222-222222222222"
PRIVATE = "synthetic-person@example.invalid"
SECRET = "private-free-text"
AT = NOW.isoformat()


async def report_for(journal, snapshots, **kwargs):
    runtime = SimpleNamespace(
        journal=journal,
        data=snapshots,
        gate=ConfirmationGate(None),
        history_status={unit: "available" for unit in snapshots},
        **kwargs,
    )
    saved = deepcopy(journal.data)
    original = deepcopy(snapshots)
    report = await async_get_config_entry_diagnostics(None, SimpleNamespace(runtime_data=runtime))
    assert journal.data == saved
    assert snapshots == original
    text = json.dumps(report, allow_nan=False)
    for private in (PRIVATE, SECRET, UNIT, OTHER, "Synthetic Ecodan", "errorReason", "event_id"):
        assert private not in text
    assert validate_payload("report", {"data": report})["schema_valid"]
    return report


async def test_history_and_matching_observation_include_only_code_and_times(raw_unit):
    journal = Journal()
    snapshot = Snapshot.parse(raw_unit, NOW)
    fault = Fault.parse(
        {
            "timestamp": AT,
            "errorCode": "P1",
            "errorReason": f"{PRIVATE} {OTHER}",
            "clearedTimestamp": AT,
        }
    )
    journal.merge_faults(UNIT, [], NOW)
    journal.merge_faults(UNIT, [fault], NOW)
    journal.unit(UNIT)["faults"][fault.key][SECRET] = PRIVATE
    restored = Journal(json.loads(json.dumps(journal.data)))
    result = await report_for(restored, {UNIT: snapshot})
    unit = result["units"]["unit_1"]
    safe = {"timestamp": AT, "errorCode": "P1", "clearedTimestamp": AT}
    assert unit["faults"] == [safe]
    assert unit["observations"] == [
        {"type": "cloud_fault_added", "observed_at": AT, "source": "melcloud_home", **safe}
    ]
    assert restored.faults(UNIT)[0].reason == fault.reason


async def test_valid_support_reference_active_fault_and_zero_are_preserved(raw_unit):
    journal = Journal()
    snapshot = replace(Snapshot.parse(raw_unit, NOW), in_error=True)
    snapshot.settings.update(ErrorCode=" p1 ", FlowTemperature="0")
    journal.observe(snapshot)
    reference = "33333333-3333-4333-8333-333333333333"
    report = await report_for(
        journal,
        {UNIT: snapshot},
        support_context={
            "report_id": reference,
            "problem_category": "error_history",
            "prepared_at": AT,
        },
    )
    assert report["support"]["report_id"] == reference
    assert report["support"]["prepared_at"] == AT
    assert report["support"]["problem_category"] == "error_history"
    unit = report["units"]["unit_1"]
    assert unit["observations"][0]["code"] == "P1"
    assert unit["current_observation"]["settings"]["ErrorCode"] == "P1"
    facts = {row["parameter"]: row for row in unit["normalized_telemetry"]}
    assert facts["ErrorCode"]["value"] == "P1"
    assert facts["FlowTemperature"]["value"] == 0
    assert facts["FlowTemperature"]["validation"] == "structural"


async def test_free_text_in_live_and_saved_settings_is_not_exported(raw_unit):
    journal = Journal()
    journal.observe(Snapshot.parse(raw_unit, NOW))
    raw_unit["ftcModel"] = PRIVATE
    raw_unit["isInError"] = True
    raw_unit["capabilities"].update(
        hasZone2={"name": PRIVATE}, minSetTemperature=SECRET, temperatureIncrement="0.5"
    )
    for item in raw_unit["settings"]:
        if item["name"] in ("OperationMode", "ErrorCode", "RoomTemperatureZone1"):
            item["value"] = SECRET
        if item["name"] == "SetTemperatureZone1":
            item["value"] = "22"
    snapshot = Snapshot.parse(raw_unit, NOW)
    journal.observe(snapshot)
    result = await report_for(journal, {UNIT: snapshot})
    unit = result["units"]["unit_1"]
    active, change = unit["observations"]
    assert active["type"] == "active_fault" and active["code"] is None
    assert change["field"] == "SetTemperatureZone1"
    assert change["old"] == "21" and change["new"] == "22"
    assert change["snapshot"]["is_in_error"] is True
    current = unit["current_observation"]
    assert current["ftc_model"] == "unknown"
    assert current["capabilities"]["hasZone2"] is None
    assert current["capabilities"]["minSetTemperature"] is None
    assert current["capabilities"]["temperatureIncrement"] == 0.5
    facts = {row["parameter"]: row for row in unit["normalized_telemetry"]}
    for key in ("OperationMode", "ErrorCode", "RoomTemperatureZone1"):
        assert current["settings"][key] is None
        assert facts[key]["value"] is None
        assert facts[key]["validation"] == "invalid"
        assert facts[key]["availability"] == "missing"
    assert facts["OperationModeZone1"]["value"] == "HeatRoomTemperature"
    assert facts["TankWaterTemperature"]["value"] == 42


async def test_malformed_records_are_filtered_and_command_aliases_stay_distinct(raw_unit):
    journal = Journal()
    snapshot = Snapshot.parse(raw_unit, NOW)
    journal.observe(snapshot)
    journal.observe(replace(snapshot, id=OTHER))
    journal.merge_faults(UNIT, [Fault(NOW, PRIVATE, SECRET, None)], NOW)
    journal.unit(UNIT)["observations"].extend(
        [
            {"type": PRIVATE, "unit_id": UNIT},
            {"type": "active_fault", "unit_id": OTHER, "code": "P1"},
            {"type": "setting_changed", "unit_id": UNIT, "field": SECRET, "old": PRIVATE},
            {
                "type": "active_fault",
                "unit_id": UNIT,
                "code": "P1",
                "source": PRIVATE,
                "observed_at": SECRET,
                "snapshot": {PRIVATE: SECRET},
            },
        ]
    )
    for identifier in (UNIT, OTHER):
        journal.command(
            {
                "unit_id": identifier,
                "at": AT,
                "field": "SetTemperatureZone1",
                "old": 21,
                "requested": 22,
                "status": "pending",
                SECRET: PRIVATE,
            }
        )
    journal.data["commands"].extend(
        [
            {"unit_id": OTHER, "field": SECRET, "requested": PRIVATE},
            {
                "unit_id": UNIT,
                "at": PRIVATE,
                "field": "SetTemperatureZone1",
                "old": SECRET,
                "requested": {SECRET: PRIVATE},
                "status": PRIVATE,
            },
        ]
    )
    result = await report_for(journal, {UNIT: snapshot, OTHER: replace(snapshot, id=OTHER)})
    unit = result["units"]["unit_1"]
    assert unit["withheld_faults"] == 1
    assert unit["faults"] == []
    assert len(unit["observations"]) == 1
    assert unit["observations"][0]["code"] == "P1"
    assert unit["current_observation"]["ftc_model"] == "FTC7"
    assert unit["current_observation"]["settings"]["OperationMode"] == "Heating"
    commands = result["commands"]
    assert [row["unit_id"] for row in commands[:2]] == ["unit_1", "unit_2"]
    assert commands[0]["requested"] == 22 and commands[1]["status"] == "pending"


async def test_transport_health_and_errors_cannot_echo_messages_or_payloads():
    health = DiagnosticHealth()
    health.record("account_context", "error", 1.2, "CloudError")
    health.record("unit_snapshot", "error", 2, PRIVATE)
    health.events[0][SECRET] = PRIVATE
    health.http_statuses = {"account_context": 429, SECRET: 200}
    health.record(SECRET, "success", 3)
    result = await report_for(
        Journal(),
        {},
        reader=SimpleNamespace(health=health),
        last_poll_attempt=SECRET,
        notification_errors=PRIVATE,
        last_poll_error={"at": AT, "phase": "snapshot", "type": "CloudError", "message": PRIVATE},
        storage_error={"at": AT, "type": SECRET, "details": {SECRET: PRIVATE}},
        support_context={"report_id": PRIVATE, "problem_category": SECRET, "prepared_at": SECRET},
    )
    assert result["acquisition_state"]["last_error"] == {
        "type": "CloudError",
        "at": AT,
        "phase": "snapshot",
    }
    assert result["persistence_state"]["last_error"]["type"] == "UnexpectedError"
    assert result["persistence_state"]["notification_errors"] is None
    assert result["acquisition_state"]["last_attempt"] is None
    assert result["support"]["problem_category"] == "not_specified"
    transport = result["transport_health"]
    assert transport["last_http_status"] == {"account_context": 429}
    assert transport["counters"]["account_context:error"] == 1
    assert transport["recent_requests"][0]["error_type"] == "CloudError"
    assert transport["recent_requests"][1]["error_type"] == "UnexpectedError"
