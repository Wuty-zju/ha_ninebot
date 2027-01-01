"""Bounded geometry from an existing local archive for a user-selected offline copy."""

from collections.abc import Callable
from typing import Any

from homeassistant.exceptions import HomeAssistantError

from .coordinator import NinebotCoordinator
from .services import cached_detail
from .travel import MAX_TRACK_POINTS

MAX_PORTABLE_POINTS = 5000


class PortableTrackTooLarge(HomeAssistantError):
    """The file would exceed the source-sample allowance for a ride."""


async def async_portable_geometry(
    co: NinebotCoordinator, sn: str, ride_id: str, month: str, current: Callable[[], bool]
) -> dict[str, Any] | None:
    """Keep source sequence gaps and use one geometry revision across bounded pages."""
    points: list[list[int | float]] = []
    offset = 0
    version = None
    while True:
        found = await cached_detail(co, sn, ride_id, month, MAX_TRACK_POINTS, offset)
        if not current() or found is None:
            raise HomeAssistantError("The saved ride detail changed")
        detail, _ = found
        if detail.local_payload_faults or (offset and detail.geometry_version != version):
            raise HomeAssistantError("The saved track is incomplete or changed")
        version = detail.geometry_version
        ride = detail.ride
        quality = ride.track_quality
        total = quality.raw_point_count
        if total is None:
            return None
        if total > MAX_PORTABLE_POINTS:
            raise PortableTrackTooLarge
        if not quality.scan_complete:
            raise HomeAssistantError("The saved track could not be verified")
        points.extend([p.sequence, p.latitude, p.longitude] for p in ride.track_points)
        offset += MAX_TRACK_POINTS
        if offset >= total:
            if len(points) != quality.valid_point_count:
                raise HomeAssistantError("The saved track coverage changed")
            return {"kind": quality.kind.value, "total": total, "points": points}
