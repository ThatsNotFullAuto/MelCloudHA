"""Reproduce indications from synthetic polls only, without contacting MELCloud."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.archive import ArchivedDay
from custom_components.melcloud_diagnostics.core.balance import ServiceEnergy
from custom_components.melcloud_diagnostics.core.energy import day_window
from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.rules import (
    RULES,
    ActivityTracker,
    EventTracker,
    RuleSettings,
    evaluate,
    export_summary,
)

from .conftest import NOW, UNIT

MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)
ROME = ZoneInfo("Europe/Rome")
OTHER = "22222222-2222-4222-8222-222222222222"


def poll(at, mode="Stop", tank=40, **kwargs):
    settings = {"OperationMode": mode, "TankWaterTemperature": tank, "ErrorCode": "P1"}
    return replace(
        Snapshot(UNIT, "Private name", at, settings, {}, True, True, None, None), **kwargs
    )


def history(cops=(4, 8, 4, 3.2, 2)):
    rows = []
    for offset, cop in enumerate(reversed(cops), 1):
        heating = ServiceEnergy(
            consumed=2,
            produced=2 * cop,
            method="estimated",
            hours=2,
            consumption_type="measured",
            production_type="estimated",
        )
        rows.append(
            ArchivedDay(
                NOW.date() - offset * DAY,
                4,
                2 * cop + 5,
                NOW,
                outside=5,
                flow=33,
                heating=heating,
                dhw=replace(heating, produced=5),
                coverage=100,
                paired_hours=4,
            )
        )
    return rows


def results(rows=(), *, tracker=None, now=NOW, zone=UTC, **kwargs):
    if tracker is None:
        tracker = ActivityTracker()
        tracker.observe(poll(now))
    kwargs.setdefault("last_report_at", now)
    findings = evaluate(UNIT, iter(rows), tracker, now, zone, **kwargs)
    assert tuple(r.rule for r in findings) == RULES
    for result in findings:
        assert result.check and result.reason
        assert datetime.fromisoformat(result.start) <= datetime.fromisoformat(result.end)
        json.dumps(result.as_dict(), allow_nan=False)
    return {r.rule: r for r in findings}


def test_repeated_cop_drop_against_other_dates_and_independent_services():
    findings = results(history())
    heating = findings["cop_heating"]
    assert (heating.state, heating.reason) == ("alert", "repeated_drop")
    assert (heating.start, heating.end) == ("2026-10-28", "2026-10-29")
    assert heating.evidence["recent_cops"] == [3.2, 2]
    assert heating.evidence["baseline_cop"] == 4
    assert heating.evidence["baseline_count"] == 3
    assert heating.evidence["recent_coverage"] == [100, 100]
    assert findings["cop_dhw"].state == findings["data_gap"].state == "clear"
    assert (
        results(history(), settings=RuleSettings(cop_drop_pct=21))["cop_heating"].state == "clear"
    )
    assert results(history((4, 4, 4, 4, 1)))["cop_heating"].state == "clear"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"closed": False, "quality": "partial"}, "partial_day"),
        ({"source": "esphome"}, "source_changed"),
        ({"coverage": 70}, "low_coverage"),
        ({"flow": None}, "missing_conditions"),
    ],
)
def test_incomparable_days_cannot_trigger_cop(changes, reason):
    rows = history()
    rows[0] = replace(rows[0], **changes)
    result = results(rows)["cop_heating"]
    assert (result.state, result.reason) == ("suspended", reason)
    assert results(rows[1:])["cop_heating"].reason == "insufficient_history"


def test_deduplicate_recovery_per_unit_and_rule_with_optional_delivery():
    tracker = EventTracker()
    alert = results(history())["cop_heating"]
    recovery = results(history((4, 4, 4, 2, 4)))["cop_heating"]
    missing = results(snapshot_failed=True)["cop_heating"]
    assert not tracker.update(UNIT, [alert], NOW)

    def update(result, offset, unit=UNIT):
        return tracker.update(unit, [result], NOW + offset * MINUTE, enabled=True)

    (event,) = update(alert, 0)
    assert (event.unit, event.at, event.kind, event.rule) == (UNIT, NOW, "opened", "cop_heating")
    assert not update(alert, 1)
    assert update(alert, 1, OTHER)[0].unit == OTHER
    assert update(results(snapshot_failed=True)["data_gap"], 1)[0].rule == "data_gap"
    assert not update(missing, 2)
    assert not update(alert, 3)
    (event,) = update(recovery, 4)
    assert event.kind == "closed" and event.result == recovery
    assert not update(recovery, 5)
    assert not update(alert, 1439)
    assert not update(alert, 1440, OTHER)
    assert update(alert, 1440)[0].kind == "opened"
    assert not update(alert, 3000)


def short_sequence(skip=None, *, source_change=False, mode="Heating"):
    tracker = ActivityTracker()
    for i in range(61):
        if i == skip:
            continue
        source = "esphome" if source_change and i > 30 else "melcloud_home"
        sample = poll(NOW + (i - 60) * MINUTE, mode if 1 <= i % 15 <= 4 else "Stop", source=source)
        tracker.observe(sample)
        tracker.observe(sample)
    return tracker


def test_short_activity_counts_only_bracketed_runs_and_shows_observation_resolution():
    tracker = short_sequence()
    result = results(tracker=tracker)["short_activity"]
    assert result.state == "alert"
    assert result.evidence["resolution_seconds"] == 60
    assert result.evidence["observed_seconds"] == [180] * 4
    assert result.evidence["count"] == 4
    assert "compressor_starts" not in result.evidence
    for limits in (RuleSettings(short_count=5), RuleSettings(short_minutes=4)):
        assert results(tracker=tracker, settings=limits)["short_activity"].state == "clear"
    tracker.observe(poll(NOW, id=OTHER))
    tracker.clear(OTHER)
    assert results(tracker=tracker)["short_activity"].state == "alert"
    tracker.clear(UNIT)
    assert results(tracker=tracker)["short_activity"].state == "suspended"


@pytest.mark.parametrize("mode", ["FreezeStat", "LegionellaPrevention", "unknown"])
def test_no_activity_alarm_for_other_or_invalid_modes(mode):
    result = results(tracker=short_sequence(mode=mode))["short_activity"]
    assert result.state != "alert"


def test_no_bridge_after_missing_poll_source_change_conflict_or_disabled_power():
    conflict = short_sequence()
    conflict.observe(poll(NOW, "Heating"))
    powered_off = short_sequence()
    powered_off.observe(
        replace(poll(NOW + MINUTE), settings={"OperationMode": "Heating", "Power": False})
    )
    for tracker in (
        short_sequence(skip=20),
        short_sequence(source_change=True),
        conflict,
        powered_off,
    ):
        assert results(tracker=tracker, now=NOW + MINUTE)["short_activity"].state == "suspended"


def dhw_window(today, previous, current, *, exception=None):
    tracker = ActivityTracker()
    start, split = day_window(today - 2 * DAY, ROME)
    _, end = day_window(today - DAY, ROME)
    at = start
    while at <= end:
        minute = (at - (start if at < split else split)) // MINUTE
        ranges = previous if at < split else current
        mode, tank = "Stop", 40
        for first, last in ranges:
            if first <= minute <= last:
                mode, tank = "HotWater", 40 if minute == first else 48
        if at == split + 10 * MINUTE and exception:
            mode = exception
        if mode != "missing":
            tracker.observe(poll(at, mode, tank))
        at += MINUTE
    return results(tracker=tracker, now=end, zone=ROME)["dhw_cycles"]


@pytest.mark.parametrize(("today", "hours"), [(date(2026, 3, 30), 47), (date(2026, 10, 26), 49)])
def test_closed_dhw_windows_use_real_boundaries_during_clock_change(today, hours):
    result = dhw_window(today, [(60, 80)], [(60, 80), (140, 160), (600, 620)])
    assert datetime.fromisoformat(result.end) - datetime.fromisoformat(result.start) == timedelta(
        hours=hours
    )
    assert result.reason == "count_change" and result.state == "alert"
    assert result.evidence["count"] == 3 and result.evidence["previous_count"] == 1
    cycle = result.evidence["cycles"][1][1]
    assert cycle["tank_start_c"] == 40 and cycle["tank_last_c"] == 48
    assert cycle["observed_seconds"] == 1200
    assert cycle["start"] < cycle["end"]


def test_dhw_duration_change_and_unknown_cycles():
    today = NOW.date()
    first = [(60, 80)]
    result = dhw_window(today, first, [(60, 90)])
    assert result.reason == "duration_change" and result.state == "alert"
    assert dhw_window(today, first, first).state == "clear"
    assert dhw_window(today, first, [(60, 60)]).state == "suspended"
    assert dhw_window(today, [(1430, 1439)], [(0, 18)]).state == "suspended"
    assert dhw_window(today, first, [], exception="missing").reason == "incomplete_window"
    assert dhw_window(today, first, [], exception="LegionellaPrevention").reason == "legionella"


def test_frequent_transitions_keep_counts_and_bound_published_details():
    current = [(i, i + 8) for i in range(20, 1000, 20)]
    result = dhw_window(NOW.date(), [], current)
    assert result.evidence["count"] == len(current)
    assert result.evidence["details_omitted"] == [0, len(current) - 12]
    assert len(result.evidence["cycles"][1]) == 12
    assert len(json.dumps(result.as_dict())) < 4096
    tracker = ActivityTracker()
    for i in range(61):
        tracker.observe(poll(NOW + (i - 60) * MINUTE, "Heating" if i % 3 else "Stop"))
    result = results(tracker=tracker)["short_activity"]
    assert result.evidence["count"] == 20
    assert result.evidence["details_omitted"] == 8
    assert len(result.evidence["observed_seconds"]) == 12


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"snapshot_failed": True}, "snapshot_failed"),
        ({"report_failed": True}, "report_failed"),
        ({"last_report_at": NOW - 76 * MINUTE}, "report_stale"),
    ],
)
def test_cloud_interruption_has_no_technical_alarm(kwargs, reason):
    findings = results(history(), **kwargs)
    assert findings["data_gap"].reason == reason
    assert [r.rule for r in findings.values() if r.state == "alert"] == ["data_gap"]
    assert all(
        r.reason == "paused" and r.state == "suspended"
        for r in results(history(), paused=True, **kwargs).values()
    )


def test_stale_snapshot_disconnection_incomplete_report_and_startup():
    tracker = ActivityTracker()
    assert results(tracker=tracker)["data_gap"].reason == "awaiting_snapshot"
    tracker.observe(poll(NOW - 4 * MINUTE))
    assert results(tracker=tracker)["data_gap"].reason == "snapshot_stale"
    tracker.observe(poll(NOW, connected=False))
    assert results(tracker=tracker)["data_gap"].reason == "disconnected"
    assert results(last_report_at=None)["data_gap"].reason == "awaiting_report"
    assert results(report_supported=False, report_failed=True)["data_gap"].state == "clear"
    rows = history()
    rows[0] = replace(rows[0], quality="partial")
    assert results(rows)["data_gap"].reason == "report_incomplete"


def test_support_export_requires_exact_opt_in_and_filters_nested_or_tainted_data():
    findings = results(history(), tracker=short_sequence())
    assert export_summary(findings.values(), selected=RULES) == {}
    assert export_summary(findings.values(), authorized=True) == {}
    assert export_summary(findings.values(), authorized=1, selected=RULES) == {}
    assert export_summary(findings.values(), authorized=True, selected=["bogus"]) == {}
    secret = "address / pin / credentials"
    tainted = replace(findings["short_activity"], check=secret, reason=secret, start=secret)
    tainted.evidence.update(count=secret, resolution_seconds={"raw": secret}, name=secret)
    findings["short_activity"] = tainted
    report = export_summary(
        findings.values(), authorized=True, selected=["short_activity", "cop_heating"]
    )
    assert report == {
        "rules_version": 1,
        "rules": {
            "short_activity": {"state": "alert", "aggregates": {"coverage_pct": 100}},
            "cop_heating": {
                "state": "alert",
                "aggregates": {"baseline_count": 3, "baseline_cop": 4, "coverage_pct": 100},
            },
        },
    }
    assert all(s not in json.dumps(report) for s in (secret, UNIT, "P1", "Private name", "2026"))


@pytest.mark.parametrize(
    "values",
    [
        {"short_minutes": 0},
        {"short_count": 1.5},
        {"cop_drop_pct": 101},
        {"min_interval_minutes": -1},
        {"dhw_count_delta": True},
        {"report_timeout_minutes": float("nan")},
    ],
)
def test_bad_options_rejected(values):
    with pytest.raises(ValueError):
        RuleSettings(**values)
