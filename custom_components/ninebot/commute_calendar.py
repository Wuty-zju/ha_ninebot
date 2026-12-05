"""Match locally recorded rides to time windows on one explicitly chosen HA calendar."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .archive_browse import RecordedPage
from .archive_runtime import ArchiveStatistics
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE
from .month_summary import sum_rides
from .recorded_actions import business_date, complete_departure_evidence
from .ride_archive import MAX_DEPARTURE_PROFILE_RIDES, ArchiveError, ArchiveFailure
from .ride_models import Ride
from .services import (
    assert_query_scope,
    check_user_history_access,
    resolve_vehicle,
    validation_error,
)
from .travel_statistics import energy_statistics

MAX_CALENDAR_EVENTS = 128
CALENDAR_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): str,
        vol.Required("calendar_entity_id"): vol.All(cv.entity_id, vol.Match(r"^calendar\.")),
        vol.Optional("start_date"): business_date,
        vol.Optional("end_date"): business_date,
    }
)


@dataclass(frozen=True, slots=True)
class CalendarWindows:
    times: tuple[tuple[datetime, datetime], ...]
    all_day: int
    invalid: int


def _windows(events: list[Any], start: datetime, end: datetime) -> CalendarWindows:
    """Keep just explicit timed intervals, including original cross-boundary endpoints."""
    times = set()
    all_day = invalid = 0
    for event in events:
        if not isinstance(event, dict):
            invalid += 1
            continue
        begins, ends = event.get("start"), event.get("end")
        if (
            not isinstance(begins, str)
            or not isinstance(ends, str)
            or max(len(begins), len(ends)) > 64
        ):
            invalid += 1
            continue
        try:
            if len(begins) == len(ends) == 10:
                if date.fromisoformat(ends) <= date.fromisoformat(begins):
                    raise ValueError
                all_day += 1
                continue
            a, b = datetime.fromisoformat(begins), datetime.fromisoformat(ends)
            if a.tzinfo is None or b.tzinfo is None or a >= b:
                raise ValueError
            if a < end and b > start:
                times.add((a.astimezone(UTC), b.astimezone(UTC)))
        except (ValueError, OverflowError):
            invalid += 1
    return CalendarWindows(tuple(sorted(times)), all_day, invalid)


def _range(data: Any, today: date) -> tuple[date, date]:
    if "start_date" not in data and "end_date" not in data:
        monday = today - timedelta(days=today.weekday() + 7)
        return monday, monday + timedelta(days=6)
    if "start_date" not in data or "end_date" not in data:
        raise validation_error("calendar_summary_dates")
    start, end = (date.fromisoformat(data[key]) for key in ("start_date", "end_date"))
    if not 0 <= (end - start).days < 7 or end >= today:
        raise validation_error("calendar_summary_dates")
    return start, end


def _metrics(rides: tuple[Ride, ...]) -> dict[str, Any]:
    distance_m = sum_rides(rides, "distance_m")
    energy_wh = sum_rides(rides, "energy_raw")
    distance_km = distance_m / 1000 if distance_m is not None else None
    measured = {
        "distance_km": sum(ride.distance_m is not None for ride in rides),
        "energy_wh": sum(ride.energy_raw is not None for ride in rides),
        "duration_s": sum(
            ride.duration_s is not None and "duration_time_difference" not in ride.issues
            for ride in rides
        ),
    }
    return {
        "distance_km": distance_km,
        "energy_wh": energy_wh,
        "duration_s": sum_rides(rides, "duration_s")
        if measured["duration_s"] == len(rides)
        else None,
        "energy_intensity_wh_per_km": energy_statistics(
            distance_km, energy_wh, basis="calendar_matches"
        )["energy_intensity_wh_per_km"],
        "measured_rides": measured,
    }


def calendar_summary(page: RecordedPage, windows: CalendarWindows, covered: bool) -> dict[str, Any]:
    if page.next_cursor:
        return {"status": "range_too_large"}
    if not page.records and not covered:
        return {"status": "insufficient_evidence"}
    matches = []
    boundary = 0
    for row in page.records:
        ride = row.ride
        begins, ends = ride.started_at, ride.ended_at
        assert begins is not None and ends is not None  # Selected by the timed archive query.
        if any(a <= begins and ends <= b for a, b in windows.times):
            matches.append(ride)
        elif any(a < ends and begins < b for a, b in windows.times):
            boundary += 1
    full = covered and windows.invalid == 0
    return {
        "status": "observed" if full else "partial",
        "matched_rides": len(matches),
        "overlap_only_rides": boundary,
        "metrics": _metrics(tuple(matches)) if matches or full else None,
    }


async def async_calendar_summary(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    device_id = call.data["device_id"]
    calendar_id = call.data["calendar_entity_id"]
    entry, sn = resolve_vehicle(hass, device_id, require_live=False)
    runtime = entry.runtime_data
    co = runtime.coordinator
    generation, owner = co._generation, co._ownership.get(sn, 0)
    registry = er.async_get(hass)

    def calendar_owner() -> tuple[str, str | None] | None:
        row = registry.async_get(calendar_id)
        return (row.id, row.config_entry_id) if row is not None else None

    calendar_identity = calendar_owner()

    def calendar_available() -> bool:
        state = hass.states.get(calendar_id)
        return state is not None and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)

    async def check_access() -> None:
        # Resolve both grants together so neither can change between the final checks.
        if user_id := call.context.user_id:
            user = await hass.auth.async_get_user(user_id)
            check_user_history_access(hass, call, user, entry.entry_id)
            assert user is not None  # An inactive or missing user was denied above.
            for permission in (POLICY_READ, POLICY_CONTROL):
                if not user.permissions.check_entity(calendar_id, permission):
                    raise Unauthorized(context=call.context, permission=permission)
        assert_query_scope(hass, device_id, entry.entry_id, sn, False, require_live=False)
        if (
            entry.runtime_data is not runtime
            or generation != co._generation
            or owner != co._ownership.get(sn, 0)
            or calendar_owner() != calendar_identity
        ):
            raise validation_error("query_unavailable")

    await check_access()
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    now = dt_util.utcnow()
    first, last = _range(call.data, now.astimezone(zone).date())
    start = datetime.combine(first, time.min, zone)
    end = datetime.combine(last + timedelta(days=1), time.min, zone)
    report = {
        "source": "calendar_and_local_ride_archive",
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "time_zone": BUSINESS_TIMEZONE,
        "date_basis": "departure",
    }
    if not calendar_available():
        return {**report, "status": "calendar_unavailable"}
    try:
        response = await hass.services.async_call(
            "calendar",
            "get_events",
            {
                "entity_id": calendar_id,
                "start_date_time": start.isoformat(),
                "end_date_time": end.isoformat(),
            },
            blocking=True,
            return_response=True,
            context=call.context,
        )
    except Unauthorized:
        raise
    except HomeAssistantError:
        await check_access()
        return {**report, "status": "calendar_unavailable"}
    await check_access()
    if not calendar_available():
        return {**report, "status": "calendar_unavailable"}
    entry_events = response.get(calendar_id) if isinstance(response, dict) else None
    events = entry_events.get("events") if isinstance(entry_events, dict) else None
    if not isinstance(events, list):
        return {**report, "status": "calendar_unavailable"}
    if len(events) > MAX_CALENDAR_EVENTS:
        return {**report, "status": "calendar_too_large"}
    windows = _windows(events, start, end)
    del response, entry_events, events
    counts = {
        "timed_windows": len(windows.times),
        "all_day_ignored": windows.all_day,
        "invalid_events": windows.invalid,
    }
    if not windows.times:
        return {
            **report,
            **counts,
            "status": "calendar_incomplete" if windows.invalid else "no_timed_windows",
        }

    statistics = co.statistics
    if not isinstance(statistics, ArchiveStatistics) or not statistics.archive_ready:
        return {**report, **counts, "status": "archive_unavailable"}
    try:
        page = await statistics.archive.async_recorded_page(
            sn,
            start,
            end,
            now,
            limit=MAX_DEPARTURE_PROFILE_RIDES,
            date_basis="departure",
            departure_profile=True,
        )
    except ArchiveError as err:
        await check_access()
        if err.kind is ArchiveFailure.BUDGET:
            return {**report, **counts, "status": "range_too_large"}
        statistics.record_error(err)
        return {**report, **counts, "status": "archive_unavailable"}
    await check_access()
    if not calendar_available():
        return {**report, "status": "calendar_unavailable"}
    months = list(dict.fromkeys((first.strftime("%Y%m"), last.strftime("%Y%m"))))
    covered = complete_departure_evidence(page, last, months, now, zone)
    result = {**report, **counts, **calendar_summary(page, windows, covered)}
    if page.next_cursor or not any(a <= start < b for a, b in windows.times):
        return result

    # One indexed instant is enough because the qualifying window contains start.
    boundary_page = None
    error = None
    try:
        boundary_page = await statistics.archive.async_recorded_page(
            sn, start, start + timedelta(microseconds=1), now, date_basis="overlap"
        )
    except ArchiveError as err:
        error = err
    await check_access()
    if not calendar_available():
        return {**report, "status": "calendar_unavailable"}
    if error is not None:
        statistics.record_error(error)

    observed = 0
    if boundary_page is not None and boundary_page.revision == page.revision:
        observed = sum(
            (begins := row.ride.started_at) is not None
            and (ends := row.ride.ended_at) is not None
            and begins < start < ends
            for row in boundary_page.records
        )
    result["rides_in_progress_at_start"] = {
        "status": "partial" if observed else "insufficient_evidence",
        "observed_rides": observed or None,
    }
    return result
