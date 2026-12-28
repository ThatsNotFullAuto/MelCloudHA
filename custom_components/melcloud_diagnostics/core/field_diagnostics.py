"""Recognise hydraulic and heater fields without recording private API payloads."""

import re
from itertools import islice

from .models import boolean, number
from .test_privacy import (
    CANDIDATES,
    CAPABILITIES,
    EXCLUDED_UNIT_FIELDS,
    MAX_INSPECT_ITEMS,
    PARAMETERS,
    UNIT_FIELDS,
)

# Hypotheses, not a claim that MELCloud Home implements these names or units.
_FLOW = {
    "flowrate",
    "waterflowrate",
    "primaryflowrate",
    "primarywaterflowrate",
    "watercirculationflowrate",
    "heatingflowrate",
    "pumpflowrate",
    "waterflow",
    "flowratelpm",
    "waterflowratelpm",
    "flowratelitresperminute",
    "flowrateprimary",
    "flowrateprimarycircuit",
    "circulationflowrate",
}
_HEATERS = {
    "boosterheater": "booster",
    "boosterheater1": "booster_1",
    "boosterheater2": "booster_2",
    "boosterheater3": "booster_3",
    "immersionheater": "immersion",
    "backupheater": "backup",
    "auxiliaryheater": "auxiliary",
    "electricheater": "electric",
    "electricalheater": "electric",
    "additionalheater": "additional",
}
_STATUS = {
    prefix + key + suffix: label
    for key, label in _HEATERS.items()
    for prefix in ("", "is")
    for suffix in ("status", "state", "active", "on", "running", "inoperation", "operating")
}
_STATUS.update({f"boosterheaterstatus{i}": f"booster_{i}" for i in (1, 2, 3)})
_SPEC = {
    key + suffix: label
    for key, label in _HEATERS.items()
    for suffix in ("capacity", "enabled", "available", "installed", "permission")
}
_SPEC.update({"has" + key: label for key, label in _HEATERS.items()})
_MAX_FIELDS = 32
_HEATER_HINTS = ("heater", "booster", "immersion", "auxiliaryheat", "electricheat", "resistance")
_FLOW_HINTS = ("flowrate", "waterflow", "hydraulicflow", "circulationrate", "lpm")


def _classify(name):
    if not isinstance(name, str) or not name.isascii() or not 1 <= len(name) <= 80:
        return None
    key = re.sub(r"[_ -]", "", name).lower()
    if key in _FLOW:
        return "flow_rate", "l_min" if key.endswith(("lpm", "litresperminute")) else "unit_unknown"
    if key in _STATUS:
        return "heater_status", _STATUS[key]
    if key in _SPEC:
        return "heater_specification", _SPEC[key]
    if key in _HEATERS:
        return "heater_unspecified", _HEATERS[key]
    # Do not export arbitrary field names, even if they look interesting.
    if any(hint in key for hint in _HEATER_HINTS):
        return "unclassified_hint", "heater"
    if any(hint in key for hint in _FLOW_HINTS):
        return "unclassified_hint", "flow"
    return None


def _candidate(name, value, section, *, metadata=False):
    match = _classify(name)
    if match is None:
        return None
    category, target = match
    row = {"section": section, "category": category, "target": target}
    if category != "unclassified_hint":
        # All other matches are exact members of the static vocabulary above.
        row["key"] = re.sub(r"[_ -]", "", name).lower()
    if metadata:
        row["quality"] = "metadata_only"
    elif value is None:
        row["quality"] = "null"
    elif category == "heater_status":
        flag = boolean(value) if not isinstance(value, str) or len(value) <= 5 else None
        if flag is None:
            row["quality"] = "unverified"
        else:
            row.update(quality="boolean_candidate", value=flag)
    elif category == "flow_rate":
        # A bare FlowRate has no proven unit. Do not turn it into a measurement.
        numeric = None
        if type(value) in (float, int) or (
            isinstance(value, str) and re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,4})?", value)
        ):
            if type(value) is not int or value.bit_length() <= 16:
                numeric = number(value)
        if numeric is None or not 0 <= numeric <= 100:
            row["quality"] = "unverified"
        elif target == "l_min":
            row.update(quality="numeric_candidate", value=numeric)
        else:
            row["quality"] = "numeric_unit_unknown"
    else:
        row["quality"] = "metadata_only"
    return row


def inspect_unit(raw):
    """Count the same redaction groups as Collaudo, without keeping any alias."""
    result = {"fields": [], "sections": {}, "truncated": False}
    remaining = MAX_INSPECT_ITEMS

    def add(row):
        if row:
            result["fields"].append(row)

    def nested(container, depth=0):
        # Nested objects are not part of the old inventory. Only look at keys.
        nonlocal remaining
        if not isinstance(container, (dict, list)) or not container:
            return
        if depth >= 3 or len(container) > remaining:
            result["truncated"] = True
            return
        if isinstance(container, dict) and any(
            isinstance(key, str)
            and key.casefold() in ("id", "unitid", "unit_id", "deviceid")
            and value != raw["id"]
            for key, value in container.items()
        ):
            return
        for item in container:
            if remaining == 0:
                result["truncated"] = True
                return
            remaining -= 1
            if isinstance(container, dict):
                if item in EXCLUDED_UNIT_FIELDS:
                    continue
                add(_candidate(item, None, "nested", metadata=True))
                item = container[item]
            nested(item, depth + 1)

    def scan(section, group, known):
        limit = MAX_INSPECT_ITEMS
        if len(group) > limit:
            result["truncated"] = True
        stats = {"inspected": 0, "redacted": 0}
        result["sections"][section] = stats
        for item in islice(group, limit):
            if section == "settings[]":
                name, value = item["name"], item.get("value")
            else:
                name, value = item, group[item]
                if section == "unit" and name in EXCLUDED_UNIT_FIELDS:
                    continue
            stats["inspected"] += 1
            if name not in known:
                stats["redacted"] += 1
            add(_candidate(name, value, section, metadata=section == "capabilities"))
            if section != "unit" or name not in ("capabilities", "settings"):
                nested(value)

    scan("unit", raw, (*UNIT_FIELDS, *CANDIDATES))
    scan("settings[]", raw["settings"], (*PARAMETERS, *CANDIDATES))
    scan("capabilities", raw.get("capabilities") or {}, CAPABILITIES)
    if len(result["fields"]) > _MAX_FIELDS:
        result["truncated"] = True
        result["fields"].sort(key=lambda row: (row["section"] == "nested", "key" not in row))
        del result["fields"][_MAX_FIELDS:]
    return result


def inspect_report(raw, identifier=None):
    """Project only dataset names to categories after the ordinary parser has vetted scope."""
    report = raw[0] if isinstance(raw, list) else raw
    keys = [k for k in report if isinstance(k, str) and k.casefold() == "datasets"]
    if len(keys) != 1 or not isinstance(report[keys[0]], list):
        return {"status": "unavailable", "fields": []}
    series = report[keys[0]]
    fields = []
    skipped = 0
    for item in series[:MAX_INSPECT_ITEMS]:
        if not isinstance(item, dict):
            skipped += 1
            continue
        if any(
            isinstance(key, str)
            and key.casefold() in ("unitid", "unit_id")
            and (not isinstance(value, str) or value.lower() != identifier)
            for key, value in item.items()
        ):
            skipped += 1
            continue
        name = item.get("id", item.get("Id"))
        if not isinstance(name, str) or ("Id" in item and item["Id"] != name):
            skipped += 1
            continue
        if row := _candidate(name, None, "datasets", metadata=True):
            fields.append(row)
    if len(fields) > _MAX_FIELDS:
        fields.sort(key=lambda row: "key" not in row)
    return {
        "status": "ok",
        "series": min(len(series), MAX_INSPECT_ITEMS) - skipped,
        "truncated": bool(skipped or len(series) > MAX_INSPECT_ITEMS or len(fields) > _MAX_FIELDS),
        "fields": fields[:_MAX_FIELDS],
    }
