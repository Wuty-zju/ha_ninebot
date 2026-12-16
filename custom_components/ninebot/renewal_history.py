"""Bounded, account-local renewal metadata. Never accept a credential or exception."""

from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store

from .const import DOMAIN

_SOURCES = ("automatic", "manual")


class RenewalResult(StrEnum):
    SUCCESS = "success"
    TEMPORARY = "temporary_failure"
    LIMITED = "rate_limited"
    REAUTH = "reauth_required"
    FAILED = "failed"


def _time(value: object) -> float | None:
    if isinstance(value, (int, float)) and 1_000_000_000 <= value < 10_000_000_000:
        return float(value)
    return None


def _iso(value: float | None) -> str | None:
    if (stamp := _time(value)) is None:
        return None
    return datetime.fromtimestamp(stamp, UTC).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True)
class _Attempt:
    attempted_at: float
    result: RenewalResult
    last_success_at: float | None
    previous_expires_at: float | None
    renewed_expires_at: float | None

    def snapshot(self) -> dict[str, str | None]:
        return {
            "attempted_at": _iso(self.attempted_at),
            "result": self.result.value,
            "last_success_at": _iso(self.last_success_at),
            "previous_expires_at": _iso(self.previous_expires_at),
            "renewed_expires_at": _iso(self.renewed_expires_at),
        }


def renewal_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store[dict[str, Any]](
        hass, 1, f"{DOMAIN}.{entry_id}.renewals", private=True, atomic_writes=True
    )


class RenewalHistory:
    """The client lock serializes completed attempts, including the atomic save."""

    def __init__(self, store: Store[dict[str, Any]] | None = None) -> None:
        self._store = store
        self._attempts: dict[str, _Attempt] = {}
        self._storage_ok = True

    @classmethod
    async def async_load(cls, hass: HomeAssistant, entry_id: str) -> "RenewalHistory":
        store = renewal_store(hass, entry_id)
        history = cls(store)
        try:
            data = await store.async_load()
        except (HomeAssistantError, OSError, ValueError, TypeError):
            history._storage_ok = False
            return history
        for source in _SOURCES:
            row = data.get(source) if isinstance(data, dict) else None
            if not isinstance(row, dict) or (at := _time(row.get("attempted_at"))) is None:
                continue
            raw_result = row.get("result")
            if not isinstance(raw_result, str):
                continue
            try:
                result = RenewalResult(raw_result)
            except ValueError:
                continue
            history._attempts[source] = _Attempt(
                at,
                result,
                _time(row.get("last_success_at")),
                _time(row.get("previous_expires_at")),
                _time(row.get("renewed_expires_at")),
            )
        return history

    async def async_record(
        self,
        *,
        manual: bool,
        at: float,
        result: RenewalResult,
        previous: float | None,
        renewed: float | None = None,
    ) -> None:
        source = "manual" if manual else "automatic"
        prior = self._attempts.get(source)
        success = (
            at if result is RenewalResult.SUCCESS else prior.last_success_at if prior else None
        )
        self._attempts[source] = _Attempt(at, result, success, previous, renewed)
        if self._store is not None:
            try:
                await self._store.async_save({k: asdict(v) for k, v in self._attempts.items()})
            except (HomeAssistantError, OSError, ValueError, TypeError):
                # Losing diagnostic persistence must never retry a consumed refresh token.
                self._storage_ok = False
            else:
                self._storage_ok = True

    def snapshot(
        self,
        *,
        expires: float | None = None,
        eligible: float | None = None,
        schedule: str = "unavailable",
    ) -> dict[str, Any]:
        """Include live deadlines only when the current session has supplied them."""
        return {
            "current_expires_at": _iso(expires),
            "next_eligible_at": _iso(eligible),
            "schedule": schedule,
            "storage_ok": self._storage_ok,
            **{k: self._attempts[k].snapshot() if k in self._attempts else None for k in _SOURCES},
        }
