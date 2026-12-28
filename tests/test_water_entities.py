"""Separate acquisition times and limited state lifetimes."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

from custom_components.melcloud_diagnostics.core.models import Snapshot
from custom_components.melcloud_diagnostics.core.water import WaterReports
from custom_components.melcloud_diagnostics.water import WATER_SENSORS, WaterSensor

from .conftest import UNIT


def test_water_sensor(raw_unit):
    now = datetime.now(UTC)
    ts = int(now.timestamp())
    coord = MagicMock()
    coord.data = {UNIT: Snapshot.parse(raw_unit, now)}
    coord.water = WaterReports(None, UTC)
    sensors = [WaterSensor(coord, UNIT, desc) for desc in WATER_SENSORS]
    assert len({s.unique_id for s in sensors}) == 2
    for s in sensors:
        assert s.native_value is None
        slot = (UNIT, s.entity_description.key)
        coord.water.samples[slot] = [(ts - 7200, 31)]
        assert s.native_value is None
        coord.water.samples[slot].append((ts, 22.5))
        assert s.native_value == 22.5
        assert s.extra_state_attributes["sampled_at"] == datetime.fromtimestamp(ts, UTC).isoformat()
        assert UNIT not in str(s.extra_state_attributes)
        assert "recent_c" in s._unrecorded_attributes
