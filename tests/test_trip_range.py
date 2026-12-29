"""The departure automation must distinguish insufficient and missing range."""

import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
import voluptuous as vol
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import Context, ServiceCall, SupportsResponse
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import condition, trigger
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.script import Script
from homeassistant.util.yaml import load_yaml, substitute

from custom_components.ninebot.battery import ChargeThreshold, TripRangeReading
from custom_components.ninebot.ride_departure import RouteOption, route_assignment
from custom_components.ninebot.services import COMPARE_TRIP_RANGE_SCHEMA, trip_range_readings


def test_alternatives_apply_the_reserve_once_per_full_ride():
    choices = [RouteOption(i, km, None) for i, km in enumerate((18, 24, 31, None), 1)]
    reading = TripRangeReading("reported", 31.9, None, None)
    reports = [route.check(reading, 8) for route in choices]
    assert [row["margin_km"] for row in reports] == [5.9, -0.1, -7.1, None]
    assert reports[-1]["state"] == "missing_distance"
    stale = TripRangeReading("stale", None, None, None)
    assert all(r.check(stale, 8)["margin_km"] is None for r in choices)


def test_two_riders_maximize_the_lower_margin_and_do_not_reuse_one_vehicle():
    routes = [RouteOption(1, 18, None), RouteOption(2, 24, None)]

    def available(km):
        return TripRangeReading("reported", km, None, None)

    pair = [("A", available(40)), ("B", available(33))]
    best = route_assignment(routes, pair, 8)
    assert [row["device_id"] for row in best["choices"]] == ["B", "A"]
    assert best["minimum_margin_km"] == 7 and best["tied_count"] == 1
    tied = route_assignment(routes, [("B", available(40)), ("A", available(40))], 8)
    assert tied["tied_count"] == 2 and tied["choices"][0]["device_id"] == "B"
    stale = TripRangeReading("stale", None, None, None)
    unknown = route_assignment(routes, [pair[0], ("C", stale)], 8)
    assert unknown["state"] == "incomplete" and not unknown["choices"]
    other = TripRangeReading("reported", 50, None, ChargeThreshold(59, 1))
    assert route_assignment(routes, [pair[0], ("C", other)], 8)["state"] == "no_match"
    partial = route_assignment(routes, [*pair, ("C", stale)], 8)
    assert partial["choices"] == best["choices"] and partial["has_unconfirmed"]
    assert (
        route_assignment([routes[0], RouteOption(2, None, None)], pair, 8)["state"] == "incomplete"
    )


async def test_assignment_authorizes_duplicates_before_reading_a_shared_vehicle_once(hass):
    call = ServiceCall(hass, "ninebot", "compare_trip_range", {"device_id": ["A", "alias", "B"]})
    primary, alias, other = (Mock() for _ in range(3))
    with (
        patch("custom_components.ninebot.services._trip_vehicle") as authorize,
        patch("custom_components.ninebot.services._trip_range_reading") as read,
    ):
        authorize.side_effect = [(primary, "shared"), Unauthorized()]
        with pytest.raises(Unauthorized):
            trip_range_readings(hass, call, None, deduplicate=True)
        read.assert_not_called()
        authorize.side_effect = [(primary, "shared"), (alias, "shared"), (other, "other")]
        rows = trip_range_readings(hass, call, None, deduplicate=True)
        assert [device for device, _ in rows] == ["A", "B"]
        assert [args.args[0] for args in read.call_args_list] == [primary, other]


def test_comparison_requires_distinct_devices_and_finite_distances():
    for devices in ([], ["a"], ["a", "a"], ["", "b"], list("abcdef"), "ab"):
        with pytest.raises(vol.Invalid):
            COMPARE_TRIP_RANGE_SCHEMA({"device_id": devices, "distance_km": 10})
    for value in (True, -1, float("nan"), float("inf")):
        with pytest.raises(vol.Invalid):
            COMPARE_TRIP_RANGE_SCHEMA({"device_id": ["a", "b"], "distance_km": value})
    for value in (False, -1, 75.5, 101, None):
        with pytest.raises(vol.Invalid):
            COMPARE_TRIP_RANGE_SCHEMA(
                {"device_id": ["a", "b"], "distance_km": 24, "target_percent": value}
            )


@pytest.fixture
async def blueprint(hass):
    return BLUEPRINT_SCHEMA(
        await hass.async_add_executor_job(
            load_yaml, "blueprints/automation/ninebot/trip_range.yaml"
        )
    )


async def test_departure_blueprint_accepts_an_early_calendar_trigger_with_a_filter(hass, blueprint):
    inputs = {
        name: spec["default"]
        for name, spec in blueprint["blueprint"]["input"].items()
        if "default" in spec
    }
    assert inputs["only_when"] == []
    inputs.update(
        vehicles=["a"],
        distance=24,
        check_on=[
            {
                "trigger": "calendar",
                "entity_id": "calendar.commute",
                "event": "start",
                "offset": "-00:30:00",
            }
        ],
        only_when=[
            {
                "condition": "template",
                "value_template": (
                    "{{ not trigger.calendar_event.all_day "
                    "and trigger.calendar_event.summary == 'Ride' }}"
                ),
            }
        ],
    )
    cfg = substitute(blueprint, inputs)
    assert cfg["mode"] == "queued"
    validated = await trigger.async_validate_trigger_config(
        hass, cv.TRIGGER_SCHEMA(cfg["triggers"])
    )
    assert validated[0]["options"]["offset"] == -timedelta(minutes=30)
    allow = await condition.async_conditions_from_config(
        hass, cv.CONDITIONS_SCHEMA(cfg["conditions"]), logging.getLogger(__name__), "Departure"
    )
    for summary, all_day, expected in (
        ("Ride", False, True),
        ("Ride", True, False),
        ("Call", False, False),
    ):
        assert (
            allow({"trigger": {"calendar_event": {"summary": summary, "all_day": all_day}}})
            is expected
        )


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_departure_choices_use_authorized_local_status_in_selection_order(
    hass, entry, app_client, freezer, blueprint
):
    freezer.move_to(datetime(2026, 12, 10, 2, tzinfo=UTC))
    serials = ("TestA", "TestB")
    app_client.async_list_vehicles.return_value = [
        {"wnumber": sn, "device_name": "Scooter", "vehicle_name": "City"} for sn in serials
    ]
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.coordinator
    co.realtime.stop()
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    a, b = [next(d.id for d in devices if ("ninebot", sn) in d.identifiers) for sn in serials]
    assert hass.services.supports_response("ninebot", "compare_trip_range") is SupportsResponse.ONLY

    async def status(sn, value, battery=None):
        app_client.async_get_status.return_value = {
            "dump_energy": battery,
            "precise_estimate_mileage": value,
            "estimate_mileage": 130,
            "ai_estimate_mileage": 120,
        }
        await co._group(sn, "status", force=True)
        app_client.reset_mock()

    async def compare(context=None, **extra):
        return await hass.services.async_call(
            "ninebot",
            "compare_trip_range",
            {"device_id": [b, a], "distance_km": 24, "reserve_km": 8, **extra},
            blocking=True,
            return_response=True,
            context=context,
        )

    choices = ("within_range", "short", "unknown")

    inputs = blueprint["blueprint"]["input"]

    def automation(target, *selected):
        config = substitute(
            blueprint,
            {
                "vehicles": list(selected) or [b, a],
                "only_when": inputs["only_when"]["default"],
                "distance": 24,
                "reserve": 8,
                "target_percent": target,
                "check_on": [{"trigger": "time", "at": "07:30:00"}],
                **{
                    key: [
                        {
                            "event": f"test_{key}",
                            "event_data": {
                                "ready": "{{ ready_device_ids }}",
                                "unknown": "{{ unknown_device_ids }}",
                            },
                        }
                    ]
                    for key in choices
                },
            },
        )
        return Script(
            hass,
            cv.SCRIPT_SCHEMA(config["actions"]),
            "Departure",
            "automation",
            script_mode=config["mode"],
        )

    default = inputs["target_percent"]["default"]
    assert default == 0
    script = automation(default)
    events = []
    for key in choices:
        hass.bus.async_listen(f"test_{key}", events.append)

    async def check_branch(expected, *, ready=(), unknown=()):
        await script.async_run(context=Context())
        await hass.async_block_till_done()
        assert [event.event_type for event in events] == [f"test_{expected}"]
        assert events[0].data["ready"] == list(ready)
        assert events[0].data["unknown"] == list(unknown)
        events.clear()
        assert not app_client.mock_calls

    await status(serials[0], 0)
    await status(serials[1], 32)
    result = await compare()
    assert result["known_count"] == 2 and result["within_count"] == 1
    assert result["any_within_range"] is True
    assert "any_meets_plan" not in result and "battery_soc_percent" not in result["vehicles"][0]
    assert [(row["device_id"], row["margin_km"]) for row in result["vehicles"]] == [
        (b, 0),
        (a, -32),
    ]
    await check_branch("within_range", ready=(b,))
    script = automation(default, b)
    await check_branch("within_range", ready=(b,))
    script = automation(default)
    await status(serials[1], 31.9)
    await check_branch("short")
    await status(serials[0], None)
    missing = await compare()
    assert missing["any_within_range"] is None
    assert missing["known_count"] == 1 and missing["vehicles"][1]["state"] == "not_reported"
    await check_branch("unknown", unknown=(a,))
    freezer.tick(timedelta(seconds=co.polling.max_age("status") + 1))
    await status(serials[0], 40)
    partial = await compare()
    assert partial["vehicles"][0]["state"] == "stale"
    assert partial["vehicles"][0]["margin_km"] is None
    assert partial["any_within_range"] is True and partial["known_count"] == 1
    script = automation(80)
    await check_branch("unknown", unknown=(b, a))
    await status(serials[0], 32, 79.5)
    await status(serials[1], 31.9, 90)
    split = await compare(target_percent=80)
    assert split["any_within_range"] is True and split["any_meets_plan"] is False
    assert split["matching_count"] == 0
    assert [v["remaining_to_target_pp"] for v in split["vehicles"]] == [0, 0.5]
    await check_branch("short")
    await status(serials[0], 32, 80)
    match = await compare(target_percent=80)
    assert match["any_meets_plan"] is True and match["matching_count"] == 1
    single = await hass.services.async_call(
        "ninebot",
        "check_trip_range",
        {"device_id": a, "distance_km": 24, "reserve_km": 8, "target_percent": 80},
        blocking=True,
        return_response=True,
    )
    assert single["meets_plan"] is True and single["battery_soc_percent"] == 80
    assert single["received_at"] == match["vehicles"][1]["received_at"]
    await check_branch("within_range", ready=(a,))
    script = automation(80, a)
    await check_branch("within_range", ready=(a,))
    await status(serials[0], 32)
    assert (await compare(target_percent=80))["any_meets_plan"] is None
    await check_branch("unknown", unknown=(a,))
    await status(serials[0], None, 0)
    await check_branch("short")
    script = automation(80)
    await status(serials[1], 31.9)
    await check_branch("short")
    sensor = next(
        row.entity_id
        for row in er.async_entries_for_device(er.async_get(hass), a)
        if row.translation_key == "endurance"
    )
    user = Mock(is_active=True)
    user.permissions.access_all_entities.return_value = False
    user.permissions.check_entity.side_effect = lambda entity, _: entity != sensor
    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)),
        pytest.raises(Unauthorized),
    ):
        await compare(Context(user_id="restricted"))
    denied = next(
        row.entity_id
        for row in er.async_entries_for_device(er.async_get(hass), b)
        if row.translation_key == "battery" and row.domain == "sensor"
    )
    user.permissions.check_entity.side_effect = lambda entity, _: entity != denied
    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        context = Context(user_id="range-only")
        assert "target_percent" not in await compare(context)
        with pytest.raises(Unauthorized):
            await compare(context, target_percent=80)
    assert not app_client.mock_calls
