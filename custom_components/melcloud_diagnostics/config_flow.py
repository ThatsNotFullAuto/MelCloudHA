"""Setup and explicit double-confirmation UI; no command services or writable entities."""

import hashlib
import logging

import voluptuous as vol
from aiomelcloudhome import MelCloudHomeAuth
from aiomelcloudhome.exceptions import MelCloudHomeAuthenticationError, MelCloudHomeError
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.translation import async_get_translations

from .const import ALLOW_CONTROL, DOMAIN
from .core.cloud import AuthenticationError, CloudError, CloudReader
from .core.control import FIELDS, ControlError, field_details
from .core.models import DataError
from .discovery import account_label, async_local_hints, existing_accounts
from .presentation import field_label, outcome_message

LOGGER = logging.getLogger(__name__)


async def validate_credentials(hass, data):
    from datetime import UTC, datetime

    session = async_get_clientsession(hass)
    auth = MelCloudHomeAuth(data["email"], data["password"], session=session)
    return await CloudReader(session, auth).discover(datetime.now(UTC))


class DiagnosticConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self):
        super().__init__()
        self._accounts = {}
        self._units = {}
        self._credentials = None
        self._selected_ids = []
        self._local_summary = ""

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            return await self.async_step_search()
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    async def async_step_search(self, user_input=None):
        self._accounts = existing_accounts(self.hass)
        hints, status = await async_local_hints(self.hass)
        LOGGER.debug(
            "Setup search completed: saved_accounts=%d local_hints=%d local_status=%s",
            len(self._accounts),
            len(hints),
            status,
        )
        # Display untrusted discovery labels as plain text without Markdown formatting.
        names = []
        for hint in hints:
            name = " ".join(hint.name.split())[:80].translate(str.maketrans("", "", "[]<>*_`"))
            origin = (
                "già registrato in HA"
                if hint.source == "home_assistant"
                else "rilevato in rete, da verificare"
            )
            names.append(f"{name} ({origin})")
        self._local_summary = (
            ", ".join(names)
            if names
            else (
                "Ricerca locale non disponibile"
                if status == "unavailable"
                else "Nessun candidato locale riconosciuto"
            )
        )
        return await self.async_step_discovery()

    async def async_step_discovery(self, user_input=None):
        errors = {}
        if user_input is not None:
            choice = user_input.get("account")
            if choice == "manual":
                return await self.async_step_account()
            if choice in self._accounts:
                LOGGER.debug("Setup: user selected an existing account for reuse")
                entry = self._accounts[choice]
                return await self.async_step_account(
                    {"email": entry.data["email"], "password": entry.data["password"]}
                )
            errors["base"] = "account_missing"
        options = [
            {"value": k, "label": f"MELCloud Home: {account_label(e.data['email'])}"}
            for k, e in self._accounts.items()
        ]
        options.append({"value": "manual", "label": "Accedi con un altro account / Sign in"})
        return self.async_show_form(
            step_id="discovery",
            errors=errors,
            description_placeholders={
                "local_devices": self._local_summary,
                "accounts": str(len(self._accounts)),
            },
            data_schema=vol.Schema(
                {vol.Required("account"): SelectSelector(SelectSelectorConfig(options=options))}
            ),
        )

    async def async_step_account(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                units = await validate_credentials(self.hass, user_input)
            except (AuthenticationError, MelCloudHomeAuthenticationError):
                LOGGER.debug("Setup account validation failed: authentication")
                errors["base"] = "invalid_auth"
            except (CloudError, MelCloudHomeError, DataError):
                LOGGER.debug("Setup account validation failed: connection or response format")
                errors["base"] = "cannot_connect"
            else:
                if not units:
                    errors["base"] = "no_units"
                else:
                    await self.async_set_unique_id(
                        hashlib.sha256(user_input["email"].strip().lower().encode()).hexdigest()
                    )
                    self._abort_if_unique_id_configured()
                    self._credentials = {
                        "email": user_input["email"],
                        "password": user_input["password"],
                    }
                    self._units = units
                    LOGGER.debug("Setup account validation succeeded: atw_units=%d", len(units))
                    return await self.async_step_units()
        return self.async_show_form(
            step_id="account",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("email"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.EMAIL)
                    ),
                    vol.Required("password"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
        )

    async def async_step_units(self, user_input=None):
        errors = {}
        if not self._units or self._credentials is None:
            return self.async_abort(reason="restart_setup")
        if user_input is not None:
            selected = user_input.get("unit_ids", [])
            if (
                isinstance(selected, list)
                and selected
                and all(identifier in self._units for identifier in selected)
            ):
                self._selected_ids = list(dict.fromkeys(selected))
                LOGGER.debug("Setup unit selection accepted: count=%d", len(self._selected_ids))
                return await self.async_step_finish()
            errors["base"] = "select_unit"
        options = [{"value": k, "label": s.name} for k, s in self._units.items()]
        return self.async_show_form(
            step_id="units",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("unit_ids", default=list(self._units)): SelectSelector(
                        SelectSelectorConfig(options=options, multiple=True)
                    )
                }
            ),
        )

    async def async_step_finish(self, user_input=None):
        if not self._selected_ids or self._credentials is None:
            return self.async_abort(reason="restart_setup")
        if user_input is not None:
            return self.async_create_entry(
                title="MELCloud Diagnostics",
                data={**self._credentials, "unit_ids": self._selected_ids},
                options={ALLOW_CONTROL: False},
            )
        return self.async_show_form(
            step_id="finish",
            data_schema=vol.Schema({}),
            description_placeholders={
                "units": ", ".join(self._units[k].name for k in self._selected_ids)
            },
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        errors = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            data = {**entry.data, "password": user_input["password"]}
            try:
                await validate_credentials(self.hass, data)
            except (AuthenticationError, MelCloudHomeAuthenticationError):
                errors["base"] = "invalid_auth"
            except (CloudError, MelCloudHomeError, DataError):
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(
            step_id="reauth_confirm",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("password"): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    )
                }
            ),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return DiagnosticOptionsFlow()


class DiagnosticOptionsFlow(config_entries.OptionsFlow):
    _proposal = None
    _outcome = None
    _selection = None

    def _language(self):
        return self.hass.config.language or "en"

    def _runtime(self):
        runtime = getattr(self.config_entry, "runtime_data", None)
        if runtime is None or runtime.gate is None:
            raise ControlError("Integrazione non caricata")
        return runtime

    def _cancel(self):
        if self._proposal is not None:
            runtime = getattr(self.config_entry, "runtime_data", None)
            if runtime:
                runtime.gate.pending.pop(self._proposal.token, None)
            self._proposal = None

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "diagnostics",
                "energy_settings",
                "energy_recover",
                "rule_settings",
                "rule_export",
                "local_target",
                "support",
                "add_view",
                "dashboard",
                "settings",
                "change",
            ],
        )

    async def async_step_energy_settings(self, user_input=None):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from homeassistant.helpers.selector import DateSelector

        from .history import parse_settings

        errors = {}
        keys = ("period_start", "period_end", "energy_rates")
        previous = dict(self.config_entry.options)
        if user_input is not None:
            values = {k: user_input[k] for k in keys if user_input.get(k)}
            try:
                parse_settings(values, datetime.now(ZoneInfo(self.hass.config.time_zone)).date())
            except (ValueError, TypeError, AttributeError, OverflowError):
                errors["base"] = "energy_schedule"
            else:
                for key in keys:
                    previous.pop(key, None)
                return self.async_create_entry(title="", data={**previous, **values})
        schema = {}
        for key in keys:
            option = vol.Optional(
                key, description={"suggested_value": previous[key]} if key in previous else {}
            )
            schema[option] = (
                TextSelector(TextSelectorConfig(multiline=True))
                if key == "energy_rates"
                else DateSelector()
            )
        return self.async_show_form(
            step_id="energy_settings", data_schema=vol.Schema(schema), errors=errors
        )

    async def async_step_energy_recover(self, user_input=None):
        try:
            runtime = self._runtime()
        except ControlError:
            return self.async_abort(reason="not_loaded")
        units = {unit: snapshot.name for unit, snapshot in runtime.data.items()}
        if user_input is not None:
            unit = user_input.get("unit_id")
            if unit not in units or not runtime.energy_history.recover(runtime.data[unit]):
                return self.async_abort(reason="energy_busy")
            return self.async_abort(reason="energy_started")
        return self.async_show_form(
            step_id="energy_recover",
            data_schema=vol.Schema({vol.Required("unit_id"): vol.In(units)}),
        )

    async def async_step_rule_settings(self, user_input=None):
        from dataclasses import asdict

        from .core.rules import RuleSettings
        from .insights import thresholds

        previous = dict(self.config_entry.options)
        defaults = asdict(RuleSettings())
        errors = {}
        if user_input is not None:
            try:
                values = {k: user_input[k] for k in defaults}
                if max(values.values()) > 525600:
                    raise ValueError
                settings = thresholds(values)
            except (KeyError, ValueError, TypeError, OverflowError):
                errors["base"] = "rule_settings"
            else:
                return self.async_create_entry(
                    title="",
                    data={
                        **previous,
                        **asdict(settings),
                        "rule_notifications": user_input.get("rule_notifications") is True,
                    },
                )
        schema = {
            vol.Required(
                "rule_notifications", default=previous.get("rule_notifications", False)
            ): bool
        }
        for key, default in defaults.items():
            schema[vol.Required(key, default=previous.get(key, default))] = NumberSelector(
                NumberSelectorConfig(
                    mode=NumberSelectorMode.BOX,
                    min=0 if key == "min_interval_minutes" else 1,
                    max=100 if key == "cop_drop_pct" else 525600,
                    step=1,
                )
            )
        return self.async_show_form(
            step_id="rule_settings", data_schema=vol.Schema(schema), errors=errors
        )

    async def async_step_rule_export(self, user_input=None):
        import json

        from .core.rules import RULES, export_summary
        from .insights import EN_LABELS, LABELS

        try:
            runtime = self._runtime()
        except ControlError:
            return self.async_abort(reason="not_loaded")
        units = {unit: snapshot.name for unit, snapshot in runtime.data.items()}
        errors = {}
        if user_input is not None:
            unit = user_input.get("unit_id")
            selected = user_input.get("selected")
            if unit in units and isinstance(selected, list) and all(k in RULES for k in selected):
                summary = export_summary(
                    runtime.insights.results.get(unit, {}).values(),
                    selected=selected,
                    authorized=user_input.get("authorized"),
                )
                if summary:
                    return self.async_show_form(
                        step_id="rule_summary",
                        data_schema=vol.Schema({}),
                        description_placeholders={
                            "summary": json.dumps(summary, indent=2, allow_nan=False)
                        },
                    )
            errors["base"] = "rule_export"
        labels = LABELS if self._language() == "it" else EN_LABELS
        return self.async_show_form(
            step_id="rule_export",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("unit_id"): vol.In(units),
                    vol.Required("selected"): SelectSelector(
                        SelectSelectorConfig(
                            options=[{"value": rule, "label": labels[rule]} for rule in RULES],
                            multiple=True,
                        )
                    ),
                    vol.Required("authorized", default=False): bool,
                }
            ),
        )

    async def async_step_rule_summary(self, user_input=None):
        return self.async_abort(reason="rule_summary_closed")

    async def async_step_local_target(self, user_input=None):
        from .local import SERVICES, TITLES

        try:
            runtime = self._runtime()
        except ControlError:
            return self.async_abort(reason="not_loaded")
        units = {unit: snapshot.name for unit, snapshot in runtime.data.items()}
        services = (
            TITLES
            if self._language() == "it"
            else dict(zip(SERVICES, ("Total", "Heating", "DHW"), strict=True))
        )
        if user_input is not None:
            unit, service = user_input.get("unit_id"), user_input.get("service")
            if unit not in units or service not in SERVICES:
                return self.async_abort(reason="not_loaded")
            self._local_target = (unit, service)
            return await self.async_step_local_inputs()
        return self.async_show_form(
            step_id="local_target",
            data_schema=vol.Schema(
                {vol.Required("unit_id"): vol.In(units), vol.Required("service"): vol.In(services)}
            ),
        )

    async def async_step_local_inputs(self, user_input=None):
        from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

        from .local import DIRECTIONS, OPTION, check_mapping, other_meter_ids

        unit, service = self._local_target
        key = f"{unit}_{service}"
        previous = dict(self.config_entry.options)
        mappings = dict(previous.get(OPTION, {}))
        config = mappings.get(key, {})
        errors = {}
        if user_input is not None:
            if user_input.get("enabled") is False:
                mappings.pop(key, None)
            else:
                pair = {k: user_input.get(k) for k in (*DIRECTIONS, "cloud_scope", "prefer_local")}
                if user_input.get("enabled") is not True or not check_mapping(pair):
                    errors["base"] = "local_inputs"
                elif other_meter_ids(self.hass, self.config_entry).intersection(
                    pair[k] for k in DIRECTIONS
                ) or any(
                    set(pair[k] for k in DIRECTIONS).intersection(other[k] for k in DIRECTIONS)
                    for target, other in mappings.items()
                    if target != key and check_mapping(other)
                ):
                    errors["base"] = "local_reuse"
                else:
                    mappings[key] = pair
            if not errors:
                if mappings:
                    previous[OPTION] = mappings
                else:
                    previous.pop(OPTION, None)
                return self.async_create_entry(title="", data=previous)
        scopes = (
            {"unknown": "Ignoto", "included": "Inclusi", "excluded": "Esclusi"}
            if self._language() == "it"
            else {"unknown": "Unknown", "included": "Included", "excluded": "Excluded"}
        )
        schema = {vol.Required("enabled", default=bool(config)): bool}
        for direction in DIRECTIONS:
            option = vol.Optional(
                direction,
                description={"suggested_value": config[direction]} if direction in config else {},
            )
            schema[option] = EntitySelector(EntitySelectorConfig(domain="sensor"))
        schema[vol.Required("cloud_scope", default=config.get("cloud_scope", "unknown"))] = vol.In(
            scopes
        )
        schema[vol.Required("prefer_local", default=config.get("prefer_local", False))] = bool
        return self.async_show_form(
            step_id="local_inputs", errors=errors, data_schema=vol.Schema(schema)
        )

    def _test_manager(self):
        runtime = getattr(self.config_entry, "runtime_data", None)
        manager = getattr(runtime, "test_manager", None)
        if manager is None:
            raise ValueError("test_not_loaded")
        return manager

    async def async_step_diagnostics(self, user_input=None):
        return self.async_show_menu(
            step_id="diagnostics",
            menu_options=["test_setup", "test_status", "test_compare", "test_export"],
        )

    async def async_step_test_setup(self, user_input=None):
        from .test_manager import TestSessionError

        try:
            manager = self._test_manager()
        except ValueError:
            return self.async_abort(reason="test_not_loaded")
        if manager.active:
            return await self.async_step_test_status()
        errors = {}
        runtime = self.config_entry.runtime_data
        units = {key: snapshot.name for key, snapshot in (runtime.data or {}).items()}
        for key in self.config_entry.data.get("unit_ids", []):
            units.setdefault(key, "Ecodan")
        if user_input is not None:
            try:
                if user_input.get("unit_id") not in units:
                    raise TestSessionError("test_invalid_unit")
                await manager.async_start(
                    user_input["unit_id"],
                    int(user_input.get("duration", "3600")),
                    controls_enabled=self.config_entry.options.get(ALLOW_CONTROL, False),
                    export_values=user_input.get("export_values") is True,
                    replace_previous=user_input.get("replace_previous") is True,
                )
            except TestSessionError as err:
                errors["base"] = str(err)
            except (ValueError, TypeError):
                errors["base"] = "test_invalid_duration"
            else:
                return await self.async_step_test_status()
        return self.async_show_form(
            step_id="test_setup",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("unit_id"): vol.In(units),
                    vol.Required("duration", default="3600"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {
                                    "value": "1200",
                                    "label": "20 minuti — rapido"
                                    if self._language() == "it"
                                    else "20 minutes — quick",
                                },
                                {
                                    "value": "3600",
                                    "label": "60 minuti — completo"
                                    if self._language() == "it"
                                    else "60 minutes — full",
                                },
                            ]
                        )
                    ),
                    vol.Required("export_values", default=False): bool,
                    vol.Required("replace_previous", default=False): bool,
                }
            ),
        )

    async def async_step_test_status(self, user_input=None):
        try:
            manager = self._test_manager()
        except ValueError:
            return self.async_abort(reason="test_not_loaded")
        data = manager.data
        acquisition = data["acquisition"] if data else {}
        language = "it" if self._language() == "it" else "en"
        translations = await async_get_translations(self.hass, language, "entity", [DOMAIN])

        def label(sensor, state):
            key = f"component.{DOMAIN}.entity.sensor.test_{sensor}.state.{state}"
            return translations.get(key, "—")

        reason = manager._reason or (data["session"]["stop_reason"] if data else None)
        return self.async_show_menu(
            step_id="test_status",
            menu_options=["test_status", "test_stop", "test_compare", "test_export"],
            description_placeholders={
                "status": label("status", manager.status),
                "progress": str(manager.progress),
                "duration": str(data["session"]["duration_seconds"] // 60 if data else 0),
                "elapsed": str(round(manager.elapsed / 60, 1)),
                "remaining": str(round(manager.remaining / 60, 1)),
                "successful": str(acquisition.get("successful", 0)),
                "failed": str(acquisition.get("failed", 0)),
                "history": label("history", data["fault_history"]["status"] if data else "unknown"),
                "storage": label("storage", manager.storage_state),
                "cloud": label("cloud", acquisition.get("cloud", "unknown")),
                "last_acquisition": acquisition.get("last_acquisition") or "—",
                "reason": label("reason", reason),
                "dropped": str(manager._dropped),
                "passed": str(
                    sum(c["result"] == "PASS" for c in data["verification_results"])
                    if data and not manager.active
                    else 0
                ),
                "failed_checks": str(
                    sum(c["result"] == "FAIL" for c in data["verification_results"])
                    if data and not manager.active
                    else 0
                ),
                "unverifiable": str(
                    sum(
                        c["result"] in ("UNKNOWN", "UNSUPPORTED", "INCONCLUSIVE")
                        for c in data["verification_results"]
                    )
                    if data and not manager.active
                    else 0
                ),
            },
        )

    async def async_step_test_stop(self, user_input=None):
        try:
            await self._test_manager().async_stop()
        except ValueError:
            return self.async_abort(reason="test_not_loaded")
        return await self.async_step_test_status()

    async def async_step_test_compare(self, user_input=None):
        from .core.test_session import COMPARISONS
        from .test_manager import TestSessionError

        errors = {}
        try:
            manager = self._test_manager()
            if user_input is not None:
                await manager.async_compare(user_input.get("comparison"))
                return await self.async_step_test_status()
        except TestSessionError as err:
            errors["base"] = str(err)
        except ValueError:
            return self.async_abort(reason="test_not_loaded")
        labels = (
            ("Coerenti", "Diversi", "Non confrontabili", "Non verificati")
            if self._language() == "it"
            else ("Consistent", "Different", "Not comparable", "Not checked")
        )
        return self.async_show_form(
            step_id="test_compare",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("comparison", default="non_verificati"): vol.In(
                        dict(zip(COMPARISONS, labels, strict=True))
                    )
                }
            ),
        )

    async def async_step_test_export(self, user_input=None):
        if user_input is not None:
            return self.async_abort(reason="test_report_ready")
        return self.async_show_form(step_id="test_export", data_schema=vol.Schema({}))

    async def async_step_support(self, user_input=None):
        from datetime import UTC, datetime
        from uuid import uuid4

        from .support import PROBLEM_LABELS

        if user_input is not None:
            category = user_input.get("category")
            if category not in PROBLEM_LABELS:
                return self.async_abort(reason="invalid_support_category")
            try:
                runtime = self._runtime()
            except ControlError:
                return self.async_abort(reason="support_not_loaded")
            runtime.support_context = {
                "report_id": str(uuid4()),
                "problem_category": category,
                "prepared_at": datetime.now(UTC).isoformat(),
            }
            return await self.async_step_support_ready()
        return self.async_show_form(
            step_id="support",
            data_schema=vol.Schema(
                {
                    vol.Required("category"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {"value": key, "label": label}
                                for key, label in PROBLEM_LABELS.items()
                            ]
                        )
                    )
                }
            ),
        )

    async def async_step_support_ready(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        try:
            runtime = self._runtime()
        except ControlError:
            return self.async_abort(reason="support_not_loaded")
        context = runtime.support_context
        if not context:
            return await self.async_step_support()
        return self.async_show_form(
            step_id="support_ready",
            data_schema=vol.Schema({}),
            description_placeholders={"reference": context["report_id"]},
        )

    async def async_step_add_view(self, user_input=None):
        from homeassistant.util.yaml import dump

        from .dashboard import VIEW_KINDS, view_for_entry

        try:
            runtime = self._runtime()
        except ControlError:
            return self.async_abort(reason="not_loaded")
        units = {unit: snapshot.name for unit, snapshot in runtime.data.items()}
        if not units:
            return self.async_abort(reason="entities_not_ready")
        language = self._language()
        labels = (
            ("Panoramica", "Efficienza", "Cronologia", "Assistenza")
            if language.split("-")[0] == "it"
            else ("Overview", "Efficiency", "History", "Support")
        )
        if user_input is not None:
            unit, kind = user_input.get("unit_id"), user_input.get("kind")
            if unit not in units or kind not in VIEW_KINDS:
                return self.async_abort(reason="entities_not_ready")
            view = view_for_entry(self.hass, self.config_entry, unit, kind, language)
            if view is None:
                return self.async_abort(reason="entities_not_ready")
            return self.async_show_form(
                step_id="view_yaml",
                data_schema=vol.Schema({}),
                description_placeholders={"yaml": dump(view)},
            )
        return self.async_show_form(
            step_id="add_view",
            data_schema=vol.Schema(
                {
                    vol.Required("unit_id"): vol.In(units),
                    vol.Required("kind"): vol.In(dict(zip(VIEW_KINDS, labels, strict=True))),
                }
            ),
        )

    async def async_step_view_yaml(self, user_input=None):
        return self.async_abort(reason="view_closed")

    async def async_step_dashboard(self, user_input=None):
        from homeassistant.util.yaml import dump

        from .dashboard import dashboard_for_entry

        if user_input is not None:
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        try:
            self._runtime()
        except ControlError:
            return self.async_abort(reason="not_loaded")
        config = dashboard_for_entry(self.hass, self.config_entry)
        if config is None:
            return self.async_abort(reason="entities_not_ready")
        return self.async_show_form(
            step_id="dashboard",
            data_schema=vol.Schema({}),
            description_placeholders={"yaml": dump(config)},
        )

    async def async_step_settings(self, user_input=None):
        if user_input is not None:
            self._cancel()
            # Revocation is immediate, not deferred until options reload completes.
            runtime = getattr(self.config_entry, "runtime_data", None)
            if runtime and not user_input[ALLOW_CONTROL]:
                runtime.gate.invalidate()
            return self.async_create_entry(
                title="",
                data={**self.config_entry.options, ALLOW_CONTROL: user_input[ALLOW_CONTROL]},
            )
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        ALLOW_CONTROL, default=self.config_entry.options.get(ALLOW_CONTROL, False)
                    ): bool,
                }
            ),
        )

    async def async_step_change(self, user_input=None):
        try:
            runtime = self._runtime()
            if not self.config_entry.options.get(ALLOW_CONTROL, False):
                return self.async_abort(reason="control_disabled")
        except ControlError:
            return self.async_abort(reason="not_loaded")
        errors = {}
        if user_input is not None:
            self._cancel()
            if (
                user_input.get("unit_id") not in runtime.data
                or user_input.get("field") not in FIELDS
            ):
                errors["base"] = "select_parameter"
            else:
                self._selection = (user_input["unit_id"], user_input["field"])
                return await self.async_step_value()
        return self.async_show_form(
            step_id="change",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required("unit_id"): vol.In({k: s.name for k, s in runtime.data.items()}),
                    vol.Required("field"): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                {"value": k, "label": field_label(k, self._language())}
                                for k in FIELDS
                            ]
                        )
                    ),
                }
            ),
        )

    async def async_step_value(self, user_input=None):
        from datetime import UTC, datetime

        if self._selection is None:
            return self.async_abort(reason="proposal_invalid")
        identifier, field = self._selection
        errors = {}
        detail = ""
        try:
            runtime = self._runtime()
            snapshot = await runtime.reader.read_unit(identifier, datetime.now(UTC))
            details = field_details(snapshot, field)
        except (ControlError, CloudError, MelCloudHomeError, DataError):
            return self.async_abort(reason="parameter_unavailable")
        if user_input is not None:
            try:
                self._proposal = await runtime.gate.propose(
                    self.flow_id, identifier, field, user_input["value"]
                )
            except (ControlError, CloudError, MelCloudHomeError, DataError) as err:
                errors["base"] = "proposal_failed"
                detail = (
                    str(err)
                    if isinstance(err, ControlError)
                    else "Lettura cloud non riuscita: riprova più tardi"
                )
            else:
                return await self.async_step_confirm_first()
        return self.async_show_form(
            step_id="value",
            errors=errors,
            description_placeholders={
                "unit": snapshot.name,
                "field": field_label(field, self._language()),
                "old": str(details["old"]),
                "minimum": str(details["minimum"]),
                "maximum": str(details["maximum"]),
                "detail": detail,
            },
            data_schema=vol.Schema(
                {
                    vol.Required("value"): NumberSelector(
                        NumberSelectorConfig(
                            min=details["minimum"],
                            max=details["maximum"],
                            step=details["increment"],
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="°C",
                        )
                    )
                }
            ),
        )

    def _preview(self):
        p = self._proposal
        return {
            "unit": self._runtime().data[p.unit].name
            if p.unit in self._runtime().data
            else "Pompa di calore",
            "field": field_label(p.field, self._language()),
            "old": str(p.context["old"]),
            "new": str(p.value),
            "minimum": str(p.context["minimum"]),
            "maximum": str(p.context["maximum"]),
        }

    async def async_step_confirm_first(self, user_input=None):
        if self._proposal is None:
            return self.async_abort(reason="proposal_invalid")
        if user_input is not None:
            if user_input.get("confirm") is not True:
                self._cancel()
                return self.async_abort(reason="cancelled")
            try:
                self._proposal = await self._runtime().gate.confirm_first(
                    self._proposal.token, self.flow_id
                )
            except (ControlError, CloudError, MelCloudHomeError, DataError):
                self._cancel()
                return self.async_abort(reason="proposal_invalid")
            return await self.async_step_confirm_final()
        return self.async_show_form(
            step_id="confirm_first",
            description_placeholders=self._preview(),
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
        )

    async def async_step_confirm_final(self, user_input=None):
        if self._proposal is None or self._proposal.stage != 1:
            return self.async_abort(reason="proposal_invalid")
        if user_input is not None:
            if user_input.get("confirm") is not True:
                self._cancel()
                return self.async_abort(reason="cancelled")
            try:
                self._outcome = await self._runtime().gate.execute(
                    self._proposal.token, self.flow_id
                )
            except ControlError:
                self._cancel()
                return self.async_abort(reason="proposal_invalid")
            except (CloudError, MelCloudHomeError, DataError, OSError):
                self._cancel()
                return self.async_abort(reason="outcome_unknown")
            self._proposal = None
            await self._runtime().async_request_refresh()
            return await self.async_step_result()
        return self.async_show_form(
            step_id="confirm_final",
            description_placeholders=self._preview(),
            data_schema=vol.Schema({vol.Required("confirm", default=False): bool}),
        )

    async def async_step_result(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=dict(self.config_entry.options))
        return self.async_show_form(
            step_id="result",
            data_schema=vol.Schema({}),
            description_placeholders={"outcome": outcome_message(self._outcome, self._language())},
        )
