"""Local period views and bounded recovery on explicit request."""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import PERCENTAGE, UnitOfEnergy

from .archive import EnergyArchive
from .core.models import DataError
from .core.periods import Tariff, period_bounds, summarize
from .energy import cop_limits
from .entity import DiagnosticEntity

PERIODS = {
    "7d": "7 giorni",
    "30d": "30 giorni",
    "month": "mese",
    "year": "anno",
    "custom": "periodo scelto",
}
HISTORY_SENSORS = [
    SensorEntityDescription(
        key="energy_archive",
        name="Archivio energia",
        icon="mdi:archive-clock",
        translation_key="energy_archive",
        device_class=SensorDeviceClass.ENUM,
        options=["available", "storage_error", "empty", "stale"],
    ),
    *[
        SensorEntityDescription(
            key=f"period_{key}",
            name=f"COP {label}",
            icon="mdi:chart-line",
            suggested_display_precision=2,
        )
        for key, label in PERIODS.items()
    ],
    SensorEntityDescription(
        key="month_consumed",
        name="Consumo mese",
        icon="mdi:lightning-bolt",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="month_produced",
        name="Produzione mese",
        icon="mdi:heat-pump",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        suggested_display_precision=2,
    ),
    SensorEntityDescription(
        key="month_coverage",
        name="Giorni completi mese",
        icon="mdi:calendar-check",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
    ),
    SensorEntityDescription(
        key="month_cost",
        name="Costo variabile mese",
        icon="mdi:cash",
        suggested_display_precision=2,
    ),
]


def parse_settings(options, today):
    """Tariffs are deliberately local. Do not copy prices into diagnostics."""
    first, last = (options.get(k, "").strip() for k in ("period_start", "period_end"))
    window = None
    if first or last:
        window = period_bounds(
            "custom", today, start=date.fromisoformat(first), end=date.fromisoformat(last)
        )
    rates = {}
    for line in options.get("energy_rates", "").splitlines():
        if line.strip():
            start, price, currency = line.split()
            rate = Tariff(date.fromisoformat(start), float(price.replace(",", ".")), currency)
            if rate.effective in rates or rate.price > 1e6 or len(rates) >= 366:
                raise DataError("Invalid tariff schedule")
            rates[rate.effective] = rate
    return window, tuple(rates.values())


class History:
    def __init__(self, hass, entry, coordinator):
        self.zone = ZoneInfo(hass.config.time_zone)
        self.archive = EnergyArchive(hass, entry.entry_id, self.zone)
        self.options = entry.options
        self.coordinator = coordinator
        self.closed = False
        self.results = {}
        self.cached = {}
        self.ignored = set()
        self._task = None
        entry.async_on_unload(self.close)

    def close(self):
        self.closed = True
        if self._task and not self._task.done():
            self._task.cancel()

    def paused(self):
        manager = self.coordinator.test_manager
        return self.closed or bool(manager and manager.active)

    async def record(self, snapshot, day, acquired):
        if self.paused():
            return
        identifier = snapshot.id
        cache = self.coordinator.energy
        flow = self.coordinator.water.samples.get((identifier, "flow_temperature"), ())
        key = identifier, day.day
        ok = await self.archive.async_record(
            snapshot,
            day,
            acquired,
            activities=cache.evidence(identifier),
            flow=flow,
            invalid_flow=self.coordinator.water.invalid_flow.get(identifier, ()),
            gaps=self.coordinator.water.gaps.get(identifier, ()),
        )
        if ok:
            self.ignored.discard(key)
        else:
            self.ignored.add(key)
        self.ignored = {
            k for k in self.ignored if (acquired.astimezone(self.zone).date() - k[1]).days <= 1
        }
        self.cached.clear()

    def recover(self, snapshot):
        """Own recovery in the config entry so unloading also cancels it."""
        unit = snapshot.id
        if "running" in self.results.values() or self.paused():
            return False
        if snapshot.time_zone and snapshot.time_zone != str(self.zone):
            return False
        entry = self.coordinator.config_entry
        self.results[unit] = "running"
        self._task = entry.async_create_background_task(
            self.coordinator.hass, self._recover(snapshot), "MELCloud historical reports"
        )
        return True

    async def _recover(self, snapshot):
        result = "unavailable"
        try:

            def paused():
                return self.paused() or snapshot.id not in self.coordinator.data

            result = await self.archive.async_backfill(
                snapshot, self.coordinator.reader, datetime.now(UTC), paused
            )
        finally:
            self.results[snapshot.id] = result
            self.cached.clear()
            if not self.closed:
                self.coordinator.async_update_listeners()

    def summary(self, unit, period, today):
        if self.archive.error:
            return None
        key = (unit, period)
        if key not in self.cached or self.cached[key][0] != today:
            try:
                window, rates = parse_settings(self.options, today)
                bounds = window if period == "custom" else period_bounds(period, today)
                value = summarize(self.archive.days(unit), *bounds, rates) if bounds else None
            except (ValueError, TypeError, AttributeError, OverflowError):
                value = None
            self.cached[key] = (today, value)
        return self.cached[key][1]

    def status(self, unit, now):
        today = now.astimezone(self.zone).date()
        if self.archive.error:
            return "storage_error", None
        rows = self.archive.days(unit)
        if not rows:
            return "empty", None
        latest = rows[-1]
        failed = not self.coordinator.last_update_success
        failed |= any(key[0] == unit for key in self.coordinator.energy.failures)
        failed |= any(key[0] == unit for key in self.ignored)
        failed |= self.coordinator.energy.status.get(unit) in {"unsupported", "timezone_mismatch"}
        if failed or latest.day != today or now - latest.acquired_at > timedelta(minutes=75):
            return "stale", latest
        return "available", latest


class HistorySensor(DiagnosticEntity, SensorEntity):
    @property
    def available(self):
        # A failed cloud poll must not hide a readable local archive.
        return self.identifier in self.coordinator.data

    @property
    def _summary(self):
        history = self.coordinator.energy_history
        key = self.entity_description.key
        period = key.removeprefix("period_") if key.startswith("period_") else "month"
        return history.summary(self.identifier, period, datetime.now(history.zone).date())

    @property
    def native_value(self):
        key = self.entity_description.key
        if key == "energy_archive":
            return self.coordinator.energy_history.status(self.identifier, datetime.now(UTC))[0]
        summary = self._summary
        if summary is None:
            return None
        return (
            summary.cop
            if key.startswith("period_")
            else getattr(summary, key.removeprefix("month_"))
        )

    @property
    def native_unit_of_measurement(self):
        if self.entity_description.key == "month_cost":
            return self._summary.currency if self._summary else None
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self):
        history = self.coordinator.energy_history
        now = datetime.now(UTC)
        status, last = history.status(self.identifier, now)
        attrs = {
            "source": "melcloud_home",
            "archive_status": status,
            "last_acquisition": last.acquired_at.isoformat() if last else None,
            "age_minutes": int((now - last.acquired_at).total_seconds() // 60) if last else None,
        }
        if self.entity_description.key == "energy_archive":
            first = history.archive.first_day(self.identifier)
            attrs.update(
                first_day=first.isoformat() if first else None,
                recovery=history.results.get(self.identifier, "idle"),
            )
        elif summary := self._summary:
            attrs.update(
                start=summary.start.isoformat(),
                end=summary.end.isoformat(),
                expected_days=summary.expected_days,
                available_days=summary.available_days,
                complete_days=summary.complete_days,
                paired_days=summary.paired_days,
                quality=summary.quality,
                coverage=summary.coverage,
                consumed=summary.consumed,
                produced=summary.produced,
                paired_consumed=summary.paired_consumed,
                paired_produced=summary.paired_produced,
                cost=summary.cost,
                currency=summary.currency,
                cost_quality=summary.cost_quality,
                priced_days=summary.priced_days,
            )
            if self.entity_description.key.startswith("period_"):
                attrs.update(cop_limits(summary.cop_range))
            for service in ("heating", "dhw"):
                row = getattr(summary, service)
                for metric in ("consumed", "produced", "cop", "method"):
                    attrs[f"{service}_{metric}"] = getattr(row, metric)
        return attrs
