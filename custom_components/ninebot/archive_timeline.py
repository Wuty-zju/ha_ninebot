"""Bounded, read-only historical selections, executed on the archive worker.

An incomplete month omission is not deletion. A record omitted from every
latest complete membership is retained as evidence, outside this current view.
Ambiguous legacy zero months are checked against their local observation or verified pages.
"""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .archive_codec import decoded, restored_ride, stamp
from .archive_membership import visible_sql
from .month_enumeration import empty_list_basis
from .ride_models import Ride

MAX_TIMELINE_RIDES = 5000
MAX_TIMELINE_BYTES = 8 * 1024 * 1024
MAX_TIMELINE_DAYS = 5 * 366
SELECTION_BASIS = "latest_lists_and_retained_partial_observations"


class TimelineLimitError(Exception):
    """A query budget is exhausted, not an archive corruption or truncation."""


@dataclass(frozen=True)
class ArchivedRide:
    ride: Ride
    received_at: datetime


@dataclass(frozen=True)
class ArchiveTimeline:
    records: tuple[ArchivedRide, ...]
    revision: int
    omitted_invalid_times: int
    selection_basis: str = SELECTION_BASIS


@dataclass(frozen=True)
class RetainedMonths:
    partial: tuple[str, ...]
    empty_proofs: dict[str, str]

    @property
    def unverified_empty(self) -> tuple[str, ...]:
        return tuple(month for month, basis in self.empty_proofs.items() if basis == "unverified")


class ArchiveReadConnection(sqlite3.Connection):
    """One actor's bounded read cache; writes and rollbacks invalidate it."""

    membership_cache: dict[str, RetainedMonths] | None = None
    membership_at = -1
    external_version: int | None = None
    external_epoch: str | None = None

    def membership_reads(self) -> dict[str, RetainedMonths] | None:
        if self.in_transaction:
            return None
        external = self.execute("PRAGMA data_version").fetchone()[0]
        changed_elsewhere = self.external_version is not None and external != self.external_version
        self.external_version = external
        if changed_elsewhere:
            # TEMP catalog triggers observe only writes made on this connection.
            self.external_epoch = secrets.token_hex(16)
        if (
            self.membership_cache is None
            or self.membership_at != self.total_changes
            or changed_elsewhere
        ):
            self.membership_cache = {}
            self.membership_at = self.total_changes
        return self.membership_cache


def _selection_summary(data: str) -> dict[str, Any]:
    summary = decoded(data)["summary"]
    if not isinstance(summary, dict):
        raise ValueError("Invalid archive summary")
    complete = summary["list_complete"]
    if complete is not None and type(complete) is not bool:
        raise ValueError("Invalid archive completeness")
    return summary


def retained_months(db: sqlite3.Connection, vehicle: str) -> RetainedMonths:
    cache = db.membership_reads() if isinstance(db, ArchiveReadConnection) else None
    if cache is not None and vehicle in cache:
        return cache[vehicle]

    # Only months with older memberships can hide a formerly observed ride.
    candidates = db.execute(
        "SELECT mo.month,mo.data,mo.observed FROM months mo WHERE mo.vehicle=? AND EXISTS "
        "(SELECT 1 FROM membership m WHERE m.vehicle=mo.vehicle AND m.month=mo.month "
        "AND m.latest=0) ORDER BY mo.month",
        (vehicle,),
    )
    partial, empty_proofs = [], {}
    for month, data, observed in candidates:
        summary = _selection_summary(data)
        if summary["list_complete"] is not True:
            partial.append(month)
        elif summary["ride_count"] == 0 and summary["returned_count"] == 0:
            basis = empty_list_basis(db, vehicle, month, observed)
            empty_proofs[month] = basis
            if basis == "unverified":
                partial.append(month)
    result = RetainedMonths(tuple(partial), empty_proofs)
    if cache is not None and len(cache) < 128:
        cache[vehicle] = result
    return result


def current_selection(
    db: sqlite3.Connection, vehicle: str, retained: RetainedMonths | None = None
) -> tuple[str, tuple[str, ...]]:
    partial = (retained or retained_months(db, vehicle)).partial
    include_partial = f" OR month IN ({','.join('?' for _ in partial)})" if partial else ""
    return (
        f"id IN (SELECT m.ride FROM membership m WHERE m.vehicle=? AND (latest=1{include_partial}) "
        f"AND {visible_sql('m')})",
        (vehicle, *partial),
    )


def valid_timed_ride(ride: Ride) -> bool:
    return (
        ride.started_at is not None
        and ride.ended_at is not None
        and ride.started_at < ride.ended_at
        and not {"reversed_timestamps", "conflicting_time_representations"} & set(ride.issues)
    )


def timeline_query(
    db: sqlite3.Connection, vehicle: str, start: str, end: str, limit: int
) -> ArchiveTimeline:
    selection, arguments = current_selection(db, vehicle)
    cursor = db.execute(
        "SELECT data,observed FROM rides WHERE vehicle=? AND ended>? AND started<? "
        f"AND started<>'' AND ended>started AND {selection} ORDER BY started,id LIMIT ?",
        (vehicle, start, end, *arguments, limit + 1),
    )
    records: list[ArchivedRide] = []
    size = 0
    scanned = 0
    invalid = 0
    for data, observed in cursor:
        scanned += 1
        size += len(data.encode())
        if scanned > limit or size > MAX_TIMELINE_BYTES:
            raise TimelineLimitError
        ride = restored_ride(decoded(data))
        if valid_timed_ride(ride):
            records.append(ArchivedRide(ride, stamp(observed)))
        else:
            invalid += 1
    revision = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
    return ArchiveTimeline(tuple(records), revision, invalid)


def latest_query(db: sqlite3.Connection, vehicle: str, now: str) -> ArchivedRide | None:
    return boundary_ride(db, vehicle, now, first_departure=False)


def boundary_ride(
    db: sqlite3.Connection, vehicle: str, now: str, *, first_departure: bool
) -> ArchivedRide | None:
    """Earliest departure or latest finish among visible completed rides."""
    selection, arguments = current_selection(db, vehicle)
    order = "started ASC,id ASC" if first_departure else "ended DESC,id DESC"
    captured = "AND observed<=? " if first_departure else ""
    limits = (now, now) if first_departure else (now,)
    cursor = db.execute(
        "SELECT data,observed FROM rides WHERE vehicle=? AND ended<=? "
        f"{captured}AND started>'' AND ended>started AND {selection} ORDER BY {order} LIMIT ?",
        (vehicle, *limits, *arguments, MAX_TIMELINE_RIDES + 1),
    )
    size = 0
    for index, (data, observed) in enumerate(cursor):
        size += len(data.encode())
        if index >= MAX_TIMELINE_RIDES or size > MAX_TIMELINE_BYTES:
            raise TimelineLimitError
        ride = restored_ride(decoded(data))
        if valid_timed_ride(ride):
            return ArchivedRide(ride, stamp(observed))
    return None
