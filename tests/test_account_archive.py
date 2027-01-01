"""Retained archives, private portability and transactional replay; synthetic only."""

import hashlib
import json
import random
import shutil
import sqlite3
import zipfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from archive_schema_fixture import set_legacy_version
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ninebot import account_archive, async_remove_entry, month_payloads
from custom_components.ninebot.account_archive import (
    CONF_RETAIN_ARCHIVE,
    account_path,
    async_prepare_account,
    async_remove_account,
    owner_key,
)
from custom_components.ninebot.adapters import travel
from custom_components.ninebot.archive_transfer import pack, readonly, snapshot, unpack, validate
from custom_components.ninebot.models import VehicleProfile
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.ride_archive import (
    LOCAL_CALENDAR_ORIGIN,
    MIN_FREE_BYTES,
    ArchiveError,
    ArchiveFailure,
    RideArchive,
    vehicle_key,
)
from custom_components.ninebot.travel import merge_detail, parse_ride

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
NOW = datetime(2026, 10, 10, tzinfo=UTC)
UID = "synthetic-business"
SN = "SyntheticSN"


def test_legacy_cleanup_preserves_unmanaged_files_and_refuses_symlinks(tmp_path):
    from custom_components.ninebot import archive_lifecycle

    entry_id = "synthetic-old-entry"
    directory = (
        tmp_path / ".storage/ninebot/archives" / hashlib.sha256(entry_id.encode()).hexdigest()
    )
    directory.mkdir(parents=True)
    database = directory / "rides.sqlite3"
    database.write_bytes(b"legacy")
    unrelated = directory / "owner-notes"
    unrelated.write_bytes(b"private")
    with pytest.raises(ArchiveError):
        archive_lifecycle._remove(tmp_path, entry_id)
    assert database.exists() and unrelated.read_bytes() == b"private"
    elsewhere = tmp_path / "other-account"
    unrelated.rename(elsewhere)
    journal = directory / "rides.sqlite3-wal"
    journal.symlink_to(elsewhere)
    with pytest.raises(ArchiveError):
        archive_lifecycle._remove(tmp_path, entry_id)
    assert database.exists() and journal.is_symlink()
    journal.unlink()
    journal.touch()
    archive_lifecycle._remove(tmp_path, entry_id)
    assert not directory.exists() and elsewhere.read_bytes() == b"private"


@pytest.mark.parametrize("stage", ["limit", "pragma", "corrupt"])
def test_readonly_setup_failure_closes_connection(tmp_path, stage):
    path = tmp_path / "candidate.sqlite3"
    original = sqlite3.connect
    if stage == "corrupt":
        path.write_bytes(b"not a sqlite database")
    else:
        db = original(path)
        db.execute("CREATE TABLE meta (key TEXT)")
        db.close()
    opened = []

    class TrackedConnection(sqlite3.Connection):
        closed = False

        def close(self):
            self.closed = True
            return super().close()

        def setlimit(self, *args):
            if stage == "limit":
                raise ValueError("Synthetic setup failure")
            return super().setlimit(*args)

        def execute(self, sql, *args):
            if stage == "pragma" and sql == "PRAGMA query_only=ON":
                raise sqlite3.DatabaseError("Synthetic setup failure")
            return super().execute(sql, *args)

    def connect(*args, **kwargs):
        db = original(*args, **kwargs, factory=TrackedConnection)
        opened.append(db)
        return db

    try:
        with (
            patch("custom_components.ninebot.archive_transfer.sqlite3.connect", connect),
            pytest.raises((ValueError, sqlite3.DatabaseError)),
        ):
            readonly(path)
        assert len(opened) == 1 and opened[0].closed
    finally:
        for db in opened:
            db.close()


def test_readonly_success_returns_owned_connection(tmp_path):
    path = tmp_path / "candidate.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE meta (key TEXT)")
    db.close()
    reader = readonly(path)
    try:
        assert reader.execute("PRAGMA query_only").fetchone() == (1,)
        assert reader.execute("PRAGMA trusted_schema").fetchone() == (0,)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            reader.execute("INSERT INTO meta VALUES ('blocked')")
    finally:
        reader.close()


def month(identity="ride", sn=SN):
    return travel(
        {
            "times": 1,
            "total_mileages": 1.2,
            "list": [
                {
                    "travel_id": identity,
                    "mileages": 1.2,
                    "duration": 60,
                    "start_time": int(NOW.timestamp()),
                    "end_time": int(NOW.timestamp()) + 60,
                }
            ],
        },
        "202610",
    )


async def populated(path, uid=UID, identity="ride", sn=SN):
    actor = RideArchive(path, owner_key(uid))
    try:
        await actor.async_open()
        await actor.async_record_profiles(
            (VehicleProfile(sn, "Scooter", "Model"),), NOW, complete=True
        )
        await actor.async_record_month(sn, month(identity, sn), NOW)
        return actor
    except BaseException:
        await actor.async_close()
        raise


async def detail(
    actor, *, simple=False, at=NOW + timedelta(seconds=1), identity="ride", trail=None
):
    summary = (await actor.async_month(SN, "202610")).travel.rides[0]
    raw = {
        "travel_id": identity,
        "trail": trail
        or "120,30,1,1;120.001,30.001,2,2" + ("" if simple else ";120.002,30.002,3,3"),
        "is_show_simple_point": simple,
    }
    record = build_record(Endpoint.TRIP_DETAIL, raw, at, "202610", backend_version="0.1.7")
    await actor.async_record_detail(
        SN,
        merge_detail(summary, parse_ride(raw, "202610", source=Endpoint.TRIP_DETAIL)),
        at,
        raw=record,
    )


async def test_default_removal_retains_and_same_account_readdition_reuses(hass, entry, tmp_path):
    path = account_path(hass, UID)
    actor = await populated(path)
    await detail(actor)
    await actor.async_close()
    await async_remove_entry(hass, entry)
    assert path.is_file()
    replacement = MockConfigEntry(domain="ninebot", data={"business_uid": UID}, unique_id=UID)
    assert replacement.entry_id != entry.entry_id
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    restored = RideArchive(path, owner_key(UID))
    try:
        await restored.async_open()
        assert (await restored.async_private_detail(SN, "ride")).ride.total_track_points == 3
    finally:
        await restored.async_close()


async def test_opt_out_deletes_only_own_account(hass, entry):
    first = await populated(account_path(hass, UID))
    other = await populated(account_path(hass, "other"), uid="other")
    assert await first.async_calendar_origin(entry.entry_id) == entry.entry_id
    assert await other.async_calendar_origin("other-entry") == "other-entry"
    await first.async_close()
    await other.async_close()
    hass.config_entries.async_update_entry(entry, options={CONF_RETAIN_ARCHIVE: False})
    await async_remove_entry(hass, entry)
    assert not first.path.parent.exists()
    assert other.path.exists()
    fresh = await populated(first.path)
    try:
        assert await fresh.async_calendar_origin("new-entry") == "new-entry"
    finally:
        await fresh.async_close()


@pytest.mark.parametrize("retain", [True, False])
async def test_schema8_migration_keeps_fresh_rollback_without_reimport(hass, entry, retain):
    canonical = account_path(hass, UID)
    actor = await populated(canonical)
    await actor.async_close()
    # An independently saved archive adds a ride the canonical archive lacks.
    older = canonical.with_name("rides.schema8-" + "a" * 64 + ".sqlite3")
    previous = await populated(older, identity="only-in-older-copy")
    await previous.async_close()
    with closing(sqlite3.connect(older)) as db, db:
        set_legacy_version(db, 8)

    current = RideArchive(canonical, owner_key(UID))
    try:
        await current.async_open()
        at = NOW + timedelta(minutes=1)
        body = {
            "times": 1,
            "list": [{"travel_id": "ride"}],
            "synthetic_padding": random.Random(9).randbytes(40_000).hex(),
        }
        raw = build_record(Endpoint.TRAVEL, body, at, "202610", backend_version="0.1.7")
        await current.async_record_month(SN, travel(body, "202610"), at, "0.1.7", raw=raw)
    finally:
        await current.async_close()
    with closing(sqlite3.connect(canonical)) as db, db:
        set_legacy_version(db, 8)
    digest = hashlib.sha256(canonical.read_bytes()).hexdigest()
    fresh = canonical.with_name(f"rides.schema8-{digest}.sqlite3")

    with patch.object(
        account_archive, "_copy_source", wraps=account_archive._copy_source
    ) as copied:
        await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert [call.args[0] for call in copied.call_args_list] == [older]
    assert not older.exists() and fresh.exists()
    with closing(sqlite3.connect(canonical)) as db, db:
        assert db.execute("SELECT count(*) FROM month_payloads").fetchone() == (0,)
        assert db.execute("SELECT id FROM rides ORDER BY id").fetchall() == [
            ("only-in-older-copy",),
            ("ride",),
        ]

    if not retain:
        hass.config_entries.async_update_entry(entry, options={CONF_RETAIN_ARCHIVE: False})
    await async_remove_entry(hass, entry)
    assert canonical.exists() is retain
    assert fresh.exists() is retain
    if retain:
        before = canonical.read_bytes()
        with patch.object(account_archive, "_copy_source") as copied:
            for _ in range(2):
                await async_prepare_account(hass, UID, 100 * 1024 * 1024)
        copied.assert_not_called()
        assert fresh.exists() and canonical.read_bytes() == before

        # The same copy is a valid recovery source when its primary is absent.
        canonical.unlink()
        await async_prepare_account(hass, UID, 100 * 1024 * 1024)
        assert not fresh.exists()
        with closing(sqlite3.connect(canonical)) as db, db:
            assert db.execute("SELECT id FROM rides").fetchall() == [("ride",)]


@pytest.mark.usefixtures("entry")
async def test_schema8_full_archive_skips_only_the_published_rollback(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    canonical = account_path(hass, UID)
    actor = await populated(canonical)
    await actor.async_close()
    with closing(sqlite3.connect(canonical)) as db, db:
        set_legacy_version(db, 8)
        db.commit()
        db.execute("VACUUM")
    quota = canonical.stat().st_size
    await async_prepare_account(hass, UID, quota)
    [rollback] = list(canonical.parent.glob("rides.schema8-*.sqlite3"))
    before = canonical.read_bytes()
    identity = account_archive.rollback_file_identity(account_archive._identity(rollback))
    with (
        patch.object(account_archive, "_copy_source") as copied,
        patch.object(account_archive, "digest_file", wraps=account_archive.digest_file) as hashed,
        patch.object(account_archive.ir, "async_create_issue") as repair,
    ):
        await async_prepare_account(hass, UID, quota)
    copied.assert_not_called()
    repair.assert_not_called()
    assert hashed.call_count == (0 if identity else 1)
    assert rollback.exists() and canonical.read_bytes() == before

    clone = rollback.with_name("cloned.sqlite3")
    shutil.copy2(rollback, clone)
    clone.replace(rollback)
    with patch.object(account_archive, "digest_file", wraps=account_archive.digest_file) as hashed:
        await async_prepare_account(hass, UID, quota)
    hashed.assert_called_once_with(rollback)
    assert rollback.exists() and canonical.read_bytes() == before

    # A different archive placed at the sealed name can add independent evidence.
    replacement = canonical.with_name("replacement.sqlite3")
    independent = await populated(replacement, identity="replacement-ride")
    await independent.async_close()
    replacement.replace(rollback)
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert not rollback.exists()
    with closing(sqlite3.connect(canonical)) as db, db:
        assert db.execute("SELECT id FROM rides ORDER BY id").fetchall() == [
            ("replacement-ride",),
            ("ride",),
        ]


@pytest.mark.usefixtures("entry")
async def test_failed_schema8_migration_does_not_seal_a_replacement_on_retry(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    canonical = account_path(hass, UID)
    actor = await populated(canonical)
    await actor.async_close()
    with closing(sqlite3.connect(canonical)) as db, db:
        set_legacy_version(db, 8)

    with patch.object(month_payloads, "SCHEMA", (*month_payloads.SCHEMA, "INVALID DDL")):
        with pytest.raises(ArchiveError):
            await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    [rollback] = list(canonical.parent.glob("rides.schema8-*.sqlite3"))
    with closing(sqlite3.connect(canonical)) as db, db:
        assert db.execute("PRAGMA user_version").fetchone() == (8,)

    replacement = canonical.with_name("replacement.sqlite3")
    independent = await populated(replacement, identity="retry-ride")
    await independent.async_close()
    with closing(sqlite3.connect(replacement)) as db, db:
        set_legacy_version(db, 8)
    replacement.replace(rollback)

    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert not rollback.exists()
    with closing(sqlite3.connect(canonical)) as db, db:
        assert db.execute("SELECT id FROM rides ORDER BY id").fetchall() == [
            ("retry-ride",),
            ("ride",),
        ]


@pytest.mark.parametrize(
    ("fault", "failure"),
    [
        ("only-backup-space", ArchiveFailure.CAPACITY),
        ("symlink", ArchiveFailure.STORAGE),
        ("replaced-during-seal", ArchiveFailure.BUSY),
    ],
)
async def test_unsafe_schema8_migration_preserves_the_active_archive(
    hass, tmp_path, monkeypatch, fault, failure
):
    hass.config.config_dir = str(tmp_path)
    path = account_path(hass, UID)
    archive = await populated(path)
    await archive.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        set_legacy_version(db, 8)
    before = path.read_bytes()
    digest = hashlib.sha256(before).hexdigest()
    rollback = path.with_name(f"rides.schema8-{digest}.sqlite3")
    replacement = path.with_name("unrelated.sqlite3")
    replacement.write_bytes(before)

    if fault == "only-backup-space":
        enough_for_backup = shutil.disk_usage(path.parent)._replace(
            free=2 * len(before) + MIN_FREE_BYTES
        )
        monkeypatch.setattr(shutil, "disk_usage", lambda _: enough_for_backup)
    elif fault == "symlink":
        rollback.symlink_to(replacement)
    else:
        digest_file = hashlib.file_digest

        def replace_rollback(stream, algorithm):
            if Path(stream.name).name.startswith(".ninebot-migration-"):
                replacement.replace(rollback)
            return digest_file(stream, algorithm)

        monkeypatch.setattr(hashlib, "file_digest", replace_rollback)

    with pytest.raises(ArchiveError) as caught:
        await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert caught.value.kind is failure
    assert path.read_bytes() == before
    if fault == "only-backup-space":
        assert not rollback.exists()
    else:
        assert rollback.read_bytes() == before


@pytest.mark.parametrize("fault", ["bad-receipt", "sidecar", "unreadable-digest"])
async def test_unproven_schema8_rollback_remains_a_candidate(hass, tmp_path, monkeypatch, fault):
    hass.config.config_dir = str(tmp_path)
    path = account_path(hass, UID)
    archive = await populated(path)
    await archive.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        set_legacy_version(db, 8)
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    [rollback] = list(path.parent.glob("rides.schema8-*.sqlite3"))
    if fault == "bad-receipt":
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE meta SET value='unverified' WHERE key='schema8_rollback'")
    elif fault == "sidecar":
        rollback.with_name(rollback.name + "-journal").touch()
    else:
        copy = path.with_name("relocated.sqlite3")
        shutil.copy2(rollback, copy)
        copy.replace(rollback)

        def unreadable(_):
            raise OSError("synthetic read error")

        monkeypatch.setattr(account_archive, "digest_file", unreadable)

    assert await hass.async_add_executor_job(account_archive._sources, hass, UID) == [rollback]
    assert path.is_file() and rollback.is_file()


async def test_damaged_primary_and_foreign_sources_stay_out_of_automatic_restore(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    path = account_path(hass, UID)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"synthetic unreadable archive")
    damaged = path.with_name("recovery.sqlite3")
    with closing(sqlite3.connect(damaged)) as db, db:
        db.execute("CREATE TABLE unrelated (value TEXT)")

    sources = path.parent.parent.parent / "archives"
    foreign = await populated(sources / ("a" * 64) / "rides.sqlite3", uid="another-account")
    await foreign.async_close()
    unowned = sources / ("b" * 64) / "rides.sqlite3"
    unowned.parent.mkdir()
    with closing(sqlite3.connect(unowned)) as db, db:
        db.execute("CREATE TABLE unrelated (value TEXT)")
    (sources / "unknown").mkdir()
    (path.parent / "retired" / "unknown").mkdir(parents=True)

    assert await hass.async_add_executor_job(account_archive._sources, hass, UID) == [damaged]
    with pytest.raises(ArchiveError):
        await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert path.read_bytes() == b"synthetic unreadable archive"
    assert damaged.exists() and foreign.path.exists() and unowned.exists()


async def test_preparation_respects_running_backup_and_open_writer(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    path = account_path(hass, UID)
    writer = await populated(path)
    try:
        before = path.read_bytes()
        with patch.object(account_archive, "backup_active", return_value=True):
            with pytest.raises(ArchiveError) as backup:
                await async_prepare_account(hass, UID, 100 * 1024 * 1024)
        assert backup.value.kind is ArchiveFailure.BUSY

        account_archive.register_archive(hass, writer)
        with pytest.raises(ArchiveError) as in_use:
            await async_prepare_account(hass, UID, 100 * 1024 * 1024)
        assert in_use.value.kind is ArchiveFailure.BUSY
        assert path.read_bytes() == before
    finally:
        account_archive.unregister_archive(hass, writer)
        await writer.async_close()


async def test_unknown_files_refuse_entire_removal(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    actor = await populated(account_path(hass, UID))
    await actor.async_close()
    actor.path.parent.joinpath("personal.txt").write_text("preserve")
    with pytest.raises(ArchiveError):
        await async_remove_account(hass, UID)
    assert actor.path.is_file()


async def test_legacy_same_owner_merge_and_retire(hass, entry):
    legacy = Path(
        hass.config.path(
            ".storage",
            "ninebot",
            "archives",
            hashlib.sha256(entry.entry_id.encode()).hexdigest(),
            "rides.sqlite3",
        )
    )
    old = await populated(legacy)
    await detail(old)
    await old.async_close()
    current = await populated(account_path(hass, UID), identity="new")
    await current.async_close()
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    restored = RideArchive(current.path, owner_key(UID))
    try:
        await restored.async_open()
        assert len((await restored.async_page(SN)).rides) == 2
        assert await restored.async_private_detail(SN, "ride")
        assert not await hass.async_add_executor_job(legacy.exists)
        assert not (current.path.parent / "retired").exists()
    finally:
        await restored.async_close()
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)


@pytest.mark.parametrize(
    ("older_geometry", "import_full"), [(True, True), (False, True), (False, False)]
)
async def test_merge_preserves_best_geometry_and_latest_receipt(
    tmp_path, older_geometry, import_full
):
    full = await populated(tmp_path / "full" / "rides.sqlite3")
    simple = await populated(tmp_path / "simple" / "rides.sqlite3")
    try:
        await detail(
            full,
            at=NOW + timedelta(seconds=1 if older_geometry else 3),
            trail="120,30,1,1;120.001,30.001,2,2;120.001,30.001,0,0;120.002,30.002,3,3",
        )
        await detail(
            simple,
            simple=True,
            at=NOW + timedelta(seconds=2),
            trail="120,30,1,1;120.002,30.002,3,3",
        )
        original = await full.async_private_detail(SN, "ride")
        source, target = (full, simple) if import_full else (simple, full)
        exported = tmp_path / "export.sqlite3"
        await source.async_export_archive(exported)
        if import_full:
            with patch(
                "custom_components.ninebot.archive_transfer.select_geometry",
                return_value=(False, "retained_previous_geometry_conflict"),
            ):
                await target.async_merge_archive(exported)
            assert (await target.async_private_detail(SN, "ride")).ride.total_track_points == 2

            def old_receipt():
                with target._db() as db:
                    evidence_count = db.execute(
                        "SELECT count(*) FROM archive_evidence WHERE kind='detail'"
                    ).fetchone()[0]
                    assert evidence_count == int(older_geometry)
                    assert bool(
                        db.execute(
                            "SELECT 1 FROM details WHERE latest_hash<>geometry_hash"
                        ).fetchone()
                    ) == (not older_geometry)
                    db.execute("UPDATE meta SET value='1' WHERE key LIKE 'account_import:%'")

            await target._run(old_receipt)
        await target.async_merge_archive(exported)
        saved = await target.async_private_detail(SN, "ride")
        assert saved.ride.total_track_points == 4
        assert saved.geometry.encoded == original.geometry.encoded
        assert saved.latest.received_at == NOW + timedelta(seconds=2 if older_geometry else 3)
        assert await target.async_merge_archive(exported) == {"rides": 0, "details": 0}
        assert (await target.async_private_detail(SN, "ride")).revision == saved.revision
        assert not list(target.path.parent.glob("rides.recovery-*.sqlite3"))
    finally:
        await full.async_close()
        await simple.async_close()


async def test_calendar_origin_is_local_and_independent_of_ride_revisions(tmp_path):
    source = await populated(tmp_path / "source" / "rides.sqlite3")
    target = await populated(tmp_path / "target" / "rides.sqlite3", identity="new")
    try:
        end = NOW + timedelta(hours=1)
        before = await source.async_timeline(SN, NOW, end)
        assert len(before.records) == 1
        assert await source.async_calendar_origin("original") == "original"
        assert await source.async_timeline(SN, NOW, end) == before
        await source.async_prepare_backup()
        try:
            assert await source.async_calendar_origin("replacement") == "original"
        finally:
            source.resume_after_backup()

        exported = tmp_path / "portable.sqlite3"
        await source.async_export_archive(exported)
        with closing(readonly(exported)) as db:
            assert not db.execute(
                "SELECT 1 FROM meta WHERE key=?", (LOCAL_CALENDAR_ORIGIN,)
            ).fetchone()

        target.write_paused = True
        try:
            assert await target.async_calendar_origin("read-only") == "read-only"
        finally:
            target.write_paused = False
        assert await target.async_calendar_origin("destination") == "destination"
        # A full local snapshot can contain another host's entry. Never adopt it.
        assert (await target.async_merge_archive(source.path))["rides"] == 1
        assert await target.async_calendar_origin("replacement") == "destination"
    finally:
        await target.async_close()
        await source.async_close()


async def test_vehicle_subset_roundtrip_does_not_leak_other_vehicle(tmp_path):
    actor = await populated(tmp_path / "source" / "rides.sqlite3")
    try:
        await actor.async_record_profiles(
            (VehicleProfile("Other", "Other", "Model"),), NOW + timedelta(seconds=1), complete=False
        )
        await actor.async_record_month("Other", month("other", "Other"), NOW)
        await actor.async_calendar_origin("source-entry")
        exported = tmp_path / "subset.sqlite3"
        await actor.async_export_archive(exported, (vehicle_key(SN),))
        assert b"source-entry" not in exported.read_bytes()
        db = readonly(exported)
        try:
            validate(actor, db)
            assert db.execute("SELECT count(*) FROM vehicles").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM rides").fetchone() == (1,)
        finally:
            db.close()
        package = tmp_path / "history.zip"
        pack(package, [(owner_key(UID), exported)])
        restored = unpack(package, tmp_path / "unpacked")
        assert len(restored) == 1
        destination = await populated(tmp_path / "target" / "rides.sqlite3", identity="new")
        try:
            assert (await destination.async_merge_archive(restored[0][1]))["rides"] == 1
        finally:
            await destination.async_close()
    finally:
        await actor.async_close()


async def test_foreign_account_rejected_without_modifying_target(tmp_path):
    source = await populated(tmp_path / "source" / "rides.sqlite3", uid="foreign")
    target = await populated(tmp_path / "target" / "rides.sqlite3")
    try:
        exported = tmp_path / "export.sqlite3"
        await source.async_export_archive(exported)
        before = target.path.read_bytes()
        with pytest.raises(ArchiveError):
            await target.async_merge_archive(exported)
        assert target.path.read_bytes() == before
    finally:
        await source.async_close()
        await target.async_close()


async def test_failed_merge_rolls_back_and_keeps_recovery(tmp_path):
    source = await populated(tmp_path / "source" / "rides.sqlite3", identity="new")
    target = await populated(tmp_path / "target" / "rides.sqlite3")
    try:
        exported = tmp_path / "export.sqlite3"
        await source.async_export_archive(exported)
        with patch.object(target, "_upsert_ride", side_effect=ValueError("synthetic fault")):
            with pytest.raises(ArchiveError):
                await target.async_merge_archive(exported)
        assert len((await target.async_page(SN)).rides) == 1
        assert (target.path.parent / "recovery.sqlite3").is_file()
        assert (await target.async_merge_archive(exported))["rides"] == 1
    finally:
        await source.async_close()
        await target.async_close()


async def test_backup_fence_blocks_import(tmp_path):
    actor = await populated(tmp_path / "source" / "rides.sqlite3")
    try:
        exported = tmp_path / "export.sqlite3"
        await actor.async_export_archive(exported)
        await actor.async_prepare_backup()
        with pytest.raises(ArchiveError) as blocked:
            await actor.async_calendar_origin("transient")
        assert blocked.value.kind is ArchiveFailure.BUSY
        with pytest.raises(ArchiveError):
            await actor.async_merge_archive(exported)
    finally:
        await actor.async_close()


async def test_snapshot_preflight_preserves_the_committed_archive(tmp_path, monkeypatch):
    actor = await populated(tmp_path / "source" / "rides.sqlite3")
    await actor.async_close()
    before = actor.path.read_bytes()
    with closing(sqlite3.connect(actor.path)) as db:
        db.execute("BEGIN")
        busy = tmp_path / "busy.sqlite3"
        with pytest.raises(ValueError, match="uncommitted writer"):
            snapshot(db, busy)
        db.rollback()
        with pytest.raises(ValueError, match="Unknown vehicle selection"):
            snapshot(db, tmp_path / "wrong-vehicle.sqlite3", (vehicle_key("absent"),))

        available = shutil.disk_usage(tmp_path)._replace(free=0)
        monkeypatch.setattr(shutil, "disk_usage", lambda _: available)
        full = tmp_path / "full.sqlite3"
        with pytest.raises(ValueError, match="Insufficient snapshot space"):
            snapshot(db, full)
    assert not busy.exists() and not full.exists()
    assert actor.path.read_bytes() == before


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("digest", "Invalid database digest"),
        ("duplicate", "Invalid package members"),
        ("traversal", "Unexpected package members"),
        ("trigger", None),
        ("blob", None),
        ("format", "Unsupported package format"),
        ("account-record", "Invalid account record"),
        ("duplicate-owner", "Invalid account identity"),
        ("evidence-budget", "Invalid evidence budget"),
        ("evidence-record", "Invalid source record"),
        ("member-digest", "Invalid source digest"),
        ("member-name", "Invalid account member"),
        ("member-size", "Invalid database member"),
    ],
)
async def test_malformed_packages_and_executable_schema_rejected(tmp_path, fault, error):
    actor = await populated(tmp_path / "source" / "rides.sqlite3")
    try:
        exported = tmp_path / "export.sqlite3"
        await actor.async_export_archive(exported)
        if fault in {"trigger", "blob"}:
            db = sqlite3.connect(exported)
            if fault == "trigger":
                db.execute(
                    "CREATE TRIGGER malicious AFTER INSERT ON rides BEGIN DELETE FROM rides; END"
                )
            else:
                await detail(actor)
                exported.unlink()
                db.close()
                await actor.async_export_archive(exported)
                db = sqlite3.connect(exported)
                db.execute("UPDATE detail_payloads SET body=x'00'")
            db.commit()
            db.close()
            with pytest.raises((ArchiveError, ValueError)):
                await actor.async_merge_archive(exported)
            return
        package = tmp_path / "history.zip"
        pack(package, [(owner_key(UID), exported)])
        with zipfile.ZipFile(package) as original:
            content = {i.filename: original.read(i) for i in original.infolist()}
        manifest = json.loads(content["manifest.json"])
        record = manifest["accounts"][0]
        if fault == "digest":
            record["sha256"] = "0" * 64
        elif fault == "format":
            manifest["format"] = -1
        elif fault == "account-record":
            manifest["accounts"] = [None]
        elif fault == "duplicate-owner":
            manifest["accounts"].append(record)
        elif fault == "evidence-budget":
            record["evidence"] = [{} for _ in range(17)]
        elif fault == "evidence-record":
            record["evidence"] = [None]
        elif fault == "member-digest":
            record["sha256"] = "unverified"
        elif fault == "member-name":
            record["file"] = "different.sqlite3"
        elif fault == "member-size":
            record["bytes"] += 1
        content["manifest.json"] = json.dumps(manifest).encode()
        broken = tmp_path / "broken.zip"
        with zipfile.ZipFile(broken, "w") as bundle:
            for name, value in content.items():
                bundle.writestr(name, value)
            if fault == "traversal":
                bundle.writestr("../escape", b"bad")
            if fault == "duplicate":
                bundle.writestr("manifest.json", b"{}")
        with pytest.raises(ValueError, match=error):
            unpack(broken, tmp_path / "invalid")
        assert not (tmp_path / "escape").exists()
    finally:
        await actor.async_close()


async def test_multiple_account_package_and_standalone_database(tmp_path):
    from custom_components.ninebot.archive_transfer import unpack_upload

    actors = [
        await populated(tmp_path / name / "rides.sqlite3", uid=name) for name in ("first", "second")
    ]
    try:
        paths = []
        for index, actor in enumerate(actors):
            path = tmp_path / f"{index}.sqlite3"
            await actor.async_export_archive(path)
            paths.append((actor.owner, path))
        package = tmp_path / "accounts.zip"
        pack(package, paths)
        sources = unpack_upload(package, tmp_path / "accounts")
        assert {owner for owner, _ in sources} == {a.owner for a in actors}
        standalone = unpack_upload(paths[0][1], tmp_path / "standalone")
        assert standalone[0][0] == actors[0].owner
        db = readonly(standalone[0][1])
        try:
            validate(actors[0], db)
        finally:
            db.close()
    finally:
        for actor in actors:
            await actor.async_close()


async def test_additional_source_evidence_reexports_with_selected_vehicle(tmp_path):
    actor = await populated(tmp_path / "current" / "rides.sqlite3")
    destination = RideArchive(tmp_path / "destination" / "rides.sqlite3", actor.owner)
    try:
        path = tmp_path / "source.sqlite3"
        await actor.async_export_archive(path)
        package = tmp_path / "evidence.zip"
        pack(package, [(actor.owner, path)], {actor.owner: [path]})
        sources = unpack(package, tmp_path / "unpacked")
        assert len(sources) == 2
        await destination.async_open()
        result = await destination.async_merge_archive(
            sources[0][1], (vehicle_key(SN),), (sources[1][1],)
        )
        assert result["rides"] == 1
        assert not (destination.path.parent / "imports").exists()
    finally:
        await actor.async_close()
        await destination.async_close()


async def test_restore_verified_discovery_without_restarting_month_scan(tmp_path):
    from custom_components.ninebot.history_plan import HistoryPlan, HistoryState

    actor = await populated(tmp_path / "source" / "rides.sqlite3")
    destination = RideArchive(tmp_path / "target" / "rides.sqlite3", actor.owner)
    try:
        plan = HistoryPlan.create("a" * 32, vehicle_key(SN), "202610", "202610", NOW.isoformat())
        await actor.async_set_history_plan(SN, plan, None, guard=lambda: True)
        raw = build_record(
            Endpoint.TRAVEL,
            {"times": 1, "list": [{"travel_id": "ride"}]},
            NOW + timedelta(seconds=1),
            "202610",
            backend_version="0.1.7",
            endpoint_version="0.1.7+native.history.v1",
        )
        receipt = await actor.async_accept_history_page(SN, plan, raw, guard=lambda: True)
        assert receipt.root.discovery_complete
        exported = tmp_path / "source.sqlite3"
        await actor.async_export_archive(exported)
        await destination.async_open()
        await destination.async_merge_archive(exported)
        restored = await destination.async_history_plan(SN)
        assert restored.discovery_complete and restored.verified_months == 1
        assert restored.state is HistoryState.PRESERVE
        assert await destination.async_history_page(
            SN, plan.plan_id, "202610", 1, guard=lambda: True
        )
    finally:
        await actor.async_close()
        await destination.async_close()


async def test_deferred_deletion_cannot_erase_readded_account(hass, entry):
    from custom_components.ninebot.backup import async_post_backup, async_pre_backup

    actor = await populated(account_path(hass, UID))
    await actor.async_close()
    hass.config_entries.async_update_entry(entry, options={CONF_RETAIN_ARCHIVE: False})
    await async_pre_backup(hass)
    await async_remove_entry(hass, entry)
    replacement = MockConfigEntry(
        domain="ninebot", unique_id="replacement", data={"business_uid": UID}
    )
    replacement.add_to_hass(hass)
    await async_post_backup(hass)
    assert actor.path.is_file()


async def test_cleanup_consolidates_b105_layout_and_schema6_only_ride(hass, entry):
    """A ride present only in an older snapshot must survive automatic cleanup."""
    canonical = account_path(hass, UID)
    current = await populated(canonical, identity="current")
    await current.async_close()
    paths = [
        canonical.parent / "imports" / ("a" * 64 + ".sqlite3"),
        canonical.parent / "retired" / ("b" * 64) / "rides.sqlite3",
        canonical.parent / "recovery.sqlite3",
        canonical.with_name("rides.schema6-" + "c" * 64 + ".sqlite3"),
    ]
    for index, path in enumerate(paths):
        actor = await populated(path, identity=f"source-{index}")
        await actor.async_close()
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DROP TABLE archive_evidence")
            set_legacy_version(db, 6)
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    actor = RideArchive(canonical, owner_key(UID))
    try:
        await actor.async_open()
        assert len((await actor.async_page(SN)).rides) == 5
        assert list(canonical.parent.rglob("*.sqlite3")) == [canonical]
    finally:
        await actor.async_close()


async def test_cleanup_failure_keeps_source_and_healthy_account(hass, entry):
    current = await populated(account_path(hass, UID))
    await current.async_close()
    corrupt = current.path.parent / "imports" / ("a" * 64 + ".sqlite3")
    corrupt.parent.mkdir()
    corrupt.write_bytes(b"not sqlite")
    personal = current.path.parent / "personal.sqlite3"
    personal.write_bytes(b"not managed")
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert corrupt.read_bytes() == b"not sqlite"
    assert personal.read_bytes() == b"not managed"
    actor = RideArchive(current.path, owner_key(UID))
    try:
        await actor.async_open()
        assert len((await actor.async_page(SN)).rides) == 1
    finally:
        await actor.async_close()


async def test_cleanup_retry_after_commit_does_not_duplicate(hass, entry):
    source = account_path(hass, UID).parent / "retired" / ("a" * 64) / "rides.sqlite3"
    old = await populated(source)
    await detail(old)
    await old.async_close()
    with patch("custom_components.ninebot.account_archive._discard", side_effect=OSError):
        await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert source.exists()
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert not source.exists()
    actor = RideArchive(account_path(hass, UID), owner_key(UID))
    try:
        await actor.async_open()
        assert len((await actor.async_page(SN)).rides) == 1
        assert (await actor.async_private_detail(SN, "ride")).ride.total_track_points == 3
    finally:
        await actor.async_close()


async def test_old_package_evidence_is_merged_into_single_database(tmp_path):
    first = await populated(tmp_path / "first" / "rides.sqlite3", identity="first")
    second = await populated(tmp_path / "second" / "rides.sqlite3", identity="evidence-only")
    target = RideArchive(tmp_path / "target" / "rides.sqlite3", owner_key(UID))
    try:
        await target.async_open()
        await first.async_export_archive(tmp_path / "first.sqlite3")
        await second.async_export_archive(tmp_path / "second.sqlite3")
        result = await target.async_merge_archive(
            tmp_path / "first.sqlite3", None, (tmp_path / "second.sqlite3",)
        )
        assert result["rides"] == 2
        assert {r.ride_id for r in (await target.async_page(SN)).rides} == {
            "first",
            "evidence-only",
        }
        assert list(target.path.parent.glob("*.sqlite3")) == [target.path]
    finally:
        await first.async_close()
        await second.async_close()
        await target.async_close()


async def test_superseded_detail_originals_survive_without_source_databases(tmp_path):
    target = await populated(tmp_path / "target" / "rides.sqlite3")
    source = await populated(tmp_path / "source" / "rides.sqlite3")
    try:
        await detail(target, at=NOW + timedelta(seconds=1))
        await detail(source, simple=True, at=NOW + timedelta(seconds=2))
        first = tmp_path / "first.sqlite3"
        await source.async_export_archive(first)
        await target.async_merge_archive(first)
        await detail(source, at=NOW + timedelta(seconds=3))
        second = tmp_path / "second.sqlite3"
        await source.async_export_archive(second)
        await target.async_merge_archive(second)
        with closing(sqlite3.connect(target.path)) as db, db:
            assert (
                db.execute("SELECT count(*) FROM archive_evidence WHERE kind='detail'").fetchone()[
                    0
                ]
                == 1
            )
        exported = tmp_path / "exported.sqlite3"
        await target.async_export_archive(exported)
        db = readonly(exported)
        try:
            validate(target, db)
            assert db.execute("SELECT count(*) FROM archive_evidence").fetchone()[0] == 1
        finally:
            db.close()
    finally:
        await target.async_close()
        await source.async_close()


async def test_running_reconstruction_keeps_its_rollback_point(hass, entry):
    path = account_path(hass, UID)
    actor = await populated(path)
    await detail(actor)
    job = await actor.async_reconstruction_job(
        SN, "start", NOW + timedelta(seconds=2), guard=lambda: True
    )
    await actor._run(lambda: actor._reconstruction_backup(vehicle_key(SN), job))
    recovery = path.with_name(f"rides.recovery-{job.job_id}.sqlite3")
    before = recovery.read_bytes()
    await actor.async_close()
    await async_prepare_account(hass, UID, 100 * 1024 * 1024)
    assert recovery.read_bytes() == before


@pytest.mark.parametrize("archive_failure", [False, True])
async def test_removed_entry_clears_credentials_and_entry_stores_but_retains_archive(
    hass, entry, app_client, archive_failure
):
    from homeassistant.helpers.storage import Store

    from custom_components.ninebot import manager_for

    assert await hass.config_entries.async_setup(entry.entry_id)
    runtime = entry.runtime_data
    directory = manager_for(hass).path(entry.data["session_key"])

    def credentials():
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "tokens.json").write_text(json.dumps({"business_uid": UID}))

    await hass.async_add_executor_job(credentials)
    runtime.models.configure(SN, {"voltage": 72})
    await runtime.models.async_save()
    cursor = Store(hass, 1, f"ninebot.{entry.entry_id}.rides_v1", private=True)
    await cursor.async_save({"synthetic": True})
    if archive_failure:
        hass.config_entries.async_update_entry(entry, options={CONF_RETAIN_ARCHIVE: False})
        with patch(
            "custom_components.ninebot.async_remove_account", side_effect=OSError("synthetic")
        ):
            await async_remove_entry(hass, entry)
    else:
        await async_remove_entry(hass, entry)
    assert not await hass.async_add_executor_job(directory.exists)
    assert await runtime.models._store.async_load() is None
    assert await cursor.async_load() is None
    assert await hass.async_add_executor_job(account_path(hass, UID).exists)


async def test_cancel_legacy_copy_drains_before_temporary_cleanup(hass, entry, tmp_path):
    import asyncio
    import tempfile
    import threading
    from unittest.mock import patch

    from custom_components.ninebot.account_archive import _copy_source

    legacy = Path(
        hass.config.path(
            ".storage",
            "ninebot",
            "archives",
            hashlib.sha256(entry.entry_id.encode()).hexdigest(),
            "rides.sqlite3",
        )
    )
    actor = await populated(legacy)
    await actor.async_close()
    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    directories = []
    mkdtemp = tempfile.mkdtemp

    def create(**kwargs):
        directory = Path(mkdtemp(dir=tmp_path, **kwargs))
        directories.append(directory)
        return str(directory)

    def copy(source, destination):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(5)
        assert destination.parent.exists()
        _copy_source(source, destination)

    with (
        patch("custom_components.ninebot.archive_resources.tempfile.mkdtemp", create),
        patch("custom_components.ninebot.account_archive._copy_source", copy),
    ):
        task = asyncio.create_task(async_prepare_account(hass, UID, 100 * 1024 * 1024))
        try:
            await asyncio.wait_for(started.wait(), 5)
            task.cancel()
            await asyncio.sleep(0)
            assert directories[0].exists() and not task.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert await hass.async_add_executor_job(legacy.exists)  # Keep unmerged sources.
    assert not directories[0].exists()


@pytest.mark.parametrize("failed_store", ["statistics", "identity", "models", "events"])
async def test_one_entry_store_removal_failure_does_not_skip_other_cleanup(
    hass, entry, app_client, failed_store
):
    from unittest.mock import AsyncMock

    from homeassistant.helpers import issue_registry as ir

    from custom_components.ninebot import manager_for
    from custom_components.ninebot.event_store import RideEventPipeline
    from custom_components.ninebot.identity import IdentityStore
    from custom_components.ninebot.statistics_store import TravelStatisticsStore

    assert await hass.config_entries.async_setup(entry.entry_id)
    operations = {name: AsyncMock() for name in ("statistics", "identity", "models", "events")}
    operations[failed_store].side_effect = OSError("synthetic")
    manager = manager_for(hass)
    with (
        patch.object(TravelStatisticsStore, "async_remove", operations["statistics"]),
        patch.object(IdentityStore, "async_remove", operations["identity"]),
        patch.object(entry.runtime_data.models, "async_remove", operations["models"]),
        patch.object(RideEventPipeline, "async_remove_store", operations["events"]),
        patch.object(manager, "async_remove", new_callable=AsyncMock) as credentials,
    ):
        await async_remove_entry(hass, entry)
    for operation in operations.values():
        operation.assert_awaited_once()
    credentials.assert_awaited_once()
    assert ir.async_get(hass).async_get_issue("ninebot", f"entry_cleanup_{entry.entry_id}")
