"""Daily MELCloud Home ATW reports. No raw payloads or account data are retained."""

import math
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo

from .models import DataError, unit_id

REPORT_PATH = "/report/v1/combined-energy"


def report_params(identifier: str, day: date, zone: tzinfo) -> dict[str, str]:
    def boundary(local_day):
        instant = datetime.combine(local_day, time.min, tzinfo=zone).astimezone(UTC)
        return instant.strftime("%Y-%m-%dT%H:%M:%S.0000000Z")

    return {
        "unitId": unit_id(identifier),
        "period": "Daily",
        "from": boundary(day),
        "to": boundary(day + timedelta(days=1)),
    }


@dataclass(frozen=True)
class DayEnergy:
    day: date
    consumed: float | None
    produced: float | None

    @property
    def cop(self):
        if not self.consumed or self.produced is None:
            return None
        return round(self.produced / self.consumed, 3)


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


def _local_time(raw, zone):
    try:
        point = datetime.fromisoformat(raw)
    except (ValueError, TypeError):
        raise DataError("Invalid report timestamp") from None
    return point.astimezone(zone) if point.tzinfo else point.replace(tzinfo=zone)


def parse_day(raw, day: date, zone: tzinfo) -> DayEnergy:
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    if not isinstance(raw, dict):
        raise DataError("Expected one daily report")
    report = {k.casefold(): v for k, v in raw.items()}
    if report.get("from") and _local_time(report["from"], zone).date() != day:
        raise DataError("Unexpected report date")
    datasets = report.get("datasets") or []
    if not isinstance(datasets, list):
        raise DataError("Invalid energy series")

    def read(direction):
        total = _amount(report.get("total" + direction + "energyforperiod"))
        series = [
            item
            for item in datasets
            if isinstance(item, dict)
            and item.get("id", item.get("Id")) == "interval_energy_" + direction
        ]
        if len(series) > 1:
            raise DataError("Ambiguous energy series")
        if not series:
            return total
        points = series[0].get("data", series[0].get("Data"))
        if not isinstance(points, list):
            raise DataError("Missing daily samples")
        hours = {}
        for point in points:
            if not isinstance(point, dict):
                raise DataError("Invalid hourly sample")
            hour = _local_time(point.get("x", point.get("X")), zone)
            if hour.date() != day:
                continue
            value = _amount(point.get("y", point.get("Y")))
            if value is None:
                continue
            stamp = hour.astimezone(UTC)
            if stamp in hours and total is None:
                raise DataError("Ambiguous local hour")
            hours[stamp] = value
        if not hours:
            return total if total else None
        value = round(math.fsum(hours.values()), 6)
        # Prefer the hourly series for precision, unless the daily counter includes
        # extra coverage (notably a repeated autumn hour).
        if total is not None and abs(total - value) > 0.051:
            if not total and value > 0:
                raise DataError("Inconsistent daily total")
            return total
        return value

    result = DayEnergy(day, read("consumed"), read("produced"))
    if result.consumed is None and result.produced is None:
        raise DataError("No energy readings")
    return result
