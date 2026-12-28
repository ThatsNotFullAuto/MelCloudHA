"""Read the ATW water report without retaining account data or synthetic chart points."""

import math
from datetime import UTC, datetime, timedelta

from .models import DataError, unit_id

WATER_PATH = "/report/v1/internaltemperatures"
WATER_FIELDS = ("flow_temperature", "return_temperature")


def water_params(identifier, now):
    if now.tzinfo is None:
        raise DataError("Missing timezone")
    stop = now.astimezone(UTC).replace(second=0, microsecond=0)
    fmt = "%Y-%m-%dT%H:%M:%S.0000000Z"
    return {
        "unitId": unit_id(identifier),
        "period": "Hourly",
        "from": (stop - timedelta(hours=8)).strftime(fmt),
        "to": stop.strftime(fmt),
    }


def _instant(raw, zone):
    # The service returns local labels. Skip ambiguous or non-existent clock labels.
    stamp = datetime.fromisoformat(raw)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=zone)
        if stamp.utcoffset() != stamp.replace(fold=1).utcoffset():
            raise ValueError("Ambiguous wall time")
    return stamp.astimezone(UTC)


def parse_water(raw, now, zone):
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    if not isinstance(raw, dict) or not isinstance(raw.get("datasets"), list):
        raise DataError("Invalid water report")
    try:
        echo = _instant(raw.get("to"), zone)
    except (ValueError, TypeError, OverflowError):
        echo = None
    result = {}
    cutoff = now.astimezone(UTC) - timedelta(hours=24)
    for dataset in raw["datasets"]:
        if not isinstance(dataset, dict):
            continue
        key = dataset.get("id")
        points = dataset.get("data")
        if key not in WATER_FIELDS or not isinstance(points, list):
            continue
        if key in result:
            raise DataError("Duplicate water series")
        values = {}
        # Without a known end stamp omit the last raw row, before any filtering.
        for point in points if echo is not None else points[:-1]:
            try:
                stamp = _instant(point["x"], zone)
                local = stamp.astimezone(zone)
                if stamp < cutoff or stamp > now or (echo is not None and stamp >= echo):
                    continue
                if local.minute == local.second == 0:
                    continue
                if isinstance(point["y"], bool):
                    continue
                value = float(point["y"])
                if math.isfinite(value) and -15 < value < 100:
                    values[int(stamp.timestamp())] = value
            except (TypeError, KeyError, ValueError, OverflowError):
                continue
        result[key] = sorted(values.items())
    return result


class WaterReports:
    """Hold only the last point per ten-minute bucket for at most 24 hours."""

    def __init__(self, reader, zone):
        self.reader = reader
        self.zone = zone
        self.samples = {}
        self.failed = set()

    async def refresh(self, snapshots, now, paused):
        for identifier in snapshots:
            if paused():
                return
            try:
                series = await self.reader.water_report(identifier, now, self.zone)
            except Exception:
                self.failed.add(identifier)
                continue
            self.failed.discard(identifier)
            for key in WATER_FIELDS:
                bucket = {}
                old = self.samples.get((identifier, key), [])
                for stamp, value in [*old, *series.get(key, [])]:
                    if 0 <= now.timestamp() - stamp <= 86400:
                        slot = stamp // 600
                        if slot not in bucket or stamp >= bucket[slot][0]:
                            bucket[slot] = (stamp, value)
                self.samples[identifier, key] = sorted(bucket.values())
