"""Authorized bounded local invalidations, without GPS or cloud queries."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from time import monotonic
from typing import Any, cast

from homeassistant.auth import EVENT_USER_REMOVED, EVENT_USER_UPDATED
from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.components.recorder import get_instance
from homeassistant.core import Context, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util

from .assistant import POLICY_CHANGED
from .assistant_catalog import ride_selections
from .assistant_views import archive_vehicle_label
from .compat import validation as vol
from .const import DOMAIN
from .coordinator import NinebotCoordinator
from .identity import legacy_uids, scoped_uid
from .parsing import number
from .portable_rides import PortableTrackTooLarge, async_portable_geometry
from .recorder_positions import GAP_SECONDS, MAX_WINDOW, PositionWindowFull, read_positions
from .ride_archive import ArchiveError
from .ride_comparison import (
    async_archive_ride_row,
    async_open_ride_view,
    async_ride_selection,
    async_validate_ride_view,
)
from .ride_departure import (
    ROUTE_MODES,
    MissingDistance,
    RouteOption,
    async_route_distance,
    async_route_options,
    route_assignment,
)
from .ride_receipt import async_open_ride_receipt
from .ride_selection import RideSource, async_read_selection
from .services import (
    assert_query_scope,
    async_check_history_access,
    bounded_integer,
    check_user_history_access,
    query_month,
    resolve_vehicle,
    ride_identifier,
    trip_range_km,
    trip_range_readings,
    trip_range_report,
)

KEY = "ninebot_history_feeds"
MAX_CONNECTION = 8
MAX_TOTAL = 64
DEBOUNCE = 0.25
RETRY_DELAYS = (1, 5)
ACCESS_INTERVAL = 10
MAX_DISCOVERED = 100
DEVICE_IDS = vol.All([vol.All(str, vol.Length(min=1, max=128))], vol.Length(min=1, max=5))


@dataclass(frozen=True)
class TrackerBinding:
    entity_id: str
    registry_id: str
    unique_id: str
    since: datetime


def tracker_binding(
    hass: HomeAssistant, device: str, entry_id: str, sn: str
) -> TrackerBinding | None:
    """Identify this vehicle's current tracker independently of its reusable entity name."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None:
        return None
    rows = [
        row
        for row in er.async_entries_for_device(er.async_get(hass), device)
        if row.domain == "device_tracker"
        and row.platform == DOMAIN
        and row.config_entry_id == entry_id
        and row.disabled_by is None
    ]
    allowed = (*legacy_uids(sn, "location"), scoped_uid(entry, sn, "location"))
    windows = entry.runtime_data.legacy_tracker_windows
    if len(rows) != 1 or (row := rows[0]).unique_id not in allowed:
        windows.pop(sn, None)
        return None
    since = max(row.created_at, row.modified_at)
    if since.year < 2000:
        co = entry.runtime_data.coordinator
        signature = (row.entity_id, row.id, row.unique_id, co._generation, co._ownership.get(sn, 0))
        previous = windows.get(sn)
        if previous is None or previous[0] != signature:
            previous = windows[sn] = (signature, dt_util.utcnow())
        since = previous[1]
    else:
        windows.pop(sn, None)
    return TrackerBinding(row.entity_id, row.id, row.unique_id, since)


@dataclass(frozen=True)
class Scope:
    device: str
    entry: str
    sn: str
    coordinator: NinebotCoordinator
    generation: int
    ownership: int
    tracker: TrackerBinding | None = None

    def vehicle_current(self) -> bool:
        co = self.coordinator
        return (
            co._generation == self.generation
            and co._ownership.get(self.sn, 0) == self.ownership
            and co.local_vehicle_available(self.sn)
        )

    def archive_current(self) -> bool:
        return self.vehicle_current() and self.coordinator.statistics.archive_ready


def _capture(hass: HomeAssistant, device: str) -> Scope:
    entry, sn = resolve_vehicle(hass, device, require_live=False)
    co = entry.runtime_data.coordinator
    return Scope(device, entry.entry_id, sn, co, co._generation, co._ownership.get(sn, 0))


def history_call(hass: HomeAssistant, context: Context, device: str) -> ServiceCall:
    return ServiceCall(hass, DOMAIN, "get_recorded_trips", {"device_id": device}, context=context)


class HistoryFeed:
    """One bounded connection-owned subscription and at most one version read."""

    def __init__(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        message: dict[str, Any],
    ) -> None:
        self.hass = hass
        self.connection = connection
        self.identity: int = message["id"]
        self.context: Context = connection.context(message)
        self.include_track: bool = message.get("include_track", False)
        self.view: str | None = message.get("view")
        self.selection_ref: str | None = message.get("selection_ref")
        self.scopes: list[Scope] = []
        self.view_entries: frozenset[str] = frozenset()
        self.listeners: list[Callable[[], None]] = []
        self.timer: asyncio.TimerHandle | None = None
        self.task: asyncio.Task[Any] | None = None
        self.closed = False
        self.ready = False
        self.dirty = False
        self.errors = 0
        self.access_timer: asyncio.TimerHandle | None = None
        self.access_task: asyncio.Task[Any] | None = None
        self.access_dirty = False

    @callback
    def cancel(self) -> None:
        """Core iterates subscriptions.values() on close: never mutate that dict here."""
        if self.closed:
            return
        self.closed = True
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
        self.task = None
        if self.access_timer:
            self.access_timer.cancel()
            self.access_timer = None
        if self.access_task and self.access_task is not asyncio.current_task():
            self.access_task.cancel()
        self.access_task = None
        for remove in self.listeners:
            remove()
        self.listeners.clear()
        self.scopes.clear()
        feeds(self.hass).discard(self)

    @callback
    def check_scope(self, scope: Scope) -> None:
        co = scope.coordinator
        if (
            co._generation != scope.generation
            or co._ownership.get(scope.sn, 0) != scope.ownership
            or not co.local_vehicle_available(scope.sn)
        ):
            self.hass.loop.call_soon(self.finish, "unavailable")

    def finish(self, reason: str) -> None:
        if not self.closed:
            if self.ready:
                self.connection.send_event(
                    self.identity,
                    {"valid": False}
                    if self.selection_ref
                    else {"schema_version": 1, "type": "closed", "reason": reason},
                )
            else:
                self.connection.send_error(
                    self.identity, "unavailable", "Local history is unavailable"
                )
                self.connection.subscriptions.pop(self.identity, None)
            self.cancel()

    @callback
    def changed(self) -> None:
        if self.closed:
            return
        if not self.ready or self.task:
            self.dirty = True
        elif self.timer is None:
            self.timer = self.hass.loop.call_later(DEBOUNCE, self.launch)

    @callback
    def launch(self) -> None:
        self.timer = None
        if not self.closed:
            self.task = self.hass.async_create_task(self.send())

    async def versions(self) -> list[dict[str, str]]:
        result = []
        for scope in tuple(self.scopes):
            if self.closed:
                raise asyncio.CancelledError
            co = scope.coordinator
            await self.check_access(scope)
            version = await co.statistics.archive.async_catalog_version(scope.sn)
            await self.check_access(scope)
            result.append({"device_id": scope.device, "selection_version": version})
        await self.check_link()
        if self.closed:
            raise asyncio.CancelledError
        return result

    def includes_entry(self, entry_id: str) -> bool:
        return entry_id in self.view_entries or any(
            scope.entry == entry_id for scope in self.scopes
        )

    async def check_link(self) -> None:
        if self.selection_ref is not None:
            await async_ride_selection(self.hass, self.context, self.selection_ref)
        elif self.view is not None:
            self.view_entries = await async_validate_ride_view(
                self.hass, self.context, self.view, {scope.device for scope in self.scopes}
            )

    async def check_access(self, scope: Scope) -> None:
        await async_check_history_access(
            self.hass,
            history_call(self.hass, self.context, scope.device),
            scope.entry,
            include_track=self.include_track,
        )
        assert_query_scope(
            self.hass, scope.device, scope.entry, scope.sn, self.include_track, require_live=False
        )
        if self.include_track and scope.tracker != tracker_binding(
            self.hass, scope.device, scope.entry, scope.sn
        ):
            raise Unauthorized(context=self.context)
        co = scope.coordinator
        if (
            not co.statistics.archive_ready
            or co._generation != scope.generation
            or co._ownership.get(scope.sn, 0) != scope.ownership
        ):
            raise HomeAssistantError

    @callback
    def watch_access(self) -> None:
        """Check only the current in-memory authorization, even on a quiet archive."""
        devices = {scope.device for scope in self.scopes}

        @callback
        def changed(event: Event[Any]) -> None:
            if (
                event.data.get("user_id") == self.context.user_id
                or event.data.get("device_id") in devices
                or event.data.get("entity_id", "").startswith(("calendar.", "device_tracker."))
            ):
                self.launch_access()

        listen = self.hass.bus.async_listen
        self.listeners.extend(
            (
                listen(EVENT_USER_UPDATED, changed),
                listen(EVENT_USER_REMOVED, changed),
                listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, changed),
                listen(er.EVENT_ENTITY_REGISTRY_UPDATED, changed),
            )
        )
        if self.view or self.selection_ref:

            @callback
            def policy_changed(entry_id: str) -> None:
                if self.includes_entry(entry_id):
                    self.finish("denied")

            self.listeners.append(
                async_dispatcher_connect(self.hass, POLICY_CHANGED, policy_changed)
            )
        self.access_timer = self.hass.loop.call_later(ACCESS_INTERVAL, self.launch_access)

    @callback
    def launch_access(self) -> None:
        if self.access_timer:
            self.access_timer.cancel()
            self.access_timer = None
        if self.access_task:
            self.access_dirty = True
        elif not self.closed:
            # Cached auth can finish eagerly before the task is assigned here.
            self.access_task = self.hass.async_create_task(self.recheck_access(), eager_start=False)

    async def recheck_access(self) -> None:
        try:
            if self.selection_ref is None:
                for scope in tuple(self.scopes):
                    await self.check_access(scope)
            await self.check_link()
        except Unauthorized:
            self.finish("denied")
        except HomeAssistantError as err:
            reason = (
                "denied"
                if getattr(err, "translation_key", None) == "query_coordinates"
                else "unavailable"
            )
            self.finish(reason)
        finally:
            self.access_task = None
            if not self.closed:
                if self.access_dirty:
                    self.access_dirty = False
                    self.launch_access()
                else:
                    self.access_timer = self.hass.loop.call_later(
                        ACCESS_INTERVAL, self.launch_access
                    )

    async def send(self) -> None:
        self.dirty = False
        try:
            versions = await self.versions()
            self.errors = 0
            self.connection.send_event(
                self.identity, {"schema_version": 1, "type": "changed", "vehicles": versions}
            )
        except Unauthorized:
            self.finish("denied")
        except HomeAssistantError:
            self.finish("unavailable")
        except (ArchiveError, OSError, ValueError):
            self.errors += 1
            if self.errors >= 3:
                self.finish("unavailable")
            elif not self.closed:
                self.timer = self.hass.loop.call_later(RETRY_DELAYS[self.errors - 1], self.launch)
        finally:
            self.task = None
            if self.dirty and not self.closed:
                self.changed()


@callback
def feeds(hass: HomeAssistant) -> set[HistoryFeed]:
    return cast(set[HistoryFeed], hass.data.setdefault(KEY, set()))


@callback
def async_close_entry_feeds(hass: HomeAssistant, entry: str) -> None:
    for feed in tuple(feeds(hass)):
        if feed.includes_entry(entry):
            feed.finish("unloaded")


@callback
def async_revoke_coordinate_access(hass: HomeAssistant, entry: str) -> None:
    for feed in tuple(feeds(hass)):
        if feed.include_track and feed.includes_entry(entry):
            feed.finish("denied")


def _admit_feed(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> HistoryFeed | None:
    pending = sum(
        isinstance(getattr(remove, "__self__", None), HistoryFeed)
        for remove in connection.subscriptions.values()
    )
    if pending >= MAX_CONNECTION or len(feeds(hass)) >= MAX_TOTAL:
        connection.send_error(message["id"], "invalid_format", "Subscription limit reached")
        return None
    feed = HistoryFeed(hass, connection, message)
    feeds(hass).add(feed)
    connection.subscriptions[message["id"]] = feed.cancel
    feed.task = asyncio.current_task()
    return feed


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/history/subscribe",
        vol.Required("device_ids"): DEVICE_IDS,
        vol.Optional("include_track", default=False): bool,
        vol.Optional("view"): vol.All(str, vol.Match(r"^[a-f0-9]{32}$")),
    }
)
@websocket_api.async_response
async def async_subscribe_history(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    ids: list[str] = message["device_ids"]
    if len(set(ids)) != len(ids):
        connection.send_error(message["id"], "invalid_format", "Choose distinct vehicles")
        return
    if (feed := _admit_feed(hass, connection, message)) is None:
        return
    try:
        for device in ids:
            entry, sn = resolve_vehicle(hass, device, require_live=False)
            co = entry.runtime_data.coordinator
            feed.scopes.append(
                Scope(
                    device,
                    entry.entry_id,
                    sn,
                    co,
                    co._generation,
                    co._ownership.get(sn, 0),
                    tracker_binding(hass, device, entry.entry_id, sn)
                    if feed.include_track
                    else None,
                )
            )
        for scope in feed.scopes:
            feed.listeners.append(
                scope.coordinator.statistics.async_add_archive_listener(scope.sn, feed.changed)
            )
            feed.listeners.append(
                scope.coordinator.async_add_listener(partial(feed.check_scope, scope))
            )
        versions = await feed.versions()
        if feed.closed:
            return
        # Changes during authorization/read are retained by ready=False/dirty.
        feed.ready = True
        if feed.include_track or feed.view:
            feed.watch_access()
        connection.send_result(message["id"])
        connection.send_event(
            message["id"], {"schema_version": 1, "type": "baseline", "vehicles": versions}
        )
    except Unauthorized:
        connection.send_error(message["id"], "unauthorized", "History access denied")
        feed.cancel()
        connection.subscriptions.pop(message["id"], None)
    except (HomeAssistantError, ArchiveError, OSError, ValueError):
        connection.send_error(message["id"], "unavailable", "Local history is unavailable")
        feed.cancel()
        connection.subscriptions.pop(message["id"], None)
    except asyncio.CancelledError:
        feed.cancel()
    finally:
        feed.task = None
        if feed.dirty and not feed.closed:
            feed.changed()


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/assistant_selection_watch",
        vol.Required("selection_ref"): vol.All(str, vol.Match(r"^[a-f0-9]{32}$")),
    }
)
@websocket_api.async_response
async def async_watch_ride_selection(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """Watch authorization and expiry only. Opening a question never starts an archive poll."""
    if (feed := _admit_feed(hass, connection, message)) is None:
        return
    try:
        selection = await async_ride_selection(hass, feed.context, message["selection_ref"])
        for captured in selection.scopes:
            co = captured.runtime.coordinator
            scope = Scope(
                captured.vehicle_ref,
                captured.entry.entry_id,
                captured.sn,
                co,
                captured.generation,
                captured.ownership,
            )
            feed.scopes.append(scope)
            feed.listeners.append(co.async_add_listener(partial(feed.check_scope, scope)))
        feed.watch_access()
        expiry = hass.loop.call_later(
            max(0, selection.expires - monotonic()), feed.finish, "denied"
        )
        feed.listeners.append(expiry.cancel)
        feed.ready = True
        connection.send_result(message["id"])
    except HomeAssistantError:
        connection.send_error(message["id"], "unauthorized", "Ride selection unavailable")
        connection.subscriptions.pop(message["id"], None)
        feed.cancel()
    except asyncio.CancelledError:
        feed.cancel()
    finally:
        feed.task = None


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/ask_ride_selection",
        vol.Optional("rides"): ride_selections,
        vol.Optional("selection_ref"): vol.All(str, vol.Match(r"^[a-f0-9]{32}$")),
        vol.Optional("question"): vol.All(str, vol.Length(min=1, max=240)),
    }
)
@websocket_api.async_response
async def async_ask_ride_selection(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """Use the same bounded, authorized scalar query as Assist and MCP."""
    from .assistant_queries import async_query
    from .assistant_ride_question import ride_question_arguments

    if "rides" in message and not {"selection_ref", "question"}.intersection(message):
        args = {"rides": message["rides"]}
    elif "selection_ref" in message and "question" in message and "rides" not in message:
        try:
            args = ride_question_arguments(message["selection_ref"], message["question"])
        except vol.Invalid:
            connection.send_error(
                message["id"],
                "invalid_arguments",
                "Choose an energy question or a displayed ride number",
            )
            return
    else:
        connection.send_error(
            message["id"], "invalid_arguments", "Choose rides or ask about the last selection"
        )
        return
    payload, error = await async_query(
        hass, "compare_recorded_trips", args, connection.context(message)
    )
    if error:
        problem = payload["error"]
        code = "unauthorized" if problem["code"] == "not_authorized" else problem["code"]
        connection.send_error(message["id"], code, problem["message"])
        return
    connection.send_result(message["id"], payload)


@websocket_api.websocket_command({vol.Required("type"): "ninebot/history/vehicles"})
@websocket_api.async_response
async def async_history_vehicles(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """Discover loaded archive scopes the original HA user can replay."""
    context = connection.context(message)
    registry = dr.async_get(hass)
    rows: list[dict[str, str]] = []
    for account in hass.config_entries.async_entries(DOMAIN):
        for device in dr.async_entries_for_config_entry(registry, account.entry_id):
            try:
                entry, sn = resolve_vehicle(hass, device.id, require_live=False)
                if (
                    entry is not account
                    or not entry.runtime_data.coordinator.statistics.archive_ready
                ):
                    continue
                await async_check_history_access(
                    hass, history_call(hass, context, device.id), entry.entry_id, include_track=True
                )
                assert_query_scope(hass, device.id, entry.entry_id, sn, True, require_live=False)
            except HomeAssistantError:
                continue
            if len(rows) == MAX_DISCOVERED:
                connection.send_result(message["id"], {"vehicles": rows, "more_available": True})
                return
            rows.append(
                {
                    "account_id": entry.entry_id,
                    "device_id": device.id,
                    "label": archive_vehicle_label(
                        device.name_by_user or device.name, sn, entry.data
                    ),
                }
            )
    connection.send_result(message["id"], {"vehicles": rows, "more_available": False})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/history/ride_summary",
        vol.Required("account_id"): vol.All(str, vol.Length(min=1, max=128)),
        vol.Required("device_id"): vol.All(str, vol.Length(min=1, max=128)),
        vol.Required("ride_id"): ride_identifier,
        vol.Required("query_month"): query_month,
    }
)
@websocket_api.async_response
async def async_ride_summary(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """Reopen a browser favorite with current archive permission and current local measurements."""
    device_id = message["device_id"]
    try:
        entry, sn = resolve_vehicle(hass, device_id, require_live=False)
        device = dr.async_get(hass).async_get(device_id)
        if device is None or entry.entry_id != message["account_id"]:
            raise Unauthorized
        co = entry.runtime_data.coordinator
        scope = Scope(device_id, entry.entry_id, sn, co, co._generation, co._ownership.get(sn, 0))
        call = history_call(hass, connection.context(message), device_id)

        async def check() -> None:
            await async_check_history_access(hass, call, scope.entry, include_track=True)
            assert_query_scope(hass, device_id, scope.entry, sn, True, require_live=False)
            if not scope.archive_current():
                raise HomeAssistantError

        await check()
        row = await async_archive_ride_row(
            co.statistics.archive,
            sn,
            message["query_month"],
            message["ride_id"],
            device_id=device_id,
            vehicle_label=archive_vehicle_label(device.name_by_user or device.name, sn, entry.data),
            guard=scope.archive_current,
        )
        await check()
    except Unauthorized:
        connection.send_error(message["id"], "unauthorized", "History access denied")
    except (HomeAssistantError, ArchiveError, OSError, ValueError):
        connection.send_error(message["id"], "unavailable", "The ride could not be opened")
    else:
        connection.send_result(message["id"], {"ride": row})


MAP_RIDES = vol.All(
    [
        {
            vol.Required("device_id"): vol.All(str, vol.Length(min=1, max=128)),
            vol.Required("ride_id"): ride_identifier,
            vol.Required("query_month"): query_month,
        }
    ],
    vol.Length(min=1, max=5),
)


def _selection_sources(scopes: dict[str, Scope]) -> dict[str, RideSource]:
    return {
        ref: RideSource(scope.coordinator.statistics.archive, scope.sn, scope.archive_current)
        for ref, scope in scopes.items()
    }


async def _check_selection(
    hass: HomeAssistant, context: Context, scopes: dict[str, Scope], *, include_track: bool
) -> User | None:
    """Validate the whole original selection before and after local archive reads."""
    user = await hass.auth.async_get_user(context.user_id) if context.user_id else None
    for device, scope in scopes.items():
        check_user_history_access(
            hass,
            history_call(hass, context, device),
            user,
            scope.entry,
            include_track=include_track,
        )
        assert_query_scope(hass, device, scope.entry, scope.sn, include_track, require_live=False)
        entry = hass.config_entries.async_get_entry(scope.entry)
        if (
            entry is None
            or entry.runtime_data.coordinator is not scope.coordinator
            or not scope.archive_current()
        ):
            raise HomeAssistantError
    return user


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/history/check_departure",
        vol.Required("rides"): MAP_RIDES,
        vol.Required("route_mode"): vol.In((*ROUTE_MODES, "compare_routes", "assign_vehicles")),
        vol.Optional("ride_position"): partial(bounded_integer, maximum=5),
        vol.Required("device_ids"): vol.All(DEVICE_IDS, vol.Unique()),
        vol.Optional("reserve_km", default=0): trip_range_km,
        vol.Optional("target_percent"): partial(bounded_integer, maximum=100),
    }
)
@websocket_api.async_response
async def async_check_departure(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """The map is a native HA read. No model, Assistant grants, tracks or cloud refresh."""
    context = connection.context(message)
    rides = message["rides"]
    mode, position = message["route_mode"], message.get("ride_position")
    try:
        origins = {ref: _capture(hass, ref) for ref in dict.fromkeys(r["device_id"] for r in rides)}
        targets = {ref: _capture(hass, ref) for ref in message["device_ids"]}
        await _check_selection(hass, context, origins, include_track=False)
        selection = [{**row, "vehicle_ref": row["device_id"]} for row in rides]
        sources = _selection_sources(origins)
        plan: dict[str, Any] = {"device_id": list(targets), "reserve_km": message["reserve_km"]}
        options: list[RouteOption] = []
        if mode in ("compare_routes", "assign_vehicles"):
            if position is not None:
                raise vol.Invalid("This mode uses all selected rides")
            if mode == "compare_routes" and len(targets) != 1:
                raise vol.Invalid("Compare all selected rides for one vehicle")
            if mode == "assign_vehicles" and (len(rides) != 2 or len(targets) < 2):
                raise vol.Invalid("Choose two routes and at least two vehicles")
            options = await async_route_options(selection, sources)
        else:
            plan["distance_km"] = await async_route_distance(selection, sources, mode, position)
        user = await _check_selection(hass, context, origins, include_track=False)
        for scope in targets.values():
            assert_query_scope(hass, scope.device, scope.entry, scope.sn, False, require_live=False)
            entry = hass.config_entries.async_get_entry(scope.entry)
            if (
                entry is None
                or entry.runtime_data.coordinator is not scope.coordinator
                or not scope.vehicle_current()
            ):
                raise Unauthorized(context=context)
        if "target_percent" in message:
            plan["target_percent"] = message["target_percent"]
        call = ServiceCall(hass, DOMAIN, "compare_trip_range", plan, context=context)
        # No await between history, current entity permissions and publication.
        if options:
            readings = trip_range_readings(hass, call, user, deduplicate=mode == "assign_vehicles")
            if len(readings) < 2 and mode == "assign_vehicles":
                connection.send_error(
                    message["id"], "shared_vehicle", "Choose two distinct vehicles"
                )
                return
            report: dict[str, Any] = {
                "reserve_km": plan["reserve_km"],
                "source": "local_status",
                "source_field": "precise_estimate_mileage",
                "vehicles": [
                    {"device_id": device, **reading.summary()} for device, reading in readings
                ],
            }
            if mode == "assign_vehicles":
                report["assignment"] = route_assignment(options, readings, plan["reserve_km"])
            else:
                report["routes"] = [
                    option.check(readings[0][1], plan["reserve_km"]) for option in options
                ]
            if "target_percent" in plan:
                report["target_percent"] = plan["target_percent"]
        else:
            report = trip_range_report(hass, call, user)
        checked = dt_util.utcnow()
        report["checked_at"] = checked.isoformat()
        for row in report["vehicles"]:
            target = targets[row["device_id"]]
            co = target.coordinator
            received = co.data[target.sn].status_freshness.succeeded_at
            row["valid_for_s"] = (
                max(0, co.polling.max_age("status") - (checked - received).total_seconds())
                if received and row["state"] not in ("stale", "unavailable")
                else 0
            )
    except Unauthorized:
        connection.send_error(message["id"], "unauthorized", "Departure check unavailable")
    except vol.Invalid:
        connection.send_error(message["id"], "invalid_arguments", "Choose a valid route")
    except MissingDistance:
        connection.send_error(message["id"], "missing_distance", "No complete route distance")
    except (HomeAssistantError, ArchiveError, OSError, ValueError):
        connection.send_error(message["id"], "unavailable", "Local readings unavailable")
    else:
        connection.send_result(
            message["id"], {**report, "route_mode": mode, "ride_position": position}
        )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/history/export_selection",
        vol.Required("rides"): MAP_RIDES,
        vol.Optional("include_track", default=False): bool,
    }
)
@websocket_api.async_response
async def async_export_selection(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """Return selected scalars in map order; read saved geometry only by explicit request."""
    context = connection.context(message)
    include_track = message["include_track"]
    refs = [(r["device_id"], r["query_month"], r["ride_id"]) for r in message["rides"]]
    try:
        if len(set(refs)) != len(refs):
            raise ValueError("Duplicate ride")
        scopes = {ref: _capture(hass, ref) for ref in dict.fromkeys(r[0] for r in refs)}
        await _check_selection(hass, context, scopes, include_track=include_track)
        selected = await async_read_selection(
            [{**row, "vehicle_ref": row["device_id"]} for row in message["rides"]],
            _selection_sources(scopes),
            include_saved=include_track,
        )
        if selected is None:
            raise HomeAssistantError
        rows = []
        for (device, month, ride_id), row in zip(refs, selected, strict=True):
            ride = row.ride
            measurements: dict[str, Any] = {
                "distance_m": ride.distance_m,
                "duration_s": ride.duration_s,
                "energy_wh": number(ride.energy_raw, 0),
            }
            if include_track:
                scope = scopes[device]
                measurements["geometry"] = (
                    await async_portable_geometry(
                        scope.coordinator, scope.sn, ride_id, month, scope.archive_current
                    )
                    if row.detail_saved
                    else None
                )
            rows.append(measurements)
        await _check_selection(hass, context, scopes, include_track=include_track)
    except Unauthorized:
        connection.send_error(message["id"], "unauthorized", "History access denied")
    except PortableTrackTooLarge:
        connection.send_error(
            message["id"], "track_too_large", "A ride exceeds 5,000 source samples"
        )
    except (HomeAssistantError, ArchiveError, OSError, ValueError):
        connection.send_error(
            message["id"], "unavailable", "The selected local rides could not be exported"
        )
    else:
        connection.send_result(message["id"], {"rides": rows})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/history/positions",
        vol.Required("device_ids"): DEVICE_IDS,
        vol.Required("start_time"): vol.All(str, cv.datetime),
        vol.Required("end_time"): vol.All(str, cv.datetime),
    }
)
@websocket_api.async_response
async def async_history_positions(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    """Read only the selected vehicles' native tracker observations in this window."""
    devices = message["device_ids"]
    start, end = message["start_time"], message["end_time"]
    mid = message["id"]
    if (
        len(devices) != len(set(devices))
        or start.utcoffset() is None
        or end.utcoffset() is None
        or start >= end
        or end - start > MAX_WINDOW
    ):
        connection.send_error(mid, "invalid_format", "Choose distinct vehicles and up to six hours")
        return
    if "recorder" not in hass.config.components:
        connection.send_error(mid, "recorder_unavailable", "Recorder history is unavailable")
        return
    context = connection.context(message)

    async def scopes() -> dict[str, Scope]:
        user = await hass.auth.async_get_user(connection.user.id)
        if user is None:
            raise Unauthorized(context=context)
        result = {}
        for device in devices:
            entry, sn = resolve_vehicle(hass, device, require_live=False)
            check_user_history_access(
                hass, history_call(hass, context, device), user, entry.entry_id, include_track=True
            )
            assert_query_scope(hass, device, entry.entry_id, sn, True, require_live=False)
            tracker = tracker_binding(hass, device, entry.entry_id, sn)
            # A full reader can have archive access even without an enabled tracker.
            if tracker is not None and not user.permissions.check_entity(
                tracker.entity_id, POLICY_READ
            ):
                raise Unauthorized(context=context)
            co = entry.runtime_data.coordinator
            result[device] = Scope(
                device, entry.entry_id, sn, co, co._generation, co._ownership.get(sn, 0), tracker
            )
        return result

    active: set[Any] = hass.data.setdefault("ninebot_recorder_map_reads", set())
    if connection in active or len(active) >= 4:
        connection.send_error(mid, "busy", "A position history query is already in progress")
        return
    active.add(connection)
    try:
        before = await scopes()
        trackers = {
            tracker.entity_id: tracker.since
            for scope in before.values()
            if (tracker := scope.tracker) is not None
        }
        records = {}
        if trackers:
            records = await get_instance(hass).async_add_executor_job(
                read_positions, hass, start, end, trackers
            )
        if before != await scopes():
            raise Unauthorized(context=context)
        connection.send_result(
            mid,
            {
                "source": "recorder",
                "gap_seconds": GAP_SECONDS,
                "vehicles": {
                    device: records[scope.tracker.entity_id] if scope.tracker is not None else []
                    for device, scope in before.items()
                },
            },
        )
    except Unauthorized:
        connection.send_error(mid, "unauthorized", "Position history access denied")
    except PositionWindowFull:
        connection.send_error(mid, "window_full", "Choose a shorter time window")
    except (HomeAssistantError, OSError, ValueError):
        connection.send_error(mid, "unavailable", "Position history is unavailable")
    finally:
        active.discard(connection)


@callback
def async_register_history_websocket(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, async_subscribe_history)
    websocket_api.async_register_command(hass, async_history_vehicles)
    websocket_api.async_register_command(hass, async_ride_summary)
    websocket_api.async_register_command(hass, async_export_selection)
    websocket_api.async_register_command(hass, async_check_departure)
    websocket_api.async_register_command(hass, async_history_positions)
    websocket_api.async_register_command(hass, async_open_ride_view)
    websocket_api.async_register_command(hass, async_ask_ride_selection)
    websocket_api.async_register_command(hass, async_watch_ride_selection)
    websocket_api.async_register_command(hass, async_open_ride_receipt)
