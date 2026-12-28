"""On-demand summaries of one unit and source. All dates are local and inclusive."""

import math
from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from .balance import ServiceEnergy
from .energy import active_hours, rounding_range, whole_kw_samples
from .models import DataError

if TYPE_CHECKING:
    from ..archive import ArchivedDay


def _check_date(value):
    if not isinstance(value, date) or isinstance(value, datetime):
        raise DataError("Expected a local calendar date")


def period_bounds(
    period: str, today: date, *, start: date | None = None, end: date | None = None
) -> tuple[date, date]:
    """Return calendar periods through today or an explicit historical range."""
    _check_date(today)
    if period in ("7d", "30d"):
        return today - timedelta(days=6 if period == "7d" else 29), today
    if period == "month":
        return today.replace(day=1), today
    if period == "year":
        return today.replace(month=1, day=1), today
    if period != "custom":
        raise DataError("Unknown energy period")
    _check_date(start)
    _check_date(end)
    if not start <= end <= today:
        raise DataError("Invalid custom period")
    return start, end


@dataclass(frozen=True)
class Tariff:
    """Variable price per electrical kWh from local midnight until the next tariff."""

    effective: date
    price: float
    currency: str

    def __post_init__(self):
        _check_date(self.effective)
        if (
            not isinstance(self.price, (float, int))
            or isinstance(self.price, bool)
            or not 0 <= self.price < math.inf
        ):
            raise DataError("Invalid price per kWh")
        code = self.currency.strip() if isinstance(self.currency, str) else ""
        if len(code) != 3 or not code.isascii() or not code.isalpha():
            raise DataError("Invalid tariff currency")
        object.__setattr__(self, "currency", code.upper())


@dataclass(frozen=True)
class PeriodSummary:
    """Independent energy sums, sums suitable for COP, and pricing coverage."""

    start: date
    end: date
    expected_days: int
    available_days: int
    complete_days: int
    paired_days: int
    quality: str
    consumed: float | None
    produced: float | None
    paired_consumed: float | None
    paired_produced: float | None
    heating: ServiceEnergy
    dhw: ServiceEnergy
    cost: float | None
    currency: str | None
    priced_days: int
    cost_quality: str
    cop_range: tuple[float, float] | None = None

    @property
    def coverage(self) -> float:
        """Percent of requested calendar days with complete closed reports."""
        return 100 * self.complete_days / self.expected_days

    @property
    def cop(self) -> float | None:
        if not self.paired_consumed or self.paired_produced is None:
            return None
        value = self.paired_produced / self.paired_consumed
        return value if math.isfinite(value) else None


def _days_in_range(days, start, end):
    """Use a single revision per date, independently of load order and retries."""
    latest = {}
    for row in days:
        if not start <= row.day <= end:
            continue
        old = latest.get(row.day)
        if old is not None and old.source != row.source:
            raise DataError("Select one energy source")
        if old is None or row.acquired_at >= old.acquired_at:
            latest[row.day] = row
    if len({row.source for row in latest.values()}) > 1:
        raise DataError("Select one energy source")
    return [latest[day] for day in sorted(latest)]


def _sum(values):
    present = [v for v in values if v is not None]
    return math.fsum(present) if present else None


def _service(readings):
    """Each service has its own set of paired days and no implied missing zeros."""
    pairs = [
        item
        for item in readings
        if item.method in ("direct", "estimated")
        and item.consumed is not None
        and item.produced is not None
        and (item.consumed > 0 or item.produced == 0)
    ]
    if not pairs:
        return ServiceEnergy(reason="no_service_pairs")

    def common(field, default):
        values = {getattr(item, field) for item in pairs}
        return values.pop() if len(values) == 1 else default

    consumed = math.fsum(item.consumed for item in pairs)
    return ServiceEnergy(
        consumed=consumed,
        produced=math.fsum(item.produced for item in pairs),
        method=common("method", "estimated"),
        reason=None if consumed else "zero_consumption",
        hours=sum(item.hours for item in pairs),
        standby_included=(
            True
            if any(item.standby_included for item in pairs)
            else common("standby_included", None)
        ),
        consumption_type=common("consumption_type", "unspecified"),
        production_type=common("production_type", "unspecified"),
    )


def _cost(rows, tariffs, quality):
    """Price only known electrical readings. Never add amounts in different currencies."""
    schedule = {}
    for rate in tariffs:
        if rate.effective in schedule and rate != schedule[rate.effective]:
            raise DataError("Conflicting tariff dates")
        schedule[rate.effective] = rate
    dates = sorted(schedule)
    amounts = []
    currencies = set()
    for row in rows:
        index = bisect_right(dates, row.day)
        if row.consumed is None or not index:
            continue
        rate = schedule[dates[index - 1]]
        currencies.add(rate.currency)
        amounts.append(Decimal(str(row.consumed)) * Decimal(str(rate.price)))
    if not amounts:
        return None, None, 0, "unavailable"
    if len(currencies) != 1:
        return None, None, len(amounts), "mixed_currency"
    status = "complete" if quality == "complete" and len(amounts) == len(rows) else "partial"
    return float(sum(amounts)), currencies.pop(), len(amounts), status


def summarize(
    days: Iterable["ArchivedDay"],
    start: date,
    end: date,
    tariffs: Iterable[Tariff] = (),
) -> PeriodSummary:
    """Rebuild from corrected daily rows without extrapolating missing days.

    A partial report can contribute its coherent kWh pair to the ratio and its
    actual consumption to cost. It never counts as a complete day of coverage.
    """
    _check_date(start)
    _check_date(end)
    if end < start:
        raise DataError("Reversed energy period")
    expected = (end - start).days + 1
    rows = _days_in_range(days, start, end)
    available = sum(d.consumed is not None or d.produced is not None for d in rows)
    complete = sum(
        d.closed
        and d.quality == "complete"
        and (d.cop is not None or (d.consumed == 0 and d.produced == 0))
        for d in rows
    )
    quality = "complete" if complete == expected else "partial" if available else "unavailable"
    pairs = [
        row
        for row in rows
        if row.quality in ("complete", "partial")
        and row.method in ("totals", "hourly")
        and row.cop is not None
    ]
    paired_consumed = _sum(row.consumed for row in pairs)
    paired_produced = _sum(row.produced for row in pairs)
    # Expired hourly details leave the limits of the whole period unknown.
    hours = [hour for row in pairs for hour in row.hours]
    known = all(row.hours for row in pairs) and whole_kw_samples(hours)
    cost, currency, priced, cost_quality = _cost(rows, tariffs, quality)
    return PeriodSummary(
        start=start,
        end=end,
        expected_days=expected,
        available_days=available,
        complete_days=complete,
        paired_days=len(pairs),
        quality=quality,
        consumed=_sum(row.consumed for row in rows),
        produced=_sum(row.produced for row in rows),
        paired_consumed=paired_consumed,
        paired_produced=paired_produced,
        heating=_service(row.heating for row in rows),
        dhw=_service(row.dhw for row in rows),
        cost=cost,
        currency=currency,
        priced_days=priced,
        cost_quality=cost_quality,
        cop_range=(
            rounding_range(paired_consumed, paired_produced, active_hours(hours)) if known else None
        ),
    )
