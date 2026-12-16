"""Closed Shanghai months from archived monthly reports and dated ride records."""

import re
from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from .archive_statistics import StatisticsReader
from .const import BUSINESS_TIMEZONE
from .period_statistics import MonthRideDays, day_summary
from .services import validation_error
from .statistics_actions import METRICS, finite_sum, receipt_window
from .statistics_store import timestamp
from .travel_statistics import energy_statistics

SERVER_MONTH = "server_month_summary"
ENDED_RIDES = "whole_ride_end_business_date"
RATE = "energy_intensity_wh_per_km"


def household_window(period: str, today: date) -> tuple[date, date]:
    if period == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", period):
        first = date.fromisoformat(f"{period}-01")
        if first < today.replace(day=1):
            return first, first.replace(day=monthrange(first.year, first.month)[1])
        raise validation_error("household_period")
    return receipt_window(period, today)


def _vehicle_month(
    device_id: str, sn: str, view: StatisticsReader | None, last: date, now: datetime
) -> dict[str, Any]:
    record = view.month(sn, last.strftime("%Y%m")) if view else None
    observed = timestamp(record.received_at) if record else None
    closed = (
        observed is not None
        and observed <= now
        and observed.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date() > last
    )
    windows: dict[tuple[str, str, str], MonthRideDays] = {}
    days = (
        [
            day_summary(view, sn, last.replace(day=i), now, month_windows=windows)
            for i in range(1, last.day + 1)
        ]
        if view
        else []
    )
    fields = {
        metric: [
            getattr(day, "ride_distance_km" if metric == "distance_km" else metric) for day in days
        ]
        for metric in METRICS
    }
    pairs = [day for day in days if day.ride_distance_km is not None and day.energy_wh is not None]
    observed_dates = (
        timestamp(stamp)
        for day in days
        for stamp in (day.received_at, day.adjacent_received_at)
        if stamp
    )
    latest = max((stamp for stamp in observed_dates if stamp <= now), default=None)
    return {
        "device_id": device_id,
        "archive_available": view is not None,
        "last_observed_at": latest.isoformat() if latest else None,
        "month_observed_after_close": closed,
        "measurements_by_basis": {
            SERVER_MONTH: {key: getattr(record, key) if closed else None for key in METRICS},
            ENDED_RIDES: {
                key: finite_sum(values) if values else None for key, values in fields.items()
            },
        },
        "known_days": {key: sum(x is not None for x in values) for key, values in fields.items()},
        "paired_ride_days": {
            "days": len(pairs),
            "distance_km": finite_sum([day.ride_distance_km for day in pairs]) if pairs else None,
            "energy_wh": finite_sum([day.energy_wh for day in pairs]) if pairs else None,
        },
    }


def month_report(
    vehicles: list[tuple[str, str, StatisticsReader | None]], last: date, now: datetime
) -> dict[str, Any]:
    rows = [_vehicle_month(device, sn, view, last, now) for device, sn, view in vehicles]
    bases = (SERVER_MONTH, ENDED_RIDES)
    by_metric: dict[str, str] = {}
    totals: dict[str, float | int | None] = {}
    known: dict[str, int] = {}
    subtotals: dict[str, float | int | None] = {}
    for metric in METRICS:
        values = {b: [row["measurements_by_basis"][b][metric] for row in rows] for b in bases}
        # A household metric always uses the same assignment for every included vehicle.
        counts = {b: sum(x is not None for x in values[b]) for b in bases}
        basis = SERVER_MONTH if counts[SERVER_MONTH] >= counts[ENDED_RIDES] else ENDED_RIDES
        covered = [x for x in values[basis] if x is not None]
        by_metric[metric] = basis
        totals[metric] = finite_sum(values[basis])
        known[metric] = len(covered)
        subtotals[metric] = finite_sum(covered) if covered else None

    # Monthly fields describe the same reported month. A dated pair uses only days
    # with both ride-derived measurements, including verified idle days.
    pairs: dict[str, dict[str, tuple[int, float, float]]] = {b: {} for b in bases}
    for row in rows:
        source = row["measurements_by_basis"][SERVER_MONTH]
        if source["distance_km"] is not None and source["energy_wh"] is not None:
            pairs[SERVER_MONTH][row["device_id"]] = (
                last.day,
                source["distance_km"],
                source["energy_wh"],
            )
        ended = row["paired_ride_days"]
        if ended["distance_km"] is not None and ended["energy_wh"] is not None:
            pairs[ENDED_RIDES][row["device_id"]] = (
                ended["days"],
                ended["distance_km"],
                ended["energy_wh"],
            )
        row["measurements"] = {k: row["measurements_by_basis"][b][k] for k, b in by_metric.items()}
    basis = max(
        bases,
        key=lambda b: (
            sum(days == last.day for days, _, _ in pairs[b].values()),
            bool(pairs[b]),
        ),
    )
    selected = list(pairs[basis].values())
    full = sum(days == last.day for days, _, _ in selected)
    energy = energy_statistics(
        finite_sum([km for _, km, _ in selected]) if selected else None,
        finite_sum([wh for _, _, wh in selected]) if selected else None,
        basis=basis,
    )
    return {
        "ride_date_basis": "per_metric",
        "metric_basis": {**by_metric, RATE: basis},
        "vehicles": rows,
        "totals": {**totals, RATE: energy[RATE] if full == len(rows) else None},
        "known_vehicles": known,
        "known_subtotals": subtotals,
        "energy_intensity_coverage": {
            "vehicles_with_paired_days": full,
            "matched_vehicles": len(selected),
            "matched_device_ids": list(pairs[basis]),
            "matched_ride_days": sum(days for days, _, _ in selected)
            if basis == ENDED_RIDES
            else None,
            "ride_distance_km": energy["distance_km"],
            "ride_energy_wh": energy["energy_wh"],
            RATE: energy[RATE],
        },
    }
