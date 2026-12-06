"""Managed, authenticated loopback transport for the pinned ninecli package.

The Go child owns the encrypted upstream protocol. Passwords are sent only in
the local HTTP request body, never argv. Same-user process inspection remains
outside this isolation boundary; neither the proxy nor config path is exposed
as a user setting. No response/error body is logged.
"""

import asyncio
import json
import os
import secrets
import socket
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import aiohttp

from .adapters import profiles
from .async_utils import async_drain
from .const import CLI_TIMEOUT, MAX_RESPONSE_BYTES
from .exceptions import Endpoint, ErrorKind, FailurePhase, NinebotAuthError, NinebotError
from .http_policy import rate_limit_delay
from .http_policy import retry_after_seconds as retry_after_seconds
from .native_control import COMMANDS, MAX_ROUTES, ControlRoute, control_failure, control_route
from .parsing import JsonScalar
from .vehicle_cache import (
    BusinessLine,
    cache_business_lines,
    cache_io,
    read_cache,
    reconcile_cache,
    restore_cache,
)


def _response_data(status: int, raw: object) -> Any:
    """Interpret the proxy envelope without exporting raw upstream errors."""
    if not isinstance(raw, dict) or not isinstance(raw.get("ok"), bool):
        raise NinebotError(ErrorKind.PROTOCOL)
    if raw["ok"] is True:
        if status != 200 or "data" not in raw:
            raise NinebotError(ErrorKind.PROTOCOL)
        return raw["data"]
    error = raw.get("error")
    if not isinstance(error, dict):
        raise NinebotError(ErrorKind.PROTOCOL)
    # Proxy unauthorized explicitly includes missing/expired local sessions.
    # upstream_error and numeric 503 are NOT evidence of bad credentials.
    if status == 401 and error.get("code") == "unauthorized":
        raise NinebotAuthError()
    if error.get("code") in ("invalid_auth", "token_expired"):
        raise NinebotAuthError()
    if status == 400:
        raise NinebotError(ErrorKind.PROTOCOL)
    raise NinebotError(ErrorKind.SERVICE, retryable=500 <= status <= 599)


def response_data(status: int, raw: object) -> Any:
    """Keep only reviewed proxy metadata when the response is rejected."""
    try:
        return _response_data(status, raw)
    except NinebotError as err:
        err.observe_response(status, raw)
        raise


def request_endpoint(path: str) -> Endpoint:
    """Classify internal routes without exporting any part of their identifiers."""
    fixed = {
        "/auth/login": Endpoint.AUTH_LOGIN,
        "/auth/refresh": Endpoint.REFRESH,
        "/whoami": Endpoint.ACCOUNT,
        "/vehicles": Endpoint.VEHICLES,
    }
    route = path.split("?", 1)[0]
    if route in fixed:
        return fixed[route]
    parts = route.split("/")
    if len(parts) >= 4 and parts[1] == "vehicles":
        match parts[3:]:
            case ["status"]:
                return Endpoint.STATUS
            case ["battery"]:
                return Endpoint.BATTERY
            case ["travel"]:
                return Endpoint.TRAVEL
            case ["travel", _]:
                return Endpoint.DETAIL
            case ["bell"] | ["buck"] | ["engine", "start" | "stop"]:
                return Endpoint.CONTROL
    return Endpoint.UNKNOWN


class NinecliClient:
    """One serialized session, bounded requests, and a reaped child process."""

    def __init__(
        self, config_dir: Path, session: aiohttp.ClientSession, *, timeout: float = CLI_TIMEOUT
    ) -> None:
        self.config_dir = config_dir
        self._session = session
        self._timeout = timeout
        self._lock = asyncio.Lock()
        self._process: asyncio.subprocess.Process | None = None
        self._base = ""
        self._bearer = ""
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None
        self._pending = 0
        self._request_ready = False
        self.vehicle_discovery_complete = False
        self.vehicle_business_lines: dict[str, BusinessLine] = {}
        self.vehicle_business_line_values: dict[str, JsonScalar] = {}
        self.control_routing: dict[str, ControlRoute] = {}

    @staticmethod
    def _environment() -> dict[str, str]:
        """Both native modes use fixed hosts, never ambient CLI overrides."""
        env = {key: value for key, value in os.environ.items() if not key.startswith("NINEBOT_")}
        env["NO_PROXY"] = "127.0.0.1,localhost"
        return env

    async def _start(self) -> None:
        if self._closed:
            raise NinebotError(ErrorKind.CLOSED)
        if self._process is not None and self._process.returncode is None:
            return
        await self._stop()
        if self._closed:
            raise NinebotError(ErrorKind.CLOSED)
        self._bearer = secrets.token_urlsafe(32)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self._base = f"http://127.0.0.1:{port}"
        # Ignore ambient CLI overrides; production hosts are fixed by ninecli.
        env = self._environment()
        env["NINEBOT_SERVE_TOKEN"] = self._bearer
        env["NINEBOT_SERVE_BIND"] = f"127.0.0.1:{port}"
        phase = FailurePhase.BACKEND_START
        endpoint = Endpoint.UNKNOWN
        status = None
        try:
            self._process = process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "ninecli",
                "--config",
                str(self.config_dir),
                "serve",
                "--bind",
                f"127.0.0.1:{port}",
                "--quiet",
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=env,
            )
            if self._closed:
                raise NinebotError(ErrorKind.CLOSED)
            async with asyncio.timeout(self._timeout):
                while True:
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    if process.returncode is not None:
                        raise NinebotError(ErrorKind.PLATFORM)
                    try:
                        phase = FailurePhase.LOOPBACK_AUTH
                        endpoint = Endpoint.VEHICLES
                        status = None
                        # Check auth is actually enabled before sending credentials.
                        async with self._session.get(
                            f"{self._base}/vehicles",
                            proxy=None,
                            timeout=aiohttp.ClientTimeout(total=1),
                        ) as response:
                            await response.content.read(MAX_RESPONSE_BYTES + 1)
                            status = response.status
                            if status != 401:
                                raise NinebotError(ErrorKind.PROTOCOL)
                        if self._closed:
                            raise NinebotError(ErrorKind.CLOSED)
                        endpoint = Endpoint.AUTH_PROBE
                        status = None
                        # Authenticated nonexistent route must NOT return 401.
                        async with self._session.get(
                            f"{self._base}/__ninebot_auth_probe__",
                            proxy=None,
                            headers={"Authorization": f"Bearer {self._bearer}"},
                            timeout=aiohttp.ClientTimeout(total=1),
                        ) as response:
                            await response.content.read(MAX_RESPONSE_BYTES + 1)
                            status = response.status
                            if status != 404:
                                raise NinebotError(ErrorKind.PROTOCOL)
                        if self._closed:
                            raise NinebotError(ErrorKind.CLOSED)
                        if process.returncode is not None:
                            raise NinebotError(ErrorKind.PLATFORM)
                        return
                    except aiohttp.ClientConnectionError:
                        await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            await self._stop()
            raise
        except (OSError, TimeoutError):
            await self._stop()
            failure = NinebotError(ErrorKind.PLATFORM)
            failure.at_phase(phase)
            failure.at_endpoint(endpoint)
            failure.observe_response(status)
            raise failure from None
        except NinebotError as err:
            err.at_phase(phase)
            err.at_endpoint(endpoint)
            err.observe_response(status)
            await self._stop()
            raise

    async def _stop(self) -> None:
        process, self._process = self._process, None
        if process is None:
            return
        task = asyncio.create_task(self._reap(process))
        await async_drain(task)

    @staticmethod
    async def _reap(process: asyncio.subprocess.Process) -> None:
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 2)
            except TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
        await process.wait()

    async def async_close(self) -> None:
        """Interrupt the child, then drain its operation before releasing resources."""
        self._closed = True
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._finish_close())
        try:
            await async_drain(self._close_task)
        finally:
            self._bearer = ""
            self.control_routing.clear()
            self.vehicle_business_lines.clear()
            self.vehicle_business_line_values.clear()

    async def _finish_close(self) -> None:
        try:
            # Interrupt an active HTTP request before waiting for its operation.
            await self._stop()
        finally:
            async with self._lock:
                # A subprocess creation may have resolved after the first stop.
                await self._stop()

    @asynccontextmanager
    async def _operation(self) -> AsyncIterator[None]:
        """One queue/lock/lifecycle for REST requests and native cache refresh."""
        if self._closed:
            raise NinebotError(ErrorKind.CLOSED)
        if self._pending >= 8:
            raise NinebotError(ErrorKind.BUSY)
        self._pending += 1
        acquired = False
        try:
            try:
                await asyncio.wait_for(self._lock.acquire(), self._timeout)
            except TimeoutError:
                raise NinebotError(ErrorKind.BUSY) from None
            acquired = True
            if self._closed:
                raise NinebotError(ErrorKind.CLOSED)
            yield
        except asyncio.CancelledError:
            if acquired:
                await self._stop()
            raise
        finally:
            self._pending -= 1
            if acquired:
                self._lock.release()

    async def _request_locked(
        self, method: str, path: str, body: dict[str, str] | None = None
    ) -> Any:
        """Caller owns the session operation; raw errors never leave this layer."""
        status = None
        try:
            self._request_ready = False
            await self._start()
            self._request_ready = True
            async with asyncio.timeout(self._timeout):
                async with self._session.request(
                    method,
                    f"{self._base}{path}",
                    json=body,
                    proxy=None,
                    headers={"Authorization": f"Bearer {self._bearer}"},
                    timeout=aiohttp.ClientTimeout(total=self._timeout),
                    allow_redirects=False,
                ) as response:
                    status = response.status
                    data = bytearray()
                    async for chunk in response.content.iter_chunked(16384):
                        data.extend(chunk)
                        if len(data) > MAX_RESPONSE_BYTES:
                            raise NinebotError(ErrorKind.PROTOCOL)
                    try:
                        raw = await asyncio.to_thread(json.loads, data)
                    except (ValueError, UnicodeError):
                        raise NinebotError(ErrorKind.PROTOCOL) from None
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    try:
                        return response_data(response.status, raw)
                    except NinebotError as err:
                        if response.status == 429 and err.kind is ErrorKind.SERVICE:
                            err.retry_after = rate_limit_delay(
                                response.headers.get("Retry-After"), datetime.now(UTC)
                            )
                            err.retryable = False
                        raise
        except (aiohttp.ClientError, TimeoutError) as err:
            await self._stop()
            failure = NinebotError(ErrorKind.CONNECTION, retryable=True)
            if isinstance(err, aiohttp.ClientConnectorError):
                failure.at_phase(FailurePhase.LOOPBACK_CONNECT)
            failure.at_endpoint(request_endpoint(path))
            failure.observe_response(status)
            raise failure from None
        except NinebotError as err:
            err.at_endpoint(request_endpoint(path))
            if err.context.proxy_http_status is None:
                err.observe_response(status)
            if err.kind == ErrorKind.PROTOCOL:
                await self._stop()
            raise

    async def _request(
        self,
        method: str,
        path: str,
        body: dict[str, str] | None = None,
        *,
        retry: bool = True,
        control: tuple[str, str] | None = None,
    ) -> Any:
        async with self._operation():
            loop = asyncio.get_running_loop()
            deadline = loop.time() + self._timeout
            try:
                async with asyncio.timeout(self._timeout):
                    if control is not None:
                        self._request_ready = False
                        sn, action = control
                        route = await cache_io(control_route, self.config_dir, sn, action)
                        if self._closed:
                            raise NinebotError(ErrorKind.CLOSED)
                        self.control_routing.pop(sn, None)
                        self.control_routing[sn] = route
                        while len(self.control_routing) > MAX_ROUTES:
                            self.control_routing.pop(next(iter(self.control_routing)))
                        if route.native:
                            return await self._native_control_locked(sn, action)
                    for attempt in range(2):
                        try:
                            return await self._request_locked(method, path, body)
                        except NinebotError as err:
                            if (
                                method != "GET"
                                or not retry
                                or attempt
                                or not err.retryable
                                or deadline - loop.time() < 0.1
                            ):
                                raise
                            await asyncio.sleep(0.1)
            except TimeoutError:
                kind = ErrorKind.CONNECTION if self._request_ready else ErrorKind.PLATFORM
                await self._stop()
                failure = NinebotError(kind)
                failure.at_endpoint(request_endpoint(path))
                if not self._request_ready:
                    failure.at_phase(FailurePhase.BACKEND_START)
                raise failure from None
            except NinebotError as err:
                err.at_endpoint(request_endpoint(path))
                raise
            raise AssertionError("unreachable request retry")

    async def _native_control_locked(self, sn: str, action: str) -> None:
        """REST 0.1.7 uses ebike for all controls; CLI honors cached motor routing.

        The existing operation lock owns token writes and child reaping. This
        is chosen before dispatch, never a retry after a failed REST command.
        """
        await self._stop()
        self._request_ready = False
        try:
            self._process = process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "ninecli",
                "--config",
                str(self.config_dir),
                "--json",
                "--yes",
                COMMANDS[action],
                "--",
                sn,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._environment(),
            )
            self._request_ready = True
            if self._closed:
                raise NinebotError(ErrorKind.CLOSED)
            assert process.stdout is not None and process.stderr is not None
            _, diagnostic = await self._read_cli_output(process.stdout, process.stderr)
            code = await process.wait()
            if self._closed:
                raise NinebotError(ErrorKind.CLOSED)
            if code != 0:
                raise control_failure(diagnostic)
        except OSError:
            failure = NinebotError(ErrorKind.PLATFORM)
            failure.at_phase(FailurePhase.NATIVE_CONTROL)
            raise failure from None
        finally:
            await self._stop()

    async def async_login(self, account: str, password: str) -> None:
        await self._request("POST", "/auth/login", {"account": account, "password": password})

    async def async_get_account(self) -> Any:
        """Explicit login or one missing-title enrichment at setup; never polling."""
        return await self._request("GET", "/whoami")

    async def async_send_login_code(self, account: str) -> None:
        await self._request("POST", "/auth/login-code", {"account": account})

    async def async_consume_login_code(self, account: str, code: str) -> None:
        await self._request("POST", "/auth/login-code/consume", {"account": account, "code": code})

    async def async_list_vehicles(self) -> Any:
        """Discover vehicles and let native ninecli prepare its routing cache.

        In 0.1.7 REST /vehicles does not write vehicles.json, but battery
        routing requires it. CLI vehicles writes the verified business lines;
        inferring those lines from the merged REST response would be unsafe.
        Stop serve before native token/cache updates, then restart lazily with
        the new files. This operation contains no credentials in argv.
        """
        async with self._operation():
            await self._stop()
            previous_cache = await cache_io(read_cache, self.config_dir)
            accepted = False
            self.vehicle_discovery_complete = False
            try:
                async with asyncio.timeout(self._timeout):
                    self._process = await asyncio.create_subprocess_exec(
                        sys.executable,
                        "-m",
                        "ninecli",
                        "--config",
                        str(self.config_dir),
                        "--json",
                        "vehicles",
                        stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        env=self._environment(),
                    )
                    process = self._process
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    assert process.stdout is not None and process.stderr is not None
                    data, diagnostic = await self._read_cli_output(process.stdout, process.stderr)
                    code = await process.wait()
                    await self._stop()
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    if code != 0:
                        # The CLI has no reviewed structured error contract.
                        # Use REST's explicit authentication evidence instead
                        # of matching secrets-bearing stderr or exit strings.
                        await self._request_locked("GET", "/whoami")
                        raise NinebotError(ErrorKind.SERVICE)
                    try:
                        raw = await asyncio.to_thread(json.loads, data)
                    except (ValueError, UnicodeError):
                        raise NinebotError(ErrorKind.PROTOCOL) from None
                    if not isinstance(raw, list):
                        raise NinebotError(ErrorKind.PROTOCOL)
                    # The same identity contract used by the coordinator must
                    # pass before accepting the native routing-cache update.
                    found = profiles(raw)
                    # Native 0.1.7 returns exit 0 even if one or both business
                    # lists failed. Diagnostic output is opaque, not auth proof.
                    complete = await cache_io(
                        reconcile_cache,
                        self.config_dir,
                        previous_cache,
                        frozenset(profile.sn for profile in found),
                        not diagnostic.strip(),
                    )
                    if not complete and not raw:
                        raise NinebotError(ErrorKind.SERVICE)
                    business_lines = await cache_io(cache_business_lines, self.config_dir)
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    self.vehicle_discovery_complete = complete
                    self.vehicle_business_lines = {
                        sn: reading.line for sn, reading in business_lines.items()
                    }
                    self.vehicle_business_line_values = {
                        sn: reading.raw for sn, reading in business_lines.items()
                    }
                    accepted = True
                    return raw
            except (TimeoutError, OSError) as transport_error:
                failure = NinebotError(
                    ErrorKind.CONNECTION
                    if isinstance(transport_error, TimeoutError)
                    else ErrorKind.PLATFORM
                )
                failure.at_endpoint(Endpoint.VEHICLES)
                raise failure from None
            except NinebotError as err:
                err.at_endpoint(Endpoint.VEHICLES)
                raise
            finally:
                try:
                    await self._stop()
                finally:
                    if not accepted:
                        await cache_io(restore_cache, self.config_dir, previous_cache)

    @staticmethod
    async def _read_cli_output(
        stdout: asyncio.StreamReader, stderr: asyncio.StreamReader
    ) -> tuple[bytes, bytes]:
        """Drain both pipes concurrently, bounded and never logged."""

        async def read(stream: asyncio.StreamReader) -> bytes:
            data = bytearray()
            while chunk := await stream.read(16384):
                data.extend(chunk)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise NinebotError(ErrorKind.PROTOCOL)
            return bytes(data)

        tasks = [asyncio.create_task(read(stream)) for stream in (stdout, stderr)]
        try:
            data, diagnostic = await asyncio.gather(*tasks)
            return data, diagnostic
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def async_get_status(self, sn: str) -> Any:
        return await self._request("GET", f"/vehicles/{quote(sn, safe='')}/status")

    async def async_get_status_once(self, sn: str) -> Any:
        """The bounded control-confirmation budget owns retries on this path."""
        return await self._request("GET", f"/vehicles/{quote(sn, safe='')}/status", retry=False)

    async def async_get_battery(self, sn: str) -> Any:
        return await self._request("GET", f"/vehicles/{quote(sn, safe='')}/battery")

    async def async_get_travel_page(
        self,
        sn: str,
        month: str,
        page: int,
        *,
        expected_uid: str,
        business_line: Literal["ebike", "motor"] = "ebike",
    ) -> Any:
        """Native read-only history shares the sole ninecli session lock/writer."""
        from .native_history import (
            UnsupportedHistoryRegion,
            read_session,
            request_page,
            validate_page,
        )

        validate_page(sn, month, page)
        async with self._operation():
            if (
                business_line == "motor"
                and self.vehicle_business_lines.get(sn) is not BusinessLine.MOTOR
            ):
                raise NinebotError(ErrorKind.BUSY, retryable=True)
            try:
                async with asyncio.timeout(self._timeout):
                    for attempt in range(2):
                        try:
                            lease = await asyncio.to_thread(
                                read_session, self.config_dir, expected_uid
                            )
                        except UnsupportedHistoryRegion:
                            # Serve remains available before the first native request.
                            if business_line == "motor" and attempt == 0:
                                return None
                            raise
                        try:
                            result = await request_page(
                                self._session,
                                lease,
                                sn,
                                month,
                                page,
                                self._timeout,
                                business_line=business_line,
                            )
                        except NinebotAuthError:
                            # Only HTTP401 requests a refresh, through the Go owner.
                            # A changed/foreign file must not trigger token writes.
                            current = await asyncio.to_thread(
                                read_session, self.config_dir, expected_uid
                            )
                            if current.fingerprint != lease.fingerprint:
                                raise NinebotError(ErrorKind.BUSY, retryable=True) from None
                            if attempt:
                                raise
                            await self._request_locked("POST", "/auth/refresh")
                            continue
                        current = await asyncio.to_thread(
                            read_session, self.config_dir, expected_uid
                        )
                        if self._closed:
                            raise NinebotError(ErrorKind.CLOSED)
                        if current.fingerprint != lease.fingerprint:
                            raise NinebotError(ErrorKind.BUSY, retryable=True)
                        return result
            except TimeoutError:
                raise NinebotError(ErrorKind.CONNECTION, retryable=True) from None
        raise NinebotAuthError()

    async def async_get_travel(self, sn: str, month: str) -> Any:
        return await self._request(
            "GET", f"/vehicles/{quote(sn, safe='')}/travel?month={quote(month, safe='')}"
        )

    async def _native_trip_detail(self, sn: str, detail_id: str, month: str) -> Any:
        """Use the CLI detail route when the pinned REST projection is unbound."""
        async with self._operation():
            await self._stop()
            try:
                async with asyncio.timeout(self._timeout):
                    self._process = process = await asyncio.create_subprocess_exec(
                        sys.executable,
                        "-m",
                        "ninecli",
                        "--config",
                        str(self.config_dir),
                        "--json",
                        "travel",
                        sn,
                        "--month",
                        month,
                        "--detail",
                        detail_id,
                        stdin=asyncio.subprocess.DEVNULL,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        env=self._environment(),
                    )
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    assert process.stdout is not None and process.stderr is not None
                    data, _ = await self._read_cli_output(process.stdout, process.stderr)
                    code = await process.wait()
                    await self._stop()
                    if self._closed:
                        raise NinebotError(ErrorKind.CLOSED)
                    if code != 0:
                        await self._request_locked("GET", "/whoami")
                        raise NinebotError(ErrorKind.SERVICE)
                    try:
                        raw = await asyncio.to_thread(json.loads, data)
                    except (ValueError, UnicodeError):
                        raise NinebotError(ErrorKind.PROTOCOL) from None
                    if not isinstance(raw, dict):
                        raise NinebotError(ErrorKind.PROTOCOL)
                    return raw
            except asyncio.CancelledError:
                await self._stop()
                raise
            except TimeoutError:
                await self._stop()
                failure = NinebotError(ErrorKind.CONNECTION, retryable=True)
                failure.at_endpoint(Endpoint.DETAIL)
                raise failure from None
            except OSError:
                await self._stop()
                failure = NinebotError(ErrorKind.PLATFORM)
                failure.at_endpoint(Endpoint.DETAIL)
                raise failure from None
            except NinebotError as err:
                err.at_endpoint(Endpoint.DETAIL)
                raise
            finally:
                await self._stop()

    async def async_get_trip_detail(self, sn: str, detail_id: str, month: str) -> Any:
        payload = await self._request(
            "GET", f"/vehicles/{quote(sn, safe='')}/travel/{quote(detail_id, safe='')}"
        )
        if isinstance(payload, dict) and any(
            payload.get(field) is not None
            for field in ("start_time", "end_time", "duration", "mileages")
        ):
            return payload
        return await self._native_trip_detail(sn, detail_id, month)

    async def async_control(self, sn: str, action: str) -> None:
        """One attempt only. A timeout leaves the physical outcome unknown."""
        if action not in {"engine/start", "engine/stop", "bell", "buck"}:
            raise ValueError("Unsupported action")
        await self._request(
            "POST", f"/vehicles/{quote(sn, safe='')}/{action}", control=(sn, action)
        )
