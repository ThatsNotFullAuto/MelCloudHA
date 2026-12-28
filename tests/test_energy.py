"""Synthetic reports only. No account, writes or real network access."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.melcloud_diagnostics.core.cloud import CloudError, CloudReader
from custom_components.melcloud_diagnostics.core.energy import parse_day, report_params, source_kind
from custom_components.melcloud_diagnostics.core.models import DataError
from custom_components.melcloud_diagnostics.core.reports import EnergyReports

from .conftest import UNIT
from .test_cloud import session_for

ROME = ZoneInfo("Europe/Rome")
DAY = date(2026, 3, 29)


def payload():
    return [
        {
            "from": "2026-03-29T00:00:00",
            "datasets": [
                {
                    "id": "interval_energy_consumed",
                    "data": [
                        {"x": "2026-03-29T01:00:00", "y": "1.20"},
                        {"x": "2026-03-29T03:00:00", "y": 0.45},
                        {"x": "2026-03-30T00:00:00", "y": 99},
                    ],
                },
                {
                    "id": "interval_energy_produced",
                    "data": [{"x": "2026-03-29T01:00:00", "y": 6.6}],
                },
            ],
        }
    ]


def test_calendar():
    spring = report_params(UNIT, DAY, ROME)
    assert spring["from"] == "2026-03-28T23:00:00.0000000Z"
    assert spring["to"] == "2026-03-29T22:00:00.0000000Z"
    autumn = report_params(UNIT, date(2026, 10, 25), ROME)
    assert autumn["from"] == "2026-10-24T22:00:00.0000000Z"
    assert autumn["to"] == "2026-10-25T23:00:00.0000000Z"


async def test_daily_get(auth):
    session = session_for(payload())
    reader = CloudReader(session, auth)
    reader.schema_observer = Mock()
    d = await reader.energy_day(UNIT, DAY, ROME)
    assert d.day == DAY and d.consumed == 1.65 and d.produced == 6.6
    # One shared hour is insufficient when the second hour is missing on one side.
    assert d.cop is None and d.reason == "unaligned_hours"
    aligned = payload()
    aligned[0]["datasets"][1]["data"].append({"x": "2026-03-29T03:00:00", "y": 0.0})
    assert parse_day(aligned, DAY, ROME).cop == 4
    args, kwargs = session.request.call_args
    assert args == ("GET", "https://mobile.bff.melcloudhome.com/report/v1/combined-energy")
    assert kwargs["allow_redirects"] is False
    assert kwargs["params"] == report_params(UNIT, DAY, ROME)
    assert "json" not in kwargs
    reader.schema_observer.assert_not_called()


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        [None],
        None,
        {"totalConsumedEnergyForPeriod": -1},
        {"totalConsumedEnergyForPeriod": "nan"},
        {"totalProducedEnergyForPeriod": True},
        {"datasets": []},
        {"datasets": [{"id": "interval_energy_consumed", "data": []}]},
        {"from": "2026-03-30T00:00:00", "totalConsumedEnergyForPeriod": 1},
    ],
)
def test_bad_data_not_zero(data):
    with pytest.raises(DataError):
        parse_day(data, DAY, ROME)


def test_partial_and_zero():
    d = parse_day({"totalConsumedEnergyForPeriod": 1.5}, DAY, ROME)
    assert d.cop is None and d.produced is None
    d = parse_day({"totalProducedEnergyForPeriod": 5, "totalConsumedEnergyForPeriod": 0}, DAY, ROME)
    assert d.cop is None and d.consumed == 0
    assert source_kind({}, "Production") == "unspecified"
    assert source_kind({"hasEstimatedEnergyConsumption": True}, "Consumption") == "estimated"


def test_cop_preserves_precision_until_display():
    d = parse_day(
        {"totalConsumedEnergyForPeriod": 19.08, "totalProducedEnergyForPeriod": 31.38},
        DAY,
        ROME,
    )
    assert d.cop == pytest.approx(31.38 / 19.08)
    assert f"{d.cop:.2f}" == "1.64"


def test_disjoint_hours_keep_energy_without_cop():
    d = parse_day(
        {
            "datasets": [
                {
                    "id": "interval_energy_consumed",
                    "data": [{"x": "2026-03-29T10:00:00", "y": 1.2}],
                },
                {
                    "id": "interval_energy_produced",
                    "data": [{"x": "2026-03-29T17:00:00", "y": 3.6}],
                },
            ],
        },
        DAY,
        ROME,
    )
    assert d.consumed == 1.2
    assert d.produced == 3.6
    assert d.cop is None


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429, 500])
async def test_report_failure_isolated(auth, status):
    session = session_for({"bad": "private"}, status)
    reader = CloudReader(session, auth)
    with pytest.raises(CloudError) as err:
        await reader.energy_day(UNIT, DAY, ROME)
    assert UNIT not in str(err.value)
    assert "private" not in str(err.value)
    if status == 429:
        with pytest.raises(CloudError):
            await reader.energy_day(UNIT, DAY, ROME)
        session.request.assert_called_once()
        assert reader._retry_after == 0


async def test_auth_failure_sanitized(auth):
    session = session_for({})
    auth.async_get_access_token.side_effect = RuntimeError("private")
    reader = CloudReader(session, auth)
    with pytest.raises(CloudError) as err:
        await reader.energy_day(UNIT, DAY, ROME)
    assert err.value.__suppress_context__
    assert "private" not in str(err.value)
    with pytest.raises(ValueError):
        await reader.energy_day("../context", DAY, ROME)
    session.request.assert_not_called()


async def test_reports_isolated_and_fresh():
    reader = AsyncMock()
    cache = EnergyReports(reader, ROME)
    now = datetime(2026, 3, 29, 19, tzinfo=UTC)
    units = {UNIT: Mock(capabilities={"hasEstimatedEnergyConsumption": True})}
    await cache.refresh(units, now, lambda: True)
    reader.energy_day.assert_not_called()
    sample = parse_day(payload(), DAY, ROME)
    reader.energy_day.side_effect = [sample, DataError("empty")]
    await cache.refresh(units, now, lambda: False)
    assert cache.status[UNIT] == "estimated"
    assert cache.get(UNIT, DAY) == sample and cache.get(UNIT, DAY, 1) is None
    reader.energy_day.side_effect = CloudError("private")
    await cache.refresh(units, now + timedelta(days=1), lambda: False)
    assert cache.status[UNIT] == "unavailable"
    assert cache.get(UNIT, DAY) is None


async def test_explicit_unsupported_unit_is_skipped():
    reader = AsyncMock()
    flags = {
        "has" + kind + "Energy" + direction: False
        for kind in ("Estimated", "Measured")
        for direction in ("Consumption", "Production")
    }
    cache = EnergyReports(reader, ROME)
    await cache.refresh({UNIT: Mock(capabilities=flags)}, datetime.now(UTC), lambda: False)
    reader.energy_day.assert_not_called()
    assert cache.status[UNIT] == "unsupported"
