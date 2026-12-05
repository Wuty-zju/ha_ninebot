"""Current-month raw provenance on real isolated SQLite, no network or HA writes."""

import hashlib
import json
import sqlite3
import zlib
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from archive_schema_fixture import set_legacy_version

from custom_components.ninebot import (
    archive_evidence,
    archive_membership,
    archive_transfer,
    month_payloads,
    month_source,
)
from custom_components.ninebot.adapters import travel
from custom_components.ninebot.detail_codec import CorruptPayload, packed, unpacked
from custom_components.ninebot.native_history import CONTRACT, MOTOR_MONTH_CONTRACT
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.ride_archive import (
    SCHEMA_VERSION,
    V8_SCHEMA_HEADROOM_PAGES,
    ArchiveError,
    ArchiveFailure,
    RideArchive,
    utc_string,
    vehicle_key,
)

NOW = datetime(2026, 10, 16, tzinfo=UTC)
SN = "synthetic-month-source"
OWNER = hashlib.sha256(b"synthetic-month-source-account").hexdigest()


def source(*, received=NOW, backend="0.1.7", **extra):
    return build_record(
        Endpoint.TRAVEL,
        {
            "month": "202610",
            "times": 1,
            "total_mileages": 1,
            "ec": 2,
            "list": [
                {
                    "travel_id": "ride-a",
                    "mileages": 1,
                    "duration": 60,
                    "ec": 2,
                    "start_time": int(NOW.timestamp()) - 120,
                    "end_time": int(NOW.timestamp()) - 60,
                }
            ],
            **extra,
        },
        received,
        "202610",
        backend_version=backend,
    )


def logical_digest(path):
    # SQLite backup preserves rows/BLOBs, not source header change counters.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        return hashlib.sha256("\n".join(db.iterdump()).encode()).hexdigest()


async def save(store, raw, *, sn=SN, **kwargs):
    return await store.async_record_month(
        sn,
        travel(raw.payload(), "202610"),
        raw.received_at,
        raw.backend_version,
        raw=raw,
        guard=lambda: True,
        ordered=True,
        **kwargs,
    )


async def inspect(store, sn=SN):
    return await store.async_month_source_check(sn, "202610", guard=lambda: True)


@pytest.fixture
async def store(tmp_path):
    archive = RideArchive(tmp_path / "rides.sqlite3", OWNER)
    await archive.async_open()
    try:
        yield archive
    finally:
        await archive.async_close()


async def test_source_retains_unknown_redacts_secrets_restarts_and_backs_up(store, tmp_path):
    raw = source(password="never-retain", unknown={"future": 42})
    await save(store, raw)
    result = await inspect(store)
    assert result.status == "match" and result.projection_verified
    assert result.raw_payload_integrity_verified and not result.conflicting_fields
    assert result.revision > 0
    with closing(sqlite3.connect(store.path)) as db:
        _, month, digest, body, _, backend, endpoint, _ = month_source.original_row(
            db, vehicle_key(SN), "202610"
        )
        restored = unpacked(body, digest, NOW, month, backend, endpoint, source=Endpoint.TRAVEL)
        assert restored.payload()["unknown"] == {"future": 42}
        assert restored.payload()["password"] == "[redacted]"
        assert db.execute("SELECT count(*) FROM month_sources").fetchone()[0] == 1
    assert (await inspect(store, "foreign-car")).status == "missing"
    backup = tmp_path / "backup.sqlite3"
    await store.async_backup(backup)
    await store.async_close()
    reopened = RideArchive(backup, OWNER)
    try:
        await reopened.async_open()
        assert await inspect(reopened) == result
    finally:
        await reopened.async_close()


async def test_latest_snapshot_replaces_in_place_and_old_or_missing_raw_never_renews_it(store):
    first = source()
    await save(store, first)
    later = source(received=NOW + timedelta(minutes=1), ec=3)
    await save(store, later)
    assert (await inspect(store)).status == "match"
    assert not await save(store, first)  # stale response must not replace current source.
    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT count(*) FROM month_sources").fetchone()[0] == 1
        original = db.execute("SELECT digest,payload_key,observed FROM month_sources").fetchone()
    await store.async_record_month(
        SN, travel(later.payload(), "202610"), NOW + timedelta(minutes=2), "0.1.7"
    )
    assert (await inspect(store)).status == "stale"
    with closing(sqlite3.connect(store.path)) as db:
        assert (
            db.execute("SELECT digest,payload_key,observed FROM month_sources").fetchone()
            == original
        )


@pytest.mark.parametrize(
    "field", ["summary", "ids", "body", "backend", "precision", "month", "missing-summary"]
)
async def test_source_checks_distinguish_projection_conflict_corruption_and_unknown_version(
    store, field
):
    await save(store, source(backend="0.1.8" if field == "backend" else "0.1.7"))
    with closing(sqlite3.connect(store.path)) as db, db:
        if field in {"summary", "precision", "month", "missing-summary"}:
            data = json.loads(db.execute("SELECT data FROM months").fetchone()[0])
            if field == "summary":
                data["summary"]["energy_wh"] = 99
            elif field == "precision":
                data["precision"] = [["total_mileages", 7]]
            elif field == "month":
                data["month"] = data["summary"]["month"] = "202609"
            else:
                del data["summary"]
            db.execute("UPDATE months SET data=?", (json.dumps(data),))
        elif field == "ids":
            db.execute('UPDATE months SET ids=\'{"ids":["other"]}\'')
        elif field == "body":
            db.execute("UPDATE month_payloads SET body=?", (b"bad-source-original",))
    result = await inspect(store)
    assert not result.projection_verified
    conflicts = {
        "summary": ("summary.energy_wh",),
        "ids": ("ids",),
        "precision": ("precision",),
        "month": ("summary.month", "month"),
    }
    if field in conflicts:
        assert result.status == "conflict" and result.raw_payload_integrity_verified
        assert result.conflicting_fields == conflicts[field]
    elif field == "missing-summary":
        assert result.status == "unverifiable" and result.raw_payload_integrity_verified
    else:
        assert result.status == ("corrupt" if field == "body" else "unsupported")
    assert "ride-a" not in str(result) and "bad-source-original" not in str(result)


@pytest.mark.parametrize("field", ["endpoint", "query_month", "received_at", "backend_version"])
async def test_invalid_source_binding_rolls_back_parent_and_source(store, field):
    raw = source()
    await save(store, raw)
    bad = replace(
        raw,
        **{
            field: {
                "endpoint": Endpoint.STATUS,
                "query_month": "202609",
                "received_at": NOW + timedelta(seconds=1),
                "backend_version": "0.1.8",
            }[field]
        },
    )
    before = await inspect(store)
    with pytest.raises(ArchiveError) as error:
        await store.async_record_month(
            SN,
            travel(raw.payload(), "202610"),
            NOW,
            "0.1.7",
            raw=bad,
            ordered=True,
            guard=lambda: True,
        )
    assert error.value.kind is ArchiveFailure.SCHEMA
    assert await inspect(store) == before


async def test_source_and_projection_rollback_together_on_late_failure_and_lost_owner(
    store, monkeypatch
):
    await save(store, source())
    before = await inspect(store)
    newer = source(received=NOW + timedelta(seconds=1), ec=99)
    with pytest.raises(ArchiveError) as denied:
        await store.async_record_month(
            SN,
            travel(newer.payload(), "202610"),
            newer.received_at,
            "0.1.7",
            raw=newer,
            ordered=True,
            guard=lambda: False,
        )
    assert denied.value.kind is ArchiveFailure.OWNER
    assert await inspect(store) == before

    def fail(*args):
        raise sqlite3.OperationalError("synthetic late failure")

    monkeypatch.setattr(store, "_upsert_ride", fail)
    with pytest.raises(ArchiveError):
        await save(store, newer)
    assert await inspect(store) == before
    assert (await store.async_month(SN, "202610")).travel.summary.energy_wh == 2


async def test_source_capacity_failure_preserves_previous_parent_and_body(store):
    await save(store, source())
    with closing(sqlite3.connect(store.path)) as db:
        current_size = (
            db.execute("PRAGMA page_count").fetchone()[0]
            * db.execute("PRAGMA page_size").fetchone()[0]
        )
    assert await store.async_set_capacity(current_size + 4096, guard=lambda: True)
    before = await inspect(store)
    large = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(6000))
    with pytest.raises(ArchiveError) as error:
        await save(store, source(received=NOW + timedelta(seconds=1), unknown=large))
    assert error.value.kind is ArchiveFailure.CAPACITY
    assert await inspect(store) == before
    assert (await store.async_month(SN, "202610")).travel.summary.energy_wh == 2


async def test_identical_month_bytes_keep_each_clock_and_filter_unused_payloads(
    store, tmp_path, monkeypatch
):
    other = "synthetic-second-vehicle"
    vehicle = vehicle_key(SN)
    times = [NOW + timedelta(minutes=10 * n) for n in range(5)]
    for n, when in enumerate(times):
        await save(store, source(received=when, times=1 + n % 2))
    await save(store, source(), sn=other)
    await save(store, source(received=times[1], times=2, vehicle_marker="other only"), sn=other)

    with closing(sqlite3.connect(store.path)) as db:
        key = db.execute(
            "SELECT payload_key FROM month_sources WHERE vehicle=?", (vehicle,)
        ).fetchone()[0]
        assert db.execute("SELECT count(*) FROM month_payloads").fetchone()[0] == 2
        assert db.execute(
            "SELECT observed,payload_key,length(body) FROM archive_evidence WHERE vehicle=?"
            " ORDER BY observed",
            (vehicle,),
        ).fetchall() == [(utc_string(times[n]), key, 0) for n in (0, 2)]
        assert db.execute(
            "SELECT payload_key FROM archive_evidence WHERE vehicle=?", (vehicle_key(other),)
        ).fetchone() == (key,)

    selected = tmp_path / "selected.sqlite3"
    await store.async_export_archive(selected, (vehicle,))
    with closing(sqlite3.connect(selected)) as db:
        assert db.execute("SELECT id FROM month_payloads").fetchall() == [(key,)]
        assert db.execute("SELECT vehicle FROM vehicles").fetchall() == [(vehicle,)]
        assert db.execute("SELECT vehicle FROM archive_evidence").fetchall() == [(vehicle,)] * 2

    target = RideArchive(tmp_path / "imported.sqlite3", OWNER)
    try:
        await target.async_open()
        before = logical_digest(target.path)
        validate = archive_transfer.validate

        def interrupted(actor, db):
            validate(actor, db)
            if db.in_transaction and db.execute("PRAGMA query_only").fetchone() == (0,):
                raise sqlite3.OperationalError("synthetic interrupted commit")

        with monkeypatch.context() as patch:
            patch.setattr(archive_transfer, "validate", interrupted)
            with pytest.raises(ArchiveError) as error:
                await target.async_merge_archive(selected)
        assert error.value.kind is ArchiveFailure.STORAGE
        assert logical_digest(target.path) == before

        await target.async_merge_archive(selected)
        assert (await inspect(target)).received_at == utc_string(times[4])
        assert (await inspect(target, other)).status == "missing"
        with closing(sqlite3.connect(target.path)) as db:
            assert db.execute("SELECT id FROM month_payloads").fetchall() == [(key,)]
            assert db.execute(
                "SELECT observed FROM archive_evidence ORDER BY observed"
            ).fetchall() == [(utc_string(times[n]),) for n in (0, 2)]
        after = logical_digest(target.path)
        assert await target.async_merge_archive(selected) == {"rides": 0, "details": 0}
        assert logical_digest(target.path) == after

        with closing(sqlite3.connect(selected)) as db, db:
            db.execute("UPDATE month_payloads SET body=?", (b"synthetic corrupt bytes",))
        with pytest.raises(ArchiveError) as error:
            await target.async_merge_archive(selected)
        assert error.value.kind is ArchiveFailure.SCHEMA  # The exact list lost its valid source.
        assert logical_digest(target.path) == after
    finally:
        await target.async_close()


@pytest.mark.parametrize(
    ("damage", "failure"),
    [
        ("UPDATE archive_evidence SET receipt_scope='unbound'", ArchiveFailure.SCHEMA),
        (f"INSERT INTO month_payloads VALUES ('{'0' * 64}', X'')", ArchiveFailure.SCHEMA),
        ("UPDATE month_sources SET payload_key=NULL", ArchiveFailure.OBJECT),
        ("UPDATE month_sources SET parser=2", ArchiveFailure.SCHEMA),
        ("UPDATE month_membership_checks SET basis='unverified'", ArchiveFailure.SCHEMA),
        (
            "UPDATE membership_witnesses SET seen='2026-10-16T00:00:00+00:00'",
            ArchiveFailure.SCHEMA,
        ),
    ],
)
async def test_damaged_month_originals_are_rejected_before_merge(store, tmp_path, damage, failure):
    await save(store, source())
    await save(store, source(received=NOW + timedelta(minutes=1), times=2))
    package = tmp_path / "damaged.sqlite3"
    await store.async_export_archive(package)
    with closing(sqlite3.connect(package)) as db, db:
        db.execute(damage)
    before = logical_digest(store.path)
    with pytest.raises(ArchiveError) as caught:
        await store.async_merge_archive(package)
    assert caught.value.kind is failure
    assert logical_digest(store.path) == before
    assert list(tmp_path.glob("rides.recovery-*.sqlite3")) == []


async def test_shared_corrupt_month_bytes_roll_back_a_second_vehicle_write(store):
    raw = source()
    await save(store, raw)
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("UPDATE month_payloads SET body=?", (b"corrupt shared original",))
    before = logical_digest(store.path)
    other = "synthetic-second-vehicle"
    with pytest.raises(ArchiveError) as caught:
        await save(store, raw, sn=other)
    assert caught.value.kind is ArchiveFailure.OBJECT
    assert logical_digest(store.path) == before
    assert (await inspect(store)).status == "corrupt"
    assert (await inspect(store, other)).status == "missing"


async def test_import_reuses_inline_month_receipt_without_renewing_its_time(store, tmp_path):
    await save(store, source())
    await save(store, source(received=NOW + timedelta(minutes=1), times=2))
    package = tmp_path / "pooled.sqlite3"
    await store.async_export_archive(package)
    await store.async_close()
    with closing(sqlite3.connect(store.path)) as db, db:
        set_legacy_version(db, 8)
        original = db.execute(
            "SELECT digest,body,observed,backend,endpoint FROM archive_evidence"
        ).fetchone()
    migrated = RideArchive(store.path, OWNER)
    try:
        await migrated.async_open()
        assert await migrated.async_merge_archive(package) == {"rides": 0, "details": 0}
        with closing(sqlite3.connect(store.path)) as db:
            assert db.execute(
                "SELECT e.digest,p.body,e.observed,e.backend,e.endpoint FROM archive_evidence e"
                " JOIN month_payloads p ON p.id=e.payload_key"
            ).fetchall() == [original]
            assert db.execute("SELECT count(*) FROM archive_evidence").fetchone() == (1,)
        assert (await inspect(migrated)).received_at == utc_string(NOW + timedelta(minutes=1))
    finally:
        await migrated.async_close()


@pytest.mark.parametrize(
    "fault", ["valid", "missing", "provider", "clock", "count", "repeated", "early", "budget"]
)
async def test_retained_page_originals_require_an_exact_month_chain(store, monkeypatch, fault):
    await save(store, source())
    month = "202610"
    vehicle = vehicle_key(SN)
    plan = "a" * 32
    last = NOW + timedelta(minutes=1)
    proof = archive_membership.ExactList(
        utc_string(last),
        utc_string(NOW),
        "verified_pages",
        frozenset({"ride-a", "ride-b"}),
        plan,
        2,
    )
    first_ids = ("ride-a", "ride-b") if fault == "early" else ("ride-a",)
    last_ids = ("ride-a",) if fault == "repeated" else ("ride-b",)
    with closing(sqlite3.connect(store.path)) as db, db:
        for page, ids in enumerate((first_ids, last_ids), start=1):
            if page == 2 and fault == "missing":
                break
            observed = NOW if page == 1 or fault == "clock" else last
            raw = build_record(
                Endpoint.TRAVEL,
                {
                    "times": 3 if fault == "count" else 2,
                    "list": [{"travel_id": ride_id} for ride_id in ids],
                },
                observed,
                month,
                backend_version="0.1.7",
                endpoint_version=MOTOR_MONTH_CONTRACT
                if page == 2 and fault == "provider"
                else CONTRACT,
            )
            digest, body, _ = packed(raw, source=Endpoint.TRAVEL)
            db.execute(
                "INSERT INTO archive_evidence VALUES (?,'page',?,?,?,?,?,?,?,NULL,NULL)",
                (
                    vehicle,
                    f"{plan}:{month}:{page}",
                    digest,
                    body,
                    utc_string(observed),
                    month,
                    raw.backend_version,
                    raw.endpoint_version,
                ),
            )
        if fault == "budget":
            monkeypatch.setattr(archive_membership, "MAX_RESPONSE_BYTES", 1)
        assert archive_membership.matches_source(db, vehicle, month, proof) is (fault == "valid")


async def test_ambiguous_preserved_month_slot_never_replaces_existing_bytes(store):
    await save(store, source())
    with closing(sqlite3.connect(store.path)) as db, db:
        vehicle, month, digest, body, observed, backend, endpoint, _ = month_source.original_row(
            db, vehicle_key(SN), "202610"
        )
        alternative = zlib.compress(zlib.decompress(body), level=0)
        for original in (body, alternative):
            archive_evidence.put_month(
                db, (vehicle, "month", month, digest, original, observed, month, backend, endpoint)
            )
        # Synthetic storage damage makes the variant slot contradict its original receipt.
        db.execute(
            "UPDATE archive_evidence SET observed=? WHERE receipt_scope IS NOT NULL",
            (utc_string(NOW + timedelta(minutes=1)),),
        )
        before = db.execute("SELECT * FROM archive_evidence ORDER BY scope").fetchall()
        with pytest.raises(CorruptPayload, match="Conflicting preserved month receipt"):
            archive_evidence.put_month(
                db,
                (vehicle, "month", month, digest, alternative, observed, month, backend, endpoint),
            )
        assert db.execute("SELECT * FROM archive_evidence ORDER BY scope").fetchall() == before


async def test_schema8_open_keeps_originals_inline_then_export_compacts(
    store, tmp_path, monkeypatch
):
    await save(store, source())
    await save(store, source(received=NOW + timedelta(minutes=1), times=2))
    await save(store, source(received=NOW + timedelta(minutes=2)))
    path = store.path
    await store.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        set_legacy_version(db, 8)
        prior = db.execute("SELECT * FROM archive_evidence").fetchone()
        assert prior is not None and prior[4]
    legacy_digest = logical_digest(path)

    failed = RideArchive(path, OWNER)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(month_payloads, "SCHEMA", (*month_payloads.SCHEMA, "INVALID DDL"))
            with pytest.raises(ArchiveError):
                await failed.async_open()
        assert logical_digest(path) == legacy_digest
    finally:
        await failed.async_close()

    migrated = RideArchive(path, OWNER)
    try:
        await migrated.async_open()
        assert (await inspect(migrated)).status == "match"
        [recovery] = list(path.parent.glob("rides.schema8-*.sqlite3"))
        assert logical_digest(recovery) == legacy_digest
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT count(*) FROM month_payloads").fetchone()[0] == 0
            assert db.execute("SELECT * FROM archive_evidence").fetchone() == (*prior, None, None)

        exported = tmp_path / "compacted.sqlite3"
        await migrated.async_export_archive(exported)
        with closing(sqlite3.connect(exported)) as db:
            key, body = db.execute("SELECT id,body FROM month_payloads").fetchone()
            assert body == prior[4]
            assert db.execute("SELECT body,payload_key FROM archive_evidence").fetchone() == (
                b"",
                key,
            )
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("SELECT * FROM archive_evidence").fetchone() == (*prior, None, None)
    finally:
        await migrated.async_close()


@pytest.mark.parametrize("reduced_pages", [0, 4])
async def test_schema8_capacity_upgrade_keeps_read_export_and_rollback(
    store, tmp_path, reduced_pages
):
    await save(store, source())
    path = store.path
    await store.async_close()
    with closing(sqlite3.connect(path)) as db:
        with db:
            set_legacy_version(db, 8)
            observations = (
                utc_string(NOW - timedelta(seconds=seconds)) for seconds in range(1, 641)
            )
            db.executemany(
                "INSERT INTO archive_evidence SELECT vehicle,'month',?,digest,body,?,"
                " month,backend,endpoint FROM month_sources",
                ((f"membership:202610:{when}", when) for when in observations),
            )
        db.execute("VACUUM")
        assert db.execute("PRAGMA freelist_count").fetchone() == (0,)
        original_pages = db.execute("PRAGMA page_count").fetchone()[0]
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
    legacy_digest = logical_digest(path)
    quota = (original_pages - reduced_pages) * page_size
    migrated = RideArchive(path, OWNER, max_bytes=quota)
    try:
        await migrated.async_open()
        assert migrated.max_bytes == quota and migrated.write_paused
        assert (await inspect(migrated)).status == "match"
        [rollback] = list(path.parent.glob("rides.schema8-*.sqlite3"))
        assert logical_digest(rollback) == legacy_digest
        with closing(sqlite3.connect(path)) as db:
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            assert original_pages < pages <= original_pages + V8_SCHEMA_HEADROOM_PAGES
            assert db.execute("SELECT count(*) FROM month_payloads").fetchone() == (0,)
        with pytest.raises(ArchiveError) as blocked:
            await save(migrated, source(received=NOW + timedelta(minutes=1), ec=3))
        assert blocked.value.kind is ArchiveFailure.CAPACITY

        exported = tmp_path / "full-capacity-export.sqlite3"
        await migrated.async_export_archive(exported)
        with closing(sqlite3.connect(exported)) as db:
            assert db.execute("SELECT count(*) FROM month_payloads").fetchone() == (1,)
            assert db.execute(
                "SELECT count(*) FROM archive_evidence WHERE payload_key IS NOT NULL"
            ).fetchone() == (640,)
        assert await migrated.async_set_capacity((pages + 16) * page_size, guard=lambda: True)
        assert await save(migrated, source(received=NOW + timedelta(minutes=1), ec=3))
    finally:
        await migrated.async_close()


async def test_month_evidence_preserves_distinct_bytes_for_same_canonical_digest(store):
    await save(store, source())
    with closing(sqlite3.connect(store.path)) as db, db:
        vehicle, month, digest, original, when, backend, endpoint, _ = month_source.original_row(
            db, vehicle_key(SN), "202610"
        )
        alternative = zlib.compress(zlib.decompress(original), level=0)
        assert original != alternative
        for body in (original, alternative, original, alternative):
            archive_evidence.put_month(
                db, (vehicle, "month", month, digest, body, when, month, backend, endpoint)
            )
        archive_evidence.check(db, deep=True)
        assert db.execute("SELECT count(*) FROM archive_evidence").fetchone()[0] == 2
        assert db.execute(
            "SELECT coalesce(receipt_scope,scope) FROM archive_evidence"
        ).fetchall() == [(month,), (month,)]
        assert {row[0] for row in db.execute("SELECT body FROM month_payloads")} == {
            original,
            alternative,
        }
    await save(store, source(received=NOW + timedelta(minutes=1), times=2))
    with closing(sqlite3.connect(store.path)) as db, db:
        # Exercise the variant lookup when every ordinary slot refers elsewhere.
        db.execute("DELETE FROM archive_evidence WHERE receipt_scope IS NULL")
        exact = archive_membership.current(db, vehicle, month)
        assert exact is not None and archive_membership.matches_source(db, vehicle, month, exact)


async def test_schema5_migration_keeps_original_backup_and_missing_source_explicit(store):
    await save(store, source())
    path = store.path
    await store.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE month_sources")
        db.execute("DROP TABLE IF EXISTS archive_evidence")
        set_legacy_version(db, 5)
    original = path.read_bytes()
    original_logical = logical_digest(path)
    migrated = RideArchive(path, OWNER)
    try:
        await migrated.async_open()
        assert (await inspect(migrated)).status == "missing"
        assert (await migrated.async_month(SN, "202610")).travel.summary.energy_wh == 2
        copies = list(path.parent.glob("rides.schema5-*.sqlite3"))
        assert len(copies) == 1 and logical_digest(copies[0]) == original_logical
        assert hashlib.sha256(original).hexdigest() in copies[0].name
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    finally:
        await migrated.async_close()


async def test_schema6_failed_ddl_keeps_schema5_and_recovery_copy(store, monkeypatch):
    await save(store, source())
    path = store.path
    await store.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE month_sources")
        db.execute("DROP TABLE IF EXISTS archive_evidence")
        set_legacy_version(db, 5)
    original = path.read_bytes()
    original_logical = logical_digest(path)
    monkeypatch.setattr(month_source, "SCHEMA", (*month_source.SCHEMA, "INVALID DDL"))
    migrated = RideArchive(path, OWNER)
    try:
        with pytest.raises(ArchiveError):
            await migrated.async_open()
        assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(original).digest()
        assert logical_digest(next(path.parent.glob("rides.schema5-*.sqlite3"))) == original_logical
    finally:
        await migrated.async_close()


async def seed_detail(store):
    from custom_components.ninebot.travel import merge_detail, parse_ride

    raw = source()
    await save(store, raw)
    summary = (await store.async_month(SN, "202610")).travel.rides[0]
    body = {**raw.payload()["list"][0], "trail": "120,30,1,1;120.001,30.001,2,2"}
    detail = build_record(
        Endpoint.TRIP_DETAIL, body, NOW + timedelta(seconds=1), "202610", backend_version="0.1.7"
    )
    await store.async_record_detail(
        SN,
        merge_detail(summary, parse_ride(body, "202610", source=Endpoint.TRIP_DETAIL)),
        detail.received_at,
        raw=detail,
    )
    return await store.async_private_detail(SN, "ride-a")


async def test_schema5_missing_detail_recovers_before_schema6_migration(store):
    import shutil

    before = await seed_detail(store)
    await store.async_start_history_audit(SN, NOW + timedelta(seconds=2), guard=lambda: True)
    assert (
        await store.async_step_history_audit(SN, NOW + timedelta(seconds=2), guard=lambda: True)
    ).payloads_verified
    path = store.path
    await store.async_close()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DROP TABLE month_sources")
        db.execute("DROP TABLE IF EXISTS archive_evidence")
        set_legacy_version(db, 5)
    copy = path.with_name("rides.recovery-" + "1" * 32 + ".sqlite3")
    shutil.copyfile(path, copy)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("DELETE FROM detail_payloads")
    original = path.read_bytes()
    migrated = RideArchive(path, OWNER)
    try:
        await migrated.async_open()
        after = await migrated.async_private_detail(SN, "ride-a")
        assert after.latest_hash == before.latest_hash and after.latest is not None
        assert (await inspect(migrated)).status == "missing"
        assert list(path.parent.glob("rides.schema5-*.sqlite3"))
        assert any(p.read_bytes() == original for p in path.parent.glob("*.recovery-*.sqlite3"))
    finally:
        await migrated.async_close()


async def test_schema5_in_progress_reconstruction_keeps_old_recovery_point_after_upgrade(store):
    from dataclasses import asdict

    from custom_components.ninebot.ride_archive import vehicle_key

    await seed_detail(store)
    started = await store.async_reconstruction_job(
        SN, "start", NOW + timedelta(seconds=2), guard=lambda: True
    )
    await store._run(lambda: store._reconstruction_backup(vehicle_key(SN), started))
    path = store.path
    copy = path.with_name(f"rides.recovery-{started.job_id}.sqlite3")
    await store.async_close()
    for target in (path, copy):
        with closing(sqlite3.connect(target)) as db, db:
            db.execute("DROP TABLE month_sources")
            db.execute("DROP TABLE IF EXISTS archive_evidence")
            set_legacy_version(db, 5)
    checksum = hashlib.sha256(copy.read_bytes()).hexdigest()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "UPDATE meta SET value=? WHERE key=?",
            (
                json.dumps(asdict(replace(started, backup_hash=checksum))),
                "local_reconstruction:" + vehicle_key(SN),
            ),
        )
    migrated = RideArchive(path, OWNER)
    try:
        await migrated.async_open()
        result = await migrated.async_reconstruction_job(
            SN, "continue", NOW + timedelta(seconds=3), guard=lambda: True
        )
        assert result.checked == 1 and result.state != "blocked_recovery"
        result = await migrated.async_reconstruction_job(
            SN, "continue", NOW + timedelta(seconds=4), guard=lambda: True
        )
        assert result.state == "complete" and result.checked == 1
        assert result.backup_hash == checksum
        assert hashlib.sha256(copy.read_bytes()).hexdigest() == checksum
    finally:
        await migrated.async_close()
