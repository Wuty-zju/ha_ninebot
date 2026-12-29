"""Status transitions from existing successful receipts; no extra API polling."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
import voluptuous as vol
from homeassistant.const import EVENT_STATE_CHANGED
from homeassistant.core import Context, State, SupportsResponse
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import entity_registry as er

from custom_components.ninebot.charge_report import measure_outlet
from custom_components.ninebot.demand import Need, entity_context
from custom_components.ninebot.exceptions import ErrorKind, NinebotError
from custom_components.ninebot.services import TRIP_RANGE_SCHEMA
from custom_components.ninebot.trigger import ChargeReadyCursor
from custom_components.ninebot.vehicle_events import (
    EVENT_CHARGE_RECEIPT,
    ChargeSession,
    StatusEventCursor,
    StatusObservation,
)

NOW = datetime(2026, 10, 8, 10, tzinfo=UTC)
SN = "SyntheticSN"


def observation(revision, values=(False, False, True, True), *, seconds=0, epoch=(1, 1)):
    return StatusObservation((*epoch, revision), NOW + timedelta(seconds=seconds), values)


def test_known_transitions_are_batched_and_duplicate_receipts_are_ignored():
    cursor = StatusEventCursor()
    first = observation(1)
    assert not cursor.observe(first, max_gap_s=360)
    second = observation(2, (True, True, False, False), seconds=1)
    assert cursor.observe(second, max_gap_s=360) == (
        "powered_on",
        "charging_started",
        "unlocked",
        "seat_unlocked",
    )
    assert not cursor.observe(second, max_gap_s=360)
    assert cursor.observe(observation(3, seconds=2), max_gap_s=360) == (
        "powered_off",
        "charging_stopped",
        "locked",
        "seat_locked",
    )


def test_late_status_receipts_do_not_repeat_or_interrupt_a_charge():
    cursor = StatusEventCursor()
    start = observation(12, (False, True, True, True), seconds=2)
    stop = observation(13, seconds=3)
    receipts = (observation(10), start, observation(11, seconds=1), start, stop)
    changes = [change for receipt in receipts for change in cursor.observe(receipt, max_gap_s=360)]
    assert changes == ["charging_started", "charging_stopped"]
    assert cursor.completed_charge == (start, stop)
    assert not cursor.observe(stop, max_gap_s=360)
    assert cursor.completed_charge is None


@pytest.mark.parametrize("reset", [None, "ownership", "generation", "gap", "clock"])
def test_failure_reconnection_long_gap_and_clock_reset_establish_silent_baselines(reset):
    cursor = StatusEventCursor()
    cursor.observe(observation(2), max_gap_s=360)
    if reset is None:
        assert not cursor.observe(None, max_gap_s=360)
    sample = observation(
        3,
        (True, True, False, False),
        seconds=361 if reset == "gap" else -1 if reset == "clock" else 1,
        epoch=(1, 2) if reset == "ownership" else (2, 1) if reset == "generation" else (1, 1),
    )
    assert not cursor.observe(sample, max_gap_s=360)


def test_missing_values_are_not_coerced_to_false_or_replayed_when_known_again():
    cursor = StatusEventCursor()
    cursor.observe(observation(1), max_gap_s=360)
    assert not cursor.observe(observation(2, (None, None, None, None)), max_gap_s=360)
    assert not cursor.observe(observation(3, (True, True, False, False)), max_gap_s=360)
    assert cursor.observe(observation(4), max_gap_s=360) == (
        "powered_off",
        "charging_stopped",
        "locked",
        "seat_locked",
    )
    assert entity_context(SN, "event", "vehicle_event", "status").need is Need.STATUS


def test_charge_session_requires_continuous_ownership_freshness_and_known_edges():
    off, on = (False, False, True, True), (False, True, True, True)
    for interruption in (
        None,
        observation(3, (False, None, True, True), seconds=2),
        observation(3, on, seconds=2, epoch=(1, 2)),
        observation(3, on, seconds=900),
    ):
        cursor = StatusEventCursor()
        cursor.observe(observation(1, off), max_gap_s=360)
        cursor.observe(observation(2, on, seconds=1), max_gap_s=360)
        cursor.observe(interruption, max_gap_s=360)
        cursor.observe(observation(4, off, seconds=3), max_gap_s=360)
        assert cursor.completed_charge is None

    cursor = StatusEventCursor()
    cursor.observe(observation(1, on), max_gap_s=360)
    cursor.observe(observation(2, off, seconds=1), max_gap_s=360)
    assert cursor.completed_charge is None
    start = observation(3, on, seconds=2)
    stop = replace(observation(4, off, seconds=5), battery_percent=83)
    cursor.observe(start, max_gap_s=360)
    cursor.observe(stop, max_gap_s=360)
    assert cursor.completed_charge == (start, stop)
    assert cursor.completed_charge[0].battery_percent is None
    cursor.observe(stop, max_gap_s=360)
    assert cursor.completed_charge is None


@pytest.fixture
async def vehicle(hass, entry, app_client, freezer):
    freezer.move_to(NOW)
    app_client.async_get_status.return_value = {
        "pwr": 0,
        "charging": 0,
        "loc": {"lock": 1},
        "barrel_lock_status": 0,
    }
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        identity = er.async_get(hass).async_get_entity_id("event", "ninebot", f"{SN}_vehicle_event")
        assert identity
        yield identity


async def report(hass, entry, app_client, payload):
    app_client.async_get_status.return_value = payload
    co = entry.runtime_data.coordinator
    await co._group(SN, "status", force=True)
    co.async_set_updated_data(dict(co.data))
    await hass.async_block_till_done()


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_departure_check_uses_authorized_fresh_main_battery(hass, entry, app_client, vehicle):
    registry = er.async_get(hass)
    device_id = registry.async_get(vehicle).device_id

    async def check(context=None):
        return await hass.services.async_call(
            "ninebot",
            "check_charge_target",
            {"device_id": device_id, "target_percent": 80},
            blocking=True,
            return_response=True,
            context=context,
        )

    for percent, expected, gap in (
        (0, "below_target", 80),
        (60.5, "below_target", 19.5),
        (80, "target_reached", 0),
    ):
        await report(
            hass, entry, app_client, {"dump_energy": percent, "battery_main": {"electricity": 98}}
        )
        app_client.async_get_status.reset_mock()
        response = await check()
        assert response["state"] == expected and response["remaining_to_target_pp"] == gap
        assert response["battery_soc_percent"] == percent and response["received_at"]
        app_client.async_get_status.assert_not_awaited()

    main = next(
        row.entity_id
        for row in er.async_entries_for_device(registry, device_id)
        if row.platform == "ninebot" and row.translation_key == "battery"
    )
    user = Mock(is_active=True)
    user.permissions.access_all_entities.return_value = False
    context = Context(user_id="read-limited")
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        user.permissions.check_entity.side_effect = lambda entity, _: entity != main
        with pytest.raises(Unauthorized):
            await check(context)
        user.permissions.check_entity.side_effect = lambda entity, _: entity == main
        assert (await check(context))["state"] == "target_reached"
    await report(hass, entry, app_client, {"battery_main": {"electricity": 98}})
    assert (await check())["state"] == "not_reported"
    app_client.async_get_status.side_effect = NinebotError(ErrorKind.CONNECTION)
    await entry.runtime_data.coordinator._group(SN, "status", force=True)
    unavailable = await check()
    assert unavailable["state"] == "unavailable" and unavailable["received_at"] is None


def test_charge_ready_requires_a_continuous_crossing_in_one_vehicle_epoch():
    cursor = ChargeReadyCursor()
    on = (False, True, True, True)
    # An already sufficient first reading, an out-of-order receipt and a dip are not new.
    assert not cursor.observe(observation(2, on), True, 90)
    assert not cursor.observe(observation(1, on), False, 90)
    assert not cursor.observe(observation(3, on), False, 90)
    assert not cursor.observe(observation(4, on), True, 90)
    assert not cursor.observe(observation(5), None, 90)
    assert not cursor.observe(observation(6, on), False, 90)
    assert not cursor.observe(None, None, 90)
    assert not cursor.observe(observation(7, on), True, 90)
    assert not cursor.observe(observation(8, on, epoch=(1, 2)), False, 90)
    assert not cursor.observe(observation(9, on, epoch=(1, 2), seconds=91), True, 90)
    assert not cursor.observe(observation(10, on, epoch=(1, 3)), False, 90)
    assert not cursor.observe(observation(11, on, epoch=(1, 4)), True, 90)


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_native_charge_ready_uses_existing_status_and_fires_once(
    hass, entry, app_client, vehicle
):
    from homeassistant.helpers import trigger
    from homeassistant.helpers.translation import async_get_translations

    device = er.async_get(hass).async_get(vehicle).device_id
    options = {"device_id": device, "distance_km": 24, "reserve_km": 8}
    raw = {"platform": "ninebot.charge_ready", "options": options}
    for invalid in ({"device_id": "missing"}, {"distance_km": 0}, {"target_percent": 101}):
        with pytest.raises(vol.Invalid):
            await trigger.async_validate_trigger_config(
                hass, [{**raw, "options": {**options, **invalid}}]
            )

    config = await trigger.async_validate_trigger_config(hass, [raw])
    assert config[0]["options"]["target_percent"] == 80
    translations = await async_get_translations(hass, "zh-Hans", "triggers", {"ninebot"})
    assert translations["component.ninebot.triggers.charge_ready.name"] == "充电时电量和续航达标"
    fired = []

    async def record(variables, context):
        fired.append(variables["trigger"])

    async def update(km, soc, charging=1):
        app_client.reset_mock()
        await report(
            hass,
            entry,
            app_client,
            {"charging": charging, "dump_energy": soc, "precise_estimate_mileage": km},
        )
        app_client.async_get_status.assert_awaited_once()
        assert not app_client.async_get_battery.called

    remove = await trigger.async_initialize_triggers(
        hass, config, record, "automation", "Departure", Mock()
    )
    assert remove
    try:
        await update(31.9, 79)
        await update(31.9, 80)
        assert not fired
        await update(32, 80)
        assert len(fired) == 1
        assert fired[0]["device_id"] == device and SN not in str(fired)
        assert fired[0]["margin_km"] == 0 and fired[0]["battery_soc_percent"] == 80
        await update(31, 79)
        await update(33, 83)
        assert len(fired) == 1
        await update(33, 83, 0)
        await update(33, 79)
        await update(33, 80)
        assert [row["margin_km"] for row in fired] == [0, 1]
        await update(33, 80, 0)
        await update(33, 79)
        await update(None, 80)
        await update(33, 80)
        assert len(fired) == 2
    finally:
        remove()
    await update(33, 80, 0)
    await update(33, 79)
    await update(33, 80)
    assert len(fired) == 2


def test_trip_range_rejects_invalid_distances():
    data = {"device_id": "synthetic-vehicle", "distance_km": 24.5}
    assert TRIP_RANGE_SCHEMA(data)["reserve_km"] == 0
    for field in ("distance_km", "reserve_km"):
        for value in (True, -0.01, float("nan"), float("inf"), 5001, "broken", None):
            with pytest.raises(vol.Invalid):
                TRIP_RANGE_SCHEMA({**data, field: value})
    with pytest.raises(vol.Invalid):
        TRIP_RANGE_SCHEMA({"device_id": "synthetic-vehicle"})


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_trip_range_uses_only_authorized_precise_status(
    hass, entry, app_client, vehicle, freezer
):
    registry = er.async_get(hass)
    device_id = registry.async_get(vehicle).device_id
    precise_sensor = next(
        row.entity_id
        for row in er.async_entries_for_device(registry, device_id)
        if row.platform == "ninebot" and row.translation_key == "endurance"
    )
    assert hass.services.supports_response("ninebot", "check_trip_range") is SupportsResponse.ONLY

    async def check(distance=24, reserve=8, context=None):
        return await hass.services.async_call(
            "ninebot",
            "check_trip_range",
            {"device_id": device_id, "distance_km": distance, "reserve_km": reserve},
            blocking=True,
            return_response=True,
            context=context,
        )

    other_ranges = {"estimate_mileage": 70, "ai_estimate_mileage": 85}
    await report(hass, entry, app_client, {**other_ranges, "precise_estimate_mileage": 40})
    app_client.reset_mock()
    received = (await check())["received_at"]
    assert received == NOW.isoformat()
    assert await check() == {
        "state": "within_reported_range",
        "distance_km": 24,
        "reserve_km": 8,
        "precise_range_km": 40,
        "margin_km": 8,
        "received_at": received,
        "source": "local_status",
        "source_field": "precise_estimate_mileage",
    }

    user = Mock(is_active=True)
    user.permissions.access_all_entities.return_value = False
    context = Context(user_id="read-limited")
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        user.permissions.check_entity.side_effect = lambda entity, _: entity != precise_sensor
        with pytest.raises(Unauthorized):
            await check(context=context)
        user.permissions.check_entity.side_effect = lambda entity, _: entity == precise_sensor
        assert (await check(context=context))["margin_km"] == 8
        user.is_active = False
        with pytest.raises(Unauthorized):
            await check(context=context)
    assert not app_client.mock_calls

    for value, distance, reserve, state, margin in (
        (0.3, 0.1, 0.2, "within_reported_range", 0),
        (0, 24, 8, "exceeds_reported_range", -32),
        (None, 24, 8, "not_reported", None),
    ):
        await report(hass, entry, app_client, {**other_ranges, "precise_estimate_mileage": value})
        app_client.reset_mock()
        response = await check(distance, reserve)
        assert response["state"] == state
        assert response["precise_range_km"] == value and response["margin_km"] == margin
        assert not app_client.mock_calls

    await report(hass, entry, app_client, {"precise_estimate_mileage": 40})
    coordinator = entry.runtime_data.coordinator
    app_client.async_get_status.side_effect = NinebotError(ErrorKind.CONNECTION)
    await coordinator._group(SN, "status", force=True)
    app_client.reset_mock()
    unavailable = await check()
    assert unavailable["state"] == "unavailable" and unavailable["margin_km"] is None
    freezer.tick(timedelta(seconds=coordinator.polling.max_age("status") + 1))
    stale = await check()
    assert stale["state"] == "stale" and stale["received_at"] == received
    assert stale["precise_range_km"] is None and stale["margin_km"] is None
    assert not app_client.mock_calls


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_real_entity_batches_same_millisecond_transitions_without_extra_queries(
    hass, entry, app_client, vehicle, freezer
):
    identity = vehicle
    initial = hass.states.get(identity)
    assert initial.state == "unknown"
    assert initial.attributes["observation_status"] == "waiting_for_transition"
    events = []
    receipts = []
    remove_receipts = hass.bus.async_listen(EVENT_CHARGE_RECEIPT, receipts.append)
    remove = hass.bus.async_listen(
        EVENT_STATE_CHANGED,
        lambda event: events.append(event) if event.data["entity_id"] == identity else None,
    )
    calls = app_client.async_get_status.await_count
    try:
        await report(
            hass,
            entry,
            app_client,
            {
                "pwr": 1,
                "charging": 1,
                "dump_energy": 0,
                "loc": {"lock": 0},
                "barrel_lock_status": 1,
            },
        )
        first = hass.states.get(identity)
        assert first.attributes["event_type"] == "seat_unlocked"
        assert first.attributes["changes"] == [
            "powered_on",
            "charging_started",
            "unlocked",
            "seat_unlocked",
        ]
        assert first.attributes["summary"] == "Seat unlocked"
        assert first.attributes["source"] == "cloud_status_observation"
        assert first.attributes["observed_at"] == NOW.isoformat()
        co = entry.runtime_data.coordinator
        count = len(events)
        co.async_set_updated_data(dict(co.data))
        await hass.async_block_till_done()
        assert len(events) == count
        freezer.tick(timedelta(seconds=1))
        await report(
            hass,
            entry,
            app_client,
            {
                "pwr": 0,
                "charging": 0,
                "dump_energy": 1.5,
                "loc": {"lock": 1},
                "barrel_lock_status": 0,
            },
        )
        second = hass.states.get(identity)
        assert second.attributes["observation_revision"] > first.attributes["observation_revision"]
        assert second.attributes["changes"] == [
            "powered_off",
            "charging_stopped",
            "locked",
            "seat_locked",
        ]
        assert len(events) == count + 4  # Also true on old Core with an unchanged millisecond.
        assert [receipt.data for receipt in receipts] == [
            {
                "entity_id": identity,
                "started_at": NOW.isoformat(),
                "ended_at": (NOW + timedelta(seconds=1)).isoformat(),
                "observed_duration_s": 1,
                "start_percent": 0,
                "end_percent": 1.5,
                "change_percentage_points": 1.5,
            }
        ]
        assert app_client.async_get_status.await_count == calls + 2
        for forbidden in ("raw", "latitude", "longitude", "track", "account", "token"):
            assert forbidden not in second.attributes
        app_client.async_control.assert_not_awaited()
        app_client.async_get_trip_detail.assert_not_awaited()
    finally:
        remove()
        remove_receipts()


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_failed_read_and_unknown_field_do_not_emit_after_recovery(
    hass, entry, app_client, vehicle
):
    co = entry.runtime_data.coordinator
    app_client.async_get_status.side_effect = NinebotError(ErrorKind.CONNECTION)
    await co._group(SN, "status", force=True)
    co.async_set_updated_data(dict(co.data))
    await hass.async_block_till_done()
    assert co.status_observation(SN) is None
    app_client.async_get_status.side_effect = None
    await report(hass, entry, app_client, {"pwr": 1, "charging": 1, "loc": {"lock": 1}})
    assert hass.states.get(vehicle).state == "unknown"
    await report(hass, entry, app_client, {"pwr": 99, "charging": 99, "loc": {}})
    await report(hass, entry, app_client, {"pwr": 0, "charging": 0, "loc": {"lock": 0}})
    assert hass.states.get(vehicle).state == "unknown"
    # Removing ownership or expiring a successful receipt cannot supply an event.
    co.data[SN] = replace(co.data[SN], present=False)
    assert co.status_observation(SN) is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_reload_restores_last_display_but_does_not_replay_a_transition(
    hass, entry, app_client, vehicle
):
    await report(hass, entry, app_client, {"pwr": 1, "charging": 0, "loc": {"lock": 1}})
    before = hass.states.get(vehicle)
    row_id = er.async_get(hass).async_get(vehicle).id
    assert before.attributes["changes"] == ["powered_on"]
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert er.async_get(hass).async_get(vehicle).id == row_id
    restored = hass.states.get(vehicle)
    assert restored.state == before.state
    assert restored.attributes["observation_revision"] == before.attributes["observation_revision"]
    assert restored.attributes["changes"] == ["powered_on"]


def test_charge_meter_requires_stable_units_real_edges_and_continuous_counter():
    attrs = {"device_class": "energy", "state_class": "total_increasing"}

    def reading(second, value, unit="Wh", reset=None):
        return State(
            "sensor.plug",
            str(value),
            {**attrs, "unit_of_measurement": unit, "last_reset": reset},
            last_updated=NOW + timedelta(seconds=second),
        )

    def measure(*states, duration=90):
        return measure_outlet(states, NOW, NOW + timedelta(seconds=duration))

    first, last = reading(5, 200), reading(85, 242)
    result = measure(reading(-1, 160), first, reading(45, 220), last, reading(91, 260))
    assert result["kwh"] == 0.042 and result["samples"] == 3
    assert result["start_offset_s"] == result["end_offset_s"] == 5
    assert result["max_gap_s"] == 40
    assert measure(first, reading(90, 200))["kwh"] == 0
    assert measure(reading(0, 7.1, "kWh"), reading(90, 7.52, "kWh"))["kwh"] == 0.42
    for invalid, status in (
        (measure(first), "missing_readings"),
        (measure(first, {"state": "220"}, last), "invalid_reading"),
        (measure(reading(-1, 190), reading(60, 200), last), "missing_boundary"),
        (measure(first, reading(30, 210), reading(91, 260)), "missing_boundary"),
        (measure(first, reading(306, 300), duration=310), "reading_gap"),
        (measure(first, reading(30, "unavailable"), last), "invalid_reading"),
        (measure(first, reading(30, 0), last), "counter_reset"),
        (measure(first, reading(85, 242, reset="changed")), "counter_reset"),
        (measure(first, reading(85, 242, "kWh")), "incompatible_meter"),
        (measure(first, last, reading(60, 250)), "clock_conflict"),
    ):
        assert invalid["status"] == status and invalid["kwh"] is None


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_progress_observes_receipts_only_and_never_opens_the_meter(
    hass, entry, app_client, vehicle, freezer
):
    device_id = er.async_get(hass).async_get(vehicle).device_id

    async def current(context=None, **extra):
        return await hass.services.async_call(
            "ninebot",
            "get_charge_report",
            {"device_id": device_id, "current": True, **extra},
            blocking=True,
            return_response=True,
            context=context,
        )

    with patch("custom_components.ninebot.charge_report._outlet") as outlet:
        assert (await current())["status"] == "not_charging"
        await report(hass, entry, app_client, {"charging": 1, "dump_energy": 0})
        start = await current()
        assert start["status"] == "charging"
        assert start["session"]["observed_duration_s"] == 0
        assert start["session"]["start_percent"] == 0
        freezer.tick(timedelta(seconds=45))
        assert await current() == start
        await report(hass, entry, app_client, {"charging": 1, "dump_energy": 3})
        app_client.async_get_status.reset_mock()
        progress = await current()
        assert progress["session"]["observed_duration_s"] == 45
        assert progress["session"]["change_percentage_points"] == 3
        assert progress["battery_soc_percent"] == 3
        assert "ended_at" not in progress["session"]
        assert progress["outlet"]["kwh"] is None
        with pytest.raises(vol.Invalid):
            await current(meter_entity_id="sensor.outlet")
        user = Mock(is_active=True)
        user.permissions.access_all_entities.return_value = False
        user.permissions.check_entity.side_effect = lambda key, _: (
            not key.startswith("binary_sensor.")
        )
        with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
            with pytest.raises(Unauthorized):
                await current(Context(user_id="limited"))
        app_client.async_get_status.assert_not_awaited()
        freezer.tick(timedelta(hours=1))
        assert (await current())["status"] == "unavailable"
        await report(hass, entry, app_client, {"charging": 1, "dump_energy": 30})
        resumed = await current()
        assert resumed["status"] == "start_unobserved"
        assert resumed["session"] is None and resumed["battery_soc_percent"] == 30
        await report(hass, entry, app_client, {"charging": 0})
        assert (await current())["status"] == "not_charging"
        outlet.assert_not_awaited()


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_charge_report_uses_live_pair_and_rechecks_access(
    hass, entry, app_client, vehicle, freezer
):
    device_id = er.async_get(hass).async_get(vehicle).device_id
    meter = "sensor.socket_energy"
    hass.states.async_set(meter, "12")
    request = {"device_id": device_id, "meter_entity_id": meter}

    async def query(context=None, **extra):
        return await hass.services.async_call(
            "ninebot",
            "get_charge_report",
            {**request, **extra},
            blocking=True,
            return_response=True,
            context=context,
        )

    await report(hass, entry, app_client, {"charging": 1, "dump_energy": 20})
    assert (await query())["status"] == "no_complete_session"
    freezer.tick(timedelta(seconds=90))
    await report(hass, entry, app_client, {"charging": 0, "dump_energy": 23})
    app_client.async_get_status.reset_mock()
    user = Mock(is_active=True)
    user.permissions.access_all_entities.return_value = False
    denied = set()
    user.permissions.check_entity.side_effect = lambda key, _: key not in denied
    context = Context(user_id="meter-reader")
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)),
        patch("custom_components.ninebot.charge_report._outlet") as read,
    ):
        shared = await query(context)
        assert shared["session"]["change_percentage_points"] == 3
        assert shared["session"]["observed_duration_s"] == 90
        assert shared["outlet"] == {"status": "shared_or_unknown", "kwh": None}
        assert (await query(ended_at=NOW.isoformat(), dedicated=True))["session"] is None
        denied.add(vehicle)
        with pytest.raises(Unauthorized):
            await query(context, dedicated=True)
        denied.clear()
        read.assert_not_awaited()
        read.return_value = {"status": "measured", "kwh": 0.042}
        measured = await query(context, ended_at=shared["session"]["ended_at"], dedicated=True)
        assert measured["outlet"]["kwh"] == 0.042
        assert read.await_count == 1

        async def revoke(*_):
            denied.add(meter)
            return {"status": "measured", "kwh": 0.042}

        read.side_effect = revoke
        with pytest.raises(Unauthorized):
            await query(context, dedicated=True)
        app_client.async_get_status.assert_not_awaited()

    freezer.tick(timedelta(seconds=1))
    await report(hass, entry, app_client, {"charging": 1})
    assert (await query())["session"] is None
    await report(hass, entry, app_client, {"charging": 99})
    freezer.tick(timedelta(seconds=1))
    await report(hass, entry, app_client, {"charging": 0, "dump_energy": 24})
    assert (await query())["session"] is None


async def test_charge_report_waits_for_recorder_and_only_reads_the_observed_interval():
    from custom_components.ninebot import charge_report

    hass = Mock()
    hass.config.components = set()
    session = ChargeSession(observation(1), observation(2, seconds=90))
    meter = "sensor.plug"
    attrs = {
        "device_class": "energy",
        "state_class": "total_increasing",
        "unit_of_measurement": "Wh",
    }
    first = State(meter, "200", attrs, last_updated=NOW)
    last = State(meter, "242", attrs, last_updated=session.end.received_at)
    recorder = Mock()
    commit = asyncio.get_running_loop().create_future()
    recorder.async_get_commit_future.return_value = commit
    recorder.async_add_executor_job = AsyncMock(side_effect=lambda worker, *args: worker(*args))
    with (
        patch.object(charge_report.dt_util, "utcnow", return_value=NOW + timedelta(minutes=2)),
        patch.object(charge_report, "get_instance", return_value=recorder),
        patch.object(
            charge_report.history, "get_significant_states", return_value={meter: [first, last]}
        ) as read,
    ):

        async def outlet(start, end):
            pair = ChargeSession(observation(1, seconds=start), observation(2, seconds=end))
            return await charge_report._outlet(hass, meter, pair)

        assert (await outlet(90, 0))["status"] == "clock_conflict"
        assert (await outlet(0, 150))["status"] == "clock_conflict"
        assert (await outlet(-86400, 90))["status"] == "window_too_long"
        assert (await outlet(0, 90))["status"] == "recorder_unavailable"
        read.assert_not_called()
        hass.config.components.add("recorder")
        pending = asyncio.create_task(outlet(0, 90))
        await asyncio.sleep(0)
        read.assert_not_called()
        commit.set_result(None)
        assert (await pending)["kwh"] == 0.042
        tick = timedelta(microseconds=1)
        read.assert_called_once_with(
            hass,
            NOW - tick,
            session.end.received_at + tick,
            [meter],
            include_start_time_state=False,
            significant_changes_only=False,
        )
        read.side_effect = OSError("recorder offline")
        assert await outlet(0, 90) == {"status": "recorder_unavailable", "kwh": None}
