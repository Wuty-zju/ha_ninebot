"""Live report/update semantics without physical-start assumptions or cloud I/O."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from custom_components.ninebot.raw import Endpoint
from custom_components.ninebot.ride_events import SEEN_LIMIT
from custom_components.ninebot.ride_models import Ride
from custom_components.ninebot.ride_reports import RideReportCursor

NOW = datetime(2026, 9, 30, 15, 59, tzinfo=UTC)


def ride(key, end):
    return Ride(
        "202609",
        Endpoint.TRAVEL,
        ride_id=key,
        detail_id=key,
        started_at=end - timedelta(seconds=60),
        ended_at=end,
        distance_m=300,
        duration_s=60,
        field_provenance=(("ride_id", "travel_id"),),
    )


def test_report_revision_duplicates_partial_omission_and_restart_baseline():
    cursor = RideReportCursor()
    old = ride("old", NOW - timedelta(days=1))
    assert not cursor.observe((old,), NOW, (1, 1, 1))
    new = ride("new", NOW + timedelta(seconds=60))
    assert cursor.observe((old, new, new), NOW + timedelta(seconds=61), (1, 1, 2)) == (
        ("reported", new),
    )
    assert not cursor.observe((old,), NOW + timedelta(seconds=62), (1, 1, 3))
    assert not cursor.observe((new,), NOW + timedelta(seconds=63), (1, 1, 4))
    changed = replace(new, energy_raw=100)
    assert cursor.observe((changed,), NOW + timedelta(seconds=64), (1, 1, 5)) == (
        ("updated", changed),
    )
    assert not cursor.observe((changed,), NOW + timedelta(seconds=64), (1, 1, 5))
    assert not cursor.observe((new,), NOW + timedelta(seconds=65), (2, 1, 1))
    assert not RideReportCursor().observe((new,), NOW + timedelta(seconds=65), (1, 1, 1))


def test_late_reports_and_stale_ownership_do_not_republish_a_ride():
    cursor = RideReportCursor()
    new = ride("new", NOW)
    corrected = replace(new, energy_raw=30)
    receipts = (
        (1, 0, ()),
        (3, 2, (new,)),
        (2, 1, ()),
        (3, 2, (new,)),
        (5, 2, (corrected,)),  # Two genuine revisions may share a wall-clock time.
        (4, 2, (new,)),
        (5, 2, (corrected,)),
    )
    events = [
        event
        for revision, seconds, rides in receipts
        for event in cursor.observe(rides, NOW + timedelta(seconds=seconds), (1, 1, revision))
    ]
    assert events == [("reported", new), ("updated", corrected)]
    assert not cursor.observe((corrected,), NOW, (1, 2, 1))
    assert not cursor.observe((new,), NOW, (1, 1, 6))
    assert not cursor.observe((corrected,), NOW + timedelta(seconds=1), (1, 2, 2))
    assert not cursor.observe((new,), NOW, (1, 2, 3))  # A real clock rollback rebaselines.


def test_conflicting_missing_future_old_and_power_only_never_create_trip_events():
    cursor = RideReportCursor()
    assert not cursor.observe((), NOW, (1, 1, 1))
    new = ride("new", NOW + timedelta(seconds=60))
    now = NOW + timedelta(seconds=61)
    assert not cursor.observe((new, replace(new, distance_m=500)), now, (1, 1, 2))
    assert not cursor.observe((replace(new, ended_at=None),), now + timedelta(seconds=1), (1, 1, 3))
    assert not cursor.observe(
        (ride("future", now + timedelta(days=1)),), now + timedelta(seconds=2), (1, 1, 4)
    )
    assert not cursor.observe(
        (ride("archive", NOW - timedelta(days=5)),), now + timedelta(seconds=3), (1, 1, 5)
    )
    assert not cursor.observe((new,), now + timedelta(hours=2), (1, 1, 6))


def test_backfill_cannot_evict_a_current_ride_and_repeat_its_notification():
    cursor = RideReportCursor()
    current = ride("current", NOW)
    older = tuple(
        ride(f"older-{i}", NOW - timedelta(minutes=60 + i)) for i in range(SEEN_LIMIT - 1)
    )
    later = ride("later", NOW + timedelta(minutes=1))
    assert not cursor.observe((current,), NOW, (1, 1, 1))
    assert not cursor.observe((*older, current), NOW, (1, 1, 2))
    assert cursor.observe((*older[1:], current, later), later.ended_at, (1, 1, 3)) == (
        ("reported", later),
    )
    assert len(cursor.previous) == SEEN_LIMIT
    assert not cursor.observe((later, current), later.ended_at, (1, 1, 4))
    revised = replace(current, energy_raw=75)
    assert cursor.observe((later, revised), later.ended_at, (1, 1, 5)) == (("updated", revised),)
