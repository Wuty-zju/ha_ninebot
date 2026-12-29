"""Resolve an explicit plan from scalar archive membership, never route geometry."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .battery import TripRangeReading
from .compat import validation as vol
from .ride_models import Ride
from .ride_selection import RideSource, async_read_selection
from .services import trip_range_km
from .travel_statistics import selected_distance

ROUTE_MODES = ("continuous", "round_trip", "same_route")


class MissingDistance(Exception):
    """A requested leg has no usable local distance."""


def _check_rides(rides: Sequence[Mapping[str, str]], sources: Mapping[str, RideSource]) -> None:
    if not 1 <= len(rides) <= 5 or len(
        {(sources[r["vehicle_ref"]].sn, r["ride_id"]) for r in rides}
    ) != len(rides):
        raise vol.Invalid("Choose distinct rides")


def _distance_row(ride: Ride) -> dict[str, Any]:
    return {"distance_m": ride.distance_m, "precision": dict(ride.precision)}


@dataclass(frozen=True, slots=True)
class RouteOption:
    """A complete historical ride used as one alternative, in visible selection order."""

    position: int
    distance_km: float | None
    duration_s: float | None

    def check(self, reading: TripRangeReading, reserve: float) -> dict[str, Any]:
        return {
            "ride_position": self.position,
            "distance_km": self.distance_km,
            "duration_s": self.duration_s,
            **reading.assess(self.distance_km, reserve),
        }


async def async_route_options(
    rides: Sequence[Mapping[str, str]], sources: Mapping[str, RideSource]
) -> list[RouteOption]:
    """Keep missing readings in place. Missing identities invalidate the whole selection."""
    _check_rides(rides, sources)
    selected = await async_read_selection(rides, sources)
    if selected is None:
        raise MissingDistance
    options = []
    for position, row in enumerate(selected, 1):
        distance, _ = selected_distance([_distance_row(row.ride)])
        km = trip_range_km(distance) if distance is not None and distance > 0 else None
        options.append(RouteOption(position, km, row.ride.duration_s))
    return options


async def async_route_distance(
    rides: Sequence[Mapping[str, str]],
    sources: Mapping[str, RideSource],
    mode: str,
    position: int | None,
) -> float:
    """One to five ordered identities. Read only the legs the user chose to ride."""
    _check_rides(rides, sources)
    if mode not in ROUTE_MODES:
        raise vol.Invalid("Choose one route mode")
    if mode == "continuous":
        if position is not None:
            raise vol.Invalid("A continuous ride uses the entire selection")
        legs = rides
    elif type(position) is int and 1 <= position <= len(rides):
        legs = [rides[position - 1]]
    else:
        raise vol.Invalid("Choose one reference ride by its displayed position")

    selected = await async_read_selection(legs, sources)
    if selected is None:
        raise MissingDistance
    rows = [_distance_row(row.ride) for row in selected]
    distance, _ = selected_distance(rows)
    if distance is None or distance <= 0:
        raise MissingDistance
    return trip_range_km(distance * (2 if mode == "round_trip" else 1))


def route_assignment(
    routes: Sequence[RouteOption],
    readings: Sequence[tuple[str, TripRangeReading]],
    reserve: float,
) -> dict[str, Any]:
    """Choose distinct vehicles. Keep ties in display order and uncertainty separate."""
    if len(routes) != 2 or not 2 <= len(readings) <= 5:
        raise vol.Invalid("Choose two routes and at least two different vehicles")

    # Evaluate each authorized receipt exactly once per route. At most 5 × 4 pairs.
    def match(device: str, reading: TripRangeReading, route: RouteOption) -> dict[str, Any]:
        result = route.check(reading, reserve)
        margin = result["margin_km"]
        result.setdefault("meets_plan", None if margin is None else margin >= 0)
        return {"device_id": device, **result}

    first, second = [
        [match(device, reading, route) for device, reading in readings] for route in routes
    ]
    best: float | None = None
    choices: list[dict[str, Any]] = []
    ties = 0
    uncertain = False
    for left in first:
        for right in second:
            if left["device_id"] == right["device_id"]:
                continue
            decisions = left["meets_plan"], right["meets_plan"]
            if False in decisions:
                continue
            if None in decisions:
                uncertain = True
                continue
            margin = min(left["margin_km"], right["margin_km"])
            if best is None or margin > best:
                choices, best, ties = [left, right], margin, 1
            elif margin == best:
                ties += 1
    return {
        "state": "matched" if choices else "incomplete" if uncertain else "no_match",
        "choices": choices,
        "minimum_margin_km": best,
        "tied_count": ties,
        "has_unconfirmed": uncertain,
        "distance_km": [route.distance_km for route in routes],
    }
