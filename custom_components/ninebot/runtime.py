"""Typed per-entry runtime, separate from durable configuration."""

from asyncio import Lock
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .client import NinecliClient
from .coordinator import NinebotCoordinator
from .event_store import RideEventPipeline
from .identity import IdentityStore
from .renewal_history import RenewalHistory
from .session import SessionManager
from .storage import ModelStorage
from .vehicle_events import ChargeSession, StatusEventCursor

if TYPE_CHECKING:
    from .assistant_access import AssistantAccess
    from .assistant_task_store import ApprovalStore


@dataclass
class RuntimeData:
    client: NinecliClient
    coordinator: NinebotCoordinator
    session: SessionManager
    models: ModelStorage
    identity_conflicts: set[str] = field(default_factory=set)
    obsolete_entities_removed: int = 0
    standard_entities_enabled: int = 0
    configured_controls_enabled: int = 0
    events: RideEventPipeline | None = None
    charge_sessions: dict[str, ChargeSession] = field(default_factory=dict)
    charge_cursors: dict[str, StatusEventCursor] = field(default_factory=dict)
    track_review_lock: Lock = field(default_factory=Lock)
    statistics_import_lock: Lock = field(default_factory=Lock)
    statistics_import_pending: int = 0
    identities: IdentityStore | None = None
    options_update_lock: Lock = field(default_factory=Lock)
    assistant_tasks: "ApprovalStore | None" = None
    assistant_task_blocks: int = 0
    assistant_task_stop: Callable[[], None] | None = None
    assistant_policy_options: "AssistantAccess | None" = None
    assistant_policy_revision: int = 0
    assistant_options_source: Mapping[str, Any] | None = None
    applied_options: dict[str, Any] | None = None
    applied_data: dict[str, Any] | None = None
    # Old HA registries can lack timestamps. Keep each observed binding until entry unload.
    legacy_tracker_windows: dict[str, tuple[tuple[str, str, str, int, int], datetime]] = field(
        default_factory=dict
    )


type NinebotConfigEntry = ConfigEntry[RuntimeData]


async def async_renewal_snapshot(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Use the live schedule, or only the two persisted outcomes during setup failure."""
    runtime = getattr(entry, "runtime_data", None)
    if isinstance(runtime, RuntimeData) and isinstance(runtime.client, NinecliClient):
        snapshot = runtime.client.renewal_diagnostics()
        if isinstance(snapshot, dict):
            return snapshot
    return (await RenewalHistory.async_load(hass, entry.entry_id)).snapshot()
