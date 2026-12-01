import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from custom_components.ninebot import adapters
from custom_components.ninebot.exceptions import NinebotError
from custom_components.ninebot.raw import Endpoint
from custom_components.ninebot.ride_models import FieldState, Ride, SpeedSample
from custom_components.ninebot.travel import (
    latest_ride,
    merge_detail,
    opaque_id,
    parse_ride,
    parse_rides,
    parse_track,
    timestamp,
)

FIXTURES = Path(__file__).parent / "fixtures/ninecli/0.1.7"


def test_stops_do_not_authorize_unverified_or_invalid_geometry():
    a, b, c = "120,30,1,0", "120.001,30.001,0,0", "120.002,30.002,1,0"
    base = {"travel_id": "example", "is_show_simple_point": True, "trail": f"{a};{c}"}
    previous = parse_ride(base, "202610", source=Endpoint.TRIP_DETAIL)
    for trail, flag in (
        (f"{a};{c};{a};{a}", False),
        (f"{a};{b};{b};bad;{c}", False),
        (f"{a};{b};{b};{c}", None),
    ):
        candidate = parse_ride(
            {**base, "trail": trail, "is_show_simple_point": flag},
            "202610",
            source=Endpoint.TRIP_DETAIL,
        )
        assert merge_detail(previous, candidate).track_points == previous.track_points


def test_recorded_shapes_units_timestamps_id_mapping_and_correct_average():
    month = json.loads((FIXTURES / "travel-nonempty.json").read_text())
    detail = json.loads((FIXTURES / "trip-detail.json").read_text())
    summary = parse_rides(month, "202609")[0]
    assert summary.ride_id == summary.detail_id == "fixture-ride-01"
    assert summary.duration_s == 83
    assert summary.distance_m == 300
    assert summary.server_max_speed_m_s == pytest.approx(23 / 3.6)
    assert summary.average_speed_m_s == pytest.approx(300 / 83)
    assert summary.ended_at - summary.started_at == __import__("datetime").timedelta(seconds=83)
    assert summary.track_points == ()
    parsed = parse_ride(detail, "202609", source=Endpoint.TRIP_DETAIL)
    merged = merge_detail(summary, parsed)
    assert merged.ride_id == summary.ride_id
    assert merged.detail_id == summary.detail_id
    assert merged.server_average_speed_raw == 0
    assert merged.average_speed_m_s == summary.average_speed_m_s
    assert merged.server_max_speed_m_s == summary.server_max_speed_m_s
    assert len(merged.track_points) == len(merged.speed_samples) == 5
    assert merged.track_points[0].latitude == 30
    assert merged.track_points[0].longitude == 120
    assert merged.start_location == merged.track_points[0]
    assert merged.end_location == merged.track_points[-1]
    assert merged.total_track_points == 5
    assert merged.sample_mean_speed_m_s is merged.sample_max_speed_m_s is None
    assert all(
        point.timestamp is None
        and point.speed_m_s is None
        and point.distance_delta_m is None
        and point.coordinate_system == "unknown"
        for point in merged.track_points
    )
    assert not merged.issues
    month["list"].reverse()
    normalized = adapters.travel(month, "202609")
    assert normalized.last_ride.ride_id == "fixture-ride-01"
    assert normalized.mileage == float(month["total_mileages"])


def test_overall_speed_sample_mean_and_server_max_are_different_quantities():
    ride = Ride(
        "202609",
        Endpoint.TRIP_DETAIL,
        distance_m=10000,
        duration_s=3600,
        server_max_speed_m_s=25,
        speed_samples=(SpeedSample(0, 10, 10), SpeedSample(1, 20, 20)),
    )
    assert ride.average_speed_m_s == pytest.approx(10000 / 3600)
    assert ride.sample_mean_speed_m_s == 15
    assert ride.sample_max_speed_m_s == 20
    assert ride.server_max_speed_m_s == 25
    assert replace(ride, distance_m=0).average_speed_m_s == 0
    assert replace(ride, duration_s=0).average_speed_m_s is None
    assert replace(ride, distance_m=None).average_speed_m_s is None
    assert replace(ride, speed_samples=()).sample_mean_speed_m_s is None
    assert replace(ride, speed_samples=()).sample_max_speed_m_s is None
    assert replace(ride, track_points=()).start_location is None
    assert replace(ride, track_points=()).end_location is None


@pytest.mark.parametrize("value", [True, False, 1.2, -1, {}, "", "x" * 257, "unsafe\nvalue"])
def test_invalid_ids_are_not_coerced(value):
    assert opaque_id(value) is None


def test_id_aliases_no_guessed_equivalence_conflicts_and_legacy_order():
    assert opaque_id(123) == "123"
    legacy = parse_ride({"id": "old", "mileages": 0}, "202609")
    assert legacy.ride_id == "old" and legacy.detail_id is None
    assert latest_ride((legacy,)) is None
    assert parse_ride({"detail_id": "d"}, "202609").ride_id == "d"
    conflict = parse_ride({"travel_id": "a", "id": "b", "detail_id": "c"}, "202609")
    assert conflict.detail_id is None
    assert "conflicting_ride_ids" in conflict.issues
    assert "conflicting_detail_ids" in conflict.issues
    with pytest.raises(NinebotError):
        merge_detail(legacy, replace(legacy, ride_id="different"))
    changed = merge_detail(legacy, replace(legacy, distance_m=500, source=Endpoint.TRIP_DETAIL))
    assert changed.distance_m == 500
    assert "detail_corrected_distance_m" in changed.issues


@pytest.mark.parametrize("value", [True, 123.0, 0, 1700000000000, "1700000000", "garbage"])
def test_timestamp_contract_does_not_guess_units(value):
    assert timestamp(value) is None


def test_formatted_timestamps_conflicts_order_and_invalid_quantities():
    assert timestamp("2026-09-03 08:00:00", formatted=True) == datetime(2026, 9, 3, tzinfo=UTC)
    assert timestamp("2026-99-03 08:00:00", formatted=True) is None
    assert timestamp("1999-09-03 08:00:00", formatted=True) is None
    assert timestamp("x", formatted=True) is None
    invalid = parse_ride(
        {
            "start_time": 1790000000,
            "end_time": 1780000000,
            "mileages": -1,
            "duration": True,
            "speed": [1, 2],
        },
        "202609",
    )
    assert invalid.started_at is invalid.ended_at is None
    assert invalid.distance_m is invalid.duration_s is invalid.server_max_speed_m_s is None
    assert "reversed_timestamps" in invalid.issues
    formatted = parse_ride(
        {
            "start_time_format": "2026-09-03 08:00:00",
            "end_time_format": "2026-09-03 08:00:02",
            "duration": 10,
        },
        "202609",
    )
    assert "duration_time_difference" in formatted.issues
    conflicting = parse_ride(
        {"end_time": 1790000000, "end_time_format": "2026-09-03 08:00:00", "start_time": "invalid"},
        "202609",
    )
    assert "conflicting_time_representations" in conflicting.issues
    assert "invalid_timestamp" in conflicting.issues


def test_track_explicit_syntax_valid_zero_invalid_rows_and_truncation():
    points, total, issues = parse_track("0,0,0,0;120,30,10,80;", 2)
    assert len(points) == total == 2 and not issues
    assert points[0].latitude == points[0].longitude == 0
    for value in (None, ""):
        assert parse_track(value, 1) == ((), 0, ())
    assert parse_track([[120, 30]], 1)[2] == ("unverified_track_format",)
    points, total, issues = parse_track("180,91,1,1;nan,30,1,1;0,0,inf,1;0,0,1,1;;wrong", 10)
    assert len(points) == 1 and points[0].sequence == 3
    assert total == 6 and issues == ("invalid_track_points",)
    ride = parse_ride(
        {"trail": "120,30,1,5;121,31,2,6"}, "202609", source=Endpoint.TRIP_DETAIL, max_points=1
    )
    assert len(ride.track_points) == 1 and ride.track_truncated and ride.total_track_points == 2
    with pytest.raises(ValueError):
        parse_track("", 0)
    with pytest.raises(NinebotError):
        parse_track("a" * 1048577, 1)


@pytest.mark.parametrize(
    "payload", [{"list": {}}, {"list": [None]}, {"list": [{}] * 1001}, {"month": "202608"}]
)
def test_invalid_month_response_is_not_an_empty_success(payload):
    with pytest.raises(NinebotError):
        parse_rides(payload, "202609")


def test_empty_and_start_time_only_ordering():
    assert parse_rides({}, "202609") == ()
    one = parse_ride({"start_time": 1790000000, "travel_id": "one"}, "202609")
    two = parse_ride({"start_time": 1790000001, "travel_id": "two"}, "202609")
    assert latest_ride((two, one)).ride_id == "two"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({}, FieldState.MISSING),
        ({"ec": None}, FieldState.NULL),
        ({"ec": False}, FieldState.INVALID),
        ({"ec": -1}, FieldState.INVALID),
        ({"ec": 0}, FieldState.VALID),
    ],
)
def test_explicit_field_states_and_partial_metric_provenance(raw, expected):
    summary = parse_ride({"travel_id": "a", "ec": 10, "speed": 20, "avg_speed": 3}, "202609")
    detail = parse_ride(raw, "202609", source=Endpoint.TRIP_DETAIL)
    assert dict(detail.field_states)["energy_raw"] is expected
    merged = merge_detail(summary, detail)
    assert dict(merged.detail_field_states)["energy_raw"] is expected
    assert merged.energy_raw == (0 if expected is FieldState.VALID else 10)
    assert merged.server_max_speed_m_s == pytest.approx(20 / 3.6)
    assert merged.server_average_speed_raw == 3
    assert dict(merged.field_sources)["energy_raw"] == (
        "trip_detail" if expected is FieldState.VALID else "travel"
    )
    assert dict(merged.field_provenance)["energy_raw"] == "ec:Wh:maintainer-confirmed"
    empty_summary = parse_ride({}, "202609")
    assert dict(merge_detail(empty_summary, detail).field_states)["energy_raw"] is expected


@pytest.mark.parametrize("raw", [{}, {"trail": None}, {"trail": []}, {"trail": "wrong"}])
def test_missing_null_invalid_trail_does_not_erase_previous_track(raw):
    previous = parse_ride({"trail": "120,30,1,5"}, "202609", source=Endpoint.TRIP_DETAIL)
    detail = parse_ride(raw, "202609", source=Endpoint.TRIP_DETAIL)
    merged = merge_detail(previous, detail)
    assert merged.track_points == previous.track_points
    assert merged.speed_samples == previous.speed_samples
    assert merged.total_track_points == 1
    assert dict(merged.field_provenance)["track_points"].startswith("trail:")
    if not raw or raw.get("trail") is None:
        assert detail.total_track_points is None


def test_empty_and_invalid_candidate_preserve_previous_valid_geometry():
    previous = parse_ride({"trail": "120,30,1,5"}, "202609", source=Endpoint.TRIP_DETAIL)
    cleared = merge_detail(
        previous, parse_ride({"trail": ""}, "202609", source=Endpoint.TRIP_DETAIL)
    )
    assert cleared.track_points == previous.track_points
    assert cleared.total_track_points == 1 and not cleared.track_truncated
    assert dict(cleared.detail_field_states)["track_points"] is FieldState.EMPTY
    partial = merge_detail(
        previous, parse_ride({"trail": "bad;121,31,2,6"}, "202609", source=Endpoint.TRIP_DETAIL)
    )
    assert partial.track_points == previous.track_points
    assert partial.total_track_points == 1 and "invalid_track_points" in partial.issues


def test_detail_scope_id_conflict_and_combined_timestamps_cannot_cross():
    summary = parse_ride({"travel_id": "a", "end_time": 1790000000}, "202609")
    for detail in (
        replace(summary, query_month="202608"),
        replace(summary, detail_id="other"),
        parse_ride({"travel_id": "a", "id": "other"}, "202609"),
        parse_ride({"start_time": 1790000001}, "202609"),
    ):
        with pytest.raises(NinebotError):
            merge_detail(summary, detail)


def test_partial_time_merge_revalidates_average_and_removes_stale_provenance():
    summary = parse_ride(
        {"start_time": 1790000000, "end_time": 1790000010, "duration": 20, "mileages": 1}, "202609"
    )
    corrected = merge_detail(
        summary, parse_ride({"duration": 10}, "202609", source=Endpoint.TRIP_DETAIL)
    )
    assert "duration_time_difference" not in corrected.issues
    assert dict(corrected.field_sources)["duration_s"] == "trip_detail"
    assert dict(corrected.field_sources)["distance_m"] == "travel"
    manual = replace(
        corrected, duration_s=30, field_provenance=(), field_sources=(), field_states=()
    )
    result = merge_detail(corrected, manual)
    assert "duration_s" not in dict(result.field_provenance)
    assert "duration_time_difference" in result.issues
    missing = parse_ride({}, "202609")
    assert dict(merge_detail(missing, missing).field_states)["track_points"] is FieldState.MISSING


def test_presence_and_provenance_are_charged_to_history_budget():
    from custom_components.ninebot.history import HISTORY_BUDGET, HistoryState, HistoryStore

    ride = parse_ride({"travel_id": "a", "mileages": 1, "duration": 10}, "202609")
    state = HistoryState("entry", "vehicle", "202609", "202609", None, pending=(ride,) * 5000)
    bare = replace(
        state,
        pending=(replace(ride, field_states=(), field_sources=(), field_provenance=()),) * 5000,
    )
    assert bare.retained_cost < HISTORY_BUDGET < state.retained_cost
    assert HistoryStore().put(state, datetime(2026, 9, 26, tzinfo=UTC)) is None


@pytest.mark.parametrize(
    ("raw", "kind", "state", "valid", "invalid"),
    [
        ({}, "unknown", FieldState.MISSING, None, None),
        ({"trail": None}, "unknown", FieldState.NULL, None, None),
        ({"trail": ""}, "empty", FieldState.EMPTY, 0, 0),
        ({"trail": []}, "invalid", FieldState.INVALID, None, None),
        ({"trail": "wrong"}, "invalid", FieldState.INVALID, 0, 1),
        ({"trail": "120,30,1,4"}, "single_point", FieldState.VALID, 1, 0),
        ({"trail": "120,30,1,4;121,31,2,5"}, "sampled_unverified", FieldState.VALID, 2, 0),
        (
            {"trail": "120,30,1,4;121,31,2,5", "is_show_simple_point": True},
            "server_simplified",
            FieldState.VALID,
            2,
            0,
        ),
    ],
)
def test_whole_track_quality_presence(raw, kind, state, valid, invalid):
    ride = parse_ride(raw, "202609", source=Endpoint.TRIP_DETAIL)
    quality = ride.track_quality
    assert quality.kind.value == kind
    assert quality.field_state is state
    assert quality.valid_point_count == valid
    assert quality.invalid_point_count == invalid
    assert quality.scan_complete == isinstance(raw.get("trail"), str)


@pytest.mark.parametrize("value", [0, 1, "true", "false", {}, []])
def test_simplified_flag_does_not_coerce_non_boolean(value):
    ride = parse_ride(
        {"is_show_simple_point": value, "show_simple_point_days": True},
        "202609",
        source=Endpoint.TRIP_DETAIL,
    )
    assert ride.track_quality.server_simplified is None
    assert ride.track_quality.simplified_state is FieldState.INVALID
    assert ride.track_quality.server_window_days is None
    assert ride.track_quality.window_state is FieldState.INVALID


def test_full_scan_detects_invalid_tail_without_expanding_projection():
    ride = parse_ride(
        {"trail": "120,30,1,4;120,30,2,5;bad;121,31,3,6", "show_simple_point_days": 180},
        "202609",
        source=Endpoint.TRIP_DETAIL,
        max_points=1,
    )
    assert len(ride.track_points) == 1
    assert ride.total_track_points == 4 and ride.track_truncated
    assert ride.track_quality.valid_point_count == 3
    assert ride.track_quality.invalid_point_count == 1
    assert ride.track_quality.consecutive_duplicate_count == 1
    assert ride.track_quality.server_window_days == 180
    assert "invalid_track_points" in ride.issues
    points, _, _ = parse_track("bad;120,30,1,4;bad;121,31,3,6", 4)
    assert [point.sequence for point in points] == [1, 3]


def test_geometry_protection_does_not_freeze_mutable_scalars():
    previous = parse_ride(
        {
            "travel_id": "a",
            "mileages": 1,
            "duration": 10,
            "ec": 20,
            "trail": "120,30,1,4;121,31,2,5;122,32,3,6",
            "is_show_simple_point": False,
        },
        "202609",
        source=Endpoint.TRIP_DETAIL,
    )
    for raw, reason in (
        ({"trail": ""}, "retained_previous_missing_geometry"),
        (
            {"trail": "120,30,1,4;121,31,2,5", "is_show_simple_point": True},
            "retained_previous_server_simplified",
        ),
        ({"trail": "120,30,1,4;121,31,2,5"}, "retained_previous_unverified_reduction"),
        ({"trail": "120,30,1,4;121,31,2,5;122,32,3,6;bad"}, "retained_previous_geometry_conflict"),
        (
            {"trail": "120,30,1,4;121,31,2,5;122,32,3,6;122,32,4,7"},
            "retained_previous_geometry_conflict",
        ),
    ):
        candidate = parse_ride(
            {**raw, "travel_id": "a", "mileages": 2, "duration": 15, "ec": 30},
            "202609",
            source=Endpoint.TRIP_DETAIL,
        )
        result = merge_detail(previous, candidate)
        assert result.distance_m == 2000 and result.duration_s == 15 and result.energy_raw == 30
        assert result.track_points == previous.track_points
        assert result.track_quality == previous.track_quality
        assert result.geometry_selection == reason
    grown = parse_ride(
        {"trail": "120,30,1,4;121,31,2,5;122,32,3,6;123,33,4,7"},
        "202609",
        source=Endpoint.TRIP_DETAIL,
    )
    assert merge_detail(previous, grown).track_quality.valid_point_count == 4


def test_retains_the_most_informative_geometry_for_older_rides():
    def detail(points, simplified, energy):
        return parse_ride(
            {
                "travel_id": "older-ride",
                "trail": points,
                "is_show_simple_point": simplified,
                "show_simple_point_days": 180,
                "ec": energy,
            },
            "202503",
            source=Endpoint.TRIP_DETAIL,
        )

    lone = detail("120,30,1,4", False, 10)
    endpoints = detail("120,30,1,4;121,31,2,5", True, 20)
    assert merge_detail(lone, endpoints).track_points == endpoints.track_points
    for simple in (False, True):
        newer = merge_detail(endpoints, detail("121,31,2,5", simple, 30))
        assert newer.track_points == endpoints.track_points
        assert newer.track_quality.server_window_days == 180 and newer.energy_raw == 30

    full = detail("120,30,1,4;120.5,30.5,3,8;121,31,2,5", False, 40)
    assert merge_detail(endpoints, full).track_points == full.track_points
    assert merge_detail(full, endpoints).track_points == full.track_points


def test_track_chunk_offsets_keep_full_quality_and_raw_sequence():
    ride = parse_ride(
        {"trail": "bad;120,30,1,1;bad;121,31,2,2;122,32,3,3"},
        "202609",
        source=Endpoint.TRIP_DETAIL,
        max_points=2,
        point_offset=2,
    )
    assert [point.sequence for point in ride.track_points] == [3]
    assert ride.track_offset == 2 and ride.track_limit == 2
    assert ride.track_quality.invalid_point_count == 2
    assert ride.track_quality.valid_point_count == 3
    assert ride.total_track_points == 5
