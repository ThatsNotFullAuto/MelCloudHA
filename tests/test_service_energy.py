"""Verify the service entities against real in-memory report and activity caches."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from custom_components.melcloud_diagnostics import energy, service_energy
from custom_components.melcloud_diagnostics.core.balance import Activity
from custom_components.melcloud_diagnostics.core.energy import DayEnergy, EnergyHour
from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.core.water import WaterReports
from custom_components.melcloud_diagnostics.service_energy import SERVICE_SENSORS, ServiceSensor

from .conftest import NOW, UNIT


@pytest.fixture
def sensors(raw_unit, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)

    monkeypatch.setattr(energy, "datetime", Clock)
    monkeypatch.setattr(service_energy, "datetime", Clock)
    coordinator = MagicMock()
    coordinator.data = {UNIT: Snapshot.parse(raw_unit, NOW)}
    coordinator.energy = EnergyReports(None, UTC)
    coordinator.water = WaterReports(None, UTC)
    for day in (NOW.date(), NOW.date() - timedelta(days=1)):
        coordinator.energy.timestamps[UNIT, day] = NOW
    return {d.key: ServiceSensor(coordinator, UNIT, d) for d in SERVICE_SENSORS}


def test_daily_attribution_and_timeline(sensors):
    cache = sensors["service_status_0"].coordinator.energy
    start = NOW.replace(hour=0)
    hour = timedelta(hours=1)
    cache.values[UNIT, NOW.date()] = DayEnergy(
        NOW.date(),
        10,
        32,
        hours=(
            EnergyHour(start, 6, 24),
            EnergyHour(start + hour, 2, 5),
            EnergyHour(start + 2 * hour, 2, 3),
        ),
        inventory={"paired_hours": 3},
    )
    cache.activities[UNIT] = (
        Activity(UNIT, start, start + hour, "heating"),
        Activity(UNIT, start + hour, start + 2.5 * hour, "dhw"),
        Activity(UNIT, start + 2.5 * hour, start + 3 * hour, "heating"),
    )
    expected = {
        "heating_consumed": 6,
        "heating_produced": 24,
        "heating_cop": 4,
        "dhw_consumed": 2,
        "dhw_produced": 5,
        "dhw_cop": 2.5,
        "residual_consumed": 2,
        "residual_produced": 3,
        "coverage": 80,
        "mixed_hours": 1,
        "status": "partial",
    }
    for field, value in expected.items():
        assert sensors[f"service_{field}_0"].native_value == value
    attrs = sensors["service_heating_cop_0"].extra_state_attributes
    assert attrs["method"] == "estimated" and attrs["hours"] == 1
    assert attrs["period"] == "partial" and attrs["coverage"] == 80
    status = sensors["service_status_0"]
    attrs = status.extra_state_attributes
    assert attrs["inventory"] == {"paired_hours": 3}
    assert attrs["unknown_hours"] == 9
    assert attrs["timeline"][2]["mode"] == "mixed"
    assert attrs["timeline"][2]["seconds"] == 3600
    assert attrs["timeline"][2]["consumed"] == 2
    assert "timeline" in status._unrecorded_attributes
    assert UNIT not in json.dumps(attrs)


def test_yesterday_totals_and_independent_freshness(sensors):
    cache = sensors["service_status_1"].coordinator.energy
    day = NOW.date() - timedelta(days=1)
    cache.values[UNIT, day] = DayEnergy(day, 9, 27)
    cache.values[UNIT, NOW.date()] = DayEnergy(NOW.date(), 1, 2)
    cache.timestamps[UNIT, day] = NOW - timedelta(minutes=10)
    status = sensors["service_status_1"]
    assert status.native_value == "unavailable"
    attrs = status.extra_state_attributes
    assert attrs["period"] == "revisable" and attrs["report_date"] == day.isoformat()
    assert attrs["last_report"] == cache.timestamps[UNIT, day].isoformat()
    assert attrs["reason"] == "totals_only"
    assert sensors["service_heating_cop_1"].native_value is None
    assert sensors["service_residual_consumed_1"].native_value == 9
    cache.timestamps[UNIT, day] = NOW - timedelta(minutes=76)
    assert status.extra_state_attributes["reason"] == "stale_report"
    assert "timeline" not in status.extra_state_attributes
    assert sensors["service_residual_consumed_1"].native_value is None
    assert sensors["service_residual_consumed_0"].native_value == 1
    cache.values.pop((UNIT, day))
    cache.failures[UNIT, day] = "timezone_mismatch"
    assert status.extra_state_attributes["reason"] == "timezone_mismatch"


def test_temperature_series_and_delta_t(sensors):
    outside = sensors["outside_temperature_0"]
    cache = outside.coordinator.energy
    stamp = int(NOW.timestamp()) - 420
    cache.values[UNIT, NOW.date()] = DayEnergy(
        NOW.date(), None, None, outside=((stamp, -2.0), (stamp + 600, 8.0))
    )
    assert outside.native_value == -2
    assert (
        outside.extra_state_attributes["sampled_at"]
        == datetime.fromtimestamp(stamp, UTC).isoformat()
    )
    assert outside.extra_state_attributes["recent_c"] == ((stamp, -2.0),)
    assert "recent_c" in outside._unrecorded_attributes
    delta = sensors["water_delta_t"]
    water = delta.coordinator.water
    water.samples[UNIT, "flow_temperature"] = [(stamp, 37.5)]
    water.samples[UNIT, "return_temperature"] = [(stamp - 300, 31.0)]
    assert delta.native_value == 6.5
    water.samples[UNIT, "return_temperature"] = [(stamp - 14 * 60, 31.0)]
    assert delta.native_value is None
    assert delta.extra_state_attributes["reason"] == "incomparable_temperatures"


def test_activity_without_energy_never_invents_kwh(sensors):
    status = sensors["service_status_0"]
    status.coordinator.energy.activities[UNIT] = (
        Activity(UNIT, NOW - timedelta(hours=1), NOW, "dhw"),
    )
    assert status.native_value == "unavailable"
    hour = status.extra_state_attributes["timeline"][-1]
    assert hour["mode"] == "dhw" and hour["consumed"] is hour["produced"] is None


def test_sensor_metadata_and_translations(sensors):
    assert len(sensors) == len(SERVICE_SENSORS) == 25
    assert all(sensor.entity_description.state_class is None for sensor in sensors.values())
    assert len({sensor.unique_id for sensor in sensors.values()}) == 25
    root = Path(service_energy.__file__).parent
    assert (root / "strings.json").read_bytes() == (root / "translations/en.json").read_bytes()
    for file in ("strings.json", "translations/it.json"):
        translations = json.loads((root / file).read_text(encoding="utf-8"))["entity"]["sensor"]
        for desc in SERVICE_SENSORS:
            assert desc.translation_key in translations
        assert "timezone_mismatch" in translations["energy_report_status"]["state"]
        for key in ("daily_energy", "service_energy", "outside_report"):
            assert "timezone_mismatch" in translations[key]["state_attributes"]["reason"]["state"]
        assert (
            set(sensors["service_status_0"].options)
            == translations["service_energy"]["state"].keys()
        )
