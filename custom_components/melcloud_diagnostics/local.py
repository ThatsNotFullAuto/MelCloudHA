"""Experimental read-only adapter for explicitly selected HA energy sensors."""

from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta

from homeassistant.components.sensor import SensorEntity, SensorEntityDescription
from homeassistant.core import callback, valid_entity_id
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change

from .const import DOMAIN
from .core.local_energy import DIRECTIONS, SERVICES, EnergyHistory, EnergyReading, select_energy
from .core.models import number, timestamp
from .core.telemetry import Availability, Observation, Source, Validation
from .entity import DiagnosticEntity

OPTION = "local_meters"
SCOPES = {"unknown": None, "included": True, "excluded": False}
TITLES = {"total": "totale", "heating": "riscaldamento", "dhw": "ACS"}


def check_mapping(config):
    if not isinstance(config, Mapping):
        return False
    ids = tuple(config.get(k) for k in DIRECTIONS)
    return (
        all(isinstance(k, str) and k.startswith("sensor.") and valid_entity_id(k) for k in ids)
        and ids[0] != ids[1]
        and type(config.get("prefer_local")) is bool
        and config.get("cloud_scope") in tuple(SCOPES)
    )


def other_meter_ids(hass, entry):
    """Reserve inputs across accounts, including entries not yet loaded after a restore."""
    registry = getattr(hass, "config_entries", None)
    if entry is None or registry is None:
        return set()
    used = set()
    for other in registry.async_entries(DOMAIN):
        if other.entry_id == entry.entry_id:
            continue
        configured = other.options.get(OPTION)
        if isinstance(configured, Mapping):
            for pair in configured.values():
                if check_mapping(pair):
                    used.update(pair[direction] for direction in DIRECTIONS)
    return used


def reading(state, unit, service, direction):
    """Do not infer the period, metering point, reset or source time from HA state."""
    if state is None or state.state in ("unknown", "unavailable"):
        return None
    attrs = state.attributes
    try:
        instance = attrs["source_instance"]
        if (
            not isinstance(instance, str)
            or not instance.strip()
            or len(instance) > 128
            or attrs.get("unit_id", unit) != unit
            or attrs.get("source") != Source.ESPHOME
            or attrs["service"] != service
            or attrs["direction"] != direction
            or attrs.get("state_class") == "total_increasing"
        ):
            return None
        observation = Observation(
            unit_id=unit,
            parameter=direction,
            value=number(state.state),
            unit=attrs["unit_of_measurement"],
            acquired_at=state.last_updated,
            origin_at=timestamp(attrs["origin_at"]),
            source=Source.ESPHOME,
            source_instance=instance,
            availability=Availability.AVAILABLE,
            validation=Validation.STRUCTURAL,
        )
        return EnergyReading(
            observation,
            service,
            timestamp(attrs["period_start"]),
            timestamp(attrs["period_end"]),
            attrs["point"],
            attrs["auxiliaries"],
            attrs["energy_kind"],
            interval_type=attrs["interval_type"],
            reset=attrs["reset"],
            uncertainty_kwh=attrs.get("uncertainty_kwh"),
        )
    except (ValueError, KeyError, TypeError, OverflowError, AttributeError):
        return None


class LocalMeters:
    """One bounded sequence per enabled mapping. Recorder can retain source changes."""

    def __init__(self, runtime, options):
        self.runtime = runtime
        self.mappings = {}
        self.history = EnergyHistory()
        self._cloud = {}
        configured = options.get(OPTION, {})
        entry = getattr(runtime, "config_entry", None)
        data = entry.data if entry is not None else None
        units = data.get("unit_ids") if isinstance(data, Mapping) else None
        for unit in units if isinstance(units, (list, tuple)) else runtime.data:
            for service in SERVICES:
                config = (
                    configured.get(f"{unit}_{service}") if isinstance(configured, Mapping) else None
                )
                if check_mapping(config):
                    self.mappings[unit, service] = config
        # Refuse ambiguous associations even if options were restored manually.
        used = Counter(m[k] for m in self.mappings.values() for k in DIRECTIONS)
        if used:
            used.update(other_meter_ids(runtime.hass, entry))
        self.mappings = {
            key: m for key, m in self.mappings.items() if all(used[m[k]] == 1 for k in DIRECTIONS)
        }

    def refresh(self):
        self.update(datetime.now(UTC))

    def update(self, now, target=None):
        history = self.runtime.energy_history
        if not self.mappings or history.paused():
            return
        day = now.astimezone(history.zone).date() - timedelta(days=1)
        for (unit, service), config in self.mappings.items():
            if target is not None and (unit, service) != target:
                continue
            if unit not in self.runtime.data:
                continue
            reports = self.runtime.energy
            cloud_available = (
                self.runtime.last_update_success
                and reports.status.get(unit)
                not in ("unsupported", "timezone_mismatch", "unavailable")
                and (unit, day) not in reports.failures
                and (unit, day) not in history.ignored
                and not history.archive.error
            )
            # Freeze only a confirmed cloud pair while the next batch settles.
            # Independent local inputs can be corrected or revoked at any time.
            cloud = self._cloud.get(unit)
            if not cloud_available or (cloud is not None and cloud.day != day):
                self._cloud.pop(unit, None)
                cloud = None
            if cloud_available and not reports.updating_history:
                rows = history.archive.days(unit)
                cloud = next((row for row in reversed(rows) if row.day == day), None)
                self._cloud[unit] = cloud
            inputs = []
            for direction in DIRECTIONS:
                state = self.runtime.hass.states.get(config[direction])
                if sample := reading(state, unit, service, direction):
                    inputs.append(sample)
            self.history.record(
                select_energy(
                    unit,
                    day,
                    history.zone,
                    service,
                    now=now,
                    local=inputs,
                    cloud=cloud,
                    prefer_local=config["prefer_local"],
                    cloud_auxiliaries=SCOPES[config["cloud_scope"]],
                )
            )


class SelectedCOP(DiagnosticEntity, SensorEntity):
    """A distinct sensor so changing source never rewrites the MELCloud series."""

    _unrecorded_attributes = frozenset({"local", "cloud"})

    def __init__(self, coordinator, unit, service):
        self.service = service
        self._target = (unit, service)
        super().__init__(
            coordinator,
            unit,
            SensorEntityDescription(
                key=f"selected_cop_{service}",
                name=f"COP {TITLES[service]} ieri per fonte",
                icon="mdi:compare-horizontal",
                suggested_display_precision=2,
                translation_key=f"selected_cop_{service}",
            ),
        )

    async def async_added_to_hass(self):
        """Local corrections and midnight must work even when cloud polls keep failing."""
        await super().async_added_to_hass()
        meters = self.coordinator.meters
        mapping = meters.mappings[self._target]
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [mapping[k] for k in DIRECTIONS], self._local_changed
            )
        )
        self.async_on_remove(
            async_track_time_change(self.hass, self._local_changed, hour=0, minute=0, second=0)
        )
        meters.update(datetime.now(UTC), self._target)

    @callback
    def _local_changed(self, event_or_time):
        # Do not cascade into coordinator listeners that schedule cloud reports.
        if self.hass is not None and not self.coordinator.energy_history.paused():
            self._handle_coordinator_update()

    @callback
    def _handle_coordinator_update(self):
        self.coordinator.meters.update(datetime.now(UTC), self._target)
        self.async_write_ha_state()

    @property
    def available(self):
        return self.identifier in self.coordinator.data

    @property
    def _latest(self):
        history = self.coordinator.energy_history
        if history.paused():
            return None
        rows = self.coordinator.meters.history.records(self.identifier, self.service)
        if rows and rows[-1].day == datetime.now(history.zone).date() - timedelta(days=1):
            return rows[-1]
        return None

    @property
    def native_value(self):
        return row.cop if (row := self._latest) else None

    @property
    def extra_state_attributes(self):
        if row := self._latest:
            return row.as_dict()
        return {"reason": "paused" if self.coordinator.energy_history.paused() else "awaiting_data"}
