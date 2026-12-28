"""Synthetic daily meters. No discovery, hardware or physical verification."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.archive import ArchivedDay
from custom_components.melcloud_diagnostics.core.balance import ServiceEnergy
from custom_components.melcloud_diagnostics.core.energy import HOUR, day_window
from custom_components.melcloud_diagnostics.core.local_energy import (
    EnergyHistory,
    EnergyReading,
    select_energy,
)
from custom_components.melcloud_diagnostics.core.telemetry import (
    Availability,
    Observation,
    Source,
    Validation,
)

from .conftest import NOW, UNIT

ROME = ZoneInfo("Europe/Rome")
DAY = NOW.date() - timedelta(days=1)
START, END = day_window(DAY, ROME)
SECRET = "sensor.private_meter"


def meter(direction, value, *, day=DAY, service="total", **changes):
    start, end = day_window(day, ROME)
    obs = Observation(
        unit_id=UNIT,
        parameter=direction,
        value=value,
        unit="kWh",
        acquired_at=end + HOUR,
        origin_at=end,
        source=Source.ESPHOME,
        source_instance=SECRET,
        protocol_revision="private-revision",
        availability=changes.pop("availability", Availability.AVAILABLE),
        validation=Validation.STRUCTURAL,
    )
    return EnergyReading(
        replace(obs, **changes),
        service,
        start,
        end,
        "unit",
        True,
        "measured",
        uncertainty_kwh=0.1,
    )


ELECTRIC = meter("consumed", 6)
THERMAL = meter("produced", 24)
LOCAL = ELECTRIC, THERMAL
CLOUD = ArchivedDay(DAY, 10, 32, NOW, consumption_type="measured", production_type="estimated")


def choose(local=LOCAL, cloud=CLOUD, *, now=NOW, service="total", prefer_local=True, **kwargs):
    result = select_energy(
        UNIT,
        DAY,
        ROME,
        service,
        now=now,
        local=local,
        cloud=cloud,
        prefer_local=prefer_local,
        **kwargs,
    )
    encoded = json.dumps(result.as_dict(), allow_nan=False)
    for private in (UNIT, SECRET, "private-revision"):
        assert private not in encoded
    return result


def test_cloud_only_default_and_no_implicit_local_priority():
    cloud = select_energy(UNIT, DAY, ROME, "total", now=NOW, cloud=CLOUD)
    assert cloud.source == "melcloud_home" and cloud.reason == "cloud_only"
    assert (cloud.consumed, cloud.produced, cloud.cop) == (10, 32, 3.2)
    assert cloud.local is None and cloud.conflict is None
    both = choose(prefer_local=False, cloud_auxiliaries=True)
    assert both.reason == "cloud_preferred" and both.cop == cloud.cop
    assert both.conflict is True
    only_local = choose(cloud=None, prefer_local=False)
    assert only_local.reason == "fallback_local" and only_local.cop == 4
    missing = choose((), None)
    assert missing.reason == "unavailable"
    assert missing.source is missing.consumed is missing.produced is missing.cop is None


def test_reading_identifies_times_method_uncertainty_and_conflict_without_adding():
    chosen = choose(cloud_auxiliaries=True)
    assert chosen.reason == "local_preferred" and chosen.source == "esphome"
    assert (chosen.consumed, chosen.produced, chosen.cop) == (6, 24, 4)
    assert chosen.conflict and chosen.comparison_reason is None
    data = chosen.as_dict()
    assert data["start"] == START.isoformat() and data["end"] == END.isoformat()
    assert data["local"]["consumed"] == {
        "kwh": 6,
        "kind": "measured",
        "uncertainty_kwh": 0.1,
        "origin_at": END.isoformat(),
        "acquired_at": (END + HOUR).isoformat(),
    }
    assert data["cloud"]["produced"]["kind"] == "estimated"
    assert data["cloud"]["produced"]["origin_at"] is None
    assert data["cloud"]["produced"]["acquired_at"] == NOW.isoformat()
    assert (
        choose(cloud=replace(CLOUD, consumed=6, produced=24), cloud_auxiliaries=True).conflict
        is False
    )


def test_unknown_or_different_boundaries_cannot_prove_disagreement():
    unknown = choose()
    assert unknown.conflict is None and unknown.comparison_reason == "unknown_boundary"
    excluded = choose(cloud_auxiliaries=False)
    assert excluded.conflict is None and excluded.comparison_reason == "different_boundaries"
    compressor = tuple(replace(r, point="compressor", auxiliaries=False) for r in LOCAL)
    result = choose(compressor, cloud_auxiliaries=False)
    assert result.conflict is None and result.comparison_reason == "different_boundaries"
    assert result.source == "esphome"


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"unit": "Wh"}, "invalid_energy"),
        ({"value": True}, "invalid_energy"),
        ({"value": "6"}, "invalid_energy"),
        ({"value": -1}, "invalid_energy"),
        ({"validation": Validation.UNVERIFIED}, "unvalidated"),
        ({"validation": Validation.INVALID}, "unvalidated"),
        ({"availability": Availability.STALE}, "stale"),
        ({"parameter": "power"}, "wrong_parameter"),
        ({"origin_at": None}, "invalid_timestamp"),
        ({"origin_at": END - HOUR}, "invalid_timestamp"),
        ({"origin_at": END + 2 * HOUR}, "invalid_timestamp"),
        ({"acquired_at": NOW + HOUR}, "invalid_timestamp"),
        ({"source": Source.SD_EXPORT}, "wrong_source"),
        ({"unit_id": "other"}, "wrong_target"),
        ({"source_instance": "other"}, "ambiguous_source"),
    ],
)
def test_invalid_observation_rejects_entire_local_pair(changes, reason):
    electric = replace(ELECTRIC, observation=replace(ELECTRIC.observation, **changes))
    result = choose((electric, THERMAL))
    assert result.local_reason == reason
    assert result.source == "melcloud_home" and result.reason == "fallback_cloud"
    assert (result.consumed, result.produced, result.cop) == (10, 32, 3.2)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"interval_type": "cumulative"}, "counter_not_verified"),
        ({"reset": True}, "counter_not_verified"),
        ({"reset": None}, "counter_not_verified"),
        ({"point": "unknown"}, "unknown_boundary"),
        ({"point": "compressor"}, "invalid_boundary"),
        ({"auxiliaries": None}, "unknown_boundary"),
        ({"auxiliaries": False}, "different_boundaries"),
        ({"start": START + HOUR}, "wrong_period"),
        ({"end": END - HOUR}, "wrong_period"),
        ({"kind": "unspecified"}, "unknown_kind"),
        ({"service": "heating"}, "wrong_target"),
        ({"uncertainty_kwh": float("nan")}, "invalid_uncertainty"),
        ({"uncertainty_kwh": -1}, "invalid_uncertainty"),
    ],
)
def test_meter_semantics_and_coverage_are_explicit(changes, reason):
    result = choose((ELECTRIC, replace(THERMAL, **changes)))
    assert result.local_reason == reason
    assert result.local is None and result.cop == CLOUD.cop


def test_missing_directions_never_form_cross_source_ratio():
    row = replace(CLOUD, consumed=None)
    result = choose((ELECTRIC,), row)
    assert result.cop is None and result.direction_issues == {"produced": "missing"}
    assert result.cloud_reason == "invalid_energy"
    result = choose((replace(ELECTRIC, reset=True), replace(THERMAL, kind="other")))
    assert result.direction_issues == {
        "consumed": "counter_not_verified",
        "produced": "unknown_kind",
    }


def test_explicit_failure_wins_over_cached_reading_until_a_new_revision():
    failed = meter(
        "produced", None, acquired_at=NOW - HOUR, availability=Availability.ACQUISITION_ERROR
    )
    assert choose((failed, *LOCAL)).local_reason == "unavailable"
    corrected = meter("produced", 18, acquired_at=NOW)
    assert choose((corrected, failed, *LOCAL, corrected)).cop == 3
    competing = meter("produced", 20, acquired_at=NOW)
    assert choose((*LOCAL, corrected, competing)).local_reason == "ambiguous_revision"


def test_stale_origin_cannot_be_renewed_by_import_and_future_day_is_ineligible():
    imported = tuple(replace(r, observation=replace(r.observation, acquired_at=NOW)) for r in LOCAL)
    assert choose(imported, max_age=HOUR).local_reason == "stale"
    assert choose(now=NOW + 37 * HOUR).source is None
    future = choose(now=END - HOUR)
    assert future.local_reason == "wrong_period" and future.source is None


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"day": NOW.date()}, "wrong_target"),
        ({"source": "esphome"}, "wrong_target"),
        ({"closed": False}, "incomplete_day"),
        ({"quality": "partial"}, "incomplete_day"),
        ({"method": "hourly", "paired_hours": 23}, "incomplete_day"),
        ({"expected_hours": 25}, "incomplete_day"),
        ({"acquired_at": NOW + HOUR}, "invalid_timestamp"),
        ({"acquired_at": END - HOUR}, "invalid_timestamp"),
        ({"consumed": 0}, "incoherent_pair"),
    ],
)
def test_reject_incoherent_cloud_alternative(changes, reason):
    selected = choose(cloud=replace(CLOUD, **changes), prefer_local=False)
    assert selected.cloud_reason == reason and selected.source == "esphome"
    assert selected.conflict is None


@pytest.mark.parametrize("service", ["heating", "dhw"])
def test_estimated_service_subset_cannot_replace_a_whole_day(service):
    local = [replace(r, service=service) for r in LOCAL]
    subset = ServiceEnergy(consumed=6, produced=24, method="estimated", hours=2)
    result = choose(local, replace(CLOUD, **{service: subset}), service=service)
    assert result.cloud_reason == "partial_service" and result.conflict is None
    direct = replace(subset, method="direct", hours=0)
    result = choose(
        local, replace(CLOUD, **{service: direct}), service=service, cloud_auxiliaries=True
    )
    assert result.conflict is False and result.cloud.method == "direct"
    excessive = replace(direct, consumed=11)
    result = choose(local, replace(CLOUD, **{service: excessive}), service=service)
    assert result.cloud_reason == "incoherent_pair"


@pytest.mark.parametrize(("day", "hours"), [(date(2026, 3, 29), 23), (date(2026, 10, 25), 25)])
def test_closed_local_dates_cross_both_dst_transitions(day, hours):
    local = [meter("consumed", 2, day=day), meter("produced", 5, day=day)]
    start, end = day_window(day, ROME)
    chosen = select_energy(UNIT, day, ROME, "total", now=end + HOUR, local=local, prefer_local=True)
    assert chosen.cop == 2.5 and chosen.end - chosen.start == hours * HOUR
    wrong = replace(local[0], end=start + 24 * HOUR)
    bad = select_energy(UNIT, day, ROME, "total", now=end + HOUR, local=(wrong, local[1]))
    assert bad.source is None


def test_zero_is_distinct_from_missing_and_does_not_create_infinite_cop():
    zero = meter("consumed", 0), meter("produced", 0)
    chosen = choose(zero)
    assert chosen.source == "esphome" and chosen.cop is None
    assert chosen.consumed == chosen.produced == 0
    assert choose((zero[0], THERMAL)).local_reason == "incoherent_pair"


def test_provenance_fallback_and_recovery_with_independent_unit_service_histories():
    history = EnergyHistory()
    good = choose()
    failed = choose((ELECTRIC,), now=NOW + HOUR)
    resumed = choose(now=NOW + 2 * HOUR)
    for item in (good, failed, failed, resumed, failed):
        history.record(item)
    history.record(replace(good, unit="other"))
    history.record(replace(good, service="dhw"))
    assert history.records(UNIT, "total") == (good, failed, resumed)
    assert (
        history.records("other", "total")[0].source
        == history.records(UNIT, "dhw")[0].source
        == "esphome"
    )
    assert history.records("other", "dhw") == ()
    for i in range(100):
        history.record(replace(failed if i % 2 else good, at=NOW + (i + 3) * HOUR))
    assert len(history.records(UNIT, "total")) == 90


def test_naive_period_or_ambiguous_policy_is_rejected():
    with pytest.raises(ValueError):
        replace(ELECTRIC, start=datetime(2026, 10, 29))
    with pytest.raises(ValueError):
        choose(cloud_auxiliaries=1)
    with pytest.raises(ValueError):
        select_energy(UNIT, DAY, UTC, "cooling", now=NOW)
