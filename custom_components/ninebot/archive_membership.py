"""Which saved ride IDs still belong to the current vehicle/month view.

Keep the last exact list and the time each ride was explicitly listed. A later
partial response may add a ride; an omission on a partial page changes nothing.
All writes share the archive actor's existing transaction.
"""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from . import month_payloads
from .archive_codec import stamp
from .archive_evidence import put_month
from .const import MAX_RESPONSE_BYTES
from .detail_codec import CorruptPayload, unpacked
from .history_plan import MAX_PAGES
from .history_store import _shape
from .history_store import page as saved_page
from .month_enumeration import MAX_IDS, recorded_enumeration
from .native_history import PAGE_CONTRACTS
from .raw import Endpoint, RawRecord
from .travel import opaque_id

SCHEMA = (
    "CREATE TABLE month_membership_checks (vehicle TEXT NOT NULL, month TEXT NOT NULL,"
    " observed TEXT NOT NULL, started TEXT NOT NULL, basis TEXT NOT NULL, ids TEXT NOT NULL,"
    " source TEXT NOT NULL, pages INTEGER NOT NULL,"
    " PRIMARY KEY(vehicle,month),"
    " FOREIGN KEY(vehicle,month) REFERENCES months(vehicle,month))",
    "CREATE TABLE membership_witnesses (vehicle TEXT NOT NULL, month TEXT NOT NULL,"
    " ride TEXT NOT NULL, seen TEXT, eligible INTEGER NOT NULL CHECK(eligible IN (0,1)),"
    " PRIMARY KEY(vehicle,month,ride),"
    " FOREIGN KEY(vehicle,month) REFERENCES months(vehicle,month),"
    " FOREIGN KEY(vehicle,ride) REFERENCES rides(vehicle,id))",
)
COLUMNS = {
    "month_membership_checks": (
        "vehicle",
        "month",
        "observed",
        "started",
        "basis",
        "ids",
        "source",
        "pages",
    ),
    "membership_witnesses": ("vehicle", "month", "ride", "seen", "eligible"),
}


@dataclass(frozen=True)
class ExactList:
    observed: str
    started: str
    basis: str
    ids: frozenset[str]
    source: str
    pages: int


def _utc(value: str) -> str:
    return stamp(value).isoformat(timespec="microseconds")


def _restore(
    observed: str, started: str, basis: str, body: str, source: str, pages: int
) -> ExactList:
    values = json.loads(body)
    if (
        basis not in {"monthly_response", "verified_pages"}
        or not isinstance(values, list)
        or len(values) > MAX_IDS
        or any(not isinstance(item, str) or opaque_id(item) != item for item in values)
        or len(values) != len(set(values))
        or not isinstance(source, str)
        or len(source) != (64 if basis == "monthly_response" else 32)
        or any(c not in "0123456789abcdef" for c in source)
        or type(pages) is not int
        or not 1 <= pages <= MAX_PAGES
        or (basis == "monthly_response" and pages != 1)
        or _utc(started) != started
        or started > observed
        or (basis == "monthly_response" and started != observed)
        or _utc(observed) != observed
    ):
        raise ValueError("Invalid exact month membership")
    return ExactList(observed, started, basis, frozenset(values), source, pages)


def check(db: sqlite3.Connection, *, originals: bool = False) -> None:
    for vehicle, month, observed, started, basis, body, source, pages in db.execute(
        "SELECT vehicle,month,observed,started,basis,ids,source,pages FROM month_membership_checks"
    ):
        receipt = _restore(observed, started, basis, body, source, pages)
        inconsistent = db.execute(
            "SELECT 1 FROM membership m LEFT JOIN membership_witnesses w USING(vehicle,month,ride)"
            " WHERE m.vehicle=? AND m.month=? AND coalesce(w.eligible,1)<>"
            " (coalesce(w.seen>?,0) OR m.ride IN (SELECT value FROM json_each(?))) LIMIT 1",
            (vehicle, month, observed, body),
        ).fetchone()
        if inconsistent or (originals and not matches_source(db, vehicle, month, receipt)):
            raise ValueError("Month membership differs from its evidence")
    for seen, eligible in db.execute("SELECT DISTINCT seen,eligible FROM membership_witnesses"):
        if (seen is not None and _utc(seen) != seen) or eligible not in (0, 1):
            raise ValueError("Invalid membership observation")


def current(db: sqlite3.Connection, vehicle: str, month: str) -> ExactList | None:
    row = db.execute(
        "SELECT observed,started,basis,ids,source,pages FROM month_membership_checks"
        " WHERE vehicle=? AND month=?",
        (vehicle, month),
    ).fetchone()
    return _restore(*row) if row else None


def visible_sql(alias: str) -> str:
    """A withdrawal needs its source. Ordinary eligible rides skip these index lookups."""
    return f"""NOT EXISTS (
        SELECT 1 FROM membership_witnesses w
        JOIN month_membership_checks c USING(vehicle,month)
        WHERE w.vehicle={alias}.vehicle AND w.month={alias}.month AND w.ride={alias}.ride
        AND w.eligible=0 AND CASE c.basis
        WHEN 'monthly_response' THEN
            EXISTS (SELECT 1 FROM month_sources s WHERE s.vehicle=c.vehicle AND s.month=c.month
                    AND s.digest=c.source AND s.observed=c.observed)
            OR EXISTS (SELECT 1 FROM archive_evidence e WHERE e.vehicle=c.vehicle AND e.kind='month'
                       AND e.month=c.month
                       AND e.scope IN (c.month,'membership:'||c.month||':'||c.observed)
                       AND e.digest=c.source AND e.observed=c.observed)
            OR EXISTS (SELECT 1 FROM archive_evidence e WHERE e.vehicle=c.vehicle AND e.kind='month'
                       AND e.month=c.month
                       AND e.receipt_scope IN (c.month,'membership:'||c.month||':'||c.observed)
                       AND e.digest=c.source AND e.observed=c.observed)
        WHEN 'verified_pages' THEN NOT EXISTS (
            WITH RECURSIVE page(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM page WHERE n<c.pages)
            SELECT 1 FROM page WHERE NOT EXISTS (
                SELECT 1 FROM history_pages p WHERE p.vehicle=c.vehicle AND p.plan=c.source
                AND p.month=c.month AND p.page=page.n AND (length(p.body)>0 OR EXISTS (
                    SELECT 1 FROM history_payloads b WHERE b.digest=p.digest
                ) OR EXISTS (
                    SELECT 1 FROM history_pages old WHERE old.digest=p.digest AND length(old.body)>0
                ))
            ) AND NOT EXISTS (
                SELECT 1 FROM archive_evidence e WHERE e.vehicle=c.vehicle AND e.kind='page'
                AND e.scope=c.source||':'||c.month||':'||page.n AND e.month=c.month
            )
        ) END)"""


def observe(
    db: sqlite3.Connection,
    vehicle: str,
    month: str,
    sightings: Iterable[tuple[str, str | None]],
    exact: ExactList | None,
) -> None:
    """Only a listing can advance seen; detail changes and backup time cannot."""
    db.executemany(
        "INSERT INTO membership_witnesses VALUES (?,?,?,?,?) ON CONFLICT(vehicle,month,ride)"
        " DO UPDATE SET seen=excluded.seen,eligible=excluded.eligible"
        " WHERE excluded.seen IS NOT NULL AND"
        " (membership_witnesses.seen IS NULL OR excluded.seen>membership_witnesses.seen)",
        (
            (
                vehicle,
                month,
                ride,
                seen,
                exact is None or ride in exact.ids or (seen is not None and seen > exact.observed),
            )
            for ride, seen in sightings
        ),
    )


def apply(
    db: sqlite3.Connection, vehicle: str, month: str, candidate: ExactList, prior: ExactList | None
) -> ExactList:
    if (
        prior
        and prior.ids != candidate.ids
        and (
            prior.observed == candidate.observed
            or (prior.started < candidate.observed and candidate.started < prior.observed)
        )
    ):
        raise ValueError("Conflicting month memberships with overlapping observations")
    if prior and prior.observed >= candidate.observed:
        return prior
    values = json.dumps(sorted(candidate.ids), separators=(",", ":"))
    db.execute(
        "INSERT INTO month_membership_checks VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(vehicle,month)"
        " DO UPDATE SET observed=excluded.observed,started=excluded.started,"
        "basis=excluded.basis,ids=excluded.ids,source=excluded.source,pages=excluded.pages",
        (
            vehicle,
            month,
            candidate.observed,
            candidate.started,
            candidate.basis,
            values,
            candidate.source,
            candidate.pages,
        ),
    )
    # Leave the original membership, ride and detail rows available for recovery.
    db.execute(
        "INSERT INTO membership_witnesses SELECT m.vehicle,m.month,m.ride,w.seen,"
        " (coalesce(w.seen>?,0) OR m.ride IN (SELECT value FROM json_each(?)))"
        " FROM membership m LEFT JOIN membership_witnesses w USING(vehicle,month,ride)"
        " WHERE m.vehicle=? AND m.month=? ON CONFLICT(vehicle,month,ride) DO UPDATE"
        " SET eligible=excluded.eligible WHERE membership_witnesses.eligible<>excluded.eligible",
        (candidate.observed, values, vehicle, month),
    )
    return candidate


def listed_ids(raw: RawRecord | None, month: str, returned: tuple[str, ...]) -> tuple[bool, bool]:
    """Return positive ID agreement and exact enumeration separately."""
    if (
        raw is None
        or raw.backend_version != "0.1.7"
        or (raw.endpoint_version is not None and raw.endpoint_version not in PAGE_CONTRACTS)
    ):
        return False, False
    payload = raw.payload()
    if not isinstance(payload, dict):
        return False, False
    ids, count, stop = _shape(payload, month=month)
    matches = stop in (None, "missing_total") and ids == returned
    return matches, matches and count == len(ids)


def monthly(
    db: sqlite3.Connection, vehicle: str, month: str, observed: str, returned: tuple[str, ...]
) -> ExactList:
    digest = db.execute(
        "SELECT digest FROM month_sources WHERE vehicle=? AND month=? AND observed=?",
        (vehicle, month, observed),
    ).fetchone()[0]
    return ExactList(observed, observed, "monthly_response", frozenset(returned), digest, 1)


def preserve_source(db: sqlite3.Connection, vehicle: str, month: str, exact: ExactList) -> None:
    """Retain the exact original only when a partial page displaces its source slot."""
    if exact.basis == "monthly_response":
        row = db.execute(
            "SELECT CASE WHEN length(body)<=? THEN body END,observed,backend,endpoint,payload_key"
            " FROM month_sources WHERE vehicle=? AND month=? AND digest=? AND observed=?",
            (month_payloads.MAX_COMPRESSED, vehicle, month, exact.source, exact.observed),
        ).fetchone()
        if row is not None:
            inline, observed, backend, endpoint, key = row
            body = month_payloads.resolve(db, inline, key)
            put_month(
                db,
                (
                    vehicle,
                    "month",
                    f"membership:{month}:{observed}",
                    exact.source,
                    body,
                    observed,
                    month,
                    backend,
                    endpoint,
                ),
            )


def _preserved_page(
    db: sqlite3.Connection, vehicle: str, month: str, exact: ExactList, number: int
) -> RawRecord | None:
    if exact.basis == "verified_pages":
        raw = saved_page(db, vehicle, exact.source, month, number)
        if raw is not None:
            return raw
        rows = db.execute(
            "SELECT digest,body,observed,backend,endpoint,NULL FROM archive_evidence"
            " WHERE vehicle=? AND kind='page' AND scope=? AND month=? LIMIT 2",
            (vehicle, f"{exact.source}:{month}:{number}", month),
        ).fetchall()
    else:
        link = month_payloads.column(db)
        providers = tuple(sorted(PAGE_CONTRACTS))
        known = ",".join("?" for _ in providers)
        acceptable = f"backend='0.1.7' AND (endpoint IS NULL OR endpoint IN ({known}))"
        fields = f"digest,body,observed,backend,endpoint,{link}"
        source = (exact.source, exact.observed, *providers)
        queries = [
            f"SELECT {fields} FROM month_sources"
            f" WHERE vehicle=? AND month=? AND digest=? AND observed=? AND {acceptable}"
        ]
        params = [vehicle, month, *source]
        scopes = ("scope", "receipt_scope") if month_payloads.supported(db) else ("scope",)
        for scope in scopes:
            queries.append(
                f"SELECT {fields} FROM archive_evidence"
                f" WHERE vehicle=? AND kind='month' AND month=? AND {scope} IN (?,?)"
                f" AND digest=? AND observed=? AND {acceptable}"
            )
            params.extend(
                (
                    vehicle,
                    month,
                    month,
                    f"membership:{month}:{exact.observed}",
                    *source,
                )
            )
        rows = db.execute(" UNION ALL ".join(queries) + " LIMIT 1", params).fetchall()
    if len(rows) != 1:
        return None
    digest, inline, observed, backend, endpoint, key = rows[0]
    return unpacked(
        month_payloads.resolve(db, inline, key),
        digest,
        stamp(observed),
        month,
        backend,
        endpoint,
        source=Endpoint.TRAVEL,
    )


def matches_source(db: sqlite3.Connection, vehicle: str, month: str, exact: ExactList) -> bool:
    seen: set[str] = set()
    consumed = 0
    previous = stamp(exact.started)
    provider = None
    for number in range(1, exact.pages + 1):
        try:
            raw = _preserved_page(db, vehicle, month, exact, number)
        except (ValueError, CorruptPayload):
            return False
        if raw is None or raw.backend_version != "0.1.7":
            return False
        consumed += len(raw.encoded)
        if consumed > 4 * MAX_RESPONSE_BYTES:
            return False
        if exact.basis == "verified_pages":
            if number == 1:
                provider = raw.endpoint_version
            if (
                raw.endpoint_version not in PAGE_CONTRACTS
                or raw.endpoint_version != provider
                or raw.received_at < previous
                or (number == 1 and raw.received_at != previous)
                or (number == exact.pages and stamp(exact.observed) != raw.received_at)
            ):
                return False
            previous = raw.received_at
        elif raw.endpoint_version is not None and raw.endpoint_version not in PAGE_CONTRACTS:
            return False
        ids, count, stop = _shape(raw.payload(), month=month)
        if stop is not None or count != len(exact.ids) or (count and seen.issuperset(ids)):
            return False
        seen.update(ids)
        if number < exact.pages and len(seen) >= len(exact.ids):
            return False
    return seen == exact.ids


def from_pages(
    db: sqlite3.Connection,
    vehicle: str,
    month: str,
    observed: str,
    count: int | None,
    prior: ExactList | None,
) -> ExactList | None:
    chain = recorded_enumeration(
        db, vehicle, month, observed, count, observed, include_members=True
    )
    if (
        chain is None
        or chain.first_received_at is None
        or chain.identities is None
        or chain.plan_id is None
    ):
        return None
    first = chain.first_received_at.isoformat(timespec="microseconds")
    if prior and first < prior.observed < observed and prior.ids != chain.identities:
        return None
    exact = ExactList(
        observed, first, "verified_pages", chain.identities, chain.plan_id, chain.pages
    )
    return exact if matches_source(db, vehicle, month, exact) else None


def existing(
    db: sqlite3.Connection,
    vehicle: str,
    month: str,
    observed: str,
    summary: dict,
    ids: tuple[str, ...],
) -> ExactList | None:
    """Recover an exact legacy receipt while its own source is still available."""
    if summary.get("list_complete") is True:
        from .month_source import checked_source

        _, raw = checked_source(db, vehicle, month)
        if listed_ids(raw, month, ids)[1]:
            return monthly(db, vehicle, month, observed, ids)
    return from_pages(db, vehicle, month, observed, summary.get("ride_count"), None)


def seed_legacy(db: sqlite3.Connection) -> None:
    """Give dates to the last recorded page only; older membership dates are unknown."""
    db.execute(
        "INSERT INTO membership_witnesses SELECT m.vehicle,m.month,m.ride,mo.observed,1"
        " FROM membership m JOIN months mo USING(vehicle,month) WHERE m.latest=1"
    )
    # Only scopes with older IDs can show a stale ride after this upgrade. Other
    # current originals are checked lazily before replacement or import.
    for vehicle, month, observed, data, ids in db.execute(
        "SELECT vehicle,month,observed,data,ids FROM months mo WHERE EXISTS"
        " (SELECT 1 FROM membership m WHERE m.vehicle=mo.vehicle"
        " AND m.month=mo.month AND m.latest=0)"
    ):
        proof = existing(
            db, vehicle, month, observed, json.loads(data)["summary"], tuple(json.loads(ids)["ids"])
        )
        if proof:
            apply(db, vehicle, month, proof, None)


def merge_vehicle(
    db: sqlite3.Connection, incoming: sqlite3.Connection, vehicle: str, *, legacy: bool
) -> None:
    """Merge exact lists and positive observations by their source times."""
    for month, observed, data, ids in incoming.execute(
        "SELECT month,observed,data,ids FROM months WHERE vehicle=?", (vehicle,)
    ):
        exact = current(db, vehicle, month)
        other = None if legacy else current(incoming, vehicle, month)
        if other is None:
            other = existing(
                incoming,
                vehicle,
                month,
                observed,
                json.loads(data)["summary"],
                tuple(json.loads(ids)["ids"]),
            )
        if other is not None:
            exact = apply(db, vehicle, month, other, exact)
        if legacy:
            sightings = incoming.execute(
                "SELECT ride,CASE WHEN latest=1 THEN ? END FROM membership"
                " WHERE vehicle=? AND month=?",
                (observed, vehicle, month),
            )
        else:
            sightings = incoming.execute(
                "SELECT m.ride,w.seen FROM membership m LEFT JOIN membership_witnesses w"
                " USING(vehicle,month,ride) WHERE m.vehicle=? AND m.month=?",
                (vehicle, month),
            )
        observe(db, vehicle, month, sightings, exact)
