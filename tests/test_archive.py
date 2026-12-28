"""Disk-backed, entirely synthetic energy history and manual recovery checks."""

import asyncio
import json
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util.file import WriteError

from custom_components.melcloud_diagnostics.archive import (
    EnergyArchive,
    _record,
    _trim,
)
from custom_components.melcloud_diagnostics.core.balance import Activity
from custom_components.melcloud_diagnostics.core.cloud import CloudError
from custom_components.melcloud_diagnostics.core.energy import (
    HOUR,
    DayEnergy,
    EnergyHour,
    day_window,
    parse_day,
)
from custom_components.melcloud_diagnostics.core.models import DataError, Snapshot

from .conftest import NOW, UNIT

OTHER = "22222222-2222-4222-8222-222222222222"
DAY = NOW.date() - timedelta(days=1)
ROME = ZoneInfo("Europe/Rome")


@pytest.fixture
def snapshot(raw_unit):
    raw_unit["capabilities"].update(
        hasMeasuredEnergyConsumption=True, hasEstimatedEnergyProduction=True
    )
    return Snapshot.parse(raw_unit, NOW)


@pytest.fixture
async def history(tmp_path):
    hass = HomeAssistant(str(tmp_path))
    return EnergyArchive(hass, "synthetic", ROME)


def reboot(history):
    return EnergyArchive(history.hass, "synthetic", history.zone)


def path(history):
    return Path(history.store._store.path)


def hourly(day, *values):
    start, end = day_window(day, ROME)
    hours = tuple(EnergyHour(start + n * HOUR, c, p) for n, c, p in values)
    return DayEnergy(
        day,
        sum(h.consumed for h in hours),
        sum(h.produced for h in hours),
        "hourly",
        hours,
        (end - start) // HOUR,
    )


async def test_corrected_totals_replace_disjoint_allocation(history, snapshot):
    start, _ = day_window(DAY, ROME)
    modes = (
        Activity(UNIT, start, start + HOUR, "heating"),
        Activity(UNIT, start + HOUR, start + 2 * HOUR, "dhw"),
    )
    for slot in (0, 1):
        report = replace(hourly(DAY, (slot, 10, 30)), method="totals")
        assert await history.async_record(snapshot, report, NOW + slot * HOUR, activities=modes)
        history = reboot(history)
        assert await history.async_load()
        (row,) = history.days(UNIT)
        assert (row.heating.cop, row.dhw.cop) == ((None, 3) if slot else (3, None))
    assert await history.async_record(snapshot, DayEnergy(DAY, 10, 30), NOW + 2 * HOUR)
    assert history.days(UNIT)[0].dhw.cop == 3


async def test_conflict_revokes_old_outside_average_until_corrected(history, snapshot):
    for step, (values, average) in enumerate([([4], 4), ([4, 16], None), ([], None), ([6], 6)]):
        data = [{"x": f"{DAY}T08:00", "y": value} for value in values]
        report = parse_day(
            {
                "totalConsumedEnergyForPeriod": 10,
                "totalProducedEnergyForPeriod": 32,
                "datasets": [{"id": "outside_temperature", "data": data}],
            },
            DAY,
            ROME,
        )
        assert await history.async_record(snapshot, report, NOW + step * HOUR)
        history = reboot(history)
        assert await history.async_load()
        (row,) = history.days(UNIT)
        assert row.outside == average and row.cop == 3.2


async def test_open_day_keeps_valid_pair_and_revokes_flow(history, snapshot):
    sample = int(NOW.timestamp()) - 1
    valid = DayEnergy(NOW.date(), 10, 30)
    assert await history.async_record(snapshot, valid, NOW, flow=[(sample, 43)])
    assert not await history.async_record(snapshot, DayEnergy(NOW.date(), 0, 5), NOW + HOUR)
    assert history.days(UNIT)[0].cop == 3
    assert await history.async_record(snapshot, valid, NOW + HOUR, invalid_flow={sample})
    again = reboot(history)
    assert await again.async_load()
    assert again.days(UNIT)[0].flow is None
    assert await again.async_record(snapshot, valid, NOW + 2 * HOUR, flow=[(sample, 35)])
    assert again.days(UNIT)[0].flow == 35


async def test_two_restarts_and_same_utc_hour_correction_add_exactly_one(history, snapshot):
    start, _ = day_window(DAY, ROME)
    first = hourly(DAY, (0, 6, 24), (1, 2, 5), (2, 2, 3))
    activities = (
        Activity(UNIT, start, start + HOUR, "heating"),
        Activity(UNIT, start + HOUR, start + 2 * HOUR, "dhw"),
    )
    sample = int(start.timestamp())
    first = replace(first, outside=((sample, 2), (sample + 3600, 4)), inventory={"secret": "raw"})
    assert await history.async_load()
    assert await history.async_record(
        snapshot, first, NOW, activities=activities, flow=[(sample, 40)]
    )
    assert "secret" not in path(history).read_text()
    assert snapshot.name not in path(history).read_text()

    second = reboot(history)
    assert await second.async_load()
    (row,) = second.days(UNIT)
    assert row.closed and row.quality == "partial"
    assert row.consumed == 10 and row.cop == 3.2 and row.coverage == 80
    assert row.heating.cop == 4 and row.dhw.cop == 2.5
    assert (row.heating.consumption_type, row.heating.production_type) == ("measured", "estimated")
    assert row.residual_consumed == 2 and row.residual_produced == 3
    assert row.outside == 3 and row.flow == 40
    corrected = hourly(DAY, (0, 7, 24))
    for _ in range(2):
        assert await second.async_record(
            snapshot, corrected, NOW + HOUR, flow=[(sample + 3600, 44)]
        )
    third = reboot(history)
    assert await third.async_load()
    (later,) = third.days(UNIT)
    assert later.consumed == row.consumed + 1 and later.produced == 32
    assert later.heating.cop == 24 / 7 and later.cop == 32 / 11
    assert later.paired_hours == 3 and later.flow == 42 and later.outside == 3
    assert later.acquired_at == NOW + HOUR


async def test_sources_units_and_ages_stay_independent(history, snapshot):
    local = replace(snapshot, source="esphome")
    assert await history.async_record(snapshot, DayEnergy(DAY, 10, 30), NOW)
    assert await history.async_record(local, DayEnergy(DAY, 13, 30), NOW)
    assert await history.async_record(replace(snapshot, id=OTHER), DayEnergy(DAY, 20, 40), NOW)
    for bad in (
        DayEnergy(DAY, -1, 20),
        DayEnergy(DAY, True, 8),
        DayEnergy(DAY, float("nan"), 30),
        DayEnergy(DAY, None, None),
        DayEnergy(DAY, None, 25, "unpaired"),
        DayEnergy(DAY, 12, 30, anomalies=("inconsistent_totals",)),
    ):
        assert not await history.async_record(snapshot, bad, NOW + HOUR)
    assert not await history.async_record(snapshot, DayEnergy(DAY, 22, 30), NOW - HOUR)
    assert history.error is None
    again = reboot(history)
    assert await again.async_load()
    (cloud,) = again.days(UNIT)
    assert cloud.consumed == 10 and cloud.acquired_at == NOW
    assert again.days(UNIT, "esphome")[0].consumed == 13
    assert again.days(OTHER)[0].consumed == 20
    assert await again.async_record(snapshot, DayEnergy(DAY, 11, 30), NOW + HOUR)
    assert sum(row.consumed for row in again.days(UNIT)) == 11


@pytest.mark.parametrize(("day", "duration"), [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)])
async def test_dst_closed_day_and_unfinished_hour(history, snapshot, day, duration):
    start, end = day_window(day, ROME)
    report = hourly(day, *((i, 1, 3) for i in range(duration)))
    evidence = (Activity(UNIT, start, end, "heating"),)
    assert await history.async_record(snapshot, report, end - HOUR / 2, activities=evidence)
    (row,) = history.days(UNIT)
    assert not row.closed and row.quality == "partial"
    assert row.heating.hours == duration - 1
    assert await history.async_record(snapshot, report, end, activities=evidence)
    again = reboot(history)
    assert await again.async_load()
    (row,) = again.days(UNIT)
    assert row.closed and row.quality == "complete"
    assert row.paired_hours == row.expected_hours == row.heating.hours == duration
    assert len({h.start for h in row.hours}) == duration and row.consumed == duration


@pytest.mark.parametrize(
    "damage", ["json", "schema", "hour", "source", "duplicate", "extra", "kwh"]
)
async def test_corruption_blocks_only_history_and_preserves_backup(history, snapshot, damage):
    report = hourly(DAY, (0, 10, 32))
    assert await history.async_record(snapshot, report, NOW)
    file = path(history)
    original = file.read_bytes()
    envelope = json.loads(original)
    data = envelope["data"]
    (row,) = data["units"][UNIT]
    if damage == "schema":
        data["schema"] = 2
    elif damage == "hour":
        row["hours"][0][0] = NOW.isoformat()
    elif damage == "source":
        row["source"] = "unexpected"
    elif damage == "duplicate":
        data["units"][UNIT].append(row)
    elif damage == "extra":
        row["raw"] = "secret"
    elif damage == "kwh":
        row["consumed"] = -1
    damaged = b"{" if damage == "json" else json.dumps(envelope).encode()
    file.write_bytes(damaged)
    again = reboot(history)
    assert not await again.async_load()
    assert again.error == "storage_error" and not again.days(UNIT)
    assert not await again.async_record(snapshot, report, NOW)
    reader = AsyncMock()
    assert await again.async_backfill(snapshot, reader, NOW, lambda: False) == "storage_error"
    reader.energy_day.assert_not_awaited()
    assert file.read_bytes() == damaged
    file.write_bytes(original)
    assert await again.async_load()
    assert again.error is None and again.days(UNIT)[0].consumed == 10


async def test_failed_atomic_write_and_cancellation(history, snapshot, monkeypatch):
    assert await history.async_record(snapshot, DayEnergy(DAY, 10, 30), NOW)
    file = path(history)
    original = file.read_bytes()

    def fail(*args, **kwargs):
        raise WriteError("simulated failure")

    with monkeypatch.context() as patch:
        patch.setattr("homeassistant.helpers.storage.write_utf8_file_atomic", fail)
        assert not await history.async_record(snapshot, DayEnergy(DAY, 11, 30), NOW)
    assert history.error and history.days(UNIT)[0].consumed == 10 and file.read_bytes() == original
    entered, finish = asyncio.Event(), asyncio.Event()
    real = history.store.async_save

    async def delayed(data):
        entered.set()
        await finish.wait()
        await real(data)

    monkeypatch.setattr(history.store, "async_save", delayed)
    task = asyncio.create_task(history.async_record(snapshot, DayEnergy(DAY, 11, 30), NOW))
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    finish.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert history.error is None and history.days(UNIT)[0].consumed == 11
    assert await history.async_load() and history.days(UNIT)[0].consumed == 11


async def test_requested_recovery_pauses_restarts_at_first_gap_and_stops_on_429(history, snapshot):
    reader = AsyncMock()
    requests = []
    first = NOW.date() - timedelta(days=7)
    assert await history.async_record(snapshot, DayEnergy(first, 0, 0), NOW)

    async def fetch(unit, day, zone):
        assert unit == UNIT and zone == ROME
        requests.append(day)
        if len(requests) == 2:
            raise CloudError("Energy HTTP 429")
        return DayEnergy(day, 10, 30)

    reader.energy_day.side_effect = fetch
    assert await history.async_backfill(snapshot, reader, NOW, lambda: True) == "paused"
    assert not requests
    assert await history.async_backfill(snapshot, reader, NOW, lambda: False) == "unavailable"
    assert requests == [first + timedelta(days=n) for n in (1, 2)]
    restarted = reboot(history)
    assert (
        await restarted.async_backfill(snapshot, reader, NOW, lambda: len(requests) >= 4)
        == "paused"
    )
    assert requests[2:] == [first + timedelta(days=n) for n in (2, 3)]
    assert await restarted.async_backfill(snapshot, reader, NOW, lambda: False) == "complete"
    assert requests[4:] == [first + timedelta(days=n) for n in (3, 4, 5, 6)]
    assert restarted.first_day(UNIT) == first
    assert len(restarted.days(UNIT)) == 7
    reader.reset_mock()
    assert await restarted.async_backfill(snapshot, reader, NOW, lambda: False) == "complete"
    reader.energy_day.assert_not_awaited()


async def test_no_retry_loop_for_missing_day_or_two_simultaneous_requests(history, snapshot):
    entered, finish = asyncio.Event(), asyncio.Event()
    first = NOW.date() - timedelta(days=7)

    async def fetch(unit, day, zone):
        entered.set()
        await finish.wait()
        if day == first:
            raise DataError("synthetic absence")
        return DayEnergy(day, 8, 24)

    reader = AsyncMock()
    reader.energy_day.side_effect = fetch
    task = asyncio.create_task(history.async_backfill(snapshot, reader, NOW, lambda: False))
    await asyncio.wait_for(entered.wait(), 5)
    assert await history.async_backfill(snapshot, reader, NOW, lambda: False) == "busy"
    finish.set()
    assert await task == "partial"
    assert history.first_day(UNIT) == first + timedelta(days=1)
    assert reader.energy_day.await_count == 7


async def test_two_unit_retention_and_disk_timing(history, snapshot):
    # Seed with a single transaction to time real HA storage independently of cloud polling.
    rows = {}
    through = NOW.date()
    for unit in (UNIT, OTHER):
        device = replace(snapshot, id=unit)
        for offset in range(760):
            day = through - timedelta(days=offset)
            start, end = day_window(day, ROME)
            times = range((end - start) // HOUR)
            report = hourly(day, *((i, 1, 3) for i in times))
            report = replace(report, outside=((int(start.timestamp()), 5.2),))
            activities = (
                Activity(unit, start, start + HOUR, "dhw"),
                Activity(unit, start + HOUR, end, "heating"),
            )
            flow = [(int(start.timestamp()) + n * 600, 42.5) for n in range(138)]
            rows[unit, device.source, day] = _record(
                device, report, min(end, NOW), ROME, activities, flow, None
            )
    retained = _trim(rows, through)
    started = perf_counter()
    assert await history._commit(retained, through)
    initial = perf_counter() - started
    size = path(history).stat().st_size
    restarted = reboot(history)
    started = perf_counter()
    assert await restarted.async_load()
    read = perf_counter() - started
    for unit in (UNIT, OTHER):
        days = restarted.days(unit)
        assert restarted.first_day(unit) == date(2024, 11, 1)
        assert len(days) == (through - date(2024, 11, 1)).days + 1
        assert sum(bool(row.hours) for row in days) == 90
        assert sum(bool(row.flow_samples) for row in days) == 2
        assert days[0].heating.cop == 3 and days[0].flow == 42.5
        assert days[0].outside == 5.2 and not days[0].activities
    started = perf_counter()
    assert await restarted.async_record(snapshot, hourly(DAY, (0, 2, 5)), NOW)
    update = perf_counter() - started
    assert restarted.days(UNIT)[-2].consumed == 25
    assert restarted.days(OTHER)[-2].consumed == 24
    print(
        f"2 units, {len(retained)} days, {size} bytes, initial {initial:.3f}s, "
        f"restart {read:.3f}s, verified single-day update {update:.3f}s"
    )


async def test_later_explicit_gap_supersedes_stored_annotation_after_restart(history, snapshot):
    start, _ = day_window(DAY, ROME)
    report = hourly(DAY, (0, 3, 10), (1, 1, 2))
    evidence = (
        Activity(UNIT, start, start + HOUR, "heating"),
        Activity(UNIT, start + HOUR, start + 2 * HOUR, "dhw", "observed"),
    )
    assert await history.async_record(snapshot, report, NOW, activities=evidence)
    assert history.days(UNIT)[0].coverage == 100
    again = reboot(history)
    assert await again.async_record(snapshot, report, NOW + HOUR, gaps=((start, start + 2 * HOUR),))
    (updated,) = again.days(UNIT)
    assert updated.heating.consumed is None and updated.dhw.consumed == 1
    assert updated.coverage == 25 and updated.residual_consumed == 3


async def test_missing_last_hour_does_not_finalize_an_open_partial_slot(history, snapshot):
    _, end = day_window(DAY, ROME)
    report = hourly(DAY, *((i, 1, 3) for i in range(24)))
    assert await history.async_record(snapshot, report, end - HOUR / 2)
    again = reboot(history)
    assert await again.async_record(snapshot, hourly(DAY, (0, 1, 3)), end)
    (row,) = again.days(UNIT)
    assert row.quality == "partial" and row.paired_hours == 23
    assert row.closed and row.consumed == 23
