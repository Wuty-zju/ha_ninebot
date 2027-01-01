"""Synthetic checks for one cross-vehicle read during an ambiguous account hold."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import aiohttp
import pytest
from test_coordinator import coordinator as coordinator
from test_coordinator import independent_clock
from test_query_broker import until

from custom_components.ninebot.client import NinecliClient
from custom_components.ninebot.exceptions import ErrorKind, FailurePhase, NinebotError
from custom_components.ninebot.query_broker import Priority, QueryBroker, QueryKey

A = "synthetic-one"
B = "synthetic-two"
C = "synthetic-three"


@pytest.fixture
async def broker():
    value = QueryBroker(asyncio.Semaphore(2), lambda: datetime(2026, 12, 2, tzinfo=UTC))
    clock = [0.0]
    value.monotonic = lambda: clock[0]
    yield value, clock
    await value.async_close()


async def status(broker, vehicle, operation, probe=None):
    return await broker.async_read(
        QueryKey(0, vehicle, "status"),
        operation,
        lambda: True,
        Priority.STATUS,
        cooldown_probe=probe,
    )


async def vehicle_failures(broker, vehicles=(A, A)):
    failure = AsyncMock(side_effect=NinebotError(ErrorKind.CONNECTION))
    for vehicle in vehicles:
        endpoint = "status" if vehicle else "vehicles"
        with pytest.raises(NinebotError):
            await broker.async_read(QueryKey(0, vehicle, endpoint), failure, lambda: True)
    assert broker.retry_delay == 30


@pytest.mark.parametrize("history_finished", [1009, 1032], ids=["status-due", "status-queued"])
async def test_other_vehicle_resumes_its_own_status_interval(coordinator, history_finished):
    co = coordinator
    clock = independent_clock(co)

    def scene(vehicle, battery):
        return {"dump_energy": battery, "charging": False, "loc": {"acc": int(vehicle == B)}}

    co.client.async_get_status.side_effect = lambda vehicle: scene(vehicle, 80)
    await co._async_update_data()
    assert co.poll_interval(A, "status") == 60
    assert co.poll_interval(B, "status") == 10
    for key in co._next_attempt:
        if key != (B, "status"):
            co._next_attempt[key] = 2000
    co.realtime.running = True
    started, release = asyncio.Event(), asyncio.Event()

    async def history_timeout(_vehicle, _detail_id, *, retry):
        assert retry is False
        started.set()
        await release.wait()
        raise NinebotError(ErrorKind.CONNECTION)

    co.client.async_get_status.reset_mock(side_effect=True)
    co.client.async_get_status.side_effect = NinebotError(ErrorKind.CONNECTION)
    co.client.async_get_status_once.side_effect = lambda vehicle: scene(vehicle, 72)
    co.client.async_get_trip_detail.side_effect = history_timeout
    clock[0] = 1001
    await co._group(A, "status", force=True)
    clock[0] = 1002
    history = asyncio.create_task(
        co.async_query_detail(
            A, "synthetic-trip", "202610", refresh=True, priority=Priority.BACKGROUND
        )
    )
    await asyncio.wait_for(started.wait(), 2)
    first_poll = None
    if history_finished > 1010:
        clock[0] = 1010
        await co.realtime._run()
        first_poll = co.realtime.jobs[(B, "status")]
        await until(lambda: any(job.vehicle == B for job in co.broker._jobs))
        co.client.async_get_status_once.assert_not_awaited()
        assert co.data[B].status.battery == 80

    clock[0] = history_finished
    release.set()
    with pytest.raises(NinebotError) as failed:
        await history
    assert failed.value.kind is ErrorKind.CONNECTION
    if first_poll is None:
        await co.realtime._run()
        assert not co.realtime.jobs
        clock[0] = 1010
        await co.realtime._run()
        first_poll = co.realtime.jobs[(B, "status")]
    await asyncio.wait_for(first_poll, 2)

    assert co.data[B].status.battery == 72
    assert not co.background_ready()
    assert co.polling_diagnostics(A)["groups"]["status"]["deferred_reason"] == "transport_backoff"
    timing = co.polling_diagnostics(B)["groups"]["status"]
    assert timing["deferred_reason"] is None
    assert timing["last_interval_seconds"] == max(1010, history_finished) - 1000
    assert timing["queue_seconds"] == max(0, history_finished - 1010)
    clock[0] += 10
    await co.realtime._run()
    await asyncio.wait_for(co.realtime.jobs[(B, "status")], 2)
    assert co.broker.cooling_down
    co.client.async_get_status.assert_awaited_once_with(A)
    assert co.client.async_get_status_once.await_args_list == [call(B), call(B)]


@pytest.mark.parametrize("failure", [ErrorKind.CONNECTION, ErrorKind.SERVICE, None])
async def test_exactly_one_peer_probe_per_hold(broker, failure):
    worker, clock = broker
    await vehicle_failures(worker)
    probe = AsyncMock(side_effect=NinebotError(failure) if failure else None, return_value="ready")
    denied = AsyncMock()

    with pytest.raises(NinebotError):
        await worker.async_command(B, denied, lambda: True)
    with pytest.raises(NinebotError):
        await worker.async_read(QueryKey(0, B, "travel"), denied, lambda: True, Priority.BACKGROUND)
    if failure:
        with pytest.raises(NinebotError) as raised:
            await status(worker, B, denied, probe)
        assert raised.value.kind is failure
    else:
        assert (await status(worker, B, denied, probe)).value == "ready"
        assert worker.can_poll_status(B)
    for vehicle in (A, C):
        assert not worker.can_poll_status(vehicle)
        with pytest.raises(NinebotError) as raised:
            await status(worker, vehicle, denied, denied)
        assert raised.value.retry_after == (45 if failure is ErrorKind.CONNECTION else 30)
    assert worker.can_poll_status(B) is (failure is None)
    probe.assert_awaited_once()
    denied.assert_not_awaited()

    clock[0] = 45
    await status(worker, C, denied, probe)
    denied.assert_awaited_once()


@pytest.mark.parametrize("vehicles", [(A, B), (A, "")], ids=["two-vehicles", "account-discovery"])
async def test_separate_failure_sources_keep_cooldown_account_wide(broker, vehicles):
    worker, _clock = broker
    await vehicle_failures(worker, vehicles)
    assert not worker.can_poll_status(C)
    unused = AsyncMock()
    with pytest.raises(NinebotError):
        await status(worker, C, unused, unused)
    unused.assert_not_awaited()


async def test_confirmed_peer_loses_exception_on_later_connection_failure(broker):
    worker, clock = broker
    await vehicle_failures(worker)
    unused = AsyncMock()
    probe = AsyncMock(side_effect=["ready", NinebotError(ErrorKind.CONNECTION)])
    assert (await status(worker, B, unused, probe)).value == "ready"
    clock[0] = 10
    with pytest.raises(NinebotError):
        await status(worker, B, unused, probe)
    for vehicle in (B, C):
        assert not worker.can_poll_status(vehicle)
        with pytest.raises(NinebotError):
            await status(worker, vehicle, unused, unused)
    unused.assert_not_awaited()
    assert worker.retry_delay == 20


@pytest.mark.parametrize("source", ["429", "loopback_refused", "startup_auth"])
async def test_observed_account_failure_preserves_shared_backoff(broker, tmp_path, source):
    worker, clock = broker

    async def chunks(_size):
        yield b'{"ok":false,"error":{"code":"upstream_error"}}'

    @asynccontextmanager
    async def request(*_args, **_kwargs):
        if source == "loopback_refused":
            raise aiohttp.ClientConnectorError(None, ConnectionRefusedError())
        yield SimpleNamespace(
            status=429, headers={"Retry-After": "45"}, content=SimpleNamespace(iter_chunked=chunks)
        )

    client = NinecliClient(tmp_path, SimpleNamespace(request=request))
    startup = NinebotError(ErrorKind.PLATFORM)
    startup.at_phase(FailurePhase.LOOPBACK_AUTH)
    client._start = AsyncMock(side_effect=startup if source == "startup_auth" else None)
    wire = client.async_get_status_once
    try:
        if source == "429":
            await vehicle_failures(worker)
            available = AsyncMock(return_value="ready")
            await status(worker, B, available, available)
            assert worker.can_poll_status(B)
            clock[0] = 10
            with pytest.raises(NinebotError) as failed:
                await status(worker, B, lambda: wire(B), lambda: wire(B))
            assert failed.value.context.proxy_http_status == 429
            assert failed.value.retry_after == 45
            clock[0] = 31  # Retry-After outlasts the original transport hold.
            assert worker.retry_delay == 24
        else:
            for _ in range(2):
                with pytest.raises(NinebotError) as failed:
                    await status(worker, A, lambda: wire(A))
            assert failed.value.context.phase is (
                FailurePhase.LOOPBACK_CONNECT
                if source == "loopback_refused"
                else FailurePhase.LOOPBACK_AUTH
            )
            assert worker.retry_delay == 30
        unused = AsyncMock()
        for vehicle in (A, B, C):
            assert not worker.can_poll_status(vehicle)
            with pytest.raises(NinebotError):
                await status(worker, vehicle, unused, unused)
        unused.assert_not_awaited()
    finally:
        await client.async_close()


async def test_last_waiter_cancellation_does_not_rearm_probe(broker):
    worker, _clock = broker
    await vehicle_failures(worker)
    started, cleaned, never = asyncio.Event(), asyncio.Event(), asyncio.Event()
    unused = AsyncMock()

    async def probe():
        started.set()
        try:
            await never.wait()
        finally:
            cleaned.set()

    first = asyncio.create_task(status(worker, B, unused, probe))
    await asyncio.wait_for(started.wait(), 2)
    second = asyncio.create_task(status(worker, B, unused, unused))
    await until(lambda: worker.diagnostics()["waiters"] == 2)
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert not cleaned.is_set()
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    await asyncio.wait_for(cleaned.wait(), 2)
    await until(lambda: worker.diagnostics()["pending"] == 0)
    assert worker.retry_delay == 30
    with pytest.raises(NinebotError):
        await status(worker, C, unused, unused)
    unused.assert_not_awaited()
