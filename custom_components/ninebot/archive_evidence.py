"""Superseded business originals inside the account database, not whole DB copies."""

import hashlib
import sqlite3

from . import month_payloads
from .archive_codec import decoded, encoded, restored_ride, stamp
from .const import MAX_RESPONSE_BYTES
from .detail_codec import CorruptPayload, scoped_ride, unpacked
from .parsing import previous_month
from .raw import Endpoint, version_metadata

SCHEMA = (
    "CREATE TABLE archive_evidence (vehicle TEXT NOT NULL REFERENCES vehicles(vehicle),"
    " kind TEXT NOT NULL, scope TEXT NOT NULL, digest TEXT NOT NULL, body BLOB NOT NULL,"
    " observed TEXT NOT NULL, month TEXT NOT NULL, backend TEXT, endpoint TEXT,"
    " PRIMARY KEY(vehicle,kind,scope,digest))",
)
COLUMNS = {
    "archive_evidence": (
        "vehicle",
        "kind",
        "scope",
        "digest",
        "body",
        "observed",
        "month",
        "backend",
        "endpoint",
    )
}
type Evidence = tuple[str, str, str, str, bytes, str, str, str | None, str | None]
MONTH_SCOPE = "coalesce(receipt_scope,scope)"


def month_scope_column(db: sqlite3.Connection) -> str:
    return MONTH_SCOPE if month_payloads.supported(db) else "scope"


def _valid_scope(value: object) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= 512 and all(ord(c) >= 32 for c in value)


def _month_receipt_id(
    scope: str, observed: str, month: str, backend: str | None, endpoint: str | None, key: str
) -> str:
    tag = encoded((scope, observed, month, backend, endpoint, key))
    return f"month-receipt:{month}:{hashlib.sha256(tag.encode()).hexdigest()}"


def check(db: sqlite3.Connection, *, deep: bool = False) -> None:
    receipt = "receipt_scope" if month_payloads.supported(db) else "NULL"
    for (
        vehicle,
        kind,
        scope,
        digest,
        size,
        datatype,
        observed,
        month,
        backend,
        endpoint,
        key,
        receipt_scope,
    ) in db.execute(
        "SELECT vehicle,kind,scope,digest,length(body),typeof(body),observed,month,backend,"
        f"endpoint,{month_payloads.column(db)},{receipt} FROM archive_evidence"
    ):
        if (
            kind not in {"detail", "month", "page"}
            or not _valid_scope(scope)
            or len(digest) != 64
            or any(c not in "0123456789abcdef" for c in digest)
            or datatype != "blob"
            or (key is None and not 0 < size <= MAX_RESPONSE_BYTES + 1024)
            or not month_payloads.compatible_reference(kind, size, key)
            or (
                receipt_scope is not None
                and (
                    not _valid_scope(receipt_scope)
                    or key is None
                    or scope
                    != _month_receipt_id(receipt_scope, observed, month, backend, endpoint, key)
                )
            )
            or any(v is not None and version_metadata(v) != v for v in (backend, endpoint))
        ):
            raise ValueError("Invalid preserved business evidence")
        previous_month(month)
        stamp(observed)
        if not deep:
            continue
        body = db.execute(
            "SELECT body FROM archive_evidence WHERE vehicle=? AND kind=? AND scope=? AND digest=?",
            (vehicle, kind, scope, digest),
        ).fetchone()[0]
        record = unpacked(
            month_payloads.resolve(db, body, key),
            digest,
            stamp(observed),
            month,
            backend,
            endpoint,
            source=Endpoint.TRIP_DETAIL if kind == "detail" else Endpoint.TRAVEL,
        )
        if kind == "detail":
            row = db.execute(
                "SELECT data FROM rides WHERE vehicle=? AND id=?", (vehicle, scope)
            ).fetchone()
            if row is None:
                raise ValueError("Missing preserved ride identity")
            scoped_ride(db, vehicle, record, restored_ride(decoded(row[0])))


def put_month(db: sqlite3.Connection, row: Evidence) -> None:
    """Preserve a month receipt's identity even when its original bytes are shared."""
    vehicle, kind, scope, digest, body, observed, month, backend, endpoint = row
    key = month_payloads.store(db, body)
    metadata = (observed, month, backend, endpoint)
    variant = _month_receipt_id(scope, *metadata, key)
    for identity, original_scope in ((scope, None), (variant, scope)):
        prior = db.execute(
            "SELECT observed,month,backend,endpoint,body,payload_key,receipt_scope"
            " FROM archive_evidence"
            " WHERE vehicle=? AND kind=? AND scope=? AND digest=?",
            (vehicle, kind, identity, digest),
        ).fetchone()
        if prior is None:
            db.execute(
                "INSERT INTO archive_evidence VALUES (?,?,?,?,X'',?,?,?,?,?,?)",
                (vehicle, kind, identity, digest, *metadata, key, original_scope),
            )
            return
        if (
            prior[:4] == metadata
            and prior[6] == original_scope
            and month_payloads.resolve(db, prior[4], prior[5]) == body
        ):
            if prior[5] is None:
                db.execute(
                    "UPDATE archive_evidence SET payload_key=?,body=X''"
                    " WHERE vehicle=? AND kind=? AND scope=? AND digest=?",
                    (key, vehicle, kind, identity, digest),
                )
            return
    raise CorruptPayload("Conflicting preserved month receipt")


def absorb(db: sqlite3.Connection, source: sqlite3.Connection, vehicles: set[str]) -> None:
    """Keep every validated original not represented by the selected live roles."""
    from .month_source import original_row

    key_column = month_payloads.column(source)
    rows = (
        "SELECT vehicle,'detail',ride,hash,body,observed,month,backend,endpoint,NULL"
        " FROM detail_payloads",
        "SELECT vehicle,'month',month,digest,body,observed,month,backend,endpoint,"
        f"{key_column} FROM month_sources",
        "SELECT p.vehicle,'page',p.plan||':'||p.month||':'||p.page,p.digest,"
        "CASE WHEN length(p.body)>0 THEN p.body ELSE coalesce(h.body,"
        "(SELECT b.body FROM history_pages b WHERE b.digest=p.digest AND length(b.body)>0 LIMIT 1))"
        " END,p.observed,p.month,p.backend,p.endpoint,NULL FROM history_pages p"
        " LEFT JOIN history_payloads h ON h.digest=p.digest",
        f"SELECT vehicle,kind,{month_scope_column(source)},digest,body,observed,"
        f"month,backend,endpoint,{key_column} FROM archive_evidence",
    )
    for sql in rows:
        for row in source.execute(sql):
            if row[0] in vehicles:
                vehicle, kind, scope, digest = row[:4]
                if kind == "detail":
                    present = db.execute(
                        "SELECT 1 FROM detail_payloads WHERE vehicle=? AND ride=? AND hash=?",
                        (vehicle, scope, digest),
                    ).fetchone()
                elif kind == "month":
                    body = month_payloads.resolve(source, row[4], row[9])
                    if not isinstance(body, bytes):
                        raise CorruptPayload("Missing month original")
                    active = original_row(db, vehicle, scope) if scope == row[6] else None
                    if not active or active[2:7] != (digest, body, row[5], row[7], row[8]):
                        put_month(db, (*row[:4], body, *row[5:9]))
                    continue
                else:
                    present = db.execute(
                        "SELECT 1 FROM history_pages WHERE vehicle=? AND"
                        " plan||':'||month||':'||page=? AND digest=?",
                        (vehicle, scope, digest),
                    ).fetchone()
                if present:
                    continue
                db.execute(
                    "INSERT OR IGNORE INTO archive_evidence VALUES (?,?,?,?,?,?,?,?,?,NULL,NULL)",
                    row[:9],
                )


def prune_duplicates(db: sqlite3.Connection) -> None:
    db.execute(
        "DELETE FROM archive_evidence AS e WHERE"
        " (kind='detail' AND EXISTS (SELECT 1 FROM detail_payloads d WHERE"
        " d.vehicle=e.vehicle AND d.ride=e.scope AND d.hash=e.digest)) OR"
        " (kind='page' AND EXISTS (SELECT 1 FROM history_pages p WHERE"
        " p.vehicle=e.vehicle AND p.plan||':'||p.month||':'||p.page=e.scope AND p.digest=e.digest))"
    )
