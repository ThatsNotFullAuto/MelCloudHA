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
                    translation_key="daily_energy",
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
            translation_key="energy_report_status",
            name="Stato report energetico",
            icon="mdi:chart-box-outline",
        )
    )
    return result


ENERGY_SENSORS = descriptions()


def cop_limits(limits):
    """Attributes exist only when the report shows whole kW samples."""
    return dict(zip(("cop_min", "cop_max"), limits)) if limits else {}


class EnergySensor(DiagnosticEntity, SensorEntity):
    @property
    def _report(self):
        """Return the usable sample, its update time and any reason for its absence."""
        cache = self.coordinator.energy
        now = datetime.now(UTC)
        today = now.astimezone(cache.zone).date()
        offset = int(self.entity_description.key[-1])
        sample = cache.get(self.identifier, today, offset)
        if sample is None:
            status = cache.status.get(self.identifier)
            reason = status if status in ("unsupported", "unavailable") else "missing_report"
            key = self.identifier, today - timedelta(days=offset)
            return None, cache.timestamps.get(key), cache.failures.get(key, reason)
        updated = cache.timestamps.get(
            (self.identifier, sample.day), cache.updated.get(self.identifier)
        )
        if (
            updated is None
            or updated.astimezone(cache.zone).date() != today
            or now - updated > timedelta(minutes=75)
        ):
            return None, updated, "stale_report"
        return sample, updated, None

    @property
    def native_value(self):
        key = self.entity_description.key
        if key == "energy_report_status":
            return self.coordinator.energy.status.get(self.identifier)
        sample, _, _ = self._report
        return getattr(sample, key.split("_")[1]) if sample else None

    @property
    def last_reset(self):
        if self.entity_description.state_class != SensorStateClass.TOTAL:
            return None
        sample, _, _ = self._report
        if sample:
            zone = self.coordinator.energy.zone
            return datetime.combine(sample.day, time.min, tzinfo=zone).astimezone(UTC)
        return None

    @property
    def extra_state_attributes(self):
        if self.snapshot is None:
            return None
        flags = self.snapshot.capabilities
        attrs = {
            "source": "melcloud_home",
            "time_zone_source": "unit" if self.snapshot.time_zone else "home_assistant",
            "consumption_type": source_kind(flags, "Consumption"),
            "production_type": source_kind(flags, "Production"),
        }
        if self.entity_description.key == "energy_report_status":
            updated = self.coordinator.energy.updated.get(self.identifier)
            attrs["last_report"] = updated.isoformat() if updated else None
            return attrs

        sample, updated, reason = self._report
        today = self.entity_description.key.endswith("_0")
        attrs["period"] = "partial" if today else "revisable"
        attrs["last_report"] = updated.isoformat() if updated else None
        if sample is None:
            attrs.update(quality="unavailable", reason=reason)
            return attrs

        quality, reason = sample.quality, sample.reason
        if today and quality == "complete":
            quality, reason = "partial", "day_in_progress"
        attrs.update(
            report_date=sample.day.isoformat(),
            method=sample.method,
            quality=quality,
            reason=reason,
            expected_hours=sample.expected_hours,
            consumed_hours=sample.consumed_hours,
            produced_hours=sample.produced_hours,
            paired_hours=sample.paired_hours,
        )
        if self.entity_description.key.startswith("report_cop_"):
            attrs.update(cop_limits(sample.cop_range))
        return attrs


def start_energy(hass, entry, coordinator):
    coordinator.energy = EnergyReports(coordinator.reader, ZoneInfo(hass.config.time_zone))
    # HA can run a background task immediately, before this function returns.
    # Restore settled evidence without joining live observations across a restart.
    coordinator.energy.water = coordinator.water
    first = datetime.now(coordinator.energy.zone).date() - timedelta(days=1)
    for identifier in coordinator.data:
        rows = coordinator.energy_history.archive.days(identifier)
        coordinator.energy.activities[identifier] = tuple(
            interval for row in rows if row.day >= first for interval in row.activities
        )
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
        nonlocal next_due
        snapshots = dict(coordinator.data)
        energy = isinstance(reports, EnergyReports)
        if energy:
            reports.updating_history = True
        try:
            await reports.refresh(snapshots, now, paused)
            if energy and not paused():
                history = coordinator.energy_history
                for (identifier, day), sample in tuple(reports.values.items()):
                    if paused():
                        return
                    if reports.timestamps.get((identifier, day)) == now and identifier in snapshots:
                        await history.record(snapshots[identifier], sample, now)
        finally:
            if energy:
                # If Collaudo interrupted a batch, do not pair the new timestamps
                # with yesterday's uncorrected row on resume. Schedule a fresh
                # batch on the next unpaused heartbeat.
                reports.updating_history = paused()
                if reports.updating_history:
                    next_due = None
        if not stopped:
            # Evaluate the statistical rules only after applying day corrections.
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
