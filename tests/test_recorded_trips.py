"""Actual local archive pages and HA responses; no cloud/vehicle access."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
import voluptuous as vol
from archive_schema_fixture import set_legacy_version
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.ninebot import archive_browse
from custom_components.ninebot.adapters import travel
from custom_components.ninebot.archive_browse import RecordedCursors
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.recorded_actions import (
    RECORDED_SCHEMA,
    business_date,
    calendar_event,
)
from custom_components.ninebot.ride_archive import ArchiveError, ArchiveFailure, RideArchive
from custom_components.ninebot.ride_comparison import async_archive_ride_row

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
NOW = datetime(2026, 10, 8, 10, tzinfo=UTC)
START = NOW - timedelta(days=1)
SN = "SyntheticSN"


def sample(ids=("first", "second", "third"), *, count=None, month="202610", start=START):
    return travel(
        {
            "times": len(ids) if count is None else count,
            "list": [
                {
                    "travel_id": identity,
                    "start_time": int(start.timestamp()),
                    "end_time": int(start.timestamp()) + 600,
                    "mileages": "1.20",
                    "duration": 600,
                    "speed": "30.0",
                    "ec": 100,
                }
                for identity in ids
            ],
        },
        month,
    )


@pytest.fixture
async def archive(tmp_path):
    actor = RideArchive(tmp_path / "recorded.sqlite3", "a" * 64)
    await actor.async_open()
    try:
        yield actor
    finally:
        await actor.async_close()


async def page(archive, *, limit=2, cursor=None, now=NOW, sort="asc"):
    return await archive.async_recorded_page(
        SN,
        START - timedelta(days=1),
        NOW + timedelta(days=1),
        now,
        limit=limit,
        cursor=cursor,
        sort=sort,
    )


async def test_real_keyset_pages_same_timestamp_precision_receipt_and_no_writes(archive):
    await archive.async_record_month(SN, sample(ids=tuple(f"ride-{i:03}" for i in range(205))), NOW)
    original = archive.path.read_bytes()
    first = await page(archive, limit=100)
    second = await page(archive, limit=100, cursor=first.next_cursor)
    last = await page(archive, limit=100, cursor=second.next_cursor)
    assert not last.next_cursor and len(last.records) == 5
    assert [row.ride.ride_id for row in (*first.records, *second.records, *last.records)] == [
        f"ride-{i:03}" for i in range(205)
    ]
    assert dict(first.records[0].ride.precision)["mileages"] == 2
    assert all(row.received_at == NOW for row in first.records)
    assert first.months[0].list_complete is True
    assert first.months[0].reported_count == first.months[0].returned_count == 205
    assert archive.path.read_bytes() == original
    other = await archive.async_recorded_page("foreign", START, NOW, NOW)
    assert not other.records and not other.months


async def test_first_saved_departure_uses_local_dates_and_current_membership(archive):
    # In Shanghai this ride departs on leap day and ends on March 1.
    early = datetime(2024, 2, 29, 15, 59, tzinfo=UTC)
    await archive.async_record_month(
        "other", sample(("elsewhere",), month="202001", start=datetime(2020, 1, 1, tzinfo=UTC)), NOW
    )
    from threading import get_ident

    caller = get_ident()

    def read_clock():
        assert get_ident() != caller
        return NOW

    empty, day_read = await archive.async_first_departure_date(SN, read_clock)
    assert empty is None and day_read.isoformat() == "2026-10-08"
    await archive.async_record_month(SN, sample(("early",), month="202402", start=early), NOW)
    await archive.async_record_month(SN, sample(("regular",)), NOW)
    late = NOW + timedelta(minutes=1)
    await archive.async_record_month(
        SN, sample(("future",), month="202301", start=datetime(2023, 1, 1, tzinfo=UTC)), late
    )
    previous, _ = await archive.async_first_departure_date(SN, lambda: NOW)
    restored, _ = await archive.async_first_departure_date(SN, lambda: late)
    assert previous and previous.isoformat() == "2024-02-29"
    assert restored and restored.isoformat() == "2023-01-01"
    # A newer partial list keeps its older member. A complete replacement retires it.
    for second, (count, expected) in enumerate(((2, "2024-02-29"), (1, "2024-03-01")), 1):
        received = NOW + timedelta(seconds=second)
        await archive.async_record_month(
            SN,
            sample(("replacement",), count=count, month="202402", start=early + timedelta(days=1)),
            received,
        )
        day, _ = await archive.async_first_departure_date(SN, lambda when=received: when)
        assert day and day.isoformat() == expected, (second, day)


async def test_latest_complete_membership_partial_retention_and_cross_month_dedup(archive):
    await archive.async_record_month(SN, sample(), NOW)
    await archive.async_record_month(
        SN, sample(ids=("first",), count=3), NOW + timedelta(seconds=1)
    )
    assert len((await page(archive, limit=10)).records) == 3
    await archive.async_record_month(SN, sample(ids=("first",)), NOW + timedelta(seconds=2))
    assert len((await page(archive, limit=10)).records) == 1
    await archive.async_record_month(SN, sample(ids=("first",), month="202609"), NOW)
    assert len((await page(archive, limit=10)).records) == 1
    for offset, month in enumerate(("202610", "202609"), start=3):
        received = NOW + timedelta(seconds=offset)
        empty = {"times": 0, "list": []}
        await archive.async_record_month(
            SN,
            travel(empty, month),
            received,
            "0.1.7",
            raw=build_record(Endpoint.TRAVEL, empty, received, month, backend_version="0.1.7"),
        )
        if month == "202610":
            assert len((await page(archive, limit=10)).records) == 1
    assert not (await page(archive)).records
    assert len((await archive.async_page(SN)).rides) == 3  # Evidence was not deleted.


@pytest.mark.parametrize("legacy_version", [None, 7, 8])
async def test_complete_list_withdrawal_survives_partial_pages_and_backup_merge(
    archive, tmp_path, legacy_version
):
    month = "202610"

    async def write(actor, ids, total, seconds):
        when = NOW + timedelta(seconds=seconds)
        value = {
            "times": total,
            "list": [
                {
                    "travel_id": identity,
                    "start_time": int(START.timestamp()),
                    "end_time": int(START.timestamp()) + 600,
                    "mileages": 1,
                    "ec": 100,
                    "duration": 600,
                }
                for identity in ids
            ],
        }
        await actor.async_record_month(
            SN,
            travel(value, month),
            when,
            "0.1.7",
            raw=build_record(Endpoint.TRAVEL, value, when, month, backend_version="0.1.7"),
        )

    async def current(actor):
        result = await page(actor, limit=10, now=NOW + timedelta(minutes=1))
        return {row.ride.ride_id for row in result.records}

    await write(archive, ("a", "b"), 2, 0)
    await write(archive, ("a",), 1, 1)
    await archive.async_backup(tmp_path / "exact.sqlite3")
    if legacy_version is not None:
        with closing(sqlite3.connect(tmp_path / "exact.sqlite3")) as db, db:
            set_legacy_version(db, legacy_version)
    await write(archive, ("a", "c"), 3, 2)
    assert await current(archive) == {"a", "c"}
    assert await archive.async_detail_summary(SN, "b", month, guard=lambda: True) is None
    assert {r.ride_id for r in (await archive.async_page(SN)).rides} == {"a", "b", "c"}
    partial = RideArchive(tmp_path / "partial.sqlite3", "a" * 64)
    try:
        await partial.async_open()
        await write(partial, ("a", "c"), 3, 2)
        await partial.async_merge_archive(tmp_path / "exact.sqlite3")
        assert await current(partial) == {"a", "c"}
        await partial.async_backup(tmp_path / "combined.sqlite3")
        await archive.async_merge_archive(tmp_path / "combined.sqlite3")
        assert await current(archive) == {"a", "c"}
        await write(partial, ("b",), 3, 3)
        assert await current(partial) == {"a", "b", "c"}
    finally:
        await partial.async_close()


async def test_favorite_with_disputed_clock_keeps_its_measurements(archive):
    month = "202610"
    value = {
        "travel_id": "disputed",
        "start_time": int(START.timestamp()),
        "start_time_format": "2026-10-01 12:00:00",
        "end_time": int(START.timestamp()) + 600,
        "duration": 600,
        "mileages": "1.20",
        "ec": 100,
    }
    rides = travel({"times": 1, "list": [value]}, month)
    assert "conflicting_time_representations" in rides.rides[0].issues
    await archive.async_record_month(SN, rides, NOW)
    for origin in (None, month):
        row = await async_archive_ride_row(
            archive,
            SN,
            origin,
            "disputed",
            device_id="device",
            vehicle_label="Bike",
            guard=lambda: True,
        )
        assert row and row["start_time"] is None and row["end_time"] is None
        assert row["warnings"] == ["conflicting_time_representations"]
        assert (row["duration_s"], row["distance_m"], row["energy_wh"]) == (600, 1200, 100)


async def test_unverified_empty_keeps_replay_until_proof_changes_both_page_orders(archive):
    month = "202610"
    empty = {"times": 0, "list": None}
    first = sample()
    await archive.async_record_month(SN, first, NOW, "0.1.7")
    await archive.async_record_month("other", sample(ids=("first",)), NOW, "0.1.7")
    received = NOW + timedelta(milliseconds=500)
    detail = build_record(
        Endpoint.TRIP_DETAIL, {"travel_id": "first", "mileages": "1.20"}, received, month
    )
    assert await archive.async_record_detail(SN, first.rides[0], received, raw=detail)
    # A restored summary can have the old complete flag without an original response.
    await archive.async_record_month(SN, travel(empty, month), NOW + timedelta(seconds=1), "0.1.7")
    now = NOW + timedelta(seconds=3)
    selection = await page(archive, limit=10, now=now)
    assert [row.ride.ride_id for row in selection.records] == ["first", "second", "third"]
    assert selection.months[0].list_complete is None
    assert selection.saved_detail_ids == {"first"}
    assert (await archive.async_latest(SN, now)).ride.ride_id == "third"
    assert (
        await archive.async_detail_summary(SN, "first", month, guard=lambda: True)
    ).detail_id == "first"
    assert (
        await archive.async_current_detail_summary(SN, "first", guard=lambda: True)
    ).query_month == month
    assert await archive.async_detail_summary(SN, "first", "202609", guard=lambda: True) is None
    before = {
        sort: (await page(archive, sort=sort, limit=1, now=now)).next_cursor
        for sort in ("asc", "desc")
    }
    assert all(before.values())
    version = await archive.async_catalog_version(SN)
    other_version = await archive.async_catalog_version("other")

    received = NOW + timedelta(seconds=2)
    raw = build_record(Endpoint.TRAVEL, empty, received, month, backend_version="0.1.7")
    assert await archive.async_record_month(SN, travel(empty, month), received, "0.1.7", raw=raw)
    after = await page(archive, now=now)
    assert after.months[0].list_complete is True and not after.records
    assert after.revision == selection.revision
    assert await archive.async_catalog_version(SN) != version
    assert await archive.async_catalog_version("other") == other_version
    for sort, cursor in before.items():
        with pytest.raises(ArchiveError) as err:
            await page(archive, sort=sort, limit=1, now=now, cursor=cursor)
        assert err.value.kind is ArchiveFailure.CURSOR
    assert await archive.async_latest(SN, now) is None
    assert await archive.async_current_detail_summary(SN, "first", guard=lambda: True) is None
    assert await archive.async_detail_summary(SN, "first", month, guard=lambda: True) is None
    assert (
        await archive.async_current_detail_summary("other", "first", guard=lambda: True)
    ).ride_id == "first"
    assert len((await archive.async_page(SN)).rides) == 3
    assert await archive.async_saved_detail_ids(SN, ("first",)) == {"first"}

    # A separate connection writes the test archive. Its change bypasses actor TEMP triggers.
    with closing(sqlite3.connect(archive.path)) as writer, writer:
        writer.execute("DELETE FROM month_sources WHERE month=?", (month,))
    restored = await page(archive, limit=10, now=now)
    assert len(restored.records) == 3 and restored.months[0].list_complete is None
    assert (
        await archive.async_current_detail_summary(SN, "first", guard=lambda: True)
    ).ride_id == "first"


@pytest.mark.parametrize(
    "field,value",
    [
        ("owner", "b" * 64),
        ("vehicle", "other"),
        ("revision", -1),
        ("start", "wrong"),
        ("end", "wrong"),
    ],
)
async def test_cursor_scope_and_revision_rejected(archive, field, value):
    await archive.async_record_month(SN, sample(), NOW)
    first = await page(archive)
    with pytest.raises(ArchiveError) as error:
        await page(archive, cursor=replace(first.next_cursor, **{field: value}))
    assert error.value.kind is ArchiveFailure.CURSOR


async def test_frozen_as_of_and_conflicting_time_skip_are_not_invented(archive):
    await archive.async_record_month(SN, sample(), NOW)
    first = await page(archive, limit=1)
    # Ongoing/future rows were not selected, even when the caller's clock advances.
    await archive.async_record_month("other", sample(start=NOW), NOW)
    with pytest.raises(ArchiveError):
        await page(archive, cursor=first.next_cursor)
    first = await page(archive, limit=1)
    final = await page(archive, limit=10, cursor=first.next_cursor, now=NOW + timedelta(days=1))
    assert final.next_cursor is None and len(final.records) == 2
    await archive.async_record_month(
        SN, sample(ids=("future",), start=NOW), NOW + timedelta(seconds=1)
    )
    assert not (await page(archive, limit=10)).records

    bad = replace(sample(ids=("bad",)).rides[0], issues=("conflicting_time_representations",))
    await archive.async_record_month(
        SN, replace(sample(ids=("bad",)), rides=(bad,)), NOW + timedelta(seconds=2)
    )
    result = await page(archive)
    assert result.skipped_conflicting_times == 1 and not result.records


async def test_departure_page_excludes_overnight_arrivals_and_binds_the_filter(archive):
    midnight = datetime(2026, 10, 5, 16, tzinfo=UTC)  # October 6 in Shanghai
    ids = ("overnight", "at-midnight", "later", "next-day")
    starts = (-180, 0, 3600, 86400)
    month = sample(ids=ids)
    rides = tuple(
        replace(
            ride,
            started_at=midnight + timedelta(seconds=offset),
            ended_at=midnight + timedelta(seconds=offset + 600),
        )
        for ride, offset in zip(month.rides, starts, strict=True)
    )
    await archive.async_record_month(SN, replace(month, rides=rides), NOW)
    bounds = (SN, midnight, midnight + timedelta(days=1), NOW)
    overlap = await archive.async_recorded_page(*bounds)
    assert [row.ride.ride_id for row in overlap.records] == list(ids[:3])
    first = await archive.async_recorded_page(*bounds, limit=1, departures_only=True)
    assert first.records[0].ride.ride_id == "at-midnight" and first.next_cursor
    with pytest.raises(ArchiveError) as mismatch:
        await archive.async_recorded_page(*bounds, cursor=first.next_cursor)
    assert mismatch.value.kind is ArchiveFailure.CURSOR
    second = await archive.async_recorded_page(
        *bounds, cursor=first.next_cursor, departures_only=True
    )
    assert [row.ride.ride_id for row in second.records] == ["later"]


async def test_end_date_matches_weekly_midnight_boundary_and_checks_previous_month(archive):
    midnight = datetime(2026, 9, 30, 16, tzinfo=UTC)
    cutoff = midnight + timedelta(days=2)
    bounds = (SN, midnight, midnight + timedelta(days=1), cutoff)

    def ride(key, start, end):
        return replace(
            sample(ids=(key,)).rides[0],
            started_at=midnight + timedelta(seconds=start),
            ended_at=midnight + timedelta(seconds=end),
        )

    previous = sample(ids=("at-midnight",), month="202609")
    await archive.async_record_month(
        SN,
        replace(previous, rides=(replace(ride("at-midnight", -60, 0), query_month="202609"),)),
        cutoff,
    )
    current = sample(ids=("within", "next-midnight"))
    await archive.async_record_month(
        SN,
        replace(current, rides=(ride("within", 5, 605), ride("next-midnight", 86300, 86400))),
        cutoff,
    )
    end_page = await archive.async_recorded_page(*bounds, limit=1, date_basis="end")
    assert [row.ride.ride_id for row in end_page.records] == ["at-midnight"]
    assert [row.month for row in end_page.months] == ["202609", "202610"]
    assert end_page.next_cursor
    more = await archive.async_recorded_page(*bounds, cursor=end_page.next_cursor, date_basis="end")
    assert [row.ride.ride_id for row in more.records] == ["within"]
    assert more.next_cursor is None
    overlap = await archive.async_recorded_page(*bounds)
    assert [row.ride.ride_id for row in overlap.records] == ["within", "next-midnight"]
    with pytest.raises(ArchiveError) as mismatched:
        await archive.async_recorded_page(
            *bounds, cursor=end_page.next_cursor, date_basis="departure"
        )
    assert mismatched.value.kind is ArchiveFailure.CURSOR
    with pytest.raises(ValueError):
        await archive.async_recorded_page(*bounds, date_basis="end", departures_only=True)


@pytest.mark.parametrize("budget,value", [("MAX_TIMELINE_RIDES", 1), ("MAX_TIMELINE_BYTES", 1)])
async def test_scan_budget_is_explicit_and_never_pauses_writes(archive, monkeypatch, budget, value):
    await archive.async_record_month(SN, sample(), NOW)
    monkeypatch.setattr(archive_browse, budget, value)
    with pytest.raises(ArchiveError) as error:
        await page(archive)
    assert error.value.kind is ArchiveFailure.BUDGET
    assert not archive.write_paused


@pytest.mark.parametrize("limit", [0, 101, True, 1.5])
async def test_actor_rejects_invalid_page_size(archive, limit):
    with pytest.raises(ValueError):
        await page(archive, limit=limit)


async def test_month_metadata_budget_and_empty_valid_range(archive, monkeypatch):
    await archive.async_record_month(SN, sample(ids=()), NOW)
    assert not (await page(archive)).records
    monkeypatch.setattr(archive_browse, "MAX_TIMELINE_BYTES", 1)
    with pytest.raises(ArchiveError) as error:
        await page(archive)
    assert error.value.kind is ArchiveFailure.BUDGET
    with pytest.raises(ValueError):
        await archive.async_recorded_page(SN, NOW, START, NOW)
    with pytest.raises(ValueError):
        await archive.async_recorded_page(SN, NOW - timedelta(days=1831), NOW, NOW)


async def test_continuations_are_bounded_expire_on_ttl_clock_reversal_and_clear(archive):
    await archive.async_record_month(SN, sample(), NOW)
    cursor = (await page(archive)).next_cursor
    store = RecordedCursors()
    tokens = [store.put(cursor, NOW) for _ in range(9)]
    assert store.get(tokens[0], NOW) is None
    assert store.get(tokens[-1], NOW) == cursor
    assert store.get(tokens[-1], NOW + timedelta(seconds=900)) is None
    token = store.put(cursor, NOW)
    assert store.get(token, START) is None
    token = store.put(cursor, NOW)
    store.clear()
    assert store.get(token, NOW) is None


@pytest.fixture(autouse=True)
def recorded_clock(freezer):
    freezer.move_to(NOW)


@pytest.fixture
async def device(hass, entry, app_client, freezer):
    freezer.move_to(NOW)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(NOW + timedelta(seconds=1))
    await entry.runtime_data.coordinator.statistics.async_record(
        SN, sample(), NOW + timedelta(seconds=1)
    )
    await hass.async_block_till_done()
    app_client.reset_mock()
    return next(
        row.id
        for row in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if ("ninebot", SN) in row.identifiers
    )


def data(device, **kwargs):
    return {"device_id": device, "start_date": "2026-08-01", "end_date": "2026-10-08", **kwargs}


async def call(hass, device, *, context=None, **kwargs):
    return await hass.services.async_call(
        "ninebot",
        "get_recorded_trips",
        data(device, **kwargs),
        blocking=True,
        return_response=True,
        context=context,
    )


async def test_action_rejects_conflicting_date_rules_before_reading(hass, entry, device):
    archive = entry.runtime_data.coordinator.statistics.archive
    with patch.object(archive, "async_recorded_page") as read:
        with pytest.raises(HomeAssistantError) as caught:
            await call(hass, device, date_basis="end", departures_only=True)
        assert caught.value.translation_key == "recorded_range"
        read.assert_not_called()


async def test_action_offline_pagination_no_cloud_no_large_state(hass, entry, app_client, device):
    co = entry.runtime_data.coordinator
    co._invalidate_auth()
    original = co.data[SN]
    assert hass.services.supports_response("ninebot", "get_recorded_trips") is SupportsResponse.ONLY
    first = await call(hass, device, limit=1)
    assert first["source_mode"] == "ride_archive"
    assert first["rides"][0]["precision"]["mileages"] == 2
    assert first["rides"][0]["detail_saved"] is False
    assert first["rides"][0]["received_at"] == (NOW + timedelta(seconds=1)).isoformat()
    assert first["coverage"]["missing_months"] == ["202608"]
    assert not first["coverage"]["all_observed_lists_complete"]
    assert first["coverage"]["upstream_history_complete"] == "unverified"
    last = await call(hass, device, cursor=first["next_cursor"])
    assert len(last["rides"]) == 2 and last["next_cursor"] is None
    assert all(not row["speed_samples"] and "track" not in row for row in last["rides"])
    assert co.data[SN] is original
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()
    app_client.async_control.assert_not_awaited()


async def test_action_departure_hours_counts_each_page_in_shanghai(hass, entry, device, freezer):
    midnight = datetime(2026, 10, 5, 16, tzinfo=UTC)
    offsets = (-180, 0, 7 * 3600, 7 * 3600 + 60, 86400)
    month = sample(ids=("overnight", "midnight", "morning", "later", "next-day"))
    rides = tuple(
        replace(
            ride,
            started_at=midnight + timedelta(seconds=offset),
            ended_at=midnight + timedelta(seconds=offset + 600),
        )
        for ride, offset in zip(month.rides, offsets, strict=True)
    )
    received = NOW + timedelta(seconds=2)
    freezer.move_to(received)
    await entry.runtime_data.coordinator.statistics.async_record(
        SN, replace(month, rides=rides), received
    )
    filters = {"start_date": "2026-10-06", "end_date": "2026-10-06", "sort": "desc", "limit": 2}
    first = await call(hass, device, projection="departure_hours", **filters)
    assert first["date_basis"] == "departure" and first["range"]["time_zone"] == "Asia/Shanghai"
    assert "rides" not in first
    assert first["departure_hours"] == [0] * 7 + [2] + [0] * 16
    assert first["coverage"]["has_unplaced_departures"] is False
    assert first["pagination"] == {"returned": 2, "has_more": True}
    last = await call(
        hass, device, projection="departure_hours", cursor=first["next_cursor"], **filters
    )
    assert last["departure_hours"] == [1] + [0] * 23
    assert "has_unplaced_departures" not in last["coverage"]
    assert last["next_cursor"] is None
    archive = entry.runtime_data.coordinator.statistics.archive
    with patch.object(archive, "async_recorded_page", wraps=archive.async_recorded_page) as read:
        report = await call(hass, device, projection="departure_profile", **filters)
    read.assert_awaited_once()
    assert report == {
        "start_date": "2026-10-06",
        "end_date": "2026-10-06",
        "time_zone": "Asia/Shanghai",
        "status": "observed",
        "observed_rides": 3,
        "departure_hours": [1] + [0] * 6 + [2] + [0] * 16,
        "peak_hours": [7],
    }
    fallback = await call(hass, device, **filters)
    assert fallback["date_basis"] == "overlap" and "departure_hours" not in fallback
    assert len(fallback["rides"]) == 2
    assert "has_unplaced_departures" not in fallback["coverage"]
    with pytest.raises(HomeAssistantError) as error:
        await call(hass, device, projection="departure_hours", date_basis="end", **filters)
    assert error.value.translation_key == "departure_hour_basis"


async def test_departure_profile_distinguishes_month_coverage_partial_and_zero(hass, entry, device):
    archive = entry.runtime_data.coordinator.statistics.archive
    # Setup already observed the current and previous months with newer receipts.
    first_month, last_month = "202508", "202509"
    dates = {"start_date": "2025-08-31", "end_date": "2025-09-30"}
    scope = {**dates, "time_zone": "Asia/Shanghai"}
    august_close = datetime(2025, 8, 31, 16, tzinfo=UTC)
    september_close = datetime(2025, 9, 30, 16, tzinfo=UTC)

    async def report():
        return await call(hass, device, projection="departure_profile", **dates)

    assert await report() == {**scope, "status": "insufficient_evidence"}
    august = sample(("august",), month=first_month, start=august_close - timedelta(hours=6))
    september_start = september_close - timedelta(hours=17)
    timed = sample(("september",), month=last_month, start=september_start)
    await archive.async_record_month(SN, timed, september_close)
    await archive.async_record_month(SN, august, august_close - timedelta(seconds=1))
    counts = [0] * 24
    counts[7] = counts[18] = 1
    observed = {
        **scope,
        "status": "observed",
        "observed_rides": 2,
        "departure_hours": counts,
        "peak_hours": [7, 18],
    }
    partial = {**observed, "status": "partial"}
    assert await report() == partial  # August's receipt was still August 31 in Shanghai.
    await archive.async_record_month(SN, august, august_close)
    assert await report() == observed

    received = september_close + timedelta(seconds=1)
    september = sample(("september", "untimed"), month=last_month, start=september_start)
    untimed = replace(september.rides[1], ended_at=None)
    await archive.async_record_month(
        SN, replace(september, rides=(september.rides[0], untimed)), received
    )
    assert await report() == partial

    payload = {"times": 0, "list": []}
    received += timedelta(seconds=1)
    for month in (first_month, last_month):
        raw = build_record(Endpoint.TRAVEL, payload, received, month, backend_version="0.1.7")
        await archive.async_record_month(SN, travel(payload, month), received, "0.1.7", raw=raw)
    assert await report() == {
        **observed,
        "observed_rides": 0,
        "departure_hours": [0] * 24,
        "peak_hours": [],
    }


async def test_departure_profile_requires_closed_dates_and_caps_the_match(
    hass, entry, device, freezer
):
    archive = entry.runtime_data.coordinator.statistics.archive
    with patch.object(archive, "async_recorded_page", wraps=archive.async_recorded_page) as read:
        for start, end in (
            ("2026-09-06", "2026-10-07"),  # 32 days
            ("2026-10-07", "2026-10-06"),
            ("2026-10-08", "2026-10-08"),  # Still the current Shanghai date.
        ):
            with pytest.raises(HomeAssistantError) as error:
                await call(
                    hass, device, projection="departure_profile", start_date=start, end_date=end
                )
            assert error.value.translation_key == "departure_profile_range"
        read.assert_not_awaited()

    dates = {"start_date": "2026-10-07", "end_date": "2026-10-07"}
    ids = tuple(f"ride-{index:03}" for index in range(501))
    for size, expected in ((500, "observed"), (501, "range_too_large")):
        received = NOW + timedelta(seconds=size)
        freezer.move_to(received)
        await archive.async_record_month(SN, sample(ids=ids[:size]), received)
        report = await call(hass, device, projection="departure_profile", **dates)
        assert report["status"] == expected
        if size == 500:
            assert report["observed_rides"] == 500 and report["peak_hours"] == [18]
        else:
            assert report == {**dates, "time_zone": "Asia/Shanghai", "status": expected}


async def test_calendar_events_follow_archive_identity_and_calendar_read_permission(
    hass, entry, device, app_client
):
    archive = entry.runtime_data.coordinator.statistics.archive
    calendar = next(
        row.entity_id
        for row in er.async_entries_for_device(er.async_get(hass), device)
        if row.domain == "calendar"
    )
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = False
    user.permissions.check_entity.side_effect = lambda entity, perm: entity == calendar
    context = Context(user_id="calendar-reader")
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        page = await call(hass, device, context=context, projection="calendar_events")
        user.is_active = False
        with pytest.raises(Unauthorized):
            await call(hass, device, context=context, projection="calendar_events")
    assert "rides" not in page and page["pagination"]["returned"] == 3
    assert page["date_basis"] == "end" and page["coverage"]["has_unplaced_endings"] is False
    event = page["events"][0]
    assert set(event) == {
        "calendar_uid",
        "start_time",
        "end_time",
        "distance_m",
        "duration_s",
        "energy_wh",
        "precision",
        "warnings",
    }
    assert event["distance_m"] == 1200 and event["precision"]["mileages"] == 2
    ride = sample().rides[0]
    uid = event["calendar_uid"]
    assert uid == calendar_event(ride, archive.owner, SN)["calendar_uid"]
    corrected = replace(ride, ended_at=NOW, query_month="202611", energy_raw=0)
    assert calendar_event(corrected, archive.owner, SN)["calendar_uid"] == uid
    assert calendar_event(ride, "another-owner", SN)["calendar_uid"] != uid
    assert calendar_event(ride, archive.owner, "another-vehicle")["calendar_uid"] != uid
    assert len({row["calendar_uid"] for row in page["events"]}) == 3
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()


async def test_native_track_review_separates_saved_route_latest_simplification_and_missing(
    hass, entry, device, app_client
):
    archive = entry.runtime_data.coordinator.statistics.archive
    first, second, _ = sample().rides
    sampled = "10,20,1,4;10.001,20,2,5;10.002,20,3,6"
    pair = "10,20,1,4;10.002,20,3,6"
    for offset, ride, body in (
        (2, first, {"trail": sampled}),
        (3, first, {"trail": pair, "is_show_simple_point": True}),
        (4, second, {"trail": pair}),
    ):
        at = NOW + timedelta(seconds=offset)
        raw = build_record(Endpoint.TRIP_DETAIL, {"travel_id": ride.ride_id, **body}, at, "202610")
        assert await archive.async_record_detail(SN, ride, at, raw=raw)

    before = archive.path.read_bytes()
    result = await call(hass, device, projection="track_availability", limit=2)
    assert result["date_basis"] == "end" and "rides" not in result
    assert result["counts_on_page"] == {"sampled_unverified": 1, "two_samples": 1}
    preserved, two_points = result["track_availability"]
    assert (preserved["ride_id"], preserved["valid_points"]) == ("first", 3)
    assert preserved["latest_kind"] == "server_simplified" and preserved["latest_simplified"]
    assert two_points["latest_simplified"] is None and two_points["detail_saved"]
    assert not {"trail", "track", "coordinates", "vehicle", "geometry_hash"} & preserved.keys()
    later = await call(hass, device, projection="track_availability", cursor=result["next_cursor"])
    assert later["counts_on_page"] == {"missing_detail": 1}
    assert later["track_availability"][0]["geometry_kind"] is None
    assert not later["pagination"]["has_more"]
    assert archive.path.read_bytes() == before
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()

    calendar = next(
        row.entity_id
        for row in er.async_entries_for_device(er.async_get(hass), device)
        if row.domain == "calendar"
    )
    permitted = SimpleNamespace(is_active=True, permissions=Mock())
    permitted.permissions.access_all_entities.return_value = False
    permitted.permissions.check_entity.side_effect = lambda entity, perm: entity == calendar
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(side_effect=[permitted, None])),
        pytest.raises(Unauthorized),
    ):
        await call(
            hass, device, context=Context(user_id="archive-reader"), projection="track_availability"
        )


async def test_preservation_window_script_uses_shanghai_dates_and_reports_coverage(
    hass, device, app_client, freezer, tmp_path
):
    from pathlib import Path
    from shutil import copyfile
    from zoneinfo import ZoneInfo

    from homeassistant.setup import async_setup_component

    zone = ZoneInfo("Asia/Shanghai")
    day = START.astimezone(zone).date()
    look_ahead = day + timedelta(days=180)
    # At five minutes past midnight the UTC calendar is still on the previous date.
    freezer.move_to(datetime(look_ahead.year, look_ahead.month, look_ahead.day, 0, 5, tzinfo=zone))
    path = Path("ninebot/track_preservation_window.yaml")

    def install():
        destination = tmp_path / "blueprints" / "script" / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(Path("blueprints") / "script" / path, destination)

    await hass.async_add_executor_job(install)
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "track_review": {
                    "use_blueprint": {"path": path.as_posix(), "input": {"vehicle": device}}
                }
            }
        },
    )
    report = await hass.services.async_call(
        "script", "track_review", {}, blocking=True, return_response=True
    )
    assert (report["range"]["start_date"], report["range"]["end_date"]) == (
        day.isoformat(),
        (day + timedelta(days=6)).isoformat(),
    )
    assert report["track_summary"]["status"] == "partial"
    assert report["track_summary"]["reasons"] == ["unclosed_dates"]
    assert report["track_summary"]["missing_details"] is None
    assert "reminder" not in report
    assert report["counts_on_page"] == {"missing_detail": 3}
    assert report["pagination"] == {"has_more": False, "returned": 3}
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()


async def test_track_review_distinguishes_unobserved_dates_from_a_verified_empty_day():
    from custom_components.ninebot.archive_browse import RecordedMonth, RecordedPage
    from custom_components.ninebot.month_enumeration import RecordedEnumeration
    from custom_components.ninebot.track_review import async_review

    end = (NOW - timedelta(days=1)).date()
    month = RecordedMonth("202610", NOW, True, 0, 0)
    first = RecordedPage((), 1, None, (month,), 0, has_unplaced_endings=False, track_status={})

    async def review(*pages):
        result = await async_review(
            AsyncMock(side_effect=pages),
            AsyncMock(),
            limit=100,
            months=["202610"],
            end_date=end,
            now=NOW,
        )
        return result.summary()

    assert (await review(first))["missing_details"] == 0
    missing = await review(replace(first, months=(), has_unplaced_endings=True))
    assert missing["missing_details"] is None
    assert missing["reasons"] == ["unplaced_endings", "missing_month"]
    for complete, reason in ((False, "incomplete_month"), (None, "unknown_month")):
        result = await review(replace(first, months=(replace(month, list_complete=complete),)))
        assert result["reasons"] == [reason]
    # A complete pagination chain must postdate the day even on its oldest page.
    previous = RecordedEnumeration(2, 0, NOW, NOW - timedelta(days=1))
    revised = replace(month, list_complete=False, enumeration=previous)
    assert (await review(replace(first, months=(revised,))))["reasons"] == ["unclosed_dates"]
    pending = replace(first, next_cursor=object())
    for failure, reason in (
        (TimeoutError(), "time_limit"),
        (ArchiveError(ArchiveFailure.BUSY), "interrupted"),
    ):
        result = await review(pending, failure)
        assert result["reasons"] == [reason] and result["missing_details"] is None
    with pytest.raises(ArchiveError) as failed:
        await review(TimeoutError())
    assert failed.value.kind is ArchiveFailure.BUSY
    with pytest.raises(ArchiveError) as failed:
        await review(replace(first, track_status=None))
    assert failed.value.kind is ArchiveFailure.OBJECT


async def test_window_aggregates_101_rides_without_draining_the_public_cursor(
    hass, entry, device, app_client, freezer
):
    from custom_components.ninebot import track_review

    db = entry.runtime_data.coordinator.statistics.archive
    month = sample(tuple(f"ride-{i:03}" for i in range(101)))
    at = NOW + timedelta(seconds=3)
    await db.async_record_month(SN, month, at)
    pair = "10,20,1,4;10.002,20,3,6"
    many = "10,20,1,4;10.001,20,2,5;10.002,20,3,6"
    for offset, (index, trail, simplified) in enumerate(
        [(0, many, False), (0, pair, True), (1, pair, False), (2, pair, True)], 1
    ):
        ride = month.rides[index]
        body = {"travel_id": ride.ride_id, "trail": trail}
        if simplified:
            body["is_show_simple_point"] = True
        saved = at + timedelta(seconds=offset)
        assert await db.async_record_detail(
            SN, ride, saved, raw=build_record(Endpoint.TRIP_DETAIL, body, saved, "202610")
        )
    freezer.move_to(at + timedelta(seconds=10))
    dates = {"start_date": "2026-10-07", "end_date": "2026-10-07"}

    async def check(context=None):
        return await hass.services.async_call(
            "ninebot",
            "review_track_window",
            {"device_id": device, **dates},
            blocking=True,
            return_response=True,
            context=context,
        )

    before = db.path.read_bytes()
    result = await check()
    assert "reminder" not in result
    summary = result["track_summary"]
    assert result["counts_on_page"]["missing_detail"] == 97
    assert (summary["status"], summary["pages_read"], summary["observed_rides"]) == (
        "complete",
        2,
        101,
    )
    assert summary["counts"] == {
        "missing_detail": 98,
        "two_samples": 1,
        "server_simplified": 1,
        "sampled_unverified": 1,
    }
    assert summary["missing_details"] == 98 and summary["preserved_after_simplification"] == 1
    assert len(summary["missing_examples"]) == 3
    assert "10.002" not in str(result)
    last = await call(
        hass, device, projection="track_availability", cursor=result["next_cursor"], **dates
    )
    assert last["counts_on_page"] == {"missing_detail": 1} and "track_summary" not in last
    with patch.object(track_review, "MAX_REVIEW_PAGES", 1):
        partial = (await check())["track_summary"]
    assert partial["status"] == "partial" and partial["missing_details"] is None
    assert partial["observed_rides"] == 100 and partial["reasons"] == ["page_limit"]
    assert before == db.path.read_bytes()

    # Change this vehicle's indexed detail between pages. The rerun must
    # replace the first page and all counts, without stitching snapshots.
    original = db.async_recorded_page
    reads = []

    async def changing(*args, **kwargs):
        page = await original(*args, **kwargs)
        reads.append(kwargs["limit"])
        if len(reads) == 1:
            saved = at + timedelta(seconds=8)
            assert await db.async_record_detail(
                SN,
                month.rides[3],
                saved,
                raw=build_record(Endpoint.TRIP_DETAIL, {"trail": pair}, saved, "202610"),
            )
        return page

    with patch.object(db, "async_recorded_page", changing):
        revised = await check()
    assert len(reads) == 3
    assert revised["track_summary"]["missing_details"] == 97
    assert revised["counts_on_page"]["missing_detail"] == 96

    async def never_stable(*args, **kwargs):
        if kwargs["cursor"]:
            raise ArchiveError(ArchiveFailure.CURSOR)
        return await original(*args, **kwargs)

    with patch.object(db, "async_recorded_page", AsyncMock(side_effect=never_stable)) as read:
        response = await check()
    changed = response["track_summary"]
    assert response["next_cursor"] is None and not response["pagination"]["has_more"]
    assert read.await_count == 4 and changed["reasons"] == ["archive_changed"]
    assert changed["missing_details"] is None
    with (
        patch.object(track_review, "MAX_REVIEW_PAGES", 2),
        patch.object(db, "async_recorded_page", never_stable),
    ):
        exhausted = await check()
    assert exhausted["track_summary"]["reasons"] == ["archive_changed", "page_limit"]
    assert exhausted["next_cursor"] is None
    user = SimpleNamespace(is_active=True, permissions=Mock())
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(side_effect=[user, user, None])),
        pytest.raises(Unauthorized),
    ):
        await check(Context(user_id="revoked-before-delivery"))
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()


async def test_opt_in_track_notice_only_after_a_complete_new_risk(
    hass, entry, device, app_client, freezer
):
    import asyncio

    from custom_components.ninebot import track_reminders

    at = START + timedelta(days=180)
    freezer.move_to(at)
    db = entry.runtime_data.coordinator.statistics.archive
    dates = {"start_date": "2026-10-07", "end_date": "2026-10-07"}

    async def notify(context=None, **overrides):
        return await hass.services.async_call(
            "ninebot",
            "review_track_window",
            {**dates, "device_id": device, "notify": True, **overrides},
            blocking=True,
            return_response=True,
            context=context,
        )

    reader = SimpleNamespace(is_active=True, is_admin=False, permissions=Mock())
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(return_value=reader)),
        pytest.raises(Unauthorized),
    ):
        await notify(Context(user_id="reader"))
    with pytest.raises(HomeAssistantError):
        await notify(start_date="2026-10-06")

    with (
        patch.object(track_reminders.persistent_notification, "async_create") as send,
        patch.object(track_reminders.persistent_notification, "async_dismiss") as dismiss,
    ):
        incomplete = await notify(end_date="2026-10-08")
        assert incomplete["reminder"] == {"status": "incomplete", "new_missing_count": None}
        send.assert_not_called()
        # No notification can be deduplicated safely until its ledger is durable.
        for stage in ("async_load", "async_save"):
            store = AsyncMock()
            store.async_load.return_value = {}
            getattr(store, stage).side_effect = OSError("synthetic storage outage")
            with patch.object(track_reminders, "_store", return_value=store):
                failed = await notify()
            assert failed["reminder"] == {
                "status": "storage_unavailable",
                "new_missing_count": None,
            }
            assert failed["track_summary"]["missing_details"] == 3
            send.assert_not_called()
        first, second = await asyncio.gather(notify(), notify(sort="desc"))
        assert sorted(r["reminder"]["new_missing_count"] for r in (first, second)) == [0, 3]
        send.assert_called_once()
        assert "first" not in send.call_args.args[1] and SN not in send.call_args.args[1]
        # A fresh Store instance reads the durable set. It contains no raw ride IDs.
        ledger = await track_reminders._store(hass, entry.entry_id).async_load()
        assert ledger and "first" not in str(ledger) and SN not in str(ledger)
        assert (await notify())["reminder"]["new_missing_count"] == 0
        for ride in sample().rides:
            assert await db.async_record_detail(
                SN, ride, at, raw=build_record(Endpoint.TRIP_DETAIL, {"trail": ""}, at, "202610")
            )
        resolved = await notify()
        assert resolved["track_summary"]["missing_details"] == 0
        assert resolved["reminder"]["new_missing_count"] == 0
        dismiss.assert_called_once_with(hass, send.call_args.kwargs["notification_id"])
        send.assert_called_once()
    app_client.async_get_trip_detail.assert_not_awaited()


async def test_hourly_coverage_counts_possible_untimed_departures_only_in_scope(archive):
    midnight = datetime(2026, 10, 5, 16, tzinfo=UTC)
    tomorrow = midnight + timedelta(days=1)

    async def coverage():
        page = await archive.async_recorded_page(
            SN, midnight, tomorrow, NOW, date_basis="departure", check_departure_coverage=True
        )
        return page.has_unplaced_departures

    for index, (start, end, expected) in enumerate(
        (
            (None, midnight - timedelta(seconds=1), False),
            (tomorrow, None, False),
            (midnight, None, True),
            (midnight + timedelta(hours=1), midnight, True),
            (None, tomorrow, True),
            (None, None, True),
        )
    ):
        raw = {
            "travel_id": f"untimed-{index}",
            "mileages": "0.7",
            **({"start_time": int(start.timestamp())} if start is not None else {}),
            **({"end_time": int(end.timestamp())} if end is not None else {}),
        }
        snapshot = travel({"times": 1, "list": [raw]}, "202610")
        await archive.async_record_month(SN, snapshot, NOW + timedelta(seconds=index))
        assert await coverage() is expected


async def test_calendar_end_coverage_counts_only_current_and_retained_possible_intervals(archive):
    midnight = datetime(2026, 10, 5, 16, tzinfo=UTC)
    tomorrow = midnight + timedelta(days=1)
    arrived = int(midnight.timestamp()) + 90
    normal = {"travel_id": "normal", "start_time": arrived - 60, "end_time": arrived}

    async def record(vehicle, rows, seconds, *, count=None):
        snapshot = travel({"times": len(rows) if count is None else count, "list": rows}, "202610")
        await archive.async_record_month(vehicle, snapshot, NOW + timedelta(seconds=seconds))

    async def check(vehicle):
        page = await archive.async_recorded_page(
            vehicle,
            midnight,
            tomorrow,
            NOW + timedelta(hours=1),
            date_basis="end",
            check_end_coverage=True,
        )
        assert [row.ride.ride_id for row in page.records] == ["normal"]
        return page.has_unplaced_endings

    for index, (start, end, expected) in enumerate(
        (
            (None, arrived, True),
            (arrived + 1, arrived, True),
            (arrived, arrived, True),
            (arrived, None, True),
            (None, None, True),
            (None, int(midnight.timestamp()) - 1, False),
            (int(tomorrow.timestamp()), None, False),
        )
    ):
        missing = {"travel_id": f"untimed-{index}", "mileages": "0.7"}
        if start is not None:
            missing["start_time"] = start
        if end is not None:
            missing["end_time"] = end
        vehicle = f"calendar-{index}"
        await record(vehicle, [normal, missing], 0)
        assert await check(vehicle) is expected
        await record(vehicle, [normal], 1, count=2)
        assert await check(vehicle) is expected
        await record(vehicle, [normal], 2)
        assert await check(vehicle) is False


async def test_action_scope_revision_expiry_range_and_unload(
    hass, entry, app_client, device, freezer
):
    first = await call(hass, device, limit=1)
    with pytest.raises(HomeAssistantError) as error:
        await call(hass, device, cursor=first["next_cursor"], end_date="2026-10-07")
    assert error.value.translation_key == "history_cursor"
    await entry.runtime_data.coordinator.statistics.async_record(
        SN, sample(ids=("new",)), NOW + timedelta(seconds=2)
    )
    with pytest.raises(HomeAssistantError) as error:
        await call(hass, device, cursor=first["next_cursor"])
    assert error.value.translation_key == "history_cursor"
    freezer.move_to(NOW + timedelta(seconds=901))
    with pytest.raises(HomeAssistantError):
        await call(hass, device, cursor=first["next_cursor"])
    for start, end in (
        ("2026-10-09", "2026-10-08"),
        ("2000-01-01", "2026-10-08"),
        ("2000-01-01", "2000-01-02"),
    ):
        with pytest.raises(HomeAssistantError) as error:
            await call(hass, device, start_date=start, end_date=end)
        assert error.value.translation_key == "recorded_range"
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError):
        await call(hass, device)


async def test_action_rejects_budget_unavailable_and_late_ownership(
    hass, entry, device, monkeypatch
):
    co = entry.runtime_data.coordinator
    archive = co.statistics.archive
    actual = archive.async_recorded_page
    for kind, key in (
        (ArchiveFailure.BUDGET, "recorded_range"),
        (ArchiveFailure.BUSY, "calendar_unavailable"),
        (ArchiveFailure.CURSOR, "history_cursor"),
    ):
        monkeypatch.setattr(
            archive, "async_recorded_page", AsyncMock(side_effect=ArchiveError(kind))
        )
        with pytest.raises(HomeAssistantError) as error:
            await call(hass, device)
        assert error.value.translation_key == key
    assert not archive.write_paused

    async def lose_owner(*args, **kwargs):
        result = await actual(*args, **kwargs)
        co._ownership[SN] = co._ownership.get(SN, 0) + 1
        return result

    monkeypatch.setattr(archive, "async_recorded_page", lose_owner)
    with pytest.raises(HomeAssistantError) as error:
        await call(hass, device)
    assert error.value.translation_key == "query_unavailable"
    with pytest.raises(HomeAssistantError) as error:
        await call(
            hass,
            device,
            projection="departure_profile",
            start_date="2026-10-07",
            end_date="2026-10-07",
        )
    assert error.value.translation_key == "query_unavailable"
    co.statistics.archive_ready = False
    with pytest.raises(HomeAssistantError) as error:
        await call(hass, device)
    assert error.value.translation_key == "calendar_unavailable"


async def test_native_first_ride_date_filters_scalar_output_and_rechecks_access(
    hass, device, entry, app_client, monkeypatch, freezer
):
    async def read():
        return await hass.services.async_call(
            "ninebot",
            "get_first_ride_date",
            {"device_id": device},
            blocking=True,
            return_response=True,
        )

    archive = entry.runtime_data.coordinator.statistics.archive
    first = await read()
    assert first["status"] == "found" and first["first_departure_date"] == "2026-10-07"
    assert first["anniversary_years_today"] is None and first["time_zone"] == "Asia/Shanghai"
    assert not ({"device_id", "ride_id", "started_at", "track"} & first.keys())
    freezer.move_to(datetime(2027, 10, 6, 16, tzinfo=UTC))
    assert (await read())["anniversary_years_today"] == 1
    actual = archive.async_first_departure_date

    async def revoke(*args):
        value = await actual(*args)
        co = entry.runtime_data.coordinator
        co._ownership[SN] = co._ownership.get(SN, 0) + 1
        return value

    monkeypatch.setattr(archive, "async_first_departure_date", revoke)
    with pytest.raises(HomeAssistantError) as error:
        await read()
    assert error.value.translation_key == "query_unavailable"
    app_client.async_get_travel.assert_not_awaited()


async def test_ride_anniversary_runs_once_per_local_year(hass):
    from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
    from homeassistant.helpers.template import Template
    from homeassistant.setup import async_setup_component
    from homeassistant.util.yaml import load_yaml

    config = BLUEPRINT_SCHEMA(load_yaml("blueprints/automation/ninebot/ride_anniversary.yaml"))

    helper = "input_text.ride_anniversary"
    assert await async_setup_component(
        hass, "input_text", {"input_text": {"ride_anniversary": {"name": "Ride anniversary"}}}
    )
    await hass.async_block_till_done()
    assert hass.states.get(helper).state == "unknown"
    predicate = Template(config["actions"][2]["value_template"], hass)
    years_template = Template(config["actions"][1]["variables"]["anniversary_years"], hass)
    receipt = {
        "status": "found",
        "first_departure_date": "2023-11-01",
        "as_of_date": "2026-11-02",
        "anniversary_years_today": None,
    }
    local = {"receipt": receipt, "notice_date": "2026-11-01"}
    values = {
        **local,
        "year_helper": helper,
        "anniversary_years": years_template.async_render(local),
    }
    assert values["anniversary_years"] == 3 and predicate.async_render(values) is True
    assert predicate.async_render({**values, "year_helper": "input_text.missing"}) is False
    await hass.services.async_call(
        "input_text", "set_value", {"entity_id": helper, "value": "2026"}, blocking=True
    )
    assert predicate.async_render(values) is False
    attributes = dict(hass.states.get(helper).attributes)
    for previous, expected in (
        ("", True),
        ("2025", True),
        ("2027", False),
        ("unavailable", False),
        ("edited", False),
    ):
        hass.states.async_set(helper, previous, attributes)
        assert predicate.async_render(values) is expected
    hass.states.async_set(helper, "", {**attributes, "max": 3})
    assert predicate.async_render(values) is False
    assert years_template.async_render({**local, "notice_date": "2026-11-02"}) == 0
    assert (
        years_template.async_render(
            {**local, "receipt": {"status": "no_valid_record", "first_departure_date": None}}
        )
        == 0
    )


async def test_user_permissions_before_reads_and_detail_cloud(hass, entry, app_client, device):
    rows = er.async_entries_for_device(er.async_get(hass), device)
    calendar = next(row.entity_id for row in rows if row.domain == "calendar")
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = False
    user.permissions.check_entity.return_value = False
    context = Context(user_id="synthetic-restricted-reader")
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        with pytest.raises(Unauthorized):
            await call(hass, device, context=context)
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                "ninebot",
                "get_trip_detail",
                {"device_id": device, "ride_id": "first"},
                blocking=True,
                return_response=True,
                context=context,
            )
        app_client.async_get_trip_detail.assert_not_awaited()
        user.permissions.check_entity.side_effect = lambda entity, perm: entity == calendar
        assert (await call(hass, device, context=context))["rides"]
        user.permissions.access_all_entities.return_value = True
        assert (await call(hass, device, context=context))["rides"]
        user.is_active = False
        with pytest.raises(Unauthorized):
            await call(hass, device, context=context)
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=None)):
        with pytest.raises(Unauthorized):
            await call(hass, device, context=context)


async def test_permissions_rechecked_after_read_and_gps_needs_tracker(hass, entry, device):
    from homeassistant.core import ServiceCall

    from custom_components.ninebot.services import async_check_history_access

    rows = er.async_entries_for_device(er.async_get(hass), device)
    calendar = next(row.entity_id for row in rows if row.domain == "calendar")
    tracker = next(row.entity_id for row in rows if row.domain == "device_tracker")
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = False
    user.permissions.check_entity.side_effect = lambda entity, perm: entity == calendar
    context = Context(user_id="synthetic-restricted-reader")
    service = ServiceCall(
        hass, "ninebot", "get_trip_detail", {"device_id": device}, context=context
    )
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        with pytest.raises(Unauthorized):
            await async_check_history_access(hass, service, entry.entry_id, include_track=True)
        user.permissions.check_entity.side_effect = lambda entity, perm: (
            entity in (calendar, tracker)
        )
        await async_check_history_access(hass, service, entry.entry_id, include_track=True)
    with patch.object(hass.auth, "async_get_user", AsyncMock(side_effect=[user, None])):
        with pytest.raises(Unauthorized):
            await call(hass, device, context=context)


@pytest.mark.parametrize("value", ["2026-02-30", "2026-1-02", "２０２６-10-08", 20261008, True])
def test_date_schema_rejects_ambiguous_values(value):
    with pytest.raises(vol.Invalid):
        business_date(value)


def test_schema_no_cloud_or_track_switches():
    assert business_date("2026-10-08") == "2026-10-08"
    for extra in ({"include_track": True}, {"refresh": True}, {"limit": True}):
        with pytest.raises(vol.Invalid):
            RECORDED_SCHEMA(data("synthetic-device", **extra))


async def test_page_detail_flags_share_rows_revision_when_a_detail_is_saved_after_read(
    hass, entry, app_client, device, monkeypatch
):
    archive = entry.runtime_data.coordinator.statistics.archive
    original = archive.async_recorded_page
    injected = False

    async def interleave(*args, **kwargs):
        nonlocal injected
        result = await original(*args, **kwargs)
        if not injected:
            injected = True
            ride = result.records[0].ride
            received = NOW + timedelta(seconds=5)
            raw = build_record(
                Endpoint.TRIP_DETAIL,
                {"travel_id": ride.ride_id, "mileages": 1.2},
                received,
                ride.query_month,
            )
            assert await archive.async_record_detail(SN, ride, received, raw=raw)
        return result

    monkeypatch.setattr(archive, "async_recorded_page", interleave)
    first = await call(hass, device, limit=1)
    assert injected and first["rides"][0]["detail_saved"] is False
    second = await call(hass, device, limit=1)
    assert second["revision"] > first["revision"]
    assert second["rides"][0]["detail_saved"] is True
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, device, cursor=first["next_cursor"])
    assert err.value.translation_key == "history_cursor"
    app_client.async_get_trip_detail.assert_not_awaited()
    app_client.async_control.assert_not_awaited()


async def test_descending_pages_cross_month_and_ties_preserve_ascending_default(archive):
    for month, started in [("202609", START - timedelta(days=30)), ("202610", START)]:
        await archive.async_record_month(
            SN, sample(ids=(month + "-a", month + "-b"), month=month, start=started), NOW
        )

    async def query(**kwargs):
        return await archive.async_recorded_page(
            SN, START - timedelta(days=60), NOW, NOW, limit=1, **kwargs
        )

    first = await query(sort="desc")
    ids = [first.records[0].ride.ride_id]
    cursor = first.next_cursor
    while cursor:
        result = await query(sort="desc", cursor=cursor)
        ids.extend(row.ride.ride_id for row in result.records)
        cursor = result.next_cursor
    assert ids == ["202610-b", "202610-a", "202609-b", "202609-a"]
    assert (await query()).records[0].ride.ride_id == "202609-a"
    with pytest.raises(ArchiveError) as error:
        await query(sort="asc", cursor=first.next_cursor)
    assert error.value.kind is ArchiveFailure.CURSOR
    with pytest.raises(ValueError):
        await query(sort="DESC; DROP TABLE rides")


async def test_descending_action_consumes_only_successful_continuation(hass, entry, device):
    first = await call(hass, device, limit=1, sort="desc")
    assert first["sort"] == "desc" and first["rides"][0]["ride_id"] == "third"
    token = first["next_cursor"]
    with pytest.raises(HomeAssistantError):
        await call(hass, device, cursor=token, sort="asc")
    # A failed direction mismatch leaves the original descending continuation usable.
    second = await call(hass, device, cursor=token, limit=1, sort="desc")
    assert second["rides"][0]["ride_id"] == "second"
    assert entry.runtime_data.coordinator.recorded_cursors.get(token, NOW) is None
    assert (await call(hass, device))["sort"] == "asc"


async def test_descending_catalog_ignores_foreign_vehicle_but_rejects_own_changes(archive):
    await archive.async_record_month(SN, sample(), NOW)
    first = await page(archive, limit=1, sort="desc")
    await archive.async_record_month("other", sample(), NOW)
    second = await page(archive, limit=1, sort="desc", cursor=first.next_cursor)
    assert second.revision != first.revision
    assert second.selection_version == first.selection_version
    assert second.records[0].ride.ride_id != first.records[0].ride.ride_id
    await archive.async_record_month(SN, sample(ids=("new",)), NOW + timedelta(seconds=2))
    with pytest.raises(ArchiveError) as error:
        await page(archive, sort="desc", cursor=second.next_cursor)
    assert error.value.kind is ArchiveFailure.CURSOR


async def test_descending_catalog_is_stable_on_unchanged_receipt_refresh(archive):
    await archive.async_record_month(SN, sample(), NOW)
    first = await page(archive, limit=1, sort="desc")
    await archive.async_record_month(SN, sample(), NOW + timedelta(seconds=1))
    second = await page(archive, limit=1, sort="desc", cursor=first.next_cursor)
    assert second.selection_version == first.selection_version
    assert second.records[0].received_at == NOW + timedelta(seconds=1)
