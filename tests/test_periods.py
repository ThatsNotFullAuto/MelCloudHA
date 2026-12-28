"""Synthetic C3 and T03 checks using the archive's public daily records."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant

from custom_components.melcloud_diagnostics.archive import ArchivedDay, EnergyArchive
from custom_components.melcloud_diagnostics.core.balance import ServiceEnergy
from custom_components.melcloud_diagnostics.core.energy import DayEnergy
from custom_components.melcloud_diagnostics.core.models import DataError, Snapshot
from custom_components.melcloud_diagnostics.core.periods import Tariff, period_bounds, summarize

from .conftest import UNIT

DAY = date(2026, 3, 29)
TOMORROW = DAY + timedelta(days=1)
NOW = datetime(2026, 3, 31, 0, 5, tzinfo=UTC)
FIRST = ArchivedDay(DAY, 10, 30, NOW)
SECOND = ArchivedDay(TOMORROW, 2, 8, NOW)
RATE = Tariff(DAY, 0.25, "eur")


@pytest.mark.parametrize(
    ("period", "first"),
    [
        ("7d", date(2024, 2, 24)),
        ("30d", date(2024, 2, 1)),
        ("month", date(2024, 3, 1)),
        ("year", date(2024, 1, 1)),
    ],
)
def test_inclusive_calendar_periods_across_leap_day(period, first):
    today = date(2024, 3, 1)
    assert period_bounds(period, today) == (first, today)


def test_custom_calendar_range():
    assert period_bounds("custom", TOMORROW, start=DAY, end=DAY) == (DAY, DAY)
    for start, end in ((DAY, None), (TOMORROW, DAY), (DAY, TOMORROW), (NOW, DAY)):
        with pytest.raises(DataError):
            period_bounds("custom", DAY, start=start, end=end)
    with pytest.raises(DataError):
        period_bounds("invalid", DAY)
    with pytest.raises(DataError):
        summarize([], TOMORROW, DAY)


def test_ratio_of_sums_and_coverage_never_extrapolate_the_month():
    start, end = period_bounds("month", NOW.date())
    rows = (FIRST, SECOND, replace(FIRST, day=start - timedelta(days=1)))
    p = summarize(rows, start, end, [RATE])
    assert p.expected_days == 31 and p.available_days == p.complete_days == p.paired_days == 2
    assert p.coverage == 200 / 31 and p.quality == "partial"
    assert p.consumed == p.paired_consumed == 12 and p.produced == p.paired_produced == 38
    assert p.cop == 38 / 12
    assert p.cost == 3 and p.currency == "EUR" and p.cost_quality == "partial"


def test_rebuild_after_midnight_late_correction_and_repeated_fetches():
    # 22:01 UTC is already the following local day after the spring transition.
    midnight = datetime(2026, 3, 29, 22, 1, tzinfo=UTC)
    assert midnight.astimezone(ZoneInfo("Europe/Rome")).date() == TOMORROW
    original = replace(FIRST, acquired_at=midnight)
    revised = replace(original, consumed=11, acquired_at=midnight + timedelta(hours=5))
    rates = [Tariff(TOMORROW, 0.40, "EUR"), RATE]
    initial = summarize([original, SECOND], DAY, TOMORROW, rates)
    replay = [original, revised, SECOND, revised, original]
    result = summarize(replay, DAY, TOMORROW, rates)
    assert result.consumed == initial.consumed + 1 == 13
    assert result.cop == 38 / 13 and result.cost == 3.55
    assert result.cost_quality == result.quality == "complete"
    assert result == summarize(reversed(replay), DAY, TOMORROW, rates)
    assert result == summarize([revised, SECOND], DAY, TOMORROW, rates)
    assert summarize(replay, DAY, DAY, rates).cost == 2.75


async def test_two_archive_reloads_reprice_yesterday_once(tmp_path, raw_unit):
    zone = ZoneInfo("Europe/Rome")
    before = datetime(2026, 3, 29, 21, 59, tzinfo=UTC)
    after = before + timedelta(minutes=2)
    snapshot = Snapshot.parse(raw_unit, before)
    rates = (RATE, Tariff(TOMORROW, 0.40, "EUR"))

    async def reopen():
        archive = EnergyArchive(HomeAssistant(str(tmp_path)), "synthetic", zone)
        assert await archive.async_load()
        return archive

    archive = await reopen()
    assert await archive.async_record(snapshot, DayEnergy(DAY, 10, 30), before)
    initial = summarize(archive.days(UNIT), DAY, DAY, rates)
    assert initial.quality == "partial" and initial.cost == 2.50

    archive = await reopen()
    assert summarize(archive.days(UNIT), DAY, DAY, rates) == initial
    for _ in range(2):
        assert await archive.async_record(snapshot, DayEnergy(DAY, 11, 30), after)
    assert await archive.async_record(snapshot, DayEnergy(TOMORROW, 2, 8), after)
    corrected = summarize(archive.days(UNIT), DAY, DAY, rates)
    assert corrected.quality == "complete" and corrected.consumed == initial.consumed + 1
    assert corrected.cost == 2.75 and corrected.cop == 30 / 11

    archive = await reopen()
    assert summarize(archive.days(UNIT), DAY, DAY, rates) == corrected
    period = summarize(archive.days(UNIT), DAY, TOMORROW, rates)
    assert period.available_days == 2 and period.complete_days == 1
    assert period.consumed == 13 and period.cost == 3.55 and period.cop == 38 / 13


def test_independent_energy_kept_out_of_cop_but_known_electricity_has_cost():
    unpaired = replace(SECOND, consumed=3, produced=None, method="unpaired", quality="unavailable")
    p = summarize([FIRST, unpaired], DAY, TOMORROW, [RATE])
    assert p.available_days == 2 and p.paired_days == p.complete_days == 1
    assert p.consumed == 13 and p.produced == 30
    assert p.paired_consumed == 10 and p.paired_produced == 30 and p.cop == 3
    assert p.coverage == 50 and p.cost == 3.25 and p.cost_quality == "partial"
    p = summarize([replace(unpaired, consumed=None, produced=6)], DAY, TOMORROW, [RATE])
    assert p.consumed is p.cop is p.cost is None and p.produced == 6


def test_open_period_with_partial_pairs_has_partial_cost_and_coverage():
    partial = replace(SECOND, method="hourly", quality="partial", closed=False, paired_hours=2)
    p = summarize([FIRST, partial], DAY, TOMORROW, [RATE])
    assert p.quality == "partial" and p.paired_days == 2 and p.cop == 38 / 12
    assert p.complete_days == 1 and p.coverage == 50
    assert p.cost == 3 and p.priced_days == 2 and p.cost_quality == "partial"


def test_zero_missing_and_no_default_price():
    p = summarize([], DAY, TOMORROW, [RATE])
    assert p.available_days == p.paired_days == p.priced_days == 0
    assert p.consumed is p.produced is p.cop is p.cost is None
    assert p.quality == p.cost_quality == "unavailable"
    p = summarize([replace(FIRST, consumed=0, produced=0)], DAY, DAY, [RATE])
    assert p.coverage == 100 and p.cop is None and p.cost == p.produced == p.consumed == 0
    p = summarize([FIRST], DAY, DAY)
    assert p.consumed == 10 and p.cop == 3 and p.cost is p.currency is None
    assert p.cost_quality == "unavailable" and p.priced_days == 0


async def test_positive_production_without_consumption_does_not_certify_the_period(
    tmp_path, raw_unit
):
    hass = HomeAssistant(str(tmp_path))
    archive = EnergyArchive(hass, "zero", UTC)
    snapshot = Snapshot.parse(raw_unit, NOW)
    assert await archive.async_record(snapshot, DayEnergy(DAY, 10, 30), NOW)
    assert await archive.async_record(snapshot, DayEnergy(TOMORROW, 0, 5), NOW)
    rows = archive.days(UNIT)
    assert rows[-1].quality == "unavailable"
    for pair in (rows, [FIRST, replace(SECOND, consumed=0, produced=5)]):
        p = summarize(pair, DAY, TOMORROW)
        assert p.coverage == 50 and p.quality == "partial"
        assert p.paired_days == 1 and p.paired_produced == 30 and p.produced == 35
        assert p.cop == 3


def test_tariff_schedule_and_currency_change():
    later = Tariff(TOMORROW, 0.30, " EUR ")
    rows = [FIRST, SECOND]
    p = summarize(rows, DAY, TOMORROW, [later])
    assert p.cost == 0.60 and p.priced_days == 1 and p.cost_quality == "partial"
    p = summarize(rows, DAY, TOMORROW, [later, RATE, RATE])
    assert p.cost == 3.10 and p.priced_days == 2 and p.cost_quality == "complete"
    p = summarize(rows, DAY, TOMORROW, [RATE, Tariff(TOMORROW, 0.30, "USD")])
    assert p.cost is p.currency is None and p.cost_quality == "mixed_currency"
    p = summarize(rows, DAY, TOMORROW, [Tariff(DAY, 0, "EUR")])
    assert p.cost == 0 and p.priced_days == 2
    with pytest.raises(DataError):
        summarize(rows, DAY, TOMORROW, [RATE, Tariff(DAY, 0.4, "EUR")])


@pytest.mark.parametrize(
    ("price", "currency"),
    [
        (True, "EUR"),
        ("0.10", "EUR"),
        (float("nan"), "EUR"),
        (float("inf"), "EUR"),
        (-0.5, "EUR"),
        (0.25, "€"),
        (0.25, "EU1"),
        (1, "private"),
    ],
)
def test_bad_prices_and_currencies_do_not_enter_cost(price, currency):
    with pytest.raises(DataError):
        Tariff(DAY, price, currency)


def test_service_pairs_use_their_own_coherent_days():
    heat = ServiceEnergy(6, 24, "estimated", hours=2, standby_included=False)
    direct = ServiceEnergy(2, 5, "direct", standby_included=True)
    first = replace(FIRST, heating=heat, dhw=direct)
    second = replace(SECOND, heating=direct)
    p = summarize([first, second], DAY, TOMORROW)
    assert p.heating.cop == 29 / 8 and p.heating.method == "estimated"
    assert p.heating.standby_included and p.heating.hours == 2
    assert p.dhw.cop == 2.5 and p.dhw.method == "direct"
    assert p.consumed == 12 and p.cop == 38 / 12
    assert summarize([FIRST], DAY, DAY).heating.cop is None


def test_alternate_readings_cannot_be_added():
    for other in (FIRST, SECOND):
        with pytest.raises(DataError):
            summarize([FIRST, replace(other, source="other")], DAY, TOMORROW)
