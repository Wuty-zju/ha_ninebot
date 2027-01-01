"""Backend contract independent of HA representations and protocol encryption."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Protocol

from .capabilities import CONTROL_ACTIONS
from .client import NinecliClient
from .exceptions import ErrorKind, NinebotAuthError, NinebotError
from .native_history import (
    MOTOR_DETAIL_CONTRACT,
    MOTOR_MONTH_CONTRACT,
    PAGE_CONTRACTS,
    page_contract,
)
from .raw import Endpoint, version_metadata
from .vehicle_cache import BusinessLine, observed_business_line


@dataclass(frozen=True)
class BackendResult:
    payload: Any
    endpoint: Endpoint
    received_at: datetime
    query_month: str | None = None
    backend_version: str | None = None
    endpoint_version: str | None = None
    vehicles_complete: bool = True
    started_at: datetime | None = None
    request_revision: int = 0
    provider: str = "ninecli"
    page: int | None = None
    started_monotonic: float | None = None
    received_monotonic: float | None = None
    queued_seconds: float | None = None


class NinebotBackend(Protocol):
    """Transport support is not proof of vehicle ownership or permissions."""

    endpoints: frozenset[Endpoint]
    control_actions: frozenset[str]

    async def async_vehicles(self) -> BackendResult: ...
    async def async_status(self, vehicle: str) -> BackendResult: ...
    async def async_status_once(self, vehicle: str) -> BackendResult: ...
    async def async_battery(self, vehicle: str) -> BackendResult: ...
    async def async_travel_month(self, vehicle: str, month: str) -> BackendResult: ...
    async def async_travel_page(
        self, vehicle: str, month: str, page: int, *, provider: str | None = None
    ) -> BackendResult: ...
    async def async_trip_detail(
        self, vehicle: str, detail_id: str, month: str, *, retry: bool = True
    ) -> BackendResult: ...
    async def async_control(self, vehicle: str, action: str) -> None: ...
    async def async_close(self) -> None: ...


class NinecliBackend:
    """Thin adapter; the existing client/session transaction owns authentication."""

    endpoints = frozenset(Endpoint)
    control_actions = CONTROL_ACTIONS

    def __init__(self, client: NinecliClient, *, expected_uid: str | None = None) -> None:
        self.client = client
        self._expected_uid = expected_uid
        self._metadata_loaded = False
        self._backend_version: str | None = None
        self._metadata_lock = asyncio.Lock()

    async def _version(self) -> str | None:
        async with self._metadata_lock:
            if not self._metadata_loaded:
                try:
                    self._backend_version = version_metadata(
                        await asyncio.to_thread(version, "ninecli")
                    )
                except PackageNotFoundError:
                    self._backend_version = None
                self._metadata_loaded = True
        return self._backend_version

    async def async_vehicles(self) -> BackendResult:
        payload = await self.client.async_list_vehicles()
        complete = self.client.vehicle_discovery_complete is True
        return BackendResult(
            payload,
            Endpoint.VEHICLES,
            datetime.now(UTC),
            backend_version=await self._version(),
            vehicles_complete=complete,
        )

    async def async_status(self, vehicle: str) -> BackendResult:
        payload = await self.client.async_get_status(vehicle)
        return BackendResult(
            payload, Endpoint.STATUS, datetime.now(UTC), backend_version=await self._version()
        )

    async def async_status_once(self, vehicle: str) -> BackendResult:
        payload = await self.client.async_get_status_once(vehicle)
        return BackendResult(
            payload, Endpoint.STATUS, datetime.now(UTC), backend_version=await self._version()
        )

    async def async_battery(self, vehicle: str) -> BackendResult:
        payload = await self.client.async_get_battery(vehicle)
        return BackendResult(
            payload, Endpoint.BATTERY, datetime.now(UTC), backend_version=await self._version()
        )

    async def async_travel_month(self, vehicle: str, month: str) -> BackendResult:
        backend_version = await self._version()
        if (
            backend_version == "0.1.7"
            and page_contract(self.client, vehicle) == MOTOR_MONTH_CONTRACT
        ):
            result = await self._async_native_page(vehicle, month, 1, MOTOR_MONTH_CONTRACT)
            if result is not None:
                return result
        payload = await self.client.async_get_travel(vehicle, month)
        return BackendResult(
            payload,
            Endpoint.TRAVEL,
            datetime.now(UTC),
            month,
            backend_version=backend_version,
        )

    async def async_travel_page(
        self, vehicle: str, month: str, page: int, *, provider: str | None = None
    ) -> BackendResult:
        if await self._version() != "0.1.7":
            raise NinebotError(ErrorKind.PLATFORM)
        result = await self._async_native_page(
            vehicle, month, page, provider or page_contract(self.client, vehicle)
        )
        if result is None:
            raise NinebotError(ErrorKind.PROTOCOL)
        return result

    async def _async_native_page(
        self, vehicle: str, month: str, page: int, provider: str
    ) -> BackendResult | None:
        if not self._expected_uid:
            raise NinebotAuthError()
        if provider not in PAGE_CONTRACTS:
            raise NinebotError(ErrorKind.PROTOCOL)
        payload = await self.client.async_get_travel_page(
            vehicle,
            month,
            page,
            expected_uid=self._expected_uid,
            business_line="motor" if provider == MOTOR_MONTH_CONTRACT else "ebike",
        )
        if payload is None:
            return None  # Unsupported native region, before the request was sent.
        return BackendResult(
            payload,
            Endpoint.TRAVEL,
            datetime.now(UTC),
            month,
            backend_version="0.1.7",
            endpoint_version=provider,
            provider="native_history",
            page=page,
        )

    async def async_trip_detail(
        self, vehicle: str, detail_id: str, month: str, *, retry: bool = True
    ) -> BackendResult:
        backend_version = await self._version()
        # The pinned serve handler uses the ebike business type for motor details.
        if (
            backend_version == "0.1.7"
            and observed_business_line(self.client, vehicle) is BusinessLine.MOTOR
        ):
            if not self._expected_uid:
                raise NinebotAuthError()
            payload = await self.client.async_get_motor_trip_detail(
                vehicle, detail_id, expected_uid=self._expected_uid
            )
            if payload is not None:
                return BackendResult(
                    payload,
                    Endpoint.TRIP_DETAIL,
                    datetime.now(UTC),
                    month,
                    backend_version=backend_version,
                    endpoint_version=MOTOR_DETAIL_CONTRACT,
                    provider="native_history",
                )
        if retry:
            payload = await self.client.async_get_trip_detail(vehicle, detail_id)
        else:
            payload = await self.client.async_get_trip_detail(vehicle, detail_id, retry=False)
        return BackendResult(
            payload, Endpoint.TRIP_DETAIL, datetime.now(UTC), month, backend_version=backend_version
        )

    async def async_control(self, vehicle: str, action: str) -> None:
        await self.client.async_control(vehicle, action)

    async def async_close(self) -> None:
        await self.client.async_close()
