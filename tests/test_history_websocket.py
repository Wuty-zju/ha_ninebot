"""Real authenticated HA WebSocket contract, synthetic local archive only."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import attr
import pytest
from homeassistant.core import State
from homeassistant.helpers import device_registry as dr

from custom_components.ninebot import history_websocket as ws
from custom_components.ninebot.adapters import travel
from custom_components.ninebot.const import CONF_COORDINATES
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.recorder_positions import read_positions, timeline
from custom_components.ninebot.ride_archive import ArchiveError, ArchiveFailure
from custom_components.ninebot.travel import merge_detail, parse_ride

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
NOW = datetime(2026, 10, 8, 10, tzinfo=UTC)


def test_position_history_preserves_stationary_observations_and_breaks():
    def state(seconds, value, attributes):
        at = NOW + timedelta(seconds=seconds)
        return State(
            "device_tracker.synthetic", value, attributes, last_changed=at, last_updated=at
        )

    here = {"latitude": 0, "longitude": 1}
    rows = [
        state(0, "home", here),
        state(12, "home", here),
        state(18, "unknown", here),
        state(35, "home", here),
        state(500, "home", here),
    ]
    stamp = NOW.timestamp()
    assert timeline(rows) == [
        [stamp, stamp + 12, 0, 1],
        [stamp + 18, stamp + 18, None, None],
        [stamp + 35, stamp + 35, 0, 1],
        [stamp + 500, stamp + 500, 0, 1],
    ]


def test_recorder_reads_only_observations_since_each_binding(hass):
    left, right = "device_tracker.left", "device_tracker.right"
    recent = NOW + timedelta(seconds=20)
    past = NOW - timedelta(minutes=20)
    end = NOW + timedelta(minutes=1)

    def states(entity):
        return [
            State(entity, "home", {"latitude": 0, "longitude": 1}, last_updated=t, last_changed=t)
            for t in (NOW, recent)
        ]

    with patch(
        "custom_components.ninebot.recorder_positions.history.get_significant_states",
        return_value={left: states(left), right: states(right)},
    ) as read:
        result = read_positions(hass, past, end, {left: NOW, right: recent})
        assert read.call_args.args == (hass, NOW, end, [left, right])
        assert result[left][0][:2] == [NOW.timestamp(), recent.timestamp()]
        assert result[right][0][:2] == [recent.timestamp(), recent.timestamp()]
        assert read_positions(hass, past, NOW, {left: recent}) == {left: []}
        assert read.call_count == 1


async def test_position_history_checks_access_again_after_recorder_read(hass, replay_local):
    device, client, _ = replay_local
    hass.config.components.add("recorder")
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = True
    user.permissions.check_entity.return_value = True
    mutation = None
    rebound = False
    current_entries = ws.er.async_entries_for_device

    def entries(*args):
        return [
            attr.evolve(row, id="1" * 32) if rebound and row.domain == "device_tracker" else row
            for row in current_entries(*args)
        ]

    async def read(_func, _hass, _start, _end, trackers):
        nonlocal rebound
        if mutation == "rebind":
            rebound = True
        if mutation == "revoke":
            user.is_active = False
        return {next(iter(trackers)): [[NOW.timestamp(), NOW.timestamp(), 0, 1]]}

    request = {
        "type": "ninebot/history/positions",
        "device_ids": [device],
        "start_time": NOW.isoformat(),
        "end_time": (NOW + timedelta(minutes=5)).isoformat(),
    }
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)),
        patch.object(ws, "get_instance", return_value=SimpleNamespace(async_add_executor_job=read)),
        patch.object(ws.er, "async_entries_for_device", side_effect=entries),
    ):
        await client.send_json({**request, "id": 1})
        result = (await client.receive_json())["result"]
        assert result["source"] == "recorder"
        assert result["vehicles"][device] == [[NOW.timestamp(), NOW.timestamp(), 0, 1]]
        for mid, change in enumerate(("rebind", "revoke"), 2):
            mutation = change
            await client.send_json({**request, "id": mid})
            denied = await client.receive_json()
            assert denied["error"]["code"] == "unauthorized"
            assert "result" not in denied


async def test_position_history_keeps_other_vehicle_when_tracker_is_disabled(
    hass, entry, app_client, hass_ws_client
):
    app_client.async_list_vehicles.return_value.append(
        {"wnumber": "SecondSyntheticSN", "device_name": "Scooter", "vehicle_name": "Second"}
    )
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_COORDINATES: True})
    first, client, _ = await setup_local(hass, entry, app_client, hass_ws_client)
    second = next(
        device.id
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if ("ninebot", "SecondSyntheticSN") in device.identifiers
    )
    hass.config.components.add("recorder")
    registry = ws.er.async_get(hass)
    tracker = next(
        row
        for row in ws.er.async_entries_for_device(registry, first)
        if row.domain == "device_tracker"
    )
    current_entries = ws.er.async_entries_for_device

    def entries(registry, device):
        return [
            attr.evolve(row, disabled_by=ws.er.RegistryEntryDisabler.USER)
            if device == second and row.domain == "device_tracker"
            else row
            for row in current_entries(registry, device)
        ]

    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = True
    user.permissions.check_entity.return_value = True
    positions = [[NOW.timestamp(), NOW.timestamp(), 0, 1]]
    read = AsyncMock(return_value={tracker.entity_id: positions})
    request = {
        "type": "ninebot/history/positions",
        "start_time": NOW.isoformat(),
        "end_time": (NOW + timedelta(minutes=5)).isoformat(),
    }
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)),
        patch.object(ws, "get_instance", return_value=SimpleNamespace(async_add_executor_job=read)),
        patch.object(ws.er, "async_entries_for_device", side_effect=entries),
    ):
        await client.send_json({**request, "id": 1, "device_ids": [first, second]})
        assert (await client.receive_json())["result"]["vehicles"] == {first: positions, second: []}
        assert set(read.await_args.args[-1]) == {tracker.entity_id}

        await client.send_json({**request, "id": 2, "device_ids": [second]})
        assert (await client.receive_json())["result"]["vehicles"] == {second: []}

        user.permissions.access_all_entities.return_value = False
        await client.send_json({**request, "id": 3, "device_ids": [first, second]})
        denied = await client.receive_json()
        assert denied["error"]["code"] == "unauthorized"
        assert "result" not in denied
        read.assert_awaited_once()


@pytest.fixture(autouse=True)
def clock(freezer, monkeypatch):
    freezer.move_to(NOW)
    monkeypatch.setattr(ws, "DEBOUNCE", 0.01)
    monkeypatch.setattr(ws, "RETRY_DELAYS", (0.01, 0.01))


@pytest.fixture
async def local(hass, entry, app_client, hass_ws_client):
    return await setup_local(hass, entry, app_client, hass_ws_client)


@pytest.fixture
async def replay_local(hass, entry, app_client, hass_ws_client):
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_COORDINATES: True})
    return await setup_local(hass, entry, app_client, hass_ws_client)


async def setup_local(hass, entry, app_client, hass_ws_client):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    app_client.reset_mock()
    device = next(
        row.id
        for row in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if ("ninebot", "SyntheticSN") in row.identifiers
    )
    try:
        client = await hass_ws_client(hass)
    except TypeError:
        client = await hass_ws_client()
    return device, client, entry.runtime_data.coordinator


async def subscribe(client, device, identity=1, **options):
    await client.send_json(
        {"id": identity, "type": "ninebot/history/subscribe", "device_ids": [device], **options}
    )
    return await asyncio.wait_for(client.receive_json(), 5)


async def advance(hass, freezer):
    """Deliver dispatcher callbacks, then advance HA's frozen monotonic timers."""
    await hass.async_block_till_done()
    freezer.tick(timedelta(seconds=1))
    await hass.async_block_till_done()


async def test_real_commit_is_debounced_and_unsubscribe_is_local(
    hass, entry, app_client, local, freezer
):
    device, client, co = local
    assert (await subscribe(client, device))["success"]
    baseline = (await client.receive_json())["event"]
    assert set(baseline) == {"schema_version", "type", "vehicles"}
    assert baseline["type"] == "baseline"
    assert set(baseline["vehicles"][0]) == {"device_id", "selection_version"}
    at = int((NOW - timedelta(minutes=10)).timestamp())
    await co.statistics.async_record(
        "SyntheticSN",
        travel(
            {
                "times": 1,
                "list": [
                    {
                        "travel_id": "synthetic-ride",
                        "start_time": at,
                        "end_time": at + 300,
                        "mileages": 1,
                        "duration": 300,
                    }
                ],
            },
            "202610",
        ),
        NOW + timedelta(seconds=1),
    )
    for _ in range(3):
        co.statistics._notify_change("SyntheticSN", None)
    await advance(hass, freezer)
    event = (await asyncio.wait_for(client.receive_json(), 5))["event"]
    assert event["type"] == "changed"
    assert event["vehicles"][0]["selection_version"] != baseline["vehicles"][0]["selection_version"]
    await client.send_json({"id": 2, "type": "unsubscribe_events", "subscription": 1})
    assert (await client.receive_json())["success"]
    assert not ws.feeds(hass)
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()
    app_client.async_control.assert_not_awaited()


async def test_permissions_before_subscription_and_again_before_delivery(hass, local, freezer):
    device, client, co = local
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = False
    user.permissions.check_entity.return_value = False
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        rejected = await subscribe(client, device)
        assert rejected["error"]["code"] == "unauthorized" and not ws.feeds(hass)
        user.permissions.access_all_entities.return_value = True
        assert (await subscribe(client, device, 2))["success"]
        await client.receive_json()
        user.is_active = False
        co.statistics._notify_change("SyntheticSN", None)
        await advance(hass, freezer)
        closed = (await client.receive_json())["event"]
        assert closed == {"schema_version": 1, "type": "closed", "reason": "denied"}
        assert not ws.feeds(hass)


async def test_permission_is_rechecked_after_version_read(hass, local, monkeypatch):
    device, client, co = local
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = True
    original = co.statistics.archive.async_catalog_version

    async def revoked(sn):
        version = await original(sn)
        user.is_active = False
        return version

    monkeypatch.setattr(co.statistics.archive, "async_catalog_version", revoked)
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        assert (await subscribe(client, device))["error"]["code"] == "unauthorized"
    assert not ws.feeds(hass)


async def test_unload_closes_and_releases_entry_and_connection_callbacks(hass, entry, local):
    device, client, _ = local
    assert (await subscribe(client, device))["success"]
    await client.receive_json()
    feed = next(iter(ws.feeds(hass)))
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert (await client.receive_json())["event"]["type"] == "closed"
    assert feed.closed and not feed.scopes and not feed.listeners and feed.task is None
    assert not ws.feeds(hass)


async def test_narrowed_map_closes_on_removed_accounts_permission_change(hass, entry, replay_local):
    device, client, _ = replay_local
    with patch.object(
        ws, "async_validate_ride_view", return_value=frozenset({entry.entry_id, "other-account"})
    ):
        await client.send_json(
            {
                "id": 1,
                "type": "ninebot/history/subscribe",
                "device_ids": [device],
                "include_track": True,
                "view": "a" * 32,
            }
        )
        assert (await client.receive_json())["success"]
        assert (await client.receive_json())["event"]["type"] == "baseline"
        ws.async_revoke_coordinate_access(hass, "other-account")
        assert (await asyncio.wait_for(client.receive_json(), 5))["event"]["reason"] == "denied"
        assert not ws.feeds(hass)


async def test_socket_close_cancels_pending_authorization_read(hass, local, monkeypatch):
    device, client, co = local
    started = asyncio.Event()

    async def pending(sn):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(co.statistics.archive, "async_catalog_version", pending)
    await client.send_json({"id": 1, "type": "ninebot/history/subscribe", "device_ids": [device]})
    await started.wait()
    await client.close()
    await hass.async_block_till_done()
    assert not ws.feeds(hass)


async def test_archive_busy_retries_without_closing_after_one_failure(
    hass, local, monkeypatch, freezer
):
    device, client, co = local
    assert (await subscribe(client, device))["success"]
    await client.receive_json()
    original = await co.statistics.archive.async_catalog_version("SyntheticSN")
    query = AsyncMock(side_effect=[ArchiveError(ArchiveFailure.BUSY), original])
    monkeypatch.setattr(co.statistics.archive, "async_catalog_version", query)
    co.statistics._notify_change("SyntheticSN", None)
    await advance(hass, freezer)
    await advance(hass, freezer)
    assert (await client.receive_json())["event"]["type"] == "changed"
    assert query.await_count == 2
    assert len(ws.feeds(hass)) == 1


async def test_distinct_devices_and_subscription_capacity_are_bounded(hass, local, monkeypatch):
    device, client, _ = local
    await client.send_json(
        {"id": 1, "type": "ninebot/history/subscribe", "device_ids": [device, device]}
    )
    assert (await client.receive_json())["error"]["code"] == "invalid_format"
    monkeypatch.setattr(ws, "MAX_CONNECTION", 1)
    assert (await subscribe(client, device, 2))["success"]
    await client.receive_json()
    assert (await subscribe(client, device, 3))["error"]["code"] == "invalid_format"
    assert len(ws.feeds(hass)) == 1


async def test_legacy_registry_starts_a_window_when_the_tracker_is_first_observed(
    hass, entry, replay_local
):
    device, _, coordinator = replay_local
    registry = ws.er.async_get(hass)
    source_rows = ws.er.async_entries_for_device(registry, device)
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    rows = [
        attr.evolve(row, created_at=epoch, modified_at=epoch)
        if row.domain == "device_tracker"
        else row
        for row in source_rows
    ]
    later = NOW + timedelta(minutes=5)
    with patch.object(ws.er, "async_entries_for_device", return_value=rows):
        with patch.object(ws.dt_util, "utcnow", return_value=NOW):
            first = ws.tracker_binding(hass, device, entry.entry_id, "SyntheticSN")
        with patch.object(ws.dt_util, "utcnow", return_value=later):
            assert first is not None and first.since == NOW
            assert ws.tracker_binding(hass, device, entry.entry_id, "SyntheticSN") == first
            coordinator._ownership["SyntheticSN"] = coordinator._ownership.get("SyntheticSN", 0) + 1
            replacement = ws.tracker_binding(hass, device, entry.entry_id, "SyntheticSN")
            assert replacement is not None and replacement.since == later


async def test_replay_subscription_drops_cached_positions_when_tracker_is_replaced(
    hass, replay_local
):
    device, client, _ = replay_local
    assert (await subscribe(client, device, include_track=True))["success"]
    assert (await client.receive_json())["event"]["type"] == "baseline"
    feed = next(iter(ws.feeds(hass)))
    bound = feed.scopes[0].tracker
    assert bound is not None
    with patch.object(
        ws,
        "tracker_binding",
        return_value=ws.TrackerBinding(
            bound.entity_id, "new-registry-id", bound.unique_id, bound.since
        ),
    ):
        await feed.recheck_access()
    event = (await client.receive_json())["event"]
    assert feed.closed and event == {"schema_version": 1, "type": "closed", "reason": "denied"}


@pytest.mark.parametrize("notify", [True, False])
async def test_replay_access_revocation_checks_quiet_archive_without_reading_it(
    hass, replay_local, monkeypatch, freezer, notify
):
    device, client, co = replay_local
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = False
    tracker_allowed = True
    user.permissions.check_entity.side_effect = lambda entity, _: (
        entity.startswith("calendar.") or (tracker_allowed and entity.startswith("device_tracker."))
    )
    catalog = AsyncMock(wraps=co.statistics.archive.async_catalog_version)
    monkeypatch.setattr(co.statistics.archive, "async_catalog_version", catalog)
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        assert (await subscribe(client, device, include_track=True))["success"]
        assert (await client.receive_json())["event"]["type"] == "baseline"
        feed = next(iter(ws.feeds(hass)))
        if not notify:
            freezer.tick(timedelta(seconds=ws.ACCESS_INTERVAL + 0.1))
            await hass.async_block_till_done()
            assert not feed.closed and feed.access_timer is not None and feed.access_task is None
        tracker_allowed = False
        if notify:
            hass.bus.async_fire(ws.EVENT_USER_UPDATED, {"user_id": feed.context.user_id})
            await hass.async_block_till_done()
        else:
            freezer.tick(timedelta(seconds=ws.ACCESS_INTERVAL + 0.1))
            await hass.async_block_till_done()
        closed = (await asyncio.wait_for(client.receive_json(), 5))["event"]
        assert closed == {"schema_version": 1, "type": "closed", "reason": "denied"}
        assert feed.closed and feed.access_timer is None and feed.access_task is None
        catalog.assert_awaited_once_with("SyntheticSN")
        assert (await subscribe(client, device, 2, include_track=True))["error"][
            "code"
        ] == "unauthorized"
        assert (await subscribe(client, device, 3))["success"]


async def test_coordinate_option_change_retires_replay_and_hides_vehicle(hass, entry, replay_local):
    device, client, _ = replay_local
    await client.send_json({"id": 1, "type": "ninebot/history/vehicles"})
    result = (await client.receive_json())["result"]
    assert result["more_available"] is False
    (row,) = result["vehicles"]
    assert row == {"account_id": entry.entry_id, "device_id": device, "label": row["label"]}
    assert not {"fake-account", "SyntheticSN", "synthetic-business"}.intersection(
        row["label"].split()
    )
    assert (await subscribe(client, device, 2, include_track=True))["success"]
    await client.receive_json()
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_COORDINATES: False}
    )
    closed = (await asyncio.wait_for(client.receive_json(), 5))["event"]
    assert closed == {"schema_version": 1, "type": "closed", "reason": "denied"}
    await hass.async_block_till_done()
    await client.send_json({"id": 3, "type": "ninebot/history/vehicles"})
    assert (await client.receive_json())["result"] == {"vehicles": [], "more_available": False}


async def test_favorite_reopens_exact_local_ride_with_current_access(
    hass, entry, replay_local, app_client
):
    device, client, co = replay_local
    at = int((NOW - timedelta(minutes=10)).timestamp())
    await co.statistics.async_record(
        "SyntheticSN",
        travel(
            {
                "times": 1,
                "list": [
                    {
                        "travel_id": "saved-favorite",
                        "start_time": at,
                        "end_time": at + 300,
                        "mileages": 1,
                        "duration": 300,
                        "ec": 0,
                    }
                ],
            },
            "202610",
        ),
        NOW + timedelta(seconds=1),
    )
    request = {
        "type": "ninebot/history/ride_summary",
        "account_id": entry.entry_id,
        "device_id": device,
        "query_month": "202610",
        "ride_id": "saved-favorite",
    }

    async def read(identity, **overrides):
        await client.send_json({**request, **overrides, "id": identity})
        return await asyncio.wait_for(client.receive_json(), 5)

    row = (await read(1))["result"]["ride"]
    assert row["device_id"] == device and row["energy_wh"] == 0
    assert row["detail_saved"] is False and "track" not in row
    assert (await read(2, query_month="202609"))["result"]["ride"] is None
    assert (await read(3, account_id="other-account"))["error"]["code"] == "unauthorized"
    with patch.object(ws, "async_check_history_access", side_effect=ws.Unauthorized):
        assert (await read(4))["error"]["code"] == "unauthorized"
    assert not app_client.mock_calls


async def test_portable_file_uses_local_membership_and_rechecks_access(replay_local, app_client):
    device, client, co = replay_local
    archive = co.statistics.archive
    arrived = NOW + timedelta(seconds=2)
    source = {
        "travel_id": "offline-ride",
        "mileages": 1.2,
        "duration": 300,
        "ec": 0,
        "start_time": int(NOW.timestamp()) - 300,
        "end_time": int(NOW.timestamp()),
    }
    month = travel({"times": 1, "list": [source]}, "202610")
    assert await archive.async_record_month("SyntheticSN", month, NOW + timedelta(seconds=1))
    raw = {**source, "trail": "121,30,1,0;122,31,2,0", "is_show_simple_point": True}
    detail = merge_detail(month.rides[0], parse_ride(raw, "202610", source=Endpoint.TRIP_DETAIL))
    await archive.async_record_detail(
        "SyntheticSN",
        detail,
        arrived,
        raw=build_record(Endpoint.TRIP_DETAIL, raw, arrived, "202610", backend_version="0.1.7"),
    )
    ref = {"device_id": device, "ride_id": "offline-ride", "query_month": "202610"}

    async def request(identity, **overrides):
        await client.send_json(
            {
                "id": identity,
                "type": "ninebot/history/export_selection",
                "rides": [ref],
                **overrides,
            }
        )
        return await asyncio.wait_for(client.receive_json(), 5)

    with patch.object(ws, "async_portable_geometry", side_effect=AssertionError):
        assert (await request(1))["result"]["rides"] == [
            {"distance_m": 1200, "duration_s": 300, "energy_wh": 0}
        ]
    assert (await request(2, include_track=True))["result"]["rides"][0]["geometry"] == {
        "kind": "server_simplified",
        "total": 2,
        "points": [[0, 30, 121], [1, 31, 122]],
    }
    assert (await request(3, rides=[{**ref, "query_month": "202609"}]))["success"] is False
    with patch.object(ws, "check_user_history_access", side_effect=[None, ws.Unauthorized]):
        assert (await request(4, include_track=True))["error"]["code"] == "unauthorized"
    assert not app_client.mock_calls


async def test_portable_track_requires_one_authorized_complete_geometry_across_pages():
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.ninebot import portable_rides as portable

    def page(version, trail, **changes):
        ride = parse_ride({"trail": trail}, "202610", source=Endpoint.TRIP_DETAIL)
        return (
            SimpleNamespace(
                ride=replace(ride, track_quality=replace(ride.track_quality, **changes)),
                local_payload_faults=(),
                geometry_version=version,
            ),
            None,
        )

    async def export(*pages, current=lambda: True):
        with patch.object(portable, "cached_detail", AsyncMock(side_effect=pages)):
            return await portable.async_portable_geometry(Mock(), "car", "ride", "202610", current)

    first = page("original", "121,30,1,0", raw_point_count=2, valid_point_count=2)
    later = page("new", "122,31,1,0", raw_point_count=2, valid_point_count=2)
    with patch.object(portable, "MAX_TRACK_POINTS", 1):
        with pytest.raises(HomeAssistantError, match="incomplete or changed"):
            await export(first, later)
        with pytest.raises(HomeAssistantError, match="detail changed"):
            await export(first, later, current=Mock(side_effect=[True, False]))
    with pytest.raises(portable.PortableTrackTooLarge):
        await export(page("long", "121,30,1,0", raw_point_count=5001))
    with pytest.raises(HomeAssistantError, match="could not be verified"):
        await export(page("partial", "121,30,1,0", scan_complete=False))
    with pytest.raises(HomeAssistantError, match="coverage changed"):
        await export(first)
    assert await export(page("missing", "", raw_point_count=None)) is None
