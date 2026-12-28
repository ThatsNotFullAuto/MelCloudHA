"""Private device download. All names, units and response bodies are synthetic."""

import json
from datetime import timedelta
from unittest.mock import Mock

import pytest

from custom_components.melcloud_diagnostics.core.cloud import CloudReader
from custom_components.melcloud_diagnostics.core.field_diagnostics import inspect_report
from custom_components.melcloud_diagnostics.core.models import DataError, Snapshot
from custom_components.melcloud_diagnostics.core.test_privacy import (
    SchemaInspector,
    bounded_snapshot,
)

from .conftest import NOW, UNIT
from .test_cloud import session_for
from .test_energy import DAY, ROME, payload

OTHER = "55555555-5555-4555-8555-555555555555"


def test_same_redaction_groups_but_no_mapping_or_private_details(raw_unit):
    raw_unit["capabilities"]["immersionHeaterCapacity"] = 987654
    raw_unit["capabilities"]["BoosterHeater1Status"] = True
    raw_unit.update(
        address="foreign", name="private", privateHeaterTag="private", flowTemperature=45
    )
    raw_unit["settings"].extend(
        [
            {"name": "FlowRate", "value": "23.5"},
            {"name": "BoosterHeater1Status", "value": "False"},
            {"name": "WaterFlowRateLpm", "value": 0},
            {"name": "ImmersionHeaterEnabled", "value": "True"},
        ]
    )
    old = SchemaInspector(b"x" * 32).inspect("unit_snapshot", raw_unit, UNIT)
    snap = Snapshot.parse(raw_unit, NOW)
    new = snap.technical_fields
    assert "technical_fields" not in repr(snap)
    assert bounded_snapshot(snap).technical_fields is None
    assert not old["truncated"] and not new["truncated"]
    for section, counts in new["sections"].items():
        rows = [r for r in old["rows"] if r["path"].startswith(section + ".")]
        assert counts == {"inspected": len(rows), "redacted": sum(r["name_redacted"] for r in rows)}
    assert len(new["fields"]) == 7
    hints = [row for row in new["fields"] if "key" not in row]
    assert len(hints) == 1 and hints[0]["category"] == "unclassified_hint"
    caps = [r for r in new["fields"] if r["section"] == "capabilities"]
    assert all(r["quality"] == "metadata_only" and "value" not in r for r in caps)
    assert any(r["key"] == "immersionheatercapacity" and r["target"] == "immersion" for r in caps)
    settings = {r["key"]: r for r in new["fields"] if r["section"] == "settings[]"}
    assert settings["flowrate"]["quality"] == "numeric_unit_unknown"
    assert settings["boosterheater1status"]["value"] is False
    assert settings["waterflowratelpm"]["value"] == 0
    assert settings["immersionheaterenabled"]["category"] == "heater_specification"
    text = json.dumps(new, allow_nan=False).lower()
    for secret in ("field_", UNIT, "foreign", "private", "987654", "23.5", "flowtemperature"):
        assert secret not in text


@pytest.mark.parametrize("value", [True, -1, 101, float("inf"), float("nan"), 2**4000, "private"])
def test_invalid_flow_cannot_be_a_measurement(raw_unit, value):
    raw_unit["WaterFlowRateLpm"] = value
    (row,) = Snapshot.parse(raw_unit, NOW).technical_fields["fields"]
    assert row["quality"] == "unverified" and "value" not in row


def test_tiny_flow_is_not_zero_and_null_is_not_off(raw_unit):
    raw_unit.update(waterFlowRateLpm="0.0004", immersionHeaterStatus=None)
    flow, heater = Snapshot.parse(raw_unit, NOW).technical_fields["fields"]
    assert flow["value"] == 0.0004 and flow["target"] == "l_min"
    assert heater["quality"] == "null" and "value" not in heater


def test_nested_keys_are_metadata_only_and_bounded(raw_unit):
    raw_unit["private"] = [{"BoosterHeaterStatus": True, "name": "private"}]
    fields = Snapshot.parse(raw_unit, NOW).technical_fields
    (row,) = fields["fields"]
    assert row["section"] == "nested" and row["quality"] == "metadata_only"
    assert "value" not in row and "private" not in json.dumps(fields)
    raw_unit["other"] = [{"waterFlowRate": 88}] * 48
    fields = Snapshot.parse(raw_unit, NOW).technical_fields
    assert fields["truncated"] and len(fields["fields"]) == 32
    raw_unit["settings"].extend({"name": f"param{i}"} for i in range(160))
    fields = Snapshot.parse(raw_unit, NOW).technical_fields
    assert fields["sections"]["settings[]"]["inspected"] == 128


def test_nested_metadata_never_supplants_matching_unit_or_real_settings(raw_unit):
    raw_unit["linked"] = [{"id": OTHER, "FlowRateLpm": 12}]
    assert not Snapshot.parse(raw_unit, NOW).technical_fields["fields"]
    raw_unit["other"] = {f"booster_{i}": True for i in range(60)}
    raw_unit["settings"].append({"name": "BoosterHeaterStatus", "value": False})
    result = Snapshot.parse(raw_unit, NOW).technical_fields
    assert result["truncated"] and len(result["fields"]) == 32
    assert result["fields"][0]["value"] is False
    assert all(row["target"] != "l_min" for row in result["fields"])
    raw_unit["other"] = [{"waterFlowRate": 88}] * 1000
    assert Snapshot.parse(raw_unit, NOW).technical_fields["truncated"]


@pytest.mark.parametrize("kind", ["energy", "water"])
async def test_series_scoped_to_accepted_response_and_no_additional_http(auth, kind):
    raw = payload()[0] if kind == "energy" else {"datasets": []}
    raw["unitId"] = UNIT
    raw["datasets"].extend(
        [
            {"id": "water_flow_rate", "data": [{"y": 1234567}]},
            {"id": "immersion_heater_status", "data": [True]},
            {"id": "private"},
        ]
    )
    session = session_for([raw])
    reader = CloudReader(session, auth)
    reader.schema_observer = Mock()

    async def read():
        if kind == "energy":
            return await reader.energy_day(UNIT, DAY, ROME)
        return await reader.water_report(UNIT, NOW, ROME)

    await read()
    session.request.assert_called_once()
    original = reader.report_fields[UNIT][kind]
    saved = original[DAY.isoformat()] if kind == "energy" else original
    assert saved["series"] == len(raw["datasets"]) and not saved["truncated"]
    assert [r["category"] for r in saved["fields"]] == ["flow_rate", "heater_status"]
    assert all(r["quality"] == "metadata_only" and "value" not in r for r in saved["fields"])
    assert all(text not in json.dumps(saved) for text in (UNIT, "1234567", "private"))
    raw.update(unitId=OTHER, datasets=[])
    with pytest.raises(DataError):
        await read()
    assert reader.report_fields == {UNIT: {kind: original}}
    reader.schema_observer.assert_not_called()


async def test_backfill_does_not_replace_recent_energy_inventories(auth):
    raw = {"totalConsumedEnergyForPeriod": 1, "datasets": [{"id": "WaterFlowRate"}]}
    reader = CloudReader(session_for(raw), auth)
    await reader.energy_day(UNIT, DAY, ROME)
    raw["datasets"] = []
    for offset in (1, 15, 2):
        await reader.energy_day(UNIT, DAY - timedelta(days=offset), ROME)
    days = reader.report_fields[UNIT]["energy"]
    assert set(days) == {DAY.isoformat(), (DAY - timedelta(days=1)).isoformat()}
    assert days[DAY.isoformat()]["fields"][0]["category"] == "flow_rate"


def test_ambiguous_or_incomplete_series_are_never_reported_as_flow():
    foreign = inspect_report({"datasets": [{"UnitId": OTHER, "id": "FlowRate"}]}, UNIT)
    assert foreign["fields"] == [] and foreign["truncated"]
    assert inspect_report({})["status"] == "unavailable"
    assert (
        inspect_report({"datasets": [], "Datasets": [{"id": "FlowRate"}]})["status"]
        == "unavailable"
    )
    report = inspect_report({"datasets": [{"id": "FlowRate", "Id": "unknown"}, None]})
    assert report["fields"] == [] and report["truncated"]
    report = inspect_report({"datasets": [{"Id": "FlowRate"}] * 200})
    assert report["truncated"] and len(report["fields"]) == 32
