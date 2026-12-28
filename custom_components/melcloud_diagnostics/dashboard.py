"""Native Lovelace dashboard using actual entity registry IDs, no control cards."""

from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

VIEW_KINDS = ("overview", "efficiency", "history", "support")


def _italian(language):
    return language.lower().replace("_", "-").split("-")[0] == "it"


def build_dashboard(units, entity_ids, test_entity_ids=None, language="it"):
    """Build only cards with resolved IDs; never guess slugified entity names."""
    italian = _italian(language)

    def tr(it, en):
        return it if italian else en

    views = []
    for index, (identifier, name) in enumerate(units.items(), 1):
        entities = entity_ids.get(identifier, {})

        def tile(key, title, icon, color):
            return {
                "type": "tile",
                "entity": entities[key],
                "name": title,
                "icon": icon,
                "color": color,
                "grid_options": {"columns": "full"},
                "tap_action": {"action": "more-info"},
                "icon_tap_action": {"action": "more-info"},
            }

        def section(title, icon, items):
            cards = [{"type": "heading", "heading": title, "icon": icon}]
            cards.extend(tile(*item) for item in items if item[0] in entities)
            return {"type": "grid", "cards": cards} if len(cards) > 1 else None

        sections = [
            section(
                tr("A colpo d'occhio", "At a glance"),
                "mdi:heat-pump",
                [
                    (
                        "error",
                        tr("Errore macchina", "Unit fault"),
                        "mdi:alert-circle-outline",
                        "red",
                    ),
                    (
                        "connected",
                        tr("Collegamento Mitsubishi", "Mitsubishi connection"),
                        "mdi:cloud-check-outline",
                        "teal",
                    ),
                    (
                        "operation_mode",
                        tr("Cosa sta facendo", "Operating mode"),
                        "mdi:heat-pump",
                        "orange",
                    ),
                    ("last_update", tr("Ultima lettura", "Last reading"), "mdi:update", "blue"),
                ],
            ),
            section(
                tr("Acqua calda sanitaria", "Domestic hot water"),
                "mdi:water-boiler",
                [
                    (
                        "TankWaterTemperature",
                        tr("Temperatura acqua", "Water temperature"),
                        "mdi:thermometer",
                        "orange",
                    ),
                    (
                        "SetTankWaterTemperature",
                        tr("Temperatura desiderata", "Target temperature"),
                        "mdi:thermometer-check",
                        "amber",
                    ),
                    (
                        "ForcedHotWaterMode",
                        tr("Riscaldamento forzato ACS", "Forced hot water"),
                        "mdi:water-boiler",
                        "orange",
                    ),
                ],
            ),
            section(
                tr("Riscaldamento e raffrescamento", "Heating and cooling"),
                "mdi:home-thermometer-outline",
                [
                    (
                        "RoomTemperatureZone1",
                        tr("Zona 1 · ambiente", "Zone 1 · room"),
                        "mdi:home-thermometer-outline",
                        "teal",
                    ),
                    (
                        "SetTemperatureZone1",
                        tr("Zona 1 · impostazione", "Zone 1 · target"),
                        "mdi:thermometer",
                        "blue",
                    ),
                    (
                        "zone1_mode",
                        tr("Zona 1 · regolazione", "Zone 1 · control"),
                        "mdi:radiator",
                        "orange",
                    ),
                    (
                        "RoomTemperatureZone2",
                        tr("Zona 2 · ambiente", "Zone 2 · room"),
                        "mdi:home-thermometer-outline",
                        "teal",
                    ),
                    (
                        "SetTemperatureZone2",
                        tr("Zona 2 · impostazione", "Zone 2 · target"),
                        "mdi:thermometer",
                        "blue",
                    ),
                    (
                        "zone2_mode",
                        tr("Zona 2 · regolazione", "Zone 2 · control"),
                        "mdi:radiator",
                        "orange",
                    ),
                ],
            ),
        ]
        graph_entities = [
            {"entity": entities[k], "name": label}
            for k, label in [
                ("TankWaterTemperature", tr("Acqua sanitaria", "Hot water")),
                ("RoomTemperatureZone1", tr("Ambiente Zona 1", "Room 1")),
                ("RoomTemperatureZone2", tr("Ambiente Zona 2", "Room 2")),
            ]
            if k in entities
        ]
        if graph_entities:
            sections.append(
                {
                    "type": "grid",
                    "cards": [
                        {
                            "type": "heading",
                            "heading": tr(
                                "Temperature · ultime 24 ore", "Temperatures · last 24 hours"
                            ),
                            "icon": "mdi:chart-line",
                        },
                        {
                            "type": "history-graph",
                            "entities": graph_entities,
                            "hours_to_show": 24,
                            "grid_options": {"columns": "full"},
                        },
                    ],
                }
            )
        sections.append(
            section(
                tr("Guasti e storico", "Faults and history"),
                "mdi:clipboard-pulse-outline",
                [
                    (
                        "error_code",
                        tr("Codice attuale", "Current code"),
                        "mdi:alert-outline",
                        "red",
                    ),
                    (
                        "last_error",
                        tr("Ultimo guasto registrato", "Last recorded fault"),
                        "mdi:history",
                        "amber",
                    ),
                    (
                        "last_error_at",
                        tr("Quando è comparso", "First detected"),
                        "mdi:calendar-clock",
                        "amber",
                    ),
                    (
                        "last_error_cleared",
                        tr("Quando è cessato", "Cleared"),
                        "mdi:calendar-check",
                        "teal",
                    ),
                    (
                        "p1_30d",
                        tr("P1 conosciuti · 30 giorni", "Known P1 faults · 30 days"),
                        "mdi:counter",
                        "amber",
                    ),
                    (
                        "history_status",
                        tr("Disponibilità storico", "History availability"),
                        "mdi:database-outline",
                        "blue",
                    ),
                ],
            )
        )

        sections.append(
            section(
                tr("Diagnostica del collegamento", "Connection diagnostics"),
                "mdi:lan-connect",
                [
                    ("rssi", tr("Segnale Wi-Fi", "Wi-Fi signal"), "mdi:wifi", "blue"),
                    (
                        "ftc_model",
                        tr("Controller dichiarato", "Reported controller"),
                        "mdi:chip",
                        "blue",
                    ),
                    (
                        "control_enabled",
                        tr("Modifiche manuali abilitate", "Manual changes enabled"),
                        "mdi:shield-lock-outline",
                        "amber",
                    ),
                ],
            )
        )
        sections.append(
            {
                "type": "grid",
                "cards": [
                    {
                        "type": "markdown",
                        "content": tr(
                            "**Come leggere questa plancia**\n\nI dati arrivano dal cloud Mitsubishi e possono essere ritardati. "
                            "Un valore **sconosciuto** o **non disponibile** indica che manca una lettura. "
                            "Il setpoint di zona può riferirsi all'acqua o alla stanza, secondo il metodo di regolazione. "
                            "Le icone aprono i dettagli. Per le modifiche usa il percorso guidato dell'integrazione.",
                            "**Reading this dashboard**\n\nMitsubishi cloud data may be delayed. "
                            "An **unknown** or **unavailable** value indicates a missing reading. "
                            "The zone target refers to water or room temperature depending on the control mode. "
                            "Tap an icon for details. Use the integration's guided steps to make changes.",
                        ),
                    }
                ],
            }
        )
        if "error" in entities:
            sections.insert(
                0,
                {
                    "type": "grid",
                    "cards": [
                        {
                            "type": "conditional",
                            "conditions": [{"entity": entities["error"], "state": "on"}],
                            "card": {
                                "type": "markdown",
                                "content": tr(
                                    "## Errore segnalato\nControlla il codice nella sezione **Guasti e storico**. "
                                    "Conserva il report diagnostico.",
                                    "## Fault reported\nCheck the code under **Faults and history**. "
                                    "Keep the diagnostic report.",
                                ),
                            },
                        }
                    ],
                },
            )
        views.append(
            {
                "title": name,
                "path": f"pompa-{index}",
                "icon": "mdi:heat-pump",
                "type": "sections",
                "max_columns": 3,
                "sections": [group for group in sections if group],
            }
        )
    if test_entity_ids:
        cards = [
            {
                "type": "heading",
                "heading": tr("Collaudo diagnostico", "Diagnostic test"),
                "icon": "mdi:clipboard-pulse-outline",
            }
        ]
        result_cards = [
            {
                "type": "heading",
                "heading": tr("Qualità e rapporto", "Quality and report"),
                "icon": "mdi:clipboard-check-outline",
            }
        ]
        for key, label in [
            ("test_status", tr("Stato della sessione", "Session status")),
            ("test_progress", tr("Avanzamento temporale", "Elapsed time (%)")),
            ("test_duration", tr("Durata prevista", "Planned duration")),
            ("test_elapsed", tr("Trascorso", "Elapsed")),
            ("test_remaining", tr("Residuo", "Remaining")),
            ("test_end", tr("Fine prevista", "Planned end")),
            ("test_success", tr("Letture riuscite", "Successful readings")),
            ("test_failed", tr("Letture fallite", "Failed readings")),
            ("test_last_acquisition", tr("Ultima lettura", "Last reading")),
            ("test_history", tr("Storico errori", "Fault history")),
            ("test_cloud", "Cloud"),
            ("test_storage", tr("Persistenza", "Storage")),
            ("test_quality", tr("Qualità della raccolta", "Data quality")),
            ("test_stop", tr("Interrompi collaudo", "Stop test")),
            ("test_dropped", tr("Letture perse", "Lost readings")),
            ("test_reason", tr("Motivo di arresto", "Stop reason")),
            ("test_checks_passed", tr("Controlli PASS", "Checks passed")),
            ("test_checks_failed", tr("Controlli FAIL", "Checks failed")),
            ("test_checks_unknown", tr("Controlli non verificabili", "Unchecked results")),
        ]:
            if key not in test_entity_ids:
                continue
            card = {
                "type": "tile",
                "entity": test_entity_ids[key],
                "name": label,
                "tap_action": {"action": "more-info"},
                "icon_tap_action": {"action": "more-info"},
            }
            if key == "test_progress":
                card["features"] = [{"type": "bar-gauge", "min": 0, "max": 100}]
            if key == "test_stop":
                card["hide_state"] = True
                card["features"] = [
                    {"type": "button", "action_name": tr("Interrompi collaudo", "Stop test")}
                ]
            card["grid_options"] = {"columns": "full"}
            (
                cards
                if key
                in (
                    "test_status",
                    "test_progress",
                    "test_duration",
                    "test_elapsed",
                    "test_remaining",
                    "test_end",
                    "test_success",
                    "test_failed",
                    "test_last_acquisition",
                )
                else result_cards
            ).append(card)
        result_cards.append(
            {
                "type": "markdown",
                "content": tr(
                    "Per avviare il collaudo apri **Dispositivi e servizi → MELCloud Diagnostics → Configura → Diagnostica → Collaudo diagnostico**. "
                    "La raccolta continua chiudendo il browser. Il pulsante interrompe solo il collaudo. "
                    "Il 100% indica che è trascorso il tempo previsto. Alla fine usa **Scarica la diagnostica** nel menu dell'integrazione.",
                    "To start a test, open **Devices & services → MELCloud Diagnostics → Configure → Diagnostics → Diagnostic test**. "
                    "Collection continues when you close the browser. The button stops the test only. "
                    "100% means the planned time has elapsed. Use **Download diagnostics** in the integration menu to get the report.",
                ),
            }
        )
        views.append(
            {
                "title": tr("Diagnostica", "Diagnostics"),
                "path": "diagnostica",
                "icon": "mdi:clipboard-pulse-outline",
                "type": "sections",
                "max_columns": 2,
                "sections": [
                    {"type": "grid", "cards": group}
                    for group in (cards, result_cards)
                    if any("entity" in card for card in group)
                ],
            }
        )
    return {"title": tr("Ecodan · Diagnostica", "Ecodan · Diagnostics"), "views": views}


def _registered_entities(hass, entry):
    registry = er.async_get(hass)
    units = {k: snapshot.name for k, snapshot in entry.runtime_data.data.items()}
    resolved = {identifier: {} for identifier in units}
    test_resolved = {}
    identifiers = sorted(units, key=len, reverse=True)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.platform != DOMAIN or entity.disabled_by is not None:
            continue
        # HA retains registry IDs for associations removed in options. A
        # restored placeholder is distinct from a live sensor during an outage.
        state = hass.states.get(entity.entity_id)
        if state is not None and state.attributes.get("restored") is True:
            continue
        if entity.unique_id.startswith(f"{entry.entry_id}_test_"):
            test_resolved[entity.unique_id.removeprefix(f"{entry.entry_id}_")] = entity.entity_id
            continue
        for identifier in identifiers:
            prefix = f"{identifier}_"
            if entity.unique_id.startswith(prefix):
                resolved[identifier][entity.unique_id.removeprefix(prefix)] = entity.entity_id
                break
    return units, resolved, test_resolved


def dashboard_for_entry(hass, entry):
    units, resolved, test_resolved = _registered_entities(hass, entry)
    if not any(resolved.values()) and not test_resolved:
        return None
    language = getattr(getattr(hass, "config", None), "language", "it")
    return build_dashboard(units, resolved, test_resolved, language)


def view_for_entry(hass, entry, identifier, kind, language="en"):
    """Return one importable view, bound to the selected unit and enabled sensors."""
    if kind not in VIEW_KINDS:
        raise ValueError(f"Unknown dashboard view: {kind}")
    units, resolved, tests = _registered_entities(hass, entry)
    if identifier not in units:
        return None

    entities = resolved[identifier]
    if kind == "support" and "test_for_unit" in entities:
        entities.update(tests)
    sensors = {
        key: value
        for key, value in entities.items()
        if value.startswith(("sensor.", "binary_sensor."))
    }
    view = _UnitView(sensors, language)
    title, icon = {
        "overview": view.overview,
        "efficiency": view.efficiency,
        "history": view.history,
        "support": view.support,
    }[kind]()
    if not view.sections:
        return None
    return {
        "title": f"{units[identifier]} · {title}",
        "path": f"pompa-{list(units).index(identifier) + 1}-{kind}",
        "icon": icon,
        "type": "sections",
        "max_columns": 3,
        "sections": view.sections,
    }


def _display(expression):
    """Make a native Markdown card expression from a known sensor or attribute."""
    return "{{ " + expression + " }}"


class _UnitView:
    def __init__(self, sensors, language):
        self.sensors = sensors
        self.italian = _italian(language)
        self.sections = []

    def tr(self, it, en):
        return it if self.italian else en

    def decimal(self, expression):
        # Unitless tiles ignore the suggested precision on some HA frontends.
        # Format the original value once, at display time.
        value = f"('%.2f' | format({expression} | float))"
        if self.italian:
            value += " | replace('.', ',')"
        missing = self.tr("non disponibile", "unavailable")
        return _display(f"{value} if is_number({expression}) else '{missing}'")

    def cop(self, key, label):
        entity = self.sensors[key]
        text = f"**{label}** · " + self.decimal(f"states('{entity}')")
        if key.startswith("period_"):
            text += self.quality(
                key, "paired_days", "expected_days", self.tr("giorni abbinati", "paired days")
            )
        elif key.startswith("selected_cop_"):
            sources = {"melcloud_home": "MELCloud Home", "esphome": "ESPHome"}
            text += f"{{% set source = state_attr('{entity}', 'source') %}}"
            text += "{% if source %} · " + _display(f"{sources}.get(source, '—')") + "{% endif %}"
        elif key.startswith("service_"):
            text += (
                f"{{% if state_attr('{entity}', 'method') == 'estimated' %}} · "
                + self.tr("stimato", "estimated")
                + f"{{% elif state_attr('{entity}', 'method') == 'direct' %}} · "
                + self.tr("diretto", "direct")
                + "{% endif %}"
            )
        return text + self.limits(entity)

    def limits(self, entity):
        """Limits caused by whole kW samples. Absent for any other resolution."""
        low, high = (f"state_attr('{entity}', 'cop_{end}')" for end in ("min", "max"))
        return (
            f"{{% if is_number({low}) and is_number({high}) %}} · "
            + self.tr("tra ", "from ")
            + self.decimal(low)
            + self.tr(" e ", " to ")
            + self.decimal(high)
            + "{% endif %}"
        )

    def section(self, title, labels, note=None):
        cards = [{"type": "heading", "heading": title}]
        for key, name in labels.items():
            if key not in self.sensors:
                continue
            if key.startswith(("period_", "report_cop_", "selected_cop_")) or (
                key.startswith("service_") and "_cop_" in key
            ):
                cards.append({"type": "markdown", "content": self.cop(key, name)})
                continue
            if key == "last_error_reason":
                entity = self.sensors[key]
                # The description comes from the cloud. Escape HTML and Markdown
                # punctuation so a message cannot introduce links or images.
                value = f"states('{entity}') | e"
                for char in "[]:~*_#`!|":
                    value += f" | replace('{char}', '&#{ord(char)};')"
                content = (
                    f"**{name}**\n\n"
                    + f"{{% if has_value('{entity}') %}}"
                    + _display(value)
                    + "{% else %}"
                    + self.tr("Non disponibile", "Unavailable")
                    + "{% endif %}"
                )
                cards.append({"type": "markdown", "content": content})
                continue
            cards.append(
                {
                    "type": "tile",
                    "entity": self.sensors[key],
                    "name": name,
                    "grid_options": {"columns": "full"},
                    "tap_action": {"action": "more-info"},
                    "icon_tap_action": {"action": "more-info"},
                }
            )
        if len(cards) == 1:
            return
        if note:
            cards.append({"type": "markdown", "content": note})
        self.sections.append({"type": "grid", "cards": cards})

    def temperatures(self):
        tr = self.tr
        self.section(
            tr("Temperature", "Temperatures"),
            {
                "TankWaterTemperature": tr("Acqua calda sanitaria", "Domestic hot water"),
                "RoomTemperatureZone1": tr("Ambiente · zona 1", "Room · zone 1"),
                "RoomTemperatureZone2": tr("Ambiente · zona 2", "Room · zone 2"),
                "flow_temperature": tr("Mandata", "Flow"),
                "return_temperature": tr("Ritorno", "Return"),
                "water_delta_t": tr("ΔT mandata e ritorno", "Flow to return ΔT"),
                "outside_temperature_0": tr("Esterna · oggi", "Outdoor · today"),
            },
        )

    def overview(self):
        tr = self.tr
        self.section(
            tr("Stato della pompa", "Heat pump status"),
            {
                "operation_mode": tr("Modalità attuale", "Operating mode"),
                "connected": tr("Collegamento al cloud", "Cloud connection"),
                "error": tr("Errore attivo", "Active fault"),
                "error_code": tr("Codice errore", "Fault code"),
                "last_update": tr("Ultima lettura", "Last reading"),
                "rule_data_gap": tr("Continuità dei dati", "Data continuity"),
            },
            self.data_gap(),
        )
        self.temperatures()
        self.section(
            tr("Regolazione", "Temperature control"),
            {
                "SetTankWaterTemperature": tr("Obiettivo ACS", "Hot water target"),
                "zone1_mode": tr("Regolazione · zona 1", "Control · zone 1"),
                "SetTemperatureZone1": tr("Obiettivo · zona 1", "Target · zone 1"),
                "zone2_mode": tr("Regolazione · zona 2", "Control · zone 2"),
                "SetTemperatureZone2": tr("Obiettivo · zona 2", "Target · zone 2"),
            },
        )
        return tr("Panoramica", "Overview"), "mdi:heat-pump"

    def data_gap(self):
        tr = self.tr
        entity = self.sensors.get("rule_data_gap")
        if not entity:
            text = tr(
                "Se manca una lettura, controlla il collegamento al cloud.",
                "If a reading is missing, check the cloud connection.",
            )
        else:
            text = self.rule_reason("rule_data_gap")
        # A failed poll can make the timestamp sensor unavailable and reset the
        # continuous observation window. Use the last successful poll instead.
        last = self.sensors.get("last_update")
        if last:
            text += f"{{% set stamp = as_datetime(states('{last}'), none) %}}"
        else:
            text += "{% set stamp = none %}"
        if entity:
            text += (
                f"{{% set stamp = stamp or as_datetime(state_attr('{entity}', 'last_success'), none) %}}"
                f"{{% set evidence = state_attr('{entity}', 'evidence') or {{}} %}}"
                f"{{% set end = as_datetime(state_attr('{entity}', 'end'), none) %}}"
                "{% if not stamp and end and evidence.snapshot_age_seconds is number "
                "and evidence.snapshot_age_seconds >= 0 %}"
                "{% set stamp = end - timedelta(seconds=evidence.snapshot_age_seconds) %}"
                "{% endif %}"
            )
        return (
            text
            + "\n\n{% if stamp %}"
            + tr("Ultima acquisizione", "Last acquisition")
            + " "
            + _display("as_local(stamp).strftime('%d/%m/%Y %H:%M %z')")
            + "{% else %}"
            + tr("Ora dell’ultima lettura non disponibile.", "Last reading time unavailable.")
            + "{% endif %}"
        )

    def quality(self, key, field, total, unit):
        if key not in self.sensors:
            return ""
        tr = self.tr
        states = {
            "complete": tr("completa", "complete"),
            "partial": tr("parziale", "partial"),
            "anomalous": tr("anomala", "anomalous"),
            "mixed_currency": tr("valute diverse", "different currencies"),
        }
        missing = tr("non disponibile", "unavailable")
        entity = self.sensors[key]
        attribute = "cost_quality" if key == "month_cost" else "quality"
        quality = f"state_attr('{entity}', '{attribute}')"
        text = " · " + _display(f"{states}.get({quality}, '{missing}')")
        if field == "paired_days":
            # A missing COP already carries the unavailable label.
            text = f"{{% if {quality} in {states} %}}" + text + "{% endif %}"
        coverage = (
            f"{{% set count = state_attr('{entity}', '{field}') %}}"
            f"{{% set total = state_attr('{entity}', '{total}') %}}"
            "{% if count is number and total is number %} · "
            + _display("count")
            + "/"
            + _display("total")
            + f" {unit}{{% endif %}}"
        )
        if field == "paired_hours":
            coverage = (
                f"{{% if state_attr('{entity}', 'method') == 'hourly' %}}"
                + coverage
                + "{% endif %}"
            )
        return text + coverage

    def report_info(self, key):
        if key not in self.sensors:
            return ""
        tr = self.tr
        entity = self.sensors[key]
        reasons = {
            "zero_consumption": tr("Consumo nullo.", "Zero consumption."),
            "missing_consumption": tr("Consumo mancante.", "Consumption missing."),
            "missing_production": tr("Produzione mancante.", "Production missing."),
            "mixed_sources": tr("Dati non abbinabili.", "Incompatible readings."),
            "invalid_report": tr("Report non valido.", "Invalid report."),
            "ambiguous_hours": tr("Ore ambigue.", "Ambiguous hours."),
            "inconsistent_totals": tr("Totali incoerenti.", "Inconsistent totals."),
            "unaligned_hours": tr("Ore disallineate.", "Unmatched hours."),
            "partial_hours": tr("Ore incomplete.", "Incomplete hours."),
            "missing_report": tr("Report mancante.", "Missing report."),
            "stale_report": tr("Report scaduto.", "Outdated report."),
            "timezone_mismatch": tr("Fusi orari diversi.", "Time zone mismatch."),
            "unsupported": tr("Report non supportato.", "Unsupported report."),
            "unavailable": tr("Report non disponibile.", "Report unavailable."),
        }
        kinds = {
            "estimated": tr("stimata", "estimated"),
            "measured": tr("misurata", "measured"),
            "unspecified": tr("non dichiarata", "unspecified"),
        }
        text = "**" + tr("Qualità del report", "Report quality") + "**"
        text += self.quality(
            key, "paired_hours", "expected_hours", tr("ore abbinate", "paired hours")
        )
        text += (
            f"{{% set reason = state_attr('{entity}', 'reason') %}}"
            f"{{% if reason in {reasons} %}}\n\n" + _display(f"{reasons}[reason]") + "{% endif %}"
        )
        text += (
            f"{{% if is_number(state_attr('{entity}', 'cop_min')) %}}\n\n"
            + tr(
                "COP indicativo. Il cloud usa kW interi e sotto 1 kW può segnare zero.",
                "Indicative COP. The cloud uses whole kW and can show zero below 1 kW.",
            )
            + "{% endif %}"
        )
        for field, label in (
            ("consumption_type", tr("Elettricità", "Electricity")),
            ("production_type", tr("Produzione", "Heat")),
        ):
            text += (
                f"{{% set kind = state_attr('{entity}', '{field}') %}}"
                f"{{% if kind in {kinds} %}}\n\n{label} · "
                + _display(f"{kinds}[kind]")
                + "{% endif %}"
            )
        return text

    def efficiency(self):
        tr = self.tr
        self.section(
            tr("COP di ieri per fonte", "Yesterday’s COP by source"),
            {
                "selected_cop_total": tr("COP totale", "Total COP"),
                "selected_cop_heating": tr("COP riscaldamento", "Heating COP"),
                "selected_cop_dhw": tr("COP ACS", "Hot water COP"),
            },
        )
        self.section(
            tr("Archivio energia", "Energy archive"),
            {
                "energy_report_status": tr("Report cloud", "Cloud report"),
                "energy_archive": tr("Archivio locale", "Local archive"),
                "period_7d": tr("COP · 7 giorni", "COP · 7 days"),
                "period_30d": tr("COP · 30 giorni", "COP · 30 days"),
                "period_year": tr("COP · anno", "COP · year"),
                "period_custom": tr("COP · periodo scelto", "COP · selected period"),
            },
        )
        self.section(
            tr("Mese corrente", "Current month"),
            {
                "period_month": tr("COP del mese", "Monthly COP"),
                "month_consumed": tr("Elettricità assorbita", "Electricity used"),
                "month_produced": tr("Calore prodotto", "Heat produced"),
                "month_coverage": tr("Giorni completi", "Complete days"),
                "month_cost": tr("Costo variabile", "Variable cost"),
            },
            "**"
            + tr("Copertura costo", "Cost coverage")
            + "**"
            + self.quality("month_cost", "priced_days", "expected_days", tr("giorni", "days"))
            if "month_cost" in self.sensors
            else None,
        )
        for offset, day in (
            (0, tr("Oggi", "Today")),
            (1, tr("Ieri", "Yesterday")),
        ):
            report = f"report_cop_{offset}"
            status = f"service_status_{offset}"
            notes = [self.report_info(report)]
            if status in self.sensors:
                entity = self.sensors[status]
                notes.append(
                    f"{{% if is_state('{entity}', 'partial') %}}"
                    + tr(
                        "Separazione parziale. Controlla il residuo.",
                        "Partial breakdown. Check the residual.",
                    )
                    + f"{{% elif is_state('{entity}', 'estimated') %}}"
                    + tr("Separazione stimata dalle ore.", "Breakdown estimated from hourly data.")
                    + f"{{% elif is_state('{entity}', 'direct') %}}"
                    + tr("Contatori separati per servizio.", "Separate meters by service.")
                    + "{% else %}"
                    + tr("Separazione non disponibile.", "Breakdown unavailable.")
                    + "{% endif %}"
                )
            self.section(
                day
                + (
                    tr(" · parziale", " · partial")
                    if not offset
                    else tr(" · aggiornabile", " · revisable")
                ),
                {
                    report: tr("COP totale", "Total COP"),
                    f"report_consumed_{offset}": tr("Elettricità assorbita", "Electricity used"),
                    f"report_produced_{offset}": tr("Calore prodotto", "Heat produced"),
                    status: tr("Separazione per servizio", "Breakdown by service"),
                    f"service_coverage_{offset}": tr("Consumo attribuito", "Allocated consumption"),
                },
                "\n\n".join(filter(None, notes)),
            )
            for service, title in (
                ("heating", tr("Riscaldamento", "Heating")),
                ("dhw", tr("ACS", "Hot water")),
                ("residual", tr("Residuo", "Residual")),
            ):
                prefix = f"service_{service}"
                labels = {
                    f"{prefix}_consumed_{offset}": tr("Elettricità", "Electricity"),
                    f"{prefix}_produced_{offset}": tr("Calore", "Heat"),
                }
                if service != "residual":
                    labels[f"{prefix}_cop_{offset}"] = "COP"
                self.section(f"{title} · {day}", labels)
        return tr("Efficienza", "Efficiency"), "mdi:chart-line"

    def history(self):
        tr = self.tr
        self.temperatures()
        for key, title in (
            ("flow_temperature", tr("Mandata", "Flow")),
            ("return_temperature", tr("Ritorno", "Return")),
            ("outside_temperature_0", tr("Esterna · oggi", "Outdoor · today")),
            ("outside_temperature_1", tr("Esterna · ieri", "Outdoor · yesterday")),
        ):
            if key not in self.sensors:
                continue
            entity = self.sensors[key]
            self.sections.append(
                {
                    "type": "grid",
                    "cards": [
                        {"type": "heading", "heading": title},
                        {
                            "type": "markdown",
                            "content": (
                                f"{{% set rows = state_attr('{entity}', 'recent_c') or [] %}}"
                                "{% if rows %}"
                                + tr("**Ultime letture**", "**Latest readings**")
                                + "\n\n{% for row in rows[-6:] %}"
                                + _display("row[0] | timestamp_custom('%d/%m %H:%M %z', true)")
                                + " · "
                                + _display("row[1]")
                                + " °C  \n{% endfor %}{% else %}"
                                + tr("Letture non disponibili.", "Readings unavailable.")
                                + "{% endif %}"
                            ),
                        },
                    ],
                }
            )
        for offset, day in ((0, tr("Oggi", "Today")), (1, tr("Ieri", "Yesterday"))):
            status = f"service_status_{offset}"
            self.section(
                day,
                {
                    status: tr("Separazione per servizio", "Breakdown by service"),
                    f"service_mixed_hours_{offset}": tr("Ore miste", "Mixed hours"),
                },
                self.timeline(self.sensors[status]) if status in self.sensors else None,
            )
        return tr("Cronologia", "History"), "mdi:history"

    def timeline(self, entity):
        tr = self.tr
        modes = {
            "heating": tr("Riscaldamento", "Heating"),
            "dhw": tr("ACS", "Hot water"),
            "cooling": tr("Raffrescamento", "Cooling"),
            "standby": tr("Attesa", "Standby"),
            "freeze": tr("Antigelo", "Frost protection"),
            "legionella": tr("Antilegionella", "Legionella prevention"),
            "mixed": tr("Mista", "Mixed"),
        }
        gap = tr("Dati mancanti", "Missing data")
        return (
            f"{{% set slots = state_attr('{entity}', 'timeline') or [] %}}"
            "{% if slots %}"
            + tr(
                "**Ora locale · modalità · minuti osservati**",
                "**Local time · mode · observed minutes**",
            )
            + "\n\n{% for slot in slots %}"
            + _display("as_local(as_datetime(slot.start)).strftime('%H:%M %z')")
            + " · "
            + _display(f"{modes}.get(slot.mode, '{gap}')")
            + " · "
            + _display("(slot.seconds / 60) | round(1)")
            + " min"
            + "{% if slot.seconds < 3600 and slot.mode != 'unknown' %} · "
            + tr("parziale", "partial")
            + "{% endif %}  \n{% endfor %}{% else %}"
            + tr("Cronologia oraria non disponibile.", "Hourly history unavailable.")
            + "{% endif %}"
        )

    def support(self):
        tr = self.tr
        self.section(
            tr("Guasti e storico", "Faults and history"),
            {
                "error": tr("Errore attivo", "Active fault"),
                "error_code": tr("Codice errore", "Fault code"),
                "history_status": tr("Storico guasti", "Fault history"),
                "last_error": tr("Ultimo guasto registrato", "Last recorded fault"),
                "last_error_reason": tr("Descrizione", "Description"),
                "last_error_at": tr("Inizio", "Started"),
                "last_error_cleared": tr("Fine", "Cleared"),
                "p1_30d": tr("P1 noti · 30 giorni", "Known P1 faults · 30 days"),
            },
            self.fault_history(),
        )
        rules = {
            "rule_data_gap": tr("Continuità dati", "Data continuity"),
            "rule_cop_heating": tr("COP riscaldamento", "Heating COP"),
            "rule_cop_dhw": tr("COP ACS", "Hot water COP"),
            "rule_dhw_cycles": tr("Ricariche ACS", "Hot water cycles"),
            "rule_short_activity": tr("Attività brevi", "Short activity"),
        }
        for key, label in rules.items():
            if key in self.sensors:
                self.section(label, {key: tr("Esito", "Result")}, self.rule_reason(key))
        before_test = len(self.sections)
        self.section(
            tr("Collaudo diagnostico", "Diagnostic test"),
            {
                "test_status": tr("Sessione", "Session"),
                "test_progress": tr("Avanzamento", "Progress"),
                "test_elapsed": tr("Tempo trascorso", "Elapsed time"),
                "test_quality": tr("Qualità della raccolta", "Data quality"),
                "test_last_acquisition": tr("Ultima lettura", "Last reading"),
                "test_failed": tr("Letture fallite", "Failed readings"),
                "test_reason": tr("Motivo di arresto", "Stop reason"),
            },
        )
        if len(self.sections) > before_test:
            # The stored account session may move to another unit long after
            # this YAML has been imported. Hide even on unknown/unavailable.
            self.sections[-1]["visibility"] = [
                {"condition": "state", "entity": self.sensors["test_for_unit"], "state": "on"}
            ]
        if self.sections:
            self.sections.append(
                {
                    "type": "grid",
                    "cards": [
                        {
                            "type": "markdown",
                            "content": tr(
                                "Per esportare il report filtrato, apri il menu ⋮ dell’account MELCloud Diagnostics e scegli **Scarica diagnostica**. Se esiste un collaudo, il file contiene il suo rapporto.",
                                "To export the filtered report, open the MELCloud Diagnostics account menu ⋮ and choose **Download diagnostics**. If a test exists, the file contains its report.",
                            ),
                        }
                    ],
                }
            )
        return tr("Assistenza", "Support"), "mdi:clipboard-pulse-outline"

    def fault_history(self):
        tr = self.tr
        if "history_status" not in self.sensors:
            return None
        history = self.sensors["history_status"]
        missing = tr("Storico guasti non disponibile.", "Fault history unavailable.")
        text = f"{{% if not is_state('{history}', 'available') %}}{missing}"
        if "last_error" in self.sensors:
            last = self.sensors["last_error"]
            text += f"{{% elif is_state('{last}', 'unknown') %}}" + tr(
                "Nessun guasto registrato nello storico disponibile.",
                "No faults recorded in the available history.",
            )
        return (
            text + "{% else %}" + tr("Storico disponibile.", "History available.") + "{% endif %}"
        )

    def rule_reason(self, key):
        entity = self.sensors[key]
        tr = self.tr
        reasons = {
            "snapshot_failed": tr("Lettura cloud fallita.", "Cloud reading failed."),
            "snapshot_stale": tr("Lettura cloud in ritardo.", "Cloud reading delayed."),
            "awaiting_snapshot": tr(
                "In attesa della prima lettura.", "Waiting for the first reading."
            ),
            "disconnected": tr("Unità scollegata dal cloud.", "Unit disconnected from the cloud."),
            "report_failed": tr("Acquisizione del report fallita.", "Report retrieval failed."),
            "report_stale": tr("Report energetico in ritardo.", "Energy report delayed."),
            "awaiting_report": tr(
                "In attesa del report energetico.", "Waiting for the energy report."
            ),
            "report_incomplete": tr(
                "Report di ieri incompleto.", "Yesterday’s report is incomplete."
            ),
            "paused": tr("Raccolta in pausa.", "Collection paused."),
            "unsupported": tr("Dati non supportati.", "Data unsupported."),
            "incomplete_window": tr(
                "Letture discontinue nel periodo.", "Gaps in the observation period."
            ),
            "legionella": tr(
                "Ciclo antilegionella nel periodo.", "Legionella cycle in the period."
            ),
            "insufficient_history": tr("Storico insufficiente.", "Insufficient history."),
            "partial_day": tr("Giornata incompleta.", "Incomplete day."),
            "missing_service": tr("Dati del servizio mancanti.", "Missing service data."),
            "missing_conditions": tr("Temperature mancanti.", "Missing temperatures."),
            "low_coverage": tr("Copertura insufficiente.", "Insufficient coverage."),
            "source_changed": tr("Fonte cambiata.", "Data source changed."),
            "method_changed": tr("Metodo cambiato.", "Method changed."),
            "conditions_changed": tr("Condizioni diverse.", "Different conditions."),
            "repeated_drop": tr(
                "Calo del COP in due giorni consecutivi.", "COP dropped on two consecutive days."
            ),
            "no_repeated_drop": tr("Nessun calo ripetuto.", "No repeated drop."),
            "count_change": tr("Numero di ricariche variato.", "Number of cycles changed."),
            "duration_change": tr("Durata delle ricariche variata.", "Cycle duration changed."),
            "stable": tr("Ricariche stabili.", "Stable cycles."),
            "frequent_short_activity": tr("Attività brevi frequenti.", "Frequent short activity."),
            "below_threshold": tr(
                "Attività brevi sotto soglia.", "Short activity below threshold."
            ),
            "current": tr("Dati aggiornati.", "Data up to date."),
        }
        if key == "rule_data_gap":
            reasons = {
                name: reasons[name]
                for name in (
                    "snapshot_failed",
                    "snapshot_stale",
                    "awaiting_snapshot",
                    "disconnected",
                    "report_failed",
                    "report_stale",
                    "awaiting_report",
                    "report_incomplete",
                    "paused",
                    "current",
                )
            }
        missing = tr("Motivo non disponibile.", "Reason unavailable.")
        text = _display(f"{reasons}.get(state_attr('{entity}', 'reason'), '{missing}')")
        if key in ("rule_cop_heating", "rule_cop_dhw"):
            text += (
                f"{{% set evidence = state_attr('{entity}', 'evidence') or {{}} %}}"
                "{% if evidence.baseline_cop is number and evidence.recent_cops is sequence "
                "and evidence.recent_cops | count == 2 %}\n\n"
                + tr("COP di riferimento", "Reference COP")
                + " · "
                + self.decimal("evidence.baseline_cop")
                + "\n\n"
                + tr("Penultimo giorno", "Day before yesterday")
                + " · "
                + self.decimal("evidence.recent_cops[0]")
                + "\n\n"
                + tr("Ieri", "Yesterday")
                + " · "
                + self.decimal("evidence.recent_cops[1]")
                + "{% if evidence.drop_pct is number %}\n\n"
                + tr("Soglia di calo", "Drop threshold")
                + " · "
                + self.decimal("evidence.drop_pct")
                + "%{% endif %}{% endif %}"
            )
        return text
