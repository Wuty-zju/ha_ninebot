"""Actual background worker and archive bridge, synthetic endpoints only."""

import asyncio
from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.core import ServiceCall
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.archive_runtime import ArchiveStatistics
from custom_components.ninebot.calendar import NinebotRideCalendar
from custom_components.ninebot.exceptions import ErrorKind, NinebotError
from custom_components.ninebot.history_plan import HistoryPlan, HistoryState
from custom_components.ninebot.native_history import CONTRACT
from custom_components.ninebot.preservation import HistoryPreservation
from custom_components.ninebot.raw import Endpoint, RawStore, build_record
from custom_components.ninebot.recorded_actions import async_recorded_query
from custom_components.ninebot.ride_archive import vehicle_key
from custom_components.ninebot.services import cached_detail, detail_data, ride_response
from custom_components.ninebot.statistics_actions import statistics_response

NOW = datetime(2026, 10, 15, tzinfo=UTC)
VEHICLES = ("synthetic-worker-A", "synthetic-worker-B")


def row(identity, month):
    started = datetime.strptime(month + "01", "%Y%m%d").replace(tzinfo=UTC)
    return {
        "travel_id": identity,
        "id": identity,
        "start_time": int(started.timestamp()),
        "end_time": int(started.timestamp()) + 60,
        "duration": 60,
        "mileages": 1,
        "ec": 10,
        "speed": 30,
    }


def two_vehicle_months():
    return {
        (sn, month): [row(f"{sn}-{month}-{i}", month) for i in range(count)]
        for sn in VEHICLES
        for month, count in (("202610", 2), ("202609", 1))
    }


async def test_two_vehicle_month_rollover_and_commit_interruption(hass, tmp_path, monkeypatch):
    """Reopen the archive at both checkpoints on the same bounded two-car sample."""
    hass.config.config_dir = str(tmp_path)
    clock = [NOW.replace(day=3)]
    monkeypatch.setattr("custom_components.ninebot.preservation.dt_util.utcnow", lambda: clock[0])
    rows = two_vehicle_months()
    calls = []
    full_trail = "120,30,1,1;120.1,30.1,2,2;120.2,30.2,3,3;120.3,30.3,4,4"

    async def query_page(sn, month, page, *, provider=None):
        calls.append(("page", sn, month, page))
        found = rows[(sn, month)]
        return build_record(
            Endpoint.TRAVEL,
            {"times": len(found), "list": found[page - 1 : page]},
            clock[0],
            month,
            backend_version="0.1.7",
            endpoint_version=provider or CONTRACT,
        )

    async def query_month(sn, month, **kwargs):
        calls.append(("recent", sn, month))
        found = rows[(sn, month)]
        payload = {"times": len(found), "list": found}
        await statistics.async_record(sn, travel(payload, month), clock[0], "0.1.7")
        return build_record(Endpoint.TRAVEL, payload, clock[0], month, backend_version="0.1.7")

    async def query_detail(sn, identity, month, **kwargs):
        calls.append(("detail", sn, month, identity))
        found = next(item for item in rows[(sn, month)] if item["travel_id"] == identity)
        return build_record(
            Endpoint.TRIP_DETAIL,
            {**found, "ec": 12, "trail": full_trail},
            clock[0],
            month,
            backend_version="0.1.7",
        )

    co = SimpleNamespace(
        client=SimpleNamespace(),
        hass=hass,
        config_entry=SimpleNamespace(options={"preserve_history": True, "auto_history_sync": True}),
        _stopping=False,
        _generation=1,
        _ownership=dict.fromkeys(VEHICLES, 1),
        data=dict.fromkeys(VEHICLES, object()),
        _authenticated=True,
        background_ready=lambda *args: True,
        local_vehicle_available=lambda sn: sn in VEHICLES,
        fresh=lambda sn, group: True,
        raw=RawStore(),
        async_query_history_page=query_page,
        async_query_month=query_month,
        async_query_detail=query_detail,
    )

    async def open_worker():
        stats = ArchiveStatistics(hass, "synthetic-rollover", "synthetic-owner")
        await stats.async_load()
        co.statistics = stats
        co.preservation = HistoryPreservation(co)
        return stats, co.preservation

    def owns():
        return True

    budget = 30
    statistics, worker = await open_worker()
    first, second = VEHICLES
    try:
        for char, sn in zip("ab", VEHICLES, strict=True):
            plan = HistoryPlan.create(
                char * 32, vehicle_key(sn), "202609", "202610", clock[0].isoformat()
            )
            await statistics.archive.async_set_history_plan(sn, plan, None, guard=owns)
        assert await worker.bootstrap.async_step(VEHICLES, clock[0], budget)
        checkpoint = await statistics.archive.async_history_plan(first)
        assert checkpoint.next_page == 2
        await worker.async_close()
        await statistics.async_close()
        statistics, worker = await open_worker()
        assert await statistics.archive.async_history_plan(first) == checkpoint
        clock[0] += timedelta(seconds=1)
        assert not await worker.bootstrap.async_step(VEHICLES, clock[0], budget)
        for _ in range(5):
            clock[0] += timedelta(seconds=121)
            assert await worker.bootstrap.async_step(VEHICLES, clock[0], budget)
        pages = Counter(calls)
        assert len(pages) == 6 and set(pages.values()) == {1}

        before_recent = await statistics.archive.async_history_evidence(first, guard=owns)
        await worker.months.async_seed_recent(VEHICLES, clock[0])
        for sn in VEHICLES:
            clock[0] += timedelta(seconds=121)
            await worker.months.async_step(sn, budget, clock[0])
        duplicates = sum(call[0] == "recent" for call in calls)
        after_recent = await statistics.archive.async_history_evidence(first, guard=owns)

        clock[0] += timedelta(seconds=121)
        task = await statistics.archive.async_preservation_claim(
            first, clock[0], budget, guard=owns
        )
        assert task is not None and task.ride.ride_id
        identity = task.ride.ride_id
        save = statistics.async_record_detail

        async def stop_after_commit(*args, **kwargs):
            archive = statistics.archive
            with patch.object(archive, "_private_detail", wraps=archive._private_detail) as read:
                await save(*args, **kwargs)
            assert read.call_count == 1  # Check for old geometry without rereading the fresh body.
            raise asyncio.CancelledError

        with patch.object(statistics, "async_record_detail", stop_after_commit):
            try:
                await worker.async_execute_detail(first, task, owns, clock[0])
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("Expected interruption after detail commit")
        before = await statistics.archive.async_private_detail(first, identity)
        assert before is not None and before.ride.energy_raw == 12
        assert len(before.ride.track_points) == 4
        await worker.async_close()
        await statistics.async_close()
        statistics, worker = await open_worker()
        clock[0] += timedelta(seconds=1)
        assert (
            await statistics.archive.async_preservation_claim(second, clock[0], budget, guard=owns)
            is None
        )
        clock[0] += timedelta(seconds=121)
        resumed = await statistics.archive.async_preservation_claim(
            first, clock[0], budget, guard=owns
        )
        assert resumed is not None
        await worker.async_execute_detail(first, resumed, owns, clock[0])
        clock[0] += timedelta(seconds=121)
        next_car = await statistics.archive.async_preservation_claim(
            second, clock[0], budget, guard=owns
        )
        assert next_car is not None
        await worker.async_execute_detail(second, next_car, owns, clock[0])
        repeated_detail = sum(
            call[0:2] == ("detail", first) and call[-1] == identity for call in calls
        )

        clock[0] += timedelta(seconds=121)
        simplified = build_record(
            Endpoint.TRIP_DETAIL,
            {
                "travel_id": identity,
                "ec": 13,
                "duration": 60,
                "is_show_simple_point": True,
                "trail": "120,30,0,0;120.3,30.3,0,0",
            },
            clock[0],
            task.ride.query_month,
        )
        parsed = detail_data(simplified, task.ride, 500)
        await statistics.async_record_detail(first, parsed, clock[0], owns, raw=simplified)
        retained = await statistics.archive.async_private_detail(first, identity)
        assert retained is not None and retained.latest is not None
        assert retained.latest.payload()["is_show_simple_point"] is True
        assert retained.geometry_hash == before.geometry_hash
        assert len(retained.ride.track_points) == 4 and retained.ride.energy_raw == 13

        assert (duplicates, repeated_detail) == (0, 1), {
            "native_pages": sum(pages.values()),
            "redundant_recent_reads": duplicates,
            "committed_detail_downloads": repeated_detail,
            "retained_points": len(retained.ride.track_points),
        }
        assert after_recent.budget_at == before_recent.budget_at
        # An explicit request can still refresh the same verified month.
        await statistics.archive.async_schedule_months(second, ("202609",), clock[0], guard=owns)
        assert await worker.months.async_step(second, budget, clock[0])
        assert calls[-1] == ("recent", second, "202609")
    finally:
        await worker.async_close()
        await statistics.async_close()


async def test_full_worker_two_vehicles_restart_retry_and_incremental(hass, tmp_path, monkeypatch):
    hass.config.config_dir = str(tmp_path)
    clock = [NOW]
    monkeypatch.setattr("custom_components.ninebot.preservation.dt_util.utcnow", lambda: clock[0])
    rows = two_vehicle_months()
    calls = []
    failed = False
    statistics = ArchiveStatistics(hass, "synthetic-lifecycle", "synthetic-owner")
    await statistics.async_load()
    co = SimpleNamespace(
        client=SimpleNamespace(),
        hass=hass,
        config_entry=SimpleNamespace(
            options={
                "preserve_history": True,
                "auto_history_sync": True,
                "history_requests_per_hour": 60,
            }
        ),
        _stopping=False,
        _generation=1,
        _ownership=dict.fromkeys(VEHICLES, 1),
        data=dict.fromkeys(VEHICLES, object()),
        _authenticated=True,
        background_ready=lambda *args: True,
        local_vehicle_available=lambda sn: sn in VEHICLES,
        fresh=lambda sn, group: True,
        raw=RawStore(),
        statistics=statistics,
        async_query_month=AsyncMock(side_effect=AssertionError("Unexpected serve month query")),
    )

    async def query_page(sn, month, page, *, provider=None):
        calls.append(("page", sn, month, page))
        found = rows.get((sn, month), [])
        return build_record(
            Endpoint.TRAVEL,
            {
                "times": len(found),
                "total_mileages": len(found),
                "ec": 10 * len(found),
                "duration": 60 * len(found),
                "list": found[page - 1 : page],
            },
            clock[0],
            month,
            backend_version="0.1.7",
            endpoint_version="0.1.7+native.history.v1",
        )

    async def query_detail(sn, identity, month, **kwargs):
        nonlocal failed
        calls.append(("detail", sn, month, identity))
        if not failed:
            failed = True
            raise NinebotError(ErrorKind.SERVICE, retry_after=120)
        found = next(r for r in rows[(sn, month)] if r["id"] == identity)
        return build_record(
            Endpoint.TRIP_DETAIL,
            {**found, "trail": "120,30,1,1;120.1,30.1,2,2"},
            clock[0],
            month,
            backend_version="0.1.7",
        )

    co.async_query_history_page = query_page
    co.async_query_detail = query_detail
    worker = co.preservation = HistoryPreservation(co)
    try:
        # No preseeded root or known IDs: both default ranges must really enumerate.
        for _ in range(12):
            await worker.async_tick(clock[0])
            clock[0] += timedelta(seconds=61)
        roots = {sn: await statistics.archive.async_history_plan(sn) for sn in VEHICLES}
        assert all(root and not root.discovery_complete for root in roots.values())
        for sn, root in roots.items():
            health = await statistics.archive.async_history_health(sn, root.plan_id)
            assert not health.unmapped
        before_restart = list(calls)
        await worker.async_close()
        await statistics.async_close()
        statistics = ArchiveStatistics(hass, "synthetic-lifecycle", "synthetic-owner")
        await statistics.async_load()
        co.statistics = statistics
        worker = co.preservation = HistoryPreservation(co)
        for sn in VEHICLES:
            assert await statistics.archive.async_history_plan(sn) == roots[sn]
        for _ in range(850):
            await worker.async_tick(clock[0])
            clock[0] += timedelta(seconds=61)
            roots = {sn: await statistics.archive.async_history_plan(sn) for sn in VEHICLES}
            if all(root.state is HistoryState.COMPLETE for root in roots.values()):
                break
        assert all(root.state is HistoryState.COMPLETE for root in roots.values()), (
            roots,
            worker.progress,
            Counter(call[0] for call in calls),
            statistics.error,
        )
        for sn, root in roots.items():
            assert root.start_month == "200001" and root.scanned_months == 322
            assert root.verified_months == 322 and not root.gap_months
            health = await statistics.archive.async_history_health(sn, root.plan_id)
            assert health.discovered == health.saved == 3
            assert not (health.missing or health.reference_issues or health.quality_pending)
            assert worker.progress[sn].state == "synced"
            for item in rows[(sn, "202610")] + rows[(sn, "202609")]:
                detail = await statistics.archive.async_private_detail(sn, item["travel_id"])
                assert detail.geometry.payload()["trail"].count(";") == 1
        counts = Counter(calls)
        assert sum(v for key, v in counts.items() if key[0] == "detail") == 7  # Six + one retry.
        assert all(v == 1 for key, v in counts.items() if key[0] == "page")
        assert len([c for c in calls if c[0] == "page"]) == 646
        assert calls[: len(before_restart)] == before_restart
        baseline_ids = {sn: root.plan_id for sn, root in roots.items()}
        stable_detail_calls = Counter(c for c in calls if c[0] == "detail")

        # A live monthly summary reports a new ride but omits older rows. The
        # incremental native run must discover it without re-fetching stable details.
        sn = VEHICLES[0]
        rows[(sn, "202610")].append(row("new-incremental", "202610"))
        summary = travel({"times": 3, "total_mileages": 3, "list": []}, "202610")
        await statistics.async_record(sn, summary, clock[0], "0.1.7")
        for _ in range(20):
            await worker.async_tick(clock[0])
            clock[0] += timedelta(seconds=61)
            if await statistics.archive.async_private_detail(
                sn, "new-incremental"
            ) is not None and not await statistics.archive.async_active_history_runs(sn):
                break
        assert await statistics.archive.async_private_detail(sn, "new-incremental") is not None
        assert not await statistics.archive.async_active_history_runs(sn)
        incremental = worker.bootstrap.incremental_snapshots[sn]
        assert incremental[0].state is HistoryState.COMPLETE
        assert incremental[1].discovered == incremental[1].saved == 3
        assert not incremental[1].reference_issues
        for identity, count in stable_detail_calls.items():
            assert Counter(calls)[identity] == count
        for vehicle in VEHICLES:
            root = await statistics.archive.async_history_plan(vehicle)
            assert root.plan_id == baseline_ids[vehicle] and root.state is HistoryState.COMPLETE
        # Consume exactly these saved facts through the real local response,
        # calendar and map-detail code. Device routing is isolated here; the
        # service permission/registry suite covers actual HA admission separately.
        before_reads = list(calls)
        entry = MockConfigEntry(domain="ninebot", entry_id="synthetic-lifecycle", data={})
        entry.runtime_data = SimpleNamespace(
            coordinator=co, identities=None, identity_conflicts=set()
        )
        expected = {item["travel_id"] for item in rows[(sn, "202610")]}
        call = ServiceCall(
            hass,
            "ninebot",
            "get_recorded_trips",
            {
                "device_id": "synthetic-device",
                "start_date": "2026-10-01",
                "end_date": "2026-10-02",
                "limit": 100,
            },
        )
        with (
            patch(
                "custom_components.ninebot.recorded_actions.resolve_vehicle",
                return_value=(entry, sn),
            ),
            patch("custom_components.ninebot.services.assert_query_scope"),
        ):
            response = await async_recorded_query(hass, call)
        assert {ride["ride_id"] for ride in response["rides"]} == expected
        assert all(ride["detail_saved"] for ride in response["rides"])
        # Each cloud page is partial even after the separate paginated run has
        # proved enumeration complete. Preserve that raw observation contract.
        assert not response["coverage"]["all_observed_lists_complete"]
        assert response["coverage"]["partial_months"] == ["202610"]
        assert response["coverage"]["enumerated_months"] == ["202610"]
        assert response["coverage"]["enumeration_unverified_months"] == []
        enumeration = response["months"][0]["recorded_enumeration"]
        assert enumeration["pages"] == enumeration["ride_count"] == 3
        assert enumeration["raw_payload_integrity_verified"] is False
        view = await statistics.async_view(sn, ("202609", "202610"))
        metrics = statistics_response(view, sn, ("202610",), clock[0], True)
        month = metrics["months"][0]
        assert (month["ride_count"], month["distance_km"], month["energy_wh"]) == (3, 3, 30)
        day = next(value for value in metrics["days"] if value["date"] == "2026-10-01")
        assert (day["ride_count"], day["distance_km"], day["duration_s"], day["energy_wh"]) == (
            3,
            3,
            180,
            30,
        )
        origin = await statistics.archive.async_calendar_origin(entry.entry_id)
        calendar = NinebotRideCalendar(entry, sn, origin)
        calendar._attr_name = "Synthetic rides"
        start = datetime(2026, 10, 1, tzinfo=UTC)
        events = await calendar.async_get_events(hass, start, start + timedelta(days=2))
        assert len(events) == 3 and len({event.uid for event in events}) == 3
        assert all((event.end - event.start).total_seconds() == 60 for event in events)
        for identity in expected:
            detail, _ = await cached_detail(co, sn, identity, "202610", 500)
            payload = ride_response(detail.ride, include_track=True)
            assert payload["ride_id"] == identity and len(payload["track"]) == 2
            assert payload["distance_m"] == 1000 and payload["duration_s"] == 60
            assert [point["speed_raw"] for point in payload["track"]] == [1, 2]
            assert payload["coordinate_system"] == "unknown"
        assert calls == before_reads  # Browsing saved data never queries the cloud.
        co.async_query_month.assert_not_awaited()
        assert statistics.error is None
    finally:
        await worker.async_close()
        await statistics.async_close()
