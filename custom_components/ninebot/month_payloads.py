"""Byte-addressed storage for current and preserved month originals."""

import hashlib
import sqlite3

from .const import MAX_RESPONSE_BYTES
from .detail_codec import CorruptPayload

VERSION = 9
MAX_COMPRESSED = MAX_RESPONSE_BYTES + 1024
SCHEMA = (
    "CREATE TABLE month_payloads (id TEXT PRIMARY KEY NOT NULL, body BLOB NOT NULL)",
    "ALTER TABLE month_sources ADD COLUMN payload_key TEXT REFERENCES month_payloads(id)",
    "ALTER TABLE archive_evidence ADD COLUMN payload_key TEXT REFERENCES month_payloads(id)",
    "ALTER TABLE archive_evidence ADD COLUMN receipt_scope TEXT",
    "CREATE INDEX month_sources_payload ON month_sources(payload_key)"
    " WHERE payload_key IS NOT NULL",
    "CREATE INDEX archive_evidence_payload ON archive_evidence(payload_key)"
    " WHERE payload_key IS NOT NULL",
    "CREATE INDEX archive_month_receipts ON archive_evidence"
    " (vehicle,month,observed,digest,receipt_scope)"
    " WHERE kind='month' AND receipt_scope IS NOT NULL",
)
COLUMNS = {"month_payloads": ("id", "body")}


def supported(db: sqlite3.Connection) -> bool:
    return db.execute("PRAGMA user_version").fetchone()[0] >= VERSION


def column(db: sqlite3.Connection) -> str:
    return "payload_key" if supported(db) else "NULL"


def _key(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _stored(db: sqlite3.Connection, key: str) -> tuple[bytes | None] | None:
    return db.execute(
        "SELECT CASE WHEN typeof(body)='blob' AND length(body) BETWEEN 1 AND ? THEN body END"
        " FROM month_payloads WHERE id=?",
        (MAX_COMPRESSED, key),
    ).fetchone()


def store(db: sqlite3.Connection, body: bytes) -> str:
    """Reuse identical bytes only, and refuse to overwrite a damaged object."""
    if not isinstance(body, bytes) or not 0 < len(body) <= MAX_COMPRESSED:
        raise CorruptPayload("Invalid compressed month payload")
    key = hashlib.sha256(body).hexdigest()
    prior = _stored(db, key)
    if prior is None:
        db.execute("INSERT INTO month_payloads VALUES (?,?)", (key, body))
    elif prior != (body,):
        raise CorruptPayload("Conflicting month payload bytes")
    return key


def resolve(db: sqlite3.Connection, inline: bytes | None, key: str | None) -> bytes:
    if key is None:
        if not isinstance(inline, bytes) or not 0 < len(inline) <= MAX_COMPRESSED:
            raise CorruptPayload("Invalid inline original")
        return inline
    row = _stored(db, key) if inline == b"" and _key(key) else None
    if not row or row[0] is None or hashlib.sha256(row[0]).hexdigest() != key:
        raise CorruptPayload("Invalid month payload reference")
    return row[0]


def check(db: sqlite3.Connection) -> None:
    """Only metadata is scanned on open; reads and imports verify the bytes."""
    for key, type_, size in db.execute("SELECT id,typeof(body),length(body) FROM month_payloads"):
        if not _key(key) or type_ != "blob" or not 0 < size <= MAX_COMPRESSED:
            raise ValueError("Invalid month payload metadata")


def compatible_reference(kind: str, size: int, key: str | None) -> bool:
    return key is None or (kind == "month" and size == 0 and _key(key))


_UNREFERENCED = (
    "NOT EXISTS (SELECT 1 FROM month_sources WHERE payload_key=month_payloads.id)"
    " AND NOT EXISTS (SELECT 1 FROM archive_evidence WHERE payload_key=month_payloads.id)"
)


def release(db: sqlite3.Connection, key: str | None) -> None:
    if key is not None:
        db.execute(f"DELETE FROM month_payloads WHERE id=? AND {_UNREFERENCED}", (key,))


def prune(db: sqlite3.Connection) -> None:
    db.execute(f"DELETE FROM month_payloads WHERE {_UNREFERENCED}")


def compact_inline(db: sqlite3.Connection) -> None:
    """Promote old inline objects on an explicit export copy, never during startup."""
    for vehicle, month, body in db.execute(
        "SELECT vehicle,month,body FROM month_sources WHERE payload_key IS NULL"
        " AND length(body) BETWEEN 1 AND ? ORDER BY rowid",
        (MAX_COMPRESSED,),
    ):
        db.execute(
            "UPDATE month_sources SET payload_key=?,body=X'' WHERE vehicle=? AND month=?",
            (store(db, body), vehicle, month),
        )
    for vehicle, scope, digest, body in db.execute(
        "SELECT vehicle,scope,digest,body FROM archive_evidence WHERE kind='month'"
        " AND payload_key IS NULL AND length(body) BETWEEN 1 AND ? ORDER BY rowid",
        (MAX_COMPRESSED,),
    ):
        db.execute(
            "UPDATE archive_evidence SET payload_key=?,body=X''"
            " WHERE vehicle=? AND kind='month' AND scope=? AND digest=?",
            (store(db, body), vehicle, scope, digest),
        )
