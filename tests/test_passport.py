"""An isolated Passport peer and synthetic account files only."""

import asyncio
import json
import stat
import time
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.ninebot import passport
from custom_components.ninebot.client import NinecliClient
from custom_components.ninebot.exceptions import Endpoint, ErrorKind, NinebotAuthError, NinebotError
from custom_components.ninebot.renewal_history import RenewalHistory, renewal_store

pytestmark = pytest.mark.usefixtures("socket_enabled")
UID = "synthetic-business"
ROTATED = {
    "access_token": "synthetic-new",
    "refresh_token": "synthetic-rotated",
    "accessTokenValidity": 4102444800000,
}


@pytest.fixture
def account(tmp_path):
    (tmp_path / "config.json").write_text('{"device_id":"synthetic-device","region":"bj"}')
    path = tmp_path / "tokens.json"
    path.write_text(
        json.dumps(
            {
                "business_uid": UID,
                "uuid": "synthetic-uuid",
                "region": "bj",
                "access_token": "synthetic-access",
                "refresh_token": "synthetic-refresh",
                "accessTokenValidity": str(int((time.time() + 7 * 86400) * 1000)),
                "profile": "local",
            }
        )
    )
    return path


def test_refresh_request_signs_the_same_fields_it_sends():
    body, headers = passport._request("synthetic-access", "synthetic-refresh", "1797070000000")
    assert body == {
        "device": "ANDROID",
        "access_token": "synthetic-access",
        "refresh_token": "synthetic-refresh",
    }
    # Independent canonical test vector from the pinned recon signing convention.
    assert headers["Sign"] == "0e022b06467df206ef6d17afcd8122d634335148dc3944ba90cb01c49ee75a7c"


@pytest.mark.parametrize("success", [{"code": 0}, {"resultCode": "90000"}])
async def test_concurrent_vehicles_and_reload_share_one_refresh(account, monkeypatch, success):
    requests = []

    async def handle(request):
        requests.append(await request.json())
        return web.json_response({**success, "data": {**ROTATED, "profile": "unexpected"}})

    app = web.Application()
    app.router.add_post(passport._PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(passport, "_URL", str(server.make_url(passport._PATH)))
        client = NinecliClient(account.parent, http, expected_uid=UID)
        client._stop = AsyncMock()
        client._request_locked = AsyncMock(return_value={})
        await asyncio.gather(
            client.async_get_status("one"),
            client.async_get_battery("two"),
            client.async_get_travel("one", "202610"),
        )
        client._stop.assert_awaited_once()
        assert client._request_locked.await_count == 3
        await client.async_close()
        fresh = NinecliClient(account.parent, http, expected_uid=UID)
        fresh._request_locked = AsyncMock(return_value={})
        await fresh.async_get_status("two")
        await fresh.async_close()
    assert len(requests) == 1
    assert set(requests[0]) == {"device", "access_token", "refresh_token"}
    saved = json.loads(account.read_bytes())
    assert saved["access_token"] == ROTATED["access_token"]
    assert saved["refresh_token"] == ROTATED["refresh_token"]
    assert saved["business_uid"] == UID and saved["profile"] == "local"
    assert saved["accessTokenValidity"] == "4102444800000"
    assert stat.S_IMODE(account.stat().st_mode) == 0o600


@pytest.mark.parametrize(
    ("status", "reply", "kind"),
    [
        (429, {}, ErrorKind.SERVICE),
        (503, {"code": 90002}, ErrorKind.SERVICE),
        (401, {}, ErrorKind.AUTH),
        (200, {"resultCode": "90016"}, ErrorKind.AUTH),
        (200, {"code": 0, "data": []}, ErrorKind.PROTOCOL),
        (200, {"code": False, "data": ROTATED}, ErrorKind.PROTOCOL),
        (200, {"code": 0, "data": {**ROTATED, "accessTokenValidity": 0}}, ErrorKind.PROTOCOL),
        (200, {"code": 0, "data": {**ROTATED, "uuid": "foreign"}}, ErrorKind.AUTH),
    ],
)
async def test_rejected_or_invalid_response_never_overwrites_or_repeats(
    account, monkeypatch, status, reply, kind
):
    calls = 0
    before = account.read_bytes()

    async def handle(request):
        nonlocal calls
        calls += 1
        return web.json_response(
            {**reply, "message": "synthetic-secret"},
            status=status,
            headers={"Retry-After": "180"},
        )

    app = web.Application()
    app.router.add_post(passport._PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(passport, "_URL", str(server.make_url(passport._PATH)))
        client = NinecliClient(account.parent, http, expected_uid=UID)
        client._request_locked = AsyncMock()
        with pytest.raises(NinebotError) as first:
            await client.async_get_status("one")
        assert first.value.context.endpoint is Endpoint.REFRESH
        assert first.value.kind is kind
        snapshot = client.renewal_diagnostics()
        assert snapshot["manual"] is None
        assert "synthetic" not in json.dumps(snapshot)
        if kind is ErrorKind.AUTH:
            assert snapshot["schedule"] == snapshot["automatic"]["result"] == "reauth_required"
            assert snapshot["next_eligible_at"] is None
        else:
            assert snapshot["schedule"] == "retry_wait"
            assert snapshot["automatic"]["renewed_expires_at"] is None
        assert "synthetic-secret" not in str(first.value.context.diagnostics())
        if status == 429:
            assert first.value.retry_after == 180
            assert snapshot["automatic"]["result"] == "rate_limited"
        with pytest.raises(NinebotError) as second:
            await client.async_get_battery("two")
        assert isinstance(second.value, NinebotAuthError) == (kind is ErrorKind.AUTH)
        assert client.renewal_diagnostics()["automatic"] == snapshot["automatic"]
        client._request_locked.assert_not_awaited()
        await client.async_close()
    assert calls == 1 and account.read_bytes() == before


async def test_only_repeated_direct_90002_after_backoff_starts_reauth(account, monkeypatch):
    calls = 0

    async def handle(request):
        nonlocal calls
        calls += 1
        return web.json_response({"code": 90002})

    app = web.Application()
    app.router.add_post(passport._PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(passport, "_URL", str(server.make_url(passport._PATH)))
        renewal = passport.SessionRenewal(account.parent, UID, http)
        with pytest.raises(NinebotError) as first:
            await renewal.ensure(AsyncMock())
        assert first.value.kind is ErrorKind.SERVICE and first.value.retry_after == 60
        with pytest.raises(NinebotError) as blocked:
            await renewal.ensure(AsyncMock())
        assert blocked.value.retry_after > 0 and calls == 1
        renewal._retry_at = 0
        for _ in range(2):
            with pytest.raises(NinebotAuthError):
                await renewal.ensure(AsyncMock())
    assert calls == 2


async def test_early_expiration_recovers_a_read_once_but_never_replays_post(account, monkeypatch):
    account.write_text(
        json.dumps({**json.loads(account.read_bytes()), "accessTokenValidity": "4102444800000"})
    )
    exchange = AsyncMock(return_value=ROTATED)
    monkeypatch.setattr(passport, "_exchange", exchange)
    expired = NinebotAuthError()
    expired.observe_response(401, {"error": {"code": "token_expired"}})
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID)
        client._request_locked = AsyncMock(side_effect=[expired, {"ok": True}, expired])
        assert await client.async_get_status("one") == {"ok": True}
        with pytest.raises(NinebotAuthError):
            await client._request("POST", "/synthetic")
        assert client._request_locked.await_count == 3
        exchange.assert_awaited_once()
        await client.async_close()


def _valid_for(account, days):
    tokens = json.loads(account.read_bytes())
    tokens["accessTokenValidity"] = str(int((time.time() + days * 86400) * 1000))
    tokens["saved_at"] = int(time.time() - (30 - days) * 86400)
    account.write_text(json.dumps(tokens))


@pytest.mark.parametrize(
    ("remaining", "initial", "earlier"), [(9, "default", "faster"), (7.5, "slower", "default")]
)
async def test_change_window_and_concurrent_manual_request_share_one_rotation(
    account, monkeypatch, remaining, initial, earlier
):
    _valid_for(account, remaining)
    exchange = AsyncMock(return_value=ROTATED)
    monkeypatch.setattr(passport, "_exchange", exchange)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID, renewal_profile=initial)
        client._request_locked = AsyncMock(return_value={})
        await client.async_get_status("one")
        await client.async_set_renewal_profile(earlier)
        assert client.renewal_diagnostics()["schedule"] == "next_request"
        exchange.assert_not_awaited()
        await client.async_get_battery("two")
        exchange.assert_awaited_once()
        await asyncio.gather(client.async_renew_credentials(), client.async_get_status("one"))
        assert client.renewal_diagnostics()["manual"] is None
        exchange.assert_awaited_once()
        assert client._request_locked.await_count == 3
        await client.async_close()


async def test_manual_renewal_bypasses_schedule_but_not_rate_limits_or_short_grant(
    account, monkeypatch
):
    _valid_for(account, 25)
    short = {**ROTATED, "accessTokenValidity": int((time.time() + 8 * 86400) * 1000)}
    exchange = AsyncMock(side_effect=[NinebotError(ErrorKind.SERVICE, retry_after=300), short])
    monkeypatch.setattr(passport, "_exchange", exchange)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID, renewal_profile="faster")
        client._request_locked = AsyncMock(return_value={})
        for request in (client.async_renew_credentials, lambda: client.async_get_status("one")):
            with pytest.raises(NinebotError) as blocked:
                await request()
            assert 290 < blocked.value.retry_after <= 300
        exchange.assert_awaited_once()
        client._request_locked.assert_not_awaited()
        client._renewal._retry_at = 0
        await asyncio.gather(client.async_renew_credentials(), client.async_renew_credentials())
        assert exchange.await_count == 2
        client_schedule = client.renewal_diagnostics()["next_eligible_at"]
        assert client_schedule is not None
        await client.async_close()
        fresh = NinecliClient(account.parent, http, expected_uid=UID, renewal_profile="faster")
        fresh._request_locked = AsyncMock(return_value={})
        await fresh.async_get_status("two")
        assert exchange.await_count == 2
        assert fresh.renewal_diagnostics()["next_eligible_at"] == client_schedule
        await fresh.async_close()


async def test_early_refusal_waits_without_counting_as_expired(account, monkeypatch):
    _valid_for(account, 9)
    refusal = NinebotError(ErrorKind.SERVICE)
    refusal.observe_response(200, {"error": {"upstream_code": 90002}})
    exchange = AsyncMock(side_effect=refusal)
    monkeypatch.setattr(passport, "_exchange", exchange)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID, renewal_profile="faster")
        client._request_locked = AsyncMock(return_value={})
        await client.async_get_status("one")
        deferred = client.renewal_diagnostics()["next_eligible_at"]
        await client.async_set_renewal_profile("slower")
        await client.async_set_renewal_profile("faster")
        assert client.renewal_diagnostics()["next_eligible_at"] == deferred
        client._renewal._retry_at = 0
        await client.async_get_status("two")
        assert client._renewal._check_at > time.time() + 23 * 3600
        snapshot = client.renewal_diagnostics()
        assert snapshot["schedule"] == "scheduled"
        assert datetime.fromisoformat(snapshot["next_eligible_at"]).timestamp() == int(
            client._renewal._check_at
        )
        assert client._renewal._rejections == 0
        exchange.assert_awaited_once()
        await client.async_close()


async def test_early_timeout_allows_only_safe_reads_until_rejection(account, monkeypatch):
    _valid_for(account, 7.5)
    exchange = AsyncMock(side_effect=NinebotError(ErrorKind.CONNECTION))
    monkeypatch.setattr(passport, "_exchange", exchange)
    expired = NinebotAuthError()
    expired.observe_response(401, {"error": {"code": "token_expired"}})
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID)
        client._request_locked = AsyncMock(side_effect=[{}, {}, expired])
        await client.async_get_status("one")
        await client.async_get_battery("two")
        with pytest.raises(NinebotError):
            await client._request("POST", "/synthetic")
        with pytest.raises(NinebotError):
            await client.async_get_status("one")
        with pytest.raises(NinebotError):
            await client.async_get_status("two")
        assert client._request_locked.await_count == 3
        exchange.assert_awaited_once()
        await client.async_close()


async def test_account_or_region_mismatch_sends_no_credentials(account, monkeypatch):
    exchange = AsyncMock()
    monkeypatch.setattr(passport, "_exchange", exchange)
    async with aiohttp.ClientSession() as http:
        with pytest.raises(NinebotAuthError):
            await passport.SessionRenewal(account.parent, "foreign", http).ensure(AsyncMock())
        account.write_text(json.dumps({**json.loads(account.read_bytes()), "region": "other"}))
        unsupported = passport.SessionRenewal(account.parent, UID, http)
        await unsupported.ensure(AsyncMock())
        with pytest.raises(NinebotError) as refused:
            await unsupported.ensure(AsyncMock(), manual=True)
        assert refused.value.kind == ErrorKind.PLATFORM
        with pytest.raises(NinebotAuthError):
            await unsupported.ensure(AsyncMock(), expired=True)
    exchange.assert_not_awaited()


@pytest.mark.parametrize("replaced", [False, True])
async def test_cancelled_request_finishes_rotation_but_respects_new_login(
    account, monkeypatch, replaced
):
    entered, release = asyncio.Event(), asyncio.Event()

    async def rotate(*args):
        entered.set()
        await release.wait()
        return ROTATED

    monkeypatch.setattr(passport, "_exchange", rotate)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID)
        client._request_locked = AsyncMock()
        pending = asyncio.create_task(client.async_get_status("one"))
        await asyncio.wait_for(entered.wait(), 3)
        pending.cancel()
        if replaced:
            account.write_text(
                json.dumps(
                    {
                        **json.loads(account.read_bytes()),
                        **ROTATED,
                        "access_token": "synthetic-other",
                    }
                )
            )
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await pending
        client._request_locked.assert_not_awaited()
        await client.async_close()
    expected = "synthetic-other" if replaced else "synthetic-new"
    assert json.loads(account.read_bytes())["access_token"] == expected
    assert not list(account.parent.glob(".renew-*"))


async def test_separate_outcomes_survive_reload_without_additional_requests(
    hass, entry, account, monkeypatch
):
    new_expiry = int(time.time()) + 30 * 86400
    exchange = AsyncMock(
        side_effect=[
            ROTATED,
            {**ROTATED, "accessTokenValidity": new_expiry * 1000},
            NinebotError(ErrorKind.CONNECTION),
        ]
    )
    monkeypatch.setattr(passport, "_exchange", exchange)
    history = await RenewalHistory.async_load(hass, entry.entry_id)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(account.parent, http, expected_uid=UID, renewal_history=history)
        client._request_locked = AsyncMock(return_value={})
        await client.async_get_status("one")
        auto = client.renewal_diagnostics()["automatic"]
        assert auto["result"] == "success"
        client._renewal._rotated_at -= 61
        await client.async_renew_credentials()
        snapshot = client.renewal_diagnostics()
        assert snapshot["automatic"] == auto
        assert snapshot["manual"]["previous_expires_at"] == auto["renewed_expires_at"]
        assert snapshot["manual"]["renewed_expires_at"] == snapshot["current_expires_at"]
        assert (
            snapshot["next_eligible_at"]
            == datetime.fromtimestamp(new_expiry - 8 * 86400, UTC).isoformat()
        )
        assert exchange.await_count == 2
        client._request_locked.assert_awaited_once()
        client._renewal._rotated_at -= 61
        with pytest.raises(NinebotError):
            await client.async_renew_credentials()
        assert exchange.await_count == 3
        await client.async_close()
    prior = (await RenewalHistory.async_load(hass, entry.entry_id)).snapshot()
    assert prior["automatic"] == auto
    assert prior["manual"]["result"] == "temporary_failure"
    assert prior["manual"]["last_success_at"] == snapshot["manual"]["attempted_at"]
    assert prior["current_expires_at"] is prior["next_eligible_at"] is None
    assert "synthetic" not in json.dumps(await renewal_store(hass, entry.entry_id).async_load())
    assert (await RenewalHistory.async_load(hass, "second")).snapshot()["automatic"] is None


async def test_diagnostic_write_failure_does_not_replay_renewal(account, monkeypatch):
    store = AsyncMock()
    store.async_save.side_effect = OSError("synthetic")
    exchange = AsyncMock(return_value=ROTATED)
    monkeypatch.setattr(passport, "_exchange", exchange)
    async with aiohttp.ClientSession() as http:
        renewal = passport.SessionRenewal(account.parent, UID, http, history=RenewalHistory(store))
        await renewal.ensure(AsyncMock())
        await renewal.ensure(AsyncMock())
        assert renewal.diagnostics()["storage_ok"] is False
        assert renewal.diagnostics()["automatic"]["result"] == "success"
        exchange.assert_awaited_once()


async def test_damaged_diagnostics_do_not_block_account_startup(hass, monkeypatch):
    from custom_components.ninebot import renewal_history

    store = AsyncMock()
    monkeypatch.setattr(renewal_history, "renewal_store", lambda *_: store)
    store.async_load.side_effect = OSError("unreadable")
    snapshot = (await RenewalHistory.async_load(hass, "synthetic")).snapshot()
    assert not snapshot["storage_ok"] and snapshot["automatic"] is None
    store.async_load.side_effect = None
    store.async_load.return_value = {
        "automatic": {"attempted_at": time.time(), "result": ["invalid"]},
        "manual": {"attempted_at": time.time(), "result": "success", "token": "never-report"},
    }
    recovered = (await RenewalHistory.async_load(hass, "synthetic")).snapshot()
    assert recovered["automatic"] is None and recovered["manual"]["result"] == "success"
    assert "never-report" not in json.dumps(recovered)
    store.async_save.assert_not_called()
