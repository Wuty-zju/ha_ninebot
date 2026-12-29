"""Scalar-only archive comparisons and temporary, user-scoped selections for the HA map."""

from collections.abc import Callable, Collection
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from time import monotonic
from typing import Any, Protocol
from uuid import uuid4

from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, Unauthorized

from .assistant_errors import AssistantError
from .assistant_policy import AssistantScope
from .assistant_references import SELECTIONS, VIEWS
from .assistant_views import AssistantView
from .compat import validation as vol
from .const import DOMAIN
from .parsing import numeric
from .ride_archive import ArchiveError, ArchiveFailure, RideArchive
from .ride_models import Ride
from .ride_selection import RideSource, async_read_selection
from .services import (
    assert_query_scope,
    check_user_history_access,
    iso,
    main_battery_scope,
    precise_range_scope,
)
from .travel_statistics import clock_overlap, energy_statistics, recorded_metres, selected_distance

VIEW_LIFETIME = 600
MAX_VIEWS = 64
ENERGY_UNITS = {"energy_wh": "Wh", "energy_intensity_wh_per_km": "Wh/km"}


def _energy_rate(row: dict[str, Any]) -> Fraction | None:
    """Compare decimal Wh per metre independently of the displayed Wh/km."""
    metres = recorded_metres(row)
    energy = numeric(row.get("energy_wh"))
    if metres is None or metres <= 0 or energy is None or energy < 0:
        return None
    return Fraction(str(energy)) / metres


def lowest_ride_positions(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    """All positions tied for the minimum, if every selected ride has the metric."""
    measurements: dict[str, list[int | float | Fraction | None]] = {
        "energy_wh": [numeric(row.get("energy_wh")) for row in rows],
        "energy_intensity_wh_per_km": [
            _energy_rate(row)
            if numeric(row.get("energy_intensity_wh_per_km")) is not None
            else None
            for row in rows
        ],
    }
    lowest: dict[str, list[int]] = {}
    for key, values in measurements.items():
        known = [(position, value) for position, value in enumerate(values, 1) if value is not None]
        if not known or len(known) != len(rows):
            lowest[key] = []
            continue
        minimum = min(value for _, value in known)
        lowest[key] = [position for position, value in known if value == minimum]
    return lowest


def commute_tradeoffs(rows: list[dict[str, Any]]) -> dict[str, list[int]]:
    """Compare at most five selected rides in their displayed order, before rounding."""
    measured = {}
    for position, row in enumerate(rows, 1):
        duration = numeric(row.get("duration_s"))
        rate = _energy_rate(row)
        if (
            duration is None
            or duration < 0
            or rate is None
            or "duration_time_difference" in row.get("warnings", ())
        ):
            continue
        measured[position] = (duration, rate)
    choices = [
        position
        for position, (duration, rate) in measured.items()
        if not any(
            other_duration <= duration
            and other_rate <= rate
            and (other_duration < duration or other_rate < rate)
            for other_duration, other_rate in measured.values()
        )
    ]
    return {"eligible": list(measured), "choices": choices}


async def async_archive_ride_row(
    archive: RideArchive,
    sn: str,
    query_month: str | None,
    ride_id: str,
    *,
    device_id: str,
    vehicle_label: str,
    guard: Callable[[], bool],
) -> dict[str, Any] | None:
    """Project canonical local membership and scalar metrics, including summary-only rides."""
    if query_month is not None:
        selected = await archive.async_selected_rides(
            ((sn, ride_id, query_month),), guard=guard, include_saved=True
        )
        if not guard():
            raise ArchiveError(ArchiveFailure.OWNER)
        if not selected:
            return None
        return _ride_row(
            selected[0].ride, ride_id, device_id, vehicle_label, bool(selected[0].detail_saved)
        )

    ride = await archive.async_current_detail_summary(sn, ride_id, guard=guard)
    if not guard():
        raise ArchiveError(ArchiveFailure.OWNER)
    if ride is None:
        return None
    saved = await archive.async_saved_detail_ids(sn, (ride_id,))
    if not guard():
        raise ArchiveError(ArchiveFailure.OWNER)
    return _ride_row(ride, ride_id, device_id, vehicle_label, ride_id in saved)


def _ride_row(
    ride: Ride, ride_id: str, device_id: str, vehicle_label: str, detail_saved: bool
) -> dict[str, Any]:
    distance = ride.distance_m
    energy = energy_statistics(
        distance / 1000 if distance is not None else None, ride.energy_raw, basis="ride_metrics"
    )
    conflict = "duration_time_difference" in ride.issues
    disputed_clock = bool(
        {"reversed_timestamps", "conflicting_time_representations"} & set(ride.issues)
    )
    return {
        "device_id": device_id,
        "vehicle_label": vehicle_label,
        "ride_id": ride_id,
        "query_month": ride.query_month,
        "source": ride.source.value,
        "start_time": None if disputed_clock else iso(ride.started_at),
        "end_time": None if disputed_clock else iso(ride.ended_at),
        "distance_m": distance,
        "duration_s": ride.duration_s,
        "max_speed_m_s": ride.server_max_speed_m_s,
        "average_speed_m_s": None if conflict else ride.average_speed_m_s,
        "energy_wh": energy["energy_wh"],
        "energy_intensity_wh_per_km": energy["energy_intensity_wh_per_km"],
        "detail_saved": detail_saved,
        "precision": {k: v for k, v in ride.precision if k in {"mileages", "ec"}},
        "warnings": [
            issue
            for issue in (
                "duration_time_difference",
                "conflicting_time_representations",
                "reversed_timestamps",
            )
            if issue in ride.issues
        ],
    }


@dataclass(frozen=True)
class RideView:
    user_id: str
    expires: float
    scopes: tuple[AssistantScope, ...]
    rides: tuple[dict[str, Any], ...]

    @property
    def entry_ids(self) -> frozenset[str]:
        return frozenset(s.entry.entry_id for s in self.scopes)


async def async_check_ride_scopes(
    hass: HomeAssistant,
    context: Context,
    scopes: tuple[AssistantScope, ...],
    *,
    track: bool,
    precise_ranges: Collection[str] = (),
    main_batteries: Collection[str] = (),
    charge_vehicle: str | None = None,
) -> None:
    """One fresh user lookup, then validate every grant and registry entry without yielding."""
    user = await hass.auth.async_get_user(context.user_id) if context.user_id else None
    if user is None or not user.is_active or not user.is_admin:
        raise Unauthorized(context=context)
    if charge_vehicle is not None:
        from .charge_report import charge_scope

        call = ServiceCall(
            hass, DOMAIN, "get_charge_report", {"device_id": charge_vehicle}, context=context
        )
        charge_scope(hass, call, user, current=True)
    for device_id in precise_ranges:
        call = ServiceCall(
            hass, DOMAIN, "check_trip_range", {"device_id": device_id}, context=context
        )
        precise_range_scope(hass, call, user)
    for device_id in main_batteries:
        call = ServiceCall(
            hass, DOMAIN, "get_vehicle_status", {"device_id": device_id}, context=context
        )
        main_battery_scope(hass, call, user)
    for scope in scopes:
        scope.assert_current(hass)
        if context.user_id != scope.context.user_id or (
            track and not scope.runtime.coordinator.statistics.archive_ready
        ):
            raise Unauthorized(context=context)
        call = ServiceCall(
            hass, DOMAIN, "get_recorded_trips", {"device_id": scope.vehicle_ref}, context=context
        )
        check_user_history_access(hass, call, user, scope.entry.entry_id, include_track=track)
        assert_query_scope(
            hass, scope.vehicle_ref, scope.entry.entry_id, scope.sn, track, require_live=False
        )


def _current(scope: AssistantScope, hass: HomeAssistant) -> bool:
    scope.assert_current(hass)
    return True


class Expiring(Protocol):
    @property
    def expires(self) -> float: ...


def store_ride_view(hass: HomeAssistant, bucket: str, view: Expiring) -> str:
    """Keep scalar selections, departure plans and map links in separate bounded namespaces."""
    views: dict[str, Expiring] = hass.data.setdefault(bucket, {})
    now = monotonic()
    for key in tuple(views):
        if views[key].expires <= now:
            del views[key]
    if len(views) >= MAX_VIEWS:
        del views[next(iter(views))]
    token = uuid4().hex
    views[token] = view
    return token


def current_ride_selection(hass: HomeAssistant, context: Context, token: str) -> RideView:
    selection = hass.data.get(SELECTIONS, {}).get(token)
    if not isinstance(selection, RideView) or (
        selection.user_id != context.user_id or selection.expires <= monotonic()
    ):
        raise Unauthorized(context=context)
    return selection


async def async_ride_selection(hass: HomeAssistant, context: Context, token: str) -> RideView:
    """Check the entire original grant set, including vehicles dropped in later questions."""
    selection = current_ride_selection(hass, context, token)
    try:
        await async_check_ride_scopes(hass, context, selection.scopes, track=False)
    except (HomeAssistantError, AssistantError) as err:
        hass.data.get(SELECTIONS, {}).pop(token, None)
        raise Unauthorized(context=context) from err
    return current_ride_selection(hass, context, token)


async def async_validate_ride_view(
    hass: HomeAssistant, context: Context, token: str, devices: set[str]
) -> frozenset[str]:
    """Revalidate the original requester's exact map selection without touching the archive."""
    views = hass.data.get(VIEWS, {})
    view = views.get(token)
    if (
        view is None
        or context.user_id != view.user_id
        or view.expires <= monotonic()
        or devices != {ride["device_id"] for ride in view.rides}
    ):
        raise Unauthorized(context=context)
    try:
        await async_check_ride_scopes(hass, context, view.scopes, track=True)
    except (AssistantError, HomeAssistantError) as err:
        views.pop(token, None)
        raise Unauthorized(context=context) from err
    if views.get(token) is not view or view.expires <= monotonic():
        raise Unauthorized(context=context)
    return frozenset(scope.entry.entry_id for scope in view.scopes)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ninebot/open_ride_view",
        vol.Required("view"): vol.Match("^[0-9a-f]{32}$"),
        vol.Optional("validate_only", default=False): bool,
    }
)
@websocket_api.async_response
async def async_open_ride_view(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, message: dict[str, Any]
) -> None:
    token = message["view"]
    view = hass.data.get(VIEWS, {}).get(token)
    try:
        if view is None:
            raise Unauthorized()
        await async_validate_ride_view(
            hass, connection.context(message), token, {ride["device_id"] for ride in view.rides}
        )
    except Unauthorized:
        connection.send_error(message["id"], "unauthorized", "Ride view unavailable")
        return
    connection.send_result(
        message["id"],
        {"valid": True} if message.get("validate_only") else {"rides": list(view.rides)},
    )


async def async_ride_map_link(
    hass: HomeAssistant,
    context: Context,
    scopes: tuple[AssistantScope, ...],
    rows: list[dict[str, Any]],
    *,
    expires: float,
) -> str | None:
    """Issue a short-lived map link only after checking the separate track permission."""
    try:
        await async_check_ride_scopes(hass, context, scopes, track=True)
    except (HomeAssistantError, AssistantError):
        # A scalar caller may lack map access. Recheck scalar consent after the await.
        await async_check_ride_scopes(hass, context, scopes, track=False)
        return None
    assert context.user_id is not None
    token = store_ride_view(
        hass, VIEWS, RideView(context.user_id, expires, scopes, tuple(deepcopy(rows)))
    )
    return f"/ninebot-archive?view={token}"


async def async_compare_rides(
    hass: HomeAssistant,
    context: Context,
    scopes: dict[str, AssistantScope],
    labels: dict[str, str],
    selections: list[dict[str, str]],
    *,
    selection_ref: str | None = None,
    expires: float | None = None,
    overlap_language: str | None = None,
) -> AssistantView:
    selected_scopes = tuple(scopes.values())
    try:
        await async_check_ride_scopes(hass, context, selected_scopes, track=False)
        sources = {}
        for ref, scope in scopes.items():
            stats = scope.runtime.coordinator.statistics
            if not stats.archive_ready:
                raise AssistantError("local_data_missing")
            sources[ref] = RideSource(stats.archive, scope.sn, partial(_current, scope, hass))
        selected = await async_read_selection(selections, sources, include_saved=True)
        if selected is None:
            raise AssistantError("local_data_missing")
        rows = [
            _ride_row(
                row.ride,
                item["ride_id"],
                item["vehicle_ref"],
                labels[item["vehicle_ref"]],
                bool(row.detail_saved),
            )
            for row, item in zip(selected, selections, strict=True)
        ]
        await async_check_ride_scopes(hass, context, selected_scopes, track=False)
    except ArchiveError as err:
        if err.kind is ArchiveFailure.OWNER:
            raise AssistantError("not_authorized") from err
        raise AssistantError("retry_later") from err

    counts = {key: sum(row[key] is not None for row in rows) for key in ENERGY_UNITS}
    distance, counts["distance_km"] = selected_distance(rows)
    total = len(rows)
    energy = (
        numeric(sum(row["energy_wh"] for row in rows)) if counts["energy_wh"] == total else None
    )
    positions = [
        i for i, row in enumerate(rows, 1) if row["energy_intensity_wh_per_km"] is not None
    ]
    paired = [rows[i - 1] for i in positions]
    paired_km, _ = selected_distance(paired)
    paired_wh = numeric(sum(row["energy_wh"] for row in paired)) if paired else None
    paired_intensity = energy_statistics(paired_km, paired_wh, basis="selected_rides")[
        "energy_intensity_wh_per_km"
    ]
    intensity = paired_intensity if len(paired) == total else None
    assert context.user_id is not None
    deadline = monotonic() + VIEW_LIFETIME if expires is None else expires
    link = await async_ride_map_link(hass, context, selected_scopes, rows, expires=deadline)
    if selection_ref is None:
        selection_ref = store_ride_view(
            hass,
            SELECTIONS,
            RideView(
                context.user_id, deadline, selected_scopes, tuple(dict(s) for s in selections)
            ),
        )
    return AssistantView(
        data={
            "rides": rows,
            "units": {"distance_km": "km", **ENERGY_UNITS},
            "lowest_ride_positions": lowest_ride_positions(rows),
            "time_energy_tradeoffs": commute_tradeoffs(rows),
            **({"clock_overlap": clock_overlap(rows)} if overlap_language else {}),
            "combined": {
                "distance_km": distance,
                "energy_wh": energy,
                "energy_intensity_wh_per_km": intensity,
            },
            "known_subset": {
                "positions": positions,
                "energy_wh": paired_wh,
                "distance_km": paired_km,
                "energy_intensity_wh_per_km": paired_intensity,
            },
            "selection_ref": selection_ref,
            "map_url": link,
        },
        quality={"selected": total, "known": counts},
        evidence={
            "source_kind": "account_archive",
            "selection_basis": "selected_recorded_rides",
            **({"language": overlap_language} if overlap_language else {}),
            "energy_intensity_basis": "sum_energy_wh_divided_by_sum_distance_km",
        },
    )
