"""HA lifecycle bridge: SQLite facts, read-only legacy source, memory views."""

import asyncio
import hashlib
from collections.abc import Callable
from copy import copy
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.util import dt as dt_util

from .account_archive import account_path
from .archive_statistics import ArchiveStatisticsView, StatisticsReader
from .archive_timeline import ArchivedRide
from .backup import register_archive, unregister_archive
from .const import BUSINESS_TIMEZONE, DOMAIN
from .detail_health import ArchiveRideCounts
from .exceptions import ErrorKind, FailurePhase, NinebotError
from .models import TravelMonth, VehicleProfile
from .month_enumeration import RecordedEnumeration
from .parsing import previous_month
from .period_statistics import DaySummary, DaySummaryCache
from .raw import RawRecord
from .ride_archive import DEFAULT_MAX_BYTES, ArchiveError, ArchiveFailure, ArchiveMonth, RideArchive
from .ride_models import Ride
from .statistics_store import StoredRide, TravelStatisticsStore

if TYPE_CHECKING:
    from .preservation import PreservationCommit


def archive_path(hass: HomeAssistant, entry_id: str) -> Path:
    """Never put account identifiers in a filename or share an entry directory."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is not None and (uid := entry.data.get("business_uid")):
        return account_path(hass, str(uid))
    entry_scope = hashlib.sha256(entry_id.encode()).hexdigest()
    return Path(hass.config.path(".storage", DOMAIN, "archives", entry_scope, "rides.sqlite3"))


class ArchiveStatistics(TravelStatisticsStore):
    """The old API is a current/previous-month projection, not a second writer."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        business_uid: str,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        super().__init__(hass, entry_id)
        self.archive = RideArchive(
            account_path(hass, business_uid),
            hashlib.sha256(business_uid.encode()).hexdigest(),
            max_bytes=max_bytes,
        )
        self.archive_ready = False
        self.error: ArchiveFailure | None = None
        self._archive_issue = f"ride_archive_{entry_id}"
        self._archive_object_issue = f"ride_archive_objects_{entry_id}"
        self._entry_scope = entry_id
        self._archive_lock = asyncio.Lock()
        self._vehicles: set[str] = set()
        self._projection = ArchiveStatisticsView()
        self._day_summaries = DaySummaryCache()
        self._projection_month = ""
        self._latest: dict[str, ArchivedRide | None] = {}
        self._ride_counts: dict[str, ArchiveRideCounts] = {}
        self._month_snapshots: dict[
            tuple[str, str], tuple[TravelMonth, datetime, RecordedEnumeration | None]
        ] = {}
        self._day_projection_tokens: dict[str, object] = {}
        self._projection_revisions: dict[str, int] = {}
        self.persistence_enabled = False
        register_archive(hass, self.archive)

    def _signal(self, sn: str) -> str:
        scope = hashlib.sha256(f"{self._entry_scope}\0{sn}".encode()).hexdigest()
        return f"{DOMAIN}_archive_changed_{scope}"

    @callback
    def async_add_archive_listener(
        self, sn: str, listener: Callable[[], None]
    ) -> Callable[[], None]:
        """Historical consumers need updates even while the live state is unchanged."""
        return async_dispatcher_connect(self.hass, self._signal(sn), listener)

    @callback
    def _notify_change(self, sn: str, guard: Callable[[], bool] | None) -> None:
        if guard is None or guard():
            async_dispatcher_send(self.hass, self._signal(sn))

    def ride_counts(self, sn: str) -> ArchiveRideCounts | None:
        return self._ride_counts.get(sn)

    async def async_load(self) -> None:
        await super().async_load()
        # No future call may write or trim the original migration source.
        self.persistence_enabled = False
        try:
            await self.archive.async_open()
            self.archive_ready = True
            await self.async_recheck_capacity(lambda: True)
            if self.available:
                try:
                    await self.archive.async_import_legacy(self.months, self.rides)
                except ArchiveError as err:
                    # Full/read-only archives still provide existing history.
                    # The original source remains intact for a later retry.
                    self.record_error(err)
            self.available = True
            profiles = await self.archive.async_profiles()
            self._vehicles.update(profile.sn for profile in profiles)
            await self.async_refresh_projection()
            self.restored = self.restored or bool(profiles or self.months or self.rides)
        except ArchiveError as err:
            self.record_error(err, opening=True)

    def record_error(self, err: ArchiveError, *, opening: bool = False) -> None:
        if err.kind is ArchiveFailure.OBJECT:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._archive_object_issue,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="ride_archive_object_corrupt",
            )
            return  # Refuse this object, preserve the healthy account writer and existing bytes.
        if opening and err.kind in {ArchiveFailure.BUSY, ArchiveFailure.CLOSED}:
            self.error = err.kind
            return  # Not opened yet; preserve the lifecycle reason without a Repair.
        if err.kind in {
            ArchiveFailure.BUDGET,
            ArchiveFailure.BUSY,
            ArchiveFailure.CLOSED,
            ArchiveFailure.CURSOR,
        } or (err.kind is ArchiveFailure.OWNER and not opening):
            return  # Lifecycle/queue/ownership is not an actionable storage Repair.
        self.error = err.kind
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            self._archive_issue,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=(
                "ride_archive_capacity"
                if err.kind is ArchiveFailure.CAPACITY
                else "ride_archive_io"
                if err.kind is ArchiveFailure.STORAGE
                else "ride_archive_invalid"
            ),
        )

    def _archive_success(self) -> None:
        # A read succeeding cannot clear a full/read-only write failure.
        if not self.archive.write_paused:
            self.error = None
            ir.async_delete_issue(self.hass, DOMAIN, self._archive_issue)

    async def async_recheck_capacity(self, guard: Callable[[], bool]) -> None:
        if self.archive_ready and self.error in {None, ArchiveFailure.CAPACITY}:
            try:
                if await self.archive.async_set_capacity(self.archive.max_bytes, guard=guard):
                    self._archive_success()
                else:
                    self.record_error(ArchiveError(ArchiveFailure.CAPACITY))
            except ArchiveError as err:
                self.record_error(err)

    def projection_needs_refresh(self, now: datetime) -> bool:
        return self.archive_ready and self._projection_month != now.astimezone(
            ZoneInfo(BUSINESS_TIMEZONE)
        ).strftime("%Y%m")

    @property
    def writable(self) -> bool:
        return (
            self.archive_ready
            and not self.archive.write_paused
            and not self.archive.backup_paused
            and self.error is None
        )

    @property
    def source_mode(self) -> str:
        return "ride_archive" if self.archive_ready else "bounded_statistics_ledger"

    def month_rides(self, sn: str, month: str) -> tuple[tuple[StoredRide, ...], bool]:
        if self.archive_ready:
            return self._projection.month_rides(sn, month)
        return super().month_rides(sn, month)

    def month_metric_complete(self, sn: str, month: str, metric: str) -> bool:
        if self.archive_ready:
            return self._projection.month_metric_complete(sn, month, metric)
        return super().month_metric_complete(sn, month, metric)

    def month_completeness_basis(self, sn: str, month: str) -> str:
        if self.archive_ready:
            return self._projection.month_completeness_basis(sn, month)
        return super().month_completeness_basis(sn, month)

    def day_summary(
        self, sn: str, day: date, now: datetime, *, allow_cached: bool = False
    ) -> DaySummary:
        if self.archive_ready:
            return self._day_summaries.summary(
                self, self._day_projection_tokens.get(sn), sn, day, now, allow_cached=allow_cached
            )
        from .period_statistics import day_summary

        return day_summary(self, sn, day, now, allow_cached=allow_cached)

    def latest_ride(self, sn: str) -> ArchivedRide | None:
        """Memory-only historical projection, without any live freshness claim."""
        return self._latest.get(sn) if self.archive_ready else None

    def month_snapshot(self, sn: str, month: str) -> tuple[TravelMonth, datetime] | None:
        """Read the atomic archive projection without renewing cloud freshness."""
        saved = self._month_snapshots.get((sn, month)) if self.archive_ready else None
        return (saved[0], saved[1]) if saved is not None else None

    def month_enumeration(self, sn: str, month: str) -> RecordedEnumeration | None:
        """Return verified pagination for the projected receipt, if available."""
        saved = self._month_snapshots.get((sn, month)) if self.archive_ready else None
        return saved[2] if saved is not None else None

    def confirmed_empty_since(self, sn: str, month: str, since: datetime, now: datetime) -> bool:
        """Use the same evidence that certifies a zero ride count for statistics."""
        saved = self.month_snapshot(sn, month)
        return (
            saved is not None
            and since <= saved[1] <= now
            and saved[0].reported_ride_count == 0
            and self.month_rides(sn, month) == ((), True)
        )

    async def async_month_summary_view(
        self, sn: str, months: tuple[str, ...]
    ) -> ArchiveStatisticsView:
        key = self.vehicle_key(sn)
        if self.archive_ready:
            records = await self.archive.async_month_summaries(sn, months)
        else:
            records = tuple(row for month in months if (row := self.month(sn, month)) is not None)
        return ArchiveStatisticsView(
            source_mode=self.source_mode, records={(key, row.month): row for row in records}
        )

    async def async_view(
        self, sn: str, months: tuple[str, ...], *, verify_month: tuple[str, datetime] | None = None
    ) -> StatisticsReader:
        if not self.archive_ready:
            view = copy(self)
            view.months = {key: dict(values) for key, values in self.months.items()}
            view.rides = {key: dict(values) for key, values in self.rides.items()}
            return view
        records = await self.archive.async_statistics_months(sn, months, verify_month=verify_month)
        return await self.hass.async_add_executor_job(
            ArchiveStatisticsView.from_months, sn, records
        )

    async def _project(
        self,
        guard: Callable[[], bool] | None = None,
        *,
        now: datetime | None = None,
        vehicle: str | None = None,
    ) -> None:
        local = (now or dt_util.utcnow()).astimezone(ZoneInfo(BUSINESS_TIMEZONE))
        month = local.strftime("%Y%m")
        vehicles: tuple[str, ...]
        if vehicle is not None and self._projection_month == month:
            records = dict(self._projection.records)
            selections = dict(self._projection.selections)
            blocked_metrics = dict(self._projection.blocked_metrics)
            bases = dict(self._projection.completeness_bases)
            latest = dict(self._latest)
            counts = dict(self._ride_counts)
            month_snapshots = {
                key: saved for key, saved in self._month_snapshots.items() if key[0] != vehicle
            }
            tokens = dict(self._day_projection_tokens)
            revisions = dict(self._projection_revisions)
            vehicles = (vehicle,)
        else:
            records, selections, blocked_metrics, bases = {}, {}, {}, {}
            latest, tokens, revisions, month_snapshots = {}, {}, {}, {}
            counts = {}
            vehicles = tuple(sorted(self._vehicles))
        for sn in vehicles:
            snapshot = await self.archive.async_projection(
                sn, (previous_month(month), month), local
            )
            view = await self.hass.async_add_executor_job(
                ArchiveStatisticsView.from_months, sn, snapshot.months
            )
            enumerations = dict(snapshot.enumerations)
            month_snapshots.update(
                {
                    (sn, row.travel.month): (
                        row.travel,
                        row.received_at,
                        enumerations.get(row.travel.month),
                    )
                    for row in snapshot.months
                }
            )
            records.update(view.records)
            selections.update(view.selections)
            blocked_metrics.update(view.blocked_metrics)
            bases.update(view.completeness_bases)
            latest[sn] = snapshot.latest
            counts[sn] = snapshot.counts
            tokens[sn] = object()
            revisions[sn] = snapshot.revision
        if guard is not None and not guard():
            return
        projection = ArchiveStatisticsView(
            records=records,
            selections=selections,
            blocked_metrics=blocked_metrics,
            completeness_bases=bases,
        )
        partial = vehicle is not None and self._projection_month == month
        months = dict(self.months) if partial else {}
        rides = dict(self.rides) if partial else {}
        for sn in vehicles:
            key = self.vehicle_key(sn)
            selected_months = {
                query_month: record
                for (owner, query_month), record in records.items()
                if owner == key
            }
            months[key] = selected_months
            rides[key] = {
                ride.ride_id: ride
                for query_month in selected_months
                for ride in selections[(key, query_month)][0]
            }
        self._projection = projection
        self._projection_month = month
        self.months, self.rides = months, rides
        self._latest = latest
        self._ride_counts = counts
        self._month_snapshots = month_snapshots
        self._day_projection_tokens = tokens
        self._projection_revisions = revisions

    async def async_refresh_projection(self) -> None:
        if not self.archive_ready:
            return
        async with self._archive_lock:
            try:
                await self._project()
            except ArchiveError as err:
                self.record_error(err)

    async def async_refresh_after_import(self) -> None:
        """Commit the archive's profile set and projections before notifying readers."""
        async with self._archive_lock:
            profiles = await self.archive.async_profiles(include_absent=True)
            self._vehicles.update(profile.sn for profile in profiles)
            await self._project()
        for profile in profiles:
            self._notify_change(profile.sn, None)

    async def async_record(
        self,
        sn: str,
        travel: TravelMonth,
        received: datetime,
        backend_version: str | None = None,
        *,
        guard: Callable[[], bool] | None = None,
        receipt_ordered: bool = False,
        raw: RawRecord | None = None,
    ) -> None:
        if not self.archive_ready:
            return
        changed = False
        async with self._archive_lock:
            if guard is not None and not guard():
                return
            try:
                previous_enumeration = self.month_enumeration(sn, travel.month)
                changed = await self.archive.async_record_month(
                    sn,
                    travel,
                    received,
                    backend_version,
                    guard=guard,
                    ordered=receipt_ordered,
                    raw=raw,
                )
                if guard is not None and not guard():
                    return
                self._vehicles.add(sn)
                await self._project(guard, vehicle=sn)
                changed |= previous_enumeration != self.month_enumeration(sn, travel.month)
                self._archive_success()
            except ArchiveError as err:
                if err.kind is ArchiveFailure.MONTH_CONFLICT:
                    conflict = NinebotError(ErrorKind.PROTOCOL, retryable=True)
                    conflict.at_phase(FailurePhase.MONTH_RECONCILIATION)
                    raise conflict from None
                self.record_error(err)
        if changed:
            self._notify_change(sn, guard)

    async def async_record_profiles(
        self,
        profiles: tuple[VehicleProfile, ...],
        received: datetime,
        complete: bool,
        guard: Callable[[], bool],
    ) -> None:
        if not self.archive_ready:
            return
        async with self._archive_lock:
            if not guard():
                return
            try:
                await self.archive.async_record_profiles(
                    profiles, received, complete=complete, guard=guard, ordered=True
                )
                if not guard():
                    return
                if complete:
                    self._vehicles = {profile.sn for profile in profiles}
                else:
                    self._vehicles.update(profile.sn for profile in profiles)
                await self._project(guard)
                self._archive_success()
            except ArchiveError as err:
                self.record_error(err)

    async def async_cached_profiles(self) -> tuple[VehicleProfile, ...]:
        """Return the stored owned profiles without any network request."""
        if not self.archive_ready:
            return ()

        try:
            return await self.archive.async_profiles()
        except ArchiveError as err:
            self.record_error(err)
            return ()

    async def async_reconstruction_committed(self, sn: str, guard: Callable[[], bool]) -> None:
        """Publish local derived changes without clearing an unrelated Repair."""
        if not self.archive_ready or not guard():
            return
        async with self._archive_lock:
            await self._project(guard, vehicle=sn)
        self._notify_change(sn, guard)

    async def async_history_page_committed(self, sn: str, guard: Callable[[], bool]) -> None:
        """Refresh projections only after the page/facts transaction has committed."""
        if not self.archive_ready or not guard():
            return
        async with self._archive_lock:
            try:
                self._vehicles.add(sn)
                await self._project(guard, vehicle=sn)
                self._archive_success()
            except ArchiveError as err:
                self.record_error(err)
                return
        self._notify_change(sn, guard)

    async def async_cached_month(self, sn: str, month: str) -> ArchiveMonth | None:
        if not self.archive_ready:
            return None
        return await self.archive.async_month(sn, month)

    async def async_record_detail(
        self,
        sn: str,
        ride: Ride,
        received: datetime,
        guard: Callable[[], bool],
        raw: RawRecord | None = None,
        *,
        checkpoint: "PreservationCommit | None" = None,
    ) -> None:
        if not self.archive_ready:
            return
        changed = False
        async with self._archive_lock:
            if not guard():
                return
            try:
                counts = self.ride_counts(sn)
                changed = await self.archive.async_record_detail(
                    sn, ride, received, guard=guard, ordered=True, raw=raw, checkpoint=checkpoint
                )
                if not guard():
                    return
                await self._project(guard, vehicle=sn)
                changed = changed or counts != self.ride_counts(sn)
                self._archive_success()
            except ArchiveError as err:
                self.record_error(err)
                if checkpoint is not None:
                    raise
        if changed:
            self._notify_change(sn, guard)

    async def async_save(self) -> None:
        """Transactions already persist; the legacy Store must never write again."""

    async def async_close(self) -> None:
        from .history_websocket import async_close_entry_feeds

        async_close_entry_feeds(self.hass, self._entry_scope)
        try:
            await self.archive.async_close()
        finally:
            unregister_archive(self.hass, self.archive)
            self.archive_ready = False
            self._latest.clear()
            self._ride_counts.clear()
            self._month_snapshots.clear()
            self._day_projection_tokens.clear()
            self._projection_revisions.clear()
