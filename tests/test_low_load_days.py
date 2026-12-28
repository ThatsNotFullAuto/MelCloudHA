"""Days with heat but no electricity in some hours, and COP limits from whole kW samples."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

from custom_components.melcloud_diagnostics import energy, service_energy
from custom_components.melcloud_diagnostics.archive import EnergyArchive
from custom_components.melcloud_diagnostics.core.balance import Activity
from custom_components.melcloud_diagnostics.core.comparisons import compare_service
from custom_components.melcloud_diagnostics.core.energy import (
    HOUR,
    DayEnergy,
    EnergyHour,
    day_window,
    parse_day,
)
from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.periods import summarize
from custom_components.melcloud_diagnostics.core.reports import EnergyReports
from custom_components.melcloud_diagnostics.dashboard import _UnitView
from custom_components.melcloud_diagnostics.energy import ENERGY_SENSORS, EnergySensor
from custom_components.melcloud_diagnostics.service_energy import SERVICE_SENSORS, ServiceSensor

from .conftest import NOW, UNIT

ROME = ZoneInfo("Europe/Rome")
DAY = NOW.date() - timedelta(days=1)

# Whole kW added once a minute. Hour 11 stays below 1 kW of electricity.
ELECTRIC = {9: 70 / 60, 10: 26 / 60, 12: 1.0}
HEAT = {9: 124 / 60, 10: 1.0, 11: 47 / 60, 12: 2.0}


def raw(electric=ELECTRIC, heat=HEAT, day=DAY, **changes):
    start, _ = day_window(day, ROME)

    def series(name, values):
        return {
            "id": f"interval_energy_{name}",
            "data": [
                {"x": (start + hour * HOUR).isoformat(), "y": value}
                for hour, value in values.items()
            ],
        }

    return {
        "totalConsumedEnergyForPeriod": sum(electric.values()),
        "totalProducedEnergyForPeriod": sum(heat.values()),
        "datasets": [series("consumed", electric), series("produced", heat)],
        **changes,
    }


def low_load(**kwargs):
    return parse_day(raw(**kwargs), kwargs.get("day", DAY), ROME)


@pytest.fixture
def snapshot(raw_unit):
    raw_unit["capabilities"].update(
        hasEstimatedEnergyConsumption=True, hasEstimatedEnergyProduction=True
    )
    return Snapshot.parse(raw_unit, NOW)


@pytest.fixture
async def history(tmp_path):
    return EnergyArchive(HomeAssistant(str(tmp_path)), "synthetic", ROME)


async def test_closed_day_is_kept_as_partial_and_survives_restart(history, snapshot):
    assert await history.async_record(snapshot, low_load(), NOW)
    again = EnergyArchive(history.hass, "synthetic", ROME)
    assert await again.async_load()
    (row,) = again.days(UNIT)
    assert row.closed and row.quality == "partial"
    assert row.consumed == sum(ELECTRIC.values()) and row.produced == sum(HEAT.values())
    assert row.paired_hours == 3 and len(row.hours) == 4
    summary = summarize(again.days(UNIT), DAY, DAY)
    assert summary.available_days == summary.paired_days == 1
    assert summary.complete_days == 0 and summary.quality == "partial"


async def test_day_in_progress_is_kept(history, snapshot):
    today = NOW.astimezone(ROME).date()
    start, _ = day_window(today, ROME)
    report = low_load(day=today)
    now = start + 14 * HOUR
    assert await history.async_record(snapshot, report, now)
    assert history.days(UNIT)[0].quality == "partial"


async def test_old_low_load_day_keeps_its_quality_without_hourly_detail(history, snapshot):
    assert await history.async_record(snapshot, low_load(), NOW)
    later = NOW + timedelta(days=100)
    recent = DayEnergy(later.date() - timedelta(days=1), 10, 30)
    assert await history.async_record(snapshot, recent, later)
    again = EnergyArchive(history.hass, "synthetic", ROME)
    assert await again.async_load() and again.error is None
    old = again.days(UNIT)[0]
    assert old.day == DAY and not old.hours and old.quality == "partial"


async def test_later_revision_can_show_a_low_load_hour_or_complete_the_day(history, snapshot):
    aligned = low_load(electric={**ELECTRIC, 11: 0.05})
    for step, (report, quality) in enumerate(
        ((aligned, "complete"), (low_load(), "partial"), (aligned, "complete"))
    ):
        assert await history.async_record(snapshot, report, NOW + step * HOUR)
        assert history.days(UNIT)[0].quality == quality


async def test_other_anomalies_are_still_refused(history, snapshot):
    report = low_load()
    mixed = parse_day(raw(totalConsumedEnergyForPeriod=9), DAY, ROME)
    assert set(mixed.anomalies) == {"inconsistent_totals", "unaligned_hours"}
    assert not await history.async_record(snapshot, mixed, NOW)
    for name in ("inconsistent_totals", "ambiguous_hours", "invalid_report"):
        assert not await history.async_record(snapshot, replace(report, anomalies=(name,)), NOW)
    assert history.days(UNIT) == ()


async def test_low_load_hour_stays_in_residual_and_out_of_comparisons(history, snapshot):
    start, end = day_window(DAY, ROME)
    heating = (Activity(UNIT, start, end, "heating"),)
    assert await history.async_record(snapshot, low_load(), NOW, activities=heating)
    (row,) = history.days(UNIT)
    assert row.heating.hours == 3
    assert row.residual_consumed == pytest.approx(0)
    assert row.residual_produced == pytest.approx(HEAT[11])
    assert not compare_service(history.days(UNIT), "heating", NOW.date()).ready


def test_unaligned_totals_are_partial_not_anomalous():
    day = low_load()
    assert day.method == "totals" and day.quality == "partial"
    assert day.reason == "unaligned_hours"


def test_rounding_limits_count_each_active_hour_once():
    day = low_load()
    electric, heat = sum(ELECTRIC.values()), sum(HEAT.values())
    assert day.cop == heat / electric
    assert day.cop_range == pytest.approx((heat / (electric + 4), (heat + 4) / electric))
    # A standby hour with two zeros hides no running time.
    idle = low_load(electric={**ELECTRIC, 3: 0.0}, heat={**HEAT, 3: 0.0})
    assert idle.cop_range == day.cop_range


@pytest.mark.parametrize(
    "electric",
    [
        {9: 1.23, 10: 0.47, 11: 0.36, 12: 1.01},  # ordinary hundredths
        {9: 1.2, 10: 0.4, 11: 0.3, 12: 1.0},  # tenths are also multiples of a minute
        {9: 1.0, 10: 1.0, 11: 1.0, 12: 1.0},  # whole kWh prove nothing
    ],
)
def test_other_resolutions_get_no_limits(electric):
    heat = {hour: value * 3 for hour, value in electric.items()}
    assert low_load(electric=electric, heat=heat).cop_range is None


def test_too_few_hours_or_no_cop_get_no_limits():
    assert low_load(electric={9: 7 / 60}, heat={9: 26 / 60}).cop_range is None
    assert replace(low_load(), consumed=0).cop_range is None
    assert DayEnergy(DAY, 10, 30).cop_range is None


async def test_period_limits_need_every_paired_day(history, snapshot):
    first = DAY - timedelta(days=1)
    assert await history.async_record(snapshot, low_load(), NOW)
    assert await history.async_record(snapshot, low_load(day=first), NOW)
    period = summarize(history.days(UNIT), first, DAY)
    electric, heat = 2 * sum(ELECTRIC.values()), 2 * sum(HEAT.values())
    assert period.cop_range == pytest.approx((heat / (electric + 8), (heat + 8) / electric))
    assert await history.async_record(snapshot, DayEnergy(first, 10, 30), NOW + HOUR)
    row = history.days(UNIT)[0]
    unknown = replace(row, hours=())
    assert summarize([unknown, history.days(UNIT)[1]], first, DAY).cop_range is None
    assert summarize((), first, DAY).cop_range is None


def test_sensors_and_view_show_limits(raw_unit, monkeypatch, tmp_path):
    now = datetime(2026, 1, 22, 12, tzinfo=UTC)
    day = date(2026, 1, 21)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(energy, "datetime", Clock)
    monkeypatch.setattr(service_energy, "datetime", Clock)
    coordinator = MagicMock()
    coordinator.data = {UNIT: Snapshot.parse(raw_unit, now)}
    reports = coordinator.energy = EnergyReports(None, ROME)
    reports.updated[UNIT] = reports.timestamps[UNIT, day] = now
    sample = reports.values[UNIT, day] = low_load(day=day)
    start, end = day_window(day, ROME)
    reports.activities[UNIT] = (Activity(UNIT, start, end, "heating"),)

    sensors = {d.key: EnergySensor(coordinator, UNIT, d) for d in ENERGY_SENSORS}
    attrs = sensors["report_cop_1"].extra_state_attributes
    assert (attrs["cop_min"], attrs["cop_max"]) == sample.cop_range
    assert attrs["quality"] == "partial" and attrs["reason"] == "unaligned_hours"
    assert "cop_min" not in sensors["report_consumed_1"].extra_state_attributes

    services = {d.key: ServiceSensor(coordinator, UNIT, d) for d in SERVICE_SENSORS}
    heating = services["service_heating_cop_1"]
    paired = sum(HEAT[hour] for hour in ELECTRIC)
    used = sum(ELECTRIC.values())
    found = heating.extra_state_attributes
    assert (found["cop_min"], found["cop_max"]) == pytest.approx(
        (paired / (used + 3), (paired + 3) / used)
    )
    assert "cop_min" not in services["service_heating_consumed_1"].extra_state_attributes


@pytest.mark.parametrize(("language", "words"), [("it", ("tra", "e")), ("en", ("from", "to"))])
async def test_view_formats_limits_only_when_present(tmp_path, language, words):
    hass = HomeAssistant(str(tmp_path))
    view = _UnitView({"report_cop_1": "sensor.cop", "period_7d": "sensor.week"}, language)
    hass.states.async_set("sensor.cop", "3.2", {"cop_min": 1.7778, "cop_max": 4.0})
    hass.states.async_set("sensor.week", "3.2", {})

    def show(text):
        shown = Template(text, hass).async_render(parse_result=False)
        return " ".join(shown.split())

    text = show(view.cop("report_cop_1", "COP"))
    low, high = ("1,78", "4,00") if language == "it" else ("1.78", "4.00")
    assert text.endswith(f"{words[0]} {low} {words[1]} {high}")
    note = show(view.report_info("report_cop_1"))
    assert ("kW interi" if language == "it" else "whole kW") in note
    assert f" {words[0]} " not in show(view.cop("period_7d", "COP"))


def test_same_hours_object_is_not_changed_by_limits():
    hours = (EnergyHour(datetime(2026, 1, 21, 9, tzinfo=UTC), 1.0, None),)
    assert DayEnergy(DAY, 1, 3, hours=hours).cop_range is None
