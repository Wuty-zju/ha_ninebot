"""Bounded local keyset pages sharing Calendar's current selection semantics."""

import json
import secrets
import sqlite3
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from .archive_codec import decoded, restored_month, restored_ride, stamp
from .archive_membership import visible_sql
from .archive_timeline import (
    MAX_TIMELINE_BYTES,
    MAX_TIMELINE_RIDES,
    ArchivedRide,
    TimelineLimitError,
    current_selection,
    retained_months,
    valid_timed_ride,
)
from .archive_versions import catalog_version, track_version
from .detail_health import RecordedTrackStatus, recorded_track_status
from .month_enumeration import RecordedEnumeration, empty_list_basis, recorded_enumeration
from .ride_models import Ride


# The stored request month must still be an active or retained partial membership.
# Fixed SQL only; the caller supplies vehicle and bounded archive identities.
def current_detail_mapping_sql(*, named: bool = False) -> str:
    months = ":retained_months" if named else "?"
    return (
        "EXISTS (SELECT 1 FROM membership dm WHERE dm.vehicle=r.vehicle AND dm.ride=r.id "
        "AND dm.month=json_extract(r.data,'$.query_month') AND "
        f"(dm.latest=1 OR dm.month IN (SELECT value FROM json_each({months}))) "
        f"AND {visible_sql('dm')})"
    )


def retained_month_parameter(db: sqlite3.Connection, vehicle: str) -> str:
    return json.dumps(retained_months(db, vehicle).partial)


@dataclass(frozen=True)
class SelectedRide:
    """Scalar membership and, only when requested, saved-detail availability."""

    ride: Ride
    detail_saved: bool | None


def selected_rides(
    db: sqlite3.Connection, keys: tuple[tuple[str, str, str], ...], *, include_saved: bool
) -> tuple[SelectedRide, ...] | None:
    """Read an ordered selection from one snapshot, including retained partial months."""
    saved = (
        "EXISTS (SELECT 1 FROM details d WHERE d.vehicle=r.vehicle AND d.ride=r.id)"
        if include_saved
        else "NULL"
    )
    sql = (
        f"SELECT r.data, {saved}, m.latest FROM rides r JOIN membership m "
        "ON m.vehicle=r.vehicle AND m.ride=r.id "
        "WHERE r.vehicle=? AND r.id=? AND m.month=? "
        f"AND {visible_sql('m')}"
    )
    rows: list[SelectedRide] = []
    retained: dict[str, tuple[str, ...]] = {}
    db.execute("BEGIN")
    try:
        for vehicle, identity, month in keys:
            row = db.execute(sql, (vehicle, identity, month)).fetchone()
            if row is None:
                return None
            if not row[2]:
                if vehicle not in retained:
                    retained[vehicle] = retained_months(db, vehicle).partial
                if month not in retained[vehicle]:
                    return None
            ride = replace(restored_ride(decoded(row[0])), query_month=month)
            rows.append(SelectedRide(ride, bool(row[1]) if include_saved else None))
        return tuple(rows)
    finally:
        db.rollback()


def current_detail_mappings(
    db: sqlite3.Connection, vehicle: str, identities: tuple[str, ...]
) -> frozenset[str]:
    """One bounded index read, without loading detail payloads or guessing a month."""
    if not identities:
        return frozenset()
    if len(identities) > MAX_TIMELINE_RIDES:
        raise TimelineLimitError
    return frozenset(
        row[0]
        for row in db.execute(
            "SELECT r.id FROM rides r WHERE r.vehicle=? AND r.id IN "
            f"({','.join('?' for _ in identities)}) AND {current_detail_mapping_sql()}",
            (vehicle, *identities, retained_month_parameter(db, vehicle)),
        )
    )


DATE_BASES = ("overlap", "departure", "end")


def recorded_date_basis(date_basis: object, departures_only: object = False) -> str:
    """Resolve the public date rule and the original departure-only action option."""
    if type(departures_only) is not bool:
        raise ValueError("Invalid recorded date basis")
    if date_basis is None:
        return "departure" if departures_only else "overlap"
    if not isinstance(date_basis, str) or date_basis not in DATE_BASES:
        raise ValueError("Invalid recorded date basis")
    if departures_only and date_basis != "departure":
        raise ValueError("Conflicting recorded date rules")
    return date_basis


def first_observation_day(start: date, date_basis: str) -> date:
    """Rides ending on the first may be listed under the previous month."""
    return start - timedelta(days=1) if date_basis == "end" and start.day == 1 else start


class RecordedCursorMismatch(Exception):
    """A read continuation no longer describes this database/scope revision."""


@dataclass(frozen=True)
class RecordedCursor:
    owner: str
    vehicle: str
    revision: int
    start: str
    end: str
    as_of: str
    after_start: str
    after_id: str
    sort: str = "asc"
    selection_version: str | None = None
    date_basis: str = "overlap"
    track_revision: tuple[int, int] | None = None


@dataclass(frozen=True)
class RecordedMonth:
    month: str
    received_at: datetime
    list_complete: bool | None
    reported_count: int | None
    returned_count: int
    enumeration: RecordedEnumeration | None = None


@dataclass(frozen=True)
class RecordedPage:
    records: tuple[ArchivedRide, ...]
    revision: int
    next_cursor: RecordedCursor | None
    months: tuple[RecordedMonth, ...]
    skipped_conflicting_times: int
    saved_detail_ids: frozenset[str] = frozenset()
    selection_version: str | None = None
    has_unplaced_departures: bool | None = None
    has_unplaced_endings: bool | None = None
    track_status: dict[str, RecordedTrackStatus] | None = None


class RecordedCursors:
    """Tiny entry-local continuations: no rides, raw JSON or durable tokens."""

    def __init__(self) -> None:
        self._values: OrderedDict[str, tuple[datetime, RecordedCursor]] = OrderedDict()

    def get(self, token: str, now: datetime) -> RecordedCursor | None:
        self.expire(now)
        value = self._values.get(token)
        return value[1] if value else None

    def put(self, cursor: RecordedCursor, now: datetime) -> str:
        self.expire(now)
        while len(self._values) >= 8:
            self._values.popitem(last=False)
        token = secrets.token_hex(16)
        self._values[token] = now, cursor
        return token

    def expire(self, now: datetime) -> None:
        for token, (received, _) in list(self._values.items()):
            if not 0 <= (now - received).total_seconds() < 900:
                self._values.pop(token)

    def discard(self, token: str) -> None:
        self._values.pop(token, None)

    def clear(self) -> None:
        self._values.clear()


def recorded_page(
    db: sqlite3.Connection,
    owner: str,
    vehicle: str,
    start: str,
    end: str,
    as_of: str,
    limit: int,
    first_month: str,
    last_month: str,
    cursor: RecordedCursor | None,
    sort: str = "asc",
    date_basis: str = "overlap",
    check_departure_coverage: bool = False,
    check_end_coverage: bool = False,
    *,
    include_saved_details: bool = True,
    include_track_status: bool = False,
) -> RecordedPage:
    """Single actor read, at most one output page; never load every ride first."""
    revision = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
    membership = retained_months(db, vehicle)
    scoped = catalog_version(db, vehicle, membership)
    # The ordinary catalog tracks selection and detail presence. Quality pages
    # also depend on indexed geometry, but other vehicles may keep syncing.
    track_revision = track_version(db, vehicle) if include_track_status else None
    if cursor and (
        cursor.owner != owner
        or cursor.vehicle != vehicle
        or cursor.selection_version != scoped
        or (sort == "asc" and not include_track_status and cursor.revision != revision)
        or cursor.start != start
        or cursor.end != end
        or cursor.as_of != as_of
        or cursor.sort != sort
        or cursor.date_basis != date_basis
        or cursor.track_revision != track_revision
    ):
        raise RecordedCursorMismatch
    selection, arguments = current_selection(db, vehicle, membership)
    # The timeline query below can only return rows with two usable index times.
    # For an hourly report, look for a selected ride that could belong to the
    # requested dates but cannot be counted. A missing start needs month membership.
    unplaced = None
    if check_departure_coverage and cursor is None:
        unplaced = (
            db.execute(
                "SELECT 1 FROM rides WHERE vehicle=? AND started>=? AND started<? "
                f"AND (ended IS NULL OR ended<=started) AND {selection} "
                "UNION ALL SELECT 1 FROM membership m JOIN rides r "
                "ON r.vehicle=m.vehicle AND r.id=m.ride WHERE m.vehicle=? "
                "AND m.month BETWEEN ? AND ? AND (m.latest=1 OR m.month IN "
                f"(SELECT value FROM json_each(?))) AND {visible_sql('m')} AND r.started='' "
                "AND (r.ended IS NULL OR r.ended>?) LIMIT 1",
                (
                    vehicle,
                    start,
                    end,
                    *arguments,
                    vehicle,
                    first_month,
                    last_month,
                    json.dumps(membership.partial),
                    start,
                ),
            ).fetchone()
            is not None
        )
    unplaced_endings = None
    if check_end_coverage and date_basis == "end" and cursor is None:
        # A known end places the missing interval precisely. For a missing end,
        # only inspect active/retained rides from the relevant source months.
        unplaced_endings = (
            db.execute(
                "SELECT 1 FROM rides WHERE vehicle=? AND ended>=? AND ended<? AND ended<=? "
                f"AND (started='' OR ended<=started) AND {selection} "
                "UNION ALL SELECT 1 FROM membership m JOIN rides r "
                "ON r.vehicle=m.vehicle AND r.id=m.ride WHERE m.vehicle=? "
                "AND m.month BETWEEN ? AND ? AND (m.latest=1 OR m.month IN "
                f"(SELECT value FROM json_each(?))) AND {visible_sql('m')} AND r.ended IS NULL "
                "AND r.started<? AND r.started<=? LIMIT 1",
                (
                    vehicle,
                    start,
                    end,
                    as_of,
                    *arguments,
                    vehicle,
                    first_month,
                    last_month,
                    json.dumps(membership.partial),
                    end,
                    as_of,
                ),
            ).fetchone()
            is not None
        )
    # Direction is validated by the actor; never interpolate client SQL.
    order, comparison = ("DESC", "<") if sort == "desc" else ("ASC", ">")
    date_window = {
        "overlap": "ended>? AND started<?",
        "departure": "started>=? AND started<?",
        "end": "ended>=? AND ended<?",
    }[date_basis]
    following = f" AND (started,id){comparison}(?,?)" if cursor else ""
    after = (cursor.after_start, cursor.after_id) if cursor else ()
    rows = db.execute(
        "SELECT data,observed,started,id FROM rides "
        f"WHERE vehicle=? AND {date_window} AND ended<=? "
        f"AND started<>'' AND ended>started AND {selection}{following} "
        f"ORDER BY started {order},id {order} LIMIT ?",
        (vehicle, start, end, as_of, *arguments, *after, MAX_TIMELINE_RIDES + 1),
    )
    records: list[ArchivedRide] = []
    position: tuple[str, str] | None = None
    next_cursor = None
    size = 0
    skipped = 0
    for index, (data, observed, started, identity) in enumerate(rows):
        size += len(data.encode())
        if index >= MAX_TIMELINE_RIDES or size > MAX_TIMELINE_BYTES:
            raise TimelineLimitError
        ride = restored_ride(decoded(data))
        if not valid_timed_ride(ride):
            skipped += 1
            # Advance past discarded rows so the next page cannot count them again.
            position = started, identity
            continue
        if len(records) == limit:
            assert position is not None
            next_cursor = RecordedCursor(
                owner,
                vehicle,
                revision,
                start,
                end,
                as_of,
                *position,
                sort,
                scoped,
                date_basis,
                track_revision,
            )
            break
        records.append(ArchivedRide(ride, stamp(observed)))
        position = started, identity
    # Metadata uses the same connection/revision, not a second mutable query.
    months = []
    for month, data, observed in db.execute(
        "SELECT month,data,observed FROM months "
        "WHERE vehicle=? AND month>=? AND month<=? ORDER BY month",
        (vehicle, first_month, last_month),
    ):
        size += len(data.encode())
        if size > MAX_TIMELINE_BYTES:
            raise TimelineLimitError
        travel = restored_month(decoded(data))
        assert travel.summary is not None
        summary = travel.summary
        pages = recorded_enumeration(db, vehicle, month, observed, summary.ride_count, as_of)
        complete = summary.list_complete
        if complete is True and summary.ride_count == 0 and summary.returned_count == 0:
            basis = membership.empty_proofs.get(month)
            if basis is None:
                basis = empty_list_basis(
                    db, vehicle, month, observed, pages_verified=pages is not None
                )
            if basis == "unverified" or (basis == "verified_pages" and pages is None):
                complete = None
        months.append(
            RecordedMonth(
                month,
                stamp(observed),
                complete,
                summary.ride_count,
                summary.returned_count,
                pages,
            )
        )
    ids = (
        tuple(row.ride.ride_id for row in records if row.ride.ride_id is not None)
        if include_saved_details or include_track_status
        else ()
    )
    track_status = recorded_track_status(db, vehicle, ids) if include_track_status else None
    if track_status is not None:
        saved = frozenset(ride for ride, status in track_status.items() if status.detail_saved)
    else:
        saved = (
            frozenset(
                row[0]
                for row in db.execute(
                    "SELECT ride FROM details WHERE vehicle=? AND ride IN "
                    f"({','.join('?' for _ in ids)})",
                    (vehicle, *ids),
                )
            )
            if ids
            else frozenset()
        )
    return RecordedPage(
        tuple(records),
        revision,
        next_cursor,
        tuple(months),
        skipped,
        saved,
        scoped if sort == "desc" else None,
        unplaced,
        unplaced_endings,
        track_status,
    )
