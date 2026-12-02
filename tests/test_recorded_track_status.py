"""A saved detail row and a protected route have different archive evidence."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.detail_health import RecordedTrackStatus, key
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.ride_archive import (
    ArchiveError,
    ArchiveFailure,
    RideArchive,
    vehicle_key,
)
from custom_components.ninebot.ride_models import GeometryKind
from custom_components.ninebot.travel import merge_detail, parse_ride

START = datetime(2026, 6, 30, 16, tzinfo=UTC)  # July 1 in Shanghai.
END = START + timedelta(days=7)
OBSERVED = END + timedelta(days=1)
NOW = END + timedelta(days=2)
OWNER = "a" * 64
SN = "synthetic-vehicle"
MONTH = "202607"
NAMES = (
    "cross-month",
    "simplified",
    "single",
    "empty",
    "unknown",
    "better-retained",
    "missing-index",
    "stale-index",
)


def ride(identity, end):
    return {
        "travel_id": identity,
        "start_time": int((end - timedelta(minutes=10)).timestamp()),
        "end_time": int(end.timestamp()),
    }


@pytest.fixture
async def archive(tmp_path):
    path = tmp_path / "rides.sqlite3"
    instance = RideArchive(path, OWNER)
    await instance.async_open()
    rows = [ride(identity, START + timedelta(minutes=i)) for i, identity in enumerate(NAMES)]
    rows.extend((ride("before", START - timedelta(seconds=1)), ride("after", END)))
    try:
        await instance.async_record_month(
            SN, travel({"times": 1, "list": rows[:1]}, "202606"), OBSERVED
        )
        await instance.async_record_month(
            SN,
            travel({"times": len(rows), "list": rows}, MONTH),
            OBSERVED + timedelta(seconds=1),
        )
        yield instance
    finally:
        await instance.async_close()


async def save_detail(archive, identity, trail, *, simplified=None, offset=2, sn=SN):
    summary = await archive.async_current_detail_summary(sn, identity, guard=lambda: True)
    assert summary is not None
    raw = {"travel_id": identity}
    if trail is not None:
        raw["trail"] = trail
    if simplified is not None:
        raw["is_show_simple_point"] = simplified
    at = OBSERVED + timedelta(seconds=offset)
    month = summary.query_month
    evidence = build_record(Endpoint.TRIP_DETAIL, raw, at, month)
    detail = merge_detail(summary, parse_ride(raw, month, source=Endpoint.TRIP_DETAIL))
    assert await archive.async_record_detail(sn, detail, at, raw=evidence)


async def page(archive, *, quality=True, **kwargs):
    return await archive.async_recorded_page(
        SN, START, END, NOW, date_basis="end", include_track_status=quality, **kwargs
    )


async def update_index(archive, sql, *values):
    def write():
        db = archive._db()
        with db:
            db.execute(sql, values)

    await archive._run(write)


async def test_quality_page_reads_current_geometry_without_decoding_details(archive):
    two_points = "120,30,0,0;121,31,0,0"
    await save_detail(archive, "simplified", two_points, simplified=True)
    await save_detail(archive, "single", "120,30,0,0")
    await save_detail(archive, "empty", "")
    await save_detail(archive, "unknown", None)
    await save_detail(archive, "better-retained", two_points + ";120.1,30.1,0,0", simplified=False)
    await save_detail(archive, "better-retained", two_points, simplified=True, offset=3)
    await save_detail(archive, "missing-index", two_points)
    await save_detail(archive, "stale-index", two_points)
    await update_index(
        archive, "DELETE FROM meta WHERE key=?", key(vehicle_key(SN), "missing-index")
    )
    await update_index(
        archive,
        "UPDATE meta SET value=json_set(value,'$.geometry_hash',?) WHERE key=?",
        "0" * 64,
        key(vehicle_key(SN), "stale-index"),
    )
    await archive.async_record_month(
        "other-vehicle",
        travel({"times": 1, "list": [ride("cross-month", START)]}, MONTH),
        OBSERVED,
    )
    await save_detail(archive, "cross-month", two_points, sn="other-vehicle")

    statements = []
    await archive._run(lambda: archive._db().set_trace_callback(statements.append))
    try:
        with patch.object(archive, "_private_detail", side_effect=AssertionError("Decoded GPS")):
            ordinary = await page(archive, quality=False)
            assert ordinary.track_status is None
            assert not any("detail_health:" in sql for sql in statements)
            statements.clear()
            result = await page(archive)
    finally:
        await archive._run(lambda: archive._db().set_trace_callback(None))

    assert ordinary.records == result.records
    assert ordinary.saved_detail_ids == result.saved_detail_ids == set(NAMES[1:])
    assert tuple(row.ride.ride_id for row in result.records) == NAMES
    assert result.track_status == {
        "cross-month": RecordedTrackStatus(detail_saved=False),
        "simplified": RecordedTrackStatus(
            True,
            GeometryKind.SERVER_SIMPLIFIED,
            GeometryKind.SERVER_SIMPLIFIED,
            True,
            2,
            0,
            True,
        ),
        "single": RecordedTrackStatus(
            True,
            GeometryKind.SINGLE_POINT,
            GeometryKind.SINGLE_POINT,
            None,
            1,
            0,
            True,
        ),
        "empty": RecordedTrackStatus(
            True,
            GeometryKind.EMPTY,
            GeometryKind.EMPTY,
            None,
            0,
            0,
            True,
        ),
        "unknown": RecordedTrackStatus(
            True,
            GeometryKind.UNKNOWN,
            GeometryKind.UNKNOWN,
            None,
            None,
            None,
            False,
        ),
        "better-retained": RecordedTrackStatus(
            True,
            GeometryKind.SAMPLED_UNVERIFIED,
            GeometryKind.SERVER_SIMPLIFIED,
            True,
            3,
            0,
            True,
        ),
        "missing-index": RecordedTrackStatus(detail_saved=True),
        "stale-index": RecordedTrackStatus(detail_saved=True),
    }
    assert statements[0] == "BEGIN" and statements[-1] == "ROLLBACK"
    assert sum("detail_health:" in sql for sql in statements) == 1
    assert not any("detail_payloads" in sql for sql in statements)


async def test_quality_cursor_fences_index_changes_and_projection(archive):
    await save_detail(archive, "stale-index", "120,30,0,0")
    plain = await page(archive, quality=False, sort="desc", limit=1)
    first = await page(archive, sort="desc", limit=1)
    assert plain.next_cursor is not None and first.next_cursor is not None
    next_page = await page(archive, sort="desc", limit=1, cursor=first.next_cursor)
    assert tuple(next_page.track_status) == ("missing-index",)
    for cursor, quality in ((plain.next_cursor, True), (first.next_cursor, False)):
        with pytest.raises(ArchiveError) as change:
            await page(archive, quality=quality, sort="desc", limit=1, cursor=cursor)
        assert change.value.kind is ArchiveFailure.CURSOR

    await update_index(archive, "DELETE FROM meta WHERE key=?", key(vehicle_key(SN), "stale-index"))
    assert await archive.async_catalog_version(SN) == first.selection_version
    with pytest.raises(ArchiveError) as expired:
        await page(archive, sort="desc", limit=1, cursor=first.next_cursor)
    assert expired.value.kind is ArchiveFailure.CURSOR
    assert await page(archive, quality=False, sort="desc", limit=1, cursor=plain.next_cursor)


async def test_quality_cursor_checks_other_connections_and_reopen(archive):
    await save_detail(archive, "stale-index", "120,30,0,0")
    previous = await page(archive, limit=1)
    assert previous.next_cursor is not None
    with closing(sqlite3.connect(archive.path)) as writer, writer:
        writer.execute("DELETE FROM meta WHERE key=?", (key(vehicle_key(SN), "stale-index"),))
    with pytest.raises(ArchiveError) as expired:
        await page(archive, limit=1, cursor=previous.next_cursor)
    assert expired.value.kind is ArchiveFailure.CURSOR

    current = await page(archive, limit=1)
    assert current.next_cursor is not None
    await archive.async_close()
    reopened = RideArchive(archive.path, OWNER)
    try:
        await reopened.async_open()
        with pytest.raises(ArchiveError) as closed:
            await page(reopened, limit=1, cursor=current.next_cursor)
        assert closed.value.kind is ArchiveFailure.CURSOR
    finally:
        await reopened.async_close()


@pytest.mark.parametrize("withdraw", [False, True], ids=["corrected-end", "withdrawn"])
async def test_quality_cursor_rejects_changes_to_recorded_selection(archive, withdraw):
    prior = await page(archive, sort="desc", limit=3)
    assert prior.next_cursor is not None
    identity = "stale-index"
    assert identity in prior.track_status
    rows = [ride(name, START + timedelta(minutes=index)) for index, name in enumerate(NAMES)]
    rows = [row for row in rows if row["travel_id"] != identity]
    if not withdraw:
        rows.append(ride(identity, END))  # Same trip, corrected to the excluded boundary.
    await archive.async_record_month(
        SN,
        travel({"times": len(rows), "list": rows}, MONTH),
        OBSERVED + timedelta(minutes=1),
    )
    with pytest.raises(ArchiveError) as expired:
        await page(archive, sort="desc", limit=3, cursor=prior.next_cursor)
    assert expired.value.kind is ArchiveFailure.CURSOR
    updated = await page(archive)
    assert identity not in updated.track_status


@pytest.mark.parametrize("sort", ["asc", "desc"])
async def test_quality_pages_survive_progress_and_another_vehicles_detail(archive, sort):
    first = await page(archive, sort=sort, limit=1)
    assert first.next_cursor is not None
    other = "second-vehicle"
    await archive.async_record_month(
        other, travel({"times": 1, "list": [ride("a", START)]}, MONTH), OBSERVED
    )
    await save_detail(archive, "a", "120,30,0,0;121,31,0,0", sn=other)
    await update_index(archive, "INSERT INTO meta VALUES (?,?)", "synthetic-progress", "active")
    following = await page(archive, sort=sort, limit=1, cursor=first.next_cursor)
    assert len(following.records) == 1
    assert first.records[0].ride.ride_id != following.records[0].ride.ride_id


async def test_changed_detail_hash_and_rolled_back_index_write(archive):
    await save_detail(archive, "stale-index", "120,30,0,0;121,31,0,0;122,32,0,0", simplified=False)
    await save_detail(archive, "stale-index", "120,30,0,0;122,32,0,0", simplified=True, offset=3)
    original = await page(archive, sort="desc", limit=1)
    assert original.next_cursor is not None
    target = key(vehicle_key(SN), "stale-index")

    def interrupted():
        db = archive._db()
        with pytest.raises(RuntimeError), db:
            db.execute("DELETE FROM meta WHERE key=?", (target,))
            raise RuntimeError("Interrupted before committing")

    await archive._run(interrupted)
    assert await page(archive, sort="desc", limit=1, cursor=original.next_cursor)
    await update_index(
        archive,
        "UPDATE details SET latest_hash=geometry_hash WHERE vehicle=? AND ride=?",
        vehicle_key(SN),
        "stale-index",
    )
    with pytest.raises(ArchiveError) as expired:
        await page(archive, sort="desc", limit=1, cursor=original.next_cursor)
    assert expired.value.kind is ArchiveFailure.CURSOR
