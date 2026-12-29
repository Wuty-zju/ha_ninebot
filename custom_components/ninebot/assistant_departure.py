"""User-bound departure inputs. Never cache a vehicle reading or a verdict."""

from dataclasses import dataclass
from time import monotonic
from typing import Any

from homeassistant.core import Context, HomeAssistant

from .assistant_catalog import RANGE_TOOL
from .assistant_errors import AssistantError
from .assistant_policy import AssistantScope
from .assistant_references import DEPARTURES
from .history_actions import cursor_value
from .ride_archive import ArchiveError, ArchiveFailure
from .ride_comparison import (
    VIEW_LIFETIME,
    RideView,
    async_ride_selection,
    current_ride_selection,
    store_ride_view,
)
from .ride_departure import MissingDistance, async_route_distance
from .ride_selection import RideSource

STATUS_TOOL = "get_vehicle_status"
ROUTE_FIELDS = ("selection_ref", "route_mode", "ride_position")


@dataclass(frozen=True)
class Departure:
    expires: float
    targets: tuple[AssistantScope, ...]
    inputs: dict[str, Any]
    entry_ids: frozenset[str]

    @property
    def tool(self) -> str:
        return RANGE_TOOL if len(self.targets) > 1 else STATUS_TOOL


def current_departure(hass: HomeAssistant, context: Context, token: str) -> Departure:
    """Check ownership, expiry and original authorization revisions without yielding."""
    plan = hass.data.get(DEPARTURES, {}).get(cursor_value(token))
    if (
        not isinstance(plan, Departure)
        or plan.expires <= monotonic()
        or not context.user_id
        or plan.targets[0].context.user_id != context.user_id
    ):
        raise AssistantError("not_authorized")
    for target in plan.targets:
        target.assert_current(hass)
    if source := plan.inputs.get("selection_ref"):
        for scope in current_ride_selection(hass, context, source).scopes:
            scope.assert_current(hass)
    return plan


def resume_departure(
    hass: HomeAssistant, context: Context, key: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Only thresholds and language can change. A new route needs a new check."""
    plan = current_departure(hass, context, arguments["departure_ref"])
    changes = dict(arguments)
    if key != plan.tool:
        raise AssistantError("invalid_arguments")
    for name in ("vehicle_ref", "vehicle_refs", "metric"):
        if name in changes and changes.pop(name) != plan.inputs.get(name):
            raise AssistantError("not_authorized")
    if changes.keys() - {"departure_ref", "reserve_km", "target_percent", "language"}:
        raise AssistantError("invalid_arguments")
    return {**plan.inputs, **changes}


async def async_resolve_departure(
    hass: HomeAssistant, context: Context, key: str, args: dict[str, Any], pinned: str | None
) -> RideView | None:
    """Accept one explicit basis. Never accept a supplied distance for archived legs."""
    if not any(name in args for name in ROUTE_FIELDS):
        if key == RANGE_TOOL and "distance_km" not in args:
            raise AssistantError("invalid_arguments")
        return None
    if (
        "selection_ref" not in args
        or "route_mode" not in args
        or "distance_km" in args
        or "pack_index" in args
        or (key == STATUS_TOOL and args.get("metric") != "precise_range_km")
    ):
        raise AssistantError("invalid_arguments")
    selected = await async_ride_selection(hass, context, args["selection_ref"])
    if pinned is not None and any(s.vehicle_ref != pinned for s in selected.scopes):
        raise AssistantError("not_authorized")

    def leg(scope: AssistantScope) -> RideSource:
        statistics = scope.runtime.coordinator.statistics

        def current() -> bool:
            scope.assert_current(hass)
            current_ride_selection(hass, context, args["selection_ref"])
            return bool(statistics.archive_ready)

        if not statistics.archive_ready:
            raise AssistantError("local_data_missing")
        return RideSource(statistics.archive, scope.sn, current)

    try:
        args["distance_km"] = await async_route_distance(
            selected.rides,
            {s.vehicle_ref: leg(s) for s in selected.scopes},
            args["route_mode"],
            args.get("ride_position"),
        )
    except MissingDistance as err:
        raise AssistantError("local_data_missing") from err
    except ArchiveError as err:
        if err.kind is ArchiveFailure.OWNER:
            raise AssistantError("not_authorized") from err
        raise AssistantError("retry_later") from err
    except OSError as err:
        raise AssistantError("retry_later") from err
    return selected


def remember_departure(
    hass: HomeAssistant, scopes: list[AssistantScope], args: dict[str, Any], language: str
) -> str:
    """Copy validated inputs with the first receipt's hard deadline."""
    context = scopes[0].context
    deadline = monotonic() + VIEW_LIFETIME
    if ref := args.get("departure_ref"):
        deadline = current_departure(hass, context, ref).expires
    inputs = {k: v for k, v in args.items() if k != "departure_ref"}
    if "vehicle_refs" in inputs:
        inputs["vehicle_refs"] = list(inputs["vehicle_refs"])
    inputs["language"] = language
    entry_ids = frozenset(s.entry.entry_id for s in scopes)
    if source := inputs.get("selection_ref"):
        selected = current_ride_selection(hass, context, source)
        entry_ids |= selected.entry_ids
        deadline = min(deadline, selected.expires)
        del inputs["distance_km"]  # Re-read the same archive identities on every turn.
    return store_ride_view(hass, DEPARTURES, Departure(deadline, tuple(scopes), inputs, entry_ids))
