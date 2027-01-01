"""Private, versioned archive snapshots and transactional same-owner merging.

Only reviewed scalar tables are replayed into a live actor. Uploaded SQL/schema,
remote job checkpoints and authentication material are never executed/adopted.
"""

import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import stat
import time
import zipfile
from collections.abc import Iterable
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import archive_membership
from .archive_codec import decoded, encoded, merged_ride, restored_ride, stamp
from .detail_codec import scoped_ride, unpacked
from .raw import Endpoint
from .travel import select_geometry

if TYPE_CHECKING:
    from .ride_archive import RideArchive

FORMAT = 1
MAX_PACKAGE = 100 * 1024 * 1024
MAX_EXPANDED = 512 * 1024 * 1024
MAX_ACCOUNTS = 16


def digest_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def readonly(path: Path) -> sqlite3.Connection:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_EXPANDED:
        raise ValueError("Invalid archive file")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)
    try:
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * 1024 * 1024)
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        deadline = time.monotonic() + 120
        db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1"
        ).fetchone():
            raise ValueError("Executable archive schema is not accepted")
    except BaseException:
        db.close()
        raise
    return db


def snapshot(
    db: sqlite3.Connection,
    target: Path,
    vehicles: tuple[str, ...] | None = None,
    *,
    portable: bool = False,
) -> None:
    """Keep host-local metadata in recovery images but omit it from portable exports."""
    from . import month_payloads
    from .ride_archive import LOCAL_CALENDAR_ORIGIN

    if db.in_transaction:
        raise ValueError("Cannot snapshot an uncommitted writer")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    size = (
        db.execute("PRAGMA page_size").fetchone()[0] * db.execute("PRAGMA page_count").fetchone()[0]
    )
    if shutil.disk_usage(target.parent).free < size * 2 + 32 * 1024 * 1024:
        raise ValueError("Insufficient snapshot space")
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    out = sqlite3.connect(target)
    try:
        db.backup(out)
        if vehicles is not None:
            known = {row[0] for row in out.execute("SELECT vehicle FROM vehicles")}
            if not vehicles or not set(vehicles) <= known:
                raise ValueError("Unknown vehicle selection")
            remove = known - set(vehicles)
            tables = [
                row[0] for row in out.execute("SELECT name FROM sqlite_master WHERE type='table'")
            ]
            # Table identifiers come only from the reviewed schema, not package names.
            for table in tables:
                if "vehicle" in {row[1] for row in out.execute(f'PRAGMA table_info("{table}")')}:
                    out.executemany(
                        f'DELETE FROM "{table}" WHERE vehicle=?', ((v,) for v in remove)
                    )
            out.execute(
                "DELETE FROM history_payloads WHERE digest NOT IN "
                "(SELECT digest FROM history_pages)"
            )
            # Account-wide and other-vehicle job strings must not escape a subset export.
            allowed = set(vehicles)
            for key, _ in out.execute("SELECT key,value FROM meta").fetchall():
                if key in {"owner", "revision", "profiles_observed"}:
                    continue
                if not any(v in key for v in allowed):
                    out.execute("DELETE FROM meta WHERE key=?", (key,))
            out.commit()
        if portable or vehicles is not None:
            with out:
                out.execute("DELETE FROM meta WHERE key=?", (LOCAL_CALENDAR_ORIGIN,))
                if month_payloads.supported(out):
                    if portable:
                        month_payloads.compact_inline(out)
                    month_payloads.prune(out)
        out.execute("VACUUM")
    finally:
        out.close()
    with target.open("rb") as stream:
        os.fsync(stream.fileno())


def validate(actor: "RideArchive", db: sqlite3.Connection) -> None:
    """Deep validation: bounds, strict codecs, foreign keys and raw digest/scope."""
    from . import month_payloads
    from .ride_archive import SCHEMA_VERSION, ArchiveError, ArchiveFailure

    version = db.execute("PRAGMA user_version").fetchone()[0]
    if not 7 <= version <= SCHEMA_VERSION:
        raise ArchiveError(ArchiveFailure.SCHEMA)
    actor._check(db, version=version, verify_membership_sources=True)
    for vehicle, identity, digest, body, observed, month, backend, endpoint in db.execute(
        "SELECT * FROM detail_payloads"
    ):
        row = db.execute(
            "SELECT data FROM rides WHERE vehicle=? AND id=?", (vehicle, identity)
        ).fetchone()
        raw = unpacked(body, digest, stamp(observed), month, backend, endpoint)
        scoped_ride(db, vehicle, raw, restored_ride(decoded(row[0])))
    for month, digest, inline, observed, backend, endpoint, key in db.execute(
        "SELECT month,digest,body,observed,backend,endpoint,"
        f"{month_payloads.column(db)} FROM month_sources"
    ):
        unpacked(
            month_payloads.resolve(db, inline, key),
            digest,
            stamp(observed),
            month,
            backend,
            endpoint,
            source=Endpoint.TRAVEL,
        )
    from .archive_evidence import check as check_evidence

    check_evidence(db, deep=True)
    # Historical page bodies may be content-addressed in the shared payload table.
    for month, digest, body, observed, backend, endpoint in db.execute(
        "SELECT p.month,p.digest,CASE WHEN length(p.body)>0 THEN p.body ELSE "
        "coalesce(h.body,(SELECT old.body FROM history_pages old WHERE old.digest=p.digest "
        "AND length(old.body)>0 LIMIT 1)) END,p.observed,p.backend,p.endpoint "
        "FROM history_pages p LEFT JOIN history_payloads h ON h.digest=p.digest"
    ):
        unpacked(body, digest, stamp(observed), month, backend, endpoint, source=Endpoint.TRAVEL)


def _insert(db: sqlite3.Connection, table: str, row: tuple[Any, ...]) -> None:
    db.execute(f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' for _ in row)})", row)


def adopt_discovery(db: sqlite3.Connection, source: sqlite3.Connection, vehicle: str) -> None:
    """Restore committed page coverage only when no local baseline exists."""
    from .history_plan import HistoryState, plan_data, restored

    if db.execute("SELECT 1 FROM history_roots WHERE vehicle=?", (vehicle,)).fetchone():
        return
    row = source.execute("SELECT data FROM history_roots WHERE vehicle=?", (vehicle,)).fetchone()
    if row is None:
        return

    def resumed(value: str) -> str:
        plan = restored(decoded(value))
        if plan.state in {HistoryState.QUERYING, HistoryState.WAITING}:
            plan = replace(
                plan,
                state=HistoryState.DISCOVER if plan.next_month else HistoryState.PRESERVE,
                retry_at=None,
                reason=None,
                attempts=0,
            )
        return encoded(plan_data(plan))

    db.execute("INSERT INTO history_roots VALUES (?,?)", (vehicle, resumed(row[0])))
    for key, value in source.execute(
        "SELECT key,value FROM meta WHERE key LIKE ?", (f"history_run:{vehicle}:%",)
    ):
        current = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        if current is not None and current != (resumed(value),):
            raise ValueError("Conflicting local discovery evidence")
        db.execute("INSERT OR IGNORE INTO meta VALUES (?,?)", (key, resumed(value)))
    for table in ("history_pages", "history_months", "history_ids"):
        for row in source.execute(f"SELECT * FROM {table} WHERE vehicle=?", (vehicle,)):
            _insert(db, table, row)
    for digest, body in source.execute(
        "SELECT digest,body FROM history_payloads WHERE digest IN "
        "(SELECT digest FROM history_pages WHERE vehicle=?)",
        (vehicle,),
    ):
        db.execute("INSERT OR IGNORE INTO history_payloads VALUES (?,?)", (digest, body))


def merge(
    actor: "RideArchive",
    source: Path,
    vehicles: tuple[str, ...] | None = None,
    evidence_sources: tuple[Path, ...] = (),
) -> dict[str, int]:
    """One transaction for all sources; successful imports leave one account DB."""
    from . import month_payloads
    from .archive_evidence import absorb, prune_duplicates
    from .payload_inventory import advance

    if len(evidence_sources) > 16:
        raise ValueError("Too many account sources")
    db = actor._db(write=True)
    with ExitStack() as stack:
        sources = []
        for path in (source, *evidence_sources):
            if path.resolve() == actor.path.resolve():
                raise ValueError("Cannot import the live database")
            incoming = readonly(path)
            stack.callback(incoming.close)
            incoming.execute("BEGIN")
            validate(actor, incoming)
            sources.append(incoming)
        selected = {
            r[0] for incoming in sources for r in incoming.execute("SELECT vehicle FROM vehicles")
        }
        if vehicles is not None:
            if not vehicles or not set(vehicles) <= selected:
                raise ValueError("Unknown import selection")
            selected = set(vehicles)
        # v2 also merges old package evidence instead of merely retaining copies.
        receipt = (
            "account_import:"
            + hashlib.sha256(
                (
                    "v2:"
                    + ":".join(digest_file(p) for p in (source, *evidence_sources))
                    + ":"
                    + ",".join(sorted(selected))
                ).encode()
            ).hexdigest()
        )
        previous = db.execute("SELECT value FROM meta WHERE key=?", (receipt,)).fetchone()
        # Early imports could keep endpoints on the map and leave the detailed
        # original in evidence or in the separate latest-response slot.
        if previous and (
            previous[0] == "2"
            or not any(
                db.execute(
                    "SELECT 1 FROM archive_evidence WHERE vehicle=? AND kind='detail' "
                    "UNION ALL SELECT 1 FROM details WHERE vehicle=? "
                    "AND latest_hash<>geometry_hash LIMIT 1",
                    (vehicle, vehicle),
                ).fetchone()
                for vehicle in selected
            )
        ):
            return {"rides": 0, "details": 0}
        before = {
            t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("rides", "details")
        }
        # An interrupted or failed merge keeps its own recovery image. A complete
        # checked commit removes it; SQLite FULL synchronous journaling stays on.
        recovery = actor.path.with_name(f"rides.recovery-{secrets.token_hex(16)}.sqlite3")
        snapshot(db, recovery)
        try:
            with db:
                for incoming in sources:
                    _merge_rows(actor, incoming, selected)
                    absorb(db, incoming, selected)
                prune_duplicates(db)
                month_payloads.prune(db)
                for vehicle in selected:
                    db.execute("DELETE FROM payload_checks WHERE vehicle=?", (vehicle,))
                    advance(db, vehicle)
                db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (receipt, "2"))
                actor._revision(bump=True)
                validate(actor, db)
        except BaseException:
            retained = actor.path.parent / "recovery.sqlite3"
            if not retained.exists():
                os.replace(recovery, retained)
            else:
                recovery.unlink(missing_ok=True)
            raise
        recovery.unlink()
        return {
            t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] - before[t] for t in before
        }


def _merge_rows(actor: "RideArchive", incoming: sqlite3.Connection, selected: set[str]) -> None:
    from .archive_evidence import put_month
    from .month_source import original_row, put_original

    db = actor._db(write=True)
    for row in incoming.execute("SELECT * FROM vehicles"):
        if row[0] not in selected:
            continue
        old = db.execute("SELECT observed FROM vehicles WHERE vehicle=?", (row[0],)).fetchone()
        if old is None:
            _insert(db, "vehicles", (row[0], row[1], row[2], 0))
        elif old[0] < row[2]:
            db.execute(
                "UPDATE vehicles SET profile=?,observed=? WHERE vehicle=?",
                (row[1], row[2], row[0]),
            )
    for row in incoming.execute("SELECT * FROM rides"):
        vehicle, ride_id = row[:2]
        if vehicle not in selected:
            continue
        old = actor._ride(vehicle, ride_id)
        candidate = restored_ride(decoded(row[2]))
        if old:
            prior, observed = old[:2]
            if prior.detail_id and candidate.detail_id and prior.detail_id != candidate.detail_id:
                raise ValueError("Conflicting ride identity")
            if prior.query_month != candidate.query_month and not any(
                connection.execute(
                    "SELECT count(*) FROM membership WHERE vehicle=? AND ride=? AND month IN (?,?)",
                    (vehicle, ride_id, prior.query_month, candidate.query_month),
                ).fetchone()[0]
                == 2
                for connection in (db, incoming)
            ):
                raise ValueError("No shared membership evidence for the two ride months")
            if observed >= row[3]:
                actor._upsert_ride(vehicle, merged_ride(candidate, prior), observed, ordered=True)
                continue
        actor._upsert_ride(vehicle, candidate, row[3])
    for row in incoming.execute("SELECT * FROM months"):
        vehicle, month = row[0], row[1]
        if vehicle not in selected:
            continue
        old = db.execute(
            "SELECT observed,revision,data,ids FROM months WHERE vehicle=? AND month=?", row[:2]
        ).fetchone()
        prior_exact = archive_membership.current(db, vehicle, month)
        if old is not None and prior_exact is None:
            proof = archive_membership.existing(
                db, vehicle, month, old[0], decoded(old[2])["summary"], actor._ids(old[3])
            )
            if proof is not None:
                prior_exact = archive_membership.apply(db, vehicle, month, proof, None)
        if old is None or old[0] < row[3]:
            if prior_exact is not None:
                archive_membership.preserve_source(db, vehicle, month, prior_exact)
            replacement = (*row[:4], max(row[4], old[1] if old else 0) + 1, *row[5:])
            _insert(db, "months", replacement)
            db.execute("UPDATE membership SET latest=0 WHERE vehicle=? AND month=?", row[:2])
            ids = actor._ids(row[6])
            for ride_id in ids:
                db.execute(
                    "INSERT INTO membership VALUES (?,?,?,1) "
                    "ON CONFLICT(vehicle,month,ride) "
                    "DO UPDATE SET latest=1",
                    (*row[:2], ride_id),
                )
            prior_raw = original_row(db, vehicle, month)
            if prior_raw is not None:
                _, _, digest, body, received, backend, endpoint, _ = prior_raw
                put_month(
                    db, (vehicle, "month", month, digest, body, received, month, backend, endpoint)
                )
            raw = original_row(incoming, vehicle, month)
            if raw:
                put_original(db, raw)
            else:
                db.execute("DELETE FROM month_sources WHERE vehicle=? AND month=?", row[:2])
    for row in incoming.execute("SELECT vehicle,month,ride,0 FROM membership"):
        if row[0] in selected:
            db.execute("INSERT OR IGNORE INTO membership VALUES (?,?,?,?)", row)
    legacy_membership = incoming.execute("PRAGMA user_version").fetchone()[0] == 7
    for vehicle in selected:
        archive_membership.merge_vehicle(db, incoming, vehicle, legacy=legacy_membership)
    for row in incoming.execute("SELECT * FROM details"):
        vehicle, ride_id, latest_hash, geometry_hash, observed, revision, selection = row
        if vehicle not in selected:
            continue
        old = actor._private_detail(vehicle, ride_id, 2000)
        summary = actor._ride(vehicle, ride_id)
        assert summary is not None
        payloads = {
            r[2]: r
            for r in incoming.execute(
                "SELECT * FROM detail_payloads WHERE vehicle=? AND ride=?",
                (vehicle, ride_id),
            )
        }
        chosen = scoped_ride(
            db,
            vehicle,
            unpacked(
                payloads[geometry_hash][3],
                geometry_hash,
                stamp(payloads[geometry_hash][4]),
                payloads[geometry_hash][5],
                payloads[geometry_hash][6],
                payloads[geometry_hash][7],
            ),
            summary[0],
            max_points=2000,
        )
        if old:
            assert old.latest is not None and old.geometry is not None
            previous = db.execute(
                "SELECT latest_hash,geometry_hash FROM details WHERE vehicle=? AND ride=?",
                (vehicle, ride_id),
            ).fetchone()
            adopt, reason = select_geometry(old.ride, chosen)
            if not adopt:
                geometry_hash = previous[1]
                selection = reason
            if old.latest.received_at >= stamp(observed):
                latest_hash, observed = (
                    previous[0],
                    old.latest.received_at.isoformat(timespec="microseconds"),
                )
                # archive timestamps use the same UTC ISO representation.
                from .ride_archive import utc_string

                observed = utc_string(old.latest.received_at)
        for digest in {latest_hash, geometry_hash}:
            if digest in payloads:
                db.execute(
                    "INSERT OR IGNORE INTO detail_payloads VALUES (?,?,?,?,?,?,?,?)",
                    payloads[digest],
                )
        _insert(
            db,
            "details",
            (
                vehicle,
                ride_id,
                latest_hash,
                geometry_hash,
                observed,
                max(revision, old.revision if old else 0) + 1,
                selection,
            ),
        )
        db.execute(
            "INSERT OR IGNORE INTO archive_evidence SELECT vehicle,'detail',ride,hash,body,"
            "observed,month,backend,endpoint,NULL,NULL FROM detail_payloads"
            " WHERE vehicle=? AND ride=?"
            " AND hash NOT IN (?,?)",
            (vehicle, ride_id, latest_hash, geometry_hash),
        )
        db.execute(
            "DELETE FROM detail_payloads WHERE vehicle=? AND ride=? AND hash NOT IN (?,?)",
            (vehicle, ride_id, latest_hash, geometry_hash),
        )
        from .detail_health import put as put_health

        saved = actor._private_detail(vehicle, ride_id, 1)
        assert saved is not None and saved.latest_quality is not None
        assert saved.selected_quality is not None
        put_health(
            db,
            vehicle,
            ride_id,
            latest_hash,
            geometry_hash,
            saved.latest_quality,
            saved.selected_quality,
        )

    for vehicle in selected:
        adopt_discovery(db, incoming, vehicle)


def pack(
    target: Path,
    snapshots: Iterable[tuple[str, Path]],
    evidence: dict[str, list[Path]] | None = None,
    export_metadata: dict[str, str] | None = None,
) -> None:
    records = []
    expanded = 0
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        os.chmod(target, 0o600)
        for owner, path in snapshots:
            name = f"accounts/{owner}.sqlite3"
            record: dict[str, Any] = {
                "owner": owner,
                "file": name,
                "sha256": digest_file(path),
                "bytes": path.stat().st_size,
                "schema": None,
                "vehicles": [],
                "evidence": [],
            }
            db = readonly(path)
            try:
                record["schema"] = db.execute("PRAGMA user_version").fetchone()[0]
                record["counts"] = {
                    t: db.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                    for t in ("rides", "details")
                }
                record["range"] = dict(
                    zip(
                        ("started_at", "ended_at"),
                        db.execute(
                            "SELECT min(started),max(coalesce(ended,started)) FROM rides"
                        ).fetchone(),
                        strict=True,
                    )
                )
                record["vehicles"] = [
                    r[0] for r in db.execute("SELECT vehicle FROM vehicles ORDER BY vehicle")
                ]
            finally:
                db.close()
            bundle.write(path, name)
            expanded += path.stat().st_size
            seen_sources: set[str] = set()
            for original in (evidence or {}).get(owner, []):
                digest = digest_file(original)
                if digest in seen_sources:
                    continue
                seen_sources.add(digest)
                if len(seen_sources) > 16:
                    raise ValueError("Recovery source budget exceeded")
                member = f"evidence/{owner}/{digest}.sqlite3"
                record["evidence"].append(
                    {"file": member, "sha256": digest, "bytes": original.stat().st_size}
                )
                bundle.write(original, member)
                expanded += original.stat().st_size
            records.append(record)
        if not 1 <= len(records) <= MAX_ACCOUNTS or expanded > MAX_EXPANDED:
            raise ValueError("Package exceeds account or expanded byte budget")
        bundle.writestr(
            "manifest.json",
            json.dumps(
                {
                    "format": FORMAT,
                    "created_at": datetime.now(UTC).isoformat(timespec="microseconds"),
                    "export_id": secrets.token_hex(16),
                    **(export_metadata or {}),
                    "accounts": records,
                }
            ),
        )
    if target.stat().st_size > MAX_PACKAGE:
        raise ValueError("Package exceeds upload budget; export fewer vehicles")


def unpack(source: Path, target: Path) -> list[tuple[str, Path]]:
    if source.stat().st_size > MAX_PACKAGE:
        raise ValueError("Package exceeds upload budget")
    with zipfile.ZipFile(source) as bundle:
        infos = bundle.infolist()
        if len(infos) > MAX_ACCOUNTS * 17 + 1 or len({i.filename for i in infos}) != len(infos):
            raise ValueError("Invalid package members")
        if sum(i.file_size for i in infos) > MAX_EXPANDED:
            raise ValueError("Expanded package exceeds budget")
        manifest_info = bundle.getinfo("manifest.json")
        if manifest_info.file_size > 65536:
            raise ValueError("Invalid manifest budget")
        manifest = json.loads(bundle.read(manifest_info))
        if (
            not isinstance(manifest, dict)
            or manifest.get("format") != FORMAT
            or not isinstance(records := manifest.get("accounts"), list)
            or not 1 <= len(records) <= MAX_ACCOUNTS
        ):
            raise ValueError("Unsupported package format")
        expected = {"manifest.json"}
        result = []
        owners = set()
        target.mkdir(mode=0o700, parents=True, exist_ok=False)
        for record in records:
            if not isinstance(record, dict):
                raise ValueError("Invalid account record")
            owner = record["owner"]
            if (
                not isinstance(owner, str)
                or len(owner) != 64
                or any(c not in "0123456789abcdef" for c in owner)
                or owner in owners
            ):
                raise ValueError("Invalid account identity")
            owners.add(owner)
            evidence = record.get("evidence", [])
            if not isinstance(evidence, list) or len(evidence) > 16:
                raise ValueError("Invalid evidence budget")
            for number, member in enumerate([record, *evidence]):
                if not isinstance(member, dict):
                    raise ValueError("Invalid source record")
                digest = member["sha256"]
                if (
                    not isinstance(digest, str)
                    or len(digest) != 64
                    or any(c not in "0123456789abcdef" for c in digest)
                ):
                    raise ValueError("Invalid source digest")
                name = (
                    f"accounts/{owner}.sqlite3"
                    if number == 0
                    else f"evidence/{owner}/{digest}.sqlite3"
                )
                if member["file"] != name or name in expected:
                    raise ValueError("Invalid account member")
                expected.add(name)
                info = bundle.getinfo(name)
                if stat.S_ISLNK(info.external_attr >> 16) or info.file_size != member["bytes"]:
                    raise ValueError("Invalid database member")
                path = target / f"{owner}-{number}.sqlite3"
                with bundle.open(info) as src, path.open("xb") as dst:
                    os.chmod(path, 0o600)
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                if digest_file(path) != digest:
                    raise ValueError("Invalid database digest")
                result.append((owner, path))
        if {i.filename for i in infos} != expected:
            raise ValueError("Unexpected package members")
        return result


def unpack_upload(source: Path, target: Path) -> list[tuple[str, Path]]:
    """Accept a portable package or a current-schema standalone database."""
    with source.open("rb") as stream:
        sqlite_header = stream.read(16) == b"SQLite format 3\x00"
    if not sqlite_header:
        return unpack(source, target)
    if source.stat().st_size > MAX_PACKAGE:
        raise ValueError("Database exceeds upload budget")
    db = readonly(source)
    try:
        row = db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
        if (
            not row
            or not isinstance(owner := row[0], str)
            or len(owner) != 64
            or any(c not in "0123456789abcdef" for c in owner)
        ):
            raise ValueError("Invalid database owner")
        target.mkdir(mode=0o700, parents=True, exist_ok=False)
        path = target / f"{owner}-0.sqlite3"
        snapshot(db, path)
        return [(owner, path)]
    finally:
        db.close()
