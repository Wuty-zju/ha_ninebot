"""Selected vehicles share one date window and keep independent evidence and access."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.const import CONF_CALENDAR

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
NOW = datetime(2026, 12, 15, 2, tzinfo=UTC)


async def test_native_household_report_weights_paired_rides_and_rechecks_all_vehicles(
    hass, entry, app_client, freezer
):
    freezer.move_to(NOW)
    serials = ("SyntheticFirst", "SyntheticSecond")
    app_client.async_list_vehicles.return_value = [
        {"wnumber": sn, "device_name": "Scooter", "vehicle_name": sn} for sn in serials
    ]
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_CALENDAR: True})
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    co = entry.runtime_data.coordinator
    co.realtime.stop()
    assert co.statistics.available and co.statistics.archive_ready
    reg = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    devices = [next(row.id for row in reg if ("ninebot", sn) in row.identifiers) for sn in serials]
    start = datetime(2026, 10, 14, 4, tzinfo=UTC)
    for sn, distance, chart, energy in zip(serials, (10, 2), (11, 2), (200, 100), strict=True):
        rides = [
            {
                "travel_id": f"{sn}-{day}",
                "start_time": int((start + timedelta(days=day)).timestamp()),
                "end_time": int((start + timedelta(days=day, minutes=10)).timestamp()),
                "duration": 600,
                "mileages": distance,
                "ec": None if day == 1 and sn == serials[1] else energy,
            }
            for day in (0, 1)
        ]
        sample = travel(
            {
                "times": 2,
                "total_mileages": 2 * distance,
                "detail": [0] * 13 + [chart, 2 * distance - chart] + [0] * 16,
                "list": rides,
            },
            "202610",
        )
        assert await co.statistics.archive.async_record_month(sn, sample, NOW - timedelta(days=1))
    app_client.reset_mock()

    async def report(day, *, context=None):
        return await hass.services.async_call(
            "ninebot",
            "get_household_statistics",
            {"device_id": [*devices, devices[0]], "period": day},
            blocking=True,
            return_response=True,
            context=context,
        )

    assert (
        hass.services.supports_response("ninebot", "get_household_statistics")
        is SupportsResponse.ONLY
    )
    with patch.object(co.statistics, "async_view", wraps=co.statistics.async_view) as reader:
        result = await report("2026-10-14")
    assert reader.await_count == 2
    assert [row["device_id"] for row in result["vehicles"]] == devices
    assert result["vehicle_count"] == 2 and result["period_closed"]
    assert all(
        row["last_observed_at"] == (NOW - timedelta(days=1)).isoformat()
        and row["distance_days_by_basis"] == {"server_daily_chart": 1}
        for row in result["vehicles"]
    )
    assert result["totals"] == {
        "distance_km": 13,
        "energy_wh": 300,
        "duration_s": 1200,
        "ride_count": 2,
        "energy_intensity_wh_per_km": 25,
    }
    assert result["energy_intensity_coverage"]["ride_distance_km"] == 12
    assert result["known_vehicles"]["energy_wh"] == 2
    missing = await report("2026-10-15")
    assert missing["totals"]["distance_km"] == 11 and missing["totals"]["energy_wh"] is None
    assert missing["totals"]["energy_intensity_wh_per_km"] is None
    assert missing["vehicles"][0]["measurements"]["energy_wh"] == 200
    assert missing["known_vehicles"]["energy_wh"] == 1
    quiet = await report("2026-10-16")
    assert quiet["totals"]["energy_wh"] == 0 and quiet["totals"]["ride_count"] == 0
    assert quiet["totals"]["energy_intensity_wh_per_km"] is None

    month = await report("2026-10")
    assert month["totals"]["distance_km"] == 24
    assert month["totals"]["energy_wh"] is None
    assert month["vehicles"][0]["known_days"]["energy_wh"] == 30
    with patch.object(co.statistics, "async_view") as unread:
        for period in ("2026-12", "2027-01", "2026-10-01/2026-10-31"):
            with pytest.raises(ServiceValidationError):
                await report(period)
        unread.assert_not_awaited()

    calendars = [
        next(
            e.entity_id
            for e in er.async_entries_for_device(er.async_get(hass), ref)
            if e.platform == "ninebot" and e.domain == "calendar"
        )
        for ref in devices
    ]
    allowed = set(calendars)
    user = SimpleNamespace(
        is_active=True,
        permissions=SimpleNamespace(
            access_all_entities=Mock(return_value=False),
            check_entity=lambda entity, _: entity in allowed,
        ),
    )
    user_context = Context(user_id="household-reader")
    original = co.statistics.async_view

    async def revoke_after_read(sn, months):
        view = await original(sn, months)
        allowed.discard(calendars[0])
        return view

    with (
        patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)),
        patch.object(
            co.statistics, "async_view", AsyncMock(side_effect=revoke_after_read)
        ) as reader,
    ):
        with pytest.raises(Unauthorized):
            await report("2026-10", context=user_context)
        assert reader.await_count == 2
        reader.reset_mock()
        with pytest.raises(Unauthorized):
            await report("2026-10", context=user_context)
        reader.assert_not_awaited()
    assert not app_client.mock_calls
