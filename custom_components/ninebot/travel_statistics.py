"""Measurements and comparisons for an explicit set of recorded rides."""

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import datetime
from fractions import Fraction
from itertools import combinations
from typing import Any

from .archive_codec import stamp
from .month_summary import sum_rides
from .parsing import number, numeric
from .ride_models import Ride


def recorded_metres(row: Mapping[str, Any]) -> Fraction | None:
    """Preserve the precision of the reported kilometres across archive conversions."""
    distance = numeric(row.get("distance_m"))
    if distance is None or distance < 0:
        return None
    precision = row.get("precision")
    digits = precision.get("mileages") if isinstance(precision, dict) else None
    if type(digits) is int and 0 <= digits <= 12:
        km = round(distance / 1000, digits)
        if math.isclose(km * 1000, distance, rel_tol=1e-15):
            return Fraction(str(km)) * 1000
    return Fraction(str(distance))


def selected_distance(rows: list[dict[str, Any]]) -> tuple[float | None, int]:
    """Return a total in km only when every selected ride has a valid distance."""
    known = [value for row in rows if (value := recorded_metres(row)) is not None]
    if not known or len(known) != len(rows):
        return None, len(known)
    return float(sum(known, Fraction(0)) / 1000), len(known)


def energy_statistics(
    distance_km: float | None, energy_wh: float | None, *, basis: str
) -> dict[str, Any]:
    distance_km = number(distance_km, 0)
    energy_wh = number(energy_wh, 0)
    intensity = None
    if distance_km is not None and energy_wh is not None and distance_km > 0:
        value = energy_wh / distance_km
        if math.isfinite(value):
            intensity = value
    return {
        "basis": basis,
        "distance_km": distance_km,
        "energy_wh": energy_wh,
        "energy_intensity_wh_per_km": intensity,
        "energy_unit_evidence": "maintainer_confirmed",
        "method": "sum_energy_wh_divided_by_sum_distance_km",
    }


def energy_change(previous: float | None, selected: float | None) -> dict[str, Any]:
    """Signed week-over-week change for two complete values in the same unit."""
    if previous is None or selected is None:
        return {"selected_minus_previous": None, "lower": None}
    if math.isclose(previous, selected, rel_tol=1e-12, abs_tol=1e-12):
        return {"selected_minus_previous": 0, "lower": "equal"}
    return {
        "selected_minus_previous": selected - previous,
        "lower": "selected" if selected < previous else "previous",
    }


def clock_overlap(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Intersect the recorded clock intervals of selected rides, in selection order."""
    intervals: list[tuple[datetime, datetime] | None] = []
    for row in rows:
        try:
            start, end = stamp(row.get("start_time")), stamp(row.get("end_time"))
        except ValueError:
            intervals.append(None)
            continue
        warnings = row.get("warnings", [])
        valid = isinstance(warnings, list) and not any(
            flag in warnings for flag in ("reversed_timestamps", "conflicting_time_representations")
        )
        intervals.append((start, end) if valid and start < end else None)
    pairs = []
    for (left, a), (right, b) in combinations(enumerate(intervals, 1), 2):
        seconds: float | None = None
        starts_at: str | None = None
        ends_at: str | None = None
        if a is not None and b is not None:
            start, end = max(a[0], b[0]), min(a[1], b[1])
            seconds = max(0.0, (end - start).total_seconds())
            if seconds:
                starts_at, ends_at = start.isoformat(), end.isoformat()
        pairs.append(
            {
                "positions": [left, right],
                "overlap_s": seconds,
                "starts_at": starts_at,
                "ends_at": ends_at,
            }
        )
    return {"basis": "recorded_start_end", "pairs": pairs}


def ride_signature(ride: Ride) -> str:
    """Compare only stable normalized metrics, not raw aliases or query month."""
    return hashlib.sha256(
        json.dumps(
            [
                ride.started_at.isoformat() if ride.started_at else None,
                ride.ended_at.isoformat() if ride.ended_at else None,
                ride.distance_m,
                ride.duration_s,
                ride.energy_raw,
                ride.server_max_speed_m_s,
            ]
        ).encode()
    ).hexdigest()


def returned_statistics(rides: tuple[Ride, ...]) -> dict[str, Any]:
    unique: dict[str, Ride] = {}
    complete = True
    for ride in rides:
        if ride.ride_id is None:
            complete = False
        elif ride.ride_id in unique:
            if ride_signature(unique[ride.ride_id]) != ride_signature(ride):
                complete = False
        else:
            unique[ride.ride_id] = ride
    selected = tuple(unique.values())
    distance = sum_rides(selected, "distance_m") if complete else None
    energy = sum_rides(selected, "energy_raw") if complete else None
    return {
        **energy_statistics(
            distance / 1000 if distance is not None else None,
            energy,
            basis="returned_unique_rides",
        ),
        "observed_row_count": len(rides),
        "unique_ride_count": len(unique),
        "identity_complete": complete,
        "metrics_complete": distance is not None and energy is not None,
        "upstream_completeness": "see_month_coverage",
    }
