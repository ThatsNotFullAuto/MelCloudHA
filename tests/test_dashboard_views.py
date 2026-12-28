"""Registry, YAML and template contracts for native diagnostic views."""

from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import yaml
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.util import dt
from homeassistant.util.yaml import dump

from custom_components.melcloud_diagnostics.const import DOMAIN
from custom_components.melcloud_diagnostics.dashboard import (
    VIEW_KINDS,
    dashboard_for_entry,
    view_for_entry,
)


@pytest.fixture
async def registry(tmp_path, monkeypatch):
    hass = HomeAssistant(str(tmp_path))
    entry = SimpleNamespace(
        entry_id="account",
        runtime_data=SimpleNamespace(
            data={"unit": SimpleNamespace(name="A"), "unit_two": SimpleNamespace(name="B")},
            test_manager=SimpleNamespace(unit_id="unit_two"),
        ),
    )
    entities = []

    def register(key, entity, unit="unit_two", **options):
        entities.append(
            SimpleNamespace(
                platform=options.get("platform", DOMAIN),
                disabled_by=options.get("disabled_by"),
                unique_id=f"{unit}_{key}",
                entity_id=entity,
            )
        )

    monkeypatch.setattr(er, "async_get", lambda hass: entities)
    monkeypatch.setattr(er, "async_entries_for_config_entry", lambda reg, entry_id: reg)
    yield hass, entry, register
    await hass.async_stop(force=True)


def cards(view):
    return [card for section in view["sections"] for card in section["cards"]]


def rendered(hass, view):
    return "\n".join(
        Template(card["content"], hass).async_render(parse_result=False, strict=True)
        for card in cards(view)
        if card["type"] == "markdown"
    )


@pytest.mark.parametrize("language", ["it-IT", "fr"])
async def test_single_view_registry_yaml_and_read_only_actions(registry, language):
    hass, entry, register = registry
    for key in ("operation_mode", "TankWaterTemperature", "report_cop_0", "history_status"):
        register(key, f"sensor.renamed_{key.lower()}")
    register("error", "binary_sensor.alarm")
    register("RoomTemperatureZone2", "sensor.disabled", disabled_by="user")
    register("last_update", "sensor.foreign", platform="other")
    register("zone1_mode", "switch.command")
    register("test_stop", "button.stop", "account")
    register("test_quality", "sensor.quality", "account")
    register("test_for_unit", "binary_sensor.session_b")
    register("error", "binary_sensor.wrong", "unit")
    for kind in VIEW_KINDS:
        view = view_for_entry(hass, entry, "unit_two", kind, language)
        assert view["path"] == f"pompa-2-{kind}"
        assert view["title"].startswith("B · ")
        assert yaml.safe_load(dump(view)) == view
        assert all(group["type"] == "grid" for group in view["sections"])
        assert all(card["type"] in ("tile", "heading", "markdown") for card in cards(view))
        assert not any(
            word in str(view) for word in ("disabled", "foreign", "wrong", "button.", "switch.")
        )
        for card in cards(view):
            if card["type"] == "tile":
                assert card["grid_options"]["columns"] == "full"
                assert card["tap_action"] == card["icon_tap_action"] == {"action": "more-info"}
                assert "features" not in card
        assert ("sensor.quality" in str(view)) == (kind == "support")
        assert rendered(hass, view) or kind == "history"
    overview = view_for_entry(hass, entry, "unit_two", "overview", language)
    assert overview["title"] == ("B · Panoramica" if language == "it-IT" else "B · Overview")
    assert "sensor.renamed_operation_mode" in str(overview)
    assert "sensor.quality" not in str(view_for_entry(hass, entry, "unit", "support"))
    assert view_for_entry(hass, entry, "missing", "overview") is None
    assert view_for_entry(hass, entry, "unit", "efficiency") is None


async def test_saved_session_section_tracks_the_current_unit_without_regeneration(registry):
    from custom_components.melcloud_diagnostics.binary_sensor import (
        DESCRIPTIONS,
        DiagnosticBinarySensor,
    )

    hass, entry, register = registry
    runtime = entry.runtime_data
    register("test_for_unit", "binary_sensor.this_unit")
    register("test_status", "sensor.account_session", "account")
    register("error_code", "sensor.error")
    view = yaml.safe_load(dump(view_for_entry(hass, entry, "unit_two", "support", "it")))
    group = next(group for group in view["sections"] if "sensor.account_session" in str(group))
    assert group["visibility"] == [
        {"condition": "state", "entity": "binary_sensor.this_unit", "state": "on"}
    ]
    desc = next(d for d in DESCRIPTIONS if d.key == "test_for_unit")
    gate = DiagnosticBinarySensor(runtime, "unit_two", desc)
    for selected, visible in (
        ("unit_two", True),
        ("unit", False),
        (None, False),
        ("unit_two", True),
    ):
        runtime.test_manager.unit_id = selected
        hass.states.async_set("binary_sensor.this_unit", "on" if gate.is_on else "off")
        rule = group["visibility"][0]
        assert hass.states.is_state(rule["entity"], rule["state"]) is visible


async def test_restored_placeholder_is_skipped_but_temporary_outage_is_visible(registry):
    hass, entry, register = registry
    register("selected_cop_total", "sensor.meter")
    hass.states.async_set("sensor.meter", "unavailable", {"restored": True})
    assert view_for_entry(hass, entry, "unit_two", "efficiency") is None
    hass.states.async_set("sensor.meter", "unavailable")
    assert "sensor.meter" in str(view_for_entry(hass, entry, "unit_two", "efficiency"))


async def test_cop_rules_are_enum_tiles_not_numeric_ratios(registry):
    hass, entry, register = registry
    expected = {"sensor.rule_cop_heating", "sensor.rule_cop_dhw"}
    for entity_id in expected:
        register(entity_id.split(".")[1], entity_id)
        hass.states.async_set(entity_id, "suspended", {"reason": "insufficient_history"})
    view = view_for_entry(hass, entry, "unit_two", "support", "it")
    assert {card["entity"] for card in cards(view) if card["type"] == "tile"} == expected
    assert "Storico insufficiente" in rendered(hass, view)


async def test_mixed_and_missing_hours_keep_distinct_timestamps(registry, monkeypatch):
    hass, entry, register = registry
    monkeypatch.setattr(dt, "DEFAULT_TIME_ZONE", ZoneInfo("Europe/Rome"))
    register("service_status_1", "sensor.status")
    register("flow_temperature", "sensor.flow")
    view = view_for_entry(hass, entry, "unit_two", "history", "it")
    assert "Cronologia oraria non disponibile" in rendered(hass, view)
    hass.states.async_set(
        "sensor.flow", "32.3", {"recent_c": [(1792890500, 0), (1792890800, 32.3)]}
    )
    hass.states.async_set(
        "sensor.status",
        "partial",
        {
            "timeline": [
                {"start": "2026-10-25T00:00:00+00:00", "mode": "mixed", "seconds": 3600},
                {"start": "2026-10-25T01:00:00+00:00", "mode": "unknown", "seconds": 0},
            ]
        },
    )
    result = rendered(hass, view)
    assert "Mista · 60.0 min" in result
    assert "Dati mancanti · 0.0 min" in result
    assert "0 °C" in result and "32.3 °C" in result
    assert "02:00 +0200" in result and "02:00 +0100" in result


async def test_degraded_views_use_live_evidence_and_distinguish_empty_history(registry):
    hass, entry, register = registry
    register("rule_data_gap", "sensor.gap")
    register("report_cop_0", "sensor.cop")
    register("service_status_0", "sensor.attribution")
    register("month_cost", "sensor.cost")
    register("history_status", "sensor.history")
    register("last_error", "sensor.code")
    overview = view_for_entry(hass, entry, "unit_two", "overview", "it")
    efficiency = view_for_entry(hass, entry, "unit_two", "efficiency", "it")
    support = view_for_entry(hass, entry, "unit_two", "support", "it")
    assert "Motivo non disponibile" in rendered(hass, overview)
    assert "non disponibile" in rendered(hass, efficiency)
    hass.states.async_set(
        "sensor.gap",
        "alert",
        {
            "reason": "snapshot_failed",
            "end": "2026-10-30T12:10:00+00:00",
            "evidence": {"snapshot_age_seconds": 600},
        },
    )
    hass.states.async_set(
        "sensor.cop",
        "0",
        {"quality": "partial", "method": "hourly", "paired_hours": 0, "expected_hours": 25},
    )
    hass.states.async_set("sensor.attribution", "partial")
    hass.states.async_set(
        "sensor.cost", "0", {"cost_quality": "partial", "priced_days": 10, "expected_days": 30}
    )
    assert "Lettura cloud fallita" in rendered(hass, overview)
    assert "30/10/2026" in rendered(hass, overview)
    assert "Separazione parziale" in rendered(hass, efficiency)
    assert "0/25 ore abbinate" in rendered(hass, efficiency)
    assert "10/30 giorni" in rendered(hass, efficiency)
    hass.states.async_set("sensor.code", "unknown")
    hass.states.async_set("sensor.history", "unavailable")
    assert "Storico guasti non disponibile" in rendered(hass, support)
    hass.states.async_set("sensor.history", "available")
    assert "Nessun guasto registrato" in rendered(hass, support)


async def test_complete_dashboard_localizes_and_retains_test_stop(registry):
    hass, entry, register = registry
    register("error", "binary_sensor.alarm")
    register("test_stop", "button.stop", "account")
    hass.config.language = "de"
    config = dashboard_for_entry(hass, entry)
    assert config["title"] == "Ecodan · Diagnostics"
    assert "Unit fault" in str(config)
    assert "Stop test" in str(config)
    assert "button.stop" in str(config)
    assert "Domestic hot water" not in str(config)


@pytest.mark.parametrize("language,expected", [("it", "1,64"), ("en", "1.64")])
async def test_cop_is_formatted_once_from_live_state(registry, language, expected):
    hass, entry, register = registry
    ratio = 31.38 / 19.08
    for key in (
        "report_cop_1",
        "service_heating_cop_1",
        "service_dhw_cop_1",
        "period_7d",
        "period_30d",
        "period_month",
        "period_year",
        "period_custom",
        "selected_cop_total",
        "selected_cop_heating",
        "selected_cop_dhw",
    ):
        entity = f"sensor.renamed_{key}"
        register(key, entity)
        hass.states.async_set(entity, str(ratio), {"source": "esphome"})
    view = view_for_entry(hass, entry, "unit_two", "efficiency", language)
    assert yaml.safe_load(dump(view)) == view
    assert all(card["type"] != "tile" for card in cards(view))
    result = rendered(hass, view)
    assert result.count(expected) == 11
    assert result.count("ESPHome") == 3
    assert hass.states.get("sensor.renamed_report_cop_1").state == str(ratio)
    hass.states.async_set("sensor.renamed_report_cop_1", "unknown", {"reason": "zero_consumption"})
    hass.states.async_set("sensor.renamed_period_month", "0")
    hass.states.async_set("sensor.renamed_service_dhw_cop_1", "unavailable")
    result = rendered(hass, view)
    assert result.count(expected) == 8
    assert ("0,00" if language == "it" else "0.00") in result
    assert ("Consumo nullo" if language == "it" else "Zero consumption") in result
    assert "unknown" not in result


async def test_last_success_survives_cloud_failure_and_reset_tracker(registry, monkeypatch):
    hass, entry, register = registry
    monkeypatch.setattr(dt, "DEFAULT_TIME_ZONE", ZoneInfo("Europe/Rome"))
    register("last_update", "sensor.reading")
    register("rule_data_gap", "sensor.gap")
    view = view_for_entry(hass, entry, "unit_two", "overview", "en")
    hass.states.async_set("sensor.reading", "unavailable")
    hass.states.async_set(
        "sensor.gap",
        "alert",
        {
            "reason": "snapshot_failed",
            "last_success": "2026-10-25T00:12:00+00:00",
            "evidence": {"snapshot_age_seconds": None},
        },
    )
    assert "Cloud reading failed." in rendered(hass, view)
    assert "25/10/2026 02:12 +0200" in rendered(hass, view)
    hass.states.async_set("sensor.reading", "2026-10-25T01:12:00+00:00")
    assert "25/10/2026 02:12 +0100" in rendered(hass, view)


async def test_partial_registry_shows_attribution_and_paired_days(registry):
    hass, entry, register = registry
    register("service_status_0", "sensor.attribution")
    register("period_7d", "sensor.week")
    view = view_for_entry(hass, entry, "unit_two", "efficiency", "en")
    hass.states.async_set(
        "sensor.week", "3.2", {"quality": "partial", "paired_days": 3, "expected_days": 7}
    )
    for state, message in (
        ("direct", "Separate meters by service."),
        ("estimated", "Breakdown estimated from hourly data."),
        ("partial", "Partial breakdown."),
        ("unavailable", "Breakdown unavailable."),
    ):
        hass.states.async_set("sensor.attribution", state)
        result = rendered(hass, view)
        assert message in result
        assert "3.20 · partial · 3/7 paired days" in result
    assert "report_cop" not in str(view)


async def test_support_escapes_fault_text_and_shows_comparison_evidence(registry):
    hass, entry, register = registry
    register("last_error_reason", "sensor.description")
    register("rule_cop_heating", "sensor.rule")
    hass.states.async_set("sensor.description", "P1 <img> [link](https://example.test)")
    hass.states.async_set(
        "sensor.rule",
        "alert",
        {
            "reason": "repeated_drop",
            "evidence": {"baseline_cop": 4, "recent_cops": [2.4, 2.5], "drop_pct": 20},
        },
    )
    view = view_for_entry(hass, entry, "unit_two", "support", "it")
    result = rendered(hass, view)
    assert "<img>" not in result and "[link]" not in result
    assert "P1" in result and "&lt;img&gt;" in result
    assert "COP di riferimento · 4,00" in result
    assert "Penultimo giorno · 2,40" in result and "Ieri · 2,50" in result
    assert "Soglia di calo · 20,00%" in result
    hass.states.async_set("sensor.rule", "suspended", {"reason": "missing_conditions"})
    assert "Temperature mancanti." in rendered(hass, view)
    assert "COP di riferimento" not in rendered(hass, view)
