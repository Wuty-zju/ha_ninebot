"""Bounded period responses from the existing ledger, never another history scan."""

import math
import re
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .archive_statistics import ArchiveStatisticsView, StatisticsReader
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE, DOMAIN
from .exceptions import NinebotError
from .parsing import previous_month
from .period_statistics import (
    DAY_METRICS,
    DaySummary,
    MonthRideDays,
    business_week,
    day_summary,
    measured_duration,
)
from .ride_archive import ArchiveError
from .services import assert_query_scope, query_month, resolve_vehicle, validation_error
from .statistics_store import timestamp
from .travel_statistics import energy_change, energy_statistics

MAX_STATISTICS_MONTHS = 6
STATISTICS_BASE = vol.Schema(
    {vol.Required("device_id"): cv.string, vol.Optional("include_daily", default=True): cv.boolean}
)
STATISTICS_SCHEMA = STATISTICS_BASE.extend(
    {
        vol.Optional("start_month"): query_month,
        vol.Optional("end_month"): query_month,
        vol.Optional("period"): cv.string,
        vol.Optional("compare_previous_week", default=False): cv.boolean,
        vol.Optional("include_ride_records", default=False): cv.boolean,
        vol.Optional("refresh", default=False): cv.boolean,
    }
)
UNITS = {"distance_km": "km", "energy_wh": "Wh", "ride_count": None, "duration_s": "s"}
METRICS = tuple(UNITS)


def months_between(start: str, end: str) -> tuple[str, ...]:
    count = (int(end[:4]) - int(start[:4])) * 12 + int(end[4:]) - int(start[4:]) + 1
    if not 1 <= count <= MAX_STATISTICS_MONTHS:
        raise validation_error("statistics_range")
    months = [end]
    while months[-1] != start:
        months.append(previous_month(months[-1]))
    return tuple(reversed(months))


def finite_sum(values: list[float | int | None]) -> float | int | None:
    if any(value is None for value in values):
        return None
    try:
        total = sum(value for value in values if value is not None)
        return total if math.isfinite(total) else None
    except OverflowError:
        return None


def receipt_window(period: str, today: date) -> tuple[date, date]:
    """Resolve a Shanghai calendar day or ISO week once, before reading the archive."""
    if period in ("today", "yesterday"):
        start = today if period == "today" else today - timedelta(days=1)
        return start, start
    if period in ("this_week", "last_week"):
        anchor = today - timedelta(weeks=1) if period == "last_week" else today
        return business_week(anchor, today)
    try:
        if re.fullmatch(r"20[0-9]{2}-W[0-9]{2}", period):
            monday = date.fromisoformat(period)
            if monday.year >= 2000 and monday <= today:
                return business_week(monday, today)
        else:
            dates = period.split("/", 1)
            if all(re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", value) for value in dates):
                first, last = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
                if first <= last <= today and (last - first).days < 7:
                    return first, last
    except ValueError:
        pass  # The spelling matched but the calendar date or ISO week does not exist.
    raise validation_error("statistics_period")


def _daily_row(summary: DaySummary, today: date) -> dict[str, Any]:
    return {
        "date": summary.day.isoformat(),
        **{str(field): getattr(summary, field) for field in DAY_METRICS},
        "distance_basis": summary.distance_basis,
        "ride_basis": "returned_unique_rides",
        "received_at": summary.received_at,
        "revision": summary.revision,
        "adjacent_received_at": summary.adjacent_received_at,
        "adjacent_revision": summary.adjacent_revision,
        "ride_window_complete": summary.rides_complete,
        "completeness_basis": summary.completeness_basis,
        "availability": {field: summary.reason(field) for field in DAY_METRICS},
        "period_closed": summary.day < today,
    }


def observed_ride_dates(
    store: StatisticsReader, sn: str, month: str, as_of: datetime
) -> dict[date, datetime]:
    """Retain dated positive membership even when whole-day totals are still waiting."""
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    newest: dict[str, tuple[datetime, date | None]] = {}
    for source in (previous_month(month), month):
        record = store.month(sn, source)
        if record is None or (sampled := timestamp(record.received_at)) > as_of:
            continue
        rides, complete = store.month_rides(sn, source)
        reported = set(record.returned_ids)
        for ride in rides:
            if (
                ride.source_month != source
                or (not complete and ride.ride_id not in reported)
                or not ride.ended_at
                or "ended_at" not in ride.current_fields
            ):
                continue
            ended = timestamp(ride.ended_at)
            witnessed = max(sampled, timestamp(ride.received_at))
            if ended > witnessed or witnessed > as_of:
                continue
            day = ended.astimezone(zone).date()
            existing = newest.get(ride.ride_id)
            if existing is None or witnessed > existing[0]:
                newest[ride.ride_id] = (witnessed, day)
            elif witnessed == existing[0] and existing[1] != day:
                newest[ride.ride_id] = (witnessed, None)
    days: dict[date, datetime] = {}
    for observed, end_day in newest.values():
        if end_day is not None and end_day.strftime("%Y%m") == month:
            days[end_day] = max(observed, days.get(end_day, observed))
    return days


def riding_days(rows: list[dict[str, Any]], as_of: datetime) -> dict[str, Any]:
    """Bounds on consecutive days with an ended ride, within the requested month."""
    active = idle = unknown = pending = mileage_only = 0
    confirmed_run = possible_run = longest = possible = 0
    first = last = None
    for index, row in enumerate(rows):
        count = row["ride_count"] if row["ride_window_complete"] else None
        if row["observed_ended_ride"]:
            active += 1
            confirmed_run += 1
        else:
            confirmed_run = 0
            if not row["period_closed"]:
                pending += 1
            elif count == 0:
                idle += 1
            else:
                unknown += 1
                if row["distance_km"] is not None and row["distance_km"] > 0:
                    mileage_only += 1
        possible_run = (
            0
            if not row["observed_ended_ride"] and row["period_closed"] and count == 0
            else possible_run + 1
        )
        possible = max(possible, possible_run)
        if confirmed_run > longest:
            longest = confirmed_run
            first, last = rows[index + 1 - longest]["date"], row["date"]
    observations = (
        timestamp(stamp)
        for row in rows
        for stamp in (row["received_at"], row["adjacent_received_at"], row.get("ride_observed_at"))
        if stamp
    )
    observed = max((at for at in observations if at <= as_of), default=None)
    return {
        "basis": "whole_ride_end_business_date",
        "start_date": rows[0]["date"],
        "end_date": rows[-1]["date"],
        "active_days": active,
        "idle_days": idle,
        "unknown_days": unknown,
        "pending_days": pending,
        "mileage_only_days": mileage_only,
        "longest_confirmed_days": longest,
        "longest_possible_days": possible,
        "confirmed_start": first,
        "confirmed_end": last,
        "observed_at": observed.isoformat() if observed else None,
    }


def statistics_receipt(
    store: StatisticsReader,
    sn: str,
    window: tuple[date, date],
    now: datetime,
    include_daily: bool,
) -> dict[str, Any]:
    """One to seven days from the same daily projections used by monthly responses."""
    first, last = window
    today = now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    month_windows: dict[tuple[str, str, str], MonthRideDays] = {}
    days = [
        day_summary(store, sn, first + timedelta(days=offset), now, month_windows=month_windows)
        for offset in range((last - first).days + 1)
    ]
    paired = [day for day in days if day.ride_distance_km is not None and day.energy_wh is not None]
    efficiency = energy_statistics(
        finite_sum([day.ride_distance_km for day in paired]) if paired else None,
        finite_sum([day.energy_wh for day in paired]) if paired else None,
        basis="returned_unique_rides",
    )
    return {
        "schema_version": 1,
        "source_mode": store.source_mode,
        "business_timezone": BUSINESS_TIMEZONE,
        "date_assignment": "whole_ride_end_business_date",
        "scope": {
            "start_date": first.isoformat(),
            "end_date": last.isoformat(),
            "day_count": len(days),
        },
        "units": {**UNITS, "energy_intensity_wh_per_km": "Wh/km"},
        "summary": {
            "basis": "daily_statistics",
            **{field: finite_sum([getattr(day, field) for day in days]) for field in METRICS},
            "known_days": {
                field: sum(getattr(day, field) is not None for day in days) for field in METRICS
            },
            "energy_intensity_wh_per_km": (
                efficiency["energy_intensity_wh_per_km"] if len(paired) == len(days) else None
            ),
            "energy_intensity_coverage": {"covered_days": len(paired), **efficiency},
            "distance_days_by_basis": dict(
                Counter(day.distance_basis for day in days if day.distance_km is not None)
            ),
            "closed_days": sum(day.day < today for day in days),
            "days_with_complete_ride_lists": sum(day.rides_complete for day in days),
        },
        "days": [_daily_row(day, today) for day in days] if include_daily else [],
        "warnings": ["server_daily_distance_and_ride_end_date_can_differ"],
    }


def weekly_energy_comparison(
    store: StatisticsReader,
    sn: str,
    window: tuple[date, date],
    now: datetime,
    include_daily: bool,
) -> dict[str, Any]:
    """Compare two closed Monday–Sunday periods from the same immutable local view."""
    first, last = window
    week = timedelta(days=7)
    previous = statistics_receipt(store, sn, (first - week, last - week), now, True)
    selected = statistics_receipt(store, sn, window, now, True)

    def measures(receipt: dict[str, Any]) -> dict[str, Any]:
        summary = receipt["summary"]
        paired = summary["energy_intensity_coverage"]
        observations = {
            row[key]
            for row in receipt["days"]
            for key in ("received_at", "adjacent_received_at")
            if row[key] is not None
        }
        return {
            **receipt["scope"],
            "energy_wh": summary["energy_wh"],
            "energy_known_days": summary["known_days"]["energy_wh"],
            "energy_intensity_wh_per_km": summary["energy_intensity_wh_per_km"],
            "paired_days": paired["covered_days"],
            "paired_distance_km": paired["distance_km"],
            "paired_energy_wh": paired["energy_wh"],
            "source_observations": sorted(observations),
        }

    periods = {"previous": measures(previous), "selected": measures(selected)}
    difference = {
        key: energy_change(periods["previous"][key], periods["selected"][key])
        for key in ("energy_wh", "energy_intensity_wh_per_km")
    }
    selected["comparison"] = {"periods": periods, "difference": difference}
    if not include_daily:
        selected["days"] = []
    return selected


def month_ride_records(
    store: StatisticsReader,
    sn: str,
    month: str,
    now: datetime,
    observed_after_end: bool,
) -> dict[str, Any]:
    """Records for rides listed in one source month, with an explicit observed subset."""
    record = store.month(sn, month)
    valid = record is not None and timestamp(record.received_at) <= now
    rows, complete = store.month_rides(sn, month) if valid else ((), False)
    unique = {row.ride_id: row for row in rows}
    basis = store.month_completeness_basis(sn, month) if valid else "missing_month"
    if valid and isinstance(store, ArchiveStatisticsView) and store.has_verified_pages(sn, month):
        basis = "verified_pages"
    reported = record.ride_count if valid and record else None
    exact = len(rows) == len(unique) == reported and (
        basis == "verified_pages"
        or (
            complete
            and basis == "upstream_complete"
            and record is not None
            and set(record.returned_ids) == unique.keys()
        )
    )
    # List membership and per-ride measurements can arrive in separate archive writes.
    latest = timestamp(record.received_at) if valid and record else None
    measurements = []
    for row in unique.values():
        observed = timestamp(row.received_at)
        if row.source_month == month and observed <= now:
            measurements.append((row, observed))

    metrics: dict[str, Any] = {}
    for field, unit in (("distance_m", "km"), ("duration_s", "s")):
        known = []
        for row, observed in measurements:
            value = row.distance_m if field == "distance_m" else measured_duration(row)
            if (
                field in row.current_fields
                and value is not None
                and math.isfinite(value)
                and value >= 0
            ):
                known.append(value)
                if latest is None or observed > latest:
                    latest = observed
        maximum = max(known) if known else None
        value = maximum / 1000 if maximum is not None and unit == "km" else maximum
        certified = observed_after_end and exact and len(known) == len(unique)
        metrics["distance_km" if unit == "km" else "duration_s"] = {
            "observed_max": value,
            "observed_ties": known.count(maximum) if maximum is not None else 0,
            "known_rides": len(known),
            "month_max": value if certified else None,
            "complete": certified,
        }
    return {
        "month": month,
        "basis": "reported_month_membership",
        "membership_evidence": basis,
        "membership_verified": exact,
        "observed_after_month_end": observed_after_end,
        "month_received_at": record.received_at if valid and record else None,
        "received_at": latest.isoformat() if latest else None,
        "observed_rides": len(unique),
        "reported_rides": reported,
        "metrics": metrics,
    }


def statistics_response(
    store: StatisticsReader,
    sn: str,
    months: tuple[str, ...],
    now: datetime,
    include_daily: bool,
    include_ride_records: bool = False,
) -> dict[str, Any]:
    """Atomic immutable input view; scope/basis and each metric stay explicit."""
    today = now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    month_rows: list[dict[str, Any]] = []
    day_rows: list[dict[str, Any]] = []
    for month in months:
        year, month_number = int(month[:4]), int(month[4:])
        last_day = date(year, month_number, monthrange(year, month_number)[1])
        record = store.month(sn, month)
        valid = record is not None and timestamp(record.received_at) <= now
        observed_after_end = bool(
            valid
            and record
            and timestamp(record.received_at).astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
            > last_day
        )
        values = {field: getattr(record, field) if valid else None for field in METRICS}
        month_rows.append(
            {
                "month": month,
                "basis": "server_month_summary",
                **values,
                "energy_intensity_wh_per_km": energy_statistics(
                    values["distance_km"], values["energy_wh"], basis="server_month_summary"
                )["energy_intensity_wh_per_km"],
                "received_at": record.received_at if record else None,
                "revision": record.revision if record else None,
                "backend_version": record.backend_version if record else None,
                "period_closed": last_day < today,
                "observed_after_period_end": observed_after_end,
                "list_complete": record.list_complete if valid and record else None,
                "availability": {
                    field: "available"
                    if value is not None
                    else ("not_reported" if valid else "missing_month")
                    for field, value in values.items()
                },
            }
        )
        if include_daily:
            observations = observed_ride_dates(store, sn, month, now) if len(months) == 1 else {}
            month_windows: dict[tuple[str, str, str], MonthRideDays] = {}
            for day_number in range(1, last_day.day + 1):
                day = date(year, month_number, day_number)
                if day > today:
                    break  # Future chart padding is not a known zero.
                summary = day_summary(store, sn, day, now, month_windows=month_windows)
                row = _daily_row(summary, today)
                if len(months) == 1:
                    observed = observations.get(day)
                    row["observed_ended_ride"] = observed is not None
                    row["ride_observed_at"] = observed.isoformat() if observed else None
                day_rows.append(row)
    totals = {field: finite_sum([row[field] for row in month_rows]) for field in METRICS}
    return {
        "schema_version": 1,
        "source": "ninecli",
        "source_mode": store.source_mode,
        "business_timezone": BUSINESS_TIMEZONE,
        "date_assignment": "whole_ride_end_business_date",
        "scope": {"start_month": months[0], "end_month": months[-1], "month_count": len(months)},
        "units": dict(UNITS),
        "summary": {
            "basis": "server_month_summary",
            **totals,
            "energy_intensity_wh_per_km": energy_statistics(
                totals["distance_km"], totals["energy_wh"], basis="server_month_summary"
            )["energy_intensity_wh_per_km"],
            "complete_by_metric": {field: totals[field] is not None for field in METRICS},
            "observed_after_all_period_ends": all(
                row["observed_after_period_end"] for row in month_rows
            ),
            "missing_months": [row["month"] for row in month_rows if row["received_at"] is None],
        },
        "months": month_rows,
        **({"riding_days": riding_days(day_rows, now)} if len(months) == 1 and day_rows else {}),
        **(
            {
                "ride_records": month_ride_records(
                    store, sn, months[0], now, month_rows[0]["observed_after_period_end"]
                )
            }
            if include_ride_records
            else {}
        ),
        "days": day_rows,
        "warnings": [
            "upstream_pagination_unverified",
            "no_hourly_distribution",
            "server_daily_distance_and_ride_end_date_can_differ",
        ],
    }


async def async_statistics_query(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    period = call.data.get("period")
    compare = call.data.get("compare_previous_week", False)
    records = call.data.get("include_ride_records", False)
    if records and (
        period is not None
        or call.data.get("start_month") != call.data.get("end_month")
        or call.data["refresh"]
    ):
        raise validation_error("statistics_range")
    window = None
    if compare and period is None:
        raise validation_error("statistics_period")
    if period is not None:
        if "start_month" in call.data or "end_month" in call.data or call.data["refresh"]:
            raise validation_error("statistics_period")
        today = dt_util.utcnow().astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
        window = receipt_window(period, today)
        first, last = window
        if compare:
            if first.weekday() != 0 or (last - first).days != 6 or last >= today:
                raise validation_error("statistics_period")
            first -= timedelta(days=7)
            if first.year < 2000:
                raise validation_error("statistics_period")
        months = months_between(first.strftime("%Y%m"), last.strftime("%Y%m"))
        needs_previous = first.day == 1
    else:
        if "start_month" not in call.data or "end_month" not in call.data:
            raise validation_error("statistics_range")
        months = months_between(call.data["start_month"], call.data["end_month"])
        needs_previous = call.data["include_daily"]
    entry, sn = resolve_vehicle(hass, call.data["device_id"], require_live=call.data["refresh"])
    co = entry.runtime_data.coordinator
    if not co.statistics.available:
        raise validation_error("statistics_unavailable")
    if call.data["refresh"]:
        try:
            for month in months:
                await co.async_query_month(sn, month)
        except NinebotError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key=err.kind.value
            ) from err
    # A first-of-month day can include a ride from the previous month's list.
    read_months = (previous_month(months[0]), *months) if needs_previous else months
    try:
        if records:
            view = await co.statistics.async_view(
                sn, read_months, verify_month=(months[0], dt_util.utcnow())
            )
        elif window is None and not call.data["include_daily"]:
            view = await co.statistics.async_month_summary_view(sn, read_months)
        else:
            view = await co.statistics.async_view(sn, read_months)
    except ArchiveError as err:
        co.statistics.record_error(err)
        raise validation_error("statistics_unavailable") from err
    now = dt_util.utcnow()
    if window is not None:
        project = weekly_energy_comparison if compare else statistics_receipt
        build = partial(project, view, sn, window, now, call.data["include_daily"])
    else:
        build = partial(
            statistics_response, view, sn, months, now, call.data["include_daily"], records
        )
    response = await hass.async_add_executor_job(build)
    assert_query_scope(
        hass, call.data["device_id"], entry.entry_id, sn, False, require_live=call.data["refresh"]
    )
    if call.data["refresh"]:
        # Stored day projections may change; the current travel snapshot and its
        # successful-sample clock remain intact, so this cannot replay an event.
        co.async_update_listeners()
    response["query"] = {
        "refresh_requested": call.data["refresh"],
        "max_month_queries": len(months) if call.data["refresh"] else 0,
    }
    return response
