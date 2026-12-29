"""Ordered local ride reads shared by map, export and Assistant requests."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from .archive_browse import SelectedRide
from .ride_archive import ArchiveError, ArchiveFailure, RideArchive


@dataclass(frozen=True)
class RideSource:
    archive: RideArchive
    sn: str
    guard: Callable[[], bool]


async def async_read_selection(
    rides: Sequence[Mapping[str, str]],
    sources: Mapping[str, RideSource],
    *,
    include_saved: bool = False,
) -> list[SelectedRide] | None:
    """One snapshot per account. Retain request order across interleaved accounts."""
    if not 1 <= len(rides) <= 5:
        raise ValueError("Invalid selection size")
    batches: dict[RideArchive, dict[int, tuple[str, str, str]]] = {}
    for slot, ride in enumerate(rides):
        source = sources[ride["vehicle_ref"]]
        batches.setdefault(source.archive, {})[slot] = (
            source.sn,
            ride["ride_id"],
            ride["query_month"],
        )

    def current() -> bool:
        return all(source.guard() for source in sources.values())

    result: dict[int, SelectedRide] = {}
    for archive, batch in batches.items():
        rows = await archive.async_selected_rides(
            tuple(batch.values()), guard=current, include_saved=include_saved
        )
        if not current():
            raise ArchiveError(ArchiveFailure.OWNER)
        if rows is None:
            return None
        result.update(zip(batch, rows, strict=True))
    return [result[i] for i in range(len(rides))]
