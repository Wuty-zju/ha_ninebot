"""Resolve an explicit plan from scalar archive membership, never route geometry."""

from collections.abc import Mapping, Sequence

from .compat import validation as vol
from .ride_selection import RideSource, async_read_selection
from .services import trip_range_km
from .travel_statistics import selected_distance

ROUTE_MODES = ("continuous", "round_trip", "same_route")


class MissingDistance(Exception):
    """A requested leg has no usable local distance."""


async def async_route_distance(
    rides: Sequence[Mapping[str, str]],
    sources: Mapping[str, RideSource],
    mode: str,
    position: int | None,
) -> float:
    """One to five ordered identities. Read only the legs the user chose to ride."""
    if (
        not 1 <= len(rides) <= 5
        or mode not in ROUTE_MODES
        or len({(sources[r["vehicle_ref"]].sn, r["ride_id"]) for r in rides}) != len(rides)
    ):
        raise vol.Invalid("Choose distinct rides and one route mode")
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
    rows = [
        {"distance_m": row.ride.distance_m, "precision": dict(row.ride.precision)}
        for row in selected
    ]
    distance, _ = selected_distance(rows)
    if distance is None or distance <= 0:
        raise MissingDistance
    return trip_range_km(distance * (2 if mode == "round_trip" else 1))
