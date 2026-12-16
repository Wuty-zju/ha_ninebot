"""Local ride reports and the explicitly requested track reminder."""

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from .archive_browse import (
    DATE_BASES,
    RecordedCursor,
    RecordedPage,
    first_observation_day,
    recorded_date_basis,
)
from .archive_runtime import ArchiveStatistics
from .archive_timeline import MAX_TIMELINE_DAYS, SELECTION_BASIS
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE
from .history_actions import cursor_value
from .ride_archive import MAX_DEPARTURE_PROFILE_RIDES, ArchiveError, ArchiveFailure
from .ride_models import Ride
from .services import (
    action_scope_guard,
    bounded_integer,
    iso,
    resolve_vehicle,
    ride_response,
    validation_error,
)
from .track_reminders import async_check_reminder_access, async_remind
from .track_review import MAX_REVIEW_DAYS, PRESERVATION_AGE, TrackReview, async_review, track_state

MAX_DEPARTURE_PROFILE_DAYS = 31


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
            (
                "rides",
                "departure_hours",
                "departure_profile",
                "calendar_events",
                "track_availability",
            )
        ),
        vol.Optional("date_basis"): vol.In(DATE_BASES),
        vol.Optional("departures_only", default=False): bool,
    }
)


TRACK_REVIEW_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): str,
        vol.Required("start_date"): business_date,
        vol.Required("end_date"): business_date,
        vol.Optional("limit", default=100): partial(bounded_integer, maximum=100),
        vol.Optional("sort", default="asc"): vol.In(("asc", "desc")),
        vol.Optional("notify", default=False): bool,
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


def _hour_counts(page: RecordedPage, zone: ZoneInfo) -> list[int]:
    counts = [0] * 24
    for row in page.records:
        assert row.ride.started_at is not None  # The archive selects valid timed rides.
        counts[row.ride.started_at.astimezone(zone).hour] += 1
    return counts


def complete_departure_evidence(
    page: RecordedPage, end_date: date, expected_months: list[str], now: datetime, zone: ZoneInfo
) -> bool:
    """Every requested month has a closed receipt and every departure can be placed."""
    # For each month, a full list needs to be observed after its last selected
    # Shanghai date. A later month already proves that date has closed.
    return (
        set(expected_months) == {row.month for row in page.months}
        and page.has_unplaced_departures is False
        and page.skipped_conflicting_times == 0
        and all(
            row.list_complete is True
            and row.received_at <= now
            and (
                (receipt := row.received_at.astimezone(zone).date()) > end_date
                or receipt.strftime("%Y%m") > row.month
            )
            for row in page.months
        )
    )


def _departure_profile(
    page: RecordedPage,
    start_date: date,
    end_date: date,
    expected_months: list[str],
    now: datetime,
    zone: ZoneInfo,
) -> dict[str, Any]:
    report = {
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "time_zone": BUSINESS_TIMEZONE,
    }
    if page.next_cursor:
        return {**report, "status": "range_too_large"}

    covered = complete_departure_evidence(page, end_date, expected_months, now, zone)
    if not covered and not page.records:
        return {**report, "status": "insufficient_evidence"}

    counts = _hour_counts(page, zone)
    peak = max(counts)
    return {
        **report,
        "status": "observed" if covered else "partial",
        "observed_rides": len(page.records),
        "departure_hours": counts,
        "peak_hours": [hour for hour, count in enumerate(counts) if count == peak and count > 0],
    }


def _track_availability(page: RecordedPage) -> dict[str, Any]:
    """Describe only the saved geometry of this page, without returning positions."""
    statuses = page.track_status
    if statuses is None:
        raise validation_error("calendar_unavailable")
    rides: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for row in page.records:
        ride = row.ride
        if ride.ride_id is None or (status := statuses.get(ride.ride_id)) is None:
            raise validation_error("calendar_unavailable")
        kind = status.geometry_kind
        availability = track_state(status)
        counts[availability] = counts.get(availability, 0) + 1
        rides.append(
            {
                "ride_id": ride.ride_id,
                "query_month": ride.query_month,
                "ended_at": iso(ride.ended_at),
                "status": availability,
                "detail_saved": status.detail_saved,
                "has_list_detail_reference": ride.detail_id is not None,
                "geometry_kind": kind.value if kind is not None else None,
                "latest_kind": status.latest_kind.value if status.latest_kind is not None else None,
                "latest_simplified": status.latest_simplified,
                "valid_points": status.valid_points,
                "invalid_points": status.invalid_points,
                "scan_complete": status.scan_complete,
            }
        )
    return {"track_availability": rides, "counts_on_page": counts}


async def async_recorded_query(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    # Internal callers may bypass the registered service schema defaults.
    sort = call.data.get("sort", "asc")
    window = call.service == "review_track_window"
    notify = window and call.data.get("notify") is True
    projection = "track_availability" if window else call.data.get("projection", "rides")
    track_status = projection == "track_availability"
    profile = projection == "departure_profile"
    hourly = projection in ("departure_hours", "departure_profile")
    if hourly and call.data.get("date_basis") not in (None, "departure"):
        raise validation_error("departure_hour_basis")
    try:
        basis = recorded_date_basis(
            call.data.get(
                "date_basis", "end" if projection == "calendar_events" or track_status else None
            ),
            hourly or call.data.get("departures_only", False),
        )
    except ValueError:
        raise validation_error("recorded_range") from None
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=False)
    co = entry.runtime_data.coordinator
    check = action_scope_guard(hass, call, entry, sn, POLICY_READ)

    async def validate() -> None:
        if notify:
            await async_check_reminder_access(hass, call)
        await check()

    await validate()
    statistics = co.statistics
    if not isinstance(statistics, ArchiveStatistics) or not statistics.archive_ready:
        raise validation_error("calendar_unavailable")
    start_date, end_date = (
        date.fromisoformat(call.data[key]) for key in ("start_date", "end_date")
    )
    days = (end_date - start_date).days + 1
    max_days = MAX_DEPARTURE_PROFILE_DAYS if profile else MAX_TIMELINE_DAYS
    range_error = "departure_profile_range" if profile else "recorded_range"
    if window:
        max_days, range_error = MAX_REVIEW_DAYS, "track_review_range"
    if not 1 <= days <= max_days:
        raise validation_error(range_error)
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    start = datetime.combine(start_date, time(), zone)
    end = datetime.combine(end_date + timedelta(days=1), time(), zone)
    now = dt_util.utcnow()
    oldest = now.astimezone(zone).date() - timedelta(days=PRESERVATION_AGE)
    if notify and not oldest <= start_date <= end_date < oldest + timedelta(days=MAX_REVIEW_DAYS):
        raise validation_error(range_error)
    if profile and end > now:
        raise validation_error(range_error)
    cursor = None
    token = call.data.get("cursor")
    if token:
        if profile:
            raise validation_error("history_cursor")
        cursor = co.recorded_cursors.get(token, now)
        if cursor is None:
            raise validation_error("history_cursor")
    months = []
    month = first_observation_day(start_date, basis).replace(day=1)
    while month <= end_date:
        months.append(month.strftime("%Y%m"))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)

    async def read(after: RecordedCursor | None, limit: int) -> RecordedPage:
        return await statistics.archive.async_recorded_page(
            sn,
            start,
            end,
            now,
            limit=limit,
            cursor=after,
            sort=sort,
            date_basis=basis,
            check_departure_coverage=basis == "departure",
            check_end_coverage=(projection == "calendar_events" or track_status) and basis == "end",
            include_track_status=track_status,
            departure_profile=profile,
        )

    review: TrackReview | None = None
    notice: dict[str, Any] | None = None

    async def scan() -> TrackReview:
        return await async_review(
            read, validate, limit=call.data["limit"], months=months, end_date=end_date, now=now
        )

    try:
        if notify:
            # Concurrent runs of two scripts must not both announce the same ride.
            async with entry.runtime_data.track_review_lock:
                await validate()
                review = await scan()
                notice = await async_remind(hass, entry.entry_id, sn, review, oldest, validate)
                page = review.first
        elif window:
            review = await scan()
            page = review.first
        else:
            page = await read(
                cursor, MAX_DEPARTURE_PROFILE_RIDES if profile else call.data["limit"]
            )
    except ValueError:
        raise validation_error(range_error) from None
    except ArchiveError as err:
        if err.kind is ArchiveFailure.CURSOR:
            raise validation_error("history_cursor") from None
        statistics.record_error(err)
        raise validation_error(
            range_error if err.kind is ArchiveFailure.BUDGET else "calendar_unavailable"
        ) from None
    await validate()
    if profile:
        return _departure_profile(page, start_date, end_date, months, now, zone)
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
        readings = {"departure_hours": _hour_counts(page, zone)}
    elif track_status:
        readings = _track_availability(page)
        if review is not None:
            readings["track_summary"] = review.summary()
        if notice is not None:
            readings["reminder"] = notice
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
