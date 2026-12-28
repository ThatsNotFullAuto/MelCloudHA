"""Water temperatures from the ATW report. Independent source times in UTC."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTemperature

from .core.water import WATER_FIELDS, WaterReports
from .energy import start_reports
from .entity import DiagnosticEntity

WATER_SENSORS = [
    SensorEntityDescription(
        key=key,
        name=name,
        icon="mdi:thermometer-water",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
    )
    for key, name in zip(WATER_FIELDS, ("Temperatura mandata", "Temperatura ritorno"), strict=True)
]


class WaterSensor(DiagnosticEntity, SensorEntity):
    _unrecorded_attributes = frozenset({"recent_c"})

    @property
    def _samples(self):
        return self.coordinator.water.samples.get(
            (self.identifier, self.entity_description.key), []
        )

    @property
    def native_value(self):
        if self._samples:
            stamp, value = self._samples[-1]
            if 0 <= datetime.now(UTC).timestamp() - stamp <= 5400:
                return value
        return None

    @property
    def extra_state_attributes(self):
        rows = self._samples
        return {
            "sampled_at": datetime.fromtimestamp(rows[-1][0], UTC).isoformat() if rows else None,
            "report_error": self.identifier in self.coordinator.water.failed,
            "recent_c": rows,
        }


def start_water(hass, entry, coordinator):
    coordinator.water = WaterReports(coordinator.reader, ZoneInfo(hass.config.time_zone))
    start_reports(hass, entry, coordinator, coordinator.water, 10, "MELCloud water")
