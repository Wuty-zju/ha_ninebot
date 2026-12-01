"""Honest business-day projections: server chart and complete ride windows."""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from .archive_statistics import StatisticsReader
from .const import BUSINESS_TIMEZONE
from .parsing import previous_month
from .polling_policy import DAY_OBSERVATION_MAX_AGE
from .statistics_store import StoredRide, timestamp

type DayMetric = Literal[
    "distance_km", "ride_count", "duration_s", "energy_wh", "energy_intensity_wh_per_km"
]
DAY_METRICS: tuple[DayMetric, ...] = (
    "distance_km",
    "ride_count",
    "duration_s",
    "energy_wh",
    "energy_intensity_wh_per_km",
)


def business_week(anchor: date, today: date) -> tuple[date, date]:
    """A Monday-based business week, through the last day that has started."""
    monday = anchor - timedelta(days=anchor.weekday())
    return monday, min(monday + timedelta(days=6), today)


@dataclass(frozen=True)
class DaySummary:
    day: date
    distance_km: float | None = None
    ride_count: int | None = None
    duration_s: float | None = None
    energy_wh: float | None = None
    received_at: str | None = None
    revision: int | None = None
    availability: tuple[tuple[str, str], ...] = ()
    distance_basis: str = "server_daily_chart"
    rides_complete: bool = False
    adjacent_received_at: str | None = None
    adjacent_revision: int | None = None
    completeness_basis: str = "not_verified"
    energy_intensity_wh_per_km: float | None = None
    observation_state: str = "unavailable"
    ride_distance_km: float | None = None
    observed_ended_ride: bool = False

    def reason(self, metric: DayMetric) -> str:
        return dict(self.availability).get(metric, "available")


class DaySummaryCache:
    """Bounded shared views keyed by each vehicle’s immutable archive projection."""

    def __init__(self) -> None:
        self._projections: dict[str, object] = {}
        self._values: dict[tuple[object, ...], DaySummary] = {}

    def summary(
        self,
        store: StatisticsReader,
        projection: object | None,
        sn: str,
        day: date,
        now: datetime,
        *,
        allow_cached: bool = False,
    ) -> DaySummary:
        if sn not in self._projections or self._projections[sn] is not projection:
            if len(self._projections) >= 512:
                self._projections.clear()
                self._values.clear()
            self._projections[sn] = projection
            self._values = {key: value for key, value in self._values.items() if key[0] != sn}
        record = store.month(sn, day.strftime("%Y%m"))
        adjacent = store.month(sn, previous_month(day.strftime("%Y%m"))) if day.day == 1 else None
        # Values depend on receipt/freshness boundaries, not every wall-clock tick.
        # Source changes replace the immutable projection; dates distinguish rollover.
        sampled = timestamp(record.received_at) if record else None
        adjacent_sampled = timestamp(adjacent.received_at) if adjacent else None
        key = (
            sn,
            day,
            allow_cached,
            now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date(),
            sampled is not None and sampled > now,
            sampled is not None and (now - sampled).total_seconds() > DAY_OBSERVATION_MAX_AGE,
            adjacent_sampled is not None and adjacent_sampled > now,
        )
        if key not in self._values:
            if len(self._values) >= 512:
                self._values.clear()
            self._values[key] = day_summary(store, sn, day, now, allow_cached=allow_cached)
        return self._values[key]


@dataclass(frozen=True)
class MonthRideDays:
    by_day: dict[date, list[StoredRide]]
    observed_dates: set[date]
    complete: bool
    completeness_basis: str


def measured_duration(row: StoredRide) -> float | None:
    """Check a recorded duration against the same ride's measured time interval."""
    seconds = row.duration_s
    if (
        seconds is None
        or seconds < 0
        or not all(name in row.current_fields for name in ("started_at", "ended_at", "duration_s"))
    ):
        return None
    try:
        elapsed = (timestamp(row.ended_at) - timestamp(row.started_at)).total_seconds()
    except ValueError:
        return None
    return seconds if elapsed >= 0 and abs(elapsed - seconds) <= 1 else None


def _group_ride_days(
    rows: tuple[StoredRide, ...],
    complete: bool,
    basis: str,
    sampled: datetime,
    wanted: date | None,
    reported: set[tuple[str, str]] | None,
) -> MonthRideDays:
    by_day: dict[date, list[StoredRide]] = {}
    observed_dates: set[date] = set()
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    for row in rows:
        if row.ended_at is None or "ended_at" not in row.current_fields:
            complete = False
            continue
        ended = timestamp(row.ended_at)
        if ended > sampled:
            complete = False
            continue
        end_day = ended.astimezone(zone).date()
        if wanted is None or end_day == wanted:
            by_day.setdefault(end_day, []).append(row)
            if reported is None or (row.source_month, row.ride_id) in reported:
                observed_dates.add(end_day)
    return MonthRideDays(by_day, observed_dates, complete, basis)


def day_summary(
    store: StatisticsReader,
    sn: str,
    day: date,
    now: datetime,
    *,
    allow_cached: bool = False,
    month_windows: dict[tuple[str, str, str], MonthRideDays] | None = None,
) -> DaySummary:
    """Missing dates/rows are gaps; only a proven empty window means zero."""
    record = store.month(sn, day.strftime("%Y%m"))
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    business_today = now.astimezone(zone).date()
    if record is None:
        return DaySummary(
            day, availability=tuple((field, "missing_month") for field in DAY_METRICS)
        )
    sampled = timestamp(record.received_at)
    if (
        day > business_today
        or sampled > now
        or day > sampled.astimezone(zone).date()
        or (not allow_cached and day < business_today and day >= sampled.astimezone(zone).date())
        or (
            not allow_cached
            and day == business_today
            and (now - sampled).total_seconds() > DAY_OBSERVATION_MAX_AGE
        )
    ):
        return DaySummary(
            day,
            received_at=record.received_at,
            revision=record.revision,
            availability=tuple((field, "day_not_observed") for field in DAY_METRICS),
        )
    sampled_day = sampled.astimezone(zone).date()
    observation_state = (
        "awaiting_day_close"
        if day < business_today and sampled_day == day
        else "cached"
        if day == business_today and (now - sampled).total_seconds() > DAY_OBSERVATION_MAX_AGE
        else "current"
        if day == business_today
        else "reported_history"
    )
    distance = None
    if record.chart_status == "valid" and len(record.daily_distance_km) >= day.day:
        distance = record.daily_distance_km[day.day - 1]
    reasons: dict[str, str] = {
        "distance_km": "available" if distance is not None else "missing_daily_chart"
    }
    previous_record = None
    adjacent_missing = False
    # Only ordinary days share an index. The first day merges two memberships before grouping.
    key = (sn, record.month, record.received_at)
    cache = month_windows if day.day != 1 else None
    window = cache.get(key) if cache is not None else None
    if window is None:
        rows, complete = store.month_rides(sn, record.month)
        reported = (
            {(record.month, key) for key in record.returned_ids}
            if not complete or day.day == 1
            else None
        )
        completeness_basis = store.month_completeness_basis(sn, record.month)
        if day.day == 1:
            # The chosen end-date policy needs the adjacent month at rollover;
            # don't assume upstream month filtering uses an end date too.
            previous_rows, previous_complete = store.month_rides(sn, previous_month(record.month))
            previous_record = store.month(sn, previous_month(record.month))
            if (
                store.month_completeness_basis(sn, previous_month(record.month))
                == "local_reconciled"
            ):
                completeness_basis = "local_reconciled"
            adjacent_at = timestamp(previous_record.received_at) if previous_record else None
            if (
                reported is not None
                and previous_record
                and adjacent_at is not None
                and adjacent_at <= sampled
            ):
                reported.update(
                    (previous_record.month, key) for key in previous_record.returned_ids
                )
            previous_observed = False
            if previous_complete and adjacent_at is not None and adjacent_at <= now:
                adjacent_day = adjacent_at.astimezone(zone).date()
                previous_observed = adjacent_day >= day
                if adjacent_day == day and day < business_today:
                    previous_observed = allow_cached
                    if allow_cached:
                        observation_state = "awaiting_day_close"
            adjacent_missing = complete and not previous_observed
            complete = complete and previous_observed
            unique = {row.ride_id: row for row in (*previous_rows, *rows)}
            rows = tuple(unique.values())
        window = _group_ride_days(
            rows,
            complete,
            completeness_basis,
            sampled,
            None if cache is not None else day,
            reported,
        )
        if cache is not None:
            cache[key] = window
    selected = window.by_day.get(day, [])
    complete, completeness_basis = window.complete, window.completeness_basis
    count = len(selected) if complete else None
    totals: dict[str, float | None] = {}
    for field in ("distance_m", "duration_s", "energy_wh"):
        values = [getattr(row, field) for row in selected]
        valid = (
            complete
            and store.month_metric_complete(sn, record.month, field)
            and (
                day.day != 1 or store.month_metric_complete(sn, previous_month(record.month), field)
            )
            and all(field in row.current_fields for row in selected)
            and all(value is not None for value in values)
        )
        if field == "duration_s":
            valid = valid and all(measured_duration(row) is not None for row in selected)
        total = sum(value for value in values if value is not None) if valid else None
        totals[field] = total if total is None or math.isfinite(total) else None
    ride_distance_m = totals["distance_m"]
    ride_distance_km = ride_distance_m / 1000 if ride_distance_m is not None else None
    basis = "server_daily_chart"
    if distance is None and ride_distance_km is not None:
        distance = ride_distance_km
        reasons["distance_km"] = "available"
        basis = "returned_unique_rides"
    for field, value in (
        ("ride_count", count),
        ("duration_s", totals["duration_s"]),
        ("energy_wh", totals["energy_wh"]),
    ):
        reasons[field] = (
            "available"
            if value is not None
            else (
                "adjacent_month_not_observed"
                if adjacent_missing
                else "incomplete_month_list"
                if not complete
                else "missing_metric"
            )
        )
    # Never divide a server chart distance by an unrelated partial-list energy.
    energy = totals["energy_wh"]
    intensity = (
        energy / ride_distance_km
        if ride_distance_km is not None and ride_distance_km > 0 and energy is not None
        else None
    )
    if intensity is not None and not math.isfinite(intensity):
        intensity = None
    reasons["energy_intensity_wh_per_km"] = (
        "available"
        if intensity is not None
        else "zero_distance"
        if complete and ride_distance_km == 0
        else "missing_metric"
        if complete
        else "incomplete_month_list"
    )
    return DaySummary(
        day,
        distance,
        count,
        totals["duration_s"],
        totals["energy_wh"],
        record.received_at,
        record.revision,
        tuple(reasons.items()),
        basis,
        complete and observation_state != "awaiting_day_close",
        previous_record.received_at if previous_record else None,
        previous_record.revision if previous_record else None,
        completeness_basis,
        intensity,
        observation_state,
        ride_distance_km,
        day in window.observed_dates or bool(complete and selected),
    )
