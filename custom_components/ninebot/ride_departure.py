"""Resolve an explicit plan from scalar archive membership, never route geometry."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .assistant_views import selected_distance
from .compat import validation as vol
from .ride_archive import ArchiveError, ArchiveFailure, RideArchive
from .services import trip_range_km

ROUTE_MODES = ("continuous", "round_trip", "same_route")


class MissingDistance(Exception):
    """A requested leg has no usable local distance."""


@dataclass(frozen=True)
class LegSource:
    archive: RideArchive
    sn: str
    guard: Callable[[], bool]


async def async_route_distance(
    rides: Sequence[Mapping[str, str]],
    sources: Mapping[str, LegSource],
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

    rows: list[dict[str, Any]] = []
    for leg in legs:
        source = sources[leg["vehicle_ref"]]
        ride = await source.archive.async_detail_summary(
            source.sn, leg["ride_id"], leg["query_month"], guard=source.guard
        )
        if not source.guard():
            raise ArchiveError(ArchiveFailure.OWNER)
        if ride is None:
            raise MissingDistance
        rows.append({"distance_m": ride.distance_m, "precision": dict(ride.precision)})
    distance, _ = selected_distance(rows)
    if distance is None or distance <= 0:
        raise MissingDistance
    return trip_range_km(distance * (2 if mode == "round_trip" else 1))
