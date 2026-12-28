"""Exercise the additive dashboard wizard without ever writing a dashboard."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from custom_components.melcloud_diagnostics.config_flow import DiagnosticOptionsFlow
from custom_components.melcloud_diagnostics.dashboard import VIEW_KINDS

from .conftest import UNIT


@pytest.fixture
def flow():
    wizard = DiagnosticOptionsFlow()
    wizard.hass = MagicMock()
    wizard.handler, wizard.flow_id = "entry", "flow"
    entry = wizard.hass.config_entries.async_get_known_entry.return_value
    entry.runtime_data.data = {UNIT: MagicMock()}
    entry.runtime_data.data[UNIT].name = "Synthetic"
    entry.options = {"allow_control": True}
    return wizard


@pytest.mark.parametrize("language", ["it", "en", "de"])
async def test_append_view_is_copy_only_and_preserves_permissions(flow, language):
    flow.hass.config.language = language
    menu = (await flow.async_step_init())["menu_options"]
    assert "dashboard" in menu and "add_view" in menu
    form = await flow.async_step_add_view()
    assert form["step_id"] == "add_view"
    with patch("custom_components.melcloud_diagnostics.dashboard.view_for_entry") as render:
        for kind in VIEW_KINDS:
            selection = form["data_schema"]({"unit_id": UNIT, "kind": kind})
            view = {"type": "sections", "path": kind, "sections": [{"type": "grid"}]}
            render.return_value = view
            result = await flow.async_step_add_view(selection)
            render.assert_called_with(flow.hass, flow.config_entry, UNIT, kind, language)
            assert result["step_id"] == "view_yaml"
            assert yaml.safe_load(result["description_placeholders"]["yaml"]) == view
            assert (await flow.async_step_view_yaml({}))["reason"] == "view_closed"
    assert flow.config_entry.options == {"allow_control": True}
    flow.hass.config_entries.async_update_entry.assert_not_called()
    flow.hass.services.async_call.assert_not_called()


async def test_no_yaml_for_another_unit_or_an_unsupported_view(flow):
    with patch(
        "custom_components.melcloud_diagnostics.dashboard.view_for_entry", return_value=None
    ) as render:
        for unit, kind in [("wrong", "support"), (UNIT, "invalid"), (UNIT, "efficiency")]:
            result = await flow.async_step_add_view({"unit_id": unit, "kind": kind})
            assert result["reason"] == "entities_not_ready"
        render.assert_called_once()


def test_english_diagnostic_test_states_and_shared_placeholder_keys():
    root = Path("custom_components/melcloud_diagnostics/translations")
    en, it = (
        json.loads((root / f"{language}.json").read_text(encoding="utf-8"))
        for language in ("en", "it")
    )
    for key in (
        "test_reason",
        "test_quality",
        "test_status",
        "test_cloud",
        "test_history",
        "test_storage",
    ):
        english = en["entity"]["sensor"][key]["state"]
        italian = it["entity"]["sensor"][key]["state"]
        assert english.keys() == italian.keys()
        assert all(english[k] != italian[k] for k in english)
    for lang in (en, it):
        assert "{yaml}" in lang["options"]["step"]["view_yaml"]["description"]
        assert "add_view" in lang["options"]["step"]["init"]["menu_options"]
