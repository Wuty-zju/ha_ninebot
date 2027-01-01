"""Charging power fallback estimated from user-rated battery parameters."""

from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from custom_components.ninebot.charging_power import (
    ChargingPower,
    charging_power,
    remaining_seconds,
)
from custom_components.ninebot.demand import ConsumerContext, Need, entity_context, polling_demand
from custom_components.ninebot.models import (
    BatteryInfo,
    Freshness,
    VehicleProfile,
    VehicleSnapshot,
    VehicleStatus,
)


def snapshot(*, status=None, battery=None):
    return VehicleSnapshot(
        VehicleProfile("vehicle", "name", "model"),
        status=status or VehicleStatus(),
        battery=battery or BatteryInfo(),
    )


@pytest.mark.parametrize("raw", [310.0, 0.0])
def test_fresh_api_power_wins_including_a_reported_zero(raw):
    result = charging_power(
        snapshot(battery=BatteryInfo(charging_power_raw=raw)),
        None,
        battery_fresh=True,
        status_fresh=False,
    )
    assert result == ChargingPower(raw, "api")


def test_stale_api_power_is_ignored_and_fresh_status_is_estimated():
    result = charging_power(
        snapshot(
            status=VehicleStatus(battery=50, charging=True, charge_remaining="1:00"),
            battery=BatteryInfo(charging_power_raw=999.0),
        ),
        1.44,
        battery_fresh=False,
        status_fresh=True,
    )
    assert result.source == "estimated"
    assert result.watts == pytest.approx(720)
    assert result.reason is None
    assert result.time_source == "status.remain_charge_time"


@pytest.mark.parametrize(
    "status_fresh,charging",
    [(False, True), (True, None), (True, False)],
)
def test_charging_must_be_fresh_and_confirmed_without_api_power(status_fresh, charging):
    result = charging_power(
        snapshot(status=VehicleStatus(battery=50, charging=charging, charge_remaining="1:00")),
        1.44,
        battery_fresh=True,
        status_fresh=status_fresh,
    )
    assert result == ChargingPower(None, "unknown", "charging_not_confirmed")


@pytest.mark.parametrize("nominal", [None, 0, 0.0, -1, "invalid", True, float("nan")])
def test_missing_or_invalid_rated_energy_does_not_estimate(nominal):
    result = charging_power(
        snapshot(status=VehicleStatus(battery=50, charging=True, charge_remaining="1:00")),
        nominal,
        battery_fresh=True,
        status_fresh=True,
    )
    assert result == ChargingPower(None, "unknown", "rated_energy_missing")


@pytest.mark.parametrize("soc", [None, 100, 101, True, "invalid"])
def test_missing_full_or_invalid_soc_does_not_estimate(soc):
    result = charging_power(
        snapshot(status=VehicleStatus(battery=soc, charging=True, charge_remaining="1:00")),
        1.44,
        battery_fresh=True,
        status_fresh=True,
    )
    assert result == ChargingPower(None, "unknown", "soc_missing_or_full")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1:00", 3600),
        ("01:02:03", 3723),
        ("1：30", 5400),
        ("  2:00  ", 7200),
        ("1小时30分钟", 5400),
        ("1小时 30分 30秒", 5430),
        ("1h 30m 15s", 5415),
        ("2.5h", 9000),
        ("90 minutes", 5400),
        ("45秒", 45),
    ],
)
def test_remaining_seconds_accepts_explicit_durations(raw, expected):
    assert remaining_seconds(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        None,
        3600,
        "",
        "   ",
        "120",
        "0:00",
        "1:60",
        "1:00:60",
        "2 hours 60 minutes",
        "1 minute 60 seconds",
        "0 seconds",
        "1 hour 30",
        "1x",
        "9" * 129,
    ],
)
def test_remaining_seconds_rejects_ambiguous_or_nonpositive_values(raw):
    assert remaining_seconds(raw) is None


def test_status_time_is_preferred_over_battery_time():
    result = charging_power(
        snapshot(
            status=VehicleStatus(battery=50, charging=True, charge_remaining="1:00"),
            battery=BatteryInfo(observations={"charging": True, "remain_charge_time": "0:30"}),
        ),
        1.44,
        battery_fresh=True,
        status_fresh=True,
    )
    assert result.source == "estimated"
    assert result.watts == pytest.approx(720)
    assert result.time_source == "status.remain_charge_time"


@pytest.mark.parametrize(
    "observations",
    [
        {"remain_charge_time": "1:00"},
        {"charging": True, "remain_charge_time": "1:00"},
        {"charging": "1", "remain_charge_time": "1:00"},
    ],
)
def test_battery_time_supplies_estimate_when_status_time_is_missing(observations):
    result = charging_power(
        snapshot(
            status=VehicleStatus(battery=50, charging=True, charge_remaining=None),
            battery=BatteryInfo(observations=observations),
        ),
        1.44,
        battery_fresh=True,
        status_fresh=True,
    )
    assert result.source == "estimated"
    assert result.watts == pytest.approx(720)
    assert result.time_source == "battery.remain_charge_time"


def test_battery_time_from_an_earlier_charging_session_is_ignored():
    result = charging_power(
        snapshot(
            status=VehicleStatus(battery=50, charging=True, charge_remaining=None),
            battery=BatteryInfo(observations={"charging": False, "remain_charge_time": "1:00"}),
        ),
        1.44,
        battery_fresh=True,
        status_fresh=True,
    )
    assert result == ChargingPower(None, "unknown", "remaining_time_missing_or_invalid")


def test_stale_battery_time_is_not_used_for_estimation():
    result = charging_power(
        snapshot(
            status=VehicleStatus(battery=50, charging=True, charge_remaining=None),
            battery=BatteryInfo(observations={"remain_charge_time": "1:00"}),
        ),
        1.44,
        battery_fresh=False,
        status_fresh=True,
    )
    assert result == ChargingPower(None, "unknown", "remaining_time_missing_or_invalid")


def test_estimate_converts_rated_energy_remaining_soc_and_duration():
    result = charging_power(
        snapshot(status=VehicleStatus(battery=25, charging=True, charge_remaining="2:00")),
        1.44,
        battery_fresh=False,
        status_fresh=True,
    )
    # 1.44 kWh * (100 - 25) / 100 over two hours is 540 W.
    assert result.source == "estimated"
    assert result.watts == pytest.approx(540)
    assert result.reason is None
    assert result.time_source == "status.remain_charge_time"


def test_estimate_honors_the_api_upper_bound_without_clipping():
    at_limit = charging_power(
        snapshot(status=VehicleStatus(battery=0, charging=True, charge_remaining="1h")),
        100.0,
        battery_fresh=False,
        status_fresh=True,
    )
    assert at_limit.source == "estimated"
    assert at_limit.watts == pytest.approx(100_000)

    above_limit = charging_power(
        snapshot(status=VehicleStatus(battery=0, charging=True, charge_remaining="1h")),
        101.0,
        battery_fresh=False,
        status_fresh=True,
    )
    assert above_limit == ChargingPower(None, "unknown", "estimate_out_of_range")


def test_estimated_power_demand_requires_both_status_and_battery_reads():
    estimated = entity_context(
        "vehicle", "sensor", "charging_power_raw", "battery", estimate_power=True
    )
    plain = entity_context("vehicle", "sensor", "charging_power_raw", "battery")
    assert estimated == ConsumerContext("vehicle", Need.CHARGING_POWER)
    assert plain == ConsumerContext("vehicle", Need.BATTERY)

    now = datetime(2026, 10, 4, tzinfo=UTC)
    fresh = Freshness(attempted_at=now, succeeded_at=now)
    current = VehicleSnapshot(
        VehicleProfile("vehicle", "name", "model"),
        status_freshness=fresh,
        battery_freshness=fresh,
        travel_freshness=fresh,
    )
    estimated_demand = polling_demand(current, [estimated], now=now)
    assert estimated_demand.groups == {"status", "battery"}
    assert "entity_charging_power" in estimated_demand.reasons
    assert polling_demand(current, [plain], now=now).groups == {"battery"}


@pytest.mark.usefixtures("enable_custom_integrations")
async def test_power_sensor_estimates_from_configured_battery_when_api_value_is_missing(
    hass, entry, app_client
):
    from custom_components.ninebot.const import CONF_ESTIMATION
    from custom_components.ninebot.sensor import SENSORS, NinebotSensor

    hass.config_entries.async_update_entry(entry, options={CONF_ESTIMATION: True})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.models.configure("SyntheticSN", {"voltage": 72, "capacity": 20})
    coordinator = entry.runtime_data.coordinator
    original = coordinator.data["SyntheticSN"]
    coordinator.data["SyntheticSN"] = replace(
        original,
        status=replace(original.status, battery=50, charging=True, charge_remaining="1:00"),
        battery=replace(original.battery, charging_power_raw=None, observations={}),
    )
    sensor = NinebotSensor(
        entry,
        "SyntheticSN",
        next(description for description in SENSORS if description.key == "charging_power_raw"),
    )

    def fresh(sn, group):
        return sn == "SyntheticSN" and group == "status"

    with patch.object(coordinator, "fresh", side_effect=fresh):
        assert sensor.available
        assert sensor.native_value == pytest.approx(720)
        assert sensor.suggested_display_precision == 1
        assert sensor.extra_state_attributes == {
            "power_source": "estimated",
            "time_source": "status.remain_charge_time",
        }
        coordinator.data["SyntheticSN"] = replace(
            coordinator.data["SyntheticSN"],
            status=replace(coordinator.data["SyntheticSN"].status, charging=False),
        )
        assert not sensor.available
        assert sensor.native_value is None
        assert sensor.extra_state_attributes == {
            "power_source": "unknown",
            "power_reason": "charging_not_confirmed",
        }
