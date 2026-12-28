"""Energy entities for each selected ATW unit. No commands or raw cloud attributes."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfEnergy
from homeassistant.core import callback

from .core.energy import source_kind
from .core.reports import EnergyReports
from .entity import DiagnosticEntity


def descriptions():
    result = []
    for offset, label in ((0, "oggi"), (1, "ieri")):
        for name, title in (
            ("consumed", "Energia elettrica assorbita"),
            ("produced", "Energia termica prodotta"),
            ("cop", "COP giornaliero"),
        ):
            energy = name != "cop"
            result.append(
                SensorEntityDescription(
                    key=f"report_{name}_{offset}",
                    name=f"{title} {label}",
                    icon="mdi:lightning-bolt" if name == "consumed" else "mdi:heat-pump",
                    native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR if energy else None,
                    device_class=SensorDeviceClass.ENERGY if energy else None,
                    state_class=SensorStateClass.TOTAL if energy and not offset else None,
                    suggested_display_precision=2,
                )
            )
    result.append(
        SensorEntityDescription(
            key="energy_report_status",
            name="Stato report energetico",
            icon="mdi:chart-box-outline",
        )
    )
    return result


ENERGY_SENSORS = descriptions()


class EnergySensor(DiagnosticEntity, SensorEntity):
    @property
    def _report(self):
        cache = self.coordinator.energy
        now = datetime.now(cache.zone)
        updated = cache.updated.get(self.identifier)
        if not updated or now - updated > timedelta(minutes=75):
            return None
        today = now.date()
        if updated.astimezone(cache.zone).date() != today:
            return None
        return cache.get(self.identifier, today, int(self.entity_description.key[-1]))

    @property
    def native_value(self):
        key = self.entity_description.key
        if key == "energy_report_status":
            return self.coordinator.energy.status.get(self.identifier)
        sample = self._report
        return getattr(sample, key.split("_")[1]) if sample else None

    @property
    def last_reset(self):
        if self.entity_description.state_class != SensorStateClass.TOTAL:
            return None
        sample = self._report
        if sample:
            zone = self.coordinator.energy.zone
            return datetime.combine(sample.day, time.min, tzinfo=zone).astimezone(UTC)
        return None

    @property
    def extra_state_attributes(self):
        if self.snapshot is None:
            return None
        flags = self.snapshot.capabilities
        updated = self.coordinator.energy.updated.get(self.identifier)
        attrs = {
            "source": "melcloud_home",
            "consumption_type": source_kind(flags, "Consumption"),
            "production_type": source_kind(flags, "Production"),
            "last_report": updated.isoformat() if updated else None,
        }
        if self.entity_description.key != "energy_report_status" and (sample := self._report):
            attrs["report_date"] = sample.day.isoformat()
        return attrs


def start_energy(hass, entry, coordinator):
    coordinator.energy = EnergyReports(coordinator.reader, ZoneInfo(hass.config.time_zone))
    start_reports(hass, entry, coordinator, coordinator.energy, 30, "MELCloud daily energy")


def start_reports(hass, entry, coordinator, reports, minutes, task_name):
    """Use the existing heartbeat only for scheduling. Never await inside a diagnostic poll."""
    next_due = None
    task = None
    stopped = False

    def paused():
        manager = coordinator.test_manager
        return stopped or (manager is not None and manager.active)

    async def run(now):
        await reports.refresh(dict(coordinator.data), now, paused)
        if not stopped:
            coordinator.async_update_listeners()

    @callback
    def schedule():
        nonlocal next_due, task
        now = datetime.now(UTC)
        if paused() or not coordinator.last_update_success or not coordinator.data:
            return
        if task is not None and not task.done():
            return
        if next_due and now < next_due:
            return
        next_due = now + timedelta(minutes=minutes)
        task = entry.async_create_background_task(hass, run(now), task_name)

    @callback
    def close():
        nonlocal stopped
        stopped = True
        if task is not None and not task.done():
            task.cancel()

    entry.async_on_unload(close)
    entry.async_on_unload(coordinator.async_add_listener(schedule))
    schedule()
