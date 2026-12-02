"""Connection-local catalog fences; no persistent schema or extra writer.

TEMP triggers cover managed SQL writers, including membership repairs, in their
own transaction. Per-row revisions are local counters, so MAX(revision) is not
an account or vehicle content version. Connection epochs reject reopen replays.
"""

import hashlib
import secrets
import sqlite3

from .archive_timeline import ArchiveReadConnection, RetainedMonths, retained_months
from .detail_health import PREFIX as QUALITY_PREFIX

# This fence describes ride selection/scalars and saved-detail presence. Per-page
# receipt/coverage metadata is refreshed, not an immutable whole-archive snapshot.
WATCHED = {
    "rides": ("id", "data", "started", "ended"),
    "months": ("month", "data", "ids", "backend"),
    "membership": ("month", "ride", "latest"),
    "details": ("ride",),
    "membership_witnesses": ("month", "ride", "eligible"),
}


def install(db: sqlite3.Connection) -> None:
    """Install once on a validated actor connection, before accepting operations."""
    db.execute(
        "CREATE TEMP TABLE ninebot_catalog_versions"
        " (vehicle TEXT PRIMARY KEY, revision INTEGER NOT NULL)"
    )
    db.execute("CREATE TEMP TABLE ninebot_catalog_epoch (value TEXT NOT NULL)")
    db.execute("INSERT INTO ninebot_catalog_epoch VALUES (?)", (secrets.token_hex(16),))
    for table, fields in WATCHED.items():
        # Identifiers are private constants above, never client-supplied SQL.
        for operation, references in (
            ("INSERT", ("NEW",)),
            ("DELETE", ("OLD",)),
            ("UPDATE", ("OLD", "NEW")),
        ):
            predicate = " OR ".join(f"OLD.{name} IS NOT NEW.{name}" for name in fields)
            when = (
                f" WHEN OLD.vehicle IS NOT NEW.vehicle OR {predicate}"
                if operation == "UPDATE"
                else ""
            )
            changes = " ".join(
                "INSERT INTO ninebot_catalog_versions VALUES ("
                f"{reference}.vehicle,1) ON CONFLICT(vehicle) DO UPDATE SET revision=revision+1;"
                for reference in references
            )
            db.execute(
                f"CREATE TEMP TRIGGER ninebot_catalog_{table}_{operation.lower()}"
                f" AFTER {operation} ON main.{table}{when} BEGIN {changes} END"
            )
    _install_track_versions(db)
    db.commit()  # TEMP metadata only; no product rows/schema/version are changed.


def _install_track_versions(db: sqlite3.Connection) -> None:
    """Fence quality pages per vehicle without expiring ordinary trip lists."""
    db.execute(
        "CREATE TEMP TABLE ninebot_track_versions"
        " (vehicle TEXT PRIMARY KEY, revision INTEGER NOT NULL)"
    )
    insert = "INSERT INTO ninebot_track_versions (vehicle,revision) "
    update = " ON CONFLICT(vehicle) DO UPDATE SET revision=revision+1;"
    db.execute(
        "CREATE TEMP TRIGGER ninebot_track_hashes AFTER UPDATE OF latest_hash,geometry_hash "
        "ON main.details WHEN OLD.latest_hash IS NOT NEW.latest_hash "
        "OR OLD.geometry_hash IS NOT NEW.geometry_hash BEGIN "
        f"{insert}VALUES (NEW.vehicle,1){update} END"
    )
    # Quality keys are detail_health:<64-character vehicle key>:<ride>.
    for operation, references in (
        ("INSERT", ("NEW",)),
        ("DELETE", ("OLD",)),
        ("UPDATE", ("OLD", "NEW")),
    ):
        matches = " OR ".join(f"{ref}.key GLOB '{QUALITY_PREFIX}*'" for ref in references)
        when = f" WHEN ({matches})"
        if operation == "UPDATE":
            when += " AND (OLD.key IS NOT NEW.key OR OLD.value IS NOT NEW.value)"
        statements = " ".join(
            f"{insert}SELECT substr({ref}.key,{len(QUALITY_PREFIX) + 1},64),1"
            f" WHERE {ref}.key GLOB '{QUALITY_PREFIX}*'{update}"
            for ref in references
        )
        db.execute(
            f"CREATE TEMP TRIGGER ninebot_track_meta_{operation.lower()} AFTER {operation} "
            f"ON main.meta{when} BEGIN {statements} END"
        )


def track_version(db: sqlite3.Connection, vehicle: str) -> tuple[int, int]:
    """External writers have no TEMP triggers, so any external commit fences their view."""
    revision = db.execute(
        "SELECT revision FROM ninebot_track_versions WHERE vehicle=?", (vehicle,)
    ).fetchone()
    return (revision[0] if revision else 0, db.execute("PRAGMA data_version").fetchone()[0])


def catalog_version(
    db: sqlite3.Connection, vehicle: str, retained: RetainedMonths | None = None
) -> str:
    """Fence ride selection, including a legacy zero whose proof can arrive separately."""
    uncertain = (retained or retained_months(db, vehicle)).unverified_empty
    epoch = (db.external_epoch if isinstance(db, ArchiveReadConnection) else None) or db.execute(
        "SELECT value FROM ninebot_catalog_epoch"
    ).fetchone()[0]
    row = db.execute(
        "SELECT revision FROM ninebot_catalog_versions WHERE vehicle=?", (vehicle,)
    ).fetchone()
    if uncertain:
        # Preserve the wire format and keep the exceptional months private.
        epoch = hashlib.blake2s("|".join((epoch, *uncertain)).encode(), digest_size=16).hexdigest()
    return f"{epoch}:{row[0] if row else 0}"
