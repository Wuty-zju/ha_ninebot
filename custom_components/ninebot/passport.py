"""Renew a verified account under the same lock as all ninecli operations.

Passport wire contract adapted from kxn/ninebot-recon d0c4819 (MIT, copyright
2026 kxn). See licenses/SOURCES.json and licenses/ninebot-recon-MIT.txt.
"""

import asyncio
import hashlib
import json
import os
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp

from .async_utils import async_drain
from .exceptions import (
    Endpoint,
    ErrorKind,
    FailurePhase,
    NinebotAuthError,
    NinebotError,
    upstream_result_code,
)
from .http_policy import rate_limit_delay
from .native_history import (
    CLIENT_VERSION,
    MAX_SESSION_BYTES,
    HistorySession,
    UnsupportedHistoryRegion,
    read_account,
    read_session,
)
from .renewal_history import RenewalHistory, RenewalResult
from .vehicle_cache import cache_io

_PATH = "/v3/user/refresh"
_URL = "https://api-passport-bj.ninebot.com" + _PATH
# Public application constant used by the Passport signing convention.
_CLIENT_KEY = "e177176a-3b3e-1513-e26e-d1123034cb66"
# 0.1.7 switches to its legacy refresh at seven days. Cover an in-flight read.
_RENEW_BEFORE = 7 * 86400 + 60
CONF_RENEWAL_PROFILE = "renewal_profile"
CONF_RENEWAL_REVISION = "renewal_revision"
DEFAULT_RENEWAL_PROFILE = "default"
RENEWAL_WINDOWS = {"faster": 10 * 86400, "default": 8 * 86400, "slower": _RENEW_BEFORE}


def renewal_profile(options: Mapping[str, Any]) -> str:
    value = options.get(CONF_RENEWAL_PROFILE)
    return value if isinstance(value, str) and value in RENEWAL_WINDOWS else DEFAULT_RENEWAL_PROFILE


def _expiry(value: object) -> float:
    """Passport and the native token file use absolute Unix milliseconds."""
    if type(value) is int or isinstance(value, str):
        digits = str(value)
        if len(digits) == 13 and digits.isascii() and digits.isdecimal():
            return int(digits) / 1000
    raise NinebotError(ErrorKind.PROTOCOL)


def _credential(value: object) -> bool:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 8192
        and value.isascii()
        and value.isprintable()
        and " " not in value
    )


def _request(access: str, refresh: str, timestamp: str) -> tuple[dict[str, str], dict[str, str]]:
    body = {"device": "ANDROID", "access_token": access, "refresh_token": refresh}
    headers = {
        "App_version": CLIENT_VERSION,
        "Os": "Android",
        "Os_language": "zh-hans-cn",
        "Os_version": "13",
        "Timestamp": timestamp,
    }
    fields = {key.lower(): value for key, value in headers.items()}
    fields.update(body, clientKey=_CLIENT_KEY, url=_PATH)
    canonical = "&".join(f"{key}={fields[key]}" for key in sorted(fields))
    headers["Sign"] = hashlib.sha256(canonical.encode()).hexdigest()
    headers["Clientid"] = "vehicle_app_prod"
    headers["Content-Type"] = "application/json; charset=UTF-8"
    headers["Accept-Encoding"] = "identity"
    return body, headers


async def _exchange(http: aiohttp.ClientSession, access: str, refresh: str) -> dict[str, Any]:
    body, headers = _request(access, refresh, str(time.time_ns() // 1_000_000))
    try:
        async with http.post(
            _URL,
            json=body,
            headers=headers,
            allow_redirects=False,
            proxy=None,
            ssl=True,
            timeout=aiohttp.ClientTimeout(total=10),
        ) as response:
            if response.status == 401:
                raise NinebotAuthError()
            if response.status == 429:
                raise NinebotError(
                    ErrorKind.SERVICE,
                    retry_after=rate_limit_delay(
                        response.headers.get("Retry-After"), datetime.now(UTC)
                    ),
                )
            if response.status != 200:
                raise NinebotError(ErrorKind.SERVICE)
            data = bytearray()
            async for chunk in response.content.iter_chunked(16384):
                if len(data) + len(chunk) > MAX_SESSION_BYTES:
                    raise NinebotError(ErrorKind.PROTOCOL)
                data.extend(chunk)
            reply = json.loads(data)
    except (aiohttp.ClientError, TimeoutError):
        raise NinebotError(ErrorKind.CONNECTION) from None
    except (ValueError, RecursionError):
        raise NinebotError(ErrorKind.PROTOCOL) from None
    if not isinstance(reply, dict):
        raise NinebotError(ErrorKind.PROTOCOL)
    code = upstream_result_code(reply.get("resultCode", reply.get("code")))
    if code is None:
        raise NinebotError(ErrorKind.PROTOCOL)
    if code not in (0, 90000):
        error = NinebotAuthError() if code == 90016 else NinebotError(ErrorKind.SERVICE)
        error.observe_response(None, {"error": {"upstream_code": code}})
        raise error
    if not isinstance(reply.get("data"), dict):
        raise NinebotError(ErrorKind.PROTOCOL)
    return reply["data"]


def _commit(
    directory: Path, lease: HistorySession, previous: dict[str, Any], data: dict[str, Any]
) -> tuple[float, int]:
    """Publish only the credential fields. No upstream profile can replace the owner."""
    for key in ("uuid", "business_uid", "region"):
        if key in data and (
            key not in previous
            or not isinstance(data[key], (str, int))
            or str(data[key]) != str(previous[key])
        ):
            raise NinebotAuthError()
    now = time.time()
    expires = _expiry(data.get("accessTokenValidity"))
    access = data.get("access_token")
    refresh = data.get("refresh_token", previous["refresh_token"])
    if not _credential(access) or not _credential(refresh) or expires <= now + _RENEW_BEFORE:
        raise NinebotError(ErrorKind.PROTOCOL)
    tokens = {
        **previous,
        "access_token": access,
        "refresh_token": refresh,
        "accessTokenValidity": str(data["accessTokenValidity"]),
        "saved_at": int(now),
    }
    raw = json.dumps(tokens, ensure_ascii=False).encode()
    if len(raw) > MAX_SESSION_BYTES:
        raise NinebotError(ErrorKind.PROTOCOL)
    fd, name = tempfile.mkstemp(prefix=".renew-", dir=directory)
    candidate = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if read_session(directory, lease.uid).fingerprint != lease.fingerprint:
            raise NinebotError(ErrorKind.BUSY)
        os.replace(candidate, directory / "tokens.json")
    finally:
        candidate.unlink(missing_ok=True)
    return expires, int(now)


class SessionRenewal:
    """One account's renewal deadlines and outcomes, without retaining credentials."""

    def __init__(
        self,
        directory: Path,
        uid: str,
        http: aiohttp.ClientSession,
        profile: str = DEFAULT_RENEWAL_PROFILE,
        history: RenewalHistory | None = None,
    ) -> None:
        self._directory = directory
        self._uid = uid
        self._http = http
        self._window = RENEWAL_WINDOWS[profile]
        self._history = history or RenewalHistory()
        self._expires: float | None = None
        self._saved: int | None = None
        self._check_at = 0.0
        self._defer_until = 0.0
        self._safe_until = 0.0
        self._read_during_backoff = False
        self._rejected = False
        self._retry_at = 0.0
        self._failures = 0
        self._rejections = 0
        self._reauth = False
        self._rotated_at: float | None = None

    def set_profile(self, profile: str) -> None:
        """Recompute on the next request without clearing a server cooldown."""
        self._window = RENEWAL_WINDOWS[profile]
        self._check_at = 0

    def _deadline(self, expires: float) -> float:
        deadline = max(expires - self._window, self._defer_until)
        # Short grants may already be inside the window when issued.
        if self._saved is not None and 0 < self._saved < self._safe_until:
            return max(deadline, (self._saved + self._safe_until) / 2)
        return deadline

    def _schedule(self, expires: float, saved: object) -> None:
        if expires != self._expires or saved != self._saved:
            self._defer_until = 0
        self._expires = expires
        self._saved = saved if type(saved) is int else None
        self._safe_until = expires - _RENEW_BEFORE
        self._check_at = self._deadline(expires)

    def diagnostics(self) -> dict[str, Any]:
        """Report the next eligible request, never an independent timer."""
        if self._reauth:
            return self._history.snapshot(expires=self._expires, schedule="reauth_required")
        now = time.time()
        delay = self._retry_at - time.monotonic()
        due = self._check_at or (self._deadline(self._expires) if self._expires else 0)
        if self._rejected or not self._expires:
            due = 0
        if delay > 0 and now + delay > due:
            return self._history.snapshot(
                expires=self._expires, eligible=now + delay, schedule="retry_wait"
            )
        if not due and not self._retry_at:
            return self._history.snapshot()
        return self._history.snapshot(
            expires=self._expires,
            eligible=due or None,
            schedule="scheduled" if due > now else "next_request",
        )

    async def ensure(
        self,
        stop: Callable[[], Awaitable[None]],
        *,
        expired: bool = False,
        rejected: HistorySession | None = None,
        manual: bool = False,
        read_only: bool = False,
    ) -> None:
        """Caller owns the client lock until any started rotation has drained."""
        if self._reauth:
            raise NinebotAuthError()
        if expired or rejected is not None:
            self._rejected = True
        can_read = read_only and not manual and not self._rejected
        if (delay := self._retry_at - time.monotonic()) > 0:
            if can_read and self._read_during_backoff and time.time() < self._safe_until:
                return
            raise NinebotError(ErrorKind.SERVICE, retry_after=delay)
        if not self._rejected and not manual and time.time() < self._check_at:
            return
        if (
            manual
            and not self._rejected
            and self._rotated_at is not None
            and time.monotonic() - self._rotated_at < 60
        ):
            return
        try:
            lease, tokens = await cache_io(read_account, self._directory, self._uid)
        except UnsupportedHistoryRegion:
            # Other regions retain their existing native client routing.
            self._expires = None
            if expired or rejected is not None:
                raise NinebotAuthError() from None
            if manual:
                raise NinebotError(ErrorKind.PLATFORM) from None
            self._check_at = float("inf")
            return
        if rejected is not None and rejected.fingerprint != lease.fingerprint:
            raise NinebotError(ErrorKind.BUSY)
        try:
            self._schedule(_expiry(tokens.get("accessTokenValidity")), tokens.get("saved_at"))
        except NinebotError:
            self._expires = None
            self._safe_until = self._check_at = 0
        if not self._rejected and not manual and time.time() < self._check_at:
            return
        await stop()
        # A rotating refresh token may already have been consumed at cancellation.
        try:
            await async_drain(asyncio.create_task(self._rotate(lease, tokens, manual=manual)))
        except NinebotError:
            if not (can_read and self._read_during_backoff and time.time() < self._safe_until):
                raise

    async def _rotate(self, lease: HistorySession, tokens: dict[str, Any], *, manual: bool) -> None:
        previous = self._expires
        self._read_during_backoff = False
        try:
            refresh = tokens.get("refresh_token")
            if not _credential(refresh) or (
                self._rotated_at is not None and time.monotonic() - self._rotated_at < 60
            ):
                raise NinebotAuthError()
            data = await _exchange(self._http, lease.access_token, str(refresh))
            expires, saved = await cache_io(_commit, self._directory, lease, tokens, data)
        except NinebotError as err:
            # Only repeated, structured Passport rejections count. Never parse
            # proxy text or promote a generic 502, timeout or rate limit to auth.
            early = not self._rejected and time.time() < self._safe_until
            if err.context.upstream_code == 90002 and not early:
                self._rejections += 1
            else:
                self._rejections = 0
                if early and err.context.upstream_code == 90002:
                    # An early refusal may depend on how much lifetime is left.
                    # Keep the normal deadline for manual-only attempts.
                    self._defer_until = min(self._safe_until, time.time() + 86400)
                    self._check_at = max(self._check_at, self._defer_until)
            if isinstance(err, NinebotAuthError) or self._rejections >= 2:
                self._reauth = True
                await self._history.async_record(
                    manual=manual, at=time.time(), result=RenewalResult.REAUTH, previous=previous
                )
                failure = NinebotAuthError()
                failure.context = err.context
                failure.at_endpoint(Endpoint.REFRESH)
                failure.at_phase(FailurePhase.AUTH_REFRESH)
                raise failure from None
            self._read_during_backoff = (
                early
                and err.kind in (ErrorKind.CONNECTION, ErrorKind.SERVICE)
                and err.retry_after is None
            )
            self._failures += 1
            if err.retry_after is not None:
                outcome = RenewalResult.LIMITED
            elif err.kind in (ErrorKind.CONNECTION, ErrorKind.SERVICE):
                outcome = RenewalResult.TEMPORARY
            else:
                outcome = RenewalResult.FAILED
            delay = min(900, 60 * 2 ** min(4, self._failures - 1))
            err.retry_after = max(delay, err.retry_after or 0)
            self._retry_at = time.monotonic() + err.retry_after
            err.at_endpoint(Endpoint.REFRESH)
            err.at_phase(FailurePhase.AUTH_REFRESH)
            await self._history.async_record(
                manual=manual, at=time.time(), result=outcome, previous=previous
            )
            raise
        self._defer_until = 0
        self._schedule(expires, saved)
        self._rejected = False
        self._rotated_at = time.monotonic()
        self._failures = self._rejections = 0
        self._retry_at = 0
        await self._history.async_record(
            manual=manual,
            at=time.time(),
            result=RenewalResult.SUCCESS,
            previous=previous,
            renewed=expires,
        )
