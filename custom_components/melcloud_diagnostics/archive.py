"""Bounded local energy history. No raw reports, credentials or command history."""

import asyncio
import math
from dataclasses import dataclass, fields, replace
from datetime import date, datetime, timedelta

from .const import DOMAIN
from .core.balance import Activity, ServiceEnergy, daily_balance, exclude_gaps, merge_activities
from .core.energy import HOUR, DayEnergy, EnergyHour, day_window, source_kind, unaligned
from .core.models import DataError, timestamp, unit_id
from .core.telemetry import Source, utc
from .storage import JournalStore

DETAIL_DAYS = 90
MAX_INTERVALS = 512
KINDS = ("measured", "estimated", "unspecified")


@dataclass(frozen=True)
class ArchivedDay:
    """Independent kWh and coherent pairs. Closed means fetched after local midnight."""

    day: date
    consumed: float | None
    produced: float | None
    acquired_at: datetime
    closed: bool = True
    quality: str = "complete"
    method: str = "totals"
    source: str = "melcloud_home"
    consumption_type: str = "unspecified"
    production_type: str = "unspecified"
    outside: float | None = None
    flow: float | None = None
    heating: ServiceEnergy = ServiceEnergy()
    dhw: ServiceEnergy = ServiceEnergy()
    residual_consumed: float | None = None
    residual_produced: float | None = None
    coverage: float | None = None
    paired_hours: int = 0
    expected_hours: int = 24
    hours: tuple[EnergyHour, ...] = ()
    activities: tuple[Activity, ...] = ()
    flow_samples: tuple[tuple[int, float], ...] = ()

    @property
    def cop(self) -> float | None:
        return DayEnergy(self.day, self.consumed, self.produced, self.method).cop


def _quality(closed, method, paired, expected, consumed, produced):
    if method == "unpaired" or (consumed == 0 and produced):
        return "unavailable"
    if not closed or (method == "hourly" and paired < expected):
        return "partial"
    return "complete"


def _limits(today):
    # Current calendar month plus the preceding 23 months.
    first = date(today.year - 2, today.month, 1)
    first = (first + timedelta(days=31)).replace(day=1)
    return first, today - timedelta(days=DETAIL_DAYS - 1)


def _trim(rows, today):
    first, detail = _limits(today)
    kept = {}
    for key, row in rows.items():
        if row.day < first:
            continue
        if row.day < detail and (row.hours or row.activities or row.flow_samples):
            row = replace(row, hours=(), activities=(), flow_samples=())
        elif row.flow_samples and row.day < today - timedelta(days=1):
            # Only the two regularly refreshed days need rolling water samples.
            row = replace(row, flow_samples=())
        kept[key] = row
    return kept


def _mean(values):
    return math.fsum(values) / len(values) if values else None


def _record(snapshot, report, now, zone, activities, flow, previous, gaps=(), invalid_flow=()):
    """Update UTC slots once. Never mix independent counters into an hourly sum."""
    start, end = day_window(report.day, zone)
    expected = (end - start) // HOUR
    if (
        now < start
        # Low electrical load can leave an hour with heat only. It is not a conflict.
        or set(report.anomalies) - {"unaligned_hours"}
        or (report.consumed is None and report.produced is None)
        or (previous and previous.acquired_at > now)
        or (previous and previous.consumed and report.consumed == 0 and report.produced)
        or (previous and previous.method != "unpaired" and report.method == "unpaired")
    ):
        return None

    electric = source_kind(snapshot.capabilities, "Consumption")
    thermal = source_kind(snapshot.capabilities, "Production")
    hours = {}
    if previous and (previous.consumption_type, previous.production_type) == (electric, thermal):
        incremental = previous.method == report.method == "hourly"
        same_totals = previous.method == report.method == "totals" and (
            previous.consumed,
            previous.produced,
        ) == (report.consumed, report.produced)
        # A new series accompanying totals replaces the old allocation, even
        # when the totals are identical and the corrected slots are disjoint.
        if incremental or (same_totals and not report.hours):
            # The last open slot is provisional. A later gap cannot finalize it.
            hours.update((h.start, h) for h in previous.hours if h.end <= previous.acquired_at)
    seen = set()
    for h in report.hours:
        stamp = utc(h.start)
        if stamp in seen:
            return None
        seen.add(stamp)
        if stamp < now:
            hours[stamp] = replace(h, start=stamp)
    report = replace(report, hours=tuple(hours[t] for t in sorted(hours)), expected_hours=expected)
    if report.method == "hourly":
        if not hours or report.paired_hours != len(hours):
            return None
        report = replace(
            report,
            consumed=math.fsum(h.consumed for h in hours.values()),
            produced=math.fsum(h.produced for h in hours.values()),
        )
    closed = now >= end
    quality = _quality(
        closed, report.method, report.paired_hours, expected, report.consumed, report.produced
    )
    low_load = report.method == "totals" and unaligned(report.hours)
    if low_load and quality == "complete":
        quality = "partial"
    if previous and previous.quality == "complete" and quality != "complete" and not low_load:
        return None

    stop = min(now, end)
    evidence = merge_activities(
        (
            replace(a, end=min(stop, a.end))
            for a in (*(previous.activities if previous else ()), *activities)
            if a.unit == snapshot.id and a.start < stop
        ),
        start,
    )
    evidence = exclude_gaps(evidence, gaps)[-MAX_INTERVALS:]
    balance = daily_balance(snapshot.id, report, zone, evidence, now=now)

    def service(pair):
        if pair.method == "estimated":
            return replace(pair, consumption_type=electric, production_type=thermal)
        return pair

    # A rolling 24-hour report must not erase the morning of the previous day.
    samples = {}
    for stamp, value in (*(previous.flow_samples if previous else ()), *flow):
        if stamp in invalid_flow:
            continue
        if start.timestamp() <= stamp < end.timestamp() and stamp <= now.timestamp():
            slot = stamp // 600
            if slot not in samples or samples[slot][0] <= stamp:
                samples[slot] = (stamp, value)
    water = tuple(sorted(samples.values()))
    outside = [v for t, v in report.outside if start.timestamp() <= t < stop.timestamp()]
    # Preserve missing observations across updates, but never resurrect a
    # temperature invalidated by a later correction at the same timestamp.
    average_outside = _mean(outside)
    if not outside and previous and report.inventory.get("outside_temperature") != "invalid":
        average_outside = previous.outside
    return ArchivedDay(
        day=report.day,
        consumed=report.consumed,
        produced=report.produced,
        acquired_at=now,
        closed=closed,
        quality=quality,
        method=report.method,
        source=snapshot.source,
        consumption_type=electric,
        production_type=thermal,
        outside=average_outside,
        flow=(
            previous.flow
            if previous and not previous.flow_samples and not water
            else _mean([v for _, v in water])
        ),
        heating=service(balance.heating),
        dhw=service(balance.dhw),
        residual_consumed=balance.residual_consumed,
        residual_produced=balance.residual_produced,
        coverage=balance.coverage,
        paired_hours=report.paired_hours,
        expected_hours=expected,
        hours=report.hours,
        activities=evidence,
        flow_samples=water,
    )


def _require(condition):
    if not condition:
        raise DataError("Invalid energy archive record")


def _number(value, lower=0, upper=math.inf):
    _require(type(value) in (float, int) and lower <= value < upper)


def _validate(row, zone):
    start, end = day_window(row.day, zone)
    _require(start <= row.acquired_at and row.closed is (row.acquired_at >= end))
    _require(type(row.expected_hours) is int and row.expected_hours == (end - start) // HOUR)
    _require(type(row.paired_hours) is int and 0 <= row.paired_hours <= row.expected_hours)
    _require(row.method in ("totals", "hourly", "unpaired"))
    _require(
        row.source in Source and row.consumption_type in KINDS and row.production_type in KINDS
    )
    quality = _quality(
        row.closed, row.method, row.paired_hours, row.expected_hours, row.consumed, row.produced
    )
    # A closed day with unmatched hours stays partial after its details expire.
    _require(
        row.quality == quality
        or (row.quality == "partial" and quality == "complete" and row.method == "totals")
    )
    _require(row.consumed is not None or row.produced is not None)
    if row.method != "unpaired":
        _require(row.consumed is not None and row.produced is not None)
    if row.outside is not None:
        _number(row.outside, -100, 100)
    if row.flow is not None:
        _number(row.flow, -15, 100)
    stop = min(end, row.acquired_at)
    last = start - HOUR
    for hour in row.hours:
        _require(last < hour.start < stop and not (hour.start - start) % HOUR)
        _require(hour.consumed is not None or hour.produced is not None)
        for value in (hour.consumed, hour.produced):
            if value is not None:
                _number(value)
        last = hour.start
    if row.hours:
        paired = sum(h.consumed is not None and h.produced is not None for h in row.hours)
        _require(paired == row.paired_hours)
        if row.method == "hourly":
            _require(paired == len(row.hours))
            _require(math.fsum(h.consumed for h in row.hours) == row.consumed)
            _require(math.fsum(h.produced for h in row.hours) == row.produced)

    _require(len(row.activities) <= MAX_INTERVALS)
    _require(all(start <= a.start < a.end <= stop for a in row.activities))
    last_slot = -1
    for stamp, value in row.flow_samples:
        _require(type(stamp) is int and start.timestamp() <= stamp < end.timestamp())
        _require(stamp <= stop.timestamp() and stamp // 600 > last_slot)
        _number(value, -15, 100)
        last_slot = stamp // 600
    if row.flow_samples:
        _require(row.flow == _mean([v for _, v in row.flow_samples]))

    for service in (row.heating, row.dhw):
        _require(service.method in ("unavailable", "direct", "estimated"))
        _require(service.consumption_type in KINDS and service.production_type in KINDS)
        _require(service.standby_included is None or type(service.standby_included) is bool)
        _require(type(service.hours) is int and 0 <= service.hours <= row.paired_hours)
        _require(
            service.reason
            in (
                None,
                "no_attributed_hours",
                "zero_consumption",
                "missing_service_pair",
                "missing_totals",
                "invalid_service_pair",
                "totals_only",
                "no_hourly_pairs",
                "exceeds_totals",
            )
        )
        if service.method == "unavailable":
            _require(service.consumed is None and service.produced is None and not service.hours)
        else:
            _number(service.consumed)
            _number(service.produced)
            _require((service.method == "estimated") == bool(service.hours))
    _require(row.heating.hours + row.dhw.hours <= row.paired_hours)
    for field in ("consumed", "produced"):
        total = getattr(row, field)
        residual = getattr(row, "residual_" + field)
        used = sum(getattr(pair, field) or 0 for pair in (row.heating, row.dhw))
        if total is None:
            _require(residual is None and not used)
        else:
            _number(total)
            _number(residual)
            _require(math.isclose(used + residual, total, abs_tol=1e-12))
        if field == "consumed":
            if total:
                _number(row.coverage, 0, 101)
                _require(math.isclose(row.coverage, min(100.0, used / total * 100)))
            else:
                _require(row.coverage is None)


def _encode(rows, today):
    units = {}
    for (unit, _, _), row in rows.items():
        units.setdefault(unit, []).append(
            {
                **vars(row),
                "day": row.day.isoformat(),
                "acquired_at": row.acquired_at.isoformat(),
                "heating": vars(row.heating),
                "dhw": vars(row.dhw),
                "hours": [[h.start.isoformat(), h.consumed, h.produced] for h in row.hours],
                "activities": [
                    [a.start.isoformat(), a.end.isoformat(), a.mode, a.source]
                    for a in row.activities
                ],
                "flow_samples": [list(pair) for pair in row.flow_samples],
            }
        )
    return {"schema": 1, "through": today.isoformat(), "units": units}


_DAY_FIELDS = {f.name for f in fields(ArchivedDay)}
_SERVICE_FIELDS = {f.name for f in fields(ServiceEnergy)}


def _decode(data, zone):
    """Validate the entire snapshot before exposing any row or replacing the file."""
    _require(data.keys() == {"schema", "through", "units"})
    _require(type(data["schema"]) is int and data["schema"] == 1)
    _require(isinstance(data["units"], dict))
    through = date.fromisoformat(data["through"])
    first, detail = _limits(through)
    result = {}
    for unit, values in data["units"].items():
        _require(unit_id(unit) == unit and isinstance(values, list))
        _require(0 < len(values) <= 731 * len(Source))
        for value in values:
            _require(isinstance(value, dict) and value.keys() == _DAY_FIELDS)
            for service in ("heating", "dhw"):
                _require(
                    isinstance(value[service], dict) and value[service].keys() == _SERVICE_FIELDS
                )
            for key in ("hours", "activities", "flow_samples"):
                _require(isinstance(value[key], list))
            row = ArchivedDay(
                **{
                    **value,
                    "day": date.fromisoformat(value["day"]),
                    "acquired_at": timestamp(value["acquired_at"]),
                    "heating": ServiceEnergy(**value["heating"]),
                    "dhw": ServiceEnergy(**value["dhw"]),
                    "hours": tuple(EnergyHour(timestamp(t), c, p) for t, c, p in value["hours"]),
                    "activities": tuple(
                        Activity(unit, timestamp(s), timestamp(e), mode, source)
                        for s, e, mode, source in value["activities"]
                    ),
                    "flow_samples": tuple((t, v) for t, v in value["flow_samples"]),
                }
            )
            _validate(row, zone)
            key = (unit, row.source, row.day)
            _require(first <= row.day <= through and key not in result)
            _require(row.acquired_at.astimezone(zone).date() <= through)
            if row.day < detail:
                _require(not (row.hours or row.activities or row.flow_samples))
            elif row.method == "hourly":
                _require(row.hours)
            result[key] = row
    return result


class EnergyArchive:
    """Optional HA storage with a lock independent of fault and test persistence."""

    def __init__(self, hass, entry_id, zone):
        self.hass = hass
        self.zone = zone
        self.key = f"{DOMAIN}.energy.{entry_id}"
        self.store = JournalStore(
            hass, self.key, validator=lambda data: _decode(data, zone), clone_in_executor=True
        )
        self.error = None
        self._rows = {}
        self._through = date.min
        self._loaded = False
        self._lock = asyncio.Lock()
        self._backfill = asyncio.Lock()

    def days(self, unit, source="melcloud_home") -> tuple[ArchivedDay, ...]:
        """Never add alternative sources together."""
        return tuple(
            sorted(
                (v for (u, s, _), v in self._rows.items() if u == unit and s == source),
                key=lambda row: row.day,
            )
        )

    def first_day(self, unit, source="melcloud_home"):
        return min((row.day for row in self.days(unit, source)), default=None)

    async def async_load(self):
        async with self._lock:
            return await self._load()

    async def _load(self):
        try:
            data = await self.store.async_load()
            if data is None:
                rows, through = {}, date.min
            else:
                rows = await self.hass.async_add_executor_job(_decode, data, self.zone)
                through = date.fromisoformat(data["through"])
        except Exception:
            self._loaded = False
            self.error = "storage_error"
            return False
        self._rows, self._through = rows, through
        self._loaded = True
        self.error = None
        return True

    async def _commit(self, rows, through):
        try:
            data = await self.hass.async_add_executor_job(_encode, rows, through)
            await self.store.async_save(data)
        except Exception:
            # Even an unacknowledged write might have reached disk. Reload before retry.
            self._loaded = False
            self.error = "storage_error"
            return False
        self._rows, self._through = rows, through
        self.error = None
        return True

    async def async_record(
        self, snapshot, day: DayEnergy, now, *, activities=(), flow=(), gaps=(), invalid_flow=()
    ):
        """Apply one successful fetch. A failed or older sample never renews its age."""
        async with self._lock:
            if not self._loaded and not await self._load():
                return False
            try:
                now = utc(now)
                through = max(self._through, now.astimezone(self.zone).date())
                if day.day < _limits(through)[0] or unit_id(snapshot.id) != snapshot.id:
                    return False
                key = (snapshot.id, snapshot.source, day.day)
                previous = self._rows.get(key)
                row = _record(
                    snapshot, day, now, self.zone, activities, flow, previous, gaps, invalid_flow
                )
                if row is None:
                    return False
                _validate(row, self.zone)
                if row == previous:
                    return True
            except (ValueError, ArithmeticError, TypeError, AttributeError):
                return False
            staged = _trim({**self._rows, key: row}, through)
            # Do not release the lock while an executor write can still replace the file.
            task = asyncio.create_task(self._commit(staged, through))
            cancelled = False
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    cancelled = True
            if cancelled:
                raise asyncio.CancelledError
            return task.result()

    async def async_backfill(self, snapshot, reader, now, paused):
        """One manual run, oldest gap first. The reader owns HTTP Retry-After."""
        if self._backfill.locked():
            return "busy"
        declared = getattr(snapshot, "time_zone", None)
        if isinstance(declared, str) and declared and declared != str(self.zone):
            return "unsupported"
        if snapshot.source != "melcloud_home" or all(
            snapshot.capabilities.get("has" + kind + "Energy" + direction) is False
            for kind in ("Measured", "Estimated")
            for direction in ("Consumption", "Production")
        ):
            return "unsupported"
        async with self._backfill:
            if not self._loaded and not await self.async_load():
                return "storage_error"
            today = utc(now).astimezone(self.zone).date()
            result = "complete"
            for offset in range(7, 0, -1):
                if paused():
                    return "paused"
                day = today - timedelta(days=offset)
                key = (snapshot.id, snapshot.source, day)
                if (old := self._rows.get(key)) and old.quality == "complete":
                    continue
                try:
                    report = await reader.energy_day(snapshot.id, day, self.zone)
                except DataError:
                    result = "partial"
                    continue
                except Exception:
                    # Includes an active backoff, 429, authentication and transport errors.
                    return "unavailable"
                if paused():
                    return "paused"
                if report.day != day or not await self.async_record(snapshot, report, now):
                    if self.error:
                        return "storage_error"
                    result = "partial"
                elif self._rows[key].quality != "complete":
                    result = "partial"
            return result
