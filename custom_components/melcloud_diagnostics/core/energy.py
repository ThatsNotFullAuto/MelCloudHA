"""Daily MELCloud Home ATW reports. No raw payloads or account data are retained."""

import math
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from .models import DataError, unit_id

REPORT_PATH = "/report/v1/combined-energy"
# Allow for the cloud rounding its counters independently of the hourly chart.
TOTAL_TOLERANCE_KWH = 0.051
HOUR = timedelta(hours=1)


def day_window(day: date, zone: tzinfo) -> tuple[datetime, datetime]:
    """The two local midnights in UTC. The end is exclusive."""
    start = datetime.combine(day, time.min, tzinfo=zone)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


def report_params(identifier: str, day: date, zone: tzinfo) -> dict[str, str]:
    start, end = day_window(day, zone)
    fmt = "%Y-%m-%dT%H:%M:%S.0000000Z"
    return {
        "unitId": unit_id(identifier),
        "period": "Daily",
        "from": start.strftime(fmt),
        "to": end.strftime(fmt),
    }


@dataclass(frozen=True)
class EnergyHour:
    """One UTC hour. Missing readings do not imply zero consumption or production."""

    start: datetime
    consumed: float | None
    produced: float | None

    @property
    def end(self) -> datetime:
        return self.start + HOUR


def unaligned(hours) -> bool:
    """Both charts exist, but at least one hour appears in only one of them."""
    consumed = {h.start for h in hours if h.consumed is not None}
    produced = {h.start for h in hours if h.produced is not None}
    return bool(consumed and produced and consumed != produced)


def whole_kw_samples(hours) -> bool:
    """Recognize hourly kWh built by adding whole kW once a minute.

    Every value is then a multiple of 1/60 kWh. Multiples of 0.05 also occur in
    ordinary decimal readings, so at least one value must rule those out.
    """
    minutes = [v * 60 for h in hours for v in (h.consumed, h.produced) if v]
    return (
        len(minutes) >= 4
        and all(abs(m - round(m)) < 1e-3 for m in minutes)
        and any(round(m) % 3 for m in minutes)
    )


def active_hours(hours) -> int:
    return sum(bool(h.consumed or h.produced) for h in hours)


def rounding_range(consumed, produced, hidden) -> tuple[float, float] | None:
    """COP limits if up to `hidden` kWh were cut from each direction.

    Truncation to whole kW can hide up to 1 kWh in each active hour. These limits
    cover that effect only, not the accuracy of the manufacturer's estimates.
    """
    if not hidden or not consumed or produced is None:
        return None
    low, high = produced / (consumed + hidden), (produced + hidden) / consumed
    return (low, high) if math.isfinite(high) else None


@dataclass(frozen=True)
class DayEnergy:
    day: date
    consumed: float | None
    produced: float | None
    method: str = "totals"
    hours: tuple[EnergyHour, ...] = ()
    expected_hours: int = 24
    anomalies: tuple[str, ...] = ()
    outside: tuple[tuple[int, float], ...] = ()
    inventory: dict[str, int | str] = field(default_factory=dict, hash=False)

    @property
    def consumed_hours(self) -> int:
        return sum(h.consumed is not None for h in self.hours)

    @property
    def produced_hours(self) -> int:
        return sum(h.produced is not None for h in self.hours)

    @property
    def paired_hours(self) -> int:
        return sum(h.consumed is not None and h.produced is not None for h in self.hours)

    @property
    def cop(self) -> float | None:
        if self.method == "unpaired" or not self.consumed or self.produced is None:
            return None
        ratio = self.produced / self.consumed
        return ratio if math.isfinite(ratio) else None

    @property
    def cop_range(self) -> tuple[float, float] | None:
        if self.cop is None or not whole_kw_samples(self.hours):
            return None
        return rounding_range(self.consumed, self.produced, active_hours(self.hours))

    @property
    def quality(self) -> str:
        if self.cop is None:
            return "unavailable"
        if self.anomalies == ("unaligned_hours",):
            # Below 1 kW the cloud omits the electrical hour. Daily totals remain usable.
            return "partial"
        if self.anomalies:
            return "anomalous"
        if self.method == "hourly" and self.paired_hours < self.expected_hours:
            return "partial"
        return "complete"

    @property
    def reason(self) -> str | None:
        if self.method == "unpaired" and self.anomalies:
            return self.anomalies[0]
        if self.consumed is None:
            return "missing_consumption"
        if self.produced is None:
            return "missing_production"
        if self.consumed == 0:
            return "zero_consumption"
        if self.method == "unpaired":
            return "mixed_sources"
        if self.cop is None:
            return "invalid_report"
        if self.anomalies:
            return self.anomalies[0]
        if self.quality == "partial":
            return "partial_hours"
        return None


def source_kind(capabilities, direction):
    """Report only what the unit explicitly declares."""
    measured = capabilities.get("hasMeasuredEnergy" + direction)
    estimated = capabilities.get("hasEstimatedEnergy" + direction)
    if measured is True and estimated is not True:
        return "measured"
    if estimated is True and measured is not True:
        return "estimated"
    return "unspecified"


def _amount(raw):
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (str, float, int)):
        raise DataError("Invalid energy amount")
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        raise DataError("Invalid energy amount") from None
    if not math.isfinite(value) or value < 0:
        raise DataError("Invalid energy amount")
    return value


class _AmbiguousHour(DataError):
    """A local clock label alone cannot identify the reported interval."""


class AmbiguousReport(DataError):
    """No usable counter or series survived interval validation."""


def _instant(raw, zone):
    try:
        stamp = datetime.fromisoformat(raw)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=zone)
            if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
                raise _AmbiguousHour("Ambiguous local hour")
        return stamp.astimezone(UTC)
    except _AmbiguousHour:
        raise
    except (TypeError, ValueError, OverflowError):
        raise DataError("Invalid report timestamp") from None


def _points(datasets, key):
    """Return only the requested series. Distinguish an empty chart from an absent one."""
    series = [
        item
        for item in datasets
        if isinstance(item, dict) and item.get("id", item.get("Id")) == key
    ]
    if not series:
        return None
    if len(series) > 1:
        raise _AmbiguousHour("Duplicate energy series")
    points = series[0].get("data", series[0].get("Data"))
    if not isinstance(points, list):
        raise DataError("Missing daily samples")
    return points


def _hours(points, window, zone):
    start, end = window
    hours = {}
    for point in points:
        if not isinstance(point, dict):
            raise DataError("Invalid hourly sample")
        stamp = _instant(point.get("x", point.get("X")), zone)
        if not start <= stamp < end:
            continue
        if (stamp - start) % HOUR or stamp + HOUR > end:
            raise DataError("Unexpected hourly interval")
        value = _amount(point.get("y", point.get("Y")))
        if value is None:
            continue
        if stamp in hours:
            raise _AmbiguousHour("Duplicate energy hour")
        hours[stamp] = value
    return hours


def _disagrees(total, value):
    # Keep the threshold inclusive despite binary floating-point subtraction.
    return abs(total - value) > TOTAL_TOLERANCE_KWH + 1e-12


def _read(report, datasets, direction, window, zone, anomalies, inventory):
    field_name = "total" + direction + "energyforperiod"
    counter = "total_" + direction
    key = "interval_energy_" + direction
    inventory[counter] = "empty" if field_name in report else "absent"
    try:
        total = _amount(report.get(field_name))
        if total is not None:
            inventory[counter] = "available"
    except DataError:
        inventory[counter] = "invalid"
        anomalies.add("invalid_report")
        total = None
    inventory[key] = "invalid"
    inventory[key + "_points"] = 0
    try:
        points = _points(datasets, key)
        hours = _hours(points or (), window, zone)
        value = math.fsum(hours.values()) if hours else None
    except _AmbiguousHour:
        anomalies.add("ambiguous_hours")
        return total, {}, None
    except (DataError, OverflowError):
        anomalies.add("invalid_report")
        return total, {}, None
    inventory[key] = "available" if hours else ("absent" if points is None else "empty")
    inventory[key + "_points"] = len(hours)
    if total is not None and value is not None and _disagrees(total, value):
        anomalies.add("inconsistent_totals")
    return total, hours, value


def _outside(datasets, window, zone, inventory):
    """Keep the chart's own times, even when no kWh sample exists at those times."""
    key = "outside_temperature"
    inventory[key + "_points"] = 0
    try:
        points = _points(datasets, key)
    except DataError:
        inventory[key] = "invalid"
        return ()
    if not points:
        inventory[key] = "absent" if points is None else "empty"
        return ()
    start, end = window
    values = {}
    invalid = False
    for point in points:
        if not isinstance(point, dict):
            invalid = True
            continue
        try:
            stamp = _instant(point.get("x", point.get("X")), zone)
            raw = point.get("y", point.get("Y"))
            if not start <= stamp < end or raw is None:
                continue
            value = float(raw)
            if isinstance(raw, bool) or not math.isfinite(value) or not -100 < value < 100:
                invalid = True
                continue
        except (ValueError, TypeError, OverflowError):
            invalid = True
            continue
        instant = int(stamp.timestamp())
        if instant in values and values[instant] != value:
            invalid = True
            values[instant] = None
        else:
            values[instant] = value
    series = tuple(sorted((stamp, value) for stamp, value in values.items() if value is not None))
    inventory[key + "_points"] = len(series)
    inventory[key] = "invalid" if invalid else ("available" if series else "empty")
    return series


def _validate_period(report, identifier):
    period = report.get("period")
    if period is not None and (not isinstance(period, str) or period.casefold() != "daily"):
        raise DataError("Unexpected report period")
    if identifier is not None and "unitid" in report:
        try:
            matches = unit_id(report["unitid"]) == unit_id(identifier)
        except (ValueError, AttributeError, TypeError):
            matches = False
        if not matches:
            raise DataError("Unexpected report unit")


def _wrong_day(datasets, start, end, zone):
    """Without echoed dates, check each chart independently against the requested day."""
    for series in datasets:
        if not isinstance(series, dict) or series.get("id", series.get("Id")) not in (
            "interval_energy_consumed",
            "interval_energy_produced",
        ):
            continue
        points = series.get("data", series.get("Data"))
        if not isinstance(points, list):
            continue
        outside = False
        local = False
        for point in points:
            if not isinstance(point, dict):
                continue
            try:
                stamp = _instant(point.get("x", point.get("X")), zone)
                if not start <= stamp < end:
                    outside = True
                    continue
                if (stamp - start) % HOUR or stamp + HOUR > end:
                    continue
                # Midnight placeholders cannot establish a date. A true zero can.
                if _amount(point.get("y", point.get("Y"))) is not None:
                    local = True
                    break
            except DataError:
                continue
        if outside and not local:
            return True
    return False


def parse_day(raw, day: date, zone: tzinfo, *, identifier: str | None = None) -> DayEnergy:
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    if not isinstance(raw, dict):
        raise DataError("Expected one daily report")
    report = {}
    for k, value in raw.items():
        if isinstance(k, str):
            key = k.casefold()
            if key in report:
                raise DataError("Ambiguous report field")
            report[key] = value
    _validate_period(report, identifier)
    start, end = day_window(day, zone)
    if "from" in report and _instant(report["from"], zone) != start:
        raise DataError("Unexpected report start")
    # The response may use an inclusive 23:59:59 local end instead of the
    # exclusive next midnight requested in UTC.
    if "to" in report and not end - timedelta(seconds=1) <= _instant(report["to"], zone) <= end:
        raise DataError("Unexpected report end")
    anomalies = set()
    datasets = report.get("datasets", [])
    if not isinstance(datasets, list):
        anomalies.add("invalid_report")
        datasets = []

    if "from" not in report and "to" not in report and _wrong_day(datasets, start, end, zone):
        raise DataError("Unexpected daily chart")
    window = (start, end)
    inventory = {"service_fields": "unverified"}
    electric, consumed, sum_in = _read(
        report, datasets, "consumed", window, zone, anomalies, inventory
    )
    thermal, produced, sum_out = _read(
        report, datasets, "produced", window, zone, anomalies, inventory
    )
    inventory["paired_hours"] = len(consumed.keys() & produced.keys())
    outside = _outside(datasets, window, zone, inventory)
    if electric is not None and thermal is not None:
        method = "totals"
        # A counter cannot legitimately read zero when its chart shows more
        # than the rounding allowance. Do not publish a spurious zero COP.
        if (electric == 0 and sum_in and _disagrees(0, sum_in)) or (
            thermal == 0 and sum_out and _disagrees(0, sum_out)
        ):
            method = "unpaired"
    elif consumed and consumed.keys() == produced.keys():
        method = "hourly"
        electric, thermal = sum_in, sum_out
    else:
        # Retain independent kWh, but never divide a counter by an hourly sum.
        method = "unpaired"
        if electric is None:
            electric = sum_in
        if thermal is None:
            thermal = sum_out
    if electric is None and thermal is None and not outside:
        if "ambiguous_hours" in anomalies:
            raise AmbiguousReport("Ambiguous energy intervals")
        raise DataError("No energy readings")
    hours = tuple(
        EnergyHour(stamp, consumed.get(stamp), produced.get(stamp))
        for stamp in sorted(consumed.keys() | produced.keys())
    )
    if unaligned(hours):
        anomalies.add("unaligned_hours")
    return DayEnergy(
        day,
        electric,
        thermal,
        method=method,
        hours=hours,
        expected_hours=(end - start) // HOUR,
        anomalies=tuple(sorted(anomalies)),
        outside=outside,
        inventory=inventory,
    )
