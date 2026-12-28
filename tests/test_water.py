"""Synthetic ATW reports, stale readings, timing and transport safeguards."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.cloud import CloudError, CloudReader
from custom_components.melcloud_diagnostics.core.models import DataError
from custom_components.melcloud_diagnostics.core.water import (
    WATER_FIELDS,
    WaterReports,
    parse_water,
    water_params,
)

from .conftest import UNIT
from .test_cloud import session_for

NOW = datetime(2026, 1, 1, 12, 10, tzinfo=UTC)
ZONE = ZoneInfo("Europe/Rome")
FLOW, RETURN = WATER_FIELDS


def test_local_time_echo_and_missing_fields():
    data = [
        {"x": "2026-01-01T" + h, "y": v}
        for h, v in [
            ("12:56:00", 31),
            ("13:00:00", 50),
            ("13:01:01", True),
            ("13:02:21", "nan"),
            ("13:04:02", "29.5"),
            ("13:05:01", 999),
            ("13:10:00", 51),
        ]
    ]
    report = {
        "datasets": [{"id": FLOW, "data": data}, {"id": "flow_temperature_zone1", "data": data}]
    }
    assert parse_water([report], NOW, ZONE) == {
        FLOW: [(int(NOW.timestamp()) - 840, 31), (int(NOW.timestamp()) - 358, 29.5)]
    }
    report["to"] = "2026-01-01T13:10:00"
    data.append({"x": "2026-01-01T13:11:12", "y": 46})
    assert len(parse_water(report, NOW, ZONE)[FLOW]) == 2
    report["datasets"].append(report["datasets"][0])
    with pytest.raises(DataError):
        parse_water(report, NOW, ZONE)


@pytest.mark.parametrize("date", ["2026-10-25", "2026-03-29"])
def test_dst(date):
    now = datetime.fromisoformat(date + "T04:05:00Z")
    rows = [{"x": date + "T02:11:00", "y": 29}, {"x": date + "T02:12:00+01:00", "y": 25}]
    report = {"to": now.isoformat(), "datasets": [{"id": RETURN, "data": rows}]}
    assert len(parse_water(report, now, ZONE)[RETURN]) == 1
    assert water_params(UNIT, now)["to"].endswith("T04:05:00.0000000Z")


async def test_fixed_get_and_backoff(auth):
    session = session_for({"datasets": []})
    reader = CloudReader(session, auth)
    assert await reader.water_report(UNIT, NOW, ZONE) == {}
    args, kwargs = session.request.call_args
    assert args == ("GET", "https://mobile.bff.melcloudhome.com/report/v1/internaltemperatures")
    assert kwargs["allow_redirects"] is False
    assert kwargs["params"]["from"] == "2026-01-01T04:10:00.0000000Z"
    assert kwargs["params"]["period"] == "Hourly"
    session = session_for({}, 429)
    reader = CloudReader(session, auth)
    for _ in range(2):
        with pytest.raises(CloudError):
            await reader.water_report(UNIT, NOW, ZONE)
    assert session.request.call_count == 1


async def test_cache_pause_and_failure():
    reader = MagicMock()
    ts = int(NOW.timestamp())
    reader.water_report = AsyncMock(
        side_effect=[
            {FLOW: [(ts - i, 20) for i in range(0, 90001, 60)], RETURN: [(ts - 20, 18)]},
            CloudError(),
            {},
        ]
    )
    cache = WaterReports(reader, ZONE)

    async def refresh(t=NOW, paused=False):
        await cache.refresh({UNIT: True}, t, lambda: paused)

    await refresh(paused=True)
    reader.water_report.assert_not_awaited()
    await refresh()
    assert len(cache.samples[UNIT, FLOW]) == 145
    assert cache.samples[UNIT, FLOW][-1] == (ts, 20)
    await refresh()
    assert UNIT in cache.failed and cache.samples[UNIT, RETURN] == [(ts - 20, 18)]
    await refresh(NOW + timedelta(days=2))
    assert not cache.failed and not cache.samples[UNIT, FLOW]
