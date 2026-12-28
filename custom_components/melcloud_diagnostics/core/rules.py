"""Statistical indications only. No HA, I/O, fault history or control actions."""

import math
from collections import deque
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, tzinfo
from statistics import median
from typing import TYPE_CHECKING

from .balance import MAX_OBSERVATION_GAP, OPERATION_MODES
from .comparisons import compare_service
from .energy import HOUR, day_window
from .models import Snapshot, boolean, number
from .telemetry import utc

if TYPE_CHECKING:
    from ..archive import ArchivedDay

RULES = ("cop_heating", "cop_dhw", "dhw_cycles", "short_activity", "data_gap")
RULES_VERSION = 1
_DAY = timedelta(days=1)
# Bound local sensor attributes even if the mode oscillates on every other poll.
_DETAIL_LIMIT = 12
_CHECKS = {
    "cop_heating": "Confrontare mandata, temperatura esterna e copertura del riscaldamento.",
    "cop_dhw": "Confrontare temperature e copertura delle ore attribuite all’ACS.",
    "dhw_cycles": "Verificare orari, prelievi, temperature ACS e programma antilegionella.",
    "short_activity": "Verificare la cronologia delle modalità. Gli avvii del compressore sono ignoti.",
    "data_gap": "Controllare connessione, disponibilità del cloud e orari degli ultimi report.",
}


@dataclass(frozen=True)
class RuleSettings:
    cop_drop_pct: float = 20
    dhw_count_delta: int = 2
    dhw_duration_pct: float = 50
    short_minutes: float = 5
    short_count: int = 4
    snapshot_timeout_minutes: float = 3
    report_timeout_minutes: float = 75
    min_interval_minutes: float = 1440

    def __post_init__(self):
        for key, value in asdict(self).items():
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or value < 0
                or (not value and key != "min_interval_minutes")
                or (key in ("short_count", "dhw_count_delta") and not float(value).is_integer())
                or (key == "cop_drop_pct" and value > 100)
            ):
                raise ValueError(f"Invalid threshold {key}")


@dataclass(frozen=True)
class RuleResult:
    rule: str
    state: str
    reason: str
    check: str
    start: str
    end: str
    evidence: dict

    def as_dict(self) -> dict:
        """Local presentation only. For sharing use export_summary instead."""
        return asdict(self)


def _result(rule, state, reason, start, end, evidence):
    return RuleResult(
        rule, state, reason, _CHECKS[rule], start.isoformat(), end.isoformat(), evidence
    )


@dataclass(frozen=True, slots=True)
class _Sample:
    at: datetime
    mode: str
    tank: float | None


@dataclass
class _Track:
    at: datetime | None = None
    source: str | None = None
    disconnected: bool = False
    dhw_supported: bool = True
    samples: deque[_Sample] = field(default_factory=lambda: deque(maxlen=12000))


class ActivityTracker:
    """Keep only the latest continuous sequence. Restart requires fresh evidence."""

    def __init__(self):
        self._tracks: dict[str, _Track] = {}

    def clear(self, unit: str) -> None:
        self._tracks.pop(unit, None)

    def observe(self, snapshot: Snapshot) -> None:
        track = self._tracks.setdefault(snapshot.id, _Track())
        at = utc(snapshot.observed_at)
        if track.at is not None and at < track.at:
            return
        raw = snapshot.settings
        mode = OPERATION_MODES.get(raw.get("OperationMode"))
        active_invalid = mode != "standby" and (
            boolean(raw.get("Power")) is False or boolean(raw.get("InStandbyMode")) is True
        )
        tank = number(raw.get("TankWaterTemperature"))
        sample = (
            _Sample(at, mode, tank)
            if mode and not active_invalid and snapshot.connected is not False
            else None
        )
        if (
            sample is None
            or snapshot.source != track.source
            or (track.at is not None and at - track.at > MAX_OBSERVATION_GAP)
        ):
            track.samples.clear()
        if at == track.at:
            # Conflicting samples at the same instant cannot prove a transition.
            if track.samples and track.samples[-1] != sample:
                track.samples.clear()
            return
        track.at = at
        track.source = snapshot.source
        track.disconnected = snapshot.connected is False
        track.dhw_supported = boolean(snapshot.capabilities.get("hasHotWater")) is not False
        if sample:
            track.samples.append(sample)
            while track.samples[0].at < at - 4 * _DAY:
                track.samples.popleft()


def _window(track, start, end):
    """Include the poll on either side of the boundaries for transition checks."""
    rows = []
    lower = start - MAX_OBSERVATION_GAP
    for sample in track.samples:
        if sample.at < lower:
            continue
        if sample.at > end + MAX_OBSERVATION_GAP:
            break
        if sample.at < start:
            rows.clear()
        rows.append(sample)
        if sample.at >= end:
            break
    covered = (
        max(0, (min(rows[-1].at, end) - max(rows[0].at, start)) / (end - start)) if rows else 0
    )
    evidence = {
        "coverage_pct": 100 * covered,
        "resolution_seconds": max(
            ((b.at - a.at).total_seconds() for a, b in zip(rows, rows[1:])), default=None
        ),
    }
    return rows, evidence


def _runs(rows):
    """Only runs bracketed by a different mode have both transitions observed."""
    first = 0
    for i, current in enumerate(rows):
        if current.mode != rows[first].mode:
            if first:
                yield rows[first - 1], rows[first], rows[i - 1], current
            first = i


def _short_activity(track, now, settings, blocked):
    end = min(track.at or now, now)
    start = end - HOUR
    rows, evidence = _window(track, start, end)
    evidence.update(short_minutes=settings.short_minutes, threshold_count=settings.short_count)
    if blocked or evidence["coverage_pct"] < 100:
        return _result(
            "short_activity", "suspended", blocked or "incomplete_window", start, end, evidence
        )
    # Bound duration by the two surrounding polls. A single active poll is insufficient.
    durations = [
        (last.at - first.at).total_seconds()
        for before, first, last, after in _runs(rows)
        if first.mode in ("heating", "cooling", "dhw")
        and first.at >= start
        and first.at < last.at
        and (after.at - before.at).total_seconds() <= settings.short_minutes * 60
    ]
    evidence.update(
        count=len(durations),
        observed_seconds=durations[-_DETAIL_LIMIT:],
        details_omitted=max(0, len(durations) - _DETAIL_LIMIT),
    )
    alert = len(durations) >= settings.short_count
    return _result(
        "short_activity",
        "alert" if alert else "clear",
        "frequent_short_activity" if alert else "below_threshold",
        start,
        end,
        evidence,
    )


def _dhw_cycles(track, today, zone, settings, blocked):
    start, split = day_window(today - 2 * _DAY, zone)
    _, end = day_window(today - _DAY, zone)
    rows, evidence = _window(track, start, end)
    evidence.update(count_delta=settings.dhw_count_delta, duration_pct=settings.dhw_duration_pct)

    def suspend(reason):
        return _result("dhw_cycles", "suspended", reason, start, end, evidence)

    if blocked or not track.dhw_supported:
        return suspend(blocked or "unsupported")
    if evidence["coverage_pct"] < 100:
        return suspend("incomplete_window")
    if any(s.mode == "legionella" for s in rows):
        return suspend("legionella")
    # Never split an ongoing charge at local midnight or count an isolated sample.
    if rows[0].mode == "dhw" or rows[-1].mode == "dhw":
        return suspend("incomplete_window")
    cycles = [[], []]
    for _, first, last, after in _runs(rows):
        if first.mode != "dhw" or last.at < start or first.at >= end:
            continue
        if first.at == last.at or first.at < start or after.at > end or first.at < split < after.at:
            return suspend("incomplete_window")
        cycles[int(first.at >= split)].append(
            {
                "start": first.at.isoformat(),
                "end": last.at.isoformat(),
                "observed_seconds": (last.at - first.at).total_seconds(),
                "tank_start_c": first.tank,
                "tank_last_c": last.tank,
            }
        )
    counts = [len(day) for day in cycles]
    durations = [median(c["observed_seconds"] for c in day) if day else None for day in cycles]
    evidence.update(
        previous_count=counts[0],
        count=counts[1],
        cycles=[day[-_DETAIL_LIMIT:] for day in cycles],
        details_omitted=[max(0, n - _DETAIL_LIMIT) for n in counts],
        median_seconds=durations,
    )
    reason = "stable"
    if abs(counts[1] - counts[0]) >= settings.dhw_count_delta:
        reason = "count_change"
    elif (
        all(durations)
        and abs(durations[1] - durations[0]) * 100 >= durations[0] * settings.dhw_duration_pct
    ):
        reason = "duration_change"
    return _result(
        "dhw_cycles", "clear" if reason == "stable" else "alert", reason, start, end, evidence
    )


def _cop(days, service, today, settings, blocked):
    comparison = compare_service(days, service, today)
    evidence = {
        "baseline_cop": comparison.baseline_cop,
        "baseline_count": len(comparison.baseline_days),
        "baseline_days": [d.isoformat() for d in comparison.baseline_days],
        "recent_cops": list(comparison.recent_cops),
        "recent_coverage": list(comparison.recent_coverage),
        "coverage_pct": min(comparison.recent_coverage, default=None),
        "outside_c": list(comparison.recent_outside),
        "flow_c": list(comparison.recent_flow),
        "source": comparison.source,
        "method": comparison.method,
        "consumption_type": comparison.consumption_type,
        "production_type": comparison.production_type,
        "drop_pct": settings.cop_drop_pct,
    }
    baseline = comparison.baseline_cop
    if blocked or not comparison.ready or not baseline:
        state, reason = "suspended", blocked or comparison.reason or "insufficient_history"
    else:
        limit = baseline * (1 - settings.cop_drop_pct / 100)
        alert = all(cop <= limit for cop in comparison.recent_cops)
        state, reason = ("alert", "repeated_drop") if alert else ("clear", "no_repeated_drop")
    return _result(f"cop_{service}", state, reason, *comparison.recent_days, evidence)


def evaluate(
    unit: str,
    days: Iterable["ArchivedDay"],
    tracker: ActivityTracker,
    now: datetime,
    zone: tzinfo,
    *,
    last_report_at: datetime | None = None,
    report_failed: bool = False,
    snapshot_failed: bool = False,
    report_supported: bool = True,
    paused: bool = False,
    settings: RuleSettings = RuleSettings(),
) -> tuple[RuleResult, ...]:
    """Pass the selected unit's archive rows. No implicit clock or persistence."""
    now = utc(now)
    today = now.astimezone(zone).date()
    days = tuple(days)
    track = tracker._tracks.get(unit, _Track())
    report = utc(last_report_at) if report_supported and last_report_at else None
    age = (now - track.at).total_seconds() if track.at else None
    report_age = (now - report).total_seconds() if report else None
    yesterday = max(
        (d for d in days if d.day == today - _DAY), key=lambda d: d.acquired_at, default=None
    )
    evidence = {
        "snapshot_age_seconds": age,
        "report_age_seconds": report_age,
        "snapshot_timeout_minutes": settings.snapshot_timeout_minutes,
        "report_timeout_minutes": settings.report_timeout_minutes,
        "report_supported": report_supported,
        "report_failed": report_supported and report_failed,
        "snapshot_failed": snapshot_failed,
        "coverage_pct": yesterday.coverage if yesterday and yesterday.closed else None,
    }
    snapshot_issue = report_issue = None
    if snapshot_failed:
        snapshot_issue = "snapshot_failed"
    elif age is None:
        snapshot_issue = "awaiting_snapshot"
    elif not 0 <= age <= 60 * settings.snapshot_timeout_minutes:
        snapshot_issue = "snapshot_stale"
    elif track.disconnected:
        snapshot_issue = "disconnected"
    if report_supported:
        if report_failed:
            report_issue = "report_failed"
        elif report_age is None:
            report_issue = "awaiting_report"
        elif not 0 <= report_age <= 60 * settings.report_timeout_minutes:
            report_issue = "report_stale"
        elif yesterday and yesterday.closed and yesterday.quality != "complete":
            report_issue = "report_incomplete"
    if paused:
        state, reason = "suspended", "paused"
    elif snapshot_issue and snapshot_issue != "awaiting_snapshot":
        state, reason = "alert", snapshot_issue
    elif report_issue and report_issue != "awaiting_report":
        state, reason = "alert", report_issue
    elif snapshot_issue or report_issue:
        state, reason = "suspended", snapshot_issue or report_issue
    else:
        state, reason = "clear", "current"
    start = min(t for t in (track.at, report, now) if t is not None)
    blocked = "paused" if paused else snapshot_issue
    cop_blocked = blocked or (report_issue if report_supported else "unsupported")
    return (
        _cop(days, "heating", today, settings, cop_blocked),
        _cop(days, "dhw", today, settings, cop_blocked),
        _dhw_cycles(track, today, zone, settings, blocked),
        _short_activity(track, now, settings, blocked),
        _result("data_gap", state, reason, start, now, evidence),
    )


@dataclass(frozen=True)
class RuleEvent:
    unit: str
    rule: str
    kind: str
    at: datetime
    result: RuleResult


class EventTracker:
    """Deduplicate within this runtime. Suspension is never evidence of recovery."""

    def __init__(self):
        self._open: set[tuple[str, str]] = set()
        self._last_opened: dict[tuple[str, str], datetime] = {}

    def update(
        self,
        unit: str,
        results: Iterable[RuleResult],
        now: datetime,
        *,
        enabled: bool = False,
        settings: RuleSettings = RuleSettings(),
    ) -> tuple[RuleEvent, ...]:
        now = utc(now)
        events = []
        for result in results:
            if result.rule not in RULES:
                continue
            key = unit, result.rule
            if not enabled:
                self._open.discard(key)
                continue
            if result.state == "clear" and key in self._open:
                self._open.remove(key)
                kind = "closed"
            elif result.state == "alert" and key not in self._open:
                last = self._last_opened.get(key)
                if (
                    last is not None
                    and (now - last).total_seconds() < 60 * settings.min_interval_minutes
                ):
                    continue
                self._open.add(key)
                self._last_opened[key] = now
                kind = "opened"
            else:
                continue
            events.append(RuleEvent(unit, result.rule, kind, now, result))
        return tuple(events)


_AGGREGATES = {
    "cop_heating": ("baseline_count", "baseline_cop"),
    "cop_dhw": ("baseline_count", "baseline_cop"),
    "dhw_cycles": ("count", "previous_count"),
    "short_activity": ("count", "resolution_seconds"),
    "data_gap": (),
}


def export_summary(
    results: Iterable[RuleResult],
    *,
    authorized: bool = False,
    selected: Iterable[str] = (),
) -> dict:
    """Opt-in, numeric allowlist only. Never copy raw evidence or free text."""
    if authorized is not True:
        return {}
    allowed = set(RULES).intersection(selected)
    if not allowed:
        return {}
    rules = {}
    for result in results:
        if result.rule not in allowed or result.state not in ("alert", "clear", "suspended"):
            continue
        aggregates = {}
        for key in ("coverage_pct", *_AGGREGATES[result.rule]):
            value = result.evidence.get(key)
            if (
                type(value) in (float, int)
                and 0 <= value < math.inf
                and (key != "coverage_pct" or value <= 100)
            ):
                aggregates[key] = value
        rules[result.rule] = {"state": result.state, "aggregates": aggregates}
    return {"rules_version": RULES_VERSION, "rules": rules} if rules else {}
