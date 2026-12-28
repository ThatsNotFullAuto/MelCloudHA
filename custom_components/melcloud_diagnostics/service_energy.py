"""Daily attribution and temperature readings for one selected ATW unit."""

from datetime import UTC, datetime, timedelta

from homeassistant.components.sensor import SensorDeviceClass, SensorEntityDescription
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfTemperature

from .core.balance import daily_balance
from .core.energy import DayEnergy, rounding_range, source_kind, whole_kw_samples
from .energy import EnergySensor, cop_limits


def descriptions():
    # These are views of the same kWh as the total meter. No long-term statistics.
    sensors = [
        SensorEntityDescription(
            key="water_delta_t",
            name="ΔT mandata e ritorno",
            translation_key="water_delta_t",
            icon="mdi:thermometer-water",
            native_unit_of_measurement=UnitOfTemperature.KELVIN,
            device_class=SensorDeviceClass.TEMPERATURE_DELTA,
            suggested_display_precision=1,
        )
    ]
    for offset, label in ((0, "oggi"), (1, "ieri")):
        for service, title in (
            ("heating", "Riscaldamento"),
            ("dhw", "ACS"),
            ("residual", "Residuo"),
        ):
            for field, name in (("consumed", "energia elettrica"), ("produced", "energia termica")):
                sensors.append(
                    SensorEntityDescription(
                        key=f"service_{service}_{field}_{offset}",
                        name=f"{title} {name} {label}",
                        translation_key="service_energy",
                        icon="mdi:lightning-bolt" if field == "consumed" else "mdi:heat-pump",
                        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                        device_class=SensorDeviceClass.ENERGY,
                        suggested_display_precision=2,
                    )
                )
            if service != "residual":
                sensors.append(
                    SensorEntityDescription(
                        key=f"service_{service}_cop_{offset}",
                        name=f"COP {title} {label}",
                        translation_key="service_energy",
                        icon="mdi:heat-pump",
                        suggested_display_precision=2,
                    )
                )
        sensors.extend(
            [
                SensorEntityDescription(
                    key=f"service_coverage_{offset}",
                    name=f"Copertura elettrica per servizio {label}",
                    translation_key="service_energy",
                    icon="mdi:chart-donut",
                    native_unit_of_measurement=PERCENTAGE,
                    suggested_display_precision=1,
                ),
                SensorEntityDescription(
                    key=f"service_mixed_hours_{offset}",
                    name=f"Ore miste {label}",
                    translation_key="service_energy",
                    icon="mdi:clock-outline",
                ),
                SensorEntityDescription(
                    key=f"service_status_{offset}",
                    name=f"Attribuzione per servizio {label}",
                    translation_key="service_energy",
                    icon="mdi:chart-timeline-variant",
                    device_class=SensorDeviceClass.ENUM,
                    options=["direct", "estimated", "partial", "unavailable"],
                ),
                SensorEntityDescription(
                    key=f"outside_temperature_{offset}",
                    name=f"Ultima temperatura esterna {label}",
                    translation_key="outside_report",
                    icon="mdi:thermometer",
                    native_unit_of_measurement=UnitOfTemperature.CELSIUS,
                    device_class=SensorDeviceClass.TEMPERATURE,
                    suggested_display_precision=1,
                ),
            ]
        )
    return sensors


SERVICE_SENSORS = descriptions()


def _status(balance):
    if balance is None:
        return "unavailable"
    methods = {balance.heating.method, balance.dhw.method}
    if methods == {"unavailable"}:
        return "unavailable"
    if len(methods) != 1 or balance.coverage != 100:
        return "partial"
    return balance.heating.method


def _timeline(hours):
    # Only public fields. The activity object also carries the unit identifier.
    return [
        {
            "start": hour.start.isoformat(),
            "end": hour.end.isoformat(),
            "mode": hour.mode,
            "seconds": hour.seconds,
            "consumed": hour.consumed,
            "produced": hour.produced,
            "standby_included": hour.standby_included,
            "source": hour.source,
            "quality": hour.quality,
        }
        for hour in hours
    ]


def _outside(sample):
    """Keep the chart's own timestamps and ignore future points in a daily report."""
    now = datetime.now(UTC).timestamp()
    return tuple(row for row in sample.outside if row[0] <= now)


class ServiceSensor(EnergySensor):
    """Use the same per-day freshness checks as the aggregate energy sensors."""

    _unrecorded_attributes = frozenset({"timeline", "inventory", "recent_c"})

    def _balance(self):
        cache = self.coordinator.energy
        today = datetime.now(cache.zone).date()
        return cache.balance(self.identifier, today, int(self.entity_description.key[-1]))

    @property
    def native_value(self):
        key = self.entity_description.key
        if key == "water_delta_t":
            return self.coordinator.water.delta_t(self.identifier, datetime.now(UTC))

        sample, _, _ = self._report
        if key.startswith("outside_temperature_"):
            rows = _outside(sample) if sample else ()
            return rows[-1][1] if rows else None
        balance = self._balance() if sample else None
        if key.startswith("service_status_"):
            return _status(balance)
        if balance is None:
            return None
        field = key.removeprefix("service_")[:-2]
        if field == "mixed_hours":
            return sum(hour.mode == "mixed" for hour in balance.timeline)
        if field.startswith(("heating_", "dhw_")):
            service, metric = field.split("_")
            return getattr(getattr(balance, service), metric)
        return getattr(balance, field)

    @property
    def extra_state_attributes(self):
        if self.snapshot is None:
            return None
        key = self.entity_description.key
        if key == "water_delta_t":
            water = self.coordinator.water
            attrs = {"source": "melcloud_home", "report_error": self.identifier in water.failed}
            for field in ("flow_temperature", "return_temperature"):
                samples = water.samples.get((self.identifier, field))
                if samples:
                    attrs[f"{field}_at"] = datetime.fromtimestamp(samples[-1][0], UTC).isoformat()
            if self.native_value is None:
                attrs["reason"] = (
                    "unavailable" if attrs["report_error"] else "incomparable_temperatures"
                )
            return attrs

        sample, updated, reason = self._report
        attrs = {
            "source": "melcloud_home",
            "period": "partial" if key.endswith("_0") else "revisable",
            "last_report": updated.isoformat() if updated else None,
            "reason": reason,
        }
        if sample is None:
            if key.startswith("service_status_") and reason != "timezone_mismatch":
                cache = self.coordinator.energy
                now = datetime.now(UTC)
                day = now.astimezone(cache.zone).date() - timedelta(days=int(key[-1]))
                evidence = cache.evidence(self.identifier)
                if evidence:
                    empty = DayEnergy(day, None, None, method="unpaired")
                    slots = daily_balance(
                        self.identifier, empty, cache.zone, evidence, now=now
                    ).timeline
                    attrs.update(report_date=day.isoformat(), timeline=_timeline(slots))
            return attrs
        attrs["report_date"] = sample.day.isoformat()
        if key.startswith("outside_temperature_"):
            rows = _outside(sample)
            if rows:
                attrs["sampled_at"] = datetime.fromtimestamp(rows[-1][0], UTC).isoformat()
                attrs["recent_c"] = rows
            else:
                attrs["reason"] = "missing_outside"
            return attrs

        balance = self._balance()
        if balance is None:
            attrs["reason"] = "missing_balance"
            return attrs
        attrs["reason"] = balance.reason
        attrs["coverage"] = balance.coverage
        if key.startswith("service_coverage_") and balance.coverage is None:
            attrs["reason"] = balance.reason or "zero_consumption"
        if key.startswith("service_status_"):
            attrs.update(
                timeline=_timeline(balance.timeline),
                inventory=sample.inventory,
                unknown_hours=sum(hour.mode == "unknown" for hour in balance.timeline),
                mixed_hours=sum(hour.mode == "mixed" for hour in balance.timeline),
                expected_hours=sample.expected_hours,
                heating_method=balance.heating.method,
                dhw_method=balance.dhw.method,
            )
        if key.startswith(("service_heating_", "service_dhw_")):
            service = getattr(balance, key.split("_")[1])
            flags = self.snapshot.capabilities
            attrs.update(
                method=service.method,
                reason=service.reason,
                hours=service.hours,
                standby_included=service.standby_included,
                consumption_type=service.consumption_type
                if service.method == "direct"
                else source_kind(flags, "Consumption"),
                production_type=service.production_type
                if service.method == "direct"
                else source_kind(flags, "Production"),
            )
            if (
                "_cop_" in key
                and service.method == "estimated"
                and service.cop is not None
                and whole_kw_samples(sample.hours)
            ):
                attrs.update(
                    cop_limits(rounding_range(service.consumed, service.produced, service.hours))
                )
        return attrs
