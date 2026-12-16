import json
from unittest.mock import patch

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.ninebot.diagnostics import async_get_config_entry_diagnostics

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


def current_id(hass, row):
    """Registry entries are immutable snapshots; user-requested ID migration keeps the UID."""
    value = er.async_get(hass).async_get_entity_id(row.domain, row.platform, row.unique_id)
    assert value is not None
    return value


@pytest.mark.parametrize(
    "profile", [None, "invalid", [], "very_fast", "faster", "balanced", "slower", "very_slow"]
)
async def test_polling_profile_is_initialized_once_and_keeps_user_choice(
    hass, entry, app_client, profile
):
    options = {"poll_interval": 37, "enable_coordinates": False, "polling_profile": profile}
    hass.config_entries.async_update_entry(entry, options=options)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    expected = profile if isinstance(profile, str) and profile != "invalid" else "balanced"
    assert entry.options["polling_profile"] == expected
    assert entry.options["enable_coordinates"] is False
    if expected == profile:
        assert dict(entry.options) == options
    else:
        assert "poll_interval" not in entry.options
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "polling_profile": "slower"}
    )
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options["polling_profile"] == "slower"
    assert entry.runtime_data.coordinator.polling.name == "slower"


async def test_manual_auth_failure_updates_entities_and_starts_ui_reauth(hass, entry, app_client):
    from homeassistant.exceptions import ConfigEntryAuthFailed

    from custom_components.ninebot.exceptions import NinebotAuthError

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    battery = registry.async_get_entity_id("sensor", "ninebot", "SyntheticSN_battery")
    assert hass.states.get(battery).state == "80.0"
    app_client.async_get_status.side_effect = NinebotAuthError()
    with patch.object(entry, "async_start_reauth") as reauth:
        with pytest.raises(ConfigEntryAuthFailed):
            await entry.runtime_data.coordinator.async_refresh_vehicle("SyntheticSN")
        # Another listener may observe the very same rejected wire request.
        coordinator = entry.runtime_data.coordinator
        coordinator._manual_auth_failure()
        assert coordinator.update_interval is None
        app_client.reset_mock()
        await coordinator._async_update_data()
        app_client.async_list_vehicles.assert_not_awaited()
        app_client.async_get_status.assert_not_awaited()
        reauth.assert_called_once_with(hass)
    assert hass.states.get(battery).state == "unavailable"


async def test_local_expiry_notifies_ha_without_cloud_poll(hass, entry, app_client, freezer):
    from datetime import UTC, datetime, timedelta

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    now = datetime(2026, 10, 3, 12, tzinfo=UTC)
    freezer.move_to(now)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.coordinator
    co._async_unsub_refresh()
    co.realtime.stop()
    registry = er.async_get(hass)
    battery = registry.async_get_entity_id("sensor", "ninebot", "SyntheticSN_battery")
    app_client.async_get_status.reset_mock()
    later = now + timedelta(seconds=361)
    freezer.move_to(later)
    async_fire_time_changed(hass, later)
    await hass.async_block_till_done()
    assert hass.states.get(battery).state == "unavailable"
    app_client.async_get_status.assert_not_awaited()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert co._validity_cancel is None


async def test_full_setup_physical_values_and_unload(hass, entry, app_client):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    for platform, key, expected in [
        ("sensor", "battery", 80),
        ("sensor", "endurance", 90),
        ("sensor", "bms_voltage", 75.3),
        ("sensor", "batt_temp", 25),
        ("sensor", "month_mileage", 0),
    ]:
        entity_id = registry.async_get_entity_id(platform, "ninebot", f"SyntheticSN_{key}")
        assert entity_id.startswith(f"{platform}.")
        state = hass.states.get(entity_id)
        assert state and float(state.state) == expected
    for key, value in [("charging", "off"), ("power", "on")]:
        entity_id = registry.async_get_entity_id("binary_sensor", "ninebot", f"SyntheticSN_{key}")
        assert hass.states.get(entity_id).state == value
    lock_id = registry.async_get_entity_id("lock", "ninebot", "SyntheticSN_vehicle_lock")
    assert hass.states.get(lock_id).state == "locked"
    cycle_id = registry.async_get_entity_id("sensor", "ninebot", "SyntheticSN_bms_cycles")
    assert hass.states.get(cycle_id).state == "unsupported"
    raw_id = registry.async_get_entity_id("sensor", "ninebot", "SyntheticSN_month_energy_raw")
    assert registry.async_get(raw_id).disabled_by is None
    assert registry.async_get(raw_id).unit_of_measurement == "Wh"
    assert float(hass.states.get(raw_id).state) == 0
    diag = await async_get_config_entry_diagnostics(hass, entry)
    from pathlib import Path

    manifest = Path(__file__).parents[1] / "custom_components/ninebot/manifest.json"
    assert diag["integration_version"] == json.loads(manifest.read_text())["version"]
    serialized = json.dumps(diag)
    for private in (
        "SyntheticSN",
        "fake-account",
        "synthetic-business",
        "latitude",
        "longitude",
        "tokens",
    ):
        assert private not in serialized
    assert await hass.config_entries.async_unload(entry.entry_id)
    app_client.async_close.assert_awaited()


async def test_preserve_valid_legacy_identity_and_remove_obsolete_identity(hass, entry, app_client):
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("ninebot", "SyntheticSN")}
    )
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor",
        "ninebot",
        "ninebot_syntheticsn_battery",
        config_entry=entry,
        device_id=device.id,
        suggested_object_id="custom_battery",
    )
    registry.async_update_entity(old.entity_id, name="My battery")
    deprecated = registry.async_get_or_create(
        "sensor",
        "ninebot",
        "ninebot_syntheticsn_battery_outflow_energy_total",
        config_entry=entry,
        device_id=device.id,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(current_id(hass, old)).state) == 80
    assert registry.async_get(current_id(hass, old)).name == "My battery"
    assert registry.async_get(deprecated.entity_id) is None
    assert registry.async_get_entity_id("sensor", "ninebot", "SyntheticSN_battery") is None


async def test_dynamic_car_and_readonly_refresh(hass, entry, app_client):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.coordinator
    app_client.async_list_vehicles.return_value.append(
        {"wnumber": "AnotherSN", "device_name": "Second"}
    )
    co._next_attempt[("", "profile")] = 0
    await co.async_refresh()
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", "ninebot", "AnotherSN_battery")
    refresh = registry.async_get_entity_id("button", "ninebot", "SyntheticSN_refresh")
    app_client.async_get_status.reset_mock()
    await hass.services.async_call("button", "press", {"entity_id": refresh}, blocking=True)
    app_client.async_get_status.assert_awaited_once_with("SyntheticSN")
    app_client.async_control.assert_not_awaited()


async def test_optional_entities_explicit_models_and_mock_controls(hass, entry, app_client):
    from custom_components.ninebot.button import NinebotButton
    from custom_components.ninebot.device_tracker import NinebotTracker
    from custom_components.ninebot.image import NinebotImage
    from custom_components.ninebot.number import ModelNumber
    from custom_components.ninebot.sensor import RatedEnergySensor

    hass.config_entries.async_update_entry(
        entry,
        options={
            "enable_estimation": True,
            "enable_coordinates": True,
            "enable_controls": True,
            "control_vehicles": ["SyntheticSN"],
        },
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    voltage = ModelNumber(entry, "SyntheticSN", "main_battery_voltage", "voltage", "V", 300)
    capacity = ModelNumber(entry, "SyntheticSN", "battery_capacity", "capacity", "Ah", 500)
    assert voltage.native_value is None
    await voltage.async_set_native_value(72)
    await capacity.async_set_native_value(20)
    assert voltage.native_value == 72
    rated = RatedEnergySensor(entry, "SyntheticSN")
    assert rated.available
    assert rated.native_value == 1.44
    assert rated.extra_state_attributes["measured"] is False
    tracker = NinebotTracker(entry, "SyntheticSN")
    assert tracker.available
    assert tracker.latitude == tracker.longitude == 0
    assert tracker.entity_picture is None
    from dataclasses import replace

    from homeassistant.exceptions import HomeAssistantError

    from custom_components.ninebot.capabilities import (
        CapabilityState,
        ControlCapability,
        VehicleCapabilities,
    )

    bell = NinebotButton(entry, "SyntheticSN", "bell", "bell")
    assert bell.available
    await bell.async_press()
    app_client.async_control.assert_awaited_once_with("SyntheticSN", "bell")
    co = entry.runtime_data.coordinator
    snapshot = co.data["SyntheticSN"]
    co.data["SyntheticSN"] = replace(
        snapshot,
        status=replace(
            snapshot.status,
            capabilities=VehicleCapabilities(
                (
                    ControlCapability(
                        "bell",
                        CapabilityState.ALLOWED,
                        CapabilityState.DENIED,
                    ),
                )
            ),
        ),
    )
    assert not bell.available
    with pytest.raises(HomeAssistantError):
        await bell.async_press()
    app_client.async_control.assert_awaited_once_with("SyntheticSN", "bell")
    image = NinebotImage(entry, "SyntheticSN")
    assert image.image_url is None
    assert image.image_last_updated is None
    assert not image.available


def test_multiple_batteries_need_stable_identity():
    from custom_components.ninebot.adapters import batteries
    from custom_components.ninebot.models import VehicleProfile, VehicleSnapshot
    from custom_components.ninebot.sensor import battery_descriptions

    identified = VehicleSnapshot(
        VehicleProfile("synthetic", "name", "model"),
        battery=batteries(
            {
                "battery_list": [
                    {
                        "sn": "one",
                        "bms_volt": 72,
                        "bat_temp": 25,
                        "have_bms_cycle_support": True,
                        "bms_cycle": 10,
                    },
                    {
                        "sn": "two",
                        "bms_volt": 73,
                        "bat_temp": 26,
                        "have_bms_cycle_support": False,
                        "bms_cycle": 100,
                    },
                ]
            }
        ),
    )
    descriptions = [
        d
        for d in battery_descriptions(identified)
        if d.translation_key in {"bms_voltage", "batt_temp", "bms_cycles"}
    ]
    assert len(descriptions) == 6
    values = [d.value(identified) for d in descriptions]
    assert values == [72, 25, 10, 73, 26, "unsupported"]
    unknown = VehicleSnapshot(identified.profile, battery=batteries({"battery_list": [{}, {}]}))
    assert battery_descriptions(unknown) == []


@pytest.mark.parametrize("invalid", ["missing", "wrong-identity"])
async def test_setup_invalid_session_never_starts_queries(hass, entry, app_client, invalid):
    from unittest.mock import patch

    from homeassistant.exceptions import ConfigEntryAuthFailed

    from custom_components.ninebot import async_setup_entry
    from custom_components.ninebot.exceptions import ErrorKind, NinebotError

    with patch("custom_components.ninebot.session_uid") as read:
        if invalid == "missing":
            read.side_effect = NinebotError(ErrorKind.PROTOCOL)
        else:
            read.return_value = "different-business"
        with pytest.raises(ConfigEntryAuthFailed):
            await async_setup_entry(hass, entry)
    app_client.async_list_vehicles.assert_not_awaited()


async def test_initial_refresh_failure_closes_runtime(hass, entry, app_client):
    from homeassistant.config_entries import ConfigEntryState

    from custom_components.ninebot.exceptions import ErrorKind, NinebotError

    app_client.async_list_vehicles.side_effect = NinebotError(ErrorKind.CONNECTION)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    app_client.async_close.assert_awaited_once()
    assert entry.runtime_data.coordinator._stopping
    assert not entry.runtime_data.coordinator._active


async def test_platform_unload_refusal_leaves_runtime_alive(hass, entry, app_client):
    from unittest.mock import patch

    from custom_components.ninebot import async_unload_entry

    assert await hass.config_entries.async_setup(entry.entry_id)
    app_client.async_close.reset_mock()
    with patch.object(hass.config_entries, "async_unload_platforms", return_value=False):
        assert await async_unload_entry(hass, entry) is False
    app_client.async_close.assert_not_awaited()
    assert not entry.runtime_data.coordinator._stopping


async def test_options_reload_reaps_old_runtime_and_reuses_session_manager(hass, entry, app_client):
    from custom_components.ninebot import manager_for

    assert manager_for(hass) is manager_for(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    old = entry.runtime_data
    hass.config_entries.async_update_entry(
        entry, options={"poll_interval": 240, "enable_coordinates": True}
    )
    await hass.async_block_till_done()
    assert old.coordinator._stopping
    assert old.coordinator._shutdown_task.done()
    assert entry.runtime_data is not old
    assert entry.runtime_data.coordinator.interval == 60
    assert entry.runtime_data.session is old.session


async def test_duplicate_sensor_identities_preserve_values_and_repair(hass, entry, app_client):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.ninebot.entity import NinebotEntity

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("ninebot", "SyntheticSN")}
    )
    registry = er.async_get(hass)
    a = registry.async_get_or_create(
        "sensor", "ninebot", "ninebot_syntheticsn_battery", config_entry=entry, device_id=device.id
    )
    b = registry.async_get_or_create(
        "sensor", "ninebot", "SyntheticSN_battery", config_entry=entry, device_id=device.id
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get(a.entity_id).state) == 80
    assert float(hass.states.get(b.entity_id).state) == 80
    conflict = next(iter(entry.runtime_data.identity_conflicts))
    assert ("ninebot", conflict) in ir.async_get(hass).issues
    assert "SyntheticSN" not in conflict
    registry.async_remove(b.entity_id)
    entity = NinebotEntity(entry, "SyntheticSN", "battery", "sensor", "status")
    assert entity.unique_id == a.unique_id
    assert not entry.runtime_data.identity_conflicts
    assert ("ninebot", conflict) not in ir.async_get(hass).issues


async def test_unknown_lock_state_never_becomes_unlocked(hass, entry, app_client):
    from custom_components.ninebot.lock import NinebotLock

    app_client.async_get_status.return_value = {"loc": {"lock": "invalid"}}
    assert await hass.config_entries.async_setup(entry.entry_id)
    entity = NinebotLock(entry, "SyntheticSN", "vehicle_lock")
    assert entity.is_locked is None


async def test_unmatched_device_keeps_identity_and_repairs_clear_after_confirmed_discovery(
    hass, entry, app_client
):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.ninebot.entity import async_audit_device_identities

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("ninebot", "DifferentLegacySN")},
        name="Scooter",
    )
    old = er.async_get(hass).async_get_or_create(
        "sensor",
        "ninebot",
        "ninebot_differentlegacysn_battery",
        config_entry=entry,
        device_id=device.id,
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    issue_id = next(
        key for key in entry.runtime_data.identity_conflicts if key.startswith("legacy_device_")
    )
    assert ("ninebot", issue_id) in ir.async_get(hass).issues
    assert "DifferentLegacySN" not in issue_id
    assert er.async_get(hass).async_get(old.entity_id).unique_id == old.unique_id
    assert hass.states.get(current_id(hass, old)).state == "unavailable"
    assert er.async_get(hass).async_get_entity_id("sensor", "ninebot", "SyntheticSN_battery")
    # Persistent repairs must clear even if a new runtime has lost its in-memory set.
    entry.runtime_data.identity_conflicts.clear()
    app_client.async_list_vehicles.return_value.append({"wnumber": "DifferentLegacySN"})
    co = entry.runtime_data.coordinator
    co._next_attempt[("", "profile")] = 0
    await co.async_refresh()
    await hass.async_block_till_done()
    async_audit_device_identities(hass, entry)
    assert ("ninebot", issue_id) not in ir.async_get(hass).issues
    assert float(hass.states.get(current_id(hass, old)).state) == 80


async def test_legacy_cycle_entity_recovers_supported_values_without_duplicate(
    hass, entry, app_client
):
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("ninebot", "SyntheticSN")}
    )
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", "ninebot", "SyntheticSN_bms_cycles", config_entry=entry, device_id=device.id
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(current_id(hass, old)).state == "unsupported"
    app_client.async_get_battery.return_value = {
        "battery_list": [{"bms_cycle": 12, "have_bms_cycle_support": True}]
    }
    co = entry.runtime_data.coordinator
    co._next_attempt[("SyntheticSN", "battery")] = 0
    await co.async_refresh()
    await hass.async_block_till_done()
    assert float(hass.states.get(current_id(hass, old)).state) == 12
    assert registry.async_get_entity_id(
        "sensor", "ninebot", "SyntheticSN_bms_cycles"
    ) == current_id(hass, old)
    app_client.async_get_battery.return_value = {"battery_list": [{}, {}]}
    co._next_attempt[("SyntheticSN", "battery")] = 0
    await co.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(current_id(hass, old)).state == "unknown"


async def test_options_preserve_selected_missing_and_removed_vehicle_choices(
    hass, entry, app_client
):
    from dataclasses import replace

    hass.config_entries.async_update_entry(
        entry, options={"control_vehicles": ["SyntheticSN", "MissingSelection"]}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    co = entry.runtime_data.coordinator
    co.data["SyntheticSN"] = replace(co.data["SyntheticSN"], present=False)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    selector = next(
        value for key, value in form["data_schema"].schema.items() if str(key) == "control_vehicles"
    )
    assert selector.config["options"] == [
        {"value": "SyntheticSN", "label": "Scooter"},
        {"value": "MissingSelection", "label": "MissingSelection"},
    ]
    assert not co.controls_enabled("SyntheticSN")


async def test_battery_transitions_preserve_registry_history_and_device_assignment(
    hass, entry, app_client
):
    import hashlib
    from dataclasses import replace

    from custom_components.ninebot.adapters import batteries

    def payload(*pairs):
        return {
            "battery_list": [
                {"sn": identity, "bms_volt": voltage, "bat_temp": 25} for identity, voltage in pairs
            ]
        }

    app_client.async_get_battery.return_value = payload(("pack-a", 72))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.coordinator
    registry = er.async_get(hass)
    primary_id = registry.async_get_entity_id("sensor", "ninebot", "SyntheticSN_bms_voltage")
    original = registry.async_get(primary_id)
    registry.async_update_entity(primary_id, name="My voltage")

    async def update(*pairs):
        co.async_set_updated_data(
            {"SyntheticSN": replace(co.data["SyntheticSN"], battery=batteries(payload(*pairs)))}
        )
        await hass.async_block_till_done()

    await update(("pack-a", 72), ("pack-b", 73))
    assert hass.states.get(primary_id).state == "unknown"
    pack_ids = [
        registry.async_get_entity_id(
            "sensor",
            "ninebot",
            f"SyntheticSN_battery_{hashlib.sha256(identity.encode()).hexdigest()[:12]}_bms_voltage",
        )
        for identity in ("pack-a", "pack-b")
    ]
    assert [float(hass.states.get(eid).state) for eid in pack_ids] == [72, 73]
    assert all(registry.async_get(eid).device_id == original.device_id for eid in pack_ids)
    await update(("pack-b", 74), ("pack-a", 75))
    assert [float(hass.states.get(eid).state) for eid in pack_ids] == [75, 74]
    await update(("pack-b", 76))
    assert float(hass.states.get(primary_id).state) == 76
    assert hass.states.get(pack_ids[0]).state == "unknown"
    assert float(hass.states.get(pack_ids[1]).state) == 76
    assert registry.async_get(primary_id).name == "My voltage"
    assert registry.async_get(primary_id).unique_id == original.unique_id
    assert await hass.config_entries.async_unload(entry.entry_id)
    app_client.async_get_battery.return_value = payload(("pack-b", 76), ("pack-a", 75))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(primary_id).state == "unknown"
    assert registry.async_get(primary_id).name == "My voltage"
    assert [float(hass.states.get(eid).state) for eid in pack_ids] == [75, 76]
    rows = er.async_entries_for_config_entry(registry, entry.entry_id)
    assert len({row.unique_id for row in rows}) == len(rows)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_image_native_cache_tracks_url_changes_not_profile_poll(
    hass, entry, app_client, freezer
):
    from dataclasses import replace
    from datetime import timedelta
    from unittest.mock import AsyncMock

    from homeassistant.components.image import Image, async_get_image
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.ninebot.image import NinebotImage

    registry = er.async_get(hass)
    row = registry.async_get_or_create(
        "image", "ninebot", "SyntheticSN_vehicle_image", config_entry=entry
    )
    app_client.async_list_vehicles.return_value[0]["img_url"] = (
        "https://oms-oss-public.ninebot.com/synthetic-one.png"
    )
    fetch = AsyncMock(
        side_effect=[
            Image(content=b"first", content_type="image/png"),
            Image(content=b"second", content_type="image/png"),
        ]
    )
    with patch.object(NinebotImage, "_async_load_image_from_url", fetch):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        co = entry.runtime_data.coordinator
        image_id = row.entity_id
        first_time = hass.states.get(image_id).state
        assert (await async_get_image(hass, image_id)).content == b"first"
        co._list_freshness = replace(
            co._list_freshness, succeeded_at=co._list_freshness.succeeded_at + timedelta(seconds=60)
        )
        freezer.move_to(co._list_freshness.succeeded_at)
        co.async_set_updated_data(dict(co.data))
        await hass.async_block_till_done()
        assert hass.states.get(image_id).state == first_time
        assert (await async_get_image(hass, image_id)).content == b"first"
        assert fetch.await_count == 1
        old = co.data["SyntheticSN"]
        co.async_set_updated_data(
            {
                "SyntheticSN": replace(
                    old,
                    profile=replace(
                        old.profile,
                        image_url="https://oms-oss-public.ninebot.com/synthetic-two.png",
                    ),
                )
            }
        )
        await hass.async_block_till_done()
        assert hass.states.get(image_id).state != first_time
        assert (await async_get_image(hass, image_id)).content == b"second"
        assert fetch.await_count == 2
        co.async_set_updated_data(
            {"SyntheticSN": replace(old, profile=replace(old.profile, image_url=None))}
        )
        await hass.async_block_till_done()
        assert hass.states.get(image_id).state == "unavailable"
        with pytest.raises(HomeAssistantError):
            await async_get_image(hass, image_id)
        assert fetch.await_count == 2
        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_disabled_battery_and_travel_entities_stop_regular_polling_then_reenable(
    hass, entry, app_client
):
    registry = er.async_get(hass)
    rows = [
        registry.async_get_or_create(
            "sensor",
            "ninebot",
            f"SyntheticSN_{key}",
            config_entry=entry,
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        for key in (
            "bms_voltage",
            "batt_temp",
            "bms_cycles",
            "month_mileage",
            "today_mileage",
            "yesterday_mileage",
            "today_ride_count",
            "yesterday_ride_count",
            "today_ride_duration",
            "yesterday_ride_duration",
            "today_ride_energy",
            "yesterday_ride_energy",
            "month_energy_intensity",
            "last_energy_intensity",
            "last_mileage",
            "last_ride_duration",
            "today_energy_intensity",
            "yesterday_energy_intensity",
            "last_ride_max_speed",
            "last_ride_average_speed",
            "health_score",
            "charging_power_raw",
            "returned_pack_count",
            "emergency_battery",
            "main_battery_type",
            "month_ride_count",
            "month_duration",
            "month_returned_rides",
            "month_list_coverage",
            "last_battery_used_raw",
            "month_energy_raw",
            "last_energy_raw",
            "battery_count_raw",
            "battery_type_raw",
            "main_electricity_raw",
            "root_electricity_raw",
            "charging_protection_raw",
        )
    ]
    for platform, key in (
        ("event", "ride"),
        ("calendar", "ride_calendar"),
        ("binary_sensor", "cycle_support"),
        ("binary_sensor", "battery_find_my_support"),
    ):
        registry.async_get_or_create(
            platform,
            "ninebot",
            f"SyntheticSN_{key}",
            config_entry=entry,
            disabled_by=er.RegistryEntryDisabler.USER,
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.coordinator
    assert co.demand("SyntheticSN").groups == {"status"}
    for group in ("status", "battery", "travel"):
        co._next_attempt[("SyntheticSN", group)] = 0
    app_client.async_get_battery.reset_mock()
    app_client.async_get_travel.reset_mock()
    await co.async_refresh()
    await hass.async_block_till_done()
    app_client.async_get_battery.assert_not_awaited()
    app_client.async_get_travel.assert_not_awaited()
    assert await hass.config_entries.async_unload(entry.entry_id)
    registry.async_update_entity(rows[0].entity_id, disabled_by=None)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.coordinator.demand("SyntheticSN").groups == {"status", "battery"}
    assert float(hass.states.get(current_id(hass, rows[0])).state) == 75.3
    assert (
        registry.async_get(current_id(hass, rows[1])).disabled_by is er.RegistryEntryDisabler.USER
    )
    assert (
        registry.async_get(current_id(hass, rows[2])).disabled_by is er.RegistryEntryDisabler.USER
    )
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_enabled_native_ride_event_keeps_travel_dependency(hass, entry, app_client):
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        "ninebot",
        "SyntheticSN_month_mileage",
        config_entry=entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    event = registry.async_get_or_create("event", "ninebot", "SyntheticSN_ride", config_entry=entry)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(event.entity_id) is not None
    co = entry.runtime_data.coordinator
    assert "travel" in co.demand("SyntheticSN").groups
    assert co.demand("SyntheticSN").last_ride
    co._next_attempt[("SyntheticSN", "travel")] = 0
    app_client.async_get_travel.reset_mock()
    await co.async_refresh()
    await hass.async_block_till_done()
    app_client.async_get_travel.assert_awaited()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_native_gps_tracker_uses_zones_and_removes_coordinates_on_opt_out(
    hass, entry, app_client
):
    from dataclasses import replace

    from custom_components.ninebot.adapters import status

    registry = er.async_get(hass)
    row = registry.async_get_or_create(
        "device_tracker", "ninebot", "SyntheticSN_location", config_entry=entry
    )
    hass.config_entries.async_update_entry(entry, options={"enable_coordinates": True})
    app_client.async_get_status.return_value["loc"].update(
        {"lat": hass.config.latitude, "lon": hass.config.longitude}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(current_id(hass, row))
    assert state.state == "home"
    assert state.attributes["source_type"] == "gps"
    assert state.attributes["latitude"] == hass.config.latitude
    assert state.attributes["longitude"] == hass.config.longitude
    co = entry.runtime_data.coordinator
    original = co.data["SyntheticSN"]
    co.async_set_updated_data(
        {"SyntheticSN": replace(original, status=status({"loc": {"lat": 12.3456, "lon": 45.6789}}))}
    )
    await hass.async_block_till_done()
    state = hass.states.get(current_id(hass, row))
    assert state.state == "not_home"
    assert state.attributes["latitude"] == 12.3456 and state.attributes["longitude"] == 45.6789
    co.async_set_updated_data(
        {"SyntheticSN": replace(original, status=status({"loc": {"lat": 91, "lon": 45.6789}}))}
    )
    await hass.async_block_till_done()
    assert hass.states.get(current_id(hass, row)).state == "unavailable"
    # Actual options reload, not a monkey-patched tracker property.
    hass.config_entries.async_update_entry(entry, options={"enable_coordinates": False})
    await hass.async_block_till_done()
    state = hass.states.get(current_id(hass, row))
    assert state.state == "unavailable"
    assert "latitude" not in state.attributes and "longitude" not in state.attributes
    assert registry.async_get(current_id(hass, row)).unique_id == row.unique_id
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_tracker_uses_standalone_main_battery_without_deprecated_property(
    hass, entry, app_client
):
    from dataclasses import replace

    from custom_components.ninebot.device_tracker import NinebotTracker

    hass.config_entries.async_update_entry(entry, options={"enable_coordinates": True})
    app_client.async_get_battery.return_value["battery_main"] = {"electricity": 25}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)

    def row(platform, key):
        return registry.async_get(
            registry.async_get_entity_id(platform, "ninebot", f"SyntheticSN_{key}")
        )

    tracker = row("device_tracker", "location")
    main = row("sensor", "battery")
    emergency = row("sensor", "emergency_battery")
    assert "battery_level" not in NinebotTracker.__dict__
    state = hass.states.get(tracker.entity_id)
    assert "battery_level" not in state.attributes
    assert state.attributes["source_type"] == "gps"
    assert state.attributes["latitude"] == state.attributes["longitude"] == 0
    assert main.device_id == tracker.device_id
    assert hass.states.get(main.entity_id).attributes["device_class"] == "battery"
    assert float(hass.states.get(main.entity_id).state) == 80
    assert "device_class" not in hass.states.get(emergency.entity_id).attributes
    assert float(hass.states.get(emergency.entity_id).state) == 25
    co = entry.runtime_data.coordinator
    snapshot = co.data["SyntheticSN"]
    co.async_set_updated_data(
        {"SyntheticSN": replace(snapshot, status=replace(snapshot.status, battery=62))}
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(main.entity_id).state) == 62
    assert "battery_level" not in hass.states.get(tracker.entity_id).attributes
    assert registry.async_get(tracker.entity_id).unique_id == tracker.unique_id
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_polling_only_and_noop_updates_reuse_runtime_and_archive(hass, entry, app_client):
    from unittest.mock import patch

    from custom_components.ninebot import async_update_options

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    archive = runtime.coordinator.statistics.archive
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload:
        await async_update_options(hass, entry)
        reload.assert_not_awaited()
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "polling_profile": "faster"}
        )
        await hass.async_block_till_done()
        assert entry.runtime_data is runtime
        assert runtime.coordinator.statistics.archive is archive
        assert runtime.coordinator.interval == 30
        assert runtime.coordinator.update_interval.total_seconds() == 30
        assert runtime.coordinator.polling.name == "faster"
        reload.assert_not_awaited()
        # Authentication changes retain the established reload boundary.
        hass.config_entries.async_update_entry(entry, data={**entry.data, "display_revision": 2})
        await hass.async_block_till_done()
        reload.assert_awaited_once_with(entry.entry_id)


async def test_renew_only_on_committed_save_and_never_on_reload(hass, entry, app_client):
    from custom_components.ninebot.exceptions import NinebotAuthError

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    flow = hass.config_entries.options
    form = await flow.async_init(entry.entry_id)
    defaults = form["data_schema"]({})
    assert defaults["renewal_profile"] == "default"
    assert defaults["renew_credentials_once"] is False
    # A mixed save that reloads the entry must use its replacement client.
    original = entry.runtime_data
    await flow.async_configure(
        form["flow_id"], {"renew_credentials_once": True, "enable_coordinates": True}
    )
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    assert runtime is not original
    app_client.async_renew_credentials.assert_awaited_once()
    app_client.async_renew_credentials.reset_mock()
    form = await flow.async_init(entry.entry_id)
    await flow.async_configure(
        form["flow_id"], {"renew_credentials_once": True, "configure_model": True}
    )
    flow.async_abort(form["flow_id"])
    app_client.async_renew_credentials.assert_not_awaited()
    form = await flow.async_init(entry.entry_id)
    await flow.async_configure(form["flow_id"], {"renew_credentials_once": True})
    await hass.async_block_till_done()
    assert entry.runtime_data is runtime
    assert "renew_credentials_once" not in entry.options
    app_client.async_renew_credentials.assert_awaited_once()
    form = await flow.async_init(entry.entry_id)
    assert form["data_schema"]({})["renew_credentials_once"] is False
    await flow.async_configure(form["flow_id"], {"renewal_profile": "faster"})
    await hass.async_block_till_done()
    assert entry.runtime_data is runtime
    app_client.async_set_renewal_profile.assert_awaited_once_with("faster")
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.options["renewal_profile"] == "faster"
    app_client.async_renew_credentials.assert_awaited_once()
    app_client.async_renew_credentials.side_effect = NinebotAuthError()
    with patch.object(entry, "async_start_reauth") as reauth:
        form = await flow.async_init(entry.entry_id)
        await flow.async_configure(form["flow_id"], {"renew_credentials_once": True})
        await hass.async_block_till_done()
        reauth.assert_called_once()
    assert app_client.async_renew_credentials.await_count == 2


async def test_diagnostics_without_runtime_or_installed_package(hass, entry):
    from importlib.metadata import PackageNotFoundError

    from custom_components.ninebot.renewal_history import renewal_store

    await renewal_store(hass, entry.entry_id).async_save(
        {
            "automatic": {
                "attempted_at": 1800000000,
                "result": "success",
                "secret": "private",
                "renewed_expires_at": {"access": "private"},
            },
            "manual": {"attempted_at": 1800000001, "result": "private"},
            "current_expires_at": 1800000002,
        }
    )
    with patch("custom_components.ninebot.diagnostics.version", side_effect=PackageNotFoundError):
        result = await async_get_config_entry_diagnostics(hass, entry)
    history = result["session_renewal"]
    assert history["automatic"]["result"] == "success"
    assert history["automatic"]["renewed_expires_at"] is None
    assert history["manual"] is history["current_expires_at"] is None
    assert "private" not in json.dumps(history)
    assert result["runtime_available"] is False
    assert result["ninecli_version"] is None
    assert result["entry_state"] == entry.state.value
    assert "vehicles" not in result  # Unknown, not an observed empty vehicle list.
    text = json.dumps(result)
    assert "fake-account" not in text and "synthetic-business" not in text
