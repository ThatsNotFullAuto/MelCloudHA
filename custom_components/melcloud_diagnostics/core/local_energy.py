"""Read-only comparison of one explicitly associated local pair with a cloud day.

No discovery or device access. An adapter must supply closed, incremental kWh.
An entity's last update alone does not establish a measurement period or reset.
"""

import math
from collections import deque
from collections.abc import Iterable
from dataclasses import KW_ONLY, dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING

from .energy import HOUR, day_window
from .telemetry import Availability, Observation, Source, Validation, utc

if TYPE_CHECKING:
    from ..archive import ArchivedDay

SERVICES = ("total", "heating", "dhw")
DIRECTIONS = ("consumed", "produced")
POINTS = ("unit", "compressor")
KINDS = ("measured", "estimated")
MAX_AGE = timedelta(hours=36)


@dataclass(frozen=True)
class EnergyReading:
    """Observation.parameter is the direction. The period is half-open in UTC.

    Both observations must share one explicitly configured source_instance.
    Uncertainty is an optional absolute bound in kWh. None means unknown.
    """

    observation: Observation
    service: str
    start: datetime
    end: datetime
    point: str
    auxiliaries: bool | None
    kind: str
    _: KW_ONLY
    interval_type: str = "increment"
    reset: bool = False
    uncertainty_kwh: float | None = None

    def __post_init__(self):
        object.__setattr__(self, "start", utc(self.start))
        object.__setattr__(self, "end", utc(self.end))


def _numeric(value):
    return type(value) in (float, int) and 0 <= value < math.inf


def _invalid(reading, start, end, now, max_age):
    obs = reading.observation
    if obs.source != Source.ESPHOME:
        return "wrong_source"
    if obs.availability != Availability.AVAILABLE:
        return "stale" if obs.availability == Availability.STALE else "unavailable"
    if obs.validation not in (Validation.STRUCTURAL, Validation.VERIFIED_REAL):
        return "unvalidated"
    if obs.unit != "kWh" or not _numeric(obs.value):
        return "invalid_energy"
    if reading.interval_type != "increment" or reading.reset is not False:
        return "counter_not_verified"
    if (reading.start, reading.end) != (start, end) or end > now:
        return "wrong_period"
    if obs.origin_at is None or not end <= obs.origin_at <= obs.acquired_at <= now:
        return "invalid_timestamp"
    if obs.at(now, max_age).availability == Availability.STALE:
        return "stale"
    if reading.point not in POINTS or type(reading.auxiliaries) is not bool:
        return "unknown_boundary"
    if reading.point == "compressor" and reading.auxiliaries:
        return "invalid_boundary"
    if reading.kind not in KINDS:
        return "unknown_kind"
    if reading.uncertainty_kwh is not None and not _numeric(reading.uncertainty_kwh):
        return "invalid_uncertainty"
    return None


@dataclass(frozen=True)
class _Quantity:
    kwh: float
    kind: str
    origin_at: datetime | None
    acquired_at: datetime
    uncertainty_kwh: float | None = None

    def as_dict(self):
        return {
            "kwh": self.kwh,
            "kind": self.kind,
            "origin_at": self.origin_at.isoformat() if self.origin_at else None,
            "acquired_at": self.acquired_at.isoformat(),
            "uncertainty_kwh": self.uncertainty_kwh,
        }


@dataclass(frozen=True)
class EnergyPair:
    source: str
    point: str
    auxiliaries: bool | None
    method: str
    electric: _Quantity
    thermal: _Quantity

    def as_dict(self):
        return {
            "source": self.source,
            "point": self.point,
            "auxiliaries": self.auxiliaries,
            "method": self.method,
            "consumed": self.electric.as_dict(),
            "produced": self.thermal.as_dict(),
        }


def _coherent(electric, thermal):
    if electric == 0:
        return thermal == 0
    return math.isfinite(thermal / electric)


def _local_pair(readings, unit, service, start, end, now, max_age):
    """Latest outcome per direction wins, including an explicit failure."""
    if not readings:
        return None, "missing", {}
    if any(r.observation.unit_id != unit or r.service != service for r in readings):
        return None, "wrong_target", {}
    if any(r.observation.parameter not in DIRECTIONS for r in readings):
        return None, "wrong_parameter", {}
    if len({r.observation.source_instance for r in readings}) != 1:
        return None, "ambiguous_source", {}
    issues = {}
    selected = {}
    for direction in DIRECTIONS:
        candidates = [r for r in readings if r.observation.parameter == direction]
        if not candidates:
            issues[direction] = "missing"
            continue
        latest = max(r.observation.acquired_at for r in candidates)
        current = [r for r in candidates if r.observation.acquired_at == latest]
        for reading in current:
            if issue := _invalid(reading, start, end, now, max_age):
                issues[direction] = issue
                break
            if reading != current[0]:
                issues[direction] = "ambiguous_revision"
                break
        else:
            selected[direction] = current[0]
    if issues:
        return None, next(iter(issues.values())), issues
    a, b = selected["consumed"], selected["produced"]
    if (a.point, a.auxiliaries) != (b.point, b.auxiliaries):
        return None, "different_boundaries", {}
    if not _coherent(a.observation.value, b.observation.value):
        return None, "incoherent_pair", {}

    def quantity(reading):
        obs = reading.observation
        return _Quantity(
            obs.value, reading.kind, obs.origin_at, obs.acquired_at, reading.uncertainty_kwh
        )

    pair = EnergyPair(
        Source.ESPHOME.value, a.point, a.auxiliaries, "direct", quantity(a), quantity(b)
    )
    return pair, None, {}


def _cloud_pair(row, unit, day, service, start, end, now, max_age, auxiliaries):
    """A cloud acquisition date is not a metering timestamp."""
    if row is None:
        return None, "missing"
    if (
        row.day != day
        or row.source != Source.MELCLOUD_HOME
        or any(activity.unit != unit for activity in row.activities)
    ):
        return None, "wrong_target"
    if not row.closed or row.quality != "complete" or row.method not in ("totals", "hourly"):
        return None, "incomplete_day"
    if row.acquired_at.tzinfo is None or not end <= row.acquired_at <= now:
        return None, "invalid_timestamp"
    if now - row.acquired_at > max_age:
        return None, "stale"
    hours = (end - start) // HOUR
    if row.expected_hours != hours or (row.method == "hourly" and row.paired_hours != hours):
        return None, "incomplete_day"
    if not _numeric(row.consumed) or not _numeric(row.produced):
        return None, "invalid_energy"
    if not _coherent(row.consumed, row.produced):
        return None, "incoherent_pair"
    pair = row if service == "total" else getattr(row, service)
    if service != "total":
        if pair.method not in ("direct", "estimated"):
            return None, "missing_service"
        if pair.method == "estimated" and (pair.hours != hours or row.paired_hours != hours):
            return None, "partial_service"
        if not _numeric(pair.consumed) or not _numeric(pair.produced):
            return None, "invalid_energy"
        if (
            not _coherent(pair.consumed, pair.produced)
            or pair.consumed > row.consumed + 1e-12
            or pair.produced > row.produced + 1e-12
        ):
            return None, "incoherent_pair"
    if any(
        kind not in (*KINDS, "unspecified")
        for kind in (pair.consumption_type, pair.production_type)
    ):
        return None, "unknown_kind"
    return EnergyPair(
        Source.MELCLOUD_HOME.value,
        "unit",
        auxiliaries,
        pair.method,
        _Quantity(pair.consumed, pair.consumption_type, None, utc(row.acquired_at)),
        _Quantity(pair.produced, pair.production_type, None, utc(row.acquired_at)),
    ), None


@dataclass(frozen=True)
class EnergySelection:
    unit: str
    day: date
    service: str
    start: datetime
    end: datetime
    at: datetime
    selected: EnergyPair | None
    reason: str
    local: EnergyPair | None
    cloud: EnergyPair | None
    local_reason: str | None
    cloud_reason: str | None
    direction_issues: dict[str, str]

    @property
    def source(self):
        return self.selected.source if self.selected else None

    @property
    def consumed(self):
        return self.selected.electric.kwh if self.selected else None

    @property
    def produced(self):
        return self.selected.thermal.kwh if self.selected else None

    @property
    def cop(self) -> float | None:
        return self.produced / self.consumed if self.consumed else None

    @property
    def comparison_reason(self) -> str | None:
        if not self.local or not self.cloud:
            return "missing_pair"
        if self.cloud.auxiliaries is None:
            return "unknown_boundary"
        if (self.local.point, self.local.auxiliaries) != (self.cloud.point, self.cloud.auxiliaries):
            return "different_boundaries"
        return None

    @property
    def conflict(self) -> bool | None:
        """Exact numeric difference only. No assumed accuracy or physical diagnosis."""
        if self.comparison_reason is not None:
            return None
        return (
            self.local.electric.kwh != self.cloud.electric.kwh
            or self.local.thermal.kwh != self.cloud.thermal.kwh
        )

    def as_dict(self) -> dict:
        """Local presentation only, excluding identifiers and adapter metadata."""
        return {
            "day": self.day.isoformat(),
            "service": self.service,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "source": self.source,
            "reason": self.reason,
            "consumed": self.consumed,
            "produced": self.produced,
            "cop": self.cop,
            "conflict": self.conflict,
            "comparison_reason": self.comparison_reason,
            "local_reason": self.local_reason,
            "cloud_reason": self.cloud_reason,
            "direction_issues": dict(self.direction_issues),
            "local": self.local.as_dict() if self.local else None,
            "cloud": self.cloud.as_dict() if self.cloud else None,
        }


def select_energy(
    unit: str,
    day: date,
    zone: tzinfo,
    service: str,
    *,
    now: datetime,
    local: Iterable[EnergyReading] = (),
    cloud: "ArchivedDay | None" = None,
    prefer_local: bool = False,
    max_age: timedelta = MAX_AGE,
    cloud_auxiliaries: bool | None = None,
) -> EnergySelection:
    """Supply one unit's archived day and only the explicitly selected local pair.

    A fallback replaces both terms. It never writes to the original archive.
    Cloud metering scope must be established separately for a comparison.
    """
    if not unit or service not in SERVICES or type(day) is not date or zone is None:
        raise ValueError("Invalid daily energy target")
    if max_age < timedelta(0) or type(prefer_local) is not bool:
        raise ValueError("Invalid energy selection policy")
    if cloud_auxiliaries is not None and type(cloud_auxiliaries) is not bool:
        raise ValueError("Unknown auxiliary scope")
    now = utc(now)
    start, end = day_window(day, zone)
    readings = tuple(local)
    a, local_reason, issues = _local_pair(readings, unit, service, start, end, now, max_age)
    b, cloud_reason = _cloud_pair(
        cloud, unit, day, service, start, end, now, max_age, cloud_auxiliaries
    )
    if prefer_local:
        chosen = a or b
        reason = "local_preferred" if a else "fallback_cloud"
    else:
        chosen = b or a
        reason = ("cloud_preferred" if readings else "cloud_only") if b else "fallback_local"
    return EnergySelection(
        unit,
        day,
        service,
        start,
        end,
        now,
        chosen,
        reason if chosen else "unavailable",
        a,
        b,
        local_reason,
        cloud_reason,
        issues,
    )


class EnergyHistory:
    """Bounded runtime selection changes per unit/service. No aggregation of revisions."""

    def __init__(self):
        self._rows: dict[tuple[str, str], deque[EnergySelection]] = {}

    def record(self, selection: EnergySelection) -> None:
        rows = self._rows.setdefault((selection.unit, selection.service), deque(maxlen=90))
        if rows:
            previous = rows[-1]
            if selection.at < previous.at:
                return
            if (
                previous.day == selection.day
                and previous.source == selection.source
                and previous.reason == selection.reason
                and previous.local_reason == selection.local_reason
                and previous.cloud_reason == selection.cloud_reason
            ):
                rows[-1] = selection
                return
        rows.append(selection)

    def records(self, unit: str, service: str) -> tuple[EnergySelection, ...]:
        return tuple(self._rows.get((unit, service), ()))
