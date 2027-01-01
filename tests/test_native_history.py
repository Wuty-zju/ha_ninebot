"""Synthetic encrypted peers and credentials only; no actual Ninebot cloud."""

import asyncio
import base64
import gzip
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pytest_socket import enable_socket, socket_allow_hosts

from custom_components.ninebot import adapters
from custom_components.ninebot import history_crypto as crypto
from custom_components.ninebot import native_history as native
from custom_components.ninebot.backend import NinecliBackend
from custom_components.ninebot.client import NinecliClient
from custom_components.ninebot.exceptions import ErrorKind, NinebotAuthError, NinebotError
from custom_components.ninebot.raw import build_record
from custom_components.ninebot.vehicle_cache import BusinessLine

UID = "synthetic-business"


@pytest.fixture(autouse=True)
def loopback_peer_only(socket_enabled):
    """Allow the synthetic localhost peer, while keeping Internet blocked."""
    enable_socket()
    socket_allow_hosts(["127.0.0.1"])


def credentials(directory: Path, uid=UID, token="synthetic-access"):
    directory.mkdir(exist_ok=True)
    (directory / "config.json").write_text(json.dumps({"device_id": "synthetic-device"}))
    (directory / "tokens.json").write_text(json.dumps({"business_uid": uid, "access_token": token}))


async def test_close_drains_native_page_and_rejects_its_late_result(tmp_path, monkeypatch):
    credentials(tmp_path)
    entered, release, stopping = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def page(*args, **kwargs):
        entered.set()
        await release.wait()
        return {"list": []}

    monkeypatch.setattr(native, "request_page", page)
    async with aiohttp.ClientSession() as session:
        client = NinecliClient(tmp_path, session)
        stop = client._stop

        async def observed_stop():
            stopping.set()
            await stop()

        request = asyncio.create_task(
            client.async_get_travel_page("synthetic", "202611", 1, expected_uid=UID)
        )
        await asyncio.wait_for(entered.wait(), 5)
        client._stop = observed_stop
        closing = asyncio.create_task(client.async_close())
        await asyncio.wait_for(stopping.wait(), 5)
        assert not closing.done()
        release.set()
        with pytest.raises(NinebotError) as error:
            await asyncio.wait_for(request, 5)
        assert error.value.kind is ErrorKind.CLOSED
        await asyncio.wait_for(closing, 5)
    assert client._pending == 0 and not client._lock.locked()


@pytest.fixture
def peer_key(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=1024)
    pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    monkeypatch.setattr(crypto, "RSA_PUBLIC_KEY_PEM", pem)
    return key


def unwrap(body, key):
    aes = key.decrypt(base64.b64decode(body["k"]), padding.PKCS1v15())
    plain = crypto._aes_cbc_decrypt(aes, base64.b64decode(body["d"]))
    assert hashlib.md5(plain).hexdigest() == body["h"]
    wrapper = json.loads(plain)
    params = json.loads(crypto.unwrap_response(plain))
    original = {k: v for k, v in params.items() if k != "checkcode"}
    # Independent standard JSON/MD5 comparison; these synthetic values are ASCII.
    assert (
        params["checkcode"]
        == hashlib.md5(json.dumps(original, separators=(",", ":")).encode()).hexdigest().upper()
    )
    assert wrapper["platform"] == 2
    return params, wrapper


def encrypted(response, wrapper):
    plain = json.dumps({"data": crypto.android_b64(json.dumps(response).encode())}).encode()
    key = crypto.derive_key(
        *(wrapper[f"keyData{name}"].encode() for name in ("One", "Two", "Three", "Four"))
    )
    return {"r": base64.b64encode(crypto._aes_cbc_encrypt(key, plain)).decode()}


async def test_real_crypto_pages_are_distinct_bound_and_do_not_write_session(
    tmp_path, peer_key, monkeypatch
):
    credentials(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    seen = []

    async def handle(request):
        params, wrapper = unwrap(await request.json(), peer_key)
        seen.append(params)
        assert request.headers["Business-Type"] == "2"
        assert request.headers["Access_token"] == params["access_token"]
        assert params["uid"] == UID and params["wnumber"] == "synthetic-vehicle"
        return web.json_response(
            encrypted(
                {
                    "code": 0,
                    "data": {"times": 2, "list": [{"travel_id": f"page-{params['page']}"}]},
                },
                wrapper,
            )
        )

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        backend = NinecliBackend(client, expected_uid=UID)
        first = await backend.async_travel_page("synthetic-vehicle", "202610", 1)
        second = await backend.async_travel_page("synthetic-vehicle", "202610", 2)
        assert first.payload["list"] != second.payload["list"]
        assert [r.page for r in (first, second)] == [1, 2]
        assert all(
            r.provider == "native_history" and r.endpoint_version == native.CONTRACT
            for r in (first, second)
        )
        retained = build_record(
            first.endpoint,
            first.payload,
            first.received_at,
            first.query_month,
            backend_version=first.backend_version,
            endpoint_version=first.endpoint_version,
        )
        assert retained.endpoint_version == native.CONTRACT
        await client.async_close()
    assert [x["page"] for x in seen] == ["1", "2"]
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


async def test_only_confirmed_motor_month_uses_the_native_first_page(
    tmp_path, peer_key, monkeypatch
):
    credentials(tmp_path)
    calls = []

    async def handle(request):
        params, wrapper = unwrap(await request.json(), peer_key)
        assert params["uid"] == UID
        calls.append(
            (params["wnumber"], params["month"], params["page"], request.headers["Business-Type"])
        )
        return web.json_response(
            encrypted(
                {
                    "code": 0,
                    "data": {
                        "times": 1,
                        "total_mileages": 12.3,
                        "ec": 400,
                        "duration": 1800,
                        "list": [{"travel_id": "synthetic-ride", "mileages": 12.3}],
                    },
                },
                wrapper,
            )
        )

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        client.vehicle_business_lines = {
            "synthetic-motor": BusinessLine.MOTOR,
            "synthetic-ebike": BusinessLine.EBIKE,
            "synthetic-conflict": BusinessLine.AMBIGUOUS,
        }
        client.async_get_travel = AsyncMock(
            return_value={"times": 0, "total_mileages": 0, "ec": 0, "duration": 0, "list": None}
        )
        backend = NinecliBackend(client, expected_uid=UID)
        result = await backend.async_travel_month("synthetic-motor", "202610")
        assert (result.provider, result.page) == ("native_history", 1)
        assert result.endpoint_version == native.MOTOR_MONTH_CONTRACT
        assert (
            build_record(
                result.endpoint,
                result.payload,
                result.received_at,
                result.query_month,
                backend_version=result.backend_version,
                endpoint_version=result.endpoint_version,
            ).endpoint_version
            == native.MOTOR_MONTH_CONTRACT
        )
        travel = adapters.travel(result.payload, "202610")
        assert (travel.mileage, travel.reported_ride_count, travel.energy_raw) == (12.3, 1, 400)
        assert travel.last_ride is not None and travel.last_ride.ride_id == "synthetic-ride"
        second = await backend.async_travel_page("synthetic-motor", "202610", 2)
        assert (second.page, second.endpoint_version) == (2, result.endpoint_version)
        client.async_get_travel.assert_not_awaited()
        for vehicle in ("synthetic-ebike", "synthetic-conflict", "synthetic-unknown"):
            result = await backend.async_travel_month(vehicle, "202610")
            assert (result.provider, result.page, result.endpoint_version) == (
                "ninecli",
                None,
                None,
            )
            travel = adapters.travel(result.payload, "202610")
            assert travel.mileage == travel.reported_ride_count == 0
        assert client.async_get_travel.await_count == 3
        await client.async_close()
    assert calls == [
        ("synthetic-motor", "202610", "1", "1"),
        ("synthetic-motor", "202610", "2", "1"),
    ]


async def test_motor_detail_uses_one_encrypted_request_and_keeps_serve(
    tmp_path, peer_key, monkeypatch
):
    credentials(tmp_path)
    fixture = Path(__file__).parent / "fixtures/ninecli/0.1.7/trip-detail.json"
    detail = json.loads(fixture.read_text())
    simplified = {"duration": 180, "trail": "0,0,0,0;0.01,0.01,0,0", "is_show_simple_point": True}
    calls = []

    async def handle(request):
        params, wrapper = unwrap(await request.json(), peer_key)
        calls.append((params["wnumber"], params["travel_id"], request.headers["Business-Type"]))
        assert params["uid"] == UID and "month" not in params and "page" not in params
        assert list(params)[-6:] == [
            "vehicle_type",
            "travel_id",
            "current_version",
            "serviceTime",
            "nonce",
            "checkcode",
        ]
        return web.json_response(encrypted({"code": 0, "data": detail}, wrapper))

    app = web.Application()
    app.router.add_post(native.DETAIL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        client.vehicle_business_lines = {
            "synthetic-motor": BusinessLine.MOTOR,
            "synthetic-ebike": BusinessLine.EBIKE,
        }
        client._stop = AsyncMock()
        client.async_get_trip_detail = AsyncMock(return_value=simplified)
        backend = NinecliBackend(client, expected_uid=UID)

        result = await backend.async_trip_detail("synthetic-motor", "synthetic-ride", "202610")
        assert result.payload == detail and result.query_month == "202610"
        assert result.endpoint_version == native.MOTOR_DETAIL_CONTRACT
        assert result.provider == "native_history"
        client.async_get_trip_detail.assert_not_awaited()

        result = await backend.async_trip_detail("synthetic-ebike", "older-ride", "202610")
        assert result.payload == simplified and result.provider == "ninecli"
        client.async_get_trip_detail.assert_awaited_once_with("synthetic-ebike", "older-ride")
        client._stop.assert_not_awaited()
        await client.async_close()
    assert calls == [("synthetic-motor", "synthetic-ride", "1")]


async def test_motor_detail_timeout_releases_account_for_status(tmp_path, monkeypatch):
    credentials(tmp_path)
    detail = AsyncMock(side_effect=TimeoutError)
    monkeypatch.setattr(native, "request_detail", detail)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(tmp_path, http)
        client.vehicle_business_lines["synthetic-motor"] = BusinessLine.MOTOR
        client.async_get_trip_detail = AsyncMock()
        client._request_locked = AsyncMock(return_value={"power": False})
        client._stop = AsyncMock()
        backend = NinecliBackend(client, expected_uid=UID)

        with pytest.raises(NinebotError) as error:
            await backend.async_trip_detail("synthetic-motor", "synthetic-ride", "202610")
        assert error.value.kind is ErrorKind.CONNECTION and error.value.retryable
        client.async_get_trip_detail.assert_not_awaited()
        assert await client.async_get_status_once("synthetic-motor") == {"power": False}
        client._request_locked.assert_awaited_once_with(
            "GET", "/vehicles/synthetic-motor/status", None
        )
        client._stop.assert_not_awaited()
        detail.assert_awaited_once()
        await client.async_close()


@pytest.mark.parametrize(
    ("uid", "region", "fallback"),
    [
        (UID, "unreviewed", True),
        ("foreign-owner", "bj", False),
        ("foreign-owner", "unreviewed", False),
    ],
)
@pytest.mark.parametrize("detail", [False, True])
async def test_motor_history_checks_owner_before_any_request(
    tmp_path, monkeypatch, uid, region, fallback, detail
):
    credentials(tmp_path, uid=uid)
    token_file = tmp_path / "tokens.json"
    token_file.write_text(json.dumps({**json.loads(token_file.read_text()), "region": region}))
    wire = AsyncMock()
    monkeypatch.setattr(native, "request_detail" if detail else "request_page", wire)
    async with aiohttp.ClientSession() as http:
        client = NinecliClient(tmp_path, http)
        client.vehicle_business_lines["synthetic"] = BusinessLine.MOTOR
        serve_read = AsyncMock(return_value={"duration": 180} if detail else {"list": []})
        backend = NinecliBackend(client, expected_uid=UID)
        if detail:
            client.async_get_trip_detail = serve_read
            query = backend.async_trip_detail("synthetic", "synthetic-ride", "202610")
            serve_args = ("synthetic", "synthetic-ride")
        else:
            client.async_get_travel = serve_read
            query = backend.async_travel_month("synthetic", "202610")
            serve_args = ("synthetic", "202610")
        if fallback:
            result = await query
            assert result.provider == "ninecli"
            serve_read.assert_awaited_once_with(*serve_args)
        else:
            with pytest.raises(NinebotAuthError):
                await query
            serve_read.assert_not_awaited()
        await client.async_close()
    wire.assert_not_awaited()


async def test_http401_only_refreshes_via_owner_once(tmp_path, peer_key, monkeypatch):
    from custom_components.ninebot import passport

    credentials(tmp_path)
    path = tmp_path / "tokens.json"
    path.write_text(
        json.dumps(
            {
                **json.loads(path.read_bytes()),
                "accessTokenValidity": "4102444800000",
                "refresh_token": "synthetic-refresh",
            }
        )
    )
    calls = []

    async def handle(request):
        params, wrapper = unwrap(await request.json(), peer_key)
        calls.append(params["access_token"])
        if len(calls) == 1:
            return web.Response(status=401)
        return web.json_response(encrypted({"code": 0, "data": {"times": 0, "list": []}}, wrapper))

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http, expected_uid=UID)
        owner = AsyncMock(
            return_value={
                "access_token": "synthetic-rotated",
                "accessTokenValidity": "4102444800000",
            }
        )
        monkeypatch.setattr(passport, "_exchange", owner)
        await client.async_get_travel_page("synthetic-vehicle", "202610", 1, expected_uid=UID)
        owner.assert_awaited_once_with(http, "synthetic-access", "synthetic-refresh")
        assert json.loads(path.read_bytes())["refresh_token"] == "synthetic-refresh"
        await client.async_close()
    assert calls == ["synthetic-access", "synthetic-rotated"]


@pytest.mark.parametrize("rotation,kind", [(UID, ErrorKind.BUSY), ("foreign", ErrorKind.AUTH)])
async def test_rotated_or_foreign_session_cannot_return_or_refresh(
    tmp_path, peer_key, monkeypatch, rotation, kind
):
    credentials(tmp_path)

    async def handle(request):
        _, wrapper = unwrap(await request.json(), peer_key)
        credentials(tmp_path, uid=rotation, token="changed")
        return web.json_response(encrypted({"code": 0, "data": {"list": []}}, wrapper))

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        client._request_locked = AsyncMock()
        with pytest.raises(NinebotError) as err:
            await client.async_get_travel_page("synthetic-vehicle", "202610", 1, expected_uid=UID)
        assert err.value.kind is kind
        client._request_locked.assert_not_awaited()
        await client.async_close()


async def test_native_and_serve_share_lock_and_lifecycle(tmp_path, peer_key, monkeypatch):
    credentials(tmp_path)
    started = asyncio.Event()
    release = asyncio.Event()

    async def handle(request):
        _, wrapper = unwrap(await request.json(), peer_key)
        started.set()
        await release.wait()
        return web.json_response(encrypted({"code": 0, "data": {"list": []}}, wrapper))

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        client._request_locked = AsyncMock(return_value={})
        task = asyncio.create_task(
            client.async_get_travel_page("synthetic-vehicle", "202610", 1, expected_uid=UID)
        )
        await started.wait()
        status = asyncio.create_task(client.async_get_status_once("synthetic-vehicle"))
        await asyncio.sleep(0)
        client._request_locked.assert_not_awaited()
        release.set()
        await asyncio.gather(task, status)
        client._request_locked.assert_awaited_once()
        await client.async_close()
        with pytest.raises(NinebotError) as err:
            await client.async_get_travel_page("synthetic-vehicle", "202610", 1, expected_uid=UID)
        assert err.value.kind is ErrorKind.CLOSED


@pytest.mark.parametrize("case", ["foreign", "symlink", "large", "invalid", "missing"])
def test_session_reader_fails_closed_without_writes(tmp_path, case):
    credentials(tmp_path)
    file = tmp_path / "tokens.json"
    if case == "foreign":
        credentials(tmp_path, uid="foreign")
    if case == "symlink":
        file.rename(tmp_path / "original.json")
        file.symlink_to(tmp_path / "original.json")
    if case == "large":
        file.write_bytes(b"x" * (native.MAX_SESSION_BYTES + 1))
    if case == "invalid":
        file.write_text("[]")
    if case == "missing":
        file.unlink()
    with pytest.raises(NinebotAuthError):
        native.read_session(tmp_path, UID)


@pytest.mark.parametrize("page", [0, -1, True, 1.5, native.MAX_PAGE + 1])
def test_page_input_and_secret_repr(tmp_path, page):
    credentials(tmp_path)
    session = native.read_session(tmp_path, UID)
    assert "synthetic" not in repr(session)
    with pytest.raises(NinebotError):
        native.validate_page("synthetic-vehicle", "202610", page)


def test_nist_aes_first_block_and_ordered_json():
    # NIST SP800-38A ECB vector: zero IV makes the first CBC block identical.
    key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
    data = bytes.fromhex("6bc1bee22e409f96e93d7e117393172a")
    assert crypto._aes_cbc_encrypt(key, data)[:16].hex() == "3ad77bb40d7a3660a89ecaf32466ef97"
    assert crypto.android_b64(b"hello") == "aGVsbG8=\n"
    inner = crypto.build_inner({"z": "<&>", "a": 1})
    expected = hashlib.md5(b'{"z":"<&>","a":1}').hexdigest().upper()
    assert inner == '{"z":"<&>","a":1,"checkcode":"' + expected + '"}'


@pytest.mark.parametrize("value", [b"{}", b'{"r":"bad!"}', b'{"r":""}', b"[]"])
def test_invalid_wire_is_sanitized(value):
    with pytest.raises(NinebotError) as err:
        native.decode(value, {})
    assert err.value.kind is ErrorKind.PROTOCOL


@pytest.mark.parametrize(
    "status,kind", [(429, ErrorKind.SERVICE), (302, ErrorKind.SERVICE), (500, ErrorKind.SERVICE)]
)
@pytest.mark.parametrize(
    "retry_header,delay",
    [
        ("120", 120),
        (None, 60),
        ("bad", 60),
        ("Sun, 01 Jan 2100 00:00:00 GMT", 900),
        ("-1", 60),
        ("9999", 900),
        ("0", 0),
    ],
)
async def test_transport_errors_never_refresh_or_follow_redirects(
    tmp_path, monkeypatch, status, kind, retry_header, delay
):
    credentials(tmp_path)

    async def handle(request):
        return web.Response(
            status=status,
            headers={
                **({"Retry-After": retry_header} if retry_header is not None else {}),
                "Location": "https://example.invalid/secret",
            },
        )

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        client._request_locked = AsyncMock()
        with pytest.raises(NinebotError) as err:
            await client.async_get_travel_page("synthetic", "202610", 1, expected_uid=UID)
        assert err.value.kind is kind
        if status == 429:
            assert err.value.retry_after == delay
            assert err.value.retryable is False
        client._request_locked.assert_not_awaited()
        await client.async_close()


def test_gzip_decompression_and_plaintext_budgets():
    with pytest.raises(NinebotError):
        native.decode(gzip.compress(b"x" * (native.MAX_RESPONSE_BYTES + 1)), {}, "gzip")
    with pytest.raises(NinebotError):
        native.decode(b"{}", {}, "br")


async def test_gzip_streamed_wire_read_is_complete(tmp_path, peer_key, monkeypatch):
    credentials(tmp_path)

    async def handle(request):
        _, wrapper = unwrap(await request.json(), peer_key)
        wire = gzip.compress(
            json.dumps(encrypted({"code": 0, "data": {"list": []}}, wrapper)).encode()
        )
        response = web.StreamResponse(headers={"Content-Encoding": "gzip"})
        await response.prepare(request)
        for start in range(0, len(wire), 7):
            await response.write(wire[start : start + 7])
            await asyncio.sleep(0)
        await response.write_eof()
        return response

    app = web.Application()
    app.router.add_post(native.TRAVEL_PATH, handle)
    async with TestServer(app) as server, aiohttp.ClientSession() as http:
        monkeypatch.setattr(native, "TRAVEL_BASE", str(server.make_url("/")).rstrip("/"))
        client = NinecliClient(tmp_path, http)
        result = await client.async_get_travel_page("synthetic", "202610", 1, expected_uid=UID)
        assert result == {"list": []}
        await client.async_close()
