"""Bounded local evidence for rides selected by their Shanghai end date."""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from .archive_browse import RecordedCursor, RecordedPage
from .const import BUSINESS_TIMEZONE
from .detail_health import RecordedTrackStatus
from .ride_archive import MAX_PAGE, ArchiveError, ArchiveFailure
from .ride_models import GeometryKind

MAX_REVIEW_DAYS = 31
MAX_REVIEW_PAGES = 20
REVIEW_SECONDS = 3.0
MAX_EXAMPLES = 3
PRESERVATION_AGE = 180


def track_state(status: RecordedTrackStatus) -> str:
    """Classify the best local geometry independently of the latest response."""
    kind = status.geometry_kind
    if not status.detail_saved:
        return "missing_detail"
    if kind is None:
        return "unclassified"
    if kind == GeometryKind.SAMPLED_UNVERIFIED:
        if status.scan_complete is not True:
            return "partial_scan"
        if status.valid_points == 2:
            return "two_samples"
    return kind.value


def _coverage(first: RecordedPage, months: list[str], end: date, now: datetime) -> list[str]:
    reasons: list[str] = []
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    if first.has_unplaced_endings is not False:
        reasons.append("unplaced_endings")
    if set(months) != {row.month for row in first.months}:
        reasons.append("missing_month")
    for row in first.months:
        # A single cloud page may be partial even when we have a complete,
        # verified chain for that exact receipt. Its oldest page must also
        # postdate the selected days.
        observed = row.received_at
        if row.list_complete is not True:
            if row.enumeration is None or row.enumeration.first_received_at is None:
                reasons.append(
                    "incomplete_month" if row.list_complete is False else "unknown_month"
                )
                continue
            observed = row.enumeration.first_received_at
        local = observed.astimezone(zone).date()
        if not observed <= row.received_at <= now or (
            local <= end and local.strftime("%Y%m") <= row.month
        ):
            reasons.append("unclosed_dates")
    return list(dict.fromkeys(reasons))


@dataclass
class TrackReview:
    """Keep one public page, counts and bounded internal identities. No route bodies."""

    first: RecordedPage
    reasons: list[str]
    pages: int = 0
    counts: Counter[str] = field(default_factory=Counter)
    missing: dict[str, date] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)
    examples: list[dict[str, str]] = field(default_factory=list)
    preserved: int = 0

    def add(self, page: RecordedPage) -> None:
        if page.track_status is None:
            raise ArchiveError(ArchiveFailure.OBJECT)
        if page.skipped_conflicting_times and "conflicting_times" not in self.reasons:
            self.reasons.append("conflicting_times")
        for row in page.records:
            ride = row.ride
            key, ended = ride.ride_id, ride.ended_at
            if not key or not ended or key in self.seen or key not in page.track_status:
                raise ArchiveError(ArchiveFailure.OBJECT)
            self.seen.add(key)
            status = page.track_status[key]
            state = track_state(status)
            self.counts[state] += 1
            if state == "missing_detail":
                self.missing[key] = ended.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
                if len(self.examples) < MAX_EXAMPLES:
                    self.examples.append(
                        {
                            "ride_id": key,
                            "query_month": ride.query_month,
                            "ended_at": ended.isoformat(),
                        }
                    )
            elif state == "sampled_unverified" and status.latest_simplified:
                self.preserved += 1
        self.pages += 1

    def summary(self) -> dict[str, Any]:
        status = (
            "complete" if not self.reasons else "partial" if self.seen else "insufficient_evidence"
        )
        return {
            "status": status,
            "reasons": self.reasons,
            "pages_read": self.pages,
            "observed_rides": len(self.seen),
            "counts": dict(self.counts),
            "missing_details": len(self.missing) if not self.reasons else None,
            "preserved_after_simplification": self.preserved,
            "missing_examples": self.examples,
        }


async def async_review(
    read: Callable[[RecordedCursor | None, int], Awaitable[RecordedPage]],
    validate: Callable[[], Awaitable[None]],
    *,
    limit: int,
    months: list[str],
    end_date: date,
    now: datetime,
) -> TrackReview:
    """Use private keyset continuations. Never stitch together two vehicle revisions."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + REVIEW_SECONDS
    cursor: RecordedCursor | None = None
    review: TrackReview | None = None
    restarted = False
    for _ in range(MAX_REVIEW_PAGES):
        if review is not None and loop.time() >= deadline:
            review.reasons.append("time_limit")
            return review
        try:
            async with asyncio.timeout_at(deadline):
                page = await read(cursor, MAX_PAGE if cursor else limit)
                # Receipt-only updates can leave the selected IDs unchanged.
                if cursor and review and page.months != review.first.months:
                    raise ArchiveError(ArchiveFailure.CURSOR)
        except TimeoutError:
            if review is None:
                raise ArchiveError(ArchiveFailure.BUSY) from None
            review.reasons.append("time_limit")
            return review
        except ArchiveError as err:
            if review is None:
                raise
            if err.kind is ArchiveFailure.CURSOR:
                # Keep the partial observation if the restart runs out of time
                # or pages, but never offer a continuation from a stale revision.
                review.first = replace(review.first, next_cursor=None)
                review.reasons.append("archive_changed")
                if not restarted:
                    await validate()
                    cursor = None
                    restarted = True
                    continue
                return review
            if err.kind not in (ArchiveFailure.BUSY, ArchiveFailure.BUDGET):
                raise
            review.reasons.append("interrupted")
            return review
        await validate()
        if cursor is None:
            review = TrackReview(page, _coverage(page, months, end_date, now))
        assert review is not None
        review.add(page)
        cursor = page.next_cursor
        if cursor is None:
            return review
    assert review is not None
    review.reasons.append("page_limit")
    return review
