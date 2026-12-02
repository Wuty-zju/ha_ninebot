"""Run the monthly goal blueprint through a real HA script and the local archive."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from shutil import copyfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.archive_runtime import ArchiveStatistics
from custom_components.ninebot.statistics_actions import STATISTICS_SCHEMA, async_statistics_query

BLUEPRINT = Path("ninebot/monthly_distance_goal.yaml")
NOW = datetime(2026, 12, 31, 20, tzinfo=UTC)  # Shanghai is already in January.
SERIAL = "SyntheticSN"


@pytest.mark.parametrize(
    ("month_option", "distance", "age_seconds", "status", "remaining"),
    [
        pytest.param("this_month", 42.5, 1800, "observed", 58, id="at-freshness-limit"),
        pytest.param("this_month", 0, 10, "observed", 100.5, id="reported-zero"),
        pytest.param("this_month", None, None, "missing_month", None, id="no-report"),
        pytest.param("this_month", None, 10, "not_reported", None, id="no-distance"),
        pytest.param("this_month", 67.2, 1801, "stale", 33.3, id="stale-current-month"),
        pytest.param(
            "last_month", 72.4, 14401, "pending_month_end_observation", 28.1, id="old-closed-month"
        ),
        pytest.param("last_month", 115.6, 14400, "observed", 0, id="closed-and-over-goal"),
    ],
)
async def test_monthly_goal_script(
    hass, entry, freezer, tmp_path, month_option, distance, age_seconds, status, remaining
):
    freezer.move_to(NOW)
    closed = month_option == "last_month"
    month = "202612" if closed else "202701"
    observed = NOW - timedelta(seconds=age_seconds) if age_seconds is not None else None
    target = tmp_path / "blueprints" / "script" / BLUEPRINT

    def install_blueprint():
        target.parent.mkdir(parents=True)
        copyfile(Path("blueprints") / "script" / BLUEPRINT, target)

    await hass.async_add_executor_job(install_blueprint)
    statistics = ArchiveStatistics(hass, entry.entry_id, "synthetic-month-goal")
    cloud_read = AsyncMock(side_effect=AssertionError("The goal script must read locally"))
    entry.runtime_data = SimpleNamespace(
        coordinator=SimpleNamespace(
            statistics=statistics,
            local_vehicle_available=lambda serial: serial == SERIAL,
            async_query_month=cloud_read,
        )
    )
    entry.mock_state(hass, ConfigEntryState.LOADED)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("ninebot", SERIAL)}
    )
    calls = []
    displayed = []
    inputs = {"vehicle": device.id, "goal_km": 100.5, "month": month_option}

    if closed and status == "observed":

        async def show_report(call):
            displayed.append(call.data["report"])

        hass.services.async_register("test", "show_report", show_report)
        inputs["on_report"] = [{"action": "test.show_report", "data": {"report": "{{ report }}"}}]

    async def query(call):
        calls.append(call.data)
        return await async_statistics_query(hass, call)

    hass.services.async_register(
        "ninebot",
        "get_statistics",
        query,
        schema=STATISTICS_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    await statistics.archive.async_open()
    statistics.archive_ready = True
    try:
        if observed is not None:
            payload = {"ec": 0}
            if distance is not None:
                payload["total_mileages"] = distance
            await statistics.archive.async_record_month(SERIAL, travel(payload, month), observed)
        assert await async_setup_component(
            hass,
            "script",
            {
                "script": {
                    "monthly_goal": {
                        "use_blueprint": {
                            "path": BLUEPRINT.as_posix(),
                            "input": inputs,
                        }
                    }
                }
            },
        )
        result = await hass.services.async_call(
            "script", "monthly_goal", {}, blocking=True, return_response=True
        )
        assert result == {
            "month": month,
            "business_timezone": "Asia/Shanghai",
            "distance_km": distance,
            "goal_km": 100.5,
            "remaining_km": remaining,
            "observed_at": observed.isoformat() if observed is not None else None,
            "status": status,
            "period_closed": closed,
            "observed_after_period_end": closed and status == "observed",
        }
        assert displayed == ([result] if "on_report" in inputs else [])
        assert len(calls) == 1
        assert calls[0]["device_id"] == device.id
        assert calls[0]["start_month"] == calls[0]["end_month"] == month
        assert calls[0]["include_daily"] is calls[0]["refresh"] is False
        cloud_read.assert_not_awaited()
    finally:
        await statistics.async_close()
        entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
