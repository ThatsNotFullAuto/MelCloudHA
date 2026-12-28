"""Offline throttling and recovery on the shared diagnostic reader."""

import asyncio
from datetime import UTC, timedelta
from email.utils import format_datetime
from unittest.mock import Mock

import pytest

from custom_components.melcloud_diagnostics.core import cloud

from .conftest import NOW, UNIT
from .test_cloud import session_for

TWO_HOURS = format_datetime(NOW + timedelta(hours=2), usegmt=True)
PAST = format_datetime(NOW - timedelta(hours=1), usegmt=True)


@pytest.fixture
def clock(monkeypatch):
    """Keep asyncio's own clock running."""
    clock = Mock()
    clock.time.return_value = NOW.timestamp()
    clock.monotonic.return_value = 100.0
    monkeypatch.setattr(cloud, "time", clock)
    return clock


def response(status=200, value=None):
    # One synthetic payload suitable for each successful read.
    body = {"buildings": [], "totalConsumedEnergyForPeriod": 1, "datasets": []}
    headers = {} if value is None else {"Retry-After": value}
    return session_for(body, status, headers).request.return_value


@pytest.mark.parametrize(
    "method,args,minimum,default",
    [
        ("discover", (NOW,), 60, 60),
        ("energy_day", (UNIT, NOW.date(), UTC), 1800, 3600),
        ("water_report", (UNIT, NOW, UTC), 600, 3600),
    ],
)
@pytest.mark.parametrize(
    "value,expected",
    [
        ("7200", 7200),
        (TWO_HOURS, 7200),
        (" 0000007200\t", 7200),
        ("1", "minimum"),
        (PAST, "minimum"),
        (None, "default"),
        ("invalid", "default"),
        ("²", "default"),
        pytest.param("9" * 5000, "default", id="oversized"),
    ],
)
async def test_backoff_and_recovery(auth, clock, method, args, minimum, default, value, expected):
    session = Mock()
    session.request.side_effect = [response(429, value), response()]
    read = getattr(cloud.CloudReader(session, auth), method)
    delay = {"minimum": minimum, "default": default}.get(expected, expected)
    with pytest.raises(cloud.CloudError):
        await read(*args)

    # Changes to wall time after the response must not lift the pause.
    clock.time.return_value += 86400
    clock.monotonic.return_value += delay - 0.01
    with pytest.raises(cloud.CloudError):
        await read(*args)
    auth.async_get_access_token.assert_awaited_once()
    session.request.assert_called_once()

    clock.monotonic.return_value += 0.01
    await read(*args)
    assert session.request.call_count == 2


@pytest.mark.parametrize("value", [TWO_HOURS, "7200", None, "invalid"])
async def test_service_unavailable_honors_explicit_delay_only(auth, clock, value):
    session = Mock()
    session.request.side_effect = [response(503, value), response()]
    reader = cloud.CloudReader(session, auth)
    clock.time.return_value += 0.25
    with pytest.raises(cloud.CloudError, match="Cloud HTTP 503"):
        await reader.discover(NOW)
    if value in (TWO_HOURS, "7200"):
        clock.monotonic.return_value += 7199.5
        with pytest.raises(cloud.CloudError):
            await reader.discover(NOW)
        session.request.assert_called_once()
        clock.monotonic.return_value += 0.5
    assert await reader.discover(NOW) == {}
    assert session.request.call_count == 2


async def test_repeated_context_limits_cover_all_reader_operations(auth, clock):
    session = Mock()
    session.request.side_effect = [response(429, "120"), response(429, "7200"), response()]
    reader = cloud.CloudReader(session, auth)
    for attempts, delay in enumerate((120, 7200), start=1):
        with pytest.raises(cloud.CloudError):
            await reader.discover(NOW)
        clock.monotonic.return_value += delay - 1
        with pytest.raises(cloud.CloudError):
            await reader.history(UNIT)
        with pytest.raises(cloud.CloudError):
            await reader.energy_day(UNIT, NOW.date(), UTC)
        with pytest.raises(cloud.CloudError):
            await reader.water_report(UNIT, NOW, UTC)
        assert session.request.call_count == auth.async_get_access_token.await_count == attempts
        clock.monotonic.return_value += 1
    assert await reader.discover(NOW) == {}
    assert session.request.call_count == 3


async def test_late_response_cannot_shorten_a_longer_pause(auth, clock):
    session = Mock()
    reader = cloud.CloudReader(session, auth)
    delayed = response(429, "120")

    async def finish_later():
        # A second request completes while the first is still in flight.
        with pytest.raises(cloud.CloudError):
            await reader.discover(NOW)
        return delayed.__aenter__.return_value

    delayed.__aenter__.side_effect = finish_later
    session.request.side_effect = [delayed, response(429, "7200"), response()]
    with pytest.raises(cloud.CloudError):
        await reader.discover(NOW)
    clock.monotonic.return_value += 7199
    with pytest.raises(cloud.CloudError):
        await reader.discover(NOW)
    assert session.request.call_count == 2
    clock.monotonic.return_value += 1
    assert await reader.discover(NOW) == {}


async def test_context_limit_during_report_auth_prevents_send(auth, clock):
    session = Mock()
    reader = cloud.CloudReader(session, auth)
    delayed = response(429, "7200")
    started, release = asyncio.Event(), asyncio.Event()

    async def finish_later():
        started.set()
        await release.wait()
        return delayed.__aenter__.return_value

    async def token():
        release.set()
        with pytest.raises(cloud.CloudError, match="Server rate limit"):
            await context
        return "synthetic-token"

    delayed.__aenter__.side_effect = finish_later
    session.request.side_effect = [delayed, response()]
    async with asyncio.timeout(3):
        context = asyncio.create_task(reader.discover(NOW))
        await started.wait()
        auth.async_get_access_token.side_effect = token
        with pytest.raises(cloud.CloudError):
            await reader.energy_day(UNIT, NOW.date(), UTC)
    session.request.assert_called_once()


@pytest.mark.parametrize(
    "energy_status,water_status", [(429, 403), (429, 404), (429, 429), (503, 503)]
)
async def test_report_pauses_are_independent(auth, clock, energy_status, water_status):
    session = Mock()
    session.request.side_effect = [
        response(energy_status, TWO_HOURS),
        response(water_status, "900"),
        response(),
        response(),
        response(),
    ]
    reader = cloud.CloudReader(session, auth)
    with pytest.raises(cloud.CloudError):
        await reader.energy_day(UNIT, NOW.date(), UTC)
    with pytest.raises(cloud.CloudError):
        await reader.water_report(UNIT, NOW, UTC)
    assert await reader.discover(NOW) == {}
    assert session.request.call_count == 3
    clock.monotonic.return_value += 899
    with pytest.raises(cloud.CloudError):
        await reader.water_report(UNIT, NOW, UTC)
    clock.monotonic.return_value += 1
    assert await reader.water_report(UNIT, NOW, UTC) == {}
    clock.monotonic.return_value += 6299
    with pytest.raises(cloud.CloudError):
        await reader.energy_day(UNIT, NOW.date(), UTC)
    assert session.request.call_count == 4
    clock.monotonic.return_value += 1
    assert (await reader.energy_day(UNIT, NOW.date(), UTC)).consumed == 1
    assert session.request.call_count == 5
