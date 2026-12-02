"""Real isolated response Actions, bounded periods and no implicit polling."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.compat import validation as vol
from custom_components.ninebot.models import Freshness
from custom_components.ninebot.statistics_actions import (
    month_ride_records,
    months_between,
    receipt_window,
    riding_days,
    statistics_receipt,
    statistics_response,
    weekly_energy_comparison,
)
from custom_components.ninebot.statistics_export import IMPORT_SCHEMA
from custom_components.ninebot.statistics_store import TravelStatisticsStore

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")
NOW = datetime(2026, 10, 7, 4, tzinfo=UTC)


@pytest.fixture
async def statistics_device(hass, entry, app_client, freezer):
    freezer.move_to(NOW)
    app_client.async_get_travel.return_value = {
        "total_mileages": 14.8,
        "ec": 340,
        "times": 2,
        "duration": 2671,
        "detail": [0] * 5 + [14.8] + [0] * 25,
        "list": [
            {
                "travel_id": "observed-one",
                "mileages": 14.8,
                "ec": 340,
                "start_time_format": "2026-10-06 19:00:00",
                "end_time_format": "2026-10-06 19:44:31",
                "duration": 2671,
            }
        ],
    }
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entry.runtime_data.coordinator.realtime.stop()
        yield next(
            device.id
            for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
            if ("ninebot", "SyntheticSN") in device.identifiers
        )


async def call(hass, device, **data):
    return await hass.services.async_call(
        "ninebot",
        "get_statistics",
        {"device_id": device, "start_month": "202609", "end_month": "202610", **data},
        blocking=True,
        return_response=True,
    )


async def test_month_records_reject_cross_months_periods_and_cloud_refresh(
    hass, statistics_device, app_client
):
    app_client.async_get_travel.reset_mock()
    for extra in (
        {"start_month": "202609", "end_month": "202610"},
        {"period": "yesterday"},
        {"start_month": "202610", "end_month": "202610", "refresh": True},
    ):
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "ninebot",
                "get_statistics",
                {"device_id": statistics_device, "include_ride_records": True, **extra},
                blocking=True,
                return_response=True,
            )
    app_client.async_get_travel.assert_not_awaited()


async def test_cached_series_sources_real_zero_gaps_and_read_only_current_state(
    hass, entry, app_client, statistics_device
):
    assert hass.services.supports_response("ninebot", "get_statistics") is SupportsResponse.ONLY
    co = entry.runtime_data.coordinator
    current = co.data["SyntheticSN"]
    app_client.async_get_travel.reset_mock()
    result = await call(hass, statistics_device)
    assert len(result["months"]) == 2 and len(result["days"]) == 37
    assert result["scope"]["month_count"] == 2
    assert result["summary"]["distance_km"] is None
    assert result["summary"]["missing_months"] == ["202609"]
    assert result["months"][1]["energy_intensity_wh_per_km"] == pytest.approx(340 / 14.8)
    yesterday = result["days"][-2]
    assert yesterday["date"] == "2026-10-06" and yesterday["distance_km"] == 14.8
    assert yesterday["energy_wh"] is yesterday["ride_count"] is None
    assert yesterday["availability"]["ride_count"] == "incomplete_month_list"
    assert result["days"][-1]["distance_km"] == 0
    assert result["days"][0]["distance_km"] is None
    assert not result["months"][1]["observed_after_period_end"]
    assert result["query"] == {"refresh_requested": False, "max_month_queries": 0}
    encoded = json.dumps(result, allow_nan=False)
    assert len(encoded.encode()) < 256 * 1024
    assert not any(
        private in encoded
        for private in ("SyntheticSN", "password", "token", "latitude", "trail", "ride_id")
    )
    assert co.data["SyntheticSN"] is current
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()
    app_client.async_control.assert_not_awaited()


async def test_month_totals_use_receipts_without_loading_individual_rides(
    hass, entry, statistics_device
):
    statistics = entry.runtime_data.coordinator.statistics
    months = ("202608", "202609", "202610")
    sn = "SyntheticSN"
    # This zero month has no original list receipt. Its totals are still reported.
    await statistics.archive.async_record_month(
        sn, travel({"times": 0, "total_mileages": 0, "list": []}, "202609"), NOW
    )
    full_view = await statistics.async_view(sn, months)
    expected = statistics_response(full_view, sn, months, NOW, False)
    with patch(
        "custom_components.ninebot.ride_archive.restored_ride",
        side_effect=AssertionError("A month totals query loaded an individual ride"),
    ):
        actual = await hass.services.async_call(
            "ninebot",
            "get_statistics",
            {
                "device_id": statistics_device,
                "start_month": months[0],
                "end_month": months[-1],
                "include_daily": False,
            },
            blocking=True,
            return_response=True,
        )
    assert actual.pop("query") == {"refresh_requested": False, "max_month_queries": 0}
    assert actual == expected
    assert actual["months"][0]["distance_km"] is None
    assert actual["months"][1]["distance_km"] == 0
    assert actual["months"][1]["list_complete"] is None
    assert actual["months"][2]["distance_km"] == 14.8


async def test_explicit_refresh_cache_correction_scope_and_daily_disable(
    hass, entry, app_client, statistics_device, freezer
):
    co = entry.runtime_data.coordinator
    current = co.data["SyntheticSN"]
    app_client.async_get_travel.reset_mock()
    first = await call(hass, statistics_device, refresh=True, include_daily=False)
    assert first["days"] == [] and app_client.async_get_travel.await_count == 1  # current cached
    assert first["summary"]["distance_km"] == 29.6  # two distinct server month aggregates
    assert first["summary"]["energy_intensity_wh_per_km"] == pytest.approx(340 / 14.8)
    assert all(row["received_at"] == NOW.isoformat() for row in first["months"])
    await call(hass, statistics_device, refresh=True)
    assert app_client.async_get_travel.await_count == 1
    freezer.tick(timedelta(seconds=601))
    app_client.async_get_travel.return_value = {
        "total_mileages": 10,
        "ec": 200,
        "times": 0,
        "list": [],
    }
    updated = await call(hass, statistics_device, refresh=True, include_daily=False)
    assert updated["summary"]["distance_km"] == 20
    assert updated["summary"]["energy_wh"] == 400
    assert all(row["revision"] == 2 for row in updated["months"])
    assert co.data["SyntheticSN"] is current
    app_client.async_get_trip_detail.assert_not_awaited()
    app_client.async_control.assert_not_awaited()


async def test_day_and_week_receipts_match_monthly_days_without_cloud_reads(
    hass, entry, app_client, statistics_device
):
    co = entry.runtime_data.coordinator
    baseline = await call(hass, statistics_device)
    app_client.reset_mock()

    async def receipt(period, **options):
        return await hass.services.async_call(
            "ninebot",
            "get_statistics",
            {"device_id": statistics_device, "period": period, **options},
            blocking=True,
            return_response=True,
        )

    with patch.object(co.statistics, "async_view", wraps=co.statistics.async_view) as view:
        yesterday = await receipt("yesterday")
        assert view.await_args.args[1] == ("202610",)
        week = await receipt("last_week")
        assert view.await_args.args[1] == ("202609", "202610")
        comparison = await receipt("last_week", compare_previous_week=True, include_daily=True)
        assert comparison["days"] == week["days"]
        assert comparison["comparison"]["periods"]["previous"]["start_date"] == "2026-09-21"
        await receipt("2026-10-01")
        assert view.await_args.args[1] == ("202609", "202610")
    expected = {row["date"]: row for row in baseline["days"]}
    assert yesterday["days"] == [expected["2026-10-06"]]
    assert yesterday["summary"]["distance_km"] == 14.8
    assert yesterday["summary"]["distance_days_by_basis"] == {"server_daily_chart": 1}
    assert yesterday["summary"]["ride_count"] is None
    assert yesterday["summary"]["known_days"]["ride_count"] == 0
    assert yesterday["summary"]["energy_intensity_wh_per_km"] is None
    assert yesterday["summary"]["energy_intensity_coverage"]["covered_days"] == 0
    assert week["scope"] == {"start_date": "2026-09-28", "end_date": "2026-10-04", "day_count": 7}
    assert week["days"] == [expected[row["date"]] for row in week["days"]]
    assert week["summary"]["known_days"]["distance_km"] == 4
    assert week["summary"]["distance_km"] is None
    today = await receipt("today", include_daily=False)
    assert today["days"] == [] and today["summary"]["distance_km"] == 0
    assert today["summary"]["known_days"]["distance_km"] == 1
    assert today["summary"]["closed_days"] == 0
    assert today["query"] == {"refresh_requested": False, "max_month_queries": 0}
    for args in ({"refresh": True}, {"start_month": "202610"}, {"end_month": "202610"}):
        with pytest.raises(HomeAssistantError) as exc:
            await receipt("yesterday", **args)
        assert exc.value.translation_key == "statistics_period"
    for period in ("today", "this_week", "2000-W01"):
        with pytest.raises(HomeAssistantError) as invalid_week:
            await receipt(period, compare_previous_week=True)
        assert invalid_week.value.translation_key == "statistics_period"
    with pytest.raises(HomeAssistantError) as missing_week:
        await call(hass, statistics_device, compare_previous_week=True)
    assert missing_week.value.translation_key == "statistics_period"
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()


def test_longest_rides_need_individual_readings_and_proven_month_membership(hass):
    observed = datetime(2026, 11, 2, tzinfo=UTC)

    def records(entries, reported, *, closed=True):
        store = TravelStatisticsStore(hass, "synthetic")
        rows = [
            {
                "travel_id": str(i),
                "mileages": distance,
                "duration": seconds,
                "start_time": 1791300000,
                "end_time": 1791300000 + elapsed,
            }
            for i, (distance, seconds, elapsed) in enumerate(entries, 1)
        ]
        store.update("one", travel({"times": reported, "list": rows}, "202610"), observed)
        return month_ride_records(store, "one", "202610", observed, closed)

    full = records([(5, 900, 900), (5, 900, 900)], 2)
    assert full["membership_verified"] and full["metrics"]["distance_km"] == {
        "observed_max": 5,
        "observed_ties": 2,
        "known_rides": 2,
        "month_max": 5,
        "complete": True,
    }
    unequal = records([(9, 1500, 1500), (1, 300, 300)], 2)
    assert unequal["metrics"]["distance_km"]["month_max"] == 9
    assert unequal["metrics"]["duration_s"]["month_max"] == 1500
    partial = records([(5, 900, 900)], 2)
    assert not partial["membership_verified"]
    assert partial["metrics"]["distance_km"]["observed_max"] == 5
    assert partial["metrics"]["distance_km"]["month_max"] is None
    duration_gap = records([(0, 900, 30)], 1)
    assert duration_gap["metrics"]["distance_km"]["month_max"] == 0
    assert duration_gap["metrics"]["duration_s"]["known_rides"] == 0
    assert not records([(5, 900, 900)], 1, closed=False)["metrics"]["distance_km"]["complete"]
    empty = records([], 0)["metrics"]["duration_s"]
    assert empty["complete"] and empty["month_max"] is None


async def test_month_record_waits_for_the_detail_measurement(tmp_path):
    from custom_components.ninebot.archive_statistics import ArchiveStatisticsView
    from custom_components.ninebot.raw import Endpoint
    from custom_components.ninebot.ride_archive import RideArchive
    from custom_components.ninebot.travel import parse_ride

    month = "202610"
    listed = datetime(2026, 11, 1, tzinfo=UTC)
    detailed = listed + timedelta(days=1)
    archive = RideArchive(tmp_path / "rides.sqlite3", "a" * 64)
    await archive.async_open()
    try:
        await archive.async_record_month(
            "one", travel({"times": 1, "list": [{"travel_id": "one-ride"}]}, month), listed
        )
        ride = parse_ride(
            {
                "travel_id": "one-ride",
                "mileages": 6,
                "duration": 600,
                "start_time_format": "2026-10-08 07:00:00",
                "end_time_format": "2026-10-08 07:10:00",
            },
            month,
            source=Endpoint.TRIP_DETAIL,
        )
        await archive.async_record_detail("one", ride, detailed)
        view = ArchiveStatisticsView.from_months(
            "one", await archive.async_statistics_months("one", (month,))
        )
        before = month_ride_records(view, "one", month, listed, True)
        after = month_ride_records(view, "one", month, detailed, True)
        assert before["membership_verified"] and before["observed_rides"] == 1
        assert all(item["observed_max"] is None for item in before["metrics"].values())
        assert before["received_at"] == before["month_received_at"] == listed.isoformat()
        assert after["received_at"] == detailed.isoformat()
        assert after["month_received_at"] == listed.isoformat()
        assert after["metrics"]["distance_km"]["month_max"] == 6
        assert after["metrics"]["duration_s"]["month_max"] == 600
        await archive.async_record_month(
            "two", travel({"times": 1, "list": [{"travel_id": "energy-only"}]}, month), listed
        )
        await archive.async_record_detail(
            "two",
            parse_ride({"travel_id": "energy-only", "ec": 70}, month, source=Endpoint.TRIP_DETAIL),
            detailed,
        )
        energy_view = ArchiveStatisticsView.from_months(
            "two", await archive.async_statistics_months("two", (month,))
        )
        empty = month_ride_records(energy_view, "two", month, detailed, True)
        assert empty["received_at"] == listed.isoformat()
        assert all(item["observed_max"] is None for item in empty["metrics"].values())
    finally:
        await archive.async_close()


def test_week_energy_comparison_keeps_total_and_rate_independently_comparable(hass):
    now = datetime(2026, 10, 20, tzinfo=UTC)
    selected = date(2026, 10, 12), date(2026, 10, 18)

    def compare(previous):
        store = TravelStatisticsStore(hass, "synthetic")
        rides = [
            {
                "travel_id": str(day),
                "start_time_format": f"2026-10-{day:02} 08:00:00",
                "end_time_format": f"2026-10-{day:02} 08:10:00",
                "duration": 600,
                **metrics,
            }
            for day, metrics in [(6, previous), (13, {"ec": 120, "mileages": 8})]
            if metrics
        ]
        store.update("one", travel({"times": len(rides), "list": rides}, "202610"), now)
        result = weekly_energy_comparison(store, "one", selected, now, False)
        assert result["days"] == []
        return result["comparison"]

    full = compare({"ec": 60, "mileages": 2})
    assert full["difference"] == {
        "energy_wh": {"selected_minus_previous": 60, "lower": "previous"},
        "energy_intensity_wh_per_km": {"selected_minus_previous": -15, "lower": "selected"},
    }
    assert full["periods"]["selected"]["paired_distance_km"] == 8
    tied = compare({"ec": 120, "mileages": 8})
    assert all(
        row == {"selected_minus_previous": 0, "lower": "equal"}
        for row in tied["difference"].values()
    )
    partial = compare({"mileages": 2})
    assert partial["periods"]["previous"]["energy_known_days"] == 6
    assert partial["difference"]["energy_wh"]["selected_minus_previous"] is None
    empty = compare(None)
    assert empty["difference"]["energy_wh"]["selected_minus_previous"] == 120
    assert empty["difference"]["energy_intensity_wh_per_km"]["lower"] is None


def test_compact_receipt_weights_only_matched_ride_totals(hass):
    store = TravelStatisticsStore(hass, "synthetic")
    rides = [
        {
            "travel_id": str(day),
            "start_time_format": f"2026-10-{day:02} 08:00:00",
            "end_time_format": f"2026-10-{day:02} 08:10:00",
            "duration": 600,
            "ec": 80,
            "mileages": km,
        }
        for day, km in ((5, 2), (6, 8))
    ]
    raw = {"total_mileages": 20, "times": 2, "list": rides, "detail": [0] * 4 + [10, 10] + [0] * 25}
    store.update("one", travel(raw, "202610"), NOW)

    def summary(first, last):
        result = statistics_receipt(
            store, "one", (date(2026, 10, first), date(2026, 10, last)), NOW, False
        )
        assert result["days"] == []
        return result["summary"]

    full = summary(4, 6)
    assert full["distance_km"] == 20  # Server chart, independent from the ride distances.
    assert full["energy_intensity_wh_per_km"] == 16
    coverage = full["energy_intensity_coverage"]
    assert (coverage["covered_days"], coverage["distance_km"], coverage["energy_wh"]) == (
        3,
        10,
        160,
    )
    partial = summary(1, 6)  # October 1 needs the missing September membership.
    assert partial["energy_intensity_wh_per_km"] is None
    assert partial["energy_intensity_coverage"]["covered_days"] == 5
    assert partial["energy_intensity_coverage"]["energy_intensity_wh_per_km"] == 16
    empty = summary(3, 4)["energy_intensity_coverage"]
    assert empty["covered_days"] == 2 and empty["distance_km"] == empty["energy_wh"] == 0
    assert empty["energy_intensity_wh_per_km"] is None


def test_iso_week_receipt_across_year_and_future_or_invalid_period():
    with pytest.raises(vol.Invalid):
        IMPORT_SCHEMA({"device_id": "vehicle", "period": "yesterday"})
    today = date(2027, 1, 3)
    assert receipt_window("2026-W53", today) == (date(2026, 12, 28), today)
    assert receipt_window("last_week", today) == (date(2026, 12, 21), date(2026, 12, 27))
    assert receipt_window("2027-01-01", today) == (date(2027, 1, 1), date(2027, 1, 1))
    assert receipt_window("2026-12-28/2026-12-31", today) == (
        date(2026, 12, 28),
        date(2026, 12, 31),
    )
    for period in (
        "2027-W01",
        "2027-01-04",
        "2026-W54",
        "2026-11-31",
        "202611",
        "2026-11-30/2026-12-07",
        "2027-01-03/2027-01-02",
        "2026-W53/2027-01-01",
    ):
        with pytest.raises(HomeAssistantError) as exc:
            receipt_window(period, today)
        assert exc.value.translation_key == "statistics_period"


async def test_scope_storage_unload_and_parameter_failures(
    hass, entry, app_client, statistics_device
):
    for start, end in (("202603", "202610"), ("202610", "202609")):
        with pytest.raises(HomeAssistantError) as exc:
            await call(hass, statistics_device, start_month=start, end_month=end)
        assert exc.value.translation_key == "statistics_range"
    entry.runtime_data.coordinator.statistics.available = False
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, statistics_device)
    assert exc.value.translation_key == "statistics_unavailable"
    entry.runtime_data.coordinator.statistics.available = True
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, statistics_device)
    assert exc.value.translation_key == "query_unavailable"
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, "foreign-device")
    assert exc.value.translation_key == "query_device"


async def test_local_history_remains_readable_when_live_profile_expires_or_auth_fails(
    hass, entry, app_client, statistics_device
):
    co = entry.runtime_data.coordinator
    co.data["SyntheticSN"] = replace(co.data["SyntheticSN"], profile_freshness=Freshness())
    app_client.reset_mock()
    for authenticated in (True, False):
        co._authenticated = authenticated
        assert (await call(hass, statistics_device))["months"][1]["distance_km"] == 14.8
        co.async_update_listeners()
        await hass.async_block_till_done()
        yesterday = next(
            item
            for item in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            if item.unique_id.endswith("yesterday_mileage")
        )
        assert hass.states.get(yesterday.entity_id).state not in {"unknown", "unavailable"}
        with pytest.raises(HomeAssistantError) as caught:
            await call(hass, statistics_device, refresh=True)
        assert caught.value.translation_key == "query_unavailable"
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_status.assert_not_awaited()
    co.data["SyntheticSN"] = replace(co.data["SyntheticSN"], present=False)
    with pytest.raises(HomeAssistantError):
        await call(hass, statistics_device)


def test_month_boundaries_are_six_and_not_implicit_full_history():
    assert months_between("202608", "202701") == (
        "202608",
        "202609",
        "202610",
        "202611",
        "202612",
        "202701",
    )


async def test_real_script_response_variable_is_a_usable_public_contract(
    hass, entry, statistics_device
):
    assert await async_setup_component(
        hass,
        "script",
        {
            "script": {
                "ninebot_period_test": {
                    "sequence": [
                        {
                            "action": "ninebot.get_statistics",
                            "data": {
                                "device_id": statistics_device,
                                "start_month": "202610",
                                "end_month": "202610",
                            },
                            "response_variable": "period",
                        },
                        {"stop": "Return period data", "response_variable": "period"},
                    ]
                }
            }
        },
    )
    result = await hass.services.async_call(
        "script", "ninebot_period_test", {}, blocking=True, return_response=True
    )
    assert result["summary"]["distance_km"] == 14.8 and result["days"][-2]["date"] == "2026-10-06"
    # Script response does not register a history entity or store a list in state.
    registry = er.async_get(hass)
    assert not any(
        row.unique_id.endswith("history_mileage")
        for row in er.async_entries_for_config_entry(registry, entry.entry_id)
    )


def test_riding_streak_counts_confirmed_end_dates_through_gaps(hass):
    store = TravelStatisticsStore(hass, "synthetic")
    store.update(
        "one",
        travel(
            {
                "times": 3,
                "total_mileages": 6,
                "detail": [1, 2, 3] + [0] * 28,
                "list": [
                    {"travel_id": "one", "end_time_format": "2026-10-02 17:00:00"},
                    {"travel_id": "two", "end_time_format": "2026-10-03 11:00:00"},
                ],
            },
            "202610",
        ),
        NOW,
    )
    response = statistics_response(store, "one", ("202610",), NOW, True)
    days = response["riding_days"]
    assert days["active_days"] == days["longest_confirmed_days"] == 2
    assert (days["confirmed_start"], days["confirmed_end"]) == ("2026-10-02", "2026-10-03")
    assert (days["idle_days"], days["unknown_days"], days["pending_days"]) == (0, 4, 1)
    assert days["mileage_only_days"] == 1 and days["longest_possible_days"] == 7
    assert response["days"][1]["ride_count"] is None and response["days"][1]["observed_ended_ride"]
    assert "riding_days" not in statistics_response(store, "one", ("202610",), NOW, False)
    # A verified idle date splits even the possible streak. Zero on an open date may still change.
    rows = response["days"]
    for index, count in ((3, 0), (4, 1), (5, 0), (6, 0)):
        rows[index].update(
            ride_window_complete=True, ride_count=count, observed_ended_ride=count > 0
        )
    rows[0]["adjacent_received_at"] = (NOW + timedelta(days=1)).isoformat()
    split = riding_days(rows, NOW)
    assert split["observed_at"] == NOW.isoformat()
    assert (split["active_days"], split["idle_days"], split["pending_days"]) == (3, 2, 1)
    assert (split["longest_confirmed_days"], split["longest_possible_days"]) == (2, 3)


def test_ridden_day_survives_an_aging_receipt_and_the_first_missing_month(hass):
    store = TravelStatisticsStore(hass, "scope")

    def sample(month, ride_id, end, received):
        store.update(
            "one",
            travel({"times": 2, "list": [{"travel_id": ride_id, "end_time_format": end}]}, month),
            received,
        )

    at = datetime(2026, 10, 6, 10, tzinfo=UTC)
    sample("202610", "late", "2026-10-06 17:00:00", at)
    for clock in (at + timedelta(hours=5), at + timedelta(days=1)):
        report = statistics_response(store, "one", ("202610",), clock, True)
        day = report["days"][5]
        assert day["observed_ended_ride"] and day["ride_count"] is day["energy_wh"] is None
        assert report["riding_days"]["active_days"] == 1
    at = datetime(2026, 11, 1, 1, tzinfo=UTC)
    sample("202610", "overnight", "2026-11-01 00:03:00", at)
    report = statistics_response(store, "one", ("202611",), at + timedelta(hours=1), True)
    assert report["days"][0]["observed_ended_ride"] and report["days"][0]["ride_count"] is None
    assert report["riding_days"]["observed_at"] == at.isoformat()
    earlier = statistics_response(store, "one", ("202611",), at - timedelta(minutes=1), True)
    assert earlier["riding_days"]["active_days"] == 0
