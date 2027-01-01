"""Synthetic local recovery evidence, real SQLite, no cloud or production HA."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.history_plan import HistoryPlan
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.ride_archive import (
    ArchiveError,
    ArchiveFailure,
    RideArchive,
    vehicle_key,
)
from custom_components.ninebot.travel import merge_detail, parse_ride

NOW = datetime(2026, 10, 14, tzinfo=UTC)
SN = "synthetic-recovery-vehicle"
OWNER = hashlib.sha256(b"synthetic-recovery-owner").hexdigest()
ROW = {
    "travel_id": "ride-a",
    "start_time": int(NOW.timestamp()) - 600,
    "end_time": int(NOW.timestamp()),
    "mileages": 2,
    "duration": 600,
    "ec": 40,
}


async def seed(tmp_path, *, identified=True, witness=True, witness_row=None):
    archive = RideArchive(tmp_path / "rides.sqlite3", OWNER)
    await archive.async_open()
    month = travel({"times": 1, "list": [ROW]}, "202610")
    await archive.async_record_month(SN, month, NOW)
    if witness:
        root = HistoryPlan.create("a" * 32, vehicle_key(SN), "202610", "202610", NOW.isoformat())
        await archive.async_set_history_plan(SN, root, None, guard=lambda: True)
        claimed = await archive.async_claim_history_page(SN, NOW, 30, guard=lambda: True)
        await archive.async_accept_history_page(
            SN,
            claimed,
            build_record(
                Endpoint.TRAVEL,
                {"times": 1, "list": [witness_row or ROW]},
                NOW,
                "202610",
                backend_version="0.1.7",
                endpoint_version=root.provider,
            ),
            guard=lambda: True,
        )
    payload = {**ROW, "mileages": 2.5, "ec": 50, "trail": "120,30,1,1;120.001,30.001,2,2"}
    if not identified:
        payload.pop("travel_id")
    detail = parse_ride(payload, "202610", source=Endpoint.TRIP_DETAIL)
    ride = merge_detail(month.rides[0], detail)
    raw = build_record(Endpoint.TRIP_DETAIL, payload, NOW + timedelta(seconds=1), "202610")
    await archive.async_record_detail(SN, ride, raw.received_at, raw=raw)
    return archive


async def damage(archive, *, field="distance_m", value=999):
    def edit():
        db = archive._db()
        row = db.execute("SELECT data FROM rides WHERE id='ride-a'").fetchone()
        data = json.loads(row[0])
        data[field] = value
        with db:
            db.execute("UPDATE rides SET data=? WHERE id='ride-a'", (json.dumps(data),))

    await archive._run(edit)


@pytest.mark.parametrize("identified", [True, False])
async def test_correct_scalar_only_after_backup_preserve_raw_and_revision(tmp_path, identified):
    archive = await seed(tmp_path, identified=identified)
    try:
        await damage(archive)
        before = await archive.async_private_detail(SN, "ride-a")
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        assert result.status == "repairable" and result.fields == ("distance_m",)
        assert not result.repaired and not list(tmp_path.glob("*.recovery-*.sqlite3"))
        repaired = await archive.async_reconstruct_ride(
            SN, "ride-a", guard=lambda: True, repair=True
        )
        assert repaired.repaired
        after = await archive.async_private_detail(SN, "ride-a")
        assert after.ride.distance_m == 2500
        assert (
            after.latest_hash == before.latest_hash and after.geometry_hash == before.geometry_hash
        )
        assert after.latest.received_at == before.latest.received_at
        assert after.scalar_revision > before.scalar_revision
        backups = list(tmp_path.glob("*.recovery-*.sqlite3"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0])) as db, db:
            assert (
                json.loads(db.execute("SELECT data FROM rides").fetchone()[0])["distance_m"] == 999
            )
        assert (
            await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        ).status == "healthy"
        assert len(list(tmp_path.glob("*.recovery-*.sqlite3"))) == 1
    finally:
        await archive.async_close()


async def test_idless_requires_independent_page_not_normalized_start_guess(tmp_path):
    archive = await seed(tmp_path, identified=False, witness=False)
    try:
        await damage(archive)
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.status == "unverifiable" and not result.repaired
        assert (await archive.async_private_detail(SN, "ride-a")).ride.distance_m == 999
    finally:
        await archive.async_close()


async def test_never_restore_older_payload_over_newer_index(tmp_path):
    archive = await seed(tmp_path)
    try:
        await archive._run(
            lambda: archive._db().execute(
                "UPDATE rides SET observed=?", ((NOW + timedelta(seconds=20)).isoformat(),)
            )
        )
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.status == "stale" and not result.repaired
    finally:
        await archive.async_close()


async def test_corrupt_payload_preserved_and_no_silent_cloud_repair(tmp_path):
    archive = await seed(tmp_path)
    try:

        def corrupt():
            with archive._db() as db:
                db.execute("UPDATE detail_payloads SET body=?", (b"bad-original",))

        await archive._run(corrupt)
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.status == "corrupt" and not result.repaired
        assert (
            await archive._run(
                lambda: archive._db().execute("SELECT body FROM detail_payloads").fetchone()[0]
            )
            == b"bad-original"
        )
    finally:
        await archive.async_close()


async def test_ownership_revoked_during_backup_prevents_commit(tmp_path, monkeypatch):
    archive = await seed(tmp_path)
    permitted = True
    try:
        await damage(archive)
        original = archive._backup

        def backup(destination, *, recovery=False):
            nonlocal permitted
            original(destination, recovery=recovery)
            permitted = False

        monkeypatch.setattr(archive, "_backup", backup)
        with pytest.raises(ArchiveError) as err:
            await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: permitted, repair=True)
        assert err.value.kind is ArchiveFailure.OWNER
        assert (await archive.async_private_detail(SN, "ride-a")).ride.distance_m == 999
    finally:
        await archive.async_close()


async def test_backup_failure_preserves_index(tmp_path, monkeypatch):
    archive = await seed(tmp_path)
    try:
        await damage(archive)

        def failed(destination, *, recovery=False):
            raise ArchiveError(ArchiveFailure.STORAGE)

        monkeypatch.setattr(archive, "_backup", failed)
        with pytest.raises(ArchiveError) as err:
            await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert err.value.kind is ArchiveFailure.STORAGE
        assert (await archive.async_private_detail(SN, "ride-a")).ride.distance_m == 999
    finally:
        await archive.async_close()


async def test_missing_detail_field_not_certified_or_erased(tmp_path):
    archive = await seed(tmp_path)
    try:
        # Detail never reported server_average_speed_raw; retain old fact, but
        # explicitly exclude it from fields verified against the latest raw.
        await damage(archive, field="server_average_speed_raw", value=42)
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.status == "healthy" and not result.repaired
        assert "server_average_speed_raw" not in result.checked_fields
        assert (
            await archive.async_private_detail(SN, "ride-a")
        ).ride.server_average_speed_raw == 42
    finally:
        await archive.async_close()


async def test_time_index_rebuilt_and_recovery_copy_keeps_bad_index(tmp_path):
    archive = await seed(tmp_path)
    try:

        def damage_index():
            with archive._db() as db:
                db.execute("UPDATE rides SET started=?", ((NOW - timedelta(days=1)).isoformat(),))

        await archive._run(damage_index)
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.repaired and result.fields == ("time_index",)
        await archive._run(lambda: archive._check(archive._db()))
        with closing(sqlite3.connect(next(tmp_path.glob("*.recovery-*.sqlite3")))) as db, db:
            assert (
                db.execute("SELECT started FROM rides").fetchone()[0]
                == (NOW - timedelta(days=1)).isoformat()
            )
    finally:
        await archive.async_close()


async def test_backup_refuses_active_transaction_without_committing_it(tmp_path):
    archive = await seed(tmp_path)
    try:

        def active():
            db = archive._db()
            db.execute("UPDATE rides SET observed=observed")
            try:
                with pytest.raises(ArchiveError) as err:
                    archive._backup(tmp_path / "active.sqlite3")
                assert err.value.kind is ArchiveFailure.BUSY
                assert db.in_transaction
            finally:
                db.rollback()

        await archive._run(active)
        assert not (tmp_path / "active.sqlite3").exists()
    finally:
        await archive.async_close()


async def test_job_restart_coalesces_and_reuses_one_recovery_point(tmp_path):
    archive = await seed(tmp_path, identified=False)
    await damage(archive)
    started = await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
    assert (await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)) == started
    first = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
    assert first.checked == first.repaired == 1 and first.blocked == 0
    backups = list(tmp_path.glob("*.recovery-*.sqlite3"))
    assert len(backups) == 1
    await archive.async_close()
    archive = RideArchive(tmp_path / "rides.sqlite3", OWNER)
    await archive.async_open()
    try:
        finished = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert finished.job_id == started.job_id and finished.state == "complete"
        assert finished.checked == 1 and not finished.changed
        assert list(tmp_path.glob("*.recovery-*.sqlite3")) == backups
        assert (await archive.async_private_detail(SN, "ride-a")).ride.distance_m == 2500
    finally:
        await archive.async_close()


async def test_job_pause_cancel_and_scope_change_are_honest(tmp_path):
    archive = await seed(tmp_path)
    try:
        job = await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        paused = await archive.async_reconstruction_job(SN, "pause", NOW, guard=lambda: True)
        assert paused.state == "paused"
        assert (
            await archive.async_reconstruction_job(SN, "step", NOW, guard=lambda: True)
        ) == paused
        assert not list(tmp_path.glob("*.recovery-*.sqlite3"))

        # A managed archive update invalidates captured completeness even if
        # all currently selected raw fields agree; never certify changing scope.
        def change_revision():
            with archive._db():
                archive._revision(bump=True)

        await archive._run(change_revision)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        finished = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert finished.job_id == job.job_id and finished.changed and finished.state == "with_gaps"
        new = await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        assert new.job_id != job.job_id
        cancelled = await archive.async_reconstruction_job(SN, "cancel", NOW, guard=lambda: True)
        assert cancelled.state == "cancelled"
        assert (
            await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        ) == cancelled
    finally:
        await archive.async_close()


async def test_job_corrupt_backup_never_changes_more_data(tmp_path):
    archive = await seed(tmp_path)
    try:
        job = await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        backup = next(tmp_path.glob("*.recovery-*.sqlite3"))
        with backup.open("ab") as stream:
            stream.write(b"modified recovery point")
        blocked = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert blocked.state == "blocked_recovery"
        current = await archive.async_reconstruction_job(SN, "status", NOW, guard=lambda: True)
        assert current.job_id == job.job_id and current.checked == 1
        assert not archive.write_paused
        assert (await archive.async_private_detail(SN, "ride-a")).latest is not None
    finally:
        await archive.async_close()


async def test_job_records_corrupt_original_gap_without_deleting_it(tmp_path):
    archive = await seed(tmp_path)
    try:

        def corrupt():
            with archive._db() as db:
                db.execute("UPDATE detail_payloads SET body=?", (b"bad-original",))

        await archive._run(corrupt)
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        first = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert first.blocked == 1 and first.repaired == 0
        done = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert done.state == "with_gaps"
        assert (
            await archive._run(
                lambda: archive._db().execute("SELECT body FROM detail_payloads").fetchone()[0]
            )
            == b"bad-original"
        )
    finally:
        await archive.async_close()


async def test_two_repairs_use_one_backup_and_failed_transaction_keeps_checkpoint(
    tmp_path, monkeypatch
):
    archive = RideArchive(tmp_path / "rides.sqlite3", OWNER)
    await archive.async_open()
    try:
        second = {
            **ROW,
            "travel_id": "ride-b",
            "start_time": int(NOW.timestamp()) + 1000,
            "end_time": int(NOW.timestamp()) + 1600,
        }
        month = travel({"times": 2, "list": [ROW, second]}, "202610")
        await archive.async_record_month(SN, month, NOW)
        for index, payload in enumerate(({**ROW, "mileages": 2.5}, second)):
            raw = build_record(Endpoint.TRIP_DETAIL, payload, NOW + timedelta(seconds=1), "202610")
            ride = merge_detail(
                month.rides[index], parse_ride(payload, "202610", source=Endpoint.TRIP_DETAIL)
            )
            await archive.async_record_detail(SN, ride, raw.received_at, raw=raw)
        await damage(archive)
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        original = archive._upsert_ride

        def fail_after_write(*args, **kwargs):
            original(*args, **kwargs)
            raise ArchiveError(ArchiveFailure.STORAGE)

        monkeypatch.setattr(archive, "_upsert_ride", fail_after_write)
        with pytest.raises(ArchiveError):
            await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        status = await archive.async_reconstruction_job(SN, "status", NOW, guard=lambda: True)
        assert status.checked == 0 and status.state == "pending_backup"
        assert (await archive.async_private_detail(SN, "ride-a")).ride.distance_m == 999
        monkeypatch.setattr(archive, "_upsert_ride", original)
        first = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        second_step = await archive.async_reconstruction_job(
            SN, "continue", NOW, guard=lambda: True
        )
        assert first.checked == 1 and second_step.checked == 2
        assert second_step.repaired == 1  # The already-correct second ride remains unchanged.
        assert len(list(tmp_path.glob("*.recovery-*.sqlite3"))) == 1
    finally:
        await archive.async_close()


async def test_projection_failure_keeps_publication_pending_for_retry():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from custom_components.ninebot.background_reconstruction import BackgroundReconstruction
    from custom_components.ninebot.reconstruction_job import ReconstructionJob

    statistics = SimpleNamespace(
        async_reconstruction_committed=AsyncMock(
            side_effect=[ArchiveError(ArchiveFailure.BUSY), None]
        ),
        _notify_change=Mock(),
        record_error=Mock(),
    )
    co = SimpleNamespace(
        statistics=statistics,
        preservation=SimpleNamespace(
            async_refresh_progress=AsyncMock(),
            bootstrap=SimpleNamespace(guard=lambda *args, **kwargs: lambda: True),
        ),
    )
    publisher = BackgroundReconstruction(co)
    job = ReconstructionJob(
        "a" * 32,
        "ride-a",
        1,
        2,
        0,
        NOW.isoformat(),
        NOW.isoformat(),
        state="running",
        checked=1,
        repaired=1,
        backup_hash="b" * 64,
    )
    with pytest.raises(ArchiveError):
        await publisher.publish(SN, job)
    assert SN not in publisher.views
    await publisher.publish(SN, job)
    assert publisher.views[SN] == job
    assert statistics.async_reconstruction_committed.await_count == 2
    statistics._notify_change.assert_called_once()


async def test_quality_index_rebuilt_without_changing_stale_scalar(tmp_path):
    from custom_components.ninebot.detail_health import key, validate

    archive = await seed(tmp_path)
    try:

        def drift():
            with archive._db() as db:
                health = json.loads(
                    db.execute(
                        "SELECT value FROM meta WHERE key=?", (key(vehicle_key(SN), "ride-a"),)
                    ).fetchone()[0]
                )
                health["valid_points"] = 1
                health["geometry_kind"] = "single_point"
                db.execute(
                    "UPDATE meta SET value=? WHERE key=?",
                    (json.dumps(health), key(vehicle_key(SN), "ride-a")),
                )
                db.execute(
                    "UPDATE rides SET observed=?", ((NOW + timedelta(seconds=20)).isoformat(),)
                )

        await archive._run(drift)
        before = await archive.async_private_detail(SN, "ride-a")
        assessment = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        assert assessment.fields == ("quality_index",) and assessment.checked_fields == (
            "quality_index",
        )
        repaired = await archive.async_reconstruct_ride(
            SN, "ride-a", guard=lambda: True, repair=True
        )
        assert repaired.repaired
        after = await archive.async_private_detail(SN, "ride-a")
        assert after.scalar_revision == before.scalar_revision
        assert after.scalar_observed_at == before.scalar_observed_at
        assert (
            after.latest_hash == before.latest_hash and after.geometry_hash == before.geometry_hash
        )
        health = await archive._run(
            lambda: validate(
                archive._db()
                .execute("SELECT value FROM meta WHERE key=?", (key(vehicle_key(SN), "ride-a"),))
                .fetchone()[0]
            )
        )
        assert health["valid_points"] == 2 and health["geometry_kind"] == "sampled_unverified"
    finally:
        await archive.async_close()


async def test_old_checker_checkpoint_not_claimed_as_full_new_quality_scan(tmp_path):
    archive = await seed(tmp_path)
    try:
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)

        def legacy():
            with archive._db() as db:
                row = db.execute(
                    "SELECT value FROM meta WHERE key=?",
                    ("local_reconstruction:" + vehicle_key(SN),),
                ).fetchone()
                data = json.loads(row[0])
                data["contract"] = 1
                db.execute(
                    "UPDATE meta SET value=? WHERE key=?",
                    (json.dumps(data), "local_reconstruction:" + vehicle_key(SN)),
                )

        await archive._run(legacy)
        await archive._run(lambda: archive._check(archive._db()))
        resumed = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert resumed.contract == 3 and resumed.changed and resumed.state == "with_gaps"
        assert resumed.checked == 1  # No fake rewind or duplicate progress.
    finally:
        await archive.async_close()


async def test_exact_backup_restores_bad_bytes_preserves_quarantine_and_receipt(tmp_path):
    archive = await seed(tmp_path)
    try:
        before = await archive.async_private_detail(SN, "ride-a")
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)

        def damage_body():
            with archive._db() as db:
                db.execute("UPDATE detail_payloads SET body=?", (b"damaged-original",))

        await archive._run(damage_body)
        await archive.async_start_history_audit(SN, NOW, guard=lambda: True, restart=True)
        await archive.async_step_history_audit(SN, NOW, guard=lambda: True)
        assert (await archive.async_object_checks(SN)).invalid == 1
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        recovered = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert recovered.repaired == 1 and recovered.blocked == recovered.partially_repaired == 0
        after = await archive.async_private_detail(SN, "ride-a")
        assert (
            after.latest_hash == before.latest_hash and after.geometry_hash == before.geometry_hash
        )
        assert after.latest.received_at == before.latest.received_at
        checks = await archive.async_object_checks(SN)
        assert checks.invalid == 0 and checks.verified >= 1 and checks.quarantined == 1
        evidence = await archive._run(
            lambda: (
                archive._db()
                .execute(
                    "SELECT body,body_hash FROM payload_quarantine WHERE kind='detail'"
                    " AND storage_mode='copied'"
                )
                .fetchone()
            )
        )
        assert (
            evidence[0] == b"damaged-original"
            and hashlib.sha256(evidence[0]).hexdigest() == evidence[1]
        )
    finally:
        await archive.async_close()


@pytest.mark.parametrize("fault", ["owner", "receipt", "bytes"])
async def test_invalid_copy_cannot_repair_even_when_reference_matches(tmp_path, fault):
    archive = await seed(tmp_path)
    try:
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        copy = next(tmp_path.glob("*.recovery-*.sqlite3"))
        with closing(sqlite3.connect(copy)) as db, db:
            if fault == "owner":
                db.execute("UPDATE meta SET value=? WHERE key='owner'", ("f" * 64,))
            elif fault == "receipt":
                db.execute(
                    "UPDATE detail_payloads SET observed=?",
                    ((NOW + timedelta(seconds=30)).isoformat(),),
                )
            else:
                db.execute("UPDATE detail_payloads SET body=?", (b"wrong-copy",))

        def damage_body():
            with archive._db() as db:
                db.execute("UPDATE detail_payloads SET body=?", (b"damaged-original",))

        await archive._run(damage_body)
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        failed = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert failed.repaired == 0 and failed.blocked == failed.corrupt == 1
        assert (
            await archive._run(
                lambda: archive._db().execute("SELECT body FROM detail_payloads").fetchone()[0]
            )
            == b"damaged-original"
        )
    finally:
        await archive.async_close()


async def test_one_role_recovered_is_partial_not_false_complete(tmp_path):
    archive = await seed(tmp_path)
    try:
        summary = (await archive.async_private_detail(SN, "ride-a")).ride
        payload = {**ROW, "mileages": 3, "trail": "120,30,1,1", "is_show_simple_point": True}
        raw = build_record(Endpoint.TRIP_DETAIL, payload, NOW + timedelta(seconds=2), "202610")
        incoming = merge_detail(summary, parse_ride(payload, "202610", source=Endpoint.TRIP_DETAIL))
        await archive.async_record_detail(SN, incoming, raw.received_at, raw=raw)
        before = await archive.async_private_detail(SN, "ride-a")
        assert before.latest_hash != before.geometry_hash
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        source = next(tmp_path.glob("*.recovery-*.sqlite3"))
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("DELETE FROM detail_payloads WHERE hash=?", (before.geometry_hash,))

        def damage_both():
            with archive._db() as db:
                db.execute("UPDATE detail_payloads SET body=?", (b"damaged-original",))

        await archive._run(damage_both)
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        partial = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert partial.repaired == 0 and partial.partially_repaired == partial.blocked == 1
        view = await archive.async_private_detail(SN, "ride-a", allow_partial=True)
        assert view.latest is not None and view.geometry is None
        finished = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert finished.state == "with_gaps"
    finally:
        await archive.async_close()


async def test_restoration_failure_rolls_back_bytes_quarantine_and_checkpoint(
    tmp_path, monkeypatch
):
    from custom_components.ninebot import payload_restore

    archive = await seed(tmp_path)
    try:
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)

        def damage_body():
            with archive._db() as db:
                db.execute("UPDATE detail_payloads SET body=?", (b"damaged-original",))

        await archive._run(damage_body)
        await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
        monkeypatch.setattr(payload_restore, "verify", lambda *args: "payload")
        with pytest.raises(ArchiveError) as error:
            await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert error.value.kind is ArchiveFailure.OBJECT
        status = await archive.async_reconstruction_job(SN, "status", NOW, guard=lambda: True)
        assert status.checked == 0 and status.state == "pending_backup"
        body, quarantined = await archive._run(
            lambda: (
                archive._db().execute("SELECT body FROM detail_payloads").fetchone()[0],
                archive._db().execute("SELECT count(*) FROM payload_quarantine").fetchone()[0],
            )
        )
        assert body == b"damaged-original" and quarantined == 0
    finally:
        await archive.async_close()


async def test_recovery_search_restarts_past_eight_bad_newer_copies(tmp_path):
    import shutil

    archive = await seed(tmp_path)
    await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
    await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
    await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
    original = next(tmp_path.glob("*.recovery-*.sqlite3"))
    good = tmp_path / ("rides.recovery-" + "f" * 32 + ".sqlite3")
    original.rename(good)
    for index in range(9):
        bad = tmp_path / f"rides.recovery-{index:032x}.sqlite3"
        shutil.copyfile(good, bad)
        with closing(sqlite3.connect(bad)) as db, db:
            db.execute("UPDATE detail_payloads SET body=?", (b"wrong-copy",))

    def damage_body():
        with archive._db() as db:
            db.execute("UPDATE detail_payloads SET body=?", (b"damaged-original",))

    await archive._run(damage_body)
    await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
    first = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
    assert first.searching and first.checked == first.blocked == 0
    assert first.source_copy_checks == 8
    await archive.async_close()
    archive = RideArchive(tmp_path / "rides.sqlite3", OWNER)
    await archive.async_open()
    try:
        second = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert not second.searching and second.checked == second.repaired == 1
        assert second.blocked == 0 and 10 <= second.source_copy_checks <= 16
        assert (await archive.async_private_detail(SN, "ride-a")).latest is not None
        # The cursor prevents another visit to the first eight source files.
        done = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert done.state == "complete" and done.source_copy_checks == second.source_copy_checks
    finally:
        await archive.async_close()


def test_legacy_reconstruction_checkpoint_adds_only_known_search_defaults():
    from dataclasses import asdict

    from custom_components.ninebot.reconstruction_job import ReconstructionJob, restored

    values = asdict(
        ReconstructionJob(
            "a" * 32, None, 0, 0, 0, NOW.isoformat(), NOW.isoformat(), state="complete"
        )
    )
    for name in ("searching", "pending_repaired", "source_copy_checks", "partially_repaired"):
        values.pop(name)
    job = restored(json.dumps(values))
    assert not job.searching and not job.pending_repaired and job.source_copy_checks == 0
    values.pop("revision")
    with pytest.raises(ValueError):
        restored(json.dumps(values))


async def startup_fixture(tmp_path):
    import shutil

    archive = await seed(tmp_path)
    await archive.async_start_history_audit(SN, NOW, guard=lambda: True, restart=True)
    for _ in range(4):
        await archive.async_step_history_audit(SN, NOW, guard=lambda: True)
    before = await archive.async_private_detail(SN, "ride-a")
    await archive.async_close()
    path = tmp_path / "rides.sqlite3"
    source = path.with_name("rides.recovery-" + "1" * 32 + ".sqlite3")
    shutil.copyfile(path, source)
    with closing(sqlite3.connect(path)) as db, db:
        assert (
            db.execute(
                "SELECT count(*) FROM payload_checks WHERE kind='detail' AND result='verified'"
            ).fetchone()[0]
            == 1
        )
        db.execute("DELETE FROM detail_payloads")
    return path, source, before


async def test_startup_restores_exact_missing_payload_and_preserves_original_bytes(tmp_path):
    path, source, before = await startup_fixture(tmp_path)
    original = path.read_bytes()
    archive = RideArchive(path, OWNER)
    await archive.async_open()
    try:
        after = await archive.async_private_detail(SN, "ride-a")
        assert after.latest_hash == before.latest_hash
        assert after.geometry_hash == before.geometry_hash
        assert after.latest.received_at == before.latest.received_at
        assert after.ride == before.ride
        assert (await archive.async_object_checks(SN)).verified >= 1
        await archive._run(lambda: archive._check(archive._db()))
        forensic = [p for p in tmp_path.glob("*.recovery-*.sqlite3") if p != source]
        assert len(forensic) == 1 and forensic[0].read_bytes() == original
        with closing(sqlite3.connect(forensic[0])) as db, db:
            assert db.execute("SELECT count(*) FROM detail_payloads").fetchone()[0] == 0
    finally:
        await archive.async_close()
    reopened = RideArchive(path, OWNER)
    await reopened.async_open()
    await reopened.async_close()
    assert len(list(tmp_path.glob("*.recovery-*.sqlite3"))) == 2
    assert not list(tmp_path.glob(".ninebot-*"))


@pytest.mark.parametrize(
    "failure",
    ["receipt", "foreign", "payload", "metadata", "index", "owner", "reference", "verify", "space"],
)
async def test_startup_missing_payload_rejects_unproven_repair_without_changing_original(
    tmp_path, monkeypatch, failure
):
    from types import SimpleNamespace

    from custom_components.ninebot import startup_recovery

    path, source, _ = await startup_fixture(tmp_path)
    if failure in {"foreign", "payload", "metadata"}:
        with closing(sqlite3.connect(source)) as db, db:
            if failure == "foreign":
                db.execute("UPDATE meta SET value=? WHERE key='owner'", ("f" * 64,))
            elif failure == "payload":
                db.execute("UPDATE detail_payloads SET body=?", (b"bad-source",))
            else:
                db.execute("UPDATE detail_payloads SET observed=?", (NOW.isoformat(),))
    elif failure in {"receipt", "index", "owner", "reference"}:
        with closing(sqlite3.connect(path)) as db, db:
            if failure == "receipt":
                db.execute("DELETE FROM payload_checks WHERE kind='detail'")
            elif failure == "index":
                db.execute("UPDATE rides SET data='{}'")
            elif failure == "owner":
                db.execute("UPDATE meta SET value=? WHERE key='owner'", ("f" * 64,))
            else:
                db.execute("DELETE FROM vehicles")  # Unrelated missing parent never admitted.
    elif failure == "verify":
        monkeypatch.setattr(startup_recovery, "verify", lambda *args: "payload")
    else:
        monkeypatch.setattr(
            startup_recovery.shutil, "disk_usage", lambda *args: SimpleNamespace(free=0)
        )
    before = path.read_bytes()
    archive = RideArchive(path, OWNER)
    try:
        with pytest.raises(ArchiveError):
            await archive.async_open()
    finally:
        await archive.async_close()
    assert path.read_bytes() == before
    assert list(tmp_path.glob("*.recovery-*.sqlite3")) == [source]
    assert not list(tmp_path.glob(".ninebot-*"))


async def test_startup_publication_failure_preserves_source_and_forensic_copy(
    tmp_path, monkeypatch
):
    from custom_components.ninebot import startup_recovery

    path, source, _ = await startup_fixture(tmp_path)
    original = path.read_bytes()
    replace_file = startup_recovery.os.replace

    def fail_publication(src, dst):
        if dst == path:
            raise OSError("synthetic atomic publication failure")
        replace_file(src, dst)

    monkeypatch.setattr(startup_recovery.os, "replace", fail_publication)
    archive = RideArchive(path, OWNER)
    try:
        with pytest.raises(ArchiveError):
            await archive.async_open()
    finally:
        await archive.async_close()
    assert path.read_bytes() == original
    preserved = [p for p in tmp_path.glob("*.recovery-*.sqlite3") if p != source]
    assert len(preserved) == 1 and preserved[0].read_bytes() == original
    assert not list(tmp_path.glob(".ninebot-*"))


async def drop_membership(archive):
    def edit():
        with archive._db() as db:
            db.execute("DELETE FROM membership WHERE ride='ride-a'")

    await archive._run(edit)


async def test_missing_month_link_is_proved_backed_up_and_restored_without_cloud(tmp_path):
    archive = await seed(tmp_path)
    try:
        original = await archive.async_private_detail(SN, "ride-a")
        await drop_membership(archive)
        assert not (await archive.async_timeline(SN, NOW - timedelta(days=1), NOW)).records
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        assert result.status == "repairable" and result.fields == ("month_membership",)
        assert result.membership_updates == (("202610", 1),)
        assert "page_membership_identity" in result.checked_fields
        assert not list(tmp_path.glob("*.recovery-*.sqlite3"))
        repaired = await archive.async_reconstruct_ride(
            SN, "ride-a", guard=lambda: True, repair=True
        )
        assert repaired.repaired
        assert len((await archive.async_timeline(SN, NOW - timedelta(days=1), NOW)).records) == 1
        after = await archive.async_private_detail(SN, "ride-a")
        assert (after.latest_hash, after.geometry_hash) == (
            original.latest_hash,
            original.geometry_hash,
        )
        assert after.latest.encoded == original.latest.encoded
        backups = list(tmp_path.glob("*.recovery-*.sqlite3"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0])) as db, db:
            assert db.execute("SELECT count(*) FROM membership").fetchone()[0] == 0
        await archive._run(lambda: archive._check(archive._db()))
        assert (
            await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        ).status == "healthy"
    finally:
        await archive.async_close()


@pytest.mark.parametrize("complete", [False, True])
async def test_restored_old_month_link_preserves_current_partial_or_withdrawn_selection(
    tmp_path, complete
):
    archive = await seed(tmp_path)
    try:
        observed = NOW + timedelta(seconds=2)
        payload = {"month": "202610", "times": 0 if complete else 1, "list": []}
        raw = build_record(Endpoint.TRAVEL, payload, observed, "202610", backend_version="0.1.7")
        await archive.async_record_month(SN, travel(payload, "202610"), observed, "0.1.7", raw=raw)
        # Existing latest=0 withdrawal must never be rewritten.
        existing = await archive.async_reconstruct_ride(
            SN, "ride-a", guard=lambda: True, repair=True
        )
        assert not existing.repaired
        await drop_membership(archive)
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.repaired and result.membership_updates == (("202610", 0),)
        rows = await archive.async_timeline(SN, NOW - timedelta(days=1), NOW)
        assert len(rows.records) == (0 if complete else 1)
    finally:
        await archive.async_close()


@pytest.mark.parametrize(
    "reason",
    [
        "no_witness",
        "start",
        "bytes",
        "future",
        "backend",
        "parent",
        "selection",
        "page_budget",
        "byte_budget",
    ],
)
async def test_missing_month_link_is_not_invented_without_bounded_identity_proof(
    tmp_path, monkeypatch, reason
):
    from custom_components.ninebot import membership_recovery

    archive = await seed(
        tmp_path,
        witness=reason != "no_witness",
        witness_row={**ROW, "start_time": ROW["start_time"] - 1} if reason == "start" else None,
    )
    try:
        await drop_membership(archive)

        def alter():
            with archive._db() as db:
                if reason == "bytes":
                    db.execute("UPDATE history_payloads SET body=?", (b"broken-page",))
                elif reason == "future":
                    db.execute(
                        "UPDATE history_pages SET observed=?",
                        ((NOW + timedelta(seconds=20)).isoformat(),),
                    )
                elif reason == "backend":
                    db.execute("UPDATE history_pages SET backend='9.9.9'")
                elif reason == "parent":
                    # Emulate an archive whose month and its dependent evidence are
                    # gone. A surviving immutable history page cannot invent that parent.
                    db.execute("DELETE FROM membership_witnesses")
                    db.execute("DELETE FROM month_membership_checks")
                    db.execute("DELETE FROM month_sources")
                    db.execute("DELETE FROM months")
                elif reason == "selection":
                    db.execute("UPDATE months SET ids=?", ('{"ids":[null]}',))

        await archive._run(alter)
        if reason == "page_budget":
            monkeypatch.setattr(membership_recovery, "MAX_PAGES", 0)
        if reason == "byte_budget":
            monkeypatch.setattr(membership_recovery, "MAX_BYTES", 1)
        result = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert result.status == "unverifiable" and not result.repaired
        assert not list(tmp_path.glob("*.recovery-*.sqlite3"))
        assert (
            await archive._run(
                lambda: archive._db().execute("SELECT count(*) FROM membership").fetchone()[0]
            )
            == 0
        )
    finally:
        await archive.async_close()


async def test_membership_transaction_rolls_back_if_revision_commit_fails(tmp_path, monkeypatch):
    archive = await seed(tmp_path)
    try:
        await drop_membership(archive)
        original = archive._revision

        def fail(*, bump=False):
            if bump:
                raise ValueError("synthetic revision failure")
            return original()

        monkeypatch.setattr(archive, "_revision", fail)
        with pytest.raises(ArchiveError):
            await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        assert (
            await archive._run(
                lambda: archive._db().execute("SELECT count(*) FROM membership").fetchone()[0]
            )
            == 0
        )
    finally:
        await archive.async_close()


async def test_membership_job_checkpoint_and_old_contracts_survive_restart(tmp_path):
    from custom_components.ninebot.background_reconstruction import public
    from custom_components.ninebot.reconstruction_job import ReconstructionJob

    archive = await seed(tmp_path)
    await drop_membership(archive)
    await archive.async_reconstruction_job(SN, "start", NOW, guard=lambda: True)
    first = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
    assert first.contract == 3 and first.repaired == first.checked == 1
    await archive.async_close()
    archive = RideArchive(archive.path, OWNER)
    await archive.async_open()
    try:
        done = await archive.async_reconstruction_job(SN, "continue", NOW, guard=lambda: True)
        assert done.state == "complete" and done.repaired == 1
        assert public(done)["references_verified"] is False
        for contract, label in [
            (1, "local_scalar_reconstruction_v1"),
            (2, "local_scalar_quality_reconstruction_v2"),
        ]:
            legacy = ReconstructionJob(
                "f" * 32,
                None,
                0,
                0,
                0,
                NOW.isoformat(),
                NOW.isoformat(),
                state="complete",
                contract=contract,
            )
            assert public(legacy)["contract"] == label
    finally:
        await archive.async_close()


async def test_old_completed_reference_gap_still_opens_backs_up_and_repairs(tmp_path):
    from custom_components.ninebot.history_plan import HistoryState
    from custom_components.ninebot.history_progress import project_progress

    archive = await seed(tmp_path)
    plan = await archive.async_history_plan(SN)
    finished = await archive.async_finish_history_baseline(
        SN, plan, NOW + timedelta(seconds=2), guard=lambda: True
    )
    assert finished.state is HistoryState.COMPLETE
    await drop_membership(archive)
    # Structural startup/backup validation deliberately does not resubmit a
    # historical terminal plan through the stricter new-completion gate.
    await archive._run(lambda: archive._check(archive._db()))
    await archive.async_close()
    archive = RideArchive(archive.path, OWNER)
    await archive.async_open()
    try:
        before = await archive.async_history_evidence(SN, guard=lambda: True)
        view = project_progress(
            before, NOW + timedelta(seconds=3), enabled=True, paused=False, authenticated=True
        )
        assert view.state == "verifying" and view.reference_issues == 1
        assert view.detail_percent == 100
        assert before.last_completed == NOW + timedelta(seconds=2)
        repaired = await archive.async_reconstruct_ride(
            SN, "ride-a", guard=lambda: True, repair=True
        )
        assert repaired.repaired
        assert list(tmp_path.glob("*.recovery-*.sqlite3"))
        after = await archive.async_history_evidence(SN, guard=lambda: True)
        assert after.health.reference_issues == 0 and after.last_completed == before.last_completed
        assert (
            project_progress(
                after, NOW + timedelta(seconds=3), enabled=True, paused=False, authenticated=True
            ).state
            == "synced"
        )
    finally:
        await archive.async_close()


@pytest.mark.parametrize(
    "family,key,value,label",
    [
        ("field_provenance", "distance_m", "wrong-unit", "field_provenance.distance_m"),
        ("field_sources", "distance_m", "travel", "field_sources.distance_m"),
        ("field_states", "distance_m", "null", "field_states.distance_m"),
        ("detail_field_states", "distance_m", "missing", "detail_field_states.distance_m"),
        ("precision", "mileages", 0, "precision_floor.mileages"),
    ],
)
async def test_equal_values_do_not_hide_proven_scalar_metadata_conflicts(
    tmp_path, family, key, value, label
):
    archive = await seed(tmp_path)
    try:
        original = await archive.async_private_detail(SN, "ride-a")

        def drift():
            with archive._db() as db:
                data = json.loads(db.execute("SELECT data FROM rides").fetchone()[0])
                values = dict(data[family])
                values[key] = value
                data[family] = sorted(values.items())
                db.execute("UPDATE rides SET data=?", (json.dumps(data),))

        await archive._run(drift)
        checked = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        assert checked.status == "repairable" and label in checked.fields
        assert label in checked.checked_fields
        assert (await archive.async_private_detail(SN, "ride-a")).ride.distance_m == 2500
        repaired = await archive.async_reconstruct_ride(
            SN, "ride-a", guard=lambda: True, repair=True
        )
        assert repaired.repaired
        after = await archive.async_private_detail(SN, "ride-a")
        assert dict(getattr(after.ride, family))[key] == dict(getattr(original.ride, family))[key]
        assert (
            after.latest_hash == original.latest_hash
            and after.geometry_hash == original.geometry_hash
        )
        assert after.latest.encoded == original.latest.encoded
        assert (
            await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        ).status == "healthy"
    finally:
        await archive.async_close()


async def test_scalar_repair_preserves_unproven_presence_provenance_parser_and_extra_precision(
    tmp_path,
):
    archive = await seed(tmp_path)
    try:

        def drift():
            with archive._db() as db:
                data = json.loads(db.execute("SELECT data FROM rides").fetchone()[0])
                data["distance_m"] = 999
                data["server_average_speed_raw"] = 42  # Never supplied by retained detail.
                data["parser_contract"] = "retained-legacy-parser"
                data["issues"].append("unverified-retained-issue")
                for name, value in (
                    ("field_sources", "travel"),
                    ("field_provenance", "retained-list-fact"),
                    ("field_states", "null"),
                    ("detail_field_states", "missing"),
                ):
                    values = dict(data[name])
                    values["server_average_speed_raw"] = value
                    data[name] = sorted(values.items())
                precision = dict(data["precision"])
                precision["ec"] = 3
                data["precision"] = sorted(precision.items())
                db.execute("UPDATE rides SET data=?", (json.dumps(data),))
                return data

        before = await archive._run(drift)
        checked = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        assert checked.fields == ("distance_m",)
        assert "server_average_speed_raw" not in checked.checked_fields
        assert "precision_floor.ec" in checked.checked_fields
        await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True, repair=True)
        after = await archive._run(
            lambda: json.loads(archive._db().execute("SELECT data FROM rides").fetchone()[0])
        )
        assert after["distance_m"] == 2500 and after["server_average_speed_raw"] == 42
        assert after["parser_contract"] == before["parser_contract"]
        assert "unverified-retained-issue" in after["issues"]
        for family in ("field_sources", "field_provenance", "field_states", "detail_field_states"):
            assert (
                dict(after[family])["server_average_speed_raw"]
                == dict(before[family])["server_average_speed_raw"]
            )
        assert dict(after["precision"])["ec"] == 3
    finally:
        await archive.async_close()


async def test_list_presence_state_is_not_rewritten_from_an_older_retained_detail(tmp_path):
    archive = await seed(tmp_path)
    try:

        def mark_list_observation():
            with archive._db() as db:
                data = json.loads(db.execute("SELECT data FROM rides").fetchone()[0])
                data["source"] = "travel"
                states = dict(data["field_states"])
                states["distance_m"] = "missing"
                data["field_states"] = sorted(states.items())
                db.execute("UPDATE rides SET data=?", (json.dumps(data),))

        await archive._run(mark_list_observation)
        checked = await archive.async_reconstruct_ride(SN, "ride-a", guard=lambda: True)
        assert checked.status == "healthy" and not checked.fields
        assert "field_states.distance_m" not in checked.checked_fields
        assert "field_provenance.distance_m" in checked.checked_fields
        assert (
            dict((await archive.async_private_detail(SN, "ride-a")).ride.field_states)["distance_m"]
            == "missing"
        )
    finally:
        await archive.async_close()
