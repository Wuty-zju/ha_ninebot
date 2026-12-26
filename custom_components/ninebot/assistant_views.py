"""Small reviewed Assistant projections; never forward an Action response wholesale."""

import math
import re
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from fractions import Fraction
from typing import Any
from zoneinfo import ZoneInfo

from .archive_browse import DATE_BASES
from .archive_timeline import SELECTION_BASIS
from .assistant_errors import AssistantError
from .battery import charge_gap_points, meets_trip_plan, trip_range_margin
from .const import BUSINESS_TIMEZONE, CONF_ACCOUNT, CONF_BUSINESS_UID, CONF_SESSION_KEY
from .exceptions import Endpoint as FailureEndpoint
from .exceptions import EnvelopeCode, ErrorKind
from .models import Battery, VehicleSnapshot
from .parsing import boolean
from .polling_policy import DAY_OBSERVATION_MAX_AGE
from .ride_archive import MAX_PAGE
from .ride_models import GeometryKind
from .track_review import MAX_EXAMPLES, MAX_REVIEW_PAGES
from .travel import opaque_id
from .travel_statistics import energy_change

METRIC_UNITS = {
    "distance_km": "km",
    "ride_count": None,
    "duration_s": "s",
    "energy_wh": "Wh",
    "energy_intensity_wh_per_km": "Wh/km",
}
# Label, native unit and observation group for a single cached reading.
STATUS_READINGS: dict[str, tuple[str, str | None, str]] = {
    "battery_soc_percent": ("Main battery charge", "%", "status"),
    "charging": ("Charging", None, "status"),
    "powered": ("Power on", None, "status"),
    "vehicle_locked": ("Vehicle locked", None, "status"),
    "seat_locked": ("Seat latch locked", None, "status"),
    "acc_active": ("Accessory power on", None, "status"),
    "precise_range_km": ("Precise range", "km", "status"),
    "estimated_range_km": ("Estimated range", "km", "status"),
    "ai_range_km": ("AI estimated range", "km", "status"),
    "emergency_soc_percent": ("Communication battery charge", "%", "battery"),
    "charging_power_w": ("Charging power", "W", "battery"),
}
CHARGING_METRICS = ("battery_soc_percent", "charging", "charging_power_w")
STATUS_GROUPS = {
    **{key: (group,) for key, (_, _, group) in STATUS_READINGS.items()},
    "battery_packs": ("battery",),
    "charging_report": ("status", "battery"),
    "charge_progress": ("status",),
}
PACK_UNITS = {"voltage_v": "V", "temperature_c": "°C", "cycles": None}
PACK_WINDOW = 4
RIDE_UNITS = {
    "distance_m": "m",
    "duration_s": "s",
    "energy_wh": "Wh",
    "max_speed_m_s": "m/s",
    "average_speed_m_s": "m/s",
    "energy_intensity_wh_per_km": "Wh/km",
}
TRACK_REVIEW_STATES = {
    "missing_detail": ("detail not saved", "未保存详情"),
    "server_simplified": ("explicitly simplified by the server", "服务端明确简化"),
    "two_samples": ("two samples, simplification unconfirmed", "仅有两个采样点，简化原因未确认"),
    "sampled_unverified": ("sampled route saved", "已保存多点轨迹"),
    "partial_scan": ("track scan incomplete", "轨迹扫描未完成"),
    "single_point": ("one saved point", "已保存单个点"),
    "empty": ("empty track", "轨迹为空"),
    "invalid": ("invalid track", "轨迹格式无效"),
    "unknown": ("unknown track shape", "轨迹结构未知"),
    "unclassified": ("detail awaiting classification", "已保存详情，轨迹待分类"),
}
TRACK_REVIEW_REASONS = {
    "missing_month": ("missing month", "缺月表"),
    "incomplete_month": ("incomplete month", "月份未查全"),
    "unknown_month": ("unknown month coverage", "月份覆盖未知"),
    "unclosed_dates": ("dates still open at observation", "回执未覆盖完整日期"),
    "unplaced_endings": ("uncertain end dates", "结束日期不确定"),
    "conflicting_times": ("conflicting ride times", "行程时间冲突"),
    "page_limit": ("page limit", "达到页数上限"),
    "time_limit": ("time limit", "达到时间上限"),
    "archive_changed": ("archive changed", "档案已变化"),
    "interrupted": ("read interrupted", "读取中断"),
}
REASONS = {
    "adjacent_month_not_observed",
    "available",
    "not_reported",
    "missing_month",
    "day_not_observed",
    "missing_daily_chart",
    "incomplete_month_list",
    "missing_metric",
    "zero_distance",
}


@dataclass
class AssistantView:
    data: dict[str, Any]
    quality: dict[str, Any] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _departure_summary(data: dict[str, Any], start: date, end: date, language: str) -> str:
    """Use the same clock-hour labels in native tool receipts and in HA answers."""
    zh = language == "zh-Hans"
    lines = [
        f"{start} – {end} · "
        + ("上海时间 · 本地行程档案" if zh else "Asia/Shanghai · local ride archive")
    ]
    if data["status"] == "range_too_large":
        lines.append(
            "已超过 500 趟，请缩短日期范围。"
            if zh
            else "Over 500 departures matched. Choose a shorter period."
        )
    elif data["status"] == "insufficient_evidence":
        lines.append(
            "档案依据不足，无法确认这段时间的出发次数。"
            if zh
            else "Archive coverage is insufficient to establish a departure count."
        )
    else:
        total = data["observed_rides"]
        lines.append(
            f"记录到 {total} 趟已结束行程，按出发时刻统计。"
            if zh
            else f"Recorded {total} completed rides by departure time."
        )
        if hours := data["peak_hours"]:
            labels = ", ".join(f"{hour:02d}:00–{hour:02d}:59" for hour in hours)
            count = data["departure_hours"][hours[0]]
            lines.append(
                f"最常出发的时段为 {labels}（每个时段 {count} 趟）。"
                if zh
                else f"Busiest hours: {labels} ({count} departures in each hour)."
            )
        if data["status"] == "partial":
            lines.append(
                "仅统计可定位出发时刻的已存行程，覆盖不完整。"
                if zh
                else "Coverage is partial. Only saved rides with usable times are counted."
            )
    return "\n".join(lines)


def departure_profile_view(
    report: dict[str, Any], start: date, end: date, language: str
) -> AssistantView | None:
    """Validate the local report before allowing its counts into a model receipt."""
    if (
        report.get("start_date") != start.isoformat()
        or report.get("end_date") != end.isoformat()
        or report.get("time_zone") != BUSINESS_TIMEZONE
        or not 0 <= (end - start).days < 31
    ):
        return None
    status = report.get("status")
    data = {"status": status}
    if status in ("observed", "partial"):
        hours, total, peaks = (
            report.get(key) for key in ("departure_hours", "observed_rides", "peak_hours")
        )
        if (
            not isinstance(hours, list)
            or len(hours) != 24
            or any(type(count) is not int or count < 0 for count in hours)
            or type(total) is not int
            or total != sum(hours)
            or total > 500
            or (status == "partial" and total == 0)
            or not isinstance(peaks, list)
            or any(type(hour) is not int for hour in peaks)
        ):
            return None
        highest = max(hours)
        if peaks != [hour for hour, count in enumerate(hours) if count == highest and count > 0]:
            return None
        data.update(observed_rides=total, departure_hours=hours, peak_hours=peaks)
    elif status not in ("insufficient_evidence", "range_too_large"):
        return None
    return AssistantView(
        data=data,
        evidence={
            "source_kind": "local_departure_hours",
            "coverage_basis": "completed_departures",
            "histogram_index": "Shanghai hour of day (0–23)",
            "summary": _departure_summary(data, start, end, language),
        },
    )


def numeric(value: object) -> int | float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:
        return None


def recorded_metres(row: Mapping[str, Any]) -> Fraction | None:
    """Preserve the precision of the reported kilometres across archive conversions."""
    distance = numeric(row.get("distance_m"))
    if distance is None or distance < 0:
        return None
    precision = row.get("precision")
    digits = precision.get("mileages") if isinstance(precision, dict) else None
    if type(digits) is int and 0 <= digits <= 12:
        km = round(distance / 1000, digits)
        if math.isclose(km * 1000, distance, rel_tol=1e-15):
            return Fraction(str(km)) * 1000
    return Fraction(str(distance))


def selected_distance(rows: list[dict[str, Any]]) -> tuple[float | None, int]:
    """Return a total in km only when every selected ride has a valid distance."""
    known = [value for row in rows if (value := recorded_metres(row)) is not None]
    if not known or len(known) != len(rows):
        return None, len(known)
    return float(sum(known, Fraction(0)) / 1000), len(known)


def _trip_charge_view(
    report: dict[str, Any], target: object, margin: int | float | None, zh: bool
) -> tuple[dict[str, Any], str] | None:
    """Verify the charge reading, gap and decision against the same status receipt."""
    if (
        type(target) is not int
        or not 1 <= target <= 100
        or type(report.get("target_percent")) is not int
        or report["target_percent"] != target
        or not {"battery_soc_percent", "remaining_to_target_pp", "meets_plan"} <= report.keys()
    ):
        return None
    soc = report["battery_soc_percent"]
    gap = charge_gap_points(target, soc, report["state"] not in ("stale", "unavailable"))
    matches = meets_trip_plan(margin, gap)
    if (
        (soc is not None and gap is None)
        or (report["remaining_to_target_pp"] is not None and gap is None)
        or numeric(report["remaining_to_target_pp"]) != gap
        or report["meets_plan"] is not matches
    ):
        return None
    if gap is None:
        text = "主电池电量未知。" if zh else "Main battery unknown."
    elif zh:
        text = f"主电池 {soc:g}%" + (f"，还差 {gap:g} 个百分点。" if gap else "。")
    else:
        unit = "percentage point" if gap == 1 else "percentage points"
        text = f"Main battery {soc:g}%" + (f", short by {gap:g} {unit}." if gap else ".")
    if matches is None:
        verdict = "依据不足" if zh else "Undetermined"
    elif matches:
        verdict = "两项均满足" if zh else "Both criteria met"
    else:
        verdict = "未满足" if zh else "Criteria not met"
    return {
        "battery_soc_percent": soc,
        "remaining_to_target_pp": gap,
        "meets_plan": matches,
    }, f"{text}{verdict}。" if zh else f"{text} {verdict}."


def trip_range_view(
    report: dict[str, Any],
    distance: object,
    reserve: object,
    language: str,
    *,
    target: object = None,
    include_plan: bool = True,
) -> AssistantView | None:
    """Keep only a coherent native precise-range comparison for this plan."""
    route, buffer = numeric(distance), numeric(reserve)
    if (
        report.get("source") != "local_status"
        or report.get("source_field") != "precise_estimate_mileage"
        or route is None
        or buffer is None
        or not (0 <= route <= 5000 and 0 <= buffer <= 5000)
        or numeric(report.get("distance_km")) != route
        or numeric(report.get("reserve_km")) != buffer
    ):
        return None
    state, received = report.get("state"), report.get("received_at")
    if received is not None:
        if not isinstance(received, str) or len(received) > 64:
            return None
        try:
            if datetime.fromisoformat(received).tzinfo is None:
                return None
        except ValueError:
            return None
    precise, margin = numeric(report.get("precise_range_km")), numeric(report.get("margin_km"))
    if state in ("within_reported_range", "exceeds_reported_range"):
        if (
            received is None
            or precise is None
            or not 0 <= precise <= 5000
            or margin is None
            or margin != trip_range_margin(precise, route, buffer)
            or (margin >= 0) != (state == "within_reported_range")
        ):
            return None
    elif (
        state not in ("not_reported", "stale", "unavailable")
        or (state in ("not_reported", "stale") and received is None)
        or report.get("precise_range_km") is not None
        or report.get("margin_km") is not None
    ):
        return None
    zh = language == "zh-Hans"
    plan = (
        f"计划路程 {route:g} km，预留 {buffer:g} km。"
        if zh
        else f"Planned distance {route:g} km with {buffer:g} km in reserve."
    )
    if precise is not None and margin is not None:
        if zh:
            outcome = f"还差 {-margin:g} km" if margin < 0 else f"余量 {margin:g} km"
            reading = f"上报精准续航 {precise:g} km，{outcome}。"
        else:
            outcome = f"short by {-margin:g} km" if margin < 0 else f"margin {margin:g} km"
            reading = f"Reported precise range {precise:g} km, {outcome}."
    elif state == "stale":
        reading = "上次续航读数已过期。" if zh else "The last range reading is stale."
    elif state == "not_reported":
        reading = (
            "车辆尚未上报精准续航。" if zh else "The vehicle has not reported a precise range."
        )
    else:
        reading = "当前无法读取车辆状态。" if zh else "The vehicle status is currently unavailable."
    charge: dict[str, Any] = {}
    if target is not None:
        extra = _trip_charge_view(report, target, margin, zh)
        if extra is None:
            return None
        charge, charge_text = extra
        plan += f"主电池至少 {target}%。" if zh else f" Minimum main battery {target}%."
        reading += charge_text if zh else " " + charge_text
    elif "meets_plan" in report:
        return None
    summary = f"{plan} {reading}" if include_plan else reading
    if include_plan and received is not None:
        summary += f" · {received}"
    return AssistantView(
        data={"state": state, "precise_range_km": precise, "margin_km": margin, **charge},
        quality={"received_at": received},
        evidence={
            "source_kind": "local_status",
            "source_field": "precise_estimate_mileage",
            "summary": summary,
        },
    )


def flag(value: object) -> bool | None:
    return value if type(value) is bool else None


def choice(value: object, allowed: set[str], fallback: str) -> str:
    return value if isinstance(value, str) and value in allowed else fallback


def list_count(value: object) -> int | None:
    return len(value) if isinstance(value, list) else None


def mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def timestamp(value: object) -> str | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and len(value) <= 64:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    return parsed.isoformat() if parsed.tzinfo is not None else None


def archive_vehicle_label(name: str | None, sn: str, data: Mapping[str, Any]) -> str:
    """Use the HA vehicle name without disclosing account or vehicle identifiers."""
    return safe_label(
        name or "Vehicle",
        sn,
        *(str(data.get(key, "")) for key in (CONF_ACCOUNT, CONF_BUSINESS_UID, CONF_SESSION_KEY)),
    )


def safe_label(value: str, *identifiers: str) -> str:
    """Vehicle labels are consented; account titles and serials are not."""
    for identifier in identifiers:
        if identifier:
            value = value.replace(identifier, "")
    value = re.sub(r"[0-9]{7,}", "", value)
    return "".join(char for char in value if char.isprintable()).strip()[:96] or "Vehicle"


def query_failure_view(value: object) -> dict[str, Any] | None:
    """A local failure fact, never an exception, log line or whole diagnostic."""
    row = mapping(value)
    kind = choice(row.get("error_kind"), {kind.value for kind in ErrorKind}, "unknown")
    if kind == "unknown":
        return None
    status = row.get("proxy_http_status")
    return {
        "error_kind": kind,
        "stage": choice(row.get("stage"), {"request", "normalize", "archive"}, "unknown"),
        "endpoint": choice(row.get("endpoint"), {e.value for e in FailureEndpoint}, "unknown"),
        "proxy_http_status": status if type(status) is int and 100 <= status <= 599 else None,
        "envelope_code": choice(
            row.get("envelope_code"), {code.value for code in EnvelopeCode}, "other"
        )
        if row.get("envelope_code") is not None
        else None,
        "attempted_at": timestamp(row.get("attempted_at")),
        "retryable": flag(row.get("retryable")),
    }


def _pack_rows(packs: tuple[Battery, ...], start: int, limit: int) -> list[dict[str, Any]]:
    return [
        {
            "index": index,
            "voltage_v": numeric(pack.voltage),
            "temperature_c": numeric(pack.temperature),
            "cycles": numeric(pack.cycles) if pack.cycle_supported is True else None,
            "cycle_supported": flag(pack.cycle_supported),
        }
        for index, pack in enumerate(packs[start - 1 : start - 1 + limit], start)
    ]


def status_view(
    snapshot: VehicleSnapshot,
    fresh: dict[str, bool],
    failures: dict[str, Any] | None = None,
    *,
    metric: str | None = None,
    pack_index: int | None = None,
    target_percent: int | None = None,
    include_precise_range: bool = True,
    include_main_battery: bool = True,
) -> AssistantView:
    status, battery = snapshot.status, snapshot.battery
    values = {
        "battery_soc_percent": numeric(status.battery),
        "charging": flag(status.charging),
        "powered": flag(status.powered),
        "vehicle_locked": flag(status.locked),
        "seat_locked": status.seat_latch_locked,
        "acc_active": status.acc_active,
        "precise_range_km": numeric(status.range_precise),
        "estimated_range_km": numeric(status.range_estimated),
        "ai_range_km": numeric(status.range_ai),
        "emergency_soc_percent": numeric(battery.emergency_soc),
        "charging_power_w": numeric(battery.charging_power_raw),
    }
    if metric is None and not include_precise_range:
        del values["precise_range_km"]
    if metric is None and not include_main_battery:
        del values["battery_soc_percent"]
    groups = {}
    for group in fresh:
        stamp = getattr(snapshot, f"{group}_freshness")
        groups[group] = {
            "status": "available" if fresh[group] else "stale" if stamp.succeeded_at else "missing",
            "received_at": timestamp(stamp.succeeded_at),
            "last_attempt_at": timestamp(stamp.attempted_at),
            "error_kind": stamp.error.value if stamp.error else None,
            "failure_context": query_failure_view(failures.get(group)) if failures else None,
        }
    if metric == "battery_packs":
        observed = groups["battery"]["received_at"] is not None
        packs = battery.batteries
        return AssistantView(
            data={
                "packs": _pack_rows(packs, pack_index or 1, 1 if pack_index else PACK_WINDOW)
                if observed
                else [],
                "cached_pack_count": battery.returned_pack_count if observed else None,
                "units": PACK_UNITS.copy(),
                "equipment": {
                    "chemistry": battery.battery_type if observed else None,
                    "find_my_supported": boolean(
                        battery.observations.get("battery_find_my_support")
                    )
                    if observed
                    else None,
                    "cycle_count_supported": boolean(
                        battery.observations.get("have_bms_cycle_support")
                    )
                    if observed
                    else None,
                },
            },
            quality={"groups": groups},
            evidence={"source_kind": "runtime_snapshot", "pack_order": "current_battery_report"},
        )
    if metric == "charging_report":
        readings = {
            key: values[key] if groups[STATUS_READINGS[key][2]]["received_at"] else None
            for key in CHARGING_METRICS
        }
    else:
        readings = values if metric is None else {metric: values[metric]}
    metrics = {
        key: {"status": "missing" if value is None else groups[STATUS_READINGS[key][2]]["status"]}
        for key, value in readings.items()
    }
    if metric == "charging_report":
        duration_sources = {
            "status": status.observations.get("remain_charge_time", status.charge_remaining),
            "battery": battery.observations.get("remain_charge_time"),
        }
        eta = {}
        for group, raw in duration_sources.items():
            if groups[group]["received_at"] is None:
                eta[group] = "not_observed"
            elif raw is None or isinstance(raw, str) and not raw.strip():
                eta[group] = "not_reported"
            else:
                eta[group] = "unverified_format"
        return AssistantView(
            data={
                **readings,
                "units": {key: STATUS_READINGS[key][1] for key in readings},
                "remaining_time_sources": eta,
                **(
                    {
                        "remaining_to_target_pp": charge_gap_points(
                            target_percent,
                            readings["battery_soc_percent"],
                            metrics["battery_soc_percent"]["status"] == "available",
                        )
                    }
                    if target_percent is not None
                    else {}
                ),
            },
            quality={"groups": groups, "metrics": metrics},
            evidence={"source_kind": "runtime_snapshot"},
        )
    if metric is not None:
        return AssistantView(
            data={**readings, "units": {metric: STATUS_READINGS[metric][1]}},
            quality={"groups": groups, "metrics": metrics},
            evidence={"source_kind": "runtime_snapshot"},
            warnings=["cached_values_are_not_a_cloud_refresh"]
            + (["acc_does_not_prove_motion"] if metric == "acc_active" else [])
            + (["seat_state_is_latch_only"] if metric == "seat_locked" else []),
        )
    return AssistantView(
        data={
            **values,
            "units": {
                **{key: STATUS_READINGS[key][1] for key in values if STATUS_READINGS[key][1]},
                **PACK_UNITS,
            },
            "cached_pack_count": battery.returned_pack_count
            if groups["battery"]["received_at"] is not None
            else None,
            "packs": _pack_rows(battery.batteries, 1, PACK_WINDOW),
            "more_packs_available": len(battery.batteries) > PACK_WINDOW,
        },
        quality={"groups": groups, "metrics": metrics},
        evidence={
            "source_kind": "runtime_snapshot",
            "seat_state_basis": "lock_latch_only",
            "failure_context_basis": "local_query_stage_and_proxy_response",
        },
        warnings=["acc_does_not_prove_motion", "cached_values_are_not_a_cloud_refresh"],
    )


def _observation_window(
    row: dict[str, Any], received: str | None, daily: bool, now: datetime
) -> str:
    """Date coverage and age are independent of the presence of a metric."""
    if not received:
        return "unobserved"
    observed = datetime.fromisoformat(received)
    if observed > now:
        return "clock_conflict"
    closed = row.get("period_closed")
    if daily:
        day = row.get("date")
        sampled = observed.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date().isoformat()
        if isinstance(day, str):
            if sampled < day:
                return "before_period"
            if sampled == day and closed is True:
                return "awaiting_close"
    elif closed is True and row.get("observed_after_period_end") is not True:
        return "awaiting_close"
    if closed is True:
        return "historical"
    if closed is False:
        if (now - observed).total_seconds() > DAY_OBSERVATION_MAX_AGE:
            return "stale"
        return "current"
    return "unverified"


def statistics_period_complete(quality: dict[str, Any], source: object) -> bool:
    """Closing a day needs its ride window; closing a month needs a later observation."""
    if (
        quality.get("period_closed") is not True
        or not timestamp(quality.get("received_at"))
        or quality.get("observation", "historical") != "historical"
    ):
        return False
    if source == "account_archive":
        return quality.get("ride_window_complete") is True
    return source == "server_month_summary" and quality.get("observed_after_period_end") is True


def statistic_diagnosis(
    quality: dict[str, Any], source: object, metric: str, value: object
) -> dict[str, str]:
    """Keep a measured zero, a running total and an unobserved interval distinct."""
    timing = quality.get("observation", "unverified")
    complete = statistics_period_complete(quality, source)
    metric_state = mapping(mapping(quality.get("metrics")).get(metric))
    if numeric(value) is None:
        result = "unknown"
    elif complete and metric_state == {"status": "available", "reason": "available"}:
        result = "verified_zero" if value == 0 else "verified"
    elif timing == "current" and metric_state.get("status") == "available":
        result = "observed_zero" if value == 0 else "observed"
    else:
        result = "unverified"
    if complete:
        coverage = "complete"
    elif timing in ("unobserved", "clock_conflict", "unverified"):
        coverage = "unverified"
    elif (
        timing in ("before_period", "awaiting_close")
        or quality.get("ride_window_complete") is False
    ):
        coverage = "incomplete"
    elif quality.get("period_closed") is False:
        coverage = "open"
    else:
        coverage = "unverified"
    return {"observation": timing, "coverage": coverage, "value_state": result}


def weekly_activity_view(
    rows: list, monday: date, through: date, today: date, language: str
) -> AssistantView:
    """Keep daily chart distance independent of rides grouped by their end date."""
    by_date = {
        row["date"]: row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("date"), str)
    }
    days = []
    for offset in range((through - monday).days + 1):
        day = monday + timedelta(days=offset)
        row = by_date.get(day.isoformat(), {})
        available = mapping(row.get("availability"))
        received = timestamp(row.get("received_at"))
        count = row.get("ride_count")
        if (
            type(count) is not int
            or count < 0
            or available.get("ride_count") != "available"
            or row.get("ride_window_complete") is not True
            or (day < today and row.get("period_closed") is not True)
            or received is None
        ):
            count = None
        distance = numeric(row.get("distance_km"))
        basis = row.get("distance_basis")
        if (
            distance is None
            or distance < 0
            or available.get("distance_km") != "available"
            or basis not in ("server_daily_chart", "returned_unique_rides")
            or received is None
        ):
            distance = basis = None
        if day == today:
            state = "day_open"
        elif count is not None and count > 0:
            state = "rides_ended"
        elif distance is not None and distance > 0:
            state = "mileage_reported"
        elif count == 0:
            state = "no_ended_rides"
        else:
            state = "unverified"
        days.append(
            {
                "date": day.isoformat(),
                "state": state,
                "ride_count": count,
                **(
                    {"ride_count_reason": available["ride_count"]}
                    if count is None
                    and available.get("ride_count")
                    in (
                        "missing_month",
                        "day_not_observed",
                        "adjacent_month_not_observed",
                        "incomplete_month_list",
                    )
                    else {}
                ),
                "distance_km": distance,
                "distance_basis": basis,
                "received_at": received,
                **(
                    {"adjacent_received_at": timestamp(row.get("adjacent_received_at"))}
                    if day.day == 1
                    else {}
                ),
            }
        )
    return AssistantView(
        data={"metric": "weekly_activity", "days": days},
        evidence={
            "source_kind": "local_week_activity",
            "date_assignment": "ride_end_business_date",
            "language": language,
        },
    )


def weekly_energy_view(
    result: dict[str, Any], first: date, last: date, language: str
) -> AssistantView | None:
    """Project only signed-off dates, numeric measurements and source timestamps."""
    comparison = mapping(result.get("comparison"))
    raw_periods = mapping(comparison.get("periods"))
    periods = {}
    for key, offset in (("previous", timedelta(days=7)), ("selected", timedelta(0))):
        row = mapping(raw_periods.get(key))
        start, end = (first - offset).isoformat(), (last - offset).isoformat()
        if row.get("start_date") != start or row.get("end_date") != end:
            return None
        energy_days, paired_days = row.get("energy_known_days"), row.get("paired_days")
        if (
            type(energy_days) is not int
            or type(paired_days) is not int
            or not 0 <= paired_days <= energy_days <= 7
        ):
            return None
        dates = row.get("source_observations")
        if not isinstance(dates, list) or len(dates) > 14:
            return None
        periods[key] = {
            "start_date": start,
            "end_date": end,
            "energy_wh": numeric(row.get("energy_wh")) if energy_days == 7 else None,
            "energy_known_days": energy_days,
            "energy_intensity_wh_per_km": numeric(row.get("energy_intensity_wh_per_km"))
            if paired_days == 7
            else None,
            "paired_days": paired_days,
            "paired_distance_km": numeric(row.get("paired_distance_km")),
            "paired_energy_wh": numeric(row.get("paired_energy_wh")),
            "source_observations": [
                value for raw in dates if (value := timestamp(raw)) is not None
            ],
        }
    differences = {
        key: energy_change(numeric(periods["previous"][key]), numeric(periods["selected"][key]))
        for key in ("energy_wh", "energy_intensity_wh_per_km")
    }
    return AssistantView(
        data={"metric": "weekly_energy_comparison", "periods": periods, "difference": differences},
        evidence={
            "source_kind": "local_week_energy_comparison",
            "date_assignment": "whole_ride_end_business_date",
            "language": language,
        },
    )


def riding_days_view(
    raw: object, period: object, through: object, language: str
) -> AssistantView | None:
    row = mapping(raw)
    if not isinstance(period, str) or not isinstance(through, str):
        return None
    try:
        start, end = date.fromisoformat(period + "-01"), date.fromisoformat(through)
    except (TypeError, ValueError):
        return None
    size = (end - start).days + 1
    if (
        not 1 <= size <= 31
        or end.month != start.month
        or end.isoformat() != through
        or row.get("basis") != "whole_ride_end_business_date"
        or row.get("start_date") != start.isoformat()
        or row.get("end_date") != through
    ):
        return None
    names = (
        "active_days",
        "idle_days",
        "unknown_days",
        "pending_days",
        "mileage_only_days",
        "longest_confirmed_days",
        "longest_possible_days",
    )
    counts: dict[str, int] = {}
    for key in names:
        n = row.get(key)
        if type(n) is not int or not 0 <= n <= size:
            return None
        counts[key] = n
    active, idle, unknown, pending, mileage, low, high = (counts[key] for key in names)
    if (
        active + idle + unknown + pending != size
        or pending > 1
        or mileage > unknown
        or not (0 <= low <= active and low <= high <= active + unknown + pending)
        or bool(active) != bool(low)
        or (not unknown and not pending and high != low)
    ):
        return None
    first, last = row.get("confirmed_start"), row.get("confirmed_end")
    if low:
        if not isinstance(first, str) or not isinstance(last, str):
            return None
        try:
            a, b = date.fromisoformat(first), date.fromisoformat(last)
        except (TypeError, ValueError):
            return None
        if (
            not start <= a <= b <= end
            or a.isoformat() != first
            or b.isoformat() != last
            or (b - a).days + 1 != low
        ):
            return None
    elif first is not None or last is not None:
        return None
    observed = timestamp(row.get("observed_at"))
    if (active or idle or mileage) and not observed:
        return None
    return AssistantView(
        data={
            "metric": "monthly_riding_days",
            "basis": "whole_ride_end_business_date",
            "start_date": start.isoformat(),
            "end_date": through,
            **counts,
            "confirmed_start": first,
            "confirmed_end": last,
            "observed_at": observed,
        },
        evidence={"source_kind": "local_riding_days", "language": language},
        quality={"partial": bool(unknown or pending)},
    )


def monthly_records_view(raw: object, month: str, language: str) -> AssistantView | None:
    row = mapping(raw)
    if row.get("month") != month or row.get("basis") != "reported_month_membership":
        return None
    seen, reported = row.get("observed_rides"), row.get("reported_rides")
    if (
        type(seen) is not int
        or seen < 0
        or (reported is not None and (type(reported) is not int or reported < 0))
    ):
        return None
    verified, closed = row.get("membership_verified"), row.get("observed_after_month_end")
    if (
        not isinstance(verified, bool)
        or not isinstance(closed, bool)
        or (verified and seen != reported)
    ):
        return None
    metrics = {}
    for key in ("distance_km", "duration_s"):
        record = mapping(mapping(row.get("metrics")).get(key))
        maximum = numeric(record.get("observed_max"))
        month_max = record.get("month_max")
        known, ties, complete = (
            record.get("known_rides"),
            record.get("observed_ties"),
            record.get("complete"),
        )
        if (
            type(known) is not int
            or type(ties) is not int
            or not 0 <= ties <= known <= seen
            or not isinstance(complete, bool)
            or (complete and not (verified and closed and known == seen))
            or (known == 0) != (maximum is None)
            or (ties == 0) != (known == 0)
            or (maximum is not None and maximum < 0)
            or (month_max is not None and numeric(month_max) is None)
            or month_max != (maximum if complete else None)
        ):
            return None
        metrics[key] = {
            "observed_max": maximum,
            "month_max": maximum if complete else None,
            "known_rides": known,
            "observed_ties": ties,
            "complete": complete,
        }
    return AssistantView(
        data={
            "metric": "monthly_ride_records",
            "month": month,
            "basis": "reported_month_membership",
            "observed_rides": seen,
            "reported_rides": reported,
            "metrics": metrics,
            "membership_verified": verified,
            "observed_after_month_end": closed,
            "received_at": timestamp(row.get("received_at")),
        },
        quality={"partial": not all(value["complete"] for value in metrics.values())},
        evidence={"source_kind": "local_month_records", "language": language},
    )


def statistics_view(
    row: dict[str, Any], *, daily: bool, now: datetime, metric: str | None = None
) -> AssistantView:
    units = METRIC_UNITS if metric is None else {metric: METRIC_UNITS[metric]}
    values = {name: numeric(row.get(name)) for name in units}
    received = timestamp(row.get("received_at"))
    availability = mapping(row.get("availability"))
    observation = _observation_window(row, received, daily, now)
    metrics = {}
    for name, value in values.items():
        reason = availability.get(name, "available" if value is not None else "not_reported")
        if (
            not daily
            and name == "energy_intensity_wh_per_km"
            and value is None
            and numeric(row.get("distance_km")) == 0
        ):
            reason = "zero_distance"
        metrics[name] = {
            "status": "missing"
            if value is None
            else "stale"
            if observation == "stale"
            else "partial"
            if observation not in ("current", "historical")
            else "available",
            "reason": choice(reason, REASONS, "unknown_reason"),
        }
    return AssistantView(
        data={**values, "units": units},
        quality={
            "metrics": metrics,
            "received_at": received,
            "observation": observation,
            "period_closed": flag(row.get("period_closed")),
            "ride_window_complete": flag(row.get("ride_window_complete")) if daily else None,
            "observed_after_period_end": flag(row.get("observed_after_period_end")),
            "adjacent_received_at": timestamp(row.get("adjacent_received_at")) if daily else None,
            "completeness_basis": choice(
                row.get("completeness_basis"),
                {
                    "upstream_complete",
                    "verified_pages",
                    "local_reconciled",
                    "incomplete",
                    "unverified",
                },
                "unknown",
            )
            if daily
            else "server_month_summary",
        },
        evidence={
            "source_kind": "account_archive" if daily else "server_month_summary",
            "coverage_basis": "business_day_projection" if daily else "server_month_summary",
            "revision": numeric(row.get("revision")),
            "distance_basis": choice(
                row.get("distance_basis"),
                {"server_daily_chart", "returned_unique_rides"},
                "server_month_summary" if not daily else "unknown",
            ),
            "ride_date_assignment": "whole_ride_end_business_date" if daily else "server_month",
            "energy_intensity_basis": "returned_unique_rides" if daily else "server_month_summary",
        },
        warnings=["local_observation_only"]
        + (["server_daily_distance_and_ride_end_date_can_differ"] if daily else []),
    )


def ride_view(row: dict[str, Any]) -> dict[str, Any]:
    """Keep only scalar ride metrics; no raw units, samples, GPS or source-key paths."""
    return {
        "ride_id": opaque_id(row.get("ride_id")),
        "query_month": row.get("query_month")
        if isinstance(row.get("query_month"), str)
        and re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", row["query_month"])
        else None,
        "started_at": timestamp(row.get("start_time")),
        "ended_at": timestamp(row.get("end_time")),
        **{name: numeric(row.get(name)) for name in RIDE_UNITS},
        "detail_saved": flag(row.get("detail_saved")),
    }


def _saved_track_row(row: dict[str, Any]) -> dict[str, Any]:
    ride_id, month = opaque_id(row.get("ride_id")), row.get("query_month")
    status, points = row.get("status"), row.get("valid_points")
    latest = row.get("latest_simplified")
    if (
        not ride_id
        or not isinstance(month, str)
        or not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", month)
        or not isinstance(status, str)
        or status not in TRACK_REVIEW_STATES
        or row.get("detail_saved") is not (status != "missing_detail")
        or (points is not None and (type(points) is not int or points < 0))
        or (latest is not None and type(latest) is not bool)
    ):
        raise AssistantError("local_data_missing")
    return {
        "ride_id": ride_id,
        "query_month": month,
        "ended_at": timestamp(row.get("ended_at")),
        "status": status,
        "saved_valid_points": points,
        "latest_simplified": latest,
    }


def track_summary_view(value: object, page: dict[str, int], more: bool) -> dict[str, Any] | None:
    """Fail closed on a conflicting total. Expose only counts and three safe references."""
    row = mapping(value)
    counts, reasons = row.get("counts"), row.get("reasons")
    n, pages = row.get("observed_rides"), row.get("pages_read")
    missing, retained = row.get("missing_details"), row.get("preserved_after_simplification")
    examples = row.get("missing_examples")
    if (
        not isinstance(counts, dict)
        or not isinstance(reasons, list)
        or len(reasons) > len(TRACK_REVIEW_REASONS)
        or any(not isinstance(r, str) or r not in TRACK_REVIEW_REASONS for r in reasons)
        or len(set(reasons)) != len(reasons)
        or any(
            k not in TRACK_REVIEW_STATES or type(v) is not int or v < 1 for k, v in counts.items()
        )
        or type(pages) is not int
        or not 1 <= pages <= MAX_REVIEW_PAGES
        or type(n) is not int
        or n != sum(counts.values())
        or n > MAX_PAGE * pages
        or any(counts.get(k, 0) < number for k, number in page.items())
        or (not more and (counts != page or pages != 1))
        or (more and not reasons and (pages == 1 or n <= sum(page.values())))
        or (
            not reasons and (type(missing) is not int or missing != counts.get("missing_detail", 0))
        )
        or (reasons and missing is not None)
        or type(retained) is not int
        or not 0 <= retained <= counts.get("sampled_unverified", 0)
        or not isinstance(examples, list)
        or len(examples) != min(MAX_EXAMPLES, counts.get("missing_detail", 0))
    ):
        return None
    status = "complete" if not reasons else "partial" if n else "insufficient_evidence"
    if row.get("status") != status:
        return None
    safe_examples = []
    for item in examples:
        example = mapping(item)
        ride = opaque_id(example.get("ride_id"))
        month = example.get("query_month")
        ended = timestamp(example.get("ended_at"))
        if (
            not ride
            or not ended
            or not isinstance(month, str)
            or not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", month)
        ):
            return None
        safe_examples.append({"ride_id": ride, "query_month": month, "ended_at": ended})
    return {
        "status": status,
        "observed_rides": n,
        "pages_read": pages,
        "counts": counts,
        "missing_details": missing,
        "preserved_after_simplification": retained,
        "reasons": reasons,
        "missing_examples": safe_examples,
    }


def trips_view(
    response: dict[str, Any], rides: list[dict[str, Any]], *, track_review: bool = False
) -> AssistantView:
    coverage = mapping(response.get("coverage"))
    cursor = response.get("next_cursor")
    skipped = coverage.get("skipped_conflicting_times_this_page")
    month_rows = response.get("months")
    months = [
        {
            "month": row["month"],
            "received_at": timestamp(row.get("received_at")),
            "observed_list_complete": flag(row.get("observed_list_complete")),
        }
        for row in (month_rows[:3] if isinstance(month_rows, list) else [])
        if isinstance(row, dict)
        and isinstance(row.get("month"), str)
        and re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", row["month"])
    ]
    if track_review:
        saved = [_saved_track_row(row) for row in rides]
        counts = dict(Counter(row["status"] for row in saved))
        if response.get("counts_on_page") != counts:
            raise AssistantError("local_data_missing")
        content: dict[str, Any] = {"track_availability": saved, "counts_on_page": counts}
        if "track_summary" in response:
            summary = track_summary_view(response["track_summary"], counts, cursor is not None)
            if summary is None:
                raise AssistantError("local_data_missing")
            content["track_summary"] = summary
    else:
        content = {
            "rides": [
                {**ride_view(row), "received_at": timestamp(row.get("received_at"))}
                for row in rides
            ],
            "units": RIDE_UNITS,
        }
    return AssistantView(
        data={
            **content,
            "returned": len(rides),
            "has_more": cursor is not None,
            "next_cursor": cursor,
        },
        quality={
            "page_as_of": timestamp(mapping(response.get("range")).get("as_of")),
            "months": months,
            "all_observed_lists_complete": flag(coverage.get("all_observed_lists_complete")),
            "has_unplaced_departures": flag(coverage.get("has_unplaced_departures")),
            **(
                {"has_unplaced_endings": flag(coverage.get("has_unplaced_endings"))}
                if track_review
                else {}
            ),
            "skipped_conflicting_times_this_page": (
                skipped if type(skipped) is int and skipped >= 0 else None
            ),
            "upstream_history_complete": "unverified",
            "missing_month_count": list_count(coverage.get("missing_months")),
            "partial_month_count": list_count(coverage.get("partial_months")),
            "unknown_month_count": list_count(coverage.get("unknown_months")),
        },
        evidence={
            "source_kind": "account_archive",
            "revision": numeric(response.get("revision")),
            "selection_basis": SELECTION_BASIS,
            "sort": choice(response.get("sort"), {"asc", "desc"}, "unknown"),
            "date_basis": choice(response.get("date_basis"), set(DATE_BASES), "unknown"),
        },
        warnings=[
            "returned_page_is_not_a_period_total",
            "local_coverage_does_not_prove_cloud_total",
        ],
    )


def detail_view(response: dict[str, Any]) -> AssistantView:
    row, context = mapping(response.get("ride")), mapping(response.get("detail_context"))
    track, integrity = mapping(row.get("track_summary")), mapping(context.get("local_integrity"))
    geometry = track.get("geometry_kind")
    return AssistantView(
        data={**ride_view(row), "units": RIDE_UNITS},
        quality={
            "received_at": timestamp(response.get("received_at")),
            "partial_payload": flag(integrity.get("partial")),
            "geometry_kind": choice(geometry, {kind.value for kind in GeometryKind}, "unknown"),
            "valid_points": numeric(track.get("valid_points")),
            "invalid_points": numeric(track.get("invalid_points")),
            "scan_complete": flag(track.get("scan_complete")),
            "server_simplified": flag(track.get("server_simplified")),
        },
        evidence={
            "source_kind": "account_archive",
            "revision": numeric(context.get("archive_revision")),
        },
        warnings=["track_and_speed_samples_not_included"],
    )


def archive_counts_view(value: object) -> dict[str, int] | None:
    """Validate the aggregate and its subsets together before exposing it."""
    row = mapping(value)
    fields = ("total", "saved_details", "simplified", "details_pending_classification")
    counts: dict[str, int] = {}
    for name in fields:
        count = row.get(name)
        if type(count) is not int or not 0 <= count < 2**63:
            return None
        counts[name] = count
    simplified_or_pending = counts["simplified"] + counts["details_pending_classification"]
    if not simplified_or_pending <= counts["saved_details"] <= counts["total"]:
        return None
    return counts


# These are the public states emitted by HistoryProgress/HistoryState.
SYNC_STATES = {
    "not_started",
    "disabled",
    "paused",
    "discovering",
    "preserving",
    "verifying",
    "incremental",
    "waiting_budget",
    "waiting_retry",
    "waiting_connection",
    "vehicle_not_present",
    "needs_login",
    "storage_full",
    "storage_error",
    "complete",
    "with_gaps",
    "tracks_limited",
    "reconciled",
    "idle",
    "querying",
    "discover",
    "preserve",
    "verify",
    "synced",
}


def sync_view(response: dict[str, Any]) -> AssistantView:
    health = mapping(response.get("details"))
    return AssistantView(
        data={
            "state": choice(
                response.get("sync_state") or response.get("state"), SYNC_STATES, "unknown"
            ),
            "phase": choice(
                response.get("sync_phase"), {"discovering", "preserving", "incremental"}, "unknown"
            ),
            "paused": flag(response.get("paused")),
            "background_enabled": flag(response.get("background_enabled")),
            "automatic_sync_enabled": flag(response.get("automatic_sync_enabled")),
            **{
                name: numeric(response.get(name))
                for name in (
                    "scanned_months",
                    "total_months",
                    "verified_months",
                    "gap_months",
                    "scan_progress",
                    "detail_progress",
                )
            },
            **{
                name: timestamp(response.get(name))
                for name in ("last_success", "last_completed", "next_request_at", "retry_at")
            },
            "details": {
                name: numeric(health.get(name))
                for name in (
                    "discovered",
                    "saved",
                    "missing",
                    "unmapped",
                    "quality_pending",
                    "simplified",
                    "single_point",
                    "unavailable_track",
                    "latest_degraded",
                    "reference_issues",
                )
            },
            "archive_counts": archive_counts_view(response.get("archive_counts")),
            "discovery_complete": flag(response.get("discovery_complete")),
        },
        quality={"upstream_history_complete": "unverified"},
        evidence={
            "source_kind": "account_archive",
            "operation": "sync_status",
            "archive_counts_scope": "all_saved_vehicle_trips",
            "details_scope": "discovered_history_plan",
        },
        warnings=["budget_wait_is_local_scheduling_not_api_permission"],
    )
