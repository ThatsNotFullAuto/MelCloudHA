"""Exercise Home Assistant energy entity attributes, calendar reset and identifiers."""

from datetime import UTC, datetime, time, timedelta
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import SensorStateClass

from custom_components.melcloud_diagnostics.core.energy import DayEnergy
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
    sensors = {
        desc.key: EnergySensor(coordinator, UNIT, desc) for desc in ENERGY_SENSORS
    }
    assert len({sensor.unique_id for sensor in sensors.values()}) == 7
    meter = sensors["report_consumed_0"]
    assert meter.native_value == 2.5
    assert meter.entity_description.state_class == SensorStateClass.TOTAL
    assert meter.last_reset == datetime.combine(today, time.min, tzinfo=zone).astimezone(UTC)
    assert meter.extra_state_attributes["consumption_type"] == "estimated"
    assert UNIT not in str(meter.extra_state_attributes)
    assert sensors["report_cop_0"].native_value == 4.0
    assert sensors["report_consumed_1"].native_value == 7.5
    assert sensors["report_consumed_1"].last_reset is None
    reports.updated[UNIT] = now - timedelta(days=1)
    assert meter.native_value is None
    assert meter.last_reset is None
