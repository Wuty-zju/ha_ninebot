"""Read-only local date pages; opening a browser never schedules cloud queries."""

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from .archive_browse import DATE_BASES, first_observation_day, recorded_date_basis
from .archive_runtime import ArchiveStatistics
from .archive_timeline import MAX_TIMELINE_DAYS, SELECTION_BASIS
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE
from .history_actions import cursor_value
from .ride_archive import ArchiveError, ArchiveFailure
from .ride_models import Ride
from .services import (
    assert_query_scope,
    async_check_history_access,
    bounded_integer,
    iso,
    resolve_vehicle,
    ride_response,
    validation_error,
)


def business_date(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", value) is None:
        raise vol.Invalid("Use YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError as err:
        raise vol.Invalid("Invalid date") from err
    return value


RECORDED_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): str,
        vol.Required("start_date"): business_date,
        vol.Required("end_date"): business_date,
        vol.Optional("limit", default=20): partial(bounded_integer, maximum=100),
        vol.Optional("cursor"): cursor_value,
        vol.Optional("sort", default="asc"): vol.In(("asc", "desc")),
        vol.Optional("projection", default="rides"): vol.In(
            ("rides", "departure_hours", "calendar_events")
        ),
        vol.Optional("date_basis"): vol.In(DATE_BASES),
        vol.Optional("departures_only", default=False): bool,
    }
)


async def async_first_ride_date(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Calendar date of this vehicle's earliest saved, timed and finished ride."""
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=False)
    statistics = entry.runtime_data.coordinator.statistics
    if not isinstance(statistics, ArchiveStatistics) or not statistics.archive_ready:
        raise validation_error("calendar_unavailable")
    try:
        first, today = await statistics.archive.async_first_departure_date(sn, dt_util.utcnow)
    except ArchiveError as err:
        raise validation_error("calendar_unavailable") from err
    anniversary = None
    if first and today.year > first.year and (today.month, today.day) == (first.month, first.day):
        anniversary = today.year - first.year
    return {
        "source_mode": "ride_archive",
        "selection_basis": SELECTION_BASIS,
        "status": "found" if first else "no_valid_record",
        "first_departure_date": first.isoformat() if first else None,
        "as_of_date": today.isoformat(),
        "time_zone": BUSINESS_TIMEZONE,
        "anniversary_years_today": anniversary,
    }


def calendar_event(ride: Ride, archive_owner: str, vehicle: str) -> dict[str, Any]:
    """A portable event for an explicitly requested, authorized calendar export."""
    # A retained or transferred account archive keeps its owner. HA registry IDs,
    # corrected times and the query month may change during the life of a ride.
    identity = json.dumps(["ninebot-ride-calendar-v1", archive_owner, vehicle, ride.ride_id])
    uid = hashlib.sha256(identity.encode()).hexdigest()
    return {
        "calendar_uid": uid + "@ninebot.invalid",
        "start_time": iso(ride.started_at),
        "end_time": iso(ride.ended_at),
        "distance_m": ride.distance_m,
        "duration_s": ride.duration_s,
        "energy_wh": ride.energy_raw,
        "precision": {key: digits for key, digits in ride.precision if key in ("mileages", "ec")},
        "warnings": ["duration_time_difference"]
        if "duration_time_difference" in ride.issues
        else [],
    }


async def async_recorded_query(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    # Internal callers may bypass the registered service schema defaults.
    sort = call.data.get("sort", "asc")
    projection = call.data.get("projection", "rides")
    hourly = projection == "departure_hours"
    if hourly and call.data.get("date_basis") not in (None, "departure"):
        raise validation_error("departure_hour_basis")
    try:
        basis = recorded_date_basis(
            call.data.get("date_basis", "end" if projection == "calendar_events" else None),
            hourly or call.data.get("departures_only", False),
        )
    except ValueError:
        raise validation_error("recorded_range") from None
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=False)
    co = entry.runtime_data.coordinator
    generation, ownership = co._generation, co._ownership.get(sn, 0)
    await async_check_history_access(hass, call, entry.entry_id)
    statistics = co.statistics
    if not isinstance(statistics, ArchiveStatistics) or not statistics.archive_ready:
        raise validation_error("calendar_unavailable")
    start_date, end_date = (
        date.fromisoformat(call.data[key]) for key in ("start_date", "end_date")
    )
    days = (end_date - start_date).days + 1
    if not 1 <= days <= MAX_TIMELINE_DAYS:
        raise validation_error("recorded_range")
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    start = datetime.combine(start_date, time(), zone)
    end = datetime.combine(end_date + timedelta(days=1), time(), zone)
    now = dt_util.utcnow()
    cursor = None
    token = call.data.get("cursor")
    if token:
        cursor = co.recorded_cursors.get(token, now)
        if cursor is None:
            raise validation_error("history_cursor")
    try:
        page = await statistics.archive.async_recorded_page(
            sn,
            start,
            end,
            now,
            limit=call.data["limit"],
            cursor=cursor,
            sort=sort,
            date_basis=basis,
            check_departure_coverage=basis == "departure",
            check_end_coverage=projection == "calendar_events" and basis == "end",
        )
    except ValueError:
        raise validation_error("recorded_range") from None
    except ArchiveError as err:
        if err.kind is ArchiveFailure.CURSOR:
            raise validation_error("history_cursor") from None
        statistics.record_error(err)
        raise validation_error(
            "recorded_range" if err.kind is ArchiveFailure.BUDGET else "calendar_unavailable"
        ) from None
    await async_check_history_access(hass, call, entry.entry_id)
    assert_query_scope(hass, call.data["device_id"], entry.entry_id, sn, False, require_live=False)
    if generation != co._generation or ownership != co._ownership.get(sn, 0):
        raise validation_error("query_unavailable")
    months = []
    month = first_observation_day(start_date, basis).replace(day=1)
    while month <= end_date:
        months.append(month.strftime("%Y%m"))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
    stored = {row.month for row in page.months}
    missing = [month for month in months if month not in stored]
    partial_months = [row.month for row in page.months if row.list_complete is False]
    unknown_months = [row.month for row in page.months if row.list_complete is None]
    # New descending streams consume their continuation only after a successful,
    # authorized read. One busy vehicle cannot evict the other four fleet heads.
    if token and sort == "desc":
        co.recorded_cursors.discard(token)
    next_cursor = co.recorded_cursors.put(page.next_cursor, now) if page.next_cursor else None
    readings: dict[str, Any]
    if hourly:
        counts = [0] * 24
        for row in page.records:
            assert row.ride.started_at is not None  # The archive selects valid timed rides.
            counts[row.ride.started_at.astimezone(zone).hour] += 1
        readings = {"departure_hours": counts}
    elif projection == "calendar_events":
        readings = {
            "events": [
                calendar_event(row.ride, statistics.archive.owner, sn) for row in page.records
            ]
        }
    else:
        readings = {
            "rides": [
                {
                    **ride_response(row.ride),
                    "received_at": iso(row.received_at),
                    "detail_saved": row.ride.ride_id in page.saved_detail_ids,
                }
                for row in page.records
            ]
        }
    return {
        "schema_version": 1,
        "source_mode": "ride_archive",
        "sort": sort,
        "date_basis": basis,
        "revision": page.revision,
        "selection_version": page.selection_version,
        "revision_scope": "vehicle_catalog_v1" if page.selection_version else "account",
        "range": {
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "time_zone": BUSINESS_TIMEZONE,
            "as_of": cursor.as_of if cursor else iso(now),
        },
        **readings,
        "months": [
            {
                "month": row.month,
                "received_at": iso(row.received_at),
                "observed_list_complete": row.list_complete,
                "reported_count": row.reported_count,
                "returned_count": row.returned_count,
                "recorded_enumeration": {
                    "pages": row.enumeration.pages,
                    "ride_count": row.enumeration.rides,
                    "received_at": iso(row.enumeration.received_at),
                    "basis": "recorded_page_metadata_v1",
                    "raw_payload_integrity_verified": False,
                }
                if row.enumeration
                else None,
            }
            for row in page.months
        ],
        "next_cursor": next_cursor,
        "pagination": {"returned": len(page.records), "has_more": next_cursor is not None},
        "coverage": {
            "selection_basis": SELECTION_BASIS,
            "requested_months": months,
            "stored_months": sorted(stored),
            "missing_months": missing,
            "partial_months": partial_months,
            "unknown_months": unknown_months,
            "enumerated_months": [row.month for row in page.months if row.enumeration],
            "enumeration_unverified_months": [
                month
                for month in months
                if not any(row.month == month and row.enumeration for row in page.months)
            ],
            "all_observed_lists_complete": not (missing or partial_months or unknown_months),
            "upstream_history_complete": "unverified",
            "future_and_ongoing_excluded": True,
            "requires_valid_start_end": True,
            "skipped_conflicting_times_this_page": page.skipped_conflicting_times,
            **(
                {"has_unplaced_departures": page.has_unplaced_departures}
                if page.has_unplaced_departures is not None
                else {}
            ),
            **(
                {"has_unplaced_endings": page.has_unplaced_endings}
                if page.has_unplaced_endings is not None
                else {}
            ),
        },
    }
