"""Evaluate read-only indications separately from the durable Mitsubishi fault log."""

import hashlib
from dataclasses import asdict
from datetime import UTC, datetime

from homeassistant.components import persistent_notification
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription

from .const import DOMAIN
from .core.rules import RULES, RULES_VERSION, ActivityTracker, EventTracker, RuleSettings, evaluate
from .entity import DiagnosticEntity

LABELS = {
    "cop_heating": "Calo COP riscaldamento",
    "cop_dhw": "Calo COP ACS",
    "dhw_cycles": "Ricariche ACS",
    "short_activity": "Attività brevi",
    "data_gap": "Continuità dati",
}
EN_LABELS = dict(
    zip(
        RULES,
        ("Heating COP drop", "DHW COP drop", "DHW cycles", "Short activity", "Data continuity"),
        strict=True,
    )
)
RULE_SENSORS = [
    SensorEntityDescription(
        key=f"rule_{rule}",
        translation_key=f"rule_{rule}",
        name=LABELS[rule],
        device_class=SensorDeviceClass.ENUM,
        icon="mdi:chart-timeline-variant",
        options=["suspended", "clear", "alert"],
    )
    for rule in RULES
]


def thresholds(options):
    return RuleSettings(**{k: options[k] for k in asdict(RuleSettings()) if k in options})


class Insights:
    """No additional polling. Consume one continuous sequence of snapshots per unit."""

    def __init__(self, coordinator, options):
        self.coordinator = coordinator
        self.tracker = ActivityTracker()
        self.events = EventTracker()
        self.results = {}
        self.open_ids = set()
        self.enabled = options.get("rule_notifications") is True
        try:
            self.settings = thresholds(options)
        except (ValueError, TypeError, OverflowError):
            self.enabled = False
            self.settings = RuleSettings()
        self.paused = False

    def pause_changed(self):
        if self.paused != self.coordinator.energy_history.paused():
            self.coordinator.async_update_listeners()

    def refresh(self):
        self.update(datetime.now(UTC))

    def update(self, now):
        runtime = self.coordinator
        history = runtime.energy_history
        energy = runtime.energy
        self.paused = history.paused()
        for unit in self.results.keys() - runtime.data.keys():
            self.tracker.clear(unit)
            del self.results[unit]
        for unit, snapshot in runtime.data.items():
            failed = not runtime.last_update_success
            if failed or self.paused:
                self.tracker.clear(unit)
            else:
                self.tracker.observe(snapshot)
            # Water and heartbeat listeners can run during any archive write.
            # Keep the last published evaluation until the batch is consistent.
            if energy.updating_history and not self.paused and not failed:
                continue
            ignored = any(key[0] == unit for key in history.ignored)
            results = evaluate(
                unit,
                () if history.archive.error else history.archive.days(unit),
                self.tracker,
                now,
                history.zone,
                last_report_at=energy.updated.get(unit),
                report_supported=energy.status.get(unit) != "unsupported",
                report_failed=ignored or any(key[0] == unit for key in energy.failures),
                snapshot_failed=failed,
                paused=self.paused,
                settings=self.settings,
            )
            self.results[unit] = {r.rule: r for r in results}
            for event in self.events.update(
                unit, results, now, enabled=self.enabled, settings=self.settings
            ):
                self._notify(event)

    def _notify(self, event):
        runtime = self.coordinator
        token = hashlib.sha256(
            f"{runtime.config_entry.entry_id}:{event.unit}".encode()
        ).hexdigest()[:16]
        key = f"{DOMAIN}_rule_{token}_{event.rule}"
        if event.kind == "opened":
            italian = runtime.hass.config.language == "it"
            message = (
                event.result.check
                if italian
                else "Check the sensor evidence, time window and coverage."
            )
            title = LABELS[event.rule] if italian else EN_LABELS[event.rule]
            persistent_notification.async_create(
                runtime.hass, f"{message}\n\n{event.result.reason}", f"MELCloud · {title}", key
            )
            self.open_ids.add(key)
        else:
            persistent_notification.async_dismiss(runtime.hass, key)
            self.open_ids.discard(key)

    def close(self):
        for key in self.open_ids:
            persistent_notification.async_dismiss(self.coordinator.hass, key)
        self.open_ids.clear()


class RuleSensor(DiagnosticEntity, SensorEntity):
    _unrecorded_attributes = frozenset({"evidence", "start", "end", "last_success"})

    @property
    def available(self):
        # The data continuity alert must remain visible during a cloud outage.
        return self.identifier in self.coordinator.data

    @property
    def _result(self):
        key = self.entity_description.key.removeprefix("rule_")
        return self.coordinator.insights.results.get(self.identifier, {}).get(key)

    @property
    def native_value(self):
        return result.state if (result := self._result) else None

    @property
    def extra_state_attributes(self):
        if result := self._result:
            attrs = {"rules_version": RULES_VERSION, **result.as_dict()}
            if result.rule == "data_gap":
                # The last accepted unit snapshot stays in coordinator.data on failure.
                snapshot = self.snapshot
                attrs["last_success"] = snapshot.observed_at.isoformat() if snapshot else None
            return attrs
        return None
