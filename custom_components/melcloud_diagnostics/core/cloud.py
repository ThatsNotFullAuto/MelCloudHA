"""Small allowlisted transport; upstream authentication is reused, controls are not."""

import asyncio
import logging
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout
from aiomelcloudhome.exceptions import MelCloudHomeAuthenticationError

from .energy import REPORT_PATH, parse_day, report_params
from .field_diagnostics import inspect_report
from .health import DiagnosticHealth
from .models import DataError, Fault, Snapshot, unit_id
from .water import WATER_PATH, parse_water, water_params

API_BASE = "https://mobile.bff.melcloudhome.com"
LOGGER = logging.getLogger(__name__)


def _retry_seconds(value: str | None) -> int | None:
    """Convert Retry-After to a delay once, before switching to monotonic time."""
    if not value:
        return None
    value = value.strip(" \t")
    if value.isascii() and value.isdigit():
        # Keep the reports' eight-digit guard without rejecting leading zeros.
        digits = value.lstrip("0") or "0"
        return int(digits) if len(digits) <= 8 else None
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:  # HTTP's legacy asctime format is always UTC.
            when = when.replace(tzinfo=UTC)
        return ceil(when.timestamp() - time.time())
    except (ValueError, OverflowError, OSError):
        return None


def _retry_deadline(response, previous: float, *, minimum: int, default: int = 3600) -> float:
    """Overlapping responses may extend a pause but must never shorten it."""
    seconds = _retry_seconds(response.headers.get("Retry-After"))
    if seconds is None:
        if response.status == 503:
            return previous
        seconds = default
    return max(previous, time.monotonic() + max(minimum, seconds))


def operation_name(path, writer):
    if writer:
        return "setpoint_write"
    if path == "/context":
        return "account_context"
    return "error_history" if path.endswith("/errorlog") else "unit_snapshot"


class CloudError(Exception):
    """Cloud acquisition failed."""


class AuthenticationError(CloudError):
    """Authentication needs user attention."""


class HistoryUnsupported(CloudError):
    """History endpoint unavailable or not authorized for this account."""


class CloudReader:
    """Only exposes diagnostic GETs; no arbitrary URL or request method."""

    def __init__(self, session: ClientSession, auth, *, auth_lock=None, health=None) -> None:
        self._session = session
        self._auth = auth
        self._auth_lock = auth_lock if auth_lock is not None else asyncio.Lock()
        self._retry_after = 0.0
        self._energy_retry = 0.0
        self._water_retry = 0.0
        self.health = health if health is not None else DiagnosticHealth()
        self.schema_observer = None
        self.report_fields = {}

    def _remember_series(self, identifier, kind, raw, *, day=None):
        """Only series metadata for the last water report and two newest energy dates."""
        try:
            fields = inspect_report(raw, identifier)
            fields["received_at"] = datetime.now(UTC).isoformat()
            inventory = self.report_fields.setdefault(identifier, {})
            if day is None:
                inventory[kind] = fields
            else:
                days = inventory.setdefault(kind, {})
                days[day.isoformat()] = fields
                if len(days) > 2:
                    del days[min(days)]
        except Exception:
            LOGGER.debug("Series inventory unavailable; cloud reading continues")

    def _check_backoff(self, path: str) -> None:
        now = time.monotonic()
        if now < self._retry_after:
            raise CloudError("Server rate limit: waiting before next request")
        if path == REPORT_PATH and now < self._energy_retry:
            raise CloudError("Report backoff")
        if path == WATER_PATH and now < self._water_retry:
            raise CloudError("Water report backoff")

    async def _access(self, path: str):
        async with self._auth_lock:
            self._check_backoff(path)
            try:
                token = await self._auth.async_get_access_token()
            except MelCloudHomeAuthenticationError:
                raise AuthenticationError("Cloud authentication failed") from None
            except Exception:
                raise CloudError("Authentication service unavailable") from None
        # Another request may have been throttled while we were awaiting the token.
        self._check_backoff(path)
        return token

    async def energy_day(self, identifier, day, zone):
        """A fixed daily report. Never pass its response to schema capture."""
        params = report_params(identifier, day, zone)
        token = await self._access(REPORT_PATH)
        try:
            async with self._session.request(
                "GET",
                API_BASE + REPORT_PATH,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=ClientTimeout(total=15),
                allow_redirects=False,
            ) as response:
                if response.status in (429, 503):
                    self._energy_retry = _retry_deadline(response, self._energy_retry, minimum=1800)
                if response.status != 200:
                    raise CloudError(f"Energy HTTP {response.status}")
                raw = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError):
            raise CloudError("Energy report unavailable") from None
        result = parse_day(raw, day, zone, identifier=params["unitId"])
        self._remember_series(params["unitId"], "energy", raw, day=day)
        return result

    async def water_report(self, identifier, now, zone):
        """One fixed read-only request for both temperatures, isolated from controls."""
        params = water_params(identifier, now)
        token = await self._access(WATER_PATH)
        try:
            async with self._session.request(
                "GET",
                API_BASE + WATER_PATH,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
                timeout=ClientTimeout(total=15),
                allow_redirects=False,
            ) as response:
                status = response.status
                if status in (403, 404, 429, 503):
                    self._water_retry = _retry_deadline(response, self._water_retry, minimum=600)
                if status != 200:
                    raise CloudError(f"Water HTTP {status}")
                raw = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError):
            raise CloudError("Water report unavailable") from None
        result = parse_water(raw, now, zone, identifier=params["unitId"])
        self._remember_series(params["unitId"], "water", raw)
        return result

    async def _request(
        self, path: str, *, payload: dict | None = None, writer: bool = False, authorize=None
    ) -> Any:
        operation = operation_name(path, writer)
        started = time.monotonic()
        LOGGER.debug("Cloud request started: operation=%s", operation)
        try:
            result = await self._perform_request(
                path, payload=payload, writer=writer, authorize=authorize
            )
        except asyncio.CancelledError:
            self.health.record(operation, "cancelled", (time.monotonic() - started) * 1000)
            LOGGER.debug("Cloud request cancelled: operation=%s", operation)
            raise
        except Exception as error:
            elapsed = (time.monotonic() - started) * 1000
            self.health.record(operation, "error", elapsed, type(error).__name__)
            LOGGER.debug(
                "Cloud request failed: operation=%s error_type=%s elapsed_ms=%.1f",
                operation,
                type(error).__name__,
                elapsed,
            )
            raise
        elapsed = (time.monotonic() - started) * 1000
        self.health.record(operation, "success", elapsed)
        LOGGER.debug("Cloud request completed: operation=%s elapsed_ms=%.1f", operation, elapsed)
        # A guarded device download must stay outside any concurrent diagnostic test.
        if not writer and authorize is None and self.schema_observer is not None:
            try:
                identifier = path.split("/")[3] if path.startswith("/monitor/atwunit/") else None
                self.schema_observer(operation, result, identifier)
            except Exception:
                LOGGER.debug("Diagnostic schema observer failed; cloud reading continues")
        return result

    async def _perform_request(
        self, path: str, *, payload: dict | None = None, writer: bool = False, authorize=None
    ) -> Any:
        unit_path = re.fullmatch(r"/monitor/atwunit/[0-9a-f-]{36}", path)
        if writer:
            if not isinstance(self, SetpointWriter) or not unit_path:
                raise PermissionError("Device writes are disabled on this transport")
            if authorize is None:
                raise PermissionError("No confirmation gate authorization")
        elif path != "/context" and not re.fullmatch(
            r"/monitor/atwunit/[0-9a-f-]{36}(?:/errorlog)?", path
        ):
            raise PermissionError("Endpoint outside diagnostic allowlist")
        # All callers construct paths internally from canonical UUIDs.
        token = await self._access(path)
        if writer or (unit_path and authorize is not None):
            # Recheck the write permission or the device download guard after authentication.
            authorize()
        try:
            async with self._session.request(
                "PUT" if writer else "GET",
                API_BASE + path,
                headers={"Authorization": f"Bearer {token}"},
                json=payload,
                timeout=ClientTimeout(total=20),
                allow_redirects=False,
            ) as response:
                operation = operation_name(path, writer)
                self.health.http_statuses[operation] = response.status
                LOGGER.debug(
                    "Cloud response: operation=%s http_status=%d", operation, response.status
                )
                if response.status == 401:
                    raise AuthenticationError("Authentication expired")
                if response.status in (429, 503):
                    self._retry_after = _retry_deadline(
                        response, self._retry_after, minimum=60, default=60
                    )
                if response.status == 429:
                    raise CloudError("Server rate limit")
                if response.status in (403, 404) and path.endswith("/errorlog"):
                    raise HistoryUnsupported("History unavailable for this unit/account")
                if not 200 <= response.status < 300:
                    raise CloudError(f"Cloud HTTP {response.status}")
                if writer:
                    return None
                return await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError):
            # Never include URLs, headers, response bodies or credentials in errors.
            raise CloudError("Cloud request failed or returned invalid JSON") from None

    async def discover(self, now) -> dict[str, Snapshot]:
        raw = await self._request("/context")
        if not isinstance(raw, dict) or not isinstance(raw.get("buildings"), list):
            raise DataError("Invalid account context")
        result = {}
        for building in raw["buildings"]:
            if not isinstance(building, dict) or not isinstance(
                building.get("airToWaterUnits", []), list
            ):
                raise DataError("Invalid building")
            for item in building.get("airToWaterUnits", []):
                snapshot = Snapshot.parse(item, now)
                if snapshot.id in result:
                    raise DataError("Duplicate unit in account context")
                result[snapshot.id] = snapshot
        return result

    async def read_unit(self, identifier: str, now, *, diagnostic_guard=None) -> Snapshot:
        identifier = unit_id(identifier)
        raw = await self._request(f"/monitor/atwunit/{identifier}", authorize=diagnostic_guard)
        result = Snapshot.parse(raw, now)
        if result.id != identifier:
            raise DataError("Response belongs to a different unit")
        return result

    async def history(self, identifier: str) -> list[Fault]:
        raw = await self._request(f"/monitor/atwunit/{unit_id(identifier)}/errorlog")
        if not isinstance(raw, list):
            raise DataError("Invalid error log")
        return [Fault.parse(item) for item in raw]


class SetpointWriter(CloudReader):
    """Created only when control is enabled; called only by ConfirmationGate."""

    async def write(self, identifier: str, field: str, value: float, *, authorize) -> None:
        from .control import FIELDS

        if field not in FIELDS:
            raise ValueError("Unsupported writable field")
        await self._request(
            f"/monitor/atwunit/{unit_id(identifier)}",
            payload={FIELDS[field].api: value},
            writer=True,
            authorize=authorize,
        )
