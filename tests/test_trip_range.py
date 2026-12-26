"""The departure automation must distinguish insufficient and missing range."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
import voluptuous as vol
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.script import Script
from homeassistant.util.yaml import load_yaml, substitute

from custom_components.ninebot.services import COMPARE_TRIP_RANGE_SCHEMA


def test_comparison_requires_distinct_devices_and_finite_distances():
    for devices in ([], ["a"], ["a", "a"], ["", "b"], list("abcdef"), "ab"):
        with pytest.raises(vol.Invalid):
            COMPARE_TRIP_RANGE_SCHEMA({"device_id": devices, "distance_km": 10})
    for value in (True, -1, float("nan"), float("inf")):
        with pytest.raises(vol.Invalid):
            COMPARE_TRIP_RANGE_SCHEMA({"device_id": ["a", "b"], "distance_km": value})


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_departure_choices_use_authorized_local_status_in_selection_order(
    hass, entry, app_client, freezer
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

    async def status(sn, value):
        app_client.async_get_status.return_value = {
            "precise_estimate_mileage": value,
            "estimate_mileage": 130,
            "ai_estimate_mileage": 120,
        }
        await co._group(sn, "status", force=True)
        app_client.reset_mock()

    async def compare(context=None):
        return await hass.services.async_call(
            "ninebot",
            "compare_trip_range",
            {"device_id": [b, a], "distance_km": 24, "reserve_km": 8},
            blocking=True,
            return_response=True,
            context=context,
        )

    blueprint = BLUEPRINT_SCHEMA(
        await hass.async_add_executor_job(
            load_yaml, "blueprints/automation/ninebot/trip_range.yaml"
        )
    )
    choices = ("within_range", "short", "unknown")
    config = substitute(
        blueprint,
        {
            "vehicles": [b, a],
            "distance": 24,
            "reserve": 8,
            "check_on": [{"trigger": "time", "at": "07:30:00"}],
            **{key: [{"event": f"test_{key}"}] for key in choices},
        },
    )
    script = Script(hass, cv.SCRIPT_SCHEMA(config["actions"]), "Departure", "automation")
    events = []
    for key in choices:
        hass.bus.async_listen(f"test_{key}", events.append)

    async def check_branch(expected):
        await script.async_run(context=Context())
        await hass.async_block_till_done()
        assert [event.event_type for event in events] == [f"test_{expected}"]
        events.clear()
        assert not app_client.mock_calls

    await status(serials[0], 0)
    await status(serials[1], 32)
    result = await compare()
    assert result["known_count"] == 2 and result["within_count"] == 1
    assert result["any_within_range"] is True
    assert [(row["device_id"], row["margin_km"]) for row in result["vehicles"]] == [
        (b, 0),
        (a, -32),
    ]
    await check_branch("within_range")
    await status(serials[1], 31.9)
    await check_branch("short")
    await status(serials[0], None)
    missing = await compare()
    assert missing["any_within_range"] is None
    assert missing["known_count"] == 1 and missing["vehicles"][1]["state"] == "not_reported"
    await check_branch("unknown")
    freezer.tick(timedelta(seconds=co.polling.max_age("status") + 1))
    await status(serials[0], 40)
    partial = await compare()
    assert partial["vehicles"][0]["state"] == "stale"
    assert partial["vehicles"][0]["margin_km"] is None
    assert partial["any_within_range"] is True and partial["known_count"] == 1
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
    assert not app_client.mock_calls
