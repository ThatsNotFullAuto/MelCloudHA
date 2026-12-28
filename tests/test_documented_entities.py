"""Keep the entity reference aligned with the component's stable keys."""

import re
from pathlib import Path
from types import SimpleNamespace

from custom_components.melcloud_diagnostics import binary_sensor, button, sensor, test_entities
from custom_components.melcloud_diagnostics.core.local_energy import SERVICES
from custom_components.melcloud_diagnostics.local import SelectedCOP


async def test_entity_tables_cover_all_stable_keys():
    groups = (
        sensor.DESCRIPTIONS,
        binary_sensor.DESCRIPTIONS,
        sensor.ENERGY_SENSORS,
        sensor.WATER_SENSORS,
        sensor.SERVICE_SENSORS,
        sensor.HISTORY_SENSORS,
        sensor.RULE_SENSORS,
        test_entities.SENSOR_DESCRIPTIONS,
    )
    expected = {description.key for group in groups for description in group}

    # Optional COP descriptions are constructed per configured service.
    coordinator = SimpleNamespace(data={"unit": SimpleNamespace(name="Ecodan")})
    for service in SERVICES:
        entity = SelectedCOP(coordinator, "unit", service)
        expected.add(entity.entity_description.key)

    # The stop button has a stable suffix but no entity description.
    entry = SimpleNamespace(entry_id="entry", runtime_data=SimpleNamespace(test_manager=object()))
    buttons = []
    await button.async_setup_entry(None, entry, buttons.extend)
    expected.update(entity.unique_id.removeprefix("entry_") for entity in buttons)

    guide = Path(__file__).resolve().parents[1] / "docs" / "ENTITA.md"
    documented = set()
    for line in guide.read_text(encoding="utf-8").splitlines():
        if line.startswith("|"):
            first_cell = line.split("|", 2)[1]
            documented.update(re.findall(r"`([A-Za-z0-9_]+)`", first_cell))

    assert documented == expected
