"""Bounded in-memory daily results independent of the diagnostic journal."""

import asyncio
from datetime import timedelta

from .balance import daily_balance, exclude_gaps, merge_activities, observed_interval
from .energy import AmbiguousReport, day_window, source_kind
from .models import DataError


class EnergyReports:
    def __init__(self, reader, zone):
        self.reader = reader
        self.zone = zone
        self.values = {}
        self.status = {}
        self.updated = {}
        self.timestamps = {}
        self.failures = {}
        self.activities = {}
        self._previous = {}
        self._balances = {}
        self.water = None
        self.updating_history = False

    def observe(self, snapshots, now):
        """Only bridge consecutive successful polls. An empty poll breaks every chain."""
        yesterday = now.astimezone(self.zone).date() - timedelta(days=1)
        cutoff, _ = day_window(yesterday, self.zone)
        for unit, current in snapshots.items():
            previous = self._previous.get(unit)
            if previous and previous.observed_at == current.observed_at:
                continue
            interval = observed_interval(previous, current)
            rows = self.activities.get(unit, ())
            self.activities[unit] = merge_activities((*rows, interval) if interval else rows, cutoff)
        self._previous = dict(snapshots)

    def evidence(self, identifier):
        observed = self.activities.get(identifier, ())
        annotations = self.water.activities.get(identifier, ()) if self.water else ()
        gaps = self.water.gaps.get(identifier, ()) if self.water else ()
        return exclude_gaps((*observed, *annotations), gaps)

    def balance(self, identifier, today, offset=0):
        """Share one calculation across sensors. Never allocate a still-open chart hour."""
        report = self.get(identifier, today, offset)
        if report is None:
            return None
        key = identifier, report.day
        acquired = self.timestamps.get(key, self.updated.get(identifier))
        evidence = self.evidence(identifier)
        previous = self._balances.get(key)
        if previous is None or previous[:3] != (report, acquired, evidence):
            result = daily_balance(identifier, report, self.zone, evidence, now=acquired)
            self._balances[key] = (report, acquired, evidence, result)
        return self._balances[key][3]

    def get(self, identifier, today, offset=0):
        return self.values.get((identifier, today - timedelta(days=offset)))

    async def refresh(self, snapshots, now, paused):
        today = now.astimezone(self.zone).date()
        yesterday = today - timedelta(days=1)
        self._balances.clear()
        self.activities = {k: v for k, v in self.activities.items() if k in snapshots}
        self.failures = {
            k: v
            for k, v in self.failures.items()
            if k[0] in snapshots and k[1] in (today, yesterday)
        }
        self.updated = {k: v for k, v in self.updated.items() if k in snapshots}
        self.status = {k: v for k, v in self.status.items() if k in snapshots}
        self.timestamps = {
            k: v
            for k, v in self.timestamps.items()
            if k[0] in snapshots and k[1] in (today, yesterday)
        }
        self.values = {
            k: v
            for k, v in self.values.items()
            if k[0] in snapshots
            and k[1] in (today, yesterday)
            and self.updated[k[0]].astimezone(self.zone).date() == today
        }
        for identifier, unit in snapshots.items():
            if paused():
                return
            flags = unit.capabilities
            declared = getattr(unit, "time_zone", None)
            if isinstance(declared, str) and declared and declared != str(self.zone):
                # Never silently interpret a different unit's wall clock in HA time.
                self.status[identifier] = "timezone_mismatch"
                for day in (today, yesterday):
                    self.values.pop((identifier, day), None)
                    self.failures[identifier, day] = "timezone_mismatch"
                continue
            if all(
                flags.get("has" + kind + "Energy" + direction) is False
                for kind in ("Measured", "Estimated")
                for direction in ("Consumption", "Production")
            ):
                self.status[identifier] = "unsupported"
                for day in (today, yesterday):
                    self.values.pop((identifier, day), None)
                    self.failures.pop((identifier, day), None)
                continue
            self.status[identifier] = "no_data"
            # A settled day is read again after midnight, even if a partial
            # sample of that day is already cached.
            for day in (today, yesterday):
                if paused():
                    return
                try:
                    value = await self.reader.energy_day(identifier, day, self.zone)
                    if paused():
                        return
                    if value.day != day:
                        raise DataError("Unexpected report date")
                except asyncio.CancelledError:
                    raise
                except DataError as err:
                    self.failures[identifier, day] = (
                        "ambiguous_hours" if isinstance(err, AmbiguousReport) else "invalid_report"
                    )
                    self.values.pop((identifier, day), None)
                    continue
                except Exception:
                    # An optional report cannot suppress ordinary diagnostics.
                    self.status[identifier] = "unavailable"
                    self.failures[identifier, day] = "unavailable"
                    self.values.pop((identifier, day), None)
                    if day == today:
                        self.values.pop((identifier, yesterday), None)
                        self.failures[identifier, yesterday] = "unavailable"
                    break
                self.values[identifier, day] = value
                self.failures.pop((identifier, day), None)
                self.timestamps[identifier, day] = now
                self.updated[identifier] = now
                if day == today:
                    self.status[identifier] = source_kind(flags, "Consumption")
                elif self.status[identifier] == "no_data":
                    self.status[identifier] = "yesterday_only"
