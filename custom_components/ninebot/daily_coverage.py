"""Reconcile one Shanghai business day against the accepted local monthly evidence."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from .archive_codec import stamp
from .archive_statistics import statistical_ride
from .const import BUSINESS_TIMEZONE
from .history_store import page as archived_page
from .month_enumeration import recorded_enumeration
from .month_source import checked_source
from .parsing import number, numeric_precision, previous_month
from .raw import RawRecord
from .ride_archive import ArchiveMonth, utc_string
from .travel import opaque_id

ZONE = ZoneInfo(BUSINESS_TIMEZONE)


@dataclass(frozen=True)
class DailyCoverage:
    verdict: str = "unverified"
    pages: str = "unverified"
    recorded_rides: int | None = None
    recorded_km: float | None = None
    chart_km: float | None = None
    row_total_km: float | None = None
    received_at: str | None = None
    page_month: str | None = None
    page_observed_at: str | None = None


def _page_state(
    db: sqlite3.Connection,
    vehicle: str,
    month: str,
    archive: ArchiveMonth | None,
    now: datetime,
    raw: RawRecord | None,
) -> tuple[str, str | None]:
    # Routine polls can advance the month timestamp while an earlier stopped
    # scan is still the last evidence about the missing pages.
    receipt = db.execute(
        "SELECT stop,known,total,observed FROM history_months WHERE vehicle=? AND month=?"
        " AND observed<=? ORDER BY observed DESC,verified ASC LIMIT 1",
        (vehicle, month, utc_string(now)),
    ).fetchone()
    summary = archive.travel.summary if archive and archive.received_at <= now else None
    if receipt and receipt[0] is not None:
        stop, known, total, observed = receipt
        at = stamp(observed)
        still_short = (
            archive is not None
            and summary is not None
            and summary.list_complete is False
            and total == summary.ride_count
            and total is not None
            and archive.known_ride_count < total
        )
        if at <= now and (archive is None or at >= archive.received_at or still_short):
            if stop == "repeated_page":
                return "repeated_page", observed
            if stop in {"empty_page", "page_limit"} and total is not None and known < total:
                return "missing_pages", observed
            return "unverified", observed
    if archive is None or summary is None:
        return "unverified", None
    observed = utc_string(archive.received_at)
    # Older archives could mark a zero-count response complete even if it lost
    # its list key. Look for its original or an independently verified page chain.
    if archive.complete and (summary.ride_count != 0 or raw is not None):
        return "complete", observed
    if "ride_identity_incomplete" in summary.warnings:
        return "unverified", observed
    if (
        archive.known_ride_count == summary.ride_count
        and recorded_enumeration(db, vehicle, month, observed, summary.ride_count, utc_string(now))
        is not None
    ):
        return "complete", observed
    if summary.ride_count is not None and archive.known_ride_count < summary.ride_count:
        return "missing_pages", observed
    return "unverified", observed


def _reading(value: object) -> tuple[Decimal, Decimal] | None:
    if number(value, 0, 1000000) is None:
        return None
    digits = dict(numeric_precision({"km": value}, ("km",))).get("km")
    if digits is None:
        return None
    return Decimal(str(value)), Decimal(1).scaleb(-digits) / 2


def _day_readings(
    db: sqlite3.Connection,
    vehicle: str,
    current: ArchiveMonth,
    day: date,
    ids: set[str],
    pages: str,
    raw: RawRecord | None,
) -> tuple[tuple[Decimal, Decimal] | None, set[tuple[Decimal, Decimal]], bool]:
    month = current.travel.month
    summary = current.travel.summary
    if raw is None or summary is None:
        return None, set(), False
    body = raw.payload()
    chart = _reading(body["detail"][day.day - 1]) if summary.chart_status == "valid" else None
    hints: set[tuple[Decimal, Decimal]] = set()

    def collect(rows: list) -> bool:
        valid = True
        for item in rows:
            identity = (
                opaque_id(item.get("travel_id"))
                or opaque_id(item.get("id"))
                or opaque_id(item.get("detail_id"))
            )
            hint = item.get("day_total_mileage")
            if identity in ids and hint is not None:
                if (value := _reading(hint)) is None:
                    valid = False
                else:
                    hints.add(value)
        return valid

    valid = collect(body.get("list") or [])
    if ids and pages == "complete" and not current.complete:
        # The page proof bounded the total header bytes and selected one exact
        # chain. Decompress only earlier pages containing this day's identities.
        observed = current.received_at
        earlier = db.execute(
            "SELECT p.plan,p.page FROM history_pages p JOIN history_months m"
            " USING(vehicle,plan,month) WHERE p.vehicle=? AND p.month=? AND m.verified=1"
            " AND m.stop IS NULL AND m.total=? AND m.observed IN (?,?) AND p.page<m.pages"
            " AND EXISTS (SELECT 1 FROM json_each(p.ids,'$.ids') WHERE value IN"
            " (SELECT value FROM json_each(?))) ORDER BY p.page LIMIT 9",
            (
                vehicle,
                month,
                summary.ride_count,
                observed.isoformat(),
                utc_string(observed),
                json.dumps(sorted(ids)),
            ),
        ).fetchall()
        if len(earlier) > 8:
            return chart, set(), False
        for plan, page in earlier:
            try:
                record = archived_page(db, vehicle, plan, month, page)
            except ValueError:
                return chart, set(), False
            if record is None:
                return chart, set(), False
            valid = collect(record.payload().get("list") or []) and valid
    return chart, hints, valid


def check_day(
    db: sqlite3.Connection,
    vehicle: str,
    records: tuple[ArchiveMonth, ...],
    day: date,
    now: datetime,
) -> DailyCoverage:
    month = day.strftime("%Y%m")
    months = {record.travel.month: record for record in records}
    current = months.get(month)
    page_month = month
    raw = checked_source(db, vehicle, month)[1] if current and current.received_at <= now else None
    pages, page_at = _page_state(db, vehicle, month, current, now, raw)
    if current is None or current.received_at > now:
        return DailyCoverage(pages=pages, page_month=page_month, page_observed_at=page_at)
    sampled = current.received_at
    if day.day == 1 and pages == "complete":
        previous = previous_month(month)
        adjacent = months.get(previous)
        adjacent_raw = (
            checked_source(db, vehicle, previous)[1]
            if adjacent
            and adjacent.received_at <= now
            and adjacent.complete
            and adjacent.travel.summary
            and adjacent.travel.summary.ride_count == 0
            else None
        )
        adjacent_pages, adjacent_at = _page_state(
            db, vehicle, previous, adjacent, now, adjacent_raw
        )
        if adjacent_pages == "complete" and (
            adjacent is None or adjacent.received_at.astimezone(ZONE).date() <= day
        ):
            adjacent_pages = "unverified"
        if adjacent_pages != "complete":
            pages, page_month, page_at = adjacent_pages, previous, adjacent_at

    selected = {}
    dates_known = True
    for record in records:
        if record.received_at > now:
            dates_known = False
            continue
        for ride in record.statistics_rides or ():
            row = statistical_ride(ride, record)
            if "ended_at" not in row.current_fields or not ride.ended_at or ride.ended_at > sampled:
                dates_known = False
            elif ride.ended_at.astimezone(ZONE).date() == day:
                selected[row.ride_id] = row
    local = None
    if all(
        row.distance_m is not None and "distance_m" in row.current_fields
        for row in selected.values()
    ):
        local = sum((Decimal(str(row.distance_m)) / 1000 for row in selected.values()), Decimal(0))

    chart, hints, hints_valid = _day_readings(db, vehicle, current, day, set(selected), pages, raw)
    totals = {value for value, _ in hints}
    row_total = next(iter(totals)) if len(totals) == 1 else None
    if day >= now.astimezone(ZONE).date() or sampled.astimezone(ZONE).date() <= day:
        verdict = "day_open"
    elif pages != "complete":
        verdict = "partial" if pages in {"repeated_page", "missing_pages"} else "unverified"
    elif not dates_known or local is None or chart is None or not hints_valid:
        verdict = "unverified"
    elif len(totals) > 1 or any(
        abs(value - local) > tolerance + Decimal("1e-9") for value, tolerance in (chart, *hints)
    ):
        verdict = "mismatch"
    else:
        verdict = "matched"
    return DailyCoverage(
        verdict,
        pages,
        len(selected) if dates_known or selected else None,
        float(local) if local is not None and (dates_known or selected) else None,
        float(chart[0]) if chart else None,
        float(row_total) if row_total is not None else None,
        utc_string(sampled),
        page_month,
        page_at,
    )
