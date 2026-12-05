"""Membership, evidence and permissions for calendar-scoped ride totals."""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.core import Context, SupportsResponse
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import device_registry as dr

from custom_components.ninebot.adapters import travel
from custom_components.ninebot.archive_browse import RecordedPage
from custom_components.ninebot.archive_timeline import ArchivedRide
from custom_components.ninebot.commute_calendar import _range, _windows, calendar_summary
from custom_components.ninebot.const import BUSINESS_TIMEZONE
from custom_components.ninebot.raw import Endpoint, build_record
from custom_components.ninebot.ride_models import Ride

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")

START = datetime(2026, 11, 22, 16, tzinfo=UTC)
END = START + timedelta(days=7)
CALENDAR = "calendar.synthetic_commute"
SN = "SyntheticSN"


def ride(key, start, end, *, wh=None, km=1):
    return ArchivedRide(
        Ride(
            "202611",
            Endpoint.TRAVEL,
            key,
            started_at=start,
            ended_at=end,
            duration_s=(end - start).total_seconds(),
            distance_m=km * 1000,
            energy_raw=wh,
        ),
        END,
    )


def test_windows_respect_offsets_overnight_overlap_and_missing_metrics():
    windows = _windows(
        [
            {"start": "2026-11-22T10:50:00-05:00", "end": "2026-11-22T11:20:00-05:00"},
            {"start": "2026-11-23T00:00:00+08:00", "end": "2026-11-23T00:05:00+08:00"},
            {"start": "2026-11-28", "end": "2026-11-29", "description": "outside report"},
            {"start": "2026-11-30T00:00:00+08:00", "end": "2026-11-30T01:00:00+08:00"},
        ],
        START,
        END,
    )
    assert (len(windows.times), windows.all_day, windows.invalid) == (2, 1, 0)
    minute = timedelta(minutes=1)
    rows = (
        ride("in-both", START, START + minute, wh=0),
        ride("end-at-boundary", START + 9 * minute, START + 20 * minute, wh=100, km=3),
        ride("partly-inside", START + 19 * minute, START + 25 * minute, wh=200),
        ride("starts-at-end", START + 20 * minute, START + 30 * minute, wh=400),
    )
    page = RecordedPage(rows, 1, None, (), 0)
    report = calendar_summary(page, windows, True)
    assert report["matched_rides"] == 2 and report["overlap_only_rides"] == 1
    assert report["metrics"] == {
        "distance_km": 4,
        "duration_s": 720,
        "energy_wh": 100,
        "energy_intensity_wh_per_km": 25,
        "measured_rides": {"distance_km": 2, "duration_s": 2, "energy_wh": 2},
    }
    changed = replace(
        rows[1], ride=replace(rows[1].ride, energy_raw=None, issues=("duration_time_difference",))
    )
    result = calendar_summary(replace(page, records=(rows[0], changed)), windows, False)
    assert result["status"] == "partial" and result["metrics"]["energy_wh"] is None
    assert result["metrics"]["energy_intensity_wh_per_km"] is None
    assert result["metrics"]["duration_s"] is None
    assert result["metrics"]["measured_rides"]["energy_wh"] == 1
    empty = replace(page, records=())
    assert calendar_summary(empty, windows, False) == {"status": "insufficient_evidence"}
    assert calendar_summary(empty, windows, True)["metrics"]["energy_wh"] == 0
    ambiguous = _windows(
        [{"start": "2026-11-23T08:00:00", "end": "2026-11-23T08:20:00"}], START, END
    )
    assert ambiguous.invalid == 1 and not ambiguous.times


def test_week_defaults_and_closed_dates():
    assert _range({}, date(2026, 12, 1)) == (date(2026, 11, 23), date(2026, 11, 29))
    for data in (
        {"start_date": "2026-11-25"},
        {"start_date": "2026-12-01", "end_date": "2026-12-01"},
        {"start_date": "2026-11-20", "end_date": "2026-11-28"},
    ):
        with pytest.raises(ServiceValidationError):
            _range(data, date(2026, 12, 1))


async def test_registered_calendar_summary_respects_both_grants_and_scopes(
    hass, entry, app_client, freezer
):
    from homeassistant.helpers import entity_registry as er

    freezer.move_to(datetime(2026, 12, 2, 8, tzinfo=UTC))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device_id = next(
        row.id
        for row in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if ("ninebot", SN) in row.identifiers
    )
    start = datetime(2026, 9, 10, 4, 5, tzinfo=UTC)
    day = start.date().isoformat()
    archive = entry.runtime_data.coordinator.statistics.archive
    month = start.strftime("%Y%m")
    recorded = travel(
        {
            "times": 1,
            "list": [
                {
                    "travel_id": "saved",
                    "start_time": int(start.timestamp()),
                    "end_time": int(start.timestamp()) + 600,
                    "mileages": "1.20",
                    "duration": 600,
                    "ec": 0,
                }
            ],
        },
        month,
    )
    await archive.async_record_month(SN, recorded, start + timedelta(days=2))
    hass.states.async_set(CALENDAR, "off")
    entity_registry = er.async_get(hass)
    allowed_vehicle = entity_registry.async_get_or_create(
        "calendar", "ninebot", "synthetic-trip-calendar", config_entry=entry, device_id=device_id
    ).entity_id
    context = Context(user_id="synthetic-reader")
    allowed = True
    include_midnight = False
    midnight = datetime.combine(start.date(), time.min, ZoneInfo(BUSINESS_TIMEZONE))

    async def events(call):
        assert call.context is context
        return {
            CALENDAR: {
                "events": [
                    {
                        "start": (midnight if include_midnight else start).isoformat(),
                        "end": (start + timedelta(hours=4)).isoformat(),
                        "summary": "PRIVATE TITLE",
                        "location": "PRIVATE PLACE",
                    }
                ]
            }
        }

    hass.services.async_register(
        "calendar", "get_events", events, supports_response=SupportsResponse.ONLY
    )
    user = SimpleNamespace(is_active=True, permissions=Mock())
    user.permissions.access_all_entities.return_value = False
    user.permissions.check_entity.side_effect = lambda entity, policy: (
        (entity == allowed_vehicle and policy == POLICY_READ)
        or (entity == CALENDAR and policy in (POLICY_READ, POLICY_CONTROL) and allowed)
    )

    async def call():
        return await hass.services.async_call(
            "ninebot",
            "get_calendar_ride_summary",
            {
                "device_id": device_id,
                "calendar_entity_id": CALENDAR,
                "start_date": day,
                "end_date": day,
            },
            blocking=True,
            return_response=True,
            context=context,
        )

    with patch.object(hass.auth, "async_get_user", AsyncMock(return_value=user)):
        result = await call()
        assert result["status"] == "observed" and result["matched_rides"] == 1
        assert "PRIVATE" not in str(result)
        original = archive.async_recorded_page

        async def revoke(*args, **kwargs):
            nonlocal allowed
            page = await original(*args, **kwargs)
            allowed = False
            return page

        with patch.object(archive, "async_recorded_page", side_effect=revoke):
            with pytest.raises(Unauthorized):
                await call()
        with patch.object(archive, "async_recorded_page") as read:
            with pytest.raises(Unauthorized):
                await call()
            read.assert_not_called()

        allowed = include_midnight = True

        async def revoke_during_midnight_lookup(*args, **kwargs):
            nonlocal allowed
            page = await original(*args, **kwargs)
            if kwargs["date_basis"] == "overlap":
                allowed = False
            return page

        with patch.object(
            archive, "async_recorded_page", side_effect=revoke_during_midnight_lookup
        ):
            with pytest.raises(Unauthorized):
                await call()


async def test_registered_calendar_summary_counts_overnight_ride_on_departure_date(
    hass, entry, app_client, freezer
):
    midnight = datetime(2026, 6, 1, tzinfo=ZoneInfo(BUSINESS_TIMEZONE))
    day = timedelta(days=1)
    minute = timedelta(minutes=1)
    freezer.move_to(datetime(2026, 12, 2, 8, tzinfo=UTC))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    device_id = next(
        row.id
        for row in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        if ("ninebot", SN) in row.identifiers
    )
    archive = entry.runtime_data.coordinator.statistics.archive
    archive_read = archive.async_recorded_page
    hass.states.async_set(CALENDAR, "off")

    async def events(call):
        return {
            CALENDAR: {
                "events": [
                    {
                        "start": moment.isoformat(),
                        "end": (midnight + 20 * minute).isoformat(),
                    }
                    for moment in (midnight - 30 * minute, midnight)
                ]
            }
        }

    hass.services.async_register(
        "calendar", "get_events", events, supports_response=SupportsResponse.ONLY
    )

    async def save(identity, begins, ends):
        month = begins.strftime("%Y%m")
        payload = {
            "times": 1,
            "list": [
                {
                    "travel_id": identity,
                    "start_time": int(begins.timestamp()),
                    "end_time": int(ends.timestamp()),
                    "mileages": 2,
                    "duration": int((ends - begins).total_seconds()),
                    "ec": 75,
                }
            ],
        }
        raw = build_record(Endpoint.TRAVEL, payload, midnight + day, month, backend_version="0.1.7")
        assert await archive.async_record_month(
            SN, travel(payload, month), raw.received_at, raw.backend_version, raw=raw
        )

    async def call(first, last):
        return await hass.services.async_call(
            "ninebot",
            "get_calendar_ride_summary",
            {
                "device_id": device_id,
                "calendar_entity_id": CALENDAR,
                "start_date": first.date().isoformat(),
                "end_date": last.date().isoformat(),
            },
            blocking=True,
            return_response=True,
        )

    noon = midnight + timedelta(hours=12)
    await save("daytime", noon, noon + 10 * minute)
    unknown = await call(midnight, midnight)
    assert unknown["status"] == "observed" and unknown["matched_rides"] == 0
    assert unknown["rides_in_progress_at_start"] == {
        "status": "insufficient_evidence",
        "observed_rides": None,
    }

    await save("overnight", midnight - 5 * minute, midnight + 10 * minute)
    sunday = midnight - day
    with patch.object(archive, "async_recorded_page", wraps=archive_read) as read:
        earlier = await call(sunday, sunday)
        combined = await call(sunday, midnight)
        assert read.await_count == 2  # One read each when no event covers the first midnight.
        read.reset_mock()
        monday = await call(midnight, midnight)
        assert [entry.kwargs["date_basis"] for entry in read.await_args_list] == [
            "departure",
            "overlap",
        ]
        assert read.await_args_list[-1].args[1:3] == (
            midnight,
            midnight + timedelta(microseconds=1),
        )
    assert earlier["matched_rides"] == combined["matched_rides"] == 1
    assert earlier["metrics"] == combined["metrics"]
    assert "rides_in_progress_at_start" not in earlier
    assert "rides_in_progress_at_start" not in combined
    assert monday["matched_rides"] == monday["overlap_only_rides"] == 0
    assert monday["metrics"]["distance_km"] == monday["metrics"]["energy_wh"] == 0
    assert monday["rides_in_progress_at_start"] == {"status": "partial", "observed_rides": 1}
