"""Real account-local SQL transactions with synthetic private page evidence."""

import asyncio
import hashlib
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from threading import Event

import pytest
from archive_schema_fixture import set_legacy_version

from custom_components.ninebot import history_store
from custom_components.ninebot.adapters import travel
from custom_components.ninebot.archive_statistics import ArchiveStatisticsView
from custom_components.ninebot.history_plan import HistoryPlan, HistoryState
from custom_components.ninebot.native_history import MOTOR_MONTH_CONTRACT
from custom_components.ninebot.period_statistics import day_summary
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.ride_archive import (
    SCHEMA_VERSION,
    ArchiveError,
    ArchiveFailure,
    RideArchive,
    vehicle_key,
)
from custom_components.ninebot.statistics_actions import month_ride_records, statistics_response

NOW = datetime(2026, 10, 14, tzinfo=UTC)
OWNER = hashlib.sha256(b"synthetic-history-account").hexdigest()
SN = "synthetic-history-vehicle"


def initial():
    return HistoryPlan.create("a" * 32, vehicle_key(SN), "202609", "202610", NOW.isoformat())


def record(ids=("ride-one",), total=2, month="202610", *, received_at=NOW, **extra):
    return build_record(
        Endpoint.TRAVEL,
        {"times": total, "list": [{"travel_id": i} for i in ids], **extra},
        received_at,
        month,
        backend_version="0.1.7",
        endpoint_version="0.1.7+native.history.v1",
    )


@pytest.fixture
async def store(tmp_path):
    archive = RideArchive(tmp_path / "history.sqlite3", OWNER)
    await archive.async_open()
    await archive.async_set_history_plan(SN, initial(), None, guard=lambda: True)
    try:
        yield archive
    finally:
        await archive.async_close()


async def test_pages_checkpoint_reopen_backup_and_private_redaction(store, tmp_path):
    first = await store.async_accept_history_page(
        SN, initial(), record(password="never-retain", unknown={"future": 3}), guard=lambda: True
    )
    assert not first.finished and first.root.next_page == 2
    saved = await store.async_history_page(SN, initial().plan_id, "202610", 1, guard=lambda: True)
    assert saved.payload()["password"] == "[redacted]"
    assert saved.payload()["unknown"] == {"future": 3}
    second = await store.async_accept_history_page(
        SN, first.root, record(("ride-two",)), guard=lambda: True
    )
    assert second.verified and second.unique_count == 2
    assert second.root.next_month == "202609"
    empty = await store.async_accept_history_page(
        SN, second.root, record((), 0, "202609"), guard=lambda: True
    )
    assert empty.root.state is HistoryState.PRESERVE
    assert empty.root.discovery_complete and empty.root.verified_months == 2
    assert empty.root.state is not HistoryState.COMPLETE
    backup = tmp_path / "backup.sqlite3"
    await store.async_backup(backup)
    await store.async_close()
    restored = RideArchive(backup, OWNER)
    try:
        await restored.async_open()
        assert await restored.async_history_plan(SN) == empty.root
        assert (
            await restored.async_history_page(
                SN, initial().plan_id, "202610", 1, guard=lambda: True
            )
        ).payload() == saved.payload()
    finally:
        await restored.async_close()


async def test_checkpoint_failure_rolls_back_raw_page_and_manifest(store, monkeypatch):
    def fail(*args):
        raise sqlite3.OperationalError("synthetic rollback")

    monkeypatch.setattr(history_store, "put_root", fail)
    with pytest.raises(ArchiveError):
        await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert await store.async_history_plan(SN) == initial()
    assert (
        await store.async_history_page(SN, initial().plan_id, "202610", 1, guard=lambda: True)
        is None
    )


async def test_stale_claim_scope_and_revocation_do_not_commit(store):
    first = await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    with pytest.raises(ArchiveError) as error:
        await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert error.value.kind is ArchiveFailure.BUSY
    with pytest.raises(ArchiveError) as error:
        await store.async_accept_history_page(
            SN, first.root, record(("ride-two",)), guard=lambda: False
        )
    assert error.value.kind is ArchiveFailure.OWNER
    with pytest.raises(ValueError):
        await store.async_accept_history_page("foreign", first.root, record(), guard=lambda: True)
    assert await store.async_history_plan(SN) == first.root


@pytest.mark.parametrize(
    "ids,total,reason",
    [
        (("ride-one",), 2, "repeated_page"),
        (("ride-two",), 3, "unstable_total"),
        ((), 2, "empty_page"),
        (("ride-two",), None, "missing_total"),
        (("ride-two", "ride-two"), 2, "schema"),
    ],
)
async def test_incomplete_pages_leave_explicit_gap_and_continue_other_months(
    store, ids, total, reason
):
    first = await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    bad = await store.async_accept_history_page(
        SN, first.root, record(ids, total), guard=lambda: True
    )
    assert bad.stop == reason and bad.finished and not bad.verified
    assert bad.root.gap_months == 1 and bad.root.next_month == "202609"
    assert bad.root.state is HistoryState.DISCOVER
    month = await store.async_month(SN, "202610")
    assert month is not None and month.received_at == NOW
    assert month.travel.summary.ride_count == 2
    if ids == ("ride-two",):
        selected = await store.async_statistics_months(SN, ("202610",))
        assert {ride.ride_id for ride in selected[0].statistics_rides} == {"ride-one", "ride-two"}


@pytest.mark.parametrize(
    ("second", "pages", "verdict"),
    [
        (("b",), "complete", "matched"),
        (("a",), "repeated_page", "partial"),
        ((), "missing_pages", "partial"),
    ],
)
async def test_day_mileage_uses_page_receipts_and_distinct_ride_ids(store, second, pages, verdict):
    day = date(2026, 10, 13)

    def sample(ids, observed):
        end = int((NOW - timedelta(days=1)).timestamp())
        return record(
            total=2,
            received_at=observed,
            total_mileages="2.40",
            detail=["0.0"] * 12 + ["2.40"] + ["0.0"] * 18,
            list=[
                {
                    "travel_id": identity,
                    "end_time": end,
                    "mileages": "1.20",
                    "day_total_mileage": "2.40",
                }
                for identity in ids
            ],
        )

    first = await store.async_accept_history_page(
        SN, initial(), sample(("a",), NOW), guard=lambda: True
    )
    later = NOW + timedelta(seconds=1)
    await store.async_accept_history_page(SN, first.root, sample(second, later), guard=lambda: True)
    result = await store.async_daily_coverage(SN, day, later, guard=lambda: True)
    assert (result.pages, result.verdict) == (pages, verdict)
    assert result.chart_km == result.row_total_km == 2.4
    assert result.recorded_rides == (2 if pages == "complete" else 1)
    assert result.recorded_km == (2.4 if pages == "complete" else 1.2)
    with pytest.raises(ArchiveError) as denied:
        await store.async_daily_coverage(SN, day, later, guard=lambda: False)
    assert denied.value.kind is ArchiveFailure.OWNER

    newer = later + timedelta(seconds=1)
    corrected = sample(("a", "b"), newer)
    await store.async_record_month(
        SN, travel(corrected.payload(), "202610"), newer, "0.1.7", raw=corrected
    )
    clean = await store.async_daily_coverage(SN, day, newer, guard=lambda: True)
    assert (clean.verdict, clean.pages) == ("matched", "complete")
    empty = await store.async_daily_coverage(SN, day - timedelta(days=1), newer, guard=lambda: True)
    assert empty.verdict == "matched" and empty.recorded_rides == empty.chart_km == 0
    if second == ("b",):
        # Mileage agreement between two of the three sources cannot hide a conflicting row.
        frame = corrected.payload()
        frame["list"][0]["day_total_mileage"] = "0.00"
        latest = newer + timedelta(seconds=1)
        raw = build_record(Endpoint.TRAVEL, frame, latest, "202610", backend_version="0.1.7")
        await store.async_record_month(SN, travel(frame, "202610"), latest, "0.1.7", raw=raw)
        mismatch = await store.async_daily_coverage(SN, day, latest, guard=lambda: True)
        assert mismatch.verdict == "mismatch" and mismatch.row_total_km is None


async def test_schema2_migration_preserves_original_and_creates_no_fake_baseline(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    archive = RideArchive(path, OWNER)
    await archive.async_open()
    await archive.async_record_month(
        SN,
        travel(
            {
                "times": 1,
                "list": [
                    {
                        "travel_id": "legacy",
                        "mileages": 1,
                        "duration": 60,
                        "start_time": int(NOW.timestamp()),
                        "end_time": int(NOW.timestamp()) + 60,
                    }
                ],
            },
            "202610",
        ),
        NOW,
    )
    await archive.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE month_sources")
        db.execute("DROP TABLE payload_checks")
        db.execute("DROP TABLE payload_quarantine")
        db.execute("DROP TABLE history_payloads")
        db.execute("DROP TABLE history_ids")
        db.execute("DROP TABLE history_months")
        db.execute("DROP TABLE history_pages")
        db.execute("DROP TABLE history_roots")
        db.execute("DROP TABLE IF EXISTS archive_evidence")
        set_legacy_version(db, 2)
    before = path.read_bytes()
    migrated = RideArchive(path, OWNER)
    try:
        await migrated.async_open()
        assert await migrated.async_history_plan(SN) is None
        copies = list(tmp_path.glob("rides.schema2-*.sqlite3"))
        assert len(copies) == 1 and hashlib.sha256(before).hexdigest() in copies[0].name
        with closing(sqlite3.connect(copies[0])) as backup:
            assert backup.execute("PRAGMA user_version").fetchone()[0] == 2
            assert backup.execute("SELECT count(*) FROM rides").fetchone()[0] == 1
        assert (await migrated.async_month(SN, "202610")).travel.rides[0].ride_id == "legacy"
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        await migrated.async_set_history_plan(SN, initial(), None, guard=lambda: True)
    finally:
        await migrated.async_close()


async def test_capacity_and_backup_barrier_leave_checkpoint_readable(store):
    store.write_paused = True
    with pytest.raises(ArchiveError) as error:
        await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert error.value.kind is ArchiveFailure.CAPACITY
    store.write_paused = False
    await store.async_prepare_backup()
    with pytest.raises(ArchiveError) as error:
        await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert error.value.kind is ArchiveFailure.BUSY
    assert await store.async_history_plan(SN) == initial()
    store.resume_after_backup()


async def test_quota_reduction_preserves_data_and_can_be_reopened(store):
    first = await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert not await store.async_set_capacity(32768, guard=lambda: True)
    assert await store.async_history_plan(SN) == first.root
    assert await store.async_set_capacity(200 * 1024 * 1024, guard=lambda: True)
    second = await store.async_accept_history_page(
        SN, first.root, record(("ride-two",)), guard=lambda: True
    )
    assert second.verified


async def test_free_space_migration_preflight_does_not_touch_original(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from custom_components.ninebot import ride_archive

    path = tmp_path / "no-space.sqlite3"
    archive = RideArchive(path, OWNER)
    await archive.async_open()
    await archive.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE month_sources")
        db.execute("DROP TABLE payload_checks")
        db.execute("DROP TABLE payload_quarantine")
        db.execute("DROP TABLE history_payloads")
        db.execute("DROP TABLE history_ids")
        db.execute("DROP TABLE history_months")
        db.execute("DROP TABLE history_pages")
        db.execute("DROP TABLE history_roots")
        db.execute("DROP TABLE IF EXISTS archive_evidence")
        set_legacy_version(db, 2)
    before = path.read_bytes()
    monkeypatch.setattr(ride_archive.shutil, "disk_usage", lambda path: SimpleNamespace(free=0))
    migrated = RideArchive(path, OWNER)
    try:
        with pytest.raises(ArchiveError) as error:
            await migrated.async_open()
        assert error.value.kind is ArchiveFailure.CAPACITY
        assert path.read_bytes() == before
        assert not list(tmp_path.glob("rides.schema2-*.sqlite3"))
    finally:
        await migrated.async_close()


async def test_claim_lease_and_shared_budget_survive_restart(store):
    claimed = await store.async_claim_history_page(SN, NOW, 60, guard=lambda: True)
    assert claimed.state is HistoryState.QUERYING and claimed.attempts == 1
    assert (
        await store.async_claim_history_page(
            SN, NOW + timedelta(seconds=61), 60, guard=lambda: True
        )
        is None
    )
    path = store.path
    await store.async_close()
    resumed = RideArchive(path, OWNER)
    try:
        await resumed.async_open()
        assert await resumed.async_history_plan(SN) == claimed
        assert not await resumed.async_background_budget(
            SN, NOW + timedelta(seconds=10), 60, guard=lambda: True
        )
        assert (
            await resumed.async_claim_history_page(
                SN, NOW + timedelta(seconds=119), 60, guard=lambda: True
            )
            is None
        )
        next_claim = await resumed.async_claim_history_page(
            SN, NOW + timedelta(seconds=121), 60, guard=lambda: True
        )
        assert next_claim.next_page == 1 and next_claim.attempts == 2
        await resumed.async_wait_history_page(
            next_claim, NOW + timedelta(seconds=122), "connection", 300, guard=lambda: True
        )
        waiting = await resumed.async_history_plan(SN)
        assert waiting.state is HistoryState.WAITING
        assert (
            await resumed.async_claim_history_page(
                SN, NOW + timedelta(seconds=300), 60, guard=lambda: True
            )
            is None
        )
    finally:
        await resumed.async_close()


async def test_no_cursor_can_advance_without_its_page_evidence(store):
    forged = initial().page_committed(NOW.isoformat(), finished=True, verified=True)
    with pytest.raises(ArchiveError) as error:
        await store.async_set_history_plan(SN, forged, initial(), guard=lambda: True)
    assert error.value.kind is ArchiveFailure.SCHEMA
    assert await store.async_history_plan(SN) == initial()


async def test_page_rides_and_legacy_job_share_no_checkpoint(store):
    from custom_components.ninebot.sync_job import SyncJob, SyncState

    old = SyncJob(
        "c" * 32,
        vehicle_key(SN),
        "202609",
        "202610",
        "202610",
        NOW.isoformat(),
        NOW.isoformat(),
        state=SyncState.QUERYING,
    )
    await store.async_set_sync_job(old, None, guard=lambda: True)
    first = await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    await store.async_accept_history_page(SN, first.root, record(("ride-two",)), guard=lambda: True)
    assert await store.async_sync_job() == old
    page = await store.async_page(SN)
    assert {row.ride_id for row in page.rides} == {"ride-one", "ride-two"}
    assert (
        await store.async_detail_summary(SN, "ride-one", "202610", guard=lambda: True)
    ).ride_id == "ride-one"


async def test_normalization_failure_rolls_back_page_cursor_and_rides(store, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError("synthetic normalization rollback")

    monkeypatch.setattr(store, "_record_month", fail)
    with pytest.raises(ArchiveError):
        await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert await store.async_history_plan(SN) == initial()
    assert not (await store.async_page(SN)).rides
    assert (
        await store.async_history_page(SN, initial().plan_id, "202610", 1, guard=lambda: True)
        is None
    )


async def completed_discovery(store):
    first = await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    second = await store.async_accept_history_page(
        SN, first.root, record(("ride-two",)), guard=lambda: True
    )
    last = await store.async_accept_history_page(
        SN, second.root, record((), 0, "202609"), guard=lambda: True
    )
    return last.root


async def save_track(store, identity, trail, *, simplified=False):
    from custom_components.ninebot.travel import parse_ride

    body = {"travel_id": identity, "trail": trail, "is_show_simple_point": simplified}
    raw = build_record(
        Endpoint.TRIP_DETAIL, body, NOW + timedelta(seconds=3), "202610", backend_version="0.1.7"
    )
    ride = parse_ride(body, "202610", source=Endpoint.TRIP_DETAIL)
    await store.async_record_detail(
        SN, ride, raw.received_at, guard=lambda: True, ordered=True, raw=raw
    )


async def test_baseline_waits_for_details_and_reports_simplified_geometry(store):
    from dataclasses import replace

    root = await completed_discovery(store)
    health = await store.async_history_health(SN, root.plan_id)
    assert health.discovered == health.missing == 2 and health.saved == 0
    assert (
        await store.async_finish_history_baseline(
            SN, root, NOW + timedelta(seconds=10), guard=lambda: True
        )
        == root
    )
    with pytest.raises(ArchiveError):
        await store.async_set_history_plan(
            SN,
            replace(root, state=HistoryState.COMPLETE, revision=root.revision + 1),
            root,
            guard=lambda: True,
        )
    await save_track(store, "ride-one", "120,30,1,1;120.1,30.1,2,2")
    assert (await store.async_history_health(SN, root.plan_id)).missing == 1
    await save_track(store, "ride-two", "120,30,0,0", simplified=True)
    health = await store.async_history_health(SN, root.plan_id)
    assert health.saved == 2 and health.quality_pending == 0 and health.simplified == 1
    finished = await store.async_finish_history_baseline(
        SN, root, NOW + timedelta(seconds=10), guard=lambda: True
    )
    assert finished.state is HistoryState.WITH_GAPS


async def test_best_geometry_retention_and_local_quality_backfill_need_no_cloud(store):
    root = await completed_discovery(store)
    for identity in ("ride-one", "ride-two"):
        await save_track(store, identity, "120,30,1,1;120.1,30.1,2,2")
    # A newer simplified response must preserve the previously saved geometry.
    await save_track(store, "ride-one", "120,30,0,0", simplified=True)
    health = await store.async_history_health(SN, root.plan_id)
    assert health.latest_degraded == 1 and health.simplified == 0
    saved_counts = (await store.async_projection(SN, ("202610",), NOW)).counts
    assert (saved_counts.total, saved_counts.saved_details, saved_counts.simplified) == (2, 2, 0)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("DELETE FROM meta WHERE key LIKE 'detail_health:%'")
    assert (await store.async_history_health(SN, root.plan_id)).quality_pending == 2
    pending_counts = (await store.async_projection(SN, ("202610",), NOW)).counts
    assert pending_counts.saved_details == pending_counts.details_pending_classification == 2
    assert (
        await store.async_backfill_detail_health(SN, root.plan_id, guard=lambda: True, limit=1) == 1
    )
    assert (await store.async_history_health(SN, root.plan_id)).quality_pending == 1
    assert (
        await store.async_backfill_detail_health(SN, root.plan_id, guard=lambda: True, limit=1) == 1
    )
    assert (
        await store.async_backfill_detail_health(SN, root.plan_id, guard=lambda: True, limit=1) == 0
    )
    assert (await store.async_projection(SN, ("202610",), NOW)).counts == saved_counts
    finished = await store.async_finish_history_baseline(
        SN, root, NOW + timedelta(seconds=10), guard=lambda: True
    )
    assert finished.state is HistoryState.COMPLETE
    await store.async_close()
    recovered = RideArchive(store.path, OWNER)
    try:
        await recovered.async_open()
        assert await recovered.async_history_plan(SN) == finished
        assert (await recovered.async_history_health(SN, root.plan_id)).latest_degraded == 1
    finally:
        await recovered.async_close()


async def test_pause_is_durable_does_not_reset_root_or_shared_budget(store):
    claimed = await store.async_claim_history_page(SN, NOW, 60, guard=lambda: True)
    await store.async_set_history_paused(SN, True, guard=lambda: True)
    assert await store.async_history_paused(SN)
    assert (
        await store.async_claim_history_page(SN, NOW + timedelta(minutes=3), 60, guard=lambda: True)
        is None
    )
    assert not await store.async_background_budget(
        SN, NOW + timedelta(minutes=3), 60, guard=lambda: True
    )
    assert await store.async_history_plan(SN) == claimed
    path = store.path
    await store.async_close()
    recovered = RideArchive(path, OWNER)
    try:
        await recovered.async_open()
        assert await recovered.async_history_paused(SN)
        assert await recovered.async_history_plan(SN) == claimed
        await recovered.async_set_history_paused(SN, False, guard=lambda: True)
        resumed = await recovered.async_claim_history_page(
            SN, NOW + timedelta(minutes=3), 60, guard=lambda: True
        )
        assert resumed.plan_id == claimed.plan_id and resumed.next_page == claimed.next_page
        assert resumed.attempts == claimed.attempts + 1
    finally:
        await recovered.async_close()


async def test_paused_actor_rejects_inflight_page_even_if_callers_guard_is_stale(store):
    await store.async_set_history_paused(SN, True, guard=lambda: True)
    with pytest.raises(ArchiveError) as error:
        await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    assert error.value.kind is ArchiveFailure.BUSY
    assert await store.async_history_plan(SN) == initial()
    assert (
        await store.async_history_page(SN, initial().plan_id, "202610", 1, guard=lambda: True)
        is None
    )


async def test_incremental_month_run_coalesces_and_never_replaces_initial_baseline(store):
    baseline = await store.async_history_plan(SN)
    now = datetime(2026, 11, 1, tzinfo=UTC)
    run = await store.async_schedule_history_run(SN, "202611", now, guard=lambda: True)
    repeated = await store.async_schedule_history_run(SN, "202611", now, guard=lambda: True)
    assert run == repeated and run.plan_id != baseline.plan_id
    claimed = await store.async_claim_history_page(
        SN, now, 60, plan_id=run.plan_id, guard=lambda: True
    )
    raw = build_record(
        Endpoint.TRAVEL,
        {"times": 0, "list": []},
        now,
        "202611",
        backend_version="0.1.7",
        endpoint_version=run.provider,
    )
    receipt = await store.async_accept_history_page(SN, claimed, raw, guard=lambda: True)
    finished = await store.async_finish_history_baseline(SN, receipt.root, now, guard=lambda: True)
    assert finished.state is HistoryState.COMPLETE
    assert await store.async_history_plan(SN) == baseline
    assert (await store.async_history_run(SN, run.plan_id)).state is HistoryState.COMPLETE
    path = store.path
    await store.async_close()
    reopened = RideArchive(path, OWNER)
    try:
        await reopened.async_open()
        assert await reopened.async_history_plan(SN) == baseline
        assert await reopened.async_history_run(SN, run.plan_id) == finished
        assert (
            await reopened.async_history_page(SN, run.plan_id, "202611", 1, guard=lambda: True)
        ).payload()["times"] == 0
    finally:
        await reopened.async_close()


async def test_schema3_migration_preserves_baseline_and_saves_recovery_copy(store):
    path = store.path
    await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    baseline = await store.async_history_plan(SN)
    await store.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE history_pages SET body=(SELECT h.body FROM history_payloads h"
            " WHERE h.digest=history_pages.digest)"
        )
        db.execute("DROP TABLE month_sources")
        db.execute("DROP TABLE payload_checks")
        db.execute("DROP TABLE payload_quarantine")
        db.execute("DROP TABLE history_payloads")
        db.execute("DROP TABLE IF EXISTS archive_evidence")
        set_legacy_version(db, 3)
    source_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    reopened = RideArchive(path, OWNER)
    try:
        await reopened.async_open()
        assert await reopened.async_history_plan(SN) == baseline
        assert (
            await reopened.async_history_page(SN, baseline.plan_id, "202610", 1, guard=lambda: True)
        ).payload()["times"] == 2
        backups = list(path.parent.glob(f"rides.schema3-{source_hash}.sqlite3"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0])) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        await reopened.async_close()


async def test_identical_page_payload_is_stored_once_across_independent_runs(store):
    now = datetime(2026, 11, 1, tzinfo=UTC)
    for _ in range(2):
        run = await store.async_schedule_history_run(SN, "202611", now, guard=lambda: True)
        raw = build_record(
            Endpoint.TRAVEL,
            {"times": 0, "list": []},
            now,
            "202611",
            backend_version="0.1.7",
            endpoint_version=run.provider,
        )
        result = await store.async_accept_history_page(SN, run, raw, guard=lambda: True)
        await store.async_finish_history_baseline(SN, result.root, now, guard=lambda: True)
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT count(*) FROM history_payloads").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM history_pages").fetchone()[0] == 2
        assert db.execute("SELECT sum(length(body)) FROM history_pages").fetchone()[0] == 0
    assert (
        await store.async_history_page(SN, run.plan_id, "202611", 1, guard=lambda: True)
    ).payload()["times"] == 0


async def test_reconciliation_coalesces_dirty_requests_and_skips_known_months(store):
    baseline = await store.async_history_plan(SN)
    now = datetime(2026, 11, 1, tzinfo=UTC)
    first = await store.async_reconcile_history_month(
        SN, "202611", now, "a" * 64, False, guard=lambda: True
    )
    assert (
        await store.async_reconcile_history_month(
            SN, "202611", now, "a" * 64, False, guard=lambda: True
        )
        == first
    )
    assert (
        await store.async_reconcile_history_month(
            SN, "202611", now, "b" * 64, False, guard=lambda: True
        )
        == first
    )
    assert len(await store.async_active_history_runs(SN)) == 1
    assert (
        await store.async_reconcile_history_month(
            SN, "202611", now, "b" * 64, True, guard=lambda: True
        )
        is None
    )
    assert not await store.async_active_history_runs(SN)
    assert (await store.async_history_run(SN, first.plan_id)).state is HistoryState.RECONCILED
    assert await store.async_history_plan(SN) == baseline


async def test_history_family_rotation_is_durable_without_budget_reset(store):
    await store.async_set_history_family_turn(2)
    assert await store.async_history_family_turn() == 2
    path = store.path
    await store.async_close()
    restored = RideArchive(path, OWNER)
    try:
        await restored.async_open()
        assert await restored.async_history_family_turn() == 2
    finally:
        await restored.async_close()


async def test_progress_metadata_is_local_persistent_and_success_is_not_last_attempt(store):
    assert (await store.async_history_evidence(SN, guard=lambda: True)).last_completed is None
    first = await store.async_accept_history_page(SN, initial(), record((), 0), guard=lambda: True)
    second = await store.async_accept_history_page(
        SN, first.root, record((), 0, "202609"), guard=lambda: True
    )
    finished = await store.async_finish_history_baseline(SN, second.root, NOW, guard=lambda: True)
    await store.async_request_history(SN, guard=lambda: True)
    await store.async_set_history_paused(SN, True, guard=lambda: True)
    value = await store.async_history_evidence(SN, guard=lambda: True)
    assert value.baseline == finished and value.last_success == NOW
    assert value.health.discovered == value.health.saved == 0
    assert value.paused and value.requested and not value.active
    path = store.path
    await store.async_close()
    reopened = RideArchive(path, OWNER)
    try:
        await reopened.async_open()
        assert await reopened.async_history_evidence(SN, guard=lambda: True) == value
    finally:
        await reopened.async_close()


async def test_successful_page_activity_is_atomic_and_distinct_from_completed_task(
    store, monkeypatch
):
    await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    first = await store.async_history_evidence(SN, guard=lambda: True)
    assert first.last_success == NOW and first.last_completed is None
    expected = await store.async_history_plan(SN)
    second = build_record(
        Endpoint.TRAVEL,
        {"times": 2, "list": [{"travel_id": "ride-two"}]},
        NOW + timedelta(seconds=1),
        "202610",
        backend_version="0.1.7",
        endpoint_version=expected.provider,
    )
    original = store._record_month

    def fail(*args, **kwargs):
        raise ValueError("synthetic transaction failure after activity marker")

    monkeypatch.setattr(store, "_record_month", fail)
    with pytest.raises(ArchiveError):
        await store.async_accept_history_page(SN, expected, second, guard=lambda: True)
    assert (await store.async_history_evidence(SN, guard=lambda: True)).last_success == NOW
    assert (
        await store.async_history_page(SN, expected.plan_id, "202610", 2, guard=lambda: True)
        is None
    )
    monkeypatch.setattr(store, "_record_month", original)
    await store.async_accept_history_page(SN, expected, second, guard=lambda: True)
    after = await store.async_history_evidence(SN, guard=lambda: True)
    assert after.last_success == NOW + timedelta(seconds=1)
    assert after.last_completed is None and after.multi_page_months == 1
    await store._run(lambda: store._check(store._db()))


async def reusable_month(archive, *, month="202608", partial=False, source_before=False):
    from datetime import timedelta

    baseline = HistoryPlan.create("b" * 32, vehicle_key(SN), "202607", month, NOW.isoformat())
    await archive.async_set_history_plan(SN, baseline, None, guard=lambda: True)
    at = NOW + timedelta(seconds=-1 if source_before else 1)
    run = await archive.async_schedule_history_run(SN, month, at, guard=lambda: True)
    for number in range(1, 2 if partial else 3):
        await archive.async_accept_history_page(
            SN,
            run,
            build_record(
                Endpoint.TRAVEL,
                {"times": 2, "list": [{"travel_id": f"reused-{number}", "mileages": number}]},
                NOW + timedelta(seconds=number + 1),
                month,
                backend_version="0.1.7",
                endpoint_version=run.provider,
            ),
            guard=lambda: True,
        )
        run = await archive.async_history_run(SN, run.plan_id)
    return baseline, run


@pytest.mark.parametrize("wait", [False, True], ids=["query-lease", "retry-delay"])
async def test_resumed_discovery_reuses_local_month_only_when_due(tmp_path, wait):
    archive = RideArchive(tmp_path / "resume.sqlite3", OWNER)
    await archive.async_open()
    try:
        await reusable_month(archive)
        since = NOW + timedelta(seconds=10)
        claim = await archive.async_claim_history_page(SN, since, 1, guard=lambda: True)
        assert claim is not None
        if wait:
            await archive.async_wait_history_page(
                claim, since, "connection", 120, guard=lambda: True
            )
        deadline = since + timedelta(seconds=120)
        before = await archive.async_history_plan(SN)

        def spent():
            return (
                archive._db()
                .execute("SELECT value FROM meta WHERE key='preservation_budget'")
                .fetchone()
            )

        prior_spend = await archive._run(spent)
        assert prior_spend is not None
        assert not await archive.async_reuse_history_month(
            SN, deadline - timedelta(microseconds=1), guard=lambda: True
        )
        assert await archive.async_history_plan(SN) == before
        assert await archive.async_reuse_history_month(SN, deadline, guard=lambda: True)
        after = await archive.async_history_plan(SN)
        assert after.verified_months == 1 and after.revision == before.revision + 1
        assert after.next_month == "202607" and after.retry_at is None
        assert await archive._run(spent) == prior_spend
        assert await archive.async_claim_history_page(SN, deadline, 1, guard=lambda: True) is None
    finally:
        await archive.async_close()


@pytest.mark.parametrize("cancel", [False, True], ids=["normal", "cancel-after-write"])
async def test_verified_month_reuse_preserves_original_receipts_ids_budget_and_restart(
    tmp_path, monkeypatch, cancel
):
    archive = RideArchive(tmp_path / "reuse.sqlite3", OWNER)
    await archive.async_open()
    baseline, source = await reusable_month(archive)
    try:
        before = await archive._run(
            lambda: (
                archive._db()
                .execute("SELECT value FROM meta WHERE key='preservation_budget'")
                .fetchone()
            )
        )
        when = NOW + timedelta(seconds=10)
        if cancel:
            from custom_components.ninebot import history_reuse

            entered, release = asyncio.Event(), Event()
            loop = asyncio.get_running_loop()
            reuse = history_reuse.reuse

            def hold_transaction(db, vehicle, now, *, provider):
                result = reuse(db, vehicle, now, provider=provider)
                loop.call_soon_threadsafe(entered.set)
                assert release.wait(5)
                return result

            with monkeypatch.context() as patch:
                patch.setattr(history_reuse, "reuse", hold_transaction)
                task = asyncio.create_task(
                    archive.async_reuse_history_month(SN, when, guard=lambda: True)
                )
                try:
                    await asyncio.wait_for(entered.wait(), timeout=5)
                    task.cancel()
                    await asyncio.sleep(0)
                    assert not task.done()
                    with closing(sqlite3.connect(archive.path)) as db:
                        assert db.execute(
                            "SELECT count(*) FROM history_ids WHERE plan=?", (baseline.plan_id,)
                        ).fetchone() == (0,)
                finally:
                    release.set()
                with pytest.raises(asyncio.CancelledError):
                    await task
        else:
            assert await archive.async_reuse_history_month(SN, when, guard=lambda: True)
        evidence = await archive.async_history_evidence(SN, guard=lambda: True)
        assert evidence.last_success == NOW + timedelta(seconds=3)
        assert evidence.last_completed is None  # Local reuse is not a new cloud success.
        assert evidence.health.discovered == 2 and evidence.health.saved == 0
        after = await archive.async_history_plan(SN)
        assert after.next_month == "202607" and after.scanned_months == after.verified_months == 1
        assert (
            after.revision == baseline.revision + 1
            and after.updated_at == (NOW + timedelta(seconds=10)).isoformat()
        )
        for number in (1, 2):
            original = await archive.async_history_page(
                SN, source.plan_id, "202608", number, guard=lambda: True
            )
            copied = await archive.async_history_page(
                SN, baseline.plan_id, "202608", number, guard=lambda: True
            )
            assert copied.received_at == original.received_at
            assert copied.encoded == original.encoded
        snapshot = await archive._run(
            lambda: (
                archive._db()
                .execute("SELECT value FROM meta WHERE key='preservation_budget'")
                .fetchone(),
                archive._db().execute("SELECT count(*) FROM history_payloads").fetchone()[0],
                archive._db()
                .execute("SELECT count(*) FROM history_ids WHERE plan=?", (baseline.plan_id,))
                .fetchone()[0],
                archive._db()
                .execute("SELECT count(*) FROM membership WHERE vehicle=?", (baseline.vehicle,))
                .fetchone()[0],
            )
        )
        assert snapshot == (before, 2, 2, 2)
        order, turn = await archive.async_preservation_order((SN, "other"))
        assert order[-1] == SN and turn == "detail"
        assert not await archive.async_reuse_history_month(
            SN, NOW + timedelta(seconds=11), guard=lambda: True
        )
        await archive._run(lambda: archive._check(archive._db()))
    finally:
        await archive.async_close()
    reopened = RideArchive(archive.path, OWNER)
    await reopened.async_open()
    assert (await reopened.async_history_plan(SN)) == after
    await reopened.async_close()


async def test_reused_month_geometry_survives_later_evidence_in_another_indexed_month(tmp_path):
    from custom_components.ninebot.travel import merge_detail, parse_ride

    path = tmp_path / "reused-track.sqlite3"
    earlier = tmp_path / "before-second-month.sqlite3"
    exported = path.with_name(f"{path.stem}.recovery-{'1' * 32}.sqlite3")
    archive = RideArchive(path, OWNER)
    identity = "reused-1"
    high = "120,30,1,1;120.01,30.01,2,2;120.02,30.02,3,3"
    low = "120,30,0,0"

    async def save_track(actor, month, second, trail, *, simplified):
        at = NOW + timedelta(seconds=second)
        body = {
            "travel_id": identity,
            "trail": trail,
            "is_show_simple_point": simplified,
            "mileages": second,
        }
        summary = await actor.async_detail_summary(SN, identity, month, guard=lambda: True)
        assert summary is not None
        evidence = build_record(Endpoint.TRIP_DETAIL, body, at, month, backend_version="0.1.7")
        ride = merge_detail(summary, parse_ride(body, month, source=Endpoint.TRIP_DETAIL))
        await actor.async_record_detail(SN, ride, at, raw=evidence)

    try:
        await archive.async_open()
        baseline, _ = await reusable_month(archive)
        await save_track(archive, "202608", 5, high, simplified=False)
        await archive.async_export_archive(earlier)
        before = await archive.async_private_detail(SN, identity)
        assert await archive.async_reuse_history_month(
            SN, NOW + timedelta(seconds=10), guard=lambda: True
        )
        following = await archive.async_history_plan(SN)
        wrong = build_record(
            Endpoint.TRAVEL,
            {
                "month": 202608,
                "times": 2,
                "list": [{"travel_id": identity}, {"travel_id": "wrong-month-only"}],
            },
            NOW + timedelta(seconds=11),
            "202607",
            backend_version="0.1.7",
            endpoint_version=following.provider,
        )
        gap = await archive.async_accept_history_page(SN, following, wrong, guard=lambda: True)
        assert gap.stop == "schema" and gap.unique_count == 0 and gap.root.gap_months == 1
        assert await archive.async_month(SN, "202607") is None
        assert (
            await archive.async_private_detail(SN, identity)
        ).geometry_hash == before.geometry_hash

        retry = await archive.async_schedule_history_run(
            SN, "202607", NOW + timedelta(seconds=12), guard=lambda: True
        )
        actual = record((identity,), 1, "202607", received_at=NOW + timedelta(seconds=13))
        receipt = await archive.async_accept_history_page(SN, retry, actual, guard=lambda: True)
        assert receipt.verified
        after = await archive.async_private_detail(SN, identity)
        assert after.ride.query_month == "202607"
        assert (
            after.geometry.query_month == "202608" and after.geometry_hash == before.geometry_hash
        )
        await save_track(archive, "202607", 14, low, simplified=True)
        audited_at = NOW + timedelta(seconds=15)
        await archive.async_start_history_audit(SN, audited_at, guard=lambda: True)
        for _ in range(4):
            await archive.async_step_history_audit(SN, audited_at, guard=lambda: True)
        await archive.async_export_archive(exported)
    finally:
        await archive.async_close()

    # Startup recovery must accept the exact old-month original from the managed copy.
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM detail_payloads WHERE hash=?", (before.geometry_hash,))
    reopened = RideArchive(path, OWNER)
    try:
        await reopened.async_open()
        mixed = await reopened.async_private_detail(SN, identity)
        assert mixed.latest.query_month == "202607" and mixed.latest.payload()["trail"] == low
        assert mixed.geometry.query_month == "202608" and mixed.geometry.payload()["trail"] == high
        assert mixed.geometry_hash == before.geometry_hash != mixed.latest_hash
        assert mixed.latest_quality.valid_point_count == 1
        assert mixed.selected_quality.valid_point_count == 3
        assert mixed.ride.distance_m == 14000
        assert (await reopened.async_history_plan(SN)).gap_months == 1
        evidence = await reopened.async_history_evidence(SN, guard=lambda: True)
        assert evidence.gaps.pending == 0 and evidence.gaps.resolved == 1
        assert (
            await reopened.async_history_page(SN, baseline.plan_id, "202607", 1, guard=lambda: True)
        ).payload() == wrong.payload()
        assert {r.ride_id for r in (await reopened.async_page(SN)).rides} == {identity, "reused-2"}
        assert await reopened.async_private_detail("other-vehicle", identity) is None
        assert await reopened.async_private_detail(SN, "reused-2") is None
        result = await reopened.async_reconstruct_ride(SN, identity, guard=lambda: True)
        assert result.status == "healthy"
    finally:
        await reopened.async_close()

    restored = RideArchive(tmp_path / "restored.sqlite3", OWNER)
    overlapping = RideArchive(earlier, OWNER)
    foreign = RideArchive(tmp_path / "foreign.sqlite3", "f" * 64)
    try:
        await restored.async_open()
        assert await restored.async_merge_archive(exported) == {"rides": 2, "details": 1}
        imported = await restored.async_private_detail(SN, identity)
        assert (
            imported.latest_hash == mixed.latest_hash
            and imported.geometry_hash == before.geometry_hash
        )
        assert imported.geometry.query_month == "202608" and imported.ride.distance_m == 14000
        await restored.async_merge_archive(earlier)
        retained = await restored.async_private_detail(SN, identity)
        assert (
            retained.latest_hash == mixed.latest_hash
            and retained.geometry_hash == before.geometry_hash
        )
        assert retained.ride.query_month == "202607" and retained.ride.distance_m == 14000
        await overlapping.async_open()
        assert await overlapping.async_merge_archive(exported) == {"rides": 0, "details": 0}
        joined = await overlapping.async_private_detail(SN, identity)
        assert (
            joined.latest_hash == mixed.latest_hash and joined.geometry_hash == before.geometry_hash
        )
        assert joined.ride.query_month == "202607" and joined.ride.distance_m == 14000
        assert await overlapping.async_merge_archive(exported) == {"rides": 0, "details": 0}
        await foreign.async_open()
        with pytest.raises(ArchiveError) as rejected:
            await foreign.async_merge_archive(exported)
        assert rejected.value.kind is ArchiveFailure.OWNER
        assert await foreign.async_private_detail(SN, identity) is None
    finally:
        await restored.async_close()
        await overlapping.async_close()
        await foreign.async_close()


async def test_import_does_not_join_unrelated_months_on_ride_id_alone(tmp_path):
    target = RideArchive(tmp_path / "target.sqlite3", OWNER)
    source = RideArchive(tmp_path / "source.sqlite3", OWNER)
    try:
        for archive, month in ((target, "202608"), (source, "202607")):
            await archive.async_open()
            plan = HistoryPlan.create("b" * 32, vehicle_key(SN), month, month, NOW.isoformat())
            await archive.async_set_history_plan(SN, plan, None, guard=lambda: True)
            await archive.async_accept_history_page(
                SN, plan, record(("same-id",), 1, month), guard=lambda: True
            )
        exported = tmp_path / "independent-month.sqlite3"
        await source.async_export_archive(exported)
        with pytest.raises(ArchiveError) as error:
            await target.async_merge_archive(exported)
        assert error.value.kind is ArchiveFailure.SCHEMA
        assert await target.async_month(SN, "202607") is None
        assert await target.async_month(SN, "202608") is not None
    finally:
        await target.async_close()
        await source.async_close()


@pytest.mark.parametrize(
    "reason",
    ["partial", "recent", "source_before", "newer", "ids", "membership", "size", "pages", "future"],
)
async def test_month_reuse_does_not_turn_unproven_evidence_into_verified_root(
    tmp_path, monkeypatch, reason
):
    from custom_components.ninebot import history_reuse

    archive = RideArchive(tmp_path / "rejected-reuse.sqlite3", OWNER)
    await archive.async_open()
    baseline, source = await reusable_month(
        archive,
        month="202609" if reason == "recent" else "202608",
        partial=reason == "partial",
        source_before=reason == "source_before",
    )
    try:

        def alter():
            db = archive._db()
            with db:
                if reason == "newer":
                    db.execute(
                        "UPDATE months SET observed=?", ((NOW + timedelta(seconds=5)).isoformat(),)
                    )
                elif reason == "ids":
                    db.execute(
                        "UPDATE history_pages SET ids=? WHERE page=1",
                        (encoded({"ids": ["unverified"]}),),
                    )
                elif reason == "membership":
                    db.execute("DELETE FROM membership WHERE ride='reused-1'")

        from custom_components.ninebot.archive_codec import encoded

        await archive._run(alter)
        if reason == "size":
            monkeypatch.setattr(history_reuse, "MAX_BYTES", 1)
        if reason == "pages":
            monkeypatch.setattr(history_reuse, "MAX_PAGES", 1)
        when = NOW + timedelta(seconds=1 if reason == "future" else 10)
        assert not await archive.async_reuse_history_month(SN, when, guard=lambda: True)
        assert await archive.async_history_plan(SN) == baseline
        assert not await archive.async_history_page(
            SN, baseline.plan_id, baseline.end_month, 1, guard=lambda: True
        )
    finally:
        await archive.async_close()


async def test_month_reuse_is_atomic_if_checkpoint_write_fails(tmp_path, monkeypatch):
    from custom_components.ninebot import history_reuse

    archive = RideArchive(tmp_path / "reuse-rollback.sqlite3", OWNER)
    await archive.async_open()
    baseline, _ = await reusable_month(archive)
    try:

        def fail(*args):
            raise ValueError("synthetic checkpoint failure")

        monkeypatch.setattr(history_reuse, "put_root", fail)
        with pytest.raises(ArchiveError):
            await archive.async_reuse_history_month(
                SN, NOW + timedelta(seconds=10), guard=lambda: True
            )
        assert await archive.async_history_plan(SN) == baseline
        assert (
            await archive.async_history_page(SN, baseline.plan_id, "202608", 1, guard=lambda: True)
            is None
        )
        await archive._run(lambda: archive._check(archive._db()))
    finally:
        await archive.async_close()


@pytest.mark.parametrize("reason", ["owner", "paused", "foreign", "corrupt"])
async def test_month_reuse_respects_owner_pause_and_verified_originals(tmp_path, reason):
    archive = RideArchive(tmp_path / "reuse-guards.sqlite3", OWNER)
    await archive.async_open()
    baseline, _ = await reusable_month(archive)
    try:
        when = NOW + timedelta(seconds=10)
        if reason == "owner":
            with pytest.raises(ArchiveError) as err:
                await archive.async_reuse_history_month(SN, when, guard=lambda: False)
            assert err.value.kind is ArchiveFailure.OWNER
        elif reason == "paused":
            await archive.async_set_history_paused(SN, True, guard=lambda: True)
            assert not await archive.async_reuse_history_month(SN, when, guard=lambda: True)
        elif reason == "foreign":
            assert not await archive.async_reuse_history_month("foreign", when, guard=lambda: True)
        else:

            def corrupt():
                db = archive._db()
                with db:
                    db.execute("UPDATE history_payloads SET body=?", (b"invalid-original",))

            await archive._run(corrupt)
            with pytest.raises(ArchiveError) as err:
                await archive.async_reuse_history_month(SN, when, guard=lambda: True)
            assert err.value.kind is ArchiveFailure.OBJECT
        assert await archive.async_history_plan(SN) == baseline
        assert not await archive.async_history_page(
            SN, baseline.plan_id, "202608", 1, guard=lambda: True
        )
    finally:
        await archive.async_close()


async def test_reuse_provenance_rejects_acceptance_before_source_receipt(tmp_path):
    from custom_components.ninebot.archive_codec import decoded, encoded
    from custom_components.ninebot.history_reuse import check

    archive = RideArchive(tmp_path / "reuse-time.sqlite3", OWNER)
    await archive.async_open()
    await reusable_month(archive)
    try:
        await archive.async_reuse_history_month(SN, NOW + timedelta(seconds=10), guard=lambda: True)

        def verify():
            db = archive._db()
            key, value = db.execute(
                "SELECT key,value FROM meta WHERE key LIKE 'history_reuse:%'"
            ).fetchone()
            forged = decoded(value)
            forged["accepted_at"] = NOW.isoformat()
            with pytest.raises(ValueError, match="acceptance time"):
                check(db, key, encoded(forged))

        await archive._run(verify)
    finally:
        await archive.async_close()


@pytest.mark.parametrize("fault", ["missing_link", "wrong_latest", "parent_ids", "duplicate_ids"])
async def test_reference_gap_blocks_new_completion_without_changing_raw_or_checkpoint(store, fault):
    from dataclasses import replace

    root = await completed_discovery(store)
    for identity in ("ride-one", "ride-two"):
        await save_track(store, identity, "120,30,1,1;120.1,30.1,2,2")
    assert (await store.async_history_health(SN, root.plan_id)).reference_issues == 0

    def damage_refs():
        with store._db() as db:
            if fault == "missing_link":
                db.execute("DELETE FROM membership WHERE ride='ride-one'")
            elif fault == "wrong_latest":
                db.execute("UPDATE membership SET latest=0 WHERE ride='ride-two'")
            elif fault == "parent_ids":
                db.execute("UPDATE months SET ids='invalid-json' WHERE month='202610'")
            else:
                db.execute(
                    "UPDATE months SET ids=? WHERE month='202610'",
                    ('{"ids":["ride-two","ride-two"]}',),
                )

    await store._run(damage_refs)
    health = await store.async_history_health(SN, root.plan_id)
    assert health.saved == 2 and health.missing == health.quality_pending == 0
    assert health.reference_issues == (2 if fault in {"parent_ids", "duplicate_ids"} else 1)
    before = store.path.read_bytes()
    assert (
        await store.async_finish_history_baseline(
            SN, root, NOW + timedelta(seconds=10), guard=lambda: True
        )
        == root
    )
    with pytest.raises(ArchiveError):
        await store.async_set_history_plan(
            SN,
            replace(root, state=HistoryState.COMPLETE, revision=root.revision + 1),
            root,
            guard=lambda: True,
        )
    assert store.path.read_bytes() == before
    assert await store.async_history_plan(SN) == root


@pytest.mark.parametrize("complete", [False, True])
async def test_partial_retention_and_complete_withdrawal_are_not_reference_errors(store, complete):
    root = await completed_discovery(store)
    for identity in ("ride-one", "ride-two"):
        await save_track(store, identity, "120,30,1,1;120.1,30.1,2,2")
    await store.async_record_month(
        SN,
        travel({"times": 1 if complete else 2, "list": [{"travel_id": "ride-two"}]}, "202610"),
        NOW + timedelta(seconds=5),
    )
    health = await store.async_history_health(SN, root.plan_id)
    assert health.reference_issues == 0
    finished = await store.async_finish_history_baseline(
        SN, root, NOW + timedelta(seconds=10), guard=lambda: True
    )
    assert finished.state is HistoryState.COMPLETE


async def test_older_only_link_loss_is_counted_once_for_one_ride_in_two_months(store):
    first = await store.async_accept_history_page(
        SN, initial(), record(total=1), guard=lambda: True
    )
    last = await store.async_accept_history_page(
        SN, first.root, record(total=1, month="202609"), guard=lambda: True
    )
    await save_track(store, "ride-one", "120,30,1,1;120.1,30.1,2,2")

    def lose_old_link():
        with store._db() as db:
            db.execute("DELETE FROM membership WHERE month='202609'")

    await store._run(lose_old_link)
    health = await store.async_history_health(SN, last.root.plan_id)
    assert health.discovered == health.saved == health.reference_issues == 1
    assert (
        await store.async_finish_history_baseline(
            SN, last.root, NOW + timedelta(seconds=10), guard=lambda: True
        )
        == last.root
    )


async def enumeration_page(store, *, as_of=NOW):
    return await store.async_recorded_page(
        SN,
        datetime(2026, 10, 1, tzinfo=UTC),
        datetime(2026, 11, 1, tzinfo=UTC),
        as_of,
        limit=10,
    )


async def enumerated_month(store):
    first = await store.async_accept_history_page(SN, initial(), record(), guard=lambda: True)
    return await store.async_accept_history_page(
        SN, first.root, record(("ride-two",)), guard=lambda: True
    )


async def test_page_membership_proves_separate_records_without_changing_daily_totals(store):
    observed = datetime(2026, 11, 2, tzinfo=UTC)
    # A stored older ID must not rejoin the two verified pages.
    older = record(("superseded",), 1, received_at=observed - timedelta(days=1))
    await store.async_record_month(
        SN, travel(older.payload(), "202610"), older.received_at, older.backend_version, raw=older
    )
    root = initial()
    for ride_id, km, seconds in (("long-distance", 8, 900), ("long-duration", 2, 1500)):
        row = {
            "travel_id": ride_id,
            "mileages": km,
            "duration": seconds,
            "start_time": 1791300000,
            "end_time": 1791300000 + seconds,
        }
        accepted = await store.async_accept_history_page(
            SN,
            root,
            record(received_at=observed, total_mileages=10, list=[row]),
            guard=lambda: True,
        )
        root = accepted.root
    months = ("202610",)
    plain = ArchiveStatisticsView.from_months(SN, await store.async_statistics_months(SN, months))
    verified = ArchiveStatisticsView.from_months(
        SN, await store.async_statistics_months(SN, months, verify_month=(months[0], observed))
    )
    assert (
        statistics_response(plain, SN, months, observed, True)["days"]
        == statistics_response(verified, SN, months, observed, True, True)["days"]
    )
    records = month_ride_records(verified, SN, months[0], observed, True)
    assert records["membership_evidence"] == "verified_pages"
    assert records["metrics"]["distance_km"]["month_max"] == 8
    assert records["metrics"]["duration_s"]["month_max"] == 1500


@pytest.mark.parametrize("offset_us", [0, 123456])
async def test_recorded_enumeration_matches_receipt_without_rewriting_partial_source(
    store, offset_us
):
    source_time = NOW + timedelta(microseconds=offset_us)
    first = await store.async_accept_history_page(
        SN, initial(), record(received_at=source_time), guard=lambda: True
    )
    assert (await enumeration_page(store)).months[0].enumeration is None
    second = await store.async_accept_history_page(
        SN, first.root, record(("ride-two",), received_at=source_time), guard=lambda: True
    )
    before = store.path.read_bytes()
    page = await enumeration_page(store, as_of=source_time)
    assert page.months[0].list_complete is False
    assert page.months[0].returned_count == 1
    evidence = page.months[0].enumeration
    assert (
        evidence and evidence.pages == evidence.rides == 2 and evidence.received_at == source_time
    )
    records_view = ArchiveStatisticsView.from_months(
        SN,
        await store.async_statistics_months(SN, ("202610",), verify_month=("202610", source_time)),
    )
    assert records_view.has_verified_pages(SN, "202610")
    daily_view = ArchiveStatisticsView.from_months(
        SN, await store.async_statistics_months(SN, ("202610",))
    )
    assert records_view.month_completeness_basis(
        SN, "202610"
    ) == daily_view.month_completeness_basis(SN, "202610")
    assert records_view.month_rides(SN, "202610") == daily_view.month_rides(SN, "202610")
    assert store.path.read_bytes() == before
    assert (await enumeration_page(store, as_of=NOW - timedelta(seconds=1))).months[
        0
    ].enumeration is None
    assert not (
        await store.async_recorded_page(
            "other-vehicle", NOW - timedelta(days=1), NOW + timedelta(days=1), NOW
        )
    ).months
    # A newer single-page summary invalidates this exact-receipt evidence, even
    # with the same reported count. It does not rewrite old page evidence.
    await store.async_record_month(
        SN, travel({"times": 2, "list": []}, "202610"), NOW + timedelta(seconds=1)
    )
    assert (await enumeration_page(store, as_of=NOW + timedelta(seconds=1))).months[
        0
    ].enumeration is None
    assert (await store.async_history_plan(SN)) == second.root


@pytest.mark.parametrize(
    "fault",
    [
        "missing_page",
        "source_backend",
        "source_endpoint",
        "unstable_total",
        "first_page",
        "missing_membership",
        "latest_flag",
        "missing_payload",
        "bad_json",
        "oversize",
        "parent_selection",
        "future_source",
        "not_verified",
        "ambiguous_run",
    ],
)
async def test_recorded_enumeration_rejects_unproven_headers_indexes_and_relationships(
    store, fault
):
    await enumerated_month(store)
    assert (await enumeration_page(store)).months[0].enumeration

    def corrupt():
        db = store._db(write=True)
        with db:
            if fault == "missing_page":
                db.execute("DELETE FROM history_pages WHERE page=1")
            elif fault == "source_backend":
                db.execute("UPDATE history_pages SET backend='0.2.0'")
            elif fault == "source_endpoint":
                db.execute("UPDATE history_pages SET endpoint='unknown'")
            elif fault == "unstable_total":
                db.execute("UPDATE history_pages SET total=3 WHERE page=1")
            elif fault == "first_page":
                db.execute("UPDATE history_ids SET first_page=2 WHERE first_page=1")
            elif fault == "missing_membership":
                db.execute("DELETE FROM membership WHERE ride='ride-one'")
            elif fault == "latest_flag":
                db.execute("UPDATE membership SET latest=1")
            elif fault == "missing_payload":
                db.execute("DELETE FROM history_payloads")
            elif fault == "bad_json":
                db.execute("UPDATE history_pages SET ids='{' WHERE page=1")
            elif fault == "oversize":
                db.execute(
                    "UPDATE history_pages SET ids=? WHERE page=1", (" " * (1024 * 1024 + 1),)
                )
            elif fault == "parent_selection":
                db.execute("UPDATE months SET ids=?", ('{"ids":["ride-one"]}',))
            elif fault == "future_source":
                db.execute(
                    "UPDATE history_pages SET observed=? WHERE page=1",
                    ((NOW + timedelta(seconds=1)).isoformat(),),
                )
            elif fault == "not_verified":
                db.execute("UPDATE history_months SET verified=0")
            else:
                db.execute(
                    "INSERT INTO history_months SELECT vehicle,?,month,pages,known,total,"
                    "verified,stop,observed FROM history_months",
                    ("b" * 32,),
                )

    await store._run(corrupt)
    before = store.path.read_bytes()
    assert (await enumeration_page(store)).months[0].enumeration is None
    assert store.path.read_bytes() == before


async def test_empty_enumerated_month_has_explicit_zero_count(store):
    second = await enumerated_month(store)
    await store.async_accept_history_page(
        SN, second.root, record((), 0, "202609"), guard=lambda: True
    )
    page = await store.async_recorded_page(
        SN, datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 10, 1, tzinfo=UTC), NOW
    )
    evidence = page.months[0].enumeration
    assert evidence and evidence.pages == 1 and evidence.rides == 0

    # A complete empty page remains an independent receipt when the month original is absent.
    def remove_month_original():
        with store._db() as db:
            db.execute(
                "DELETE FROM month_sources WHERE vehicle=? AND month=?", (vehicle_key(SN), "202609")
            )

    await store._run(remove_month_original)
    view = ArchiveStatisticsView.from_months(
        SN, await store.async_statistics_months(SN, ("202609",))
    )
    assert view.month_completeness_basis(SN, "202609") == "verified_pages"
    assert day_summary(view, SN, date(2026, 9, 14), NOW).ride_count == 0


async def test_motor_empty_page_keeps_daily_source_and_verified_links(store):
    raw = build_record(
        Endpoint.TRAVEL,
        {"list": None, "times": 0, "total_mileages": "0.0", "detail": ["0"] * 31},
        NOW,
        "202610",
        backend_version="0.1.7",
        endpoint_version=MOTOR_MONTH_CONTRACT,
    )
    result = await store.async_accept_history_page(SN, initial(), raw, guard=lambda: True)
    assert result.verified and result.root.next_month == "202609"
    day = await store.async_daily_coverage(SN, date(2026, 10, 12), NOW, guard=lambda: True)
    assert (day.verdict, day.chart_km, day.recorded_rides) == ("matched", 0, 0)
    await store.async_start_history_audit(SN, NOW, guard=lambda: True)
    await store.async_step_history_audit(SN, NOW, guard=lambda: True)
    refs = (await store.async_history_verification_status(SN))[3].page_references
    assert refs.complete and refs.captured_links_verified


async def test_absent_ride_list_cannot_certify_an_empty_day(store):
    payload = {"times": 0, "total_mileages": "0.0", "detail": ["0"] * 31}
    raw = build_record(Endpoint.TRAVEL, payload, NOW, "202610", backend_version="0.1.7")
    month = travel(payload, "202610")
    assert month.summary.ride_count == 0 and month.summary.list_complete is None
    await store.async_record_month(SN, month, NOW, "0.1.7", raw=raw)
    day = await store.async_daily_coverage(SN, date(2026, 10, 12), NOW, guard=lambda: True)
    assert (day.verdict, day.pages) == ("unverified", "unverified")
    assert day.chart_km == 0


async def test_month_first_day_closes_only_with_both_months_observed_after_day_end(store):
    # The previous month's list can receive a ride that ends after midnight in Shanghai.
    early = datetime(2026, 9, 30, 16, 1, tzinfo=UTC)
    closed = datetime(2026, 10, 1, 16, 3, tzinfo=UTC)

    async def observe(month, days, stamp):
        payload = {
            "month": month,
            "times": 0,
            "total_mileages": 0,
            "list": None,
            "detail": [0] * days,
        }
        raw = build_record(Endpoint.TRAVEL, payload, stamp, month, backend_version="0.1.7")
        await store.async_record_month(SN, travel(payload, month), stamp, "0.1.7", raw=raw)

    await observe("202609", 30, early)
    await observe("202610", 31, closed)
    day = date(2026, 10, 1)
    before = await store.async_daily_coverage(SN, day, closed, guard=lambda: True)
    assert (before.verdict, before.page_month) == ("unverified", "202609")
    await observe("202609", 30, closed)
    after = await store.async_daily_coverage(SN, day, closed, guard=lambda: True)
    assert (after.verdict, after.recorded_rides, after.chart_km) == ("matched", 0, 0)


@pytest.mark.parametrize("retain_original", [True, False])
async def test_old_zero_month_needs_membership_evidence_on_upgrade(store, retain_original):
    previous = {"times": 0, "total_mileages": 0, "detail": [0] * 30}
    # Before 2.2.23 a missing list key produced the same normalized row as null.
    previous_projection = travel({**previous, "list": None}, "202609")
    original = build_record(Endpoint.TRAVEL, previous, NOW, "202609", backend_version="0.1.7")
    await store.async_record_month(
        SN, previous_projection, NOW, "0.1.7", raw=original if retain_original else None
    )
    current = {"times": 0, "list": [], "total_mileages": 0, "detail": [0] * 31}
    raw = build_record(Endpoint.TRAVEL, current, NOW, "202610", backend_version="0.1.7")
    await store.async_record_month(SN, travel(current, "202610"), NOW, "0.1.7", raw=raw)
    result = await store.async_daily_coverage(SN, date(2026, 10, 1), NOW, guard=lambda: True)
    assert (result.verdict, result.pages, result.page_month) == (
        "unverified",
        "unverified",
        "202609",
    )
    assert result.chart_km == 0

    view = ArchiveStatisticsView.from_months(
        SN, await store.async_statistics_months(SN, ("202609", "202610"))
    )
    first = day_summary(view, SN, date(2026, 10, 1), NOW)
    assert first.distance_km == 0 and first.ride_count is None
    assert first.reason("ride_count") == "adjacent_month_not_observed"
    assert day_summary(view, SN, date(2026, 10, 2), NOW).ride_count == 0
    assert view.month(SN, "202609").list_complete is None


@pytest.mark.parametrize("reported", ["202609", "not-a-month", 202609])
async def test_contradictory_body_month_is_retained_as_gap_without_indexing(store, reported):
    payload = {"month": reported, "times": 1, "list": [{"travel_id": "wrong-month-ride"}]}
    raw = build_record(
        Endpoint.TRAVEL,
        payload,
        NOW,
        "202610",
        backend_version="0.1.7",
        endpoint_version=initial().provider,
    )
    result = await store.async_accept_history_page(SN, initial(), raw, guard=lambda: True)
    assert result.stop == "schema" and result.finished and not result.verified
    assert result.unique_count == 0 and result.root.gap_months == 1
    assert result.root.next_month == "202609" and not result.root.discovery_complete
    saved = await store.async_history_page(SN, initial().plan_id, "202610", 1, guard=lambda: True)
    assert saved.payload() == payload
    assert await store.async_month(SN, "202610") is None
    await store.async_start_history_audit(SN, NOW, guard=lambda: True)
    audit = await store.async_step_history_audit(SN, NOW, guard=lambda: True)
    assert audit.complete and audit.payloads_verified
    checks = (await store.async_history_verification_status(SN))[3].page_references
    assert checks.complete and checks.unverifiable == 1 and checks.conflicts == 0
    assert not checks.captured_links_verified
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT count(*) FROM rides").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM membership").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM history_ids").fetchone()[0] == 0
    path = store.path
    await store.async_close()
    reopened = RideArchive(path, OWNER)
    try:
        await reopened.async_open()
        assert await reopened.async_history_plan(SN) == result.root
        assert (
            await reopened.async_history_page(
                SN, initial().plan_id, "202610", 1, guard=lambda: True
            )
        ).payload() == payload
        following = await reopened.async_accept_history_page(
            SN,
            result.root,
            record((), 0, "202609", received_at=NOW + timedelta(seconds=1)),
            guard=lambda: True,
        )
        assert following.verified and following.root.discovery_complete
        assert following.root.gap_months == 1 and following.root.verified_months == 1
        assert following.root.state is HistoryState.PRESERVE
    finally:
        await reopened.async_close()


@pytest.mark.parametrize("reported", ["202610", 202610])
async def test_matching_reported_body_month_keeps_normal_history_projection(store, reported):
    raw = build_record(
        Endpoint.TRAVEL,
        {"month": reported, "times": 1, "list": [{"travel_id": "matching-month-ride"}]},
        NOW,
        "202610",
        backend_version="0.1.7",
        endpoint_version=initial().provider,
    )
    receipt = await store.async_accept_history_page(SN, initial(), raw, guard=lambda: True)
    assert receipt.verified and receipt.stop is None
    month = await store.async_month(SN, "202610")
    assert month is not None and month.travel.rides[0].ride_id == "matching-month-ride"


async def test_riding_day_from_late_detail_starts_at_its_own_receipt(store):
    from custom_components.ninebot.archive_statistics import ArchiveStatisticsView
    from custom_components.ninebot.statistics_actions import observed_ride_dates
    from custom_components.ninebot.travel import parse_ride

    month = "202610"
    await store.async_record_month(
        SN, travel({"times": 2, "list": [{"travel_id": "late"}]}, month), NOW
    )
    later = NOW + timedelta(days=1)
    ride = parse_ride(
        {"travel_id": "late", "end_time_format": "2026-10-10 05:00:00"},
        month,
        source=Endpoint.TRIP_DETAIL,
    )
    await store.async_record_detail(SN, ride, later)
    view = ArchiveStatisticsView.from_months(SN, await store.async_statistics_months(SN, (month,)))
    assert not observed_ride_dates(view, SN, month, NOW)
    assert observed_ride_dates(view, SN, month, later) == {date(2026, 10, 10): later}
