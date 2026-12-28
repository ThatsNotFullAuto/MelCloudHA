"""Synthetic Home Assistant lifecycle and HACS upgrade checks."""

import asyncio
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest

from custom_components.melcloud_diagnostics.const import VERSION
from tools.check_upgrade import DOMAIN, exercise, install, verify


def test_restart_and_removal_preserve_diagnostic_state(tmp_path):
    component = Path("custom_components") / DOMAIN
    shutil.copytree(component, tmp_path / component, ignore=shutil.ignore_patterns("__pycache__"))
    initial = asyncio.run(exercise(tmp_path, "base", VERSION))
    restarted = asyncio.run(exercise(tmp_path, "candidate", VERSION))
    verify(initial, restarted, "candidate")


@pytest.mark.parametrize("name", ["../outside.py", "custom_components/other.py", "C:/outside.py"])
def test_hacs_install_rejects_unsafe_or_wrapped_paths(tmp_path, name):
    package = tmp_path / "package.zip"
    with ZipFile(package, "w") as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr("const.py", "")
        archive.writestr("__init__.py", "")
        archive.writestr(name, "")
    with pytest.raises(RuntimeError, match="root-level HACS"):
        install(package, tmp_path / "instance")


def test_upgrade_accepts_new_cards_but_rejects_changed_ids():
    initial = {
        "entry_id": "test",
        "report": {},
        "faults": [],
        "entities": {"cop": "sensor.cop"},
        "dashboard": ["sensor.cop"],
    }
    candidate = {
        **initial,
        "entities": {**initial["entities"], "water": "sensor.water"},
        "dashboard": ["sensor.cop", "sensor.water"],
    }
    verify(initial, candidate, "candidate")
    with pytest.raises(RuntimeError, match="entity IDs"):
        verify(initial, {**candidate, "entities": {"cop": "sensor.renamed"}}, "candidate")
    with pytest.raises(RuntimeError, match="Rollback"):
        verify(initial, candidate, "rollback")
