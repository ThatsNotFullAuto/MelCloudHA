"""Read the ATW water report without retaining account data or synthetic chart points."""

import math
from datetime import UTC, datetime, timedelta

from .balance import Activity, exclude_gaps, merge_activities
from .energy import day_window
from .models import DataError, unit_id

WATER_PATH = "/report/v1/internaltemperatures"
WATER_FIELDS = ("flow_temperature", "return_temperature")
MAX_SAMPLE_AGE = 90 * 60
MAX_SAMPLE_DISTANCE = 5 * 60
_PREFIX = "REPORT.COMFORT_GRAPH.OVERLAY_KEY."
_LABELS = {
    _PREFIX + "HEATING": "heating",
    _PREFIX + "HOT_WATER": "dhw",
    _PREFIX + "COOLING": "cooling",
    _PREFIX + "LEGIONELLA": "legionella",
    _PREFIX + "FREEZE_STAT": "freeze",
}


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


def delta_t(flow, return_, now):
    """Compare only the latest two actual samples. No interpolation or nearest fallback."""
    if not flow or not return_ or now.tzinfo is None:
        return None
    for stamp, value in (flow, return_):
        if not 0 <= now.timestamp() - stamp <= MAX_SAMPLE_AGE or not math.isfinite(value):
            return None
    if abs(flow[0] - return_[0]) > MAX_SAMPLE_DISTANCE:
        return None
    return flow[1] - return_[1]


def _annotations(raw, identifier, zone, cutoff, stop):
    """Allow only explicitly labelled operating intervals. Unlabelled bands are gaps."""
    if not isinstance(raw, list):
        return (), ()
    gaps = []
    bands = []
    for band in raw:
        if not isinstance(band, dict):
            continue
        try:
            start = max(cutoff, _instant(band.get("xMin"), zone))
            end = min(stop, _instant(band.get("xMax"), zone))
        except (ValueError, TypeError, OverflowError):
            continue
        if end <= start:
            continue
        label = band.get("label")
        if isinstance(label, str) and label in _LABELS:
            bands.append((start, end, _LABELS[label]))
        elif not label:
            gaps.append((start, end))
    intervals = (Activity(identifier, *band) for band in bands)
    return merge_activities(exclude_gaps(intervals, gaps), cutoff), tuple(gaps)


def parse_water(raw, now, zone, identifier=None):
    if isinstance(raw, list) and len(raw) == 1:
        raw = raw[0]
    if not isinstance(raw, dict) or not isinstance(raw.get("datasets"), list):
        raise DataError("Invalid water report")
    scope = {}
    for key, value in raw.items():
        if isinstance(key, str) and key.casefold() in ("unitid", "period"):
            if key.casefold() in scope:
                raise DataError("Ambiguous water report")
            scope[key.casefold()] = value
    if identifier and "unitid" in scope:
        try:
            matches = unit_id(scope["unitid"]) == unit_id(identifier)
        except (ValueError, AttributeError, TypeError):
            matches = False
        if not matches:
            raise DataError("Unexpected water report unit")
    if str(scope.get("period", "Hourly")).casefold() != "hourly":
        raise DataError("Unexpected water report period")
    try:
        echo = _instant(raw.get("to"), zone)
    except (ValueError, TypeError, OverflowError):
        echo = None
    result = {}
    cutoff = now.astimezone(UTC) - timedelta(hours=24)
    if identifier:
        stop = min(now, echo) if echo else now
        intervals, gaps = _annotations(raw.get("annotations"), identifier, zone, cutoff, stop)
        if gaps:
            result["gaps"] = gaps
        if intervals:
            result["activities"] = intervals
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
        conflicts = set()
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
                    second = int(stamp.timestamp())
                    if second in values and values[second] != value:
                        conflicts.add(second)
                    values[second] = value
            except (TypeError, KeyError, ValueError, OverflowError):
                continue
        result[key] = sorted((t, v) for t, v in values.items() if t not in conflicts)
        if conflicts:
            result.setdefault("conflicts", {})[key] = tuple(sorted(conflicts))
    return result


class WaterReports:
    """Hold only the last point per ten-minute bucket for at most 24 hours."""

    def __init__(self, reader, zone):
        self.reader = reader
        self.zone = zone
        self.samples = {}
        self.invalid_flow = {}
        self.activities = {}
        self.gaps = {}
        self.failed = set()

    def delta_t(self, identifier, now):
        if identifier in self.failed:
            return None
        flow, return_ = (self.samples.get((identifier, key)) for key in WATER_FIELDS)
        return delta_t(flow[-1] if flow else None, return_[-1] if return_ else None, now)

    async def refresh(self, snapshots, now, paused):
        yesterday = now.astimezone(self.zone).date() - timedelta(days=1)
        cutoff, _ = day_window(yesterday, self.zone)
        self.activities = {
            unit: merge_activities(rows, cutoff)
            for unit, rows in self.activities.items()
            if unit in snapshots
        }
        self.samples = {k: v for k, v in self.samples.items() if k[0] in snapshots}
        self.invalid_flow = {
            unit: {t for t in stamps if t >= cutoff.timestamp()}
            for unit, stamps in self.invalid_flow.items()
            if unit in snapshots
        }
        self.gaps = {
            k: tuple(g for g in v if g[1] > cutoff) for k, v in self.gaps.items() if k in snapshots
        }
        self.failed.intersection_update(snapshots)
        for identifier, snapshot in snapshots.items():
            if paused():
                return
            declared = getattr(snapshot, "time_zone", None)
            if isinstance(declared, str) and declared and declared != str(self.zone):
                self.failed.add(identifier)
                self.activities.pop(identifier, None)
                for key in WATER_FIELDS:
                    self.samples.pop((identifier, key), None)
                continue
            try:
                series = await self.reader.water_report(identifier, now, self.zone)
                if paused():
                    return
            except Exception:
                self.failed.add(identifier)
                continue
            self.failed.discard(identifier)
            if gaps := series.get("gaps"):
                self.gaps[identifier] = tuple(
                    sorted(set(self.gaps.get(identifier, ())) | set(gaps))
                )
            if series.get("activities") or gaps:
                rows = (*self.activities.get(identifier, ()), *series.get("activities", ()))
                self.activities[identifier] = merge_activities(
                    exclude_gaps(rows, self.gaps.get(identifier, ())), cutoff
                )
            for key in WATER_FIELDS:
                bucket = {}
                old = self.samples.get((identifier, key), [])
                conflicts = set(series.get("conflicts", {}).get(key, ()))
                if key == "flow_temperature":
                    revoked = self.invalid_flow.setdefault(identifier, set())
                    revoked.difference_update(t for t, _ in series.get(key, ()))
                    revoked.update(conflicts)
                for stamp, value in [*old, *series.get(key, [])]:
                    if stamp not in conflicts and 0 <= now.timestamp() - stamp <= 86400:
                        slot = stamp // 600
                        if slot not in bucket or stamp >= bucket[slot][0]:
                            bucket[slot] = (stamp, value)
                self.samples[identifier, key] = sorted(bucket.values())
