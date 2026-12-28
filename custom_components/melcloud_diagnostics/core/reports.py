"""Bounded in-memory daily results independent of the diagnostic journal."""

import asyncio
from datetime import timedelta

from .energy import AmbiguousReport, source_kind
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

    def get(self, identifier, today, offset=0):
        return self.values.get((identifier, today - timedelta(days=offset)))

    async def refresh(self, snapshots, now, paused):
        today = now.astimezone(self.zone).date()
        yesterday = today - timedelta(days=1)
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
