"""Charging cards distinguish missing consumption from zero."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import Context, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.script import Script
from homeassistant.helpers.template import Template
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml, substitute


async def test_home_charging_report_keeps_zero_and_withholds_incomplete_cost(hass):
    path = "blueprints/script/ninebot/home_charging_estimate.yaml"
    config = BLUEPRINT_SCHEMA(await hass.async_add_executor_job(load_yaml, path))
    actions = next(
        step["then"]
        for step in config["sequence"]
        if any(action.get("action") == "recorder.get_statistics" for action in step.get("then", []))
    )
    template = Template(
        next(step["variables"]["report"] for step in actions if "variables" in step), hass
    )
    meter = "sensor.charger_energy"
    start = datetime(2026, 11, 1, tzinfo=UTC)
    end = datetime(2026, 12, 1, tzinfo=UTC)
    baseline = start - timedelta(hours=1)
    hours = int((end - baseline).total_seconds() / 3600)

    def read(use, missing=()):
        rows = [
            {"start": (baseline + timedelta(hours=n)).isoformat(), "sum": 5.0 + (use if n else 0)}
            for n in range(hours)
            if n not in missing
        ]
        return template.async_render(
            {
                "window": {"baseline": baseline.isoformat(), "end": end.isoformat()},
                "rows": {"statistics": {meter: rows}},
                "meter": meter,
                "report": {},
                "monetary_meter": None,
                "selected": [],
                "price": 0.62,
                "currency_code": "CNY",
            }
        )

    charged = read(0.28)
    assert charged["recorded_wall_energy_kwh"] == 0.28
    assert charged["estimated_energy_cost"] == 0.1736 and charged["currency"] == "CNY"
    assert read(0)["estimated_energy_cost"] == 0
    for omitted in [(0,), (10,), (hours - 1,)]:
        incomplete = read(0.28, omitted)
        assert incomplete["status"] == "insufficient_statistics"
        assert "estimated_energy_cost" not in incomplete
        assert incomplete["recorded_hourly_buckets"] + 1 == incomplete["expected_hourly_buckets"]


async def test_month_dashboard_reads_each_source_once_and_labels_coverage(hass):
    meter = "sensor.charger_energy"
    reporter = "script.family_charging"
    devices = ["bike_one", "bike_two"]
    clock = datetime(2026, 11, 30, 16, 5, tzinfo=UTC)  # December in Shanghai, November in LA
    zone = ZoneInfo("Asia/Shanghai")
    opening = datetime(2026, 11, 1, tzinfo=zone)
    closing = datetime(2026, 12, 1, tzinfo=zone)
    baseline = opening - timedelta(hours=1)
    scope = "selected_vehicles_only"
    calls = []

    async def blueprint(domain, name, inputs):
        filename = f"blueprints/{domain}/ninebot/{name}.yaml"
        config = BLUEPRINT_SCHEMA(await hass.async_add_executor_job(load_yaml, filename))
        defaults = {
            k: v["default"] for k, v in config["blueprint"]["input"].items() if "default" in v
        }
        return substitute(config, {**defaults, **inputs})

    async def charge_script():
        config = await blueprint(
            "script",
            "home_charging_estimate",
            {"vehicles": devices, "plug": meter, "plug_scope": scope},
        )
        return Script(hass, cv.SCRIPT_SCHEMA(config["sequence"]), "Test home charging", "script")

    async def meter_statistics(call):
        calls.append("meter")
        assert call.data["statistic_ids"] == [meter]
        assert call.data["types"] == ["sum", "state"] and call.data["units"] == {"energy": "kWh"}
        assert dt_util.parse_datetime(call.data["start_time"]) == baseline
        assert dt_util.parse_datetime(call.data["end_time"]) == closing
        rows = []
        for i in range(721):
            t = baseline + timedelta(hours=i)
            if (case == "missing_day" and i and t.day == 15) or (case == "no_opening" and not i):
                continue
            increase = 0 if case == "zero" else 0.42 * i / 720
            reset = case in {"reset", "broken"} and i >= 361
            rows.append(
                {
                    "start": t.isoformat(),
                    "end": (t + timedelta(hours=1)).isoformat(),
                    "state": (0 if reset else 12) + increase,
                    "sum": (0 if reset and case == "broken" else 8) + increase,
                }
            )
        return {"statistics": {meter: rows}}

    async def household(call):
        calls.append("rides")
        assert call.data == {"period": "2026-11", "device_id": devices}
        return {
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
            "time_zone": "Asia/Shanghai",
            "period_closed": True,
            "vehicle_count": 2,
            "totals": {"energy_wh": None if case == "partial_rides" else 300},
            "known_vehicles": {"energy_wh": 1 if case == "partial_rides" else 2},
            "known_subtotals": {"energy_wh": 200 if case == "partial_rides" else 300},
            "metric_basis": {"energy_wh": "server_month_summary"},
        }

    async def run_saved_script(call):
        result = await script.async_run({}, context=call.context)
        return result.service_response

    for domain, name, handler in (
        ("ninebot", "get_household_statistics", household),
        ("recorder", "get_statistics", meter_statistics),
        ("script", "family_charging", run_saved_script),
    ):
        hass.services.async_register(domain, name, handler, supports_response=SupportsResponse.ONLY)
    hass.states.async_set(
        meter,
        "12",
        {"device_class": "energy", "unit_of_measurement": "kWh", "state_class": "total_increasing"},
    )
    hass.states.async_set(reporter, "off")
    entity = await blueprint("template", "home_charging_month", {"report_script": reporter})
    populate = Script(hass, cv.SCRIPT_SCHEMA(entity["actions"]), "Test monthly sensor", "template")
    cards = [
        Template((await hass.async_add_executor_job(load_yaml, path))["content"], hass)
        for path in (
            "examples/home-charging/dashboard.yaml",
            "examples/home-charging/dashboard_zh.yaml",
        )
    ]
    with (
        patch.object(
            dt_util, "now", return_value=clock.astimezone(ZoneInfo("America/Los_Angeles"))
        ),
        patch.object(dt_util, "utcnow", return_value=clock),
    ):
        for case, status, kwh, days, drops in (
            ("complete", "complete", 0.42, 30, 0),
            ("missing_day", "incomplete_hours", None, 29, 0),
            ("shared", "complete", 0.42, 30, 0),
            ("reset", "complete", 0.42, 30, 1),
            ("broken", "counter_discontinuity", None, 30, 1),
            ("no_opening", "missing_baseline", None, 30, 0),
            ("zero", "complete", 0, 30, 0),
            ("partial_rides", "complete", 0.42, 30, 0),
        ):
            calls.clear()
            scope = "shared_or_unknown" if case == "shared" else "selected_vehicles_only"
            script = await charge_script()
            result = await populate.async_run({}, context=Context())
            variables = result.variables
            assert calls == ["meter", "rides"] and variables["valid"] is True
            sensor = entity["sensor"]
            assert Template(sensor["state"], hass).async_render(variables) == "2026-11"
            outlet = Template(sensor["attributes"]["outlet"], hass).async_render(variables)
            assert outlet == {
                "kwh": kwh,
                "scope": scope,
                "status": status,
                "days": days,
                "missing_days": [15] if case == "missing_day" else [],
                "reading_drops": drops,
            }
            rides = Template(sensor["attributes"]["rides"], hass).async_render(variables)
            assert rides["vehicles"] == 2 and rides["covered"] == (
                1 if case == "partial_rides" else 2
            )
            assert rides["wh"] == (None if case == "partial_rides" else 300)
            assert rides["known_wh"] == (200 if case == "partial_rides" else 300)

            hass.states.async_set(
                "sensor.ninebot_home_charging_month",
                "2026-11",
                {"rides": rides, "outlet": outlet, "days": 30},
            )
            en, zh = (card.async_render() for card in cards)
            for rendered in (en, zh):
                assert "2026-11" in rendered and ("0.42 kWh" in rendered) == (kwh == 0.42)
                assert ("300 Wh" in rendered) == (case != "partial_rides")
            if case == "shared":
                assert "Whole plug" in en and "整个插座" in zh
            if case == "missing_day":
                assert "29/30" in zh and "· 15" in zh and "kWh" not in zh
            if case == "reset":
                assert "Observed drops in the meter reading · 1" in en
            if case == "broken":
                assert "累计用电量在月内回退" in zh
            if case == "partial_rides":
                assert "1/2" in zh and "200 Wh" in zh


async def test_charge_card_keeps_soc_when_plug_energy_cannot_be_attributed(hass):
    path = "blueprints/template/ninebot/charge_session.yaml"
    config = BLUEPRINT_SCHEMA(await hass.async_add_executor_job(load_yaml, path))
    assert config["blueprint"]["input"]["dedicated"]["default"] is False
    cards = [
        Template((await hass.async_add_executor_job(load_yaml, file))["content"], hass)
        for file in (
            "examples/home-charging/session.yaml",
            "examples/home-charging/session_zh.yaml",
        )
    ]
    session = {
        "started_at": "2026-12-10T22:00:00+00:00",
        "ended_at": "2026-12-10T22:01:30+00:00",
        "observed_duration_s": 90,
        "start_percent": None,
        "end_percent": 23,
        "change_percentage_points": None,
    }
    for status, energy in (("measured", 0), ("shared_or_unknown", None), ("counter_reset", None)):
        outlet = {
            "status": status,
            "kwh": energy,
            "samples": 3,
            "start_offset_s": 5,
            "end_offset_s": 5,
            "max_gap_s": 40,
        }
        hass.states.async_set(
            "sensor.ninebot_last_charging_session",
            session["ended_at"],
            {"session": session, "outlet": outlet},
        )
        en, zh = (card.async_render() for card in cards)
        for text in (en, zh):
            assert "23%" in text and "None" not in text
            assert ("0 kWh" in text) == (energy == 0)
        if status == "shared_or_unknown":
            assert "Shared" in en and "共用" in zh
        if status == "counter_reset":
            assert "reset" in en and "归零" in zh
