"""Bounded, device-scoped history queries with explicit response data."""

import hashlib
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import partial
from typing import Any, cast

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import DurationConverter

from . import adapters
from .battery import ChargeThreshold, TripRangeReading, charge_gap_points
from .compat import device_entry_ids, is_child_device
from .compat import validation as vol
from .const import CONF_COORDINATES, DEFAULT_COORDINATES, DOMAIN
from .coordinator import NinebotCoordinator
from .exceptions import ErrorKind, NinebotError
from .identity import device_sn, legacy_uids, scoped_uid
from .models import TravelMonth
from .parsing import integer, number, previous_month
from .raw import Endpoint, RawRecord
from .ride_archive import ArchiveError, ArchiveFailure
from .ride_models import Ride, RideDetail
from .runtime import NinebotConfigEntry
from .travel import MAX_TRACK_POINTS, merge_detail, opaque_id, parse_ride
from .travel_statistics import energy_statistics, returned_statistics

MAX_DETAIL_QUERIES = 5


def query_month(value: object) -> str:
    """Only supported, non-future business months; no implicit history scan."""
    if not isinstance(value, str) or not value.isascii():
        raise vol.Invalid("Use YYYYMM")
    try:
        previous_month(value)
    except ValueError as err:
        raise vol.Invalid("Use YYYYMM") from err
    if not "200001" <= value <= adapters.month_at(dt_util.utcnow()):
        raise vol.Invalid("Month outside the supported range")
    return value


def bounded_integer(value: object, maximum: int) -> int:
    """Do not silently truncate floats or accept booleans as page numbers."""
    if type(value) is not int or not 1 <= value <= maximum:
        raise vol.Invalid("Integer outside the supported range")
    return value


def target_percent(value: object) -> int:
    percent = integer(value, 0, 100)
    if percent is None:
        raise vol.Invalid("Choose a whole percentage from 0 to 100")
    return percent


def trip_range_km(value: object) -> float:
    distance = number(value, 0, 5000)
    if distance is None:
        raise vol.Invalid("Choose a distance from 0 to 5000 km")
    return distance


TRIP_RANGE_FIELDS = {
    vol.Required("distance_km"): trip_range_km,
    vol.Optional("reserve_km", default=0): trip_range_km,
    vol.Optional("target_percent"): target_percent,
}
TRIP_RANGE_SCHEMA = vol.Schema({vol.Required("device_id"): cv.string, **TRIP_RANGE_FIELDS})
COMPARE_TRIP_RANGE_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): vol.All(
            vol.Length(min=2, max=5),
            [vol.All(str, vol.Length(min=1, max=128))],
            vol.Unique(),
        ),
        **TRIP_RANGE_FIELDS,
    }
)


def point_offset(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 1048576:
        raise vol.Invalid("Invalid point offset")
    return value


def ride_identifier(value: object) -> str:
    if not isinstance(value, str) or not (result := opaque_id(value)):
        raise vol.Invalid("Invalid ride ID")
    return result


COMMON = {
    vol.Required("device_id"): cv.string,
    vol.Optional("include_track", default=False): cv.boolean,
    vol.Optional("refresh", default=False): cv.boolean,
}
TRIPS_SCHEMA = vol.Schema(
    {
        **COMMON,
        vol.Required("month"): query_month,
        vol.Optional("page", default=1): partial(bounded_integer, maximum=1000),
        vol.Optional("limit", default=20): partial(bounded_integer, maximum=100),
        vol.Optional("include_detail", default=False): cv.boolean,
    }
)
DETAIL_SCHEMA = vol.Schema(
    {
        **COMMON,
        vol.Required("ride_id"): ride_identifier,
        vol.Optional("query_month"): query_month,
        vol.Optional("local_only", default=False): cv.boolean,
        vol.Optional("point_offset", default=0): point_offset,
        vol.Optional("max_points", default=500): partial(bounded_integer, maximum=MAX_TRACK_POINTS),
    }
)


def validation_error(key: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key)


@callback
def registered_vehicle(hass: HomeAssistant, device_id: str) -> tuple[NinebotConfigEntry, str]:
    """Resolve one registry owner, including while the account is still loading."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None or is_child_device(device) or device.disabled_by is not None:
        raise validation_error("query_device")
    identifiers = {identifier for domain, identifier in device.identifiers if domain == DOMAIN}
    if len(identifiers) != 1:
        raise validation_error("query_device")
    owners = [
        entry
        for owner in device_entry_ids(device)
        if (entry := hass.config_entries.async_get_entry(owner)) and entry.domain == DOMAIN
    ]
    if len(owners) != 1:
        raise validation_error("query_device")
    entry = cast(NinebotConfigEntry, owners[0])
    sn = device_sn(entry, device)
    if sn is None:
        raise validation_error("query_device")
    return entry, sn


@callback
def resolve_vehicle(
    hass: HomeAssistant, device_id: str, *, require_live: bool = True
) -> tuple[NinebotConfigEntry, str]:
    """Require a loaded account and the requested level of vehicle availability."""
    entry, sn = registered_vehicle(hass, device_id)
    if entry.state is not ConfigEntryState.LOADED or not (
        entry.runtime_data.coordinator.fresh(sn, "profile")
        if require_live
        else entry.runtime_data.coordinator.local_vehicle_available(sn)
    ):
        raise validation_error("query_unavailable")
    return entry, sn


def iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def ride_response(ride: Ride, include_track: bool = False) -> dict[str, Any]:
    """Whitelist the domain model. Never serialize raw objects or signed URLs."""
    result: dict[str, Any] = {
        "ride_id": ride.ride_id,
        "detail_id": ride.detail_id,
        "query_month": ride.query_month,
        "source": ride.source.value,
        "start_time": iso(ride.started_at),
        "end_time": iso(ride.ended_at),
        "distance_m": ride.distance_m,
        "duration_s": ride.duration_s,
        "duration_h": DurationConverter.convert(
            ride.duration_s, UnitOfTime.SECONDS, UnitOfTime.HOURS
        )
        if ride.duration_s is not None
        else None,
        "max_speed_m_s": ride.server_max_speed_m_s,
        "average_speed_m_s": (
            None if "duration_time_difference" in ride.issues else ride.average_speed_m_s
        ),
        "energy_raw": ride.energy_raw,
        "energy_wh": ride.energy_raw,
        "energy_intensity_wh_per_km": energy_statistics(
            ride.distance_m / 1000 if ride.distance_m is not None else None,
            ride.energy_raw,
            basis="ride_metrics",
        )["energy_intensity_wh_per_km"],
        "energy_unit": "Wh",
        "energy_unit_evidence": "maintainer_confirmed",
        "used_electricity_raw": ride.used_electricity_raw,
        "server_average_speed_raw": ride.server_average_speed_raw,
        "raw_units": "unknown",
        "parser_contract": ride.parser_contract,
        "precision": dict(ride.precision),
        "field_provenance": dict(ride.field_provenance),
        "field_states": {name: state.value for name, state in ride.field_states},
        "field_sources": dict(ride.field_sources),
        "detail_field_states": {name: state.value for name, state in ride.detail_field_states},
        "warnings": list(ride.issues),
        "speed_samples": [
            {"sequence": sample.sequence, "speed_raw": sample.raw, "unit": "unknown"}
            for sample in ride.speed_samples
        ],
        "distance_samples": [
            {
                "sequence": point.sequence,
                "distance_delta_raw": point.distance_delta_raw,
                "unit": "unknown",
            }
            for point in ride.track_points
            if point.distance_delta_raw is not None
        ],
        "track_summary": {
            "returned": len(ride.track_points),
            "total_known": ride.total_track_points,
            "truncated": ride.track_truncated,
            "coordinate_system": "unknown",
            "geometry_kind": ride.track_quality.kind.value,
            "field_state": ride.track_quality.field_state.value,
            "valid_points": ride.track_quality.valid_point_count,
            "invalid_points": ride.track_quality.invalid_point_count,
            "consecutive_duplicates": ride.track_quality.consecutive_duplicate_count,
            "scan_complete": ride.track_quality.scan_complete,
            "server_simplified": ride.track_quality.server_simplified,
            "server_window_days": ride.track_quality.server_window_days,
            "selection": ride.geometry_selection,
            "offset": ride.track_offset,
            "limit": ride.track_limit,
            "next_offset": ride.track_offset + ride.track_limit
            if ride.total_track_points is not None
            and ride.track_offset + ride.track_limit < ride.total_track_points
            else None,
        },
    }
    if include_track:
        result["coordinate_system"] = "unknown"
        result["track"] = [
            {
                "latitude": point.latitude,
                "longitude": point.longitude,
                "sequence": point.sequence,
                "speed_raw": point.speed_raw,
                "distance_delta_raw": point.distance_delta_raw,
                "raw_units": "unknown",
            }
            for point in ride.track_points
        ]
        result["track_pagination"] = {
            "returned": len(ride.track_points),
            "total_known": ride.total_track_points,
            "truncated": ride.track_truncated,
            "offset": ride.track_offset,
            "next_offset": ride.track_offset + ride.track_limit
            if ride.total_track_points is not None
            and ride.track_offset + ride.track_limit < ride.total_track_points
            else None,
        }
    return result


def month_data(record: RawRecord) -> TravelMonth:
    assert record.query_month is not None
    return adapters.travel(record.payload(), record.query_month)


def month_response(travel: TravelMonth) -> dict[str, Any]:
    """Small aggregates plus a bounded daily series, never historical state."""
    summary = travel.summary
    assert summary is not None
    return {
        "month_mileage_km": summary.mileage_km,
        "month_energy_raw": summary.energy_wh,
        "month_energy_wh": summary.energy_wh,
        "month_energy_unit": "Wh",
        "energy_unit_evidence": "maintainer_confirmed",
        "month_ride_count": summary.ride_count,
        "month_duration_s": summary.duration_s,
        "daily_mileage": [
            {"date": point.day.isoformat(), "distance_km": point.distance_km}
            for point in summary.daily_mileage
        ],
        "daily_mileage_status": summary.chart_status,
        "statistics": {
            "server_month": energy_statistics(
                summary.mileage_km, summary.energy_wh, basis="server_month_summary"
            ),
            "returned_rides": returned_statistics(travel.rides),
        },
        "coverage": {
            "reported_count": summary.ride_count,
            "returned_count": summary.returned_count,
            "unique_ride_count": summary.unique_ride_count,
            "fraction": summary.coverage,
            "list_complete": summary.list_complete,
            "returned_distance_m": summary.returned_distance_m,
            "returned_duration_s": summary.returned_duration_s,
            "returned_energy_wh": summary.returned_energy_wh,
        },
    }


def detail_context(detail: RideDetail) -> dict[str, Any]:
    return {
        "requested_detail_id": detail.requested_detail_id,
        "query_month": detail.query_month,
        "received_at": iso(detail.received_at),
        "backend_version": detail.backend_version,
        "endpoint_version": detail.endpoint_version,
        "source_mode": detail.source_mode,
        "archive_revision": detail.archive_revision,
        "scalar_revision": detail.scalar_revision,
        "scalar_observed_at": iso(detail.scalar_observed_at),
        "geometry_received_at": iso(detail.geometry_received_at),
        "geometry_version": detail.geometry_version,
        "mixed_geometry_revision": detail.mixed_geometry_revision,
        "local_integrity": (
            {
                "partial": bool(detail.local_payload_faults),
                "faults": list(detail.local_payload_faults),
                "latest_payload_available": detail.latest_payload_available,
                "selected_geometry_available": detail.selected_geometry_available,
                "payload_evidence_source": detail.payload_evidence_source,
                "geometry_evidence_source": detail.geometry_evidence_source,
                "scalar_source": "normalized_archive_index",
            }
            if detail.source_mode == "ride_archive"
            else None
        ),
    }


async def cached_detail(
    co: NinebotCoordinator,
    sn: str,
    ride_id: str,
    month: str | None,
    max_points: int,
    offset: int = 0,
) -> tuple[RideDetail, RawRecord] | None:
    if not co.statistics.archive_ready:
        return None
    generation, ownership = co._generation, co._ownership.get(sn, 0)
    try:
        found = await co.statistics.archive.async_private_detail(
            sn,
            ride_id,
            max_points=max_points,
            point_offset=offset,
            allow_partial=True,
            guard=lambda: (
                co.local_vehicle_available(sn)
                and generation == co._generation
                and ownership == co._ownership.get(sn, 0)
            ),
        )
    except ArchiveError as err:
        co.statistics.record_error(err)
        raise validation_error(
            "history_object_corrupt" if err.kind is ArchiveFailure.OBJECT else "query_unavailable"
        ) from err
    if found is None:
        return None
    if month is not None and found.ride.query_month != month:
        raise validation_error("query_ride")
    if found.faults:
        co.statistics.record_error(ArchiveError(ArchiveFailure.OBJECT))
    evidence = found.latest or found.geometry
    geometry_evidence = found.geometry or found.latest
    assert evidence is not None and geometry_evidence is not None
    return RideDetail(
        found.ride.detail_id or ride_id,
        found.ride.query_month,
        evidence.received_at,
        found.ride,
        evidence.backend_version,
        evidence.endpoint_version,
        source_mode="ride_archive",
        archive_revision=found.revision,
        scalar_revision=found.scalar_revision,
        scalar_observed_at=found.scalar_observed_at,
        geometry_received_at=geometry_evidence.received_at,
        mixed_geometry_revision=found.latest_hash != found.geometry_hash,
        local_payload_faults=found.faults,
        latest_payload_available=found.latest is not None,
        selected_geometry_available=found.geometry is not None,
        payload_evidence_source=(
            "latest_payload" if found.latest is not None else "selected_geometry"
        ),
        geometry_evidence_source=found.geometry_source,
        geometry_version=hashlib.sha256(
            repr(
                (
                    found.geometry_hash if found.geometry is not None else found.latest_hash,
                    found.geometry_source,
                    found.ride.query_month,
                    found.ride.parser_contract,
                    geometry_evidence.backend_version,
                    geometry_evidence.endpoint_version,
                )
            ).encode()
        ).hexdigest(),
    ), evidence


async def detail_ride(
    hass: HomeAssistant,
    co: NinebotCoordinator,
    sn: str,
    summary: Ride,
    max_points: int,
    *,
    refresh: bool = False,
    offset: int = 0,
) -> tuple[RideDetail, RawRecord]:
    if not refresh and summary.ride_id is not None:
        local = await cached_detail(
            co, sn, summary.ride_id, summary.query_month, max_points, offset
        )
        if local is not None:
            return local
    if not co.fresh(sn, "profile"):
        raise validation_error("query_unavailable")
    if summary.detail_id is None:
        raise validation_error("query_ride")
    record = await co.async_query_detail(
        sn, summary.detail_id, summary.query_month, refresh=refresh
    )
    reference = co.raw.reference(
        Endpoint.TRIP_DETAIL,
        sn,
        summary.detail_id,
        now=dt_util.utcnow(),
        query_month=summary.query_month,
    )
    ride = await hass.async_add_executor_job(detail_data, record, summary, max_points, offset)
    if reference is not None and co.raw.resolve(reference, now=dt_util.utcnow()) is not record:
        reference = None
    await co.statistics.async_record_detail(
        sn,
        ride,
        record.received_at,
        lambda: (
            co.local_vehicle_available(sn)
            and co.fresh(sn, "profile")
            and co.raw.resolve(reference, now=dt_util.utcnow()) is record
            if reference is not None
            else False
        ),
        raw=record,
    )
    return RideDetail(
        summary.detail_id,
        summary.query_month,
        record.received_at,
        ride,
        record.backend_version,
        record.endpoint_version,
        reference,
    ), record


def detail_data(record: RawRecord, summary: Ride, max_points: int, offset: int = 0) -> Ride:
    """Decode and normalize bounded raw JSON away from the event loop."""
    if record.endpoint is not Endpoint.TRIP_DETAIL or record.query_month != summary.query_month:
        raise NinebotError(ErrorKind.PROTOCOL)
    detail = parse_ride(
        record.payload(),
        summary.query_month,
        source=Endpoint.TRIP_DETAIL,
        max_points=max_points,
        point_offset=offset,
    )
    # The observed detail lacks an ID. Check available timestamps rather than
    # merging a demonstrably different trip into a legitimate month index.
    if not any((detail.started_at, detail.ended_at, detail.distance_m, detail.duration_s)):
        raise NinebotError(ErrorKind.PROTOCOL)
    for field in ("started_at", "ended_at"):
        before, after = getattr(summary, field), getattr(detail, field)
        if before is not None and after is not None and before != after:
            growing = (
                field == "ended_at"
                and detail.started_at is not None
                and detail.started_at == summary.started_at
                and after > before
                and detail.duration_s is not None
                and abs((after - detail.started_at).total_seconds() - detail.duration_s) <= 1
            )
            if not growing:
                raise NinebotError(ErrorKind.PROTOCOL)
    return merge_detail(summary, detail)


@callback
def assert_query_scope(
    hass: HomeAssistant,
    device_id: str,
    entry_id: str,
    sn: str,
    include_track: bool,
    *,
    require_live: bool = True,
) -> None:
    """Do not return in-flight data after unload, device removal or ownership change."""
    entry, current_sn = resolve_vehicle(hass, device_id, require_live=require_live)
    if entry.entry_id != entry_id or current_sn != sn:
        raise validation_error("query_device")
    if include_track and entry.options.get(CONF_COORDINATES, DEFAULT_COORDINATES) is not True:
        raise validation_error("query_coordinates")


async def async_query(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    require_live = call.data.get("refresh", False)
    local_only = call.data.get("local_only", False)
    if local_only and require_live:
        raise validation_error("query_local_refresh")
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=require_live)
    co = entry.runtime_data.coordinator
    generation, ownership = co._generation, co._ownership.get(sn, 0)
    include_track = call.data["include_track"]
    await async_check_history_access(hass, call, entry.entry_id, include_track=include_track)
    if include_track and entry.options.get(CONF_COORDINATES, DEFAULT_COORDINATES) is not True:
        raise validation_error("query_coordinates")
    is_list = call.service == "get_trips"
    if is_list:
        if call.data["include_detail"] and call.data["limit"] > MAX_DETAIL_QUERIES:
            raise validation_error("query_detail_limit")
        if include_track and not call.data["include_detail"]:
            raise validation_error("query_track_detail")
        month = call.data["month"]
    else:
        month = call.data.get("query_month", adapters.month_at(dt_util.utcnow()))
    local = None
    if local_only and not co.statistics.archive_ready:
        raise validation_error("query_unavailable")
    if not is_list and not require_live:
        local = await cached_detail(
            co,
            sn,
            call.data["ride_id"],
            call.data.get("query_month"),
            call.data["max_points"],
            call.data["point_offset"],
        )
    if local is not None:
        detail, record = local
        await async_check_history_access(hass, call, entry.entry_id, include_track=include_track)
        assert_query_scope(
            hass, call.data["device_id"], entry.entry_id, sn, include_track, require_live=False
        )
        if generation != co._generation or ownership != co._ownership.get(sn, 0):
            raise validation_error("query_unavailable")
        return {
            "schema_version": 2,
            "query_month": detail.query_month,
            "received_at": iso(record.received_at),
            "source": "ninecli",
            "source_mode": "ride_archive",
            "backend_version": record.backend_version,
            "ride": {**ride_response(detail.ride, include_track), "detail_saved": True},
            "detail_context": detail_context(detail),
        }
    if local_only:
        # A map may request many chunks. Missing evidence must never silently
        # trigger month discovery or a cloud detail download on its behalf.
        raise validation_error("query_detail_not_recorded")
    try:
        summary = None
        if not is_list and co.statistics.archive_ready:
            summary = await co.statistics.archive.async_detail_summary(
                sn,
                call.data["ride_id"],
                month,
                guard=lambda: (
                    co.local_vehicle_available(sn)
                    and generation == co._generation
                    and ownership == co._ownership.get(sn, 0)
                ),
            )
        if is_list or summary is None:
            observation = await co.async_month_observation(
                sn, month, prefer_local=not require_live, refresh=require_live
            )
            travel = observation.travel
            rides = travel.rides
        else:
            rides = (summary,)
        if is_list:
            # Stable local order when verified times exist; retain original order
            # for rows without times rather than inventing server ordering.
            rides = tuple(
                sorted(
                    rides,
                    key=lambda ride: iso(ride.ended_at or ride.started_at) or "",
                    reverse=True,
                )
            )
            page, limit = call.data["page"], call.data["limit"]
            start = (page - 1) * limit
            selected = rides[start : start + limit]
            contexts = {}
            if call.data["include_detail"]:
                # Serial backend and explicit <=5 fanout; no background downloads.
                enriched = []
                for summary in selected:
                    if (
                        summary.ride_id is None
                        or sum(ride.ride_id == summary.ride_id for ride in rides) != 1
                    ):
                        raise validation_error("query_ride")
                    detail, _ = await detail_ride(hass, co, sn, summary, 500, refresh=require_live)
                    enriched.append(detail.ride)
                    contexts[summary.ride_id] = detail_context(detail)
                selected = tuple(enriched)
            response = {
                "schema_version": 2,
                "query_month": month,
                "received_at": iso(observation.received_at),
                "source": "ninecli",
                "source_mode": observation.source_mode,
                "current_sample_stale": observation.current_sample_stale,
                "backend_version": observation.backend_version,
                **month_response(travel),
                "rides": [
                    {
                        **ride_response(ride, include_track),
                        **(
                            {"detail_context": contexts[ride.ride_id]}
                            if ride.ride_id in contexts
                            else {}
                        ),
                    }
                    for ride in selected
                ],
                "pagination": {
                    "page": page,
                    "limit": limit,
                    "returned": len(selected),
                    "available_in_response": len(rides),
                    "total_known": travel.reported_ride_count,
                    "has_more": start + limit < len(rides),
                    "upstream_complete": (
                        travel.summary.list_complete
                        if travel.summary and travel.summary.list_complete is not None
                        else "unknown"
                    ),
                },
                "warnings": [
                    "upstream_pagination_unverified",
                    *(travel.summary.warnings if travel.summary else ()),
                ],
            }
        else:
            matches = [ride for ride in rides if ride.ride_id == call.data["ride_id"]]
            if len(matches) != 1:
                raise validation_error("query_ride")
            detail, detail_record = await detail_ride(
                hass,
                co,
                sn,
                matches[0],
                call.data["max_points"],
                refresh=require_live,
                offset=call.data["point_offset"],
            )
            response = {
                "schema_version": 2,
                "query_month": month,
                "received_at": iso(detail_record.received_at),
                "source": "ninecli",
                "backend_version": detail_record.backend_version,
                "ride": ride_response(detail.ride, include_track),
                "source_mode": detail.source_mode,
                "detail_context": detail_context(detail),
            }
            if co.statistics.archive_ready:
                saved = await co.statistics.archive.async_saved_detail_ids(
                    sn, (call.data["ride_id"],)
                )
                response["ride"]["detail_saved"] = call.data["ride_id"] in saved
    except ArchiveError as err:
        co.statistics.record_error(err)
        raise validation_error("query_unavailable") from err
    except NinebotError as err:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key=err.kind.value) from err
    await async_check_history_access(hass, call, entry.entry_id, include_track=include_track)
    assert_query_scope(
        hass, call.data["device_id"], entry.entry_id, sn, include_track, require_live=require_live
    )
    if generation != co._generation or ownership != co._ownership.get(sn, 0):
        raise validation_error("query_unavailable")
    return response


async def async_check_history_access(
    hass: HomeAssistant,
    call: ServiceCall,
    entry_id: str,
    *,
    include_track: bool = False,
    permission: str = POLICY_READ,
) -> None:
    """Standard HA permissions, including device-scoped restricted users.

    Automations have no user context. Ordinary full readers are allowed; a
    restricted reader needs this vehicle's Calendar, and tracker for GPS.
    Owning an unrelated telemetry entity does not grant trip history access.
    """
    if call.context.user_id is None:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    check_user_history_access(
        hass, call, user, entry_id, include_track=include_track, permission=permission
    )


def check_user_history_access(
    hass: HomeAssistant,
    call: ServiceCall,
    user: User | None,
    entry_id: str,
    *,
    include_track: bool = False,
    permission: str = POLICY_READ,
) -> None:
    """Check a resolved user synchronously, also across several vehicles in one loop turn."""
    if user is None or not user.is_active:
        raise Unauthorized(context=call.context, permission=permission)
    if user.permissions.access_all_entities(permission):
        return
    rows = er.async_entries_for_device(er.async_get(hass), call.data["device_id"])
    platforms = ("calendar", "device_tracker") if include_track else ("calendar",)
    if any(
        not any(
            row.platform == DOMAIN
            and row.config_entry_id == entry_id
            and row.domain == platform
            and row.disabled_by is None
            and user.permissions.check_entity(row.entity_id, permission)
            for row in rows
        )
        for platform in platforms
    ):
        raise Unauthorized(context=call.context, permission=permission)


def action_scope_guard(
    hass: HomeAssistant, call: ServiceCall, entry: NinebotConfigEntry, sn: str, permission: str
) -> Callable[[], Awaitable[None]]:
    """Keep the original identity and recheck the HA user immediately before delivery."""
    runtime = entry.runtime_data
    co = runtime.coordinator
    generation, ownership = co._generation, co._ownership.get(sn, 0)

    async def check() -> None:
        await async_check_history_access(hass, call, entry.entry_id, permission=permission)
        assert_query_scope(
            hass, call.data["device_id"], entry.entry_id, sn, False, require_live=False
        )
        if (
            entry.runtime_data is not runtime
            or generation != co._generation
            or ownership != co._ownership.get(sn, 0)
        ):
            raise validation_error("query_unavailable")

    return check


async def async_scoped_action(
    hass: HomeAssistant,
    handler: Callable[[HomeAssistant, ServiceCall], Awaitable[dict[str, Any]]],
    call: ServiceCall,
) -> dict[str, Any]:
    """Apply the same account/device permission boundary to older Actions."""
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=False)
    permission = (
        POLICY_CONTROL
        if call.service == "sync_history"
        and call.data["operation"]
        not in {"status", "repair_status", "sync_status", "verify_status", "reconstruct_status"}
        else POLICY_READ
    )
    check = action_scope_guard(hass, call, entry, sn, permission)
    await check()
    response = await handler(hass, call)
    await check()
    return response


async def async_entity_migration(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=False)
    identities = entry.runtime_data.identities
    if identities is None:
        raise validation_error("query_unavailable")
    return identities.export(sn)


async def async_status_sensor_scope(
    hass: HomeAssistant,
    call: ServiceCall,
    key: str,
    *,
    aliases: tuple[str, ...] = (),
    match_translation_key: bool = False,
) -> tuple[NinebotConfigEntry, str]:
    """Authorize a status Action from this vehicle's corresponding sensor."""
    user_id = call.context.user_id
    user = await hass.auth.async_get_user(user_id) if user_id else None
    return status_sensor_scope(
        hass, call, user, key, aliases=aliases, match_translation_key=match_translation_key
    )


def status_sensor_scope(
    hass: HomeAssistant,
    call: ServiceCall,
    user: User | None,
    key: str,
    *,
    aliases: tuple[str, ...] = (),
    match_translation_key: bool = False,
    platform: str = "sensor",
) -> tuple[NinebotConfigEntry, str]:
    """Check the current registry and an already resolved user in the same event-loop turn."""
    if call.context.user_id and (not user or not user.is_active):
        raise Unauthorized(context=call.context, permission=POLICY_READ)
    device_id = call.data["device_id"]
    entry, sn = resolve_vehicle(hass, device_id, require_live=False)
    if user and not user.permissions.access_all_entities(POLICY_READ):
        sensor_ids = {scoped_uid(entry, sn, key)}
        sensor_ids.update(uid for alias in (key, *aliases) for uid in legacy_uids(sn, alias))
        rows = er.async_entries_for_device(er.async_get(hass), device_id)
        if not any(
            row.platform == DOMAIN
            and row.domain == platform
            and row.config_entry_id == entry.entry_id
            and row.disabled_by is None
            and (
                row.unique_id in sensor_ids
                or (match_translation_key and row.translation_key == key)
            )
            and user.permissions.check_entity(row.entity_id, POLICY_READ)
            for row in rows
        ):
            raise Unauthorized(context=call.context, permission=POLICY_READ)
    return entry, sn


async def async_check_charge_target(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Read the current main battery for an automation or a permitted HA user."""
    entry, sn = await async_status_sensor_scope(hass, call, "battery", match_translation_key=True)
    observation = entry.runtime_data.coordinator.status_observation(sn)
    target = call.data["target_percent"]
    soc = observation.battery_percent if observation else None
    gap = charge_gap_points(target, soc, observation is not None)
    state = "unavailable" if observation is None else "not_reported"
    if gap is not None:
        state = "below_target" if gap > 0 else "target_reached"
    return {
        "state": state,
        "target_percent": target,
        "battery_soc_percent": soc if gap is not None else None,
        "remaining_to_target_pp": gap,
        "received_at": iso(observation.received_at) if observation else None,
        "source": "local_status",
    }


def main_battery_scope(
    hass: HomeAssistant, call: ServiceCall, user: User | None
) -> tuple[NinebotConfigEntry, str]:
    """Check the main battery entity, including battery packs with a scoped identity."""
    return status_sensor_scope(hass, call, user, "battery", match_translation_key=True)


def precise_range_scope(
    hass: HomeAssistant, call: ServiceCall, user: User | None
) -> tuple[NinebotConfigEntry, str]:
    """Preserve the original remaining-range identity when checking read access."""
    return status_sensor_scope(hass, call, user, "endurance", aliases=("remaining_range",))


def _trip_vehicle(
    hass: HomeAssistant, call: ServiceCall, user: User | None, *, check_battery: bool
) -> tuple[NinebotCoordinator, str]:
    """Require the main battery only when the caller has requested a charge threshold."""
    entry, sn = precise_range_scope(hass, call, user)
    if check_battery:
        main_battery_scope(hass, call, user)
    return entry.runtime_data.coordinator, sn


def _trip_range_reading(
    coordinator: NinebotCoordinator, sn: str, target: int | None
) -> TripRangeReading:
    """Read the authorized fields once. A different estimate cannot stand in for precise range."""
    snapshot = coordinator.data[sn]
    observation = coordinator.status_observation(sn)
    received_at = snapshot.status_freshness.succeeded_at
    precise_range = snapshot.status.range_precise if observation else None
    if precise_range is not None:
        state = "reported"
    elif observation is not None:
        state = "not_reported"
    elif received_at is not None and not coordinator.fresh(sn, "status"):
        state = "stale"
    else:
        state = "unavailable"
    charge = None
    if target is not None:
        soc = observation.battery_percent if observation else None
        gap = charge_gap_points(target, soc, observation is not None)
        charge = ChargeThreshold(soc if gap is not None else None, gap)
    return TripRangeReading(state, precise_range, iso(received_at), charge)


def _trip_plan(call: ServiceCall) -> dict[str, Any]:
    return {
        "distance_km": call.data["distance_km"],
        "reserve_km": call.data["reserve_km"],
        **(
            {"target_percent": call.data["target_percent"]} if "target_percent" in call.data else {}
        ),
        "source": "local_status",
        "source_field": "precise_estimate_mileage",
    }


async def async_check_trip_range(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Compare a known route and reserve with a cached precise range receipt."""
    user_id = call.context.user_id
    user = await hass.auth.async_get_user(user_id) if user_id else None
    co, sn = _trip_vehicle(hass, call, user, check_battery="target_percent" in call.data)
    plan = _trip_plan(call)
    reading = _trip_range_reading(co, sn, plan.get("target_percent"))
    return {**plan, **reading.summary(), **reading.assess(plan["distance_km"], plan["reserve_km"])}


async def async_compare_trip_range(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Authorize all selected vehicles, then read the same plan in one event-loop turn."""
    user_id = call.context.user_id
    user = await hass.auth.async_get_user(user_id) if user_id else None
    return trip_range_report(hass, call, user)


def trip_range_readings(
    hass: HomeAssistant, call: ServiceCall, user: User | None, *, deduplicate: bool = False
) -> list[tuple[str, TripRangeReading]]:
    """Authorize the whole group before reading any status, including shared vehicles."""
    vehicles: dict[str, tuple[str, NinebotCoordinator]] = {}
    for device_id in call.data["device_id"]:
        scoped = ServiceCall(
            hass, DOMAIN, call.service, {"device_id": device_id}, context=call.context
        )
        co, sn = _trip_vehicle(hass, scoped, user, check_battery="target_percent" in call.data)
        # Resolve every permission first. Use the first selected account for a shared vehicle.
        vehicles.setdefault(sn, (device_id, co))
    if not deduplicate and len(call.data["device_id"]) != len(vehicles):
        raise validation_error("household_duplicate_vehicle")

    return [
        (device_id, _trip_range_reading(co, sn, call.data.get("target_percent")))
        for sn, (device_id, co) in vehicles.items()
    ]


def trip_range_report(hass: HomeAssistant, call: ServiceCall, user: User | None) -> dict[str, Any]:
    """Apply the same sensor checks and ordered status readings to an Action or map plan."""
    plan = _trip_plan(call)
    rows = [
        {
            "device_id": device_id,
            **reading.summary(),
            **reading.assess(plan["distance_km"], plan["reserve_km"]),
        }
        for device_id, reading in trip_range_readings(hass, call, user)
    ]
    known = sum(row["margin_km"] is not None for row in rows)
    within = sum(row["state"] == "within_reported_range" for row in rows)
    if "target_percent" in plan:
        matches = [row["meets_plan"] for row in rows]
        plan.update(
            matching_count=matches.count(True),
            any_meets_plan=True if any(matches) else None if None in matches else False,
        )
    return {
        **plan,
        "vehicles": rows,
        "known_count": known,
        "within_count": within,
        "any_within_range": bool(within) if within or known == len(rows) else None,
    }


@callback
def async_register_actions(hass: HomeAssistant) -> None:
    """Actions remain available in editors when no account is loaded."""
    from .charge_report import CHARGE_REPORT_SCHEMA, async_charge_report
    from .commute_calendar import CALENDAR_SCHEMA, async_calendar_summary
    from .history_actions import HISTORY_SCHEMA, async_history_query
    from .household_statistics import HOUSEHOLD_SCHEMA, async_household_statistics
    from .recorded_actions import (
        RECORDED_SCHEMA,
        TRACK_REVIEW_SCHEMA,
        async_first_ride_date,
        async_recorded_query,
    )
    from .statistics_actions import STATISTICS_SCHEMA, async_statistics_query
    from .statistics_export import IMPORT_SCHEMA, async_import_statistics
    from .sync_actions import SYNC_SCHEMA, async_sync_history

    hass.services.async_register(
        DOMAIN,
        "get_charge_report",
        partial(async_charge_report, hass),
        schema=CHARGE_REPORT_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "check_charge_target",
        partial(async_check_charge_target, hass),
        schema=vol.Schema(
            {vol.Required("device_id"): cv.string, vol.Required("target_percent"): target_percent}
        ),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "check_trip_range",
        partial(async_check_trip_range, hass),
        schema=TRIP_RANGE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "compare_trip_range",
        partial(async_compare_trip_range, hass),
        schema=COMPARE_TRIP_RANGE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        "get_first_ride_date",
        partial(async_scoped_action, hass, async_first_ride_date),
        schema=vol.Schema({vol.Required("device_id"): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_calendar_ride_summary",
        partial(async_calendar_summary, hass),
        schema=CALENDAR_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_household_statistics",
        partial(async_household_statistics, hass),
        schema=HOUSEHOLD_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_recorded_trips",
        partial(async_recorded_query, hass),
        schema=RECORDED_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        "review_track_window",
        partial(async_recorded_query, hass),
        schema=TRACK_REVIEW_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        "sync_history",
        partial(async_scoped_action, hass, async_sync_history),
        schema=SYNC_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "get_entity_migration",
        partial(async_scoped_action, hass, async_entity_migration),
        schema=vol.Schema({vol.Required("device_id"): cv.string}),
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        "import_statistics",
        partial(async_import_statistics, hass),
        schema=IMPORT_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        "get_statistics",
        partial(async_scoped_action, hass, async_statistics_query),
        schema=STATISTICS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        "get_history",
        partial(async_scoped_action, hass, async_history_query),
        schema=HISTORY_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    for name, schema in (("get_trips", TRIPS_SCHEMA), ("get_trip_detail", DETAIL_SCHEMA)):
        hass.services.async_register(
            DOMAIN,
            name,
            partial(async_query, hass),
            schema=schema,
            supports_response=SupportsResponse.ONLY,
        )
