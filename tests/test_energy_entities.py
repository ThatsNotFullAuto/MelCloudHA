"""Exercise Home Assistant energy entity attributes, calendar reset and identifiers."""

import json
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import SensorStateClass

from custom_components.melcloud_diagnostics import energy
from custom_components.melcloud_diagnostics.core.energy import DayEnergy, EnergyHour
from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.energy import ENERGY_SENSORS, EnergySensor

from .conftest import UNIT


def test_energy_native_attributes_and_rollover(raw_unit):
    now = datetime.now(UTC)
    zone = ZoneInfo("Europe/Rome")
    today = now.astimezone(zone).date()
    yesterday = today - timedelta(days=1)
    raw_unit["capabilities"]["hasEstimatedEnergyConsumption"] = True
    coordinator = MagicMock()
    coordinator.data = {UNIT: Snapshot.parse(raw_unit, now)}
    reports = coordinator.energy = EnergyReports(None, zone)
    reports.updated[UNIT] = now
    reports.values[UNIT, today] = DayEnergy(today, 2.5, 10.0)
    reports.values[UNIT, yesterday] = DayEnergy(yesterday, 7.5, 18.0)
    sensors = {desc.key: EnergySensor(coordinator, UNIT, desc) for desc in ENERGY_SENSORS}
    assert {sensor.unique_id for sensor in sensors.values()} == {
        f"{UNIT}_report_consumed_0",
        f"{UNIT}_report_consumed_1",
        f"{UNIT}_report_produced_0",
        f"{UNIT}_report_produced_1",
        f"{UNIT}_report_cop_0",
        f"{UNIT}_report_cop_1",
        f"{UNIT}_energy_report_status",
    }
    meter = sensors["report_consumed_0"]
    assert meter.native_value == 2.5
    assert meter.entity_description.state_class == SensorStateClass.TOTAL
    assert meter.last_reset == datetime.combine(today, time.min, tzinfo=zone).astimezone(UTC)
    assert meter.extra_state_attributes["consumption_type"] == "estimated"
    assert meter.extra_state_attributes["last_report"] == now.isoformat()
    assert meter.extra_state_attributes["report_date"] == today.isoformat()
    assert meter.extra_state_attributes["quality"] == "partial"
    assert meter.extra_state_attributes["reason"] == "day_in_progress"
    assert meter.extra_state_attributes["period"] == "partial"
    assert UNIT not in str(meter.extra_state_attributes)
    assert sensors["report_cop_0"].native_value == 4.0
    assert sensors["report_consumed_1"].native_value == 7.5
    assert sensors["report_consumed_1"].last_reset is None
    assert sensors["report_cop_1"].extra_state_attributes["period"] == "revisable"
    assert sensors["report_cop_1"].extra_state_attributes["quality"] == "complete"
    reports.updated[UNIT] = now - timedelta(days=1)
    assert meter.native_value is None
    assert meter.last_reset is None
    assert meter.extra_state_attributes["reason"] == "stale_report"


def test_daily_coverage_and_independent_updates(raw_unit, monkeypatch):
    now = datetime(2026, 10, 26, 12, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(energy, "datetime", Clock)
    coordinator = MagicMock()
    coordinator.data = {UNIT: Snapshot.parse(raw_unit, now)}
    reports = coordinator.energy = EnergyReports(None, ZoneInfo("Europe/Rome"))
    today = now.date()
    yesterday = today - timedelta(days=1)
    reports.updated[UNIT] = now
    reports.timestamps[UNIT, today] = now
    reports.timestamps[UNIT, yesterday] = now - timedelta(minutes=15)
    reports.values[UNIT, today] = DayEnergy(today, 19.08, 31.38)
    reports.values[UNIT, yesterday] = DayEnergy(
        yesterday,
        1.2,
        3.6,
        method="unpaired",
        hours=(
            EnergyHour(datetime(2026, 10, 25, 9, tzinfo=UTC), 1.2, None),
            EnergyHour(datetime(2026, 10, 25, 16, tzinfo=UTC), None, 3.6),
        ),
        expected_hours=25,
        anomalies=("unaligned_hours",),
    )
    sensors = {desc.key: EnergySensor(coordinator, UNIT, desc) for desc in ENERGY_SENSORS}
    assert sensors["report_cop_0"].native_value == 31.38 / 19.08
    assert sensors["report_consumed_1"].native_value == 1.2
    assert sensors["report_produced_1"].native_value == 3.6
    cop = sensors["report_cop_1"]
    assert cop.native_value is None
    attrs = cop.extra_state_attributes
    assert attrs["last_report"] == reports.timestamps[UNIT, yesterday].isoformat()
    assert attrs["report_date"] == yesterday.isoformat()
    assert attrs["method"] == "unpaired"
    assert attrs["quality"] == "unavailable"
    assert attrs["reason"] == "unaligned_hours"
    assert attrs["expected_hours"] == 25
    assert attrs["consumed_hours"] == attrs["produced_hours"] == 1
    assert attrs["paired_hours"] == 0

    reports.timestamps[UNIT, yesterday] = now - timedelta(minutes=76)
    assert sensors["report_consumed_1"].native_value is None
    assert cop.extra_state_attributes["reason"] == "stale_report"
    assert sensors["report_consumed_0"].native_value == 19.08


def test_daily_attribute_translations():
    root = Path(energy.__file__).parent
    expected = {
        "quality": {"complete", "partial", "unavailable", "anomalous"},
        "method": {"totals", "hourly", "unpaired"},
        "period": {"partial", "revisable"},
        "reason": {"unaligned_hours", "day_in_progress", "zero_consumption"},
    }
    for path in (root / "strings.json", root / "translations/it.json"):
        translations = json.loads(path.read_text(encoding="utf-8"))["entity"]["sensor"]
        for desc in ENERGY_SENSORS:
            assert desc.translation_key in translations
        attrs = translations["daily_energy"]["state_attributes"]
        for attribute, values in expected.items():
            assert values <= attrs[attribute]["state"].keys()
