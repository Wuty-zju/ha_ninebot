"""The installed monthly charge receipt keeps missing consumption distinct from zero."""

from datetime import UTC, datetime, timedelta

from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml


async def test_home_charging_report_keeps_zero_and_withholds_incomplete_cost(hass):
    path = "blueprints/script/ninebot/home_charging_estimate.yaml"
    config = BLUEPRINT_SCHEMA(await hass.async_add_executor_job(load_yaml, path))
    actions = next(step["then"] for step in config["sequence"] if "if" in step)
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
