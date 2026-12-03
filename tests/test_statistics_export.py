"""Native SQLite read-back, explicit write scope and correction semantics."""

import asyncio
from datetime import UTC, datetime, timedelta
from functools import partial
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.components.recorder.tasks import SynchronizeTask
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.ninebot import adapters
from custom_components.ninebot.account_archive import async_recorder_entries, owner_key
from custom_components.ninebot.compat import validation as vol
from custom_components.ninebot.statistics_export import (
    MAX_SERIES_POINTS,
    async_wait_statistics_writes,
    bucket,
    merge_periods,
    prepare_import,
    statistic_id,
    valid_value,
)

NOW = datetime(2026, 10, 7, 4, tzinfo=UTC)
START = bucket("2026-09-01", "day")


@pytest.fixture
async def export_device(
    recorder_mock, hass, entry, app_client, freezer, enable_custom_integrations
):
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Asia/Shanghai")
    # Nonempty current list keeps bootstrap from incidentally fetching September.
    app_client.async_get_travel.return_value = {"times": 1, "list": [{"travel_id": "synthetic"}]}
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield next(
            device.id
            for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
            if ("ninebot", "SyntheticSN") in device.identifiers
        )


async def record_month(entry, corrected=False):
    distances = [0.5, 0, 1.5] if corrected else [1, 0, 2]
    rides = []
    for day, duration, energy in ((1, 60, 5), (3, 120, 10)):
        started = int(datetime(2026, 9, day, tzinfo=UTC).timestamp())
        rides.append(
            {
                "travel_id": f"synthetic-september-{day}",
                "start_time": started,
                "end_time": started + duration,
                "duration": duration,
                "mileages": distances[day - 1],
                "ec": energy,
            }
        )
    await entry.runtime_data.coordinator.statistics.async_record(
        "SyntheticSN",
        adapters.travel(
            {
                "total_mileages": sum(distances),
                "ec": 15,
                "times": len(rides),
                "duration": 180,
                "list": rides,
                "detail": distances + [0] * 27,
            },
            "202609",
        ),
        NOW + timedelta(seconds=1) if corrected else NOW,
        "0.1.7",
    )


async def call(hass, device, **data):
    return await hass.services.async_call(
        "ninebot",
        "import_statistics",
        {"device_id": device, "start_month": "202609", "end_month": "202609", **data},
        blocking=True,
        return_response=True,
    )


async def read(recorder_mock, hass, sid, period="day"):
    await async_wait_statistics_writes(hass)
    result = await recorder_mock.async_add_executor_job(
        partial(
            statistics_during_period,
            hass,
            START,
            NOW,
            {sid},
            period,
            None,
            {"change", "state", "sum"},
        )
    )
    return result.get(sid, [])


async def test_real_action_imports_days_and_months_without_cloud_or_current_mutation(
    recorder_mock, hass, entry, app_client, export_device, freezer
):
    assert hass.services.supports_response("ninebot", "import_statistics") is SupportsResponse.ONLY
    assert (await call(hass, export_device))["status"] == "no_closed_data"
    await record_month(entry)
    co = entry.runtime_data.coordinator
    current = co.data["SyntheticSN"]
    app_client.async_get_travel.reset_mock()
    response = await call(hass, export_device)
    assert response["status"] == "queued" and len(response["series"]) == 8
    assert (
        sum(item["source_points"] for item in response["series"]) == 121
    )  # first-day ride window unknown
    scope = f"account:{owner_key(entry.unique_id)}"
    daily_id = statistic_id(scope, "SyntheticSN", "day", "distance_km")
    monthly_id = statistic_id(scope, "SyntheticSN", "month", "distance_km")
    days = await read(recorder_mock, hass, daily_id)
    assert [row["change"] for row in days[:3]] == [1, 0, 2]
    assert len(days) == 30
    assert [
        datetime.fromtimestamp(row["start"], ZoneInfo("Asia/Shanghai")).day for row in days[:3]
    ] == [1, 2, 3]
    month = await read(recorder_mock, hass, monthly_id, "month")
    assert len(month) == 1 and month[0]["change"] == 3
    assert co.data["SyntheticSN"] is current
    app_client.async_get_travel.assert_not_awaited()
    app_client.async_get_trip_detail.assert_not_awaited()
    app_client.async_control.assert_not_awaited()
    assert not any("SyntheticSN" in item["statistic_id"] for item in response["series"])
    freezer.tick(timedelta(seconds=1))
    await record_month(entry, corrected=True)
    with patch(
        "custom_components.ninebot.statistics_export.async_add_external_statistics",
        wraps=async_add_external_statistics,
    ) as write:
        changed = await call(hass, export_device)
    assert write.call_count == 2  # Only daily/monthly distance changed.
    assert len(changed["dashboard_cards"]) == 8
    corrected = await read(recorder_mock, hass, daily_id)
    assert [row["change"] for row in corrected[:3]] == [0.5, 0, 1.5]
    assert corrected[-1]["sum"] == 2
    assert (await read(recorder_mock, hass, monthly_id, "month"))[0]["change"] == 2
    with patch(
        "custom_components.ninebot.statistics_export.async_add_external_statistics"
    ) as write:
        repeated = await call(hass, export_device)
    write.assert_not_called()
    assert repeated["status"] == "unchanged"
    assert sum(item["queued_points"] for item in repeated["series"]) == 0
    assert sum(item["unchanged_points"] for item in repeated["series"]) == 121
    assert len(repeated["dashboard_cards"]) == 8
    assert await read(recorder_mock, hass, daily_id) == corrected


async def test_import_waits_behind_dequeued_writes_even_if_its_caller_cancels(hass):
    with patch("custom_components.ninebot.statistics_export.get_instance") as instance:
        wait = asyncio.create_task(async_wait_statistics_writes(hass))
        await asyncio.sleep(0)
        queued = instance.return_value.queue_task.call_args.args[0]
        assert isinstance(queued, SynchronizeTask) and not wait.done()
        wait.cancel()
        with pytest.raises(asyncio.CancelledError):
            await wait
        assert not queued.future.cancelled()
        queued.future.set_result(None)


async def test_readd_retains_old_chart_and_account_series_without_adding_their_sums(
    recorder_mock, hass, entry, export_device, freezer
):
    uid = entry.unique_id
    legacy = statistic_id(entry.entry_id, "SyntheticSN", "day", "distance_km")
    meta = {
        "statistic_id": legacy,
        "source": "ninebot",
        "name": "Existing dashboard",
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "unit_class": "distance",
        "unit_of_measurement": "km",
    }
    async_add_external_statistics(hass, meta, [{"start": START, "state": 7, "sum": 7}])
    await record_month(entry)
    initial = await call(hass, export_device)
    ids = [item["statistic_id"] for item in initial["series"]]
    assert legacy in ids
    assert (await read(recorder_mock, hass, legacy))[-1]["sum"] == 3

    replacement = MockConfigEntry(
        domain="ninebot",
        version=2,
        unique_id=uid,
        data={
            "business_uid": uid,
            "session_key": "b" * 32,
            "identity_scheme": "v2",
            "account": "fake-account",
        },
        options={"enable_coordinates": False},
    )
    await hass.config_entries.async_remove(entry.entry_id)
    assert await async_recorder_entries(hass, uid) == (entry.entry_id,)
    assert await async_recorder_entries(hass, "another-account") == ()
    replacement.add_to_hass(hass)
    assert await hass.config_entries.async_setup(replacement.entry_id)
    await hass.async_block_till_done()
    device = next(
        item.id
        for item in dr.async_entries_for_config_entry(dr.async_get(hass), replacement.entry_id)
        if ("ninebot", "SyntheticSN") in item.identifiers
    )
    repeated = await call(hass, device)
    assert repeated["status"] == "unchanged"
    assert [item["statistic_id"] for item in repeated["series"]] == ids

    # A second, already-existing series is reported without rewriting its sibling.
    canonical = statistic_id(f"account:{owner_key(uid)}", "SyntheticSN", "day", "distance_km")
    async_add_external_statistics(
        hass, {**meta, "statistic_id": canonical}, [{"start": START, "state": 20, "sum": 20}]
    )
    freezer.tick(timedelta(seconds=1))
    await record_month(replacement, corrected=True)
    corrected = await call(hass, device)
    item = next(row for row in corrected["series"] if row["statistic_id"] == canonical)
    assert item["other_statistic_ids"] == [legacy] and item["queued_points"] == 30
    assert (await read(recorder_mock, hass, canonical))[-1]["sum"] == 2
    assert (await read(recorder_mock, hass, legacy))[-1]["sum"] == 3


@pytest.mark.parametrize(
    ("old_sum", "old_name", "unchanged"),
    [
        (1, "Vehicle: day Distance", True),
        (2, "Vehicle: day Distance", False),
        (None, "Vehicle: day Distance", False),
        (True, "Vehicle: day Distance", False),
        (1, "Old name", True),
    ],
)
def test_skip_requires_matching_sum_and_preserves_recorder_label(
    hass, old_sum, old_name, unchanged
):
    metadata = {
        "source": "ninebot",
        "name": old_name,
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "unit_class": "distance",
        "unit_of_measurement": "km",
    }
    sid = statistic_id("entry", "vehicle", "day", "distance_km")
    response = {
        "days": [
            {
                "date": "2026-09-01",
                "period_closed": True,
                "distance_km": 1,
                "energy_wh": None,
                "ride_count": None,
                "duration_s": None,
            }
        ],
        "months": [],
    }
    existing = [{"start": START.timestamp(), "state": 1, "sum": old_sum}]
    with (
        patch(
            "custom_components.ninebot.statistics_export.get_metadata",
            return_value={sid: (1, metadata)},
        ),
        patch(
            "custom_components.ninebot.statistics_export.statistics_during_period",
            return_value={sid: existing},
        ) as read_points,
    ):
        plans, descriptions = prepare_import(hass, "entry", "vehicle", "Vehicle", response, NOW)
    assert len(plans) == (0 if unchanged else 1)
    item = next(item for item in descriptions if item["statistic_id"] == sid)
    assert item["queued_points"] == (0 if unchanged else 1)
    assert item["unchanged_points"] == (1 if unchanged else 0)
    assert read_points.call_args.args[-1] == {"state", "sum"}


def test_import_batches_only_requested_series_and_keeps_the_first_shanghai_midnight(hass):
    old = bucket("200001", "month")
    incoming = {
        "period_closed": True,
        "observed_after_period_end": True,
        "ride_count": 2,
        "distance_km": None,
        "energy_wh": None,
        "duration_s": None,
    }
    response = {
        "days": [{**incoming, "date": "2000-01-02"}],
        "months": [{**incoming, "month": "200002"}],
    }
    ids = {statistic_id("entry", "vehicle", grain, "ride_count") for grain in ("day", "month")}

    def read(_hass, start, _end, requested, period, _units, fields):
        assert requested == ids and period == "hour" and fields == {"state", "sum"}
        assert start == old
        return {sid: [{"start": old.timestamp(), "state": 1.0, "sum": 1.0}] for sid in ids}

    with (
        patch("custom_components.ninebot.statistics_export.get_metadata", return_value={}) as meta,
        patch(
            "custom_components.ninebot.statistics_export.statistics_during_period", side_effect=read
        ) as rows,
    ):
        plans, _ = prepare_import(hass, "entry", "vehicle", "Bike", response, NOW)
        assert [p[-1]["sum"] for _, p in plans] == [3, 3]
        prepare_import(hass, "entry", "vehicle", "Bike", {"days": [], "months": []}, NOW)
    meta.assert_called_once_with(hass, statistic_ids=ids)
    rows.assert_called_once()


async def test_real_recorder_sparse_buckets_and_full_suffix_replacement(recorder_mock, hass):
    await hass.config.async_set_time_zone("Asia/Shanghai")
    sid = statistic_id("entry", "vehicle", "day", "distance_km")
    metadata = {
        "statistic_id": sid,
        "source": "ninebot",
        "name": "Daily distance",
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "unit_class": "distance",
        "unit_of_measurement": "km",
    }
    rows = merge_periods(
        [],
        {START: 1, START + timedelta(days=1): 0, START + timedelta(days=3): 2},
        "day",
        "distance_km",
        NOW,
    )
    async_add_external_statistics(hass, metadata, rows)
    first = await read(recorder_mock, hass, sid)
    assert [row["change"] for row in first] == [1, 0, 2]
    # Query the original hour buckets, not an aggregate with altered start times.
    existing = await read(recorder_mock, hass, sid, "hour")
    changed = merge_periods(existing, {START: 0.5}, "day", "distance_km", NOW)
    assert len(changed) == 3 and changed[-1]["sum"] == 2.5
    async_add_external_statistics(hass, metadata, changed)
    second = await read(recorder_mock, hass, sid)
    assert [row["change"] for row in second] == [0.5, 0, 2]
    assert [
        datetime.fromtimestamp(row["start"], ZoneInfo("Asia/Shanghai")).day for row in second
    ] == [1, 2, 4]


async def test_timezone_scope_queue_and_unload_guards(recorder_mock, hass, entry, export_device):
    await hass.config.async_set_time_zone("UTC")
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, export_device)
    assert exc.value.translation_key == "statistics_timezone"
    await hass.config.async_set_time_zone("Asia/Shanghai")
    with pytest.raises(vol.Invalid):
        await call(hass, export_device, refresh=True)
    runtime = entry.runtime_data
    runtime.statistics_import_pending = 2
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, export_device)
    assert exc.value.translation_key == "busy"
    runtime.statistics_import_pending = 0
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, "unknown")
    assert exc.value.translation_key == "query_device"
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, export_device)
    assert exc.value.translation_key == "query_unavailable"


async def test_no_recorder_does_not_install_or_start_it(
    hass, entry, app_client, freezer, enable_custom_integrations
):
    freezer.move_to(NOW)
    with patch("custom_components.ninebot.coordinator.NinebotCoordinator._schedule_refresh"):
        assert await hass.config_entries.async_setup(entry.entry_id)
    device = next(
        d.id
        for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if ("ninebot", "SyntheticSN") in d.identifiers
    )
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, device)
    assert exc.value.translation_key == "statistics_recorder"


async def test_foreign_metadata_rejects_whole_batch_before_queue(
    recorder_mock, hass, entry, export_device
):
    await record_month(entry)
    sid = statistic_id(entry.entry_id, "SyntheticSN", "month", "energy_wh")
    async_add_external_statistics(
        hass,
        {
            "statistic_id": sid,
            "source": "ninebot",
            "name": "Wrong units",
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "unit_class": "energy",
            "unit_of_measurement": "kWh",
        },
        [{"start": START, "state": 1, "sum": 1}],
    )
    await async_wait_recording_done(hass)
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, export_device)
    assert exc.value.translation_key == "statistics_import_data"
    empty_sid = statistic_id(
        f"account:{owner_key(entry.unique_id)}", "SyntheticSN", "day", "distance_km"
    )
    assert await read(recorder_mock, hass, empty_sid) == []
    assert entry.runtime_data.statistics_import_pending == 0


@pytest.mark.parametrize("value", [None, True, "1", -1, float("nan"), float("inf"), 10**1000])
def test_reject_unknown_or_invalid_metric(value):
    assert not valid_value(value, "distance_km")


@pytest.mark.parametrize(
    "row",
    [
        {"start": True, "state": 1},
        {"start": float("nan"), "state": 1},
        {"start": 1e100, "state": 1},
        {"start": START.timestamp(), "state": -1},
        {"start": (START + timedelta(hours=1)).timestamp(), "state": 1},
        {"start": NOW.timestamp(), "state": 1},
    ],
)
def test_reject_corrupt_existing_buckets(row):
    with pytest.raises(HomeAssistantError):
        merge_periods([row], {}, "day", "distance_km", NOW)


def test_identity_count_and_budget_guards():
    assert statistic_id("a", "car", "day", "distance_km") != statistic_id(
        "b", "car", "day", "distance_km"
    )
    assert not valid_value(1.5, "ride_count")
    with pytest.raises(HomeAssistantError):
        merge_periods(
            [{"start": START.timestamp(), "state": 1}] * (MAX_SERIES_POINTS + 1),
            {},
            "day",
            "distance_km",
            NOW,
        )
    with pytest.raises(HomeAssistantError):
        merge_periods(
            [{"start": (START + timedelta(days=1)).timestamp(), "state": 1}],
            {},
            "month",
            "distance_km",
            NOW,
        )
    with pytest.raises(HomeAssistantError):
        merge_periods([{"start": START.timestamp(), "state": 1}] * 2, {}, "day", "distance_km", NOW)
    with pytest.raises(HomeAssistantError):
        merge_periods(
            [], {START: 1e308, START + timedelta(days=1): 1e308}, "day", "distance_km", NOW
        )


async def test_waiting_import_cancel_and_unload_cannot_queue_old_owner(
    recorder_mock, hass, entry, export_device
):
    import asyncio

    runtime = entry.runtime_data
    await runtime.statistics_import_lock.acquire()
    first = asyncio.create_task(call(hass, export_device))
    second = asyncio.create_task(call(hass, export_device))
    await asyncio.sleep(0)
    assert runtime.statistics_import_pending == 2
    with pytest.raises(HomeAssistantError) as exc:
        await call(hass, export_device)
    assert exc.value.translation_key == "busy"
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert runtime.statistics_import_pending == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    runtime.statistics_import_lock.release()
    with pytest.raises(HomeAssistantError) as exc:
        await second
    assert exc.value.translation_key == "query_unavailable"
    assert runtime.statistics_import_pending == 0


@pytest.mark.parametrize("change", ["permission", "ownership"])
async def test_import_rechecks_authority_after_recorder_preparation(
    recorder_mock, hass, entry, export_device, monkeypatch, change
):
    entered, release = asyncio.Event(), asyncio.Event()
    original = recorder_mock.async_add_executor_job

    async def gate(function, *args):
        if isinstance(function, partial) and function.func is prepare_import:
            entered.set()
            await release.wait()
            return [({}, [])], []
        return await original(function, *args)

    monkeypatch.setattr(recorder_mock, "async_add_executor_job", gate)
    user = Mock(is_active=True)
    user.permissions.access_all_entities.return_value = True
    user.permissions.check_entity.return_value = False
    monkeypatch.setattr(hass.auth, "async_get_user", AsyncMock(return_value=user))
    with patch(
        "custom_components.ninebot.statistics_export.async_add_external_statistics"
    ) as write:
        async with asyncio.timeout(15):
            task = asyncio.create_task(
                hass.services.async_call(
                    "ninebot",
                    "import_statistics",
                    {"device_id": export_device, "start_month": "202609", "end_month": "202609"},
                    blocking=True,
                    return_response=True,
                    context=Context(user_id="synthetic-statistics-user"),
                )
            )
            await entered.wait()
            if change == "permission":
                user.permissions.access_all_entities.side_effect = lambda p: p != POLICY_CONTROL
            else:
                co = entry.runtime_data.coordinator
                co._ownership["SyntheticSN"] = co._ownership.get("SyntheticSN", 0) + 1
            release.set()
            with pytest.raises(Unauthorized if change == "permission" else HomeAssistantError):
                await task
        write.assert_not_called()
        assert entry.runtime_data.statistics_import_pending == 0


async def test_native_chart_websocket_contract(
    recorder_mock, hass, entry, export_device, hass_ws_client
):
    await record_month(entry)
    result = await call(hass, export_device)
    await async_wait_recording_done(hass)
    assert len(result["dashboard_cards"]) == 8
    card = next(item for item in result["dashboard_cards"] if item["period"] == "day")
    assert card["chart_type"] == "bar" and card["stat_types"] == ["change"]
    sid = card["entities"][0]["entity"]
    client = await hass_ws_client(hass)
    await client.send_json(
        {
            "id": 1,
            "type": "recorder/statistics_during_period",
            "start_time": START.isoformat(),
            "end_time": NOW.isoformat(),
            "statistic_ids": [sid],
            "period": card["period"],
            "types": card["stat_types"],
        }
    )
    data = await client.receive_json()
    assert data["success"]
    assert [row["change"] for row in data["result"][sid][:3]] == [1, 0, 2]
    assert data["result"][sid][0]["start"] == int(START.timestamp() * 1000)
