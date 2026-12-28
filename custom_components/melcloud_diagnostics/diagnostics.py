"""Project the journal and current cloud readings onto the shareable HA report."""

import time
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib.metadata import version
from platform import python_version
from uuid import UUID, uuid4

from .const import DOMAIN, VERSION
from .core.cloud_telemetry import TEMPERATURE_FIELDS, cloud_observations
from .core.control import FIELDS
from .core.journal import OBSERVED, WATCHED
from .core.models import boolean, timestamp
from .core.telemetry import FTCGeneration, Validation
from .core.test_privacy import CAPABILITIES, safe_code, safe_value
from .support import PROBLEM_LABELS, support_envelope
from .test_manager import ERROR_NAMES

_COMMAND_STATES = (
    "pending",
    "cancelled_before_send",
    "outcome_unknown",
    "accepted_unverified",
    "observed_requested_value",
)
_OPERATIONS = ("account_context", "unit_snapshot", "error_history", "setpoint_write")
_OUTCOMES = ("success", "error", "cancelled")
_COUNTERS = frozenset(f"{op}:{status}" for op in _OPERATIONS for status in _OUTCOMES)
_ERRORS = ERROR_NAMES | {"OSError", "PermissionError", "HistoryUnsupported", "ControlError"}


def _known(value, allowed, default=None):
    return value if isinstance(value, str) and value in allowed else default


def _count(value):
    return value if type(value) is int and value >= 0 else None


def _time(value):
    """Re-encode timestamps, including those from older, less strict journals."""
    if isinstance(value, datetime):
        value = value.isoformat()
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        return timestamp(value).isoformat()
    except (ValueError, OverflowError):
        return None


def _value(key, raw):
    if isinstance(raw, int) and abs(raw) >= 10000:
        return None
    value = safe_value(key, raw, export_values=True)
    # Schema 1 preserves numeric strings in snapshots, after strict validation.
    if value is not None and key in TEMPERATURE_FIELDS and isinstance(raw, str):
        return raw if raw.isascii() else None
    return value


def _settings(raw):
    return {key: _value(key, raw[key]) for key in OBSERVED if key in raw}


def _fault(item):
    code = safe_code(item.get("errorCode"))
    started = _time(item.get("timestamp"))
    if code is None or started is None:
        return None
    return {
        "timestamp": started,
        "errorCode": code,
        "clearedTimestamp": _time(item.get("clearedTimestamp")),
    }


def _observation(item, identifier):
    if item.get("unit_id") != identifier:
        return None
    kind = item.get("type")
    event = {
        "type": kind,
        "observed_at": _time(item.get("observed_at")),
        "source": _known(item.get("source"), ("melcloud_home",)),
    }
    if kind == "cloud_fault_added":
        fault = _fault(item)
        return {**event, **fault} if fault else None
    if kind == "active_fault":
        event["code"] = safe_code(item.get("code"))
    elif kind == "setting_changed" and (key := _known(item.get("field"), WATCHED)):
        event.update(field=key, old=_value(key, item.get("old")), new=_value(key, item.get("new")))
    else:
        return None
    if isinstance(snapshot := item.get("snapshot"), dict):
        event["snapshot"] = {
            **_settings(snapshot),
            "is_in_error": boolean(snapshot.get("is_in_error")),
        }
    return event


def _current(snapshot, now):
    # Sanitize before deriving normalized facts so both views use the same policy.
    settings = _settings(snapshot.settings)
    clean = replace(
        snapshot,
        settings=settings,
        rssi=_value("rssi", snapshot.rssi),
        connected=boolean(snapshot.connected),
        in_error=boolean(snapshot.in_error),
    )
    facts = []
    for fact in cloud_observations(clean):
        if (
            fact.value is None
            and fact.parameter in settings
            and snapshot.settings[fact.parameter] is not None
        ):
            fact = replace(fact, validation=Validation.INVALID)
        # Three missed polls is a software freshness policy.
        facts.append(fact.at(now, timedelta(seconds=180)).export())
    return {
        "normalized_telemetry": facts,
        "current_observation": {
            "observed_at": clean.observed_at.isoformat(),
            "source": "melcloud_home",
            "connected": clean.connected,
            "in_error": clean.in_error,
            "ftc_model": FTCGeneration.from_declared(clean.ftc_model).value,
            "settings": settings,
            "capabilities": {
                key: boolean(clean.capabilities.get(key))
                if key.startswith("has")
                else _value(key, clean.capabilities.get(key))
                for key in CAPABILITIES
            },
        },
    }


def _commands(records, aliases):
    for item in records:
        field = _known(item.get("field"), FIELDS)
        identifier = item.get("unit_id")
        if field and isinstance(identifier, str):
            yield {
                "unit_id": aliases.get(identifier, "unknown"),
                "at": _time(item.get("at")),
                "field": field,
                "old": _value(field, item.get("old")),
                "requested": _value(field, item.get("requested")),
                "status": _known(item.get("status"), _COMMAND_STATES, "unknown"),
            }


def _error(record):
    if not isinstance(record, dict):
        return None
    result = {
        "at": _time(record.get("at")),
        "type": _known(record.get("type"), _ERRORS, "UnexpectedError"),
    }
    if phase := _known(record.get("phase"), ("storage", "history", "snapshot")):
        result["phase"] = phase
    return result


def _transport(health):
    data = health.export()
    recent = []
    for item in data.get("recent_requests", []):
        if item.get("operation") not in _OPERATIONS or item.get("status") not in _OUTCOMES:
            continue
        duration = item.get("duration_ms")
        row = {
            "at": _time(item.get("at")),
            "operation": item["operation"],
            "status": item["status"],
            "duration_ms": duration
            if type(duration) in (float, int) and 0 <= duration < float("inf")
            else None,
        }
        if "error_type" in item:
            row["error_type"] = _known(item["error_type"], _ERRORS, "UnexpectedError")
        recent.append(row)
    return {
        "started_at": _time(data.get("started_at")),
        "recent_requests": recent,
        "counters": {
            key: count
            for key, count in data.get("counters", {}).items()
            if key in _COUNTERS and _count(count) is not None
        },
        "last_http_status": {
            key: status
            for key, status in data.get("last_http_status", {}).items()
            if key in _OPERATIONS and type(status) is int and 100 <= status <= 599
        },
    }


def _support(coordinator, aliases):
    result = support_envelope(coordinator)
    result["problem_category"] = _known(result["problem_category"], PROBLEM_LABELS, "not_specified")
    result["prepared_at"] = _time(result["prepared_at"])
    # The guided support flow creates a random v4 reference for this download.
    try:
        reference = UUID(result["report_id"])
    except (TypeError, ValueError, AttributeError):
        reference = None
    if not reference or reference.version != 4 or str(reference) in aliases:
        reference = uuid4()
    result["report_id"] = str(reference)
    return result


def _technical_snapshot(snapshot):
    if snapshot.technical_fields is None:
        return {"status": "unavailable", "fields": []}
    age = datetime.now(UTC) - snapshot.observed_at
    status = "ok"
    if not timedelta(0) <= age <= timedelta(seconds=180):
        status = "stale"
    elif snapshot.connected is not True:
        status = "offline" if snapshot.connected is False else "connection_unknown"
    return {
        "status": status,
        "observed_at": snapshot.observed_at.isoformat(),
        "connected": snapshot.connected,
        **deepcopy(snapshot.technical_fields),
    }


async def async_get_device_diagnostics(hass, config_entry, device):
    """Admin download for one selected ATW, separate from the stored test export."""
    runtime = getattr(config_entry, "runtime_data", None)
    units = [value for domain, value in device.identifiers if domain == DOMAIN]
    if len(units) != 1 or runtime is None:
        return {"status": "unavailable"}
    identifier = units[0]
    selected = config_entry.data.get("unit_ids")
    snapshot = (runtime.data or {}).get(identifier)
    if (
        snapshot is None
        or snapshot.id != identifier
        or snapshot.source != "melcloud_home"
        or (selected is not None and identifier not in selected)
    ):
        return {"status": "unavailable"}
    reader = runtime.reader
    monitor = {"status": "unavailable", "fields": []}
    report = {
        "version": VERSION,
        "historical_alias_mapping": "not_retained",
        "context": _technical_snapshot(snapshot),
        "reports": deepcopy(reader.report_fields.get(identifier, {})),
        "monitor": monitor,
    }
    if not runtime.last_update_success:
        report["context"]["status"] = "stale"
    if report["context"]["status"] != "ok":
        return report
    if runtime.test_manager and runtime.test_manager.active:
        monitor["status"] = "test_active"
        return report
    # Reserve the slot before awaiting authentication, including concurrent downloads.
    now = time.monotonic()
    cooldown = getattr(runtime, "_technical_downloads", None)
    if cooldown is None:
        runtime._technical_downloads = cooldown = {}
    if now < cooldown.get(identifier, 0):
        monitor["status"] = "cooldown"
        return report
    cooldown[identifier] = now + 60

    def guard():
        if runtime.test_manager and runtime.test_manager.active:
            monitor["status"] = "test_active"
            raise PermissionError("Test active")
        if (
            getattr(config_entry, "runtime_data", None) is not runtime
            or not runtime.last_update_success
            or _technical_snapshot((runtime.data or {})[identifier])["status"] != "ok"
        ):
            raise PermissionError("Unit unavailable")

    try:
        current = await reader.read_unit(identifier, datetime.now(UTC), diagnostic_guard=guard)
    except Exception:
        # A failed GET is not evidence that the unit has no matching fields.
        return report
    if current.id == identifier and current.source == "melcloud_home":
        report["monitor"] = _technical_snapshot(current)
    return report


async def async_get_config_entry_diagnostics(hass, entry):
    coordinator = entry.runtime_data
    manager = getattr(coordinator, "test_manager", None)
    if manager is not None and manager.data is not None:
        # The test download is a strictly allowlisted report, not a wrapper around raw legacy data.
        return {"diagnostic_test": await manager.async_export()}
    units = {}
    aliases = {
        identifier: f"unit_{i + 1}"
        for i, identifier in enumerate(coordinator.journal.data["units"])
    }
    now = datetime.now(UTC)
    for identifier, saved in coordinator.journal.data["units"].items():
        faults = [row for item in saved["faults"].values() if (row := _fault(item))]
        unit = {
            "faults": faults,
            "withheld_faults": len(saved["faults"]) - len(faults),
            "observations": [
                row for item in saved["observations"] if (row := _observation(item, identifier))
            ],
            "history_status": _known(
                coordinator.history_status.get(identifier),
                ("available", "unsupported", "unavailable"),
                "unknown",
            ),
        }
        snapshot = (getattr(coordinator, "data", None) or {}).get(identifier)
        if snapshot and snapshot.source == "melcloud_home" and snapshot.id == identifier:
            unit.update(_current(snapshot, now))
        units[aliases[identifier]] = unit
    return {
        "support": _support(coordinator, aliases),
        "versions": {
            "integration": VERSION,
            "homeassistant": version("homeassistant"),
            "aiomelcloudhome": version("aiomelcloudhome"),
            "python": python_version(),
        },
        "config_schema": {
            "version": _count(getattr(entry, "version", None)),
            "minor_version": _count(getattr(entry, "minor_version", None)),
        },
        "acquisition_state": {
            "last_attempt": _time(getattr(coordinator, "last_poll_attempt", None)),
            "last_error": _error(getattr(coordinator, "last_poll_error", None)),
        },
        "persistence_state": {
            "pending_commit": getattr(coordinator, "_pending", None) is not None,
            "last_error": _error(getattr(coordinator, "storage_error", None)),
            "notification_errors": _count(getattr(coordinator, "notification_errors", 0)),
            "notification_delivery": "best_effort_no_replay",
        },
        "last_successful_poll": _time(getattr(coordinator, "last_success", None)),
        "transport_health": _transport(coordinator.reader.health)
        if getattr(coordinator, "reader", None)
        else None,
        "units": units,
        "commands": list(_commands(coordinator.journal.data["commands"], aliases)),
        "source": "melcloud_home",
        "control_enabled": coordinator.gate.writer is not None,
        "limitations": [
            "Cloud history may be incomplete",
            "Observed settings are not commissioning settings",
            "Account token is not server-enforced read-only",
        ],
    }
