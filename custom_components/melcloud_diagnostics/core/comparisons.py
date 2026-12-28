"""Compare two closed local days with earlier days of the same unit and service."""

import math
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING

from .balance import SERVICES
from .models import DataError

if TYPE_CHECKING:
    from ..archive import ArchivedDay


def _finite(value):
    return type(value) in (float, int) and math.isfinite(value)


@dataclass(frozen=True)
class ComparisonSettings:
    """Window including two held-out days, percentage points and degrees Celsius."""

    lookback_days: int = 30
    min_days: int = 3
    min_coverage: float = 80
    coverage_tolerance: float = 10
    outside_tolerance: float = 2
    flow_tolerance: float = 3

    def __post_init__(self):
        if (
            type(self.lookback_days) is not int
            or type(self.min_days) is not int
            or not 1 <= self.min_days <= self.lookback_days - 2
        ):
            raise DataError("Invalid comparison window")
        for value in (self.min_coverage, self.coverage_tolerance):
            if not _finite(value) or not 0 <= value <= 100:
                raise DataError("Invalid comparison coverage")
        for value in (self.outside_tolerance, self.flow_tolerance):
            if not _finite(value) or value < 0:
                raise DataError("Invalid temperature tolerance")


@dataclass(frozen=True)
class ServiceComparison:
    """Evidence in chronological order. A suspended comparison has no reference COP."""

    service: str
    recent_days: tuple[date, date]
    reason: str | None = "insufficient_history"
    baseline_days: tuple[date, ...] = ()
    baseline_cop: float | None = None
    recent_cops: tuple[float, ...] = ()
    recent_coverage: tuple[float, ...] = ()
    recent_outside: tuple[float, ...] = ()
    recent_flow: tuple[float, ...] = ()
    source: str | None = None
    method: str | None = None
    consumption_type: str | None = None
    production_type: str | None = None

    @property
    def ready(self) -> bool:
        return self.reason is None and self.baseline_cop is not None


def _revisions(days, today, lookback):
    """A correction supersedes the earlier reading even when it removes evidence."""
    groups = {}
    for row in days:
        if 1 <= (today - row.day).days <= lookback:
            groups.setdefault(row.day, []).append(row)
    selected = {}
    for day, revisions in groups.items():
        # A later alternative source is not a correction of the first source.
        if len({r.source for r in revisions}) != 1:
            continue
        latest = max(revisions, key=lambda r: r.acquired_at)
        if all(r == latest for r in revisions if r.acquired_at == latest.acquired_at):
            selected[day] = latest
    return selected


def _unusable(row, service, settings):
    if (
        not row.closed
        or row.quality != "complete"
        or row.method not in ("totals", "hourly")
        or (row.method == "hourly" and row.paired_hours != row.expected_hours)
        or row.cop is None
    ):
        return "partial_day"
    pair = getattr(row, service)
    if (
        not row.source
        or pair.method not in ("direct", "estimated")
        or pair.reason is not None
        or not _finite(pair.consumed)
        or pair.consumed <= 0
        or not _finite(pair.produced)
        or pair.produced < 0
        or pair.cop is None
    ):
        return "missing_service"
    if not _finite(row.outside) or not _finite(row.flow):
        return "missing_conditions"
    if not _finite(row.coverage) or not settings.min_coverage <= row.coverage <= 100:
        return "low_coverage"
    return None


def _method(row, service):
    """Keep unknown kWh provenance separate, even for direct service counters."""
    pair = getattr(row, service)
    return (
        row.method,
        row.consumption_type,
        row.production_type,
        pair.method,
        pair.consumption_type,
        pair.production_type,
        pair.standby_included,
    )


def _similar(left, right, settings):
    return (
        abs(left.coverage - right.coverage) <= settings.coverage_tolerance
        and abs(left.outside - right.outside) <= settings.outside_tolerance
        and abs(left.flow - right.flow) <= settings.flow_tolerance
    )


def compare_service(
    days: Iterable["ArchivedDay"],
    service: str,
    today: date,
    settings: ComparisonSettings = ComparisonSettings(),
) -> ServiceComparison:
    """Evaluate the last two calendar dates without shifting them over gaps.

    Supply archived days for one unit. Every reference day must match both
    recent days. The median weights each distinct local date once, including
    23-hour and 25-hour dates. The period energy ratio is a separate metric.
    """
    if service not in SERVICES:
        raise DataError("Unknown energy service")
    if not isinstance(today, date) or isinstance(today, datetime):
        raise DataError("Expected a local calendar date")
    dates = (today - timedelta(days=2), today - timedelta(days=1))
    result = ServiceComparison(service, dates)
    rows = _revisions(days, today, settings.lookback_days)
    if any(day not in rows for day in dates):
        return result
    recent = tuple(rows.pop(day) for day in dates)
    for row in recent:
        if reason := _unusable(row, service, settings):
            return replace(result, reason=reason)
    first, last = recent
    if first.source != last.source:
        return replace(result, reason="source_changed")
    method = _method(last, service)
    if _method(first, service) != method:
        return replace(result, reason="method_changed")
    if not _similar(first, last, settings):
        return replace(result, reason="conditions_changed")

    reference = [
        row
        for _, row in sorted(rows.items())
        if row.source == last.source
        and not _unusable(row, service, settings)
        and _method(row, service) == method
        and all(_similar(row, other, settings) for other in recent)
    ]
    baseline = None
    if len(reference) >= settings.min_days:
        value = median(getattr(row, service).cop for row in reference)
        if math.isfinite(value) and value > 0:
            baseline = value
    pair = getattr(last, service)
    return replace(
        result,
        reason=None if baseline is not None else "insufficient_history",
        baseline_days=tuple(row.day for row in reference),
        baseline_cop=baseline,
        recent_cops=tuple(getattr(row, service).cop for row in recent),
        recent_coverage=tuple(row.coverage for row in recent),
        recent_outside=tuple(row.outside for row in recent),
        recent_flow=tuple(row.flow for row in recent),
        source=last.source,
        method=pair.method,
        consumption_type=pair.consumption_type,
        production_type=pair.production_type,
    )
