"""Evidence and daily service attribution, independent of HA and cloud transport.

All intervals are half-open in UTC. The only two attributable modes are heating
and dhw. Cooling, freeze protection, legionella, mixed hours and gaps remain in
the residual. No energy is split according to mode duration.
"""

import math
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, tzinfo

from .energy import HOUR, TOTAL_TOLERANCE_KWH, DayEnergy, day_window
from .models import DataError, Snapshot, boolean

OPERATION_MODES = {
    "Heating": "heating",
    "Heat": "heating",
    "HeatZones": "heating",
    "HotWater": "dhw",
    "Cooling": "cooling",
    "Cool": "cooling",
    "FreezeStat": "freeze",
    "LegionellaPrevention": "legionella",
    "Stop": "standby",
}
MAX_OBSERVATION_GAP = timedelta(seconds=90)
SERVICES = ("heating", "dhw")


def _utc(stamp: datetime) -> datetime:
    if stamp.tzinfo is None:
        raise DataError("Missing interval timezone")
    return stamp.astimezone(UTC)


@dataclass(frozen=True)
class Activity:
    """One explicit overlay or a run of consistent actual-mode observations."""

    unit: str
    start: datetime
    end: datetime
    mode: str
    source: str = "annotation"

    def __post_init__(self):
        object.__setattr__(self, "start", _utc(self.start))
        object.__setattr__(self, "end", _utc(self.end))
        if self.end <= self.start or not self.unit:
            raise DataError("Invalid activity interval")
        if self.mode not in OPERATION_MODES.values() or self.source not in (
            "annotation",
            "observed",
        ):
            raise DataError("Unknown activity")

    @property
    def quality(self) -> str:
        return "documented" if self.source == "annotation" else "estimated"


def observed_interval(previous: Snapshot | None, current: Snapshot) -> Activity | None:
    """Bound evidence by two real polls. Never extrapolate across a transition."""
    if (
        previous is None
        or previous.id != current.id
        or previous.source != current.source
        or previous.connected is False
        or current.connected is False
    ):
        return None
    start, end = _utc(previous.observed_at), _utc(current.observed_at)
    raw = current.settings.get("OperationMode")
    if not isinstance(raw, str) or previous.settings.get("OperationMode") != raw:
        return None
    mode = OPERATION_MODES.get(raw)
    if mode != "standby" and any(
        boolean(s.settings.get("Power")) is False
        or boolean(s.settings.get("InStandbyMode")) is True
        for s in (previous, current)
    ):
        return None
    if mode is None or not timedelta(0) < end - start <= MAX_OBSERVATION_GAP:
        return None
    return Activity(current.id, start, end, mode, "observed")


def exclude_gaps(activities, gaps):
    """A later explicit cloud gap supersedes older overlays, not independent polls."""
    gaps = sorted(gaps)
    kept = []
    for row in activities:
        if row.source != "annotation":
            kept.append(row)
            continue
        start = row.start
        for left, right in gaps:
            if left >= row.end:
                break
            if left > start:
                kept.append(replace(row, start=start, end=left))
            start = max(start, right)
        if start < row.end:
            kept.append(replace(row, start=start))
    return tuple(kept)


def merge_activities(intervals, cutoff: datetime) -> tuple[Activity, ...]:
    """Union repeated/overlapping reads per unit, source and mode. Retain all gaps."""
    cutoff = _utc(cutoff)
    merged = []
    for row in sorted(intervals, key=lambda a: (a.unit, a.source, a.mode, a.start)):
        if row.end <= cutoff:
            continue
        if row.start < cutoff:
            row = replace(row, start=cutoff)
        if merged:
            prev = merged[-1]
            if (prev.unit, prev.source, prev.mode) == (
                row.unit,
                row.source,
                row.mode,
            ) and prev.end >= row.start:
                if row.end > prev.end:
                    merged[-1] = replace(prev, end=row.end)
                continue
        merged.append(row)
    return tuple(sorted(merged, key=lambda a: a.start))


@dataclass(frozen=True)
class HourActivity:
    """Calendar slot, including missing energy and uncovered time.

    Mode is heating, dhw, cooling, standby, freeze, legionella, mixed (several
    active modes), or unknown. Seconds count the union of evidence in the slot.
    """

    unit: str
    day: date
    start: datetime
    end: datetime
    mode: str
    seconds: int
    consumed: float | None
    produced: float | None
    standby_included: bool
    source: str
    quality: str


def _slot(unit, day, start, stop, rows, energy):
    """Clip to a UTC hour. Duplicates across windows or sources count only once."""
    end = start + HOUR
    modes = set()
    sources = set()
    covered = timedelta(0)
    through = active_end = standby_end = start
    conflict = False
    for row in rows:
        left, right = max(row.start, start), min(row.end, end, stop)
        if right <= left:
            continue
        modes.add(row.mode)
        sources.add(row.source)
        if right > through:
            covered += right - max(through, left)
            through = right
        if row.mode == "standby":
            conflict |= left < active_end
            standby_end = max(standby_end, right)
        else:
            conflict |= left < standby_end
            active_end = max(active_end, right)
    active = modes - {"standby"}
    if not sources:
        source = quality = "unknown"
    else:
        source = "combined" if len(sources) > 1 else next(iter(sources))
        quality = "estimated" if "observed" in sources else "documented"
    incomplete = covered < HOUR or conflict
    if incomplete and sources:
        quality = "partial"
    # Seeing two different services proves a mixed hour even when the exact
    # transition between observations is unknown. Its kWh remain unallocated.
    if len(active) > 1:
        mode = "mixed"
    elif incomplete:
        mode = "unknown"
    else:
        mode = next(iter(active), "standby")
    return HourActivity(
        unit,
        day,
        start,
        end,
        mode,
        int(covered.total_seconds()),
        energy.consumed if energy else None,
        energy.produced if energy else None,
        mode in SERVICES and "standby" in modes,
        source,
        quality,
    )


@dataclass(frozen=True)
class DirectEnergy:
    """Normalized pair of incremental kWh for one service and one local day.

    A future adapter must verify the kWh units, interval and measurement boundary
    of both readings before constructing this pair. No cloud fields are assumed.
    """

    unit: str
    service: str
    start: datetime
    end: datetime
    consumed: float
    produced: float
    source: str
    perimeter: str
    consumption_type: str = "unspecified"
    production_type: str = "unspecified"
    standby_included: bool | None = None


@dataclass(frozen=True)
class ServiceEnergy:
    consumed: float | None = None
    produced: float | None = None
    method: str = "unavailable"
    reason: str | None = None
    hours: int = 0
    standby_included: bool | None = None
    consumption_type: str = "unspecified"
    production_type: str = "unspecified"

    @property
    def cop(self) -> float | None:
        """Ratio of the two sums on exactly the same set of attributed hours."""
        if not self.consumed or self.produced is None:
            return None
        ratio = self.produced / self.consumed
        return ratio if math.isfinite(ratio) else None


@dataclass(frozen=True)
class Balance:
    heating: ServiceEnergy
    dhw: ServiceEnergy
    residual_consumed: float | None
    residual_produced: float | None
    coverage: float | None
    timeline: tuple[HourActivity, ...]
    reason: str | None


def _estimate(service, timeline):
    hours = [
        h
        for h in timeline
        if h.mode == service and h.consumed is not None and h.produced is not None
    ]
    if not hours:
        return ServiceEnergy(reason="no_attributed_hours")
    consumed = math.fsum(h.consumed for h in hours)
    return ServiceEnergy(
        consumed=consumed,
        produced=math.fsum(h.produced for h in hours),
        method="estimated",
        reason=None if consumed else "zero_consumption",
        hours=len(hours),
        standby_included=any(h.standby_included for h in hours),
    )


def _valid_kwh(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < math.inf


def _counters(pairs, window, source, perimeter):
    services = {}
    kinds = ("estimated", "measured", "unspecified")
    for pair in pairs:
        if (
            pair.service not in SERVICES
            or pair.service in services
            or (_utc(pair.start), _utc(pair.end)) != window
            or not source
            or pair.source != source
            or not perimeter
            or pair.perimeter != perimeter
            or pair.consumption_type not in kinds
            or pair.production_type not in kinds
            or not _valid_kwh(pair.consumed)
            or not _valid_kwh(pair.produced)
        ):
            raise DataError("Incompatible service counter")
        services[pair.service] = ServiceEnergy(
            consumed=pair.consumed,
            produced=pair.produced,
            method="direct",
            reason=None if pair.consumed else "zero_consumption",
            standby_included=pair.standby_included,
            consumption_type=pair.consumption_type,
            production_type=pair.production_type,
        )
    return tuple(
        services.get(key, ServiceEnergy(reason="missing_service_pair")) for key in SERVICES
    )


def daily_balance(
    unit: str,
    day: DayEnergy,
    zone: tzinfo,
    activities=(),
    *,
    direct=(),
    now: datetime | None = None,
    source: str = "melcloud_home",
    perimeter: str = "unit",
) -> Balance:
    """Attribute coherent pairs once, keeping the rest in separate kWh residuals.

    A direct daily pair always occupies its entire service period, so hourly
    estimates are never added to it. Coverage is a percentage of electrical kWh.
    Pass now for an open day. Its unfinished hour is visible but never allocated.
    """
    start, end = day_window(day.day, zone)
    stop = min(end, _utc(now)) if now is not None else end
    rows = merge_activities((a for a in activities if a.unit == unit and a.start < stop), start)
    energy = {h.start: h for h in day.hours}
    timeline = tuple(
        _slot(unit, day.day, stamp, stop, rows, energy.get(stamp))
        for i in range((end - start) // HOUR)
        if (stamp := start + HOUR * i) < stop
    )

    def unavailable(reason):
        missing = ServiceEnergy(reason=reason)
        coverage = 0.0 if day.consumed else None
        return Balance(missing, missing, day.consumed, day.produced, coverage, timeline, reason)

    pairs = [p for p in direct if p.unit == unit]
    if pairs:
        if day.method != "totals" or day.consumed is None or day.produced is None:
            return unavailable("missing_totals")
        try:
            heating, dhw = _counters(pairs, (start, end), source, perimeter)
        except DataError:
            return unavailable("invalid_service_pair")
    elif any(
        total is not None
        and math.fsum(getattr(h, name) or 0 for h in day.hours)
        > total + TOTAL_TOLERANCE_KWH + 1e-12
        for name, total in (("consumed", day.consumed), ("produced", day.produced))
    ):
        return replace(unavailable("exceeds_totals"), coverage=None)
    elif not day.hours:
        return unavailable("totals_only" if day.method == "totals" else "no_hourly_pairs")
    elif not day.paired_hours:
        return unavailable("no_hourly_pairs")
    else:
        heating, dhw = (_estimate(service, timeline) for service in SERVICES)
        if heating.consumed is None and dhw.consumed is None:
            return unavailable("no_attributed_hours")

    used = (heating.consumed or 0) + (dhw.consumed or 0)
    generated = (heating.produced or 0) + (dhw.produced or 0)
    if day.consumed is None or day.produced is None:
        return unavailable("missing_totals")
    # Account for binary float addition only. Do not silently apportion a
    # discrepancy or publish a negative residual to make the totals reconcile.
    if used > day.consumed + 1e-12 or generated > day.produced + 1e-12:
        return unavailable("exceeds_totals")
    return Balance(
        heating,
        dhw,
        max(0.0, day.consumed - used),
        max(0.0, day.produced - generated),
        min(100.0, used / day.consumed * 100) if day.consumed else None,
        timeline,
        None,
    )
