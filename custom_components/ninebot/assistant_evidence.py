"""Render bounded Ninebot answers from host-recorded native tool results."""

import json
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta
from html import escape
from typing import Any
from zoneinfo import ZoneInfo

from .archive_browse import first_observation_day, recorded_date_basis
from .archive_timeline import SELECTION_BASIS
from .assistant_diagnosis import METRIC_ZH, explain_metric, local_time, sync_schedule
from .assistant_views import (
    CHARGING_METRICS,
    PACK_UNITS,
    PACK_WINDOW,
    RIDE_UNITS,
    STATUS_READINGS,
    SYNC_STATES,
    TRACK_REVIEW_REASONS,
    TRACK_REVIEW_STATES,
    archive_counts_view,
    departure_profile_view,
    monthly_records_view,
    numeric,
    recorded_metres,
    riding_days_view,
    selected_distance,
    statistics_period_complete,
    track_summary_view,
    trip_range_view,
)
from .battery import charge_gap_points
from .const import BUSINESS_TIMEZONE
from .parsing import full_month
from .travel import opaque_id
from .travel_statistics import clock_overlap

CONTRACT = "ninebot-evidence-answer-v1"
MAX_ANSWER_BYTES = 16 * 1024
MAX_RECEIPTS = 4
DENIED_TEXT = (
    "Access was denied. Check the selected vehicle reference and Home Assistant permissions. "
    "The result does not identify which check failed or establish what data exists."
)
ERROR_TEXT = {
    "auth_required": (
        "The local read reports that the account needs reauthentication in Home Assistant. "
        "The reason for the authentication failure is unverified."
    ),
    "local_data_missing": (
        "The requested data is unavailable or unverified locally. The result remains unknown."
    ),
    "period_changed": "The monthly summary now covers different dates. Confirm the updated range.",
    "retry_later": "The local read could not finish. Use any retry delay supplied in the result.",
    "timeout": "The local read timed out. The result remains unknown.",
    "no_other_vehicle": "There is no other vehicle in the current selection.",
    "vehicle_selection_required": "Choose the other vehicle by its Home Assistant device.",
    "invalid_arguments": "The supplied arguments do not match this tool's input.",
    "unsupported_capability": "The local operation or returned result shape is unsupported.",
    "response_too_large": "The result exceeded the response limit. Narrow the local query range.",
}
METRIC_LABELS = {
    "distance_km": ("Distance", "km"),
    "ride_count": ("Ride count", None),
    "duration_s": ("Duration", "s"),
    "energy_wh": ("Energy", "Wh"),
    "energy_intensity_wh_per_km": ("Energy intensity", "Wh/km"),
}
RIDE_LABELS = {
    "distance_m": "Distance",
    "duration_s": "Duration",
    "energy_wh": "Energy",
    "max_speed_m_s": "Maximum speed",
    "average_speed_m_s": "Average speed (distance/duration)",
    "energy_intensity_wh_per_km": "Energy intensity",
}
STATUS = frozenset(("available", "missing", "partial", "stale"))
READING_STATE_ZH = {"available": "有效", "stale": "已过期", "missing": "尚无观测"}
READING_NAMES_ZH = {
    "battery_soc_percent": "主电池电量",
    "charging": "正在充电",
    "powered": "车辆上电",
    "vehicle_locked": "车辆已锁定",
    "seat_locked": "座桶锁舌已锁定",
    "acc_active": "ACC 电门开启",
    "precise_range_km": "精准续航",
    "estimated_range_km": "预估续航",
    "ai_range_km": "AI 预估续航",
    "emergency_soc_percent": "应急通信电池电量",
    "charging_power_w": "充电功率",
}
PINNED_GUIDE = re.compile(
    r"https://github\.com/Wuty-zju/ha_ninebot/blob/[a-f0-9]{40}/docs/[a-z_]+\.md#[a-z0-9-]+"
)
VERSION = re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}")
CODE = re.compile(r"[a-z][a-z0-9_]{0,47}")
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
QUERY_MONTH = re.compile(r"20[0-9]{2}(0[1-9]|1[0-2])")


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _matches(pattern: re.Pattern[str], value: Any) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _prose(value: str) -> str:
    return re.sub(r"([\\`*_\[\]])", r"\\\1", escape(value, quote=False))


def _help(payload: dict[str, Any], *, citation_only: bool = False) -> str:
    data = _object(payload.get("data"))
    corpus, installed = data.get("corpus_version"), data.get("installed_version")
    matches = data.get("matches")
    if (
        _object(payload.get("evidence")).get("source_kind") != "bundled_public_help"
        or not _matches(VERSION, corpus)
        or not _matches(VERSION, installed)
        or data.get("language") not in ("en", "zh-Hans")
        or not isinstance(matches, list)
        or not 1 <= len(matches) <= 3
        or data.get("match_status") != "matched"
    ):
        return ""
    topics = []
    for match in matches:
        match = _object(match)
        title, text = match.get("title"), match.get("text")
        url = _object(match.get("source")).get("url")
        citation = match.get("citation")
        if (
            not isinstance(title, str)
            or not 1 <= len(title.encode()) <= 160
            or not isinstance(text, str)
            or not 1 <= len(text.encode()) <= 1200
            or not _matches(PINNED_GUIDE, url)
            or citation != f"[Source]({url}) (KB {corpus})"
        ):
            return ""
        if citation_only:
            if match.get("source_id") == "statistics_missing":
                label = "统计口径" if data["language"] == "zh-Hans" else "Statistics guide"
                return f"{label} · {citation}"
            continue
        topics.append(f"**{_prose(title)}**\n\n{_prose(text)} {citation}")
    if citation_only:
        return ""
    intro = (
        f"Ninebot {installed} 公开帮助。车辆状况须结合该车的观测证据。"
        if data["language"] == "zh-Hans"
        else f"Public help for Ninebot {installed}. A vehicle diagnosis requires its own evidence."
    )
    return "\n\n".join((intro, *topics))


def _date(value: Any) -> date | None:
    if isinstance(value, str) and len(value) == 10:
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return None
        if parsed.isoformat() == value:
            return parsed
    return None


def _observation(value: Any) -> str:
    if isinstance(value, str) and len(value) <= 64:
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            return "unrecorded"
        if stamp.tzinfo is not None:
            return stamp.isoformat()
    return "unrecorded"


def _battery_equipment(equipment: dict[str, Any], zh: bool) -> str:
    labels = {
        "lead_acid": "铅酸" if zh else "lead-acid",
        "lithium": "锂" if zh else "lithium",
        "unrecognized": "未识别的类型" if zh else "unrecognized type",
    }
    chemistry = equipment.get("chemistry")
    unknown = "未知" if zh else "unknown"
    name = labels.get(chemistry, unknown) if isinstance(chemistry, str) else unknown
    parts = [f"主电池类型 {name}" if zh else f"Main battery type {name}"]
    for key, title in (
        ("find_my_supported", "Find My"),
        ("cycle_count_supported", "整车循环计数" if zh else "vehicle cycle counting"),
    ):
        value = equipment.get(key)
        word = unknown
        if value is True:
            word = "支持" if zh else "supported"
        elif value is False:
            word = "不支持" if zh else "unsupported"
        parts.append(f"{title} {word}")
    return " · ".join(parts)


def _battery_packs(payload: dict[str, Any]) -> str:
    data = _object(payload.get("data"))
    query = _object(payload.get("query"))
    zh = query.get("language") == "zh-Hans"
    group = _object(_object(_object(payload.get("quality")).get("groups")).get("battery"))
    source = _object(payload.get("evidence"))
    count, rows, state = data.get("cached_pack_count"), data.get("packs"), group.get("status")
    if (
        source.get("source_kind") != "runtime_snapshot"
        or source.get("pack_order") != "current_battery_report"
        or data.get("units") != PACK_UNITS
        or state not in ("available", "stale", "missing")
        or not isinstance(rows, list)
        or len(rows) > PACK_WINDOW
    ):
        return ""
    if state == "missing":
        if count is not None or rows:
            return ""
        return (
            "尚无电池回报，电池组数未知。"
            if zh
            else "No battery report has been observed yet. The pack count is unknown."
        )
    observed = _observation(group.get("received_at"))
    if observed == "unrecorded":
        return ""
    intro = (
        f"电池回报（{READING_STATE_ZH[state]}）· {observed}"
        if zh
        else f"Battery report ({state}), observed at {observed}."
    )
    equipment = _object(data.get("equipment"))
    extra = [_battery_equipment(equipment, zh)] if equipment else []
    if count is None and not rows:
        return "\n".join(
            [intro + (" · 未上报电池列表。" if zh else " No pack list was reported."), *extra]
        )
    if type(count) is not int or count < 0:
        return ""
    selected = query.get("pack_index")
    if selected is not None and (type(selected) is not int or selected < 1):
        return ""
    indices = (
        ([selected] if selected <= count else [])
        if selected is not None
        else list(range(1, min(count, PACK_WINDOW) + 1))
    )
    if [_object(row).get("index") for row in rows] != indices:
        return ""
    lines = [intro + (f" · 上报 {count} 组" if zh else f" Packs reported: {count}."), *extra]
    for row in rows:
        readings = []
        for key, label in (
            ("voltage_v", "电压" if zh else "voltage"),
            ("temperature_c", "温度" if zh else "temperature"),
        ):
            value = numeric(row.get(key))
            readings.append(
                f"{label} {value} {PACK_UNITS[key]}"
                if value is not None
                else f"{label} {'未知' if zh else 'unknown'}"
            )
        supported, cycles = row.get("cycle_supported"), numeric(row.get("cycles"))
        if zh:
            cycle_text = "循环计数支持未知"
            if supported is False:
                cycle_text = "不支持循环计数"
            elif supported is True:
                cycle_text = f"循环 {cycles} 次" if cycles is not None else "支持循环计数，次数未知"
            readings.append(cycle_text)
        elif supported is True:
            readings.append(
                f"cycles {cycles}"
                if cycles is not None
                else "cycle counting supported, count unknown"
            )
        else:
            readings.append(
                "cycle counting unsupported" if supported is False else "cycle support unknown"
            )
        lines.append(
            f"第 {row['index']} 组 · {'，'.join(readings)}"
            if zh
            else f"- Pack {row['index']}: {', '.join(readings)}."
        )
    if selected is not None and not rows:
        lines.append(
            f"本次回报没有第 {selected} 组。"
            if zh
            else f"Pack {selected} does not appear in this report."
        )
    elif len(rows) < count and selected is None:
        lines.append(
            "按本次上报序号可查看其余电池组。"
            if zh
            else "Select a pack by its position in this report for the remaining readings."
        )
    return "\n".join(lines)


def _reading(
    metric: str, data: dict[str, Any], quality: dict[str, Any], zh: bool = False
) -> tuple[str, str, dict[str, Any]] | None:
    _, unit, group = STATUS_READINGS[metric]
    group_info = _object(_object(quality.get("groups")).get(group))
    state = _object(_object(quality.get("metrics")).get(metric)).get("status")
    if (
        metric not in data
        or metric not in _object(data.get("units"))
        or data["units"][metric] != unit
        or state not in ("available", "stale", "missing")
        or group_info.get("status") not in ("available", "stale", "missing")
    ):
        return None
    value = data[metric]
    if state == "missing":
        display = "未知" if zh else "unknown"
    elif state != group_info["status"]:
        return None
    elif unit is None and type(value) is bool:
        display = ("是" if value else "否") if zh else ("yes" if value else "no")
    elif unit is not None and numeric(value) is not None:
        display = f"{str(value).removesuffix('.0')} {unit}"
    else:
        return None
    return display, state, group_info


def _charging_report(
    data: dict[str, Any], quality: dict[str, Any], zh: bool, target: object
) -> str:
    labels = ("主电池电量", "正在充电", "充电功率") if zh else ("Main charge", "Charging", "Power")
    rows = []
    times = _object(data.get("remaining_time_sources"))
    has_text = False
    for group in ("status", "battery"):
        source = _object(_object(quality.get("groups")).get(group))
        state = source.get("status")
        observed = _observation(source.get("received_at"))
        eta = times.get(group)
        if (
            state not in ("available", "stale", "missing")
            or eta not in ("not_observed", "not_reported", "unverified_format")
            or (state == "missing") != (observed == "unrecorded")
            or (state == "missing") != (eta == "not_observed")
        ):
            return ""
        has_text |= eta == "unverified_format"
        fields = []
        for metric, label in zip(CHARGING_METRICS, labels, strict=True):
            if STATUS_READINGS[metric][2] == group:
                reading = _reading(metric, data, quality, zh)
                if reading is None:
                    return ""
                fields.append(f"{label} {reading[0]}")
        if zh:
            stamp = READING_STATE_ZH[state]
            title = "车况" if group == "status" else "电池"
        else:
            stamp = state
            title = "Vehicle status" if group == "status" else "Battery"
        suffix = f" · {observed}" if observed != "unrecorded" else ""
        rows.append(f"{title} ({stamp}{suffix}) · {', '.join(fields)}")
    if target is not None:
        if (
            type(target) is not int
            or not 1 <= target <= 100
            or "remaining_to_target_pp" not in data
        ):
            return ""
        current = _object(_object(quality.get("metrics")).get("battery_soc_percent"))
        gap = charge_gap_points(
            target, data.get("battery_soc_percent"), current.get("status") == "available"
        )
        reported_gap = data["remaining_to_target_pp"]
        if (reported_gap is not None and numeric(reported_gap) is None) or reported_gap != gap:
            return ""
        if gap is None:
            rows.append(
                f"目标 {target}% · 等待新的主电池电量。"
                if zh
                else f"Target {target}% · waiting for a fresh main battery reading."
            )
        elif gap == 0:
            rows.append(
                f"已达到 {target}% 的目标。"
                if zh
                else f"The reported charge meets the {target}% target."
            )
        else:
            rows.append(
                f"距 {target}% 的目标还差 {gap:g} 个百分点。"
                if zh
                else f"{gap:g} percentage points to the {target}% target."
            )
    if zh:
        rows.append(
            "预计充满时间未知。云端返回了尚未核实的格式。" if has_text else "预计充满时间未知。"
        )
    else:
        rows.append(
            "Time to full is unknown. The reported format is unverified."
            if has_text
            else "Time to full is unknown."
        )
    return "\n".join(rows)


def _status_overview(quality: dict[str, Any], zh: bool) -> str:
    """Each cached group has its own success clock. Attempts cannot refresh a value."""
    lines = ["**本机最近成功观测**" if zh else "**Last successful observations on this host**"]
    groups = _object(quality.get("groups"))
    delay = False
    for key, label in (("status", "车辆状态"), ("battery", "电池"), ("profile", "车辆资料")):
        group = _object(groups.get(key))
        state = group.get("status")
        received = local_time(group.get("received_at"))
        if state not in ("available", "stale", "missing") or (state == "missing") != (
            received is None
        ):
            return ""
        delay |= state != "available"
        text = READING_STATE_ZH[state] if zh else state
        if received:
            text += f" · {received}"
        attempted = local_time(group.get("last_attempt_at"))
        if attempted and (
            not received or datetime.fromisoformat(attempted) > datetime.fromisoformat(received)
        ):
            text += f" · 最近尝试 {attempted}" if zh else f" · last attempt {attempted}"
        lines.append(f"- {label if zh else key.capitalize()} · {text}")
    if delay:
        lines.append(
            "请核对对应分组的最近成功时间。仅凭时间无法确定更新延迟的原因。"
            if zh
            else "Check each group's last success. Timestamps alone cannot explain a delay."
        )
    return "\n".join(lines)


def charge_progress_summary(payload: dict[str, Any]) -> str:
    """Only describe a measured change through the last successful receipt."""
    evidence = _object(payload.get("evidence"))
    if (
        evidence.get("access_mode") != "local_only"
        or evidence.get("source_kind") != "local_charge_observation"
    ):
        return ""
    zh = _object(payload.get("query")).get("language") == "zh-Hans"
    data = _object(payload.get("data"))
    state = data.get("status")
    stamp = _object(payload.get("quality")).get("received_at")
    soc, before = data.get("battery_soc_percent"), data.get("start_percent")
    if any(v is not None and (numeric(v) is None or not 0 <= v <= 100) for v in (before, soc)):
        return ""
    change = data.get("change_percentage_points")
    seconds = data.get("observed_duration_s")
    start = data.get("started_at")
    if state != "charging" and any(v is not None for v in (start, before, change, seconds)):
        return ""
    if state == "unavailable":
        if stamp is not None or soc is not None:
            return ""
        return "当前没有可用的新读数。" if zh else "No fresh vehicle reading is available."
    observed = _observation(stamp)
    if observed == "unrecorded":
        return ""
    if state == "charging":
        began = _observation(start)
        if began == "unrecorded" or type(seconds) is not int:
            return ""
        elapsed = datetime.fromisoformat(observed) - datetime.fromisoformat(began)
        if elapsed < timedelta(0) or seconds != int(elapsed.total_seconds()):
            return ""
        delta = round(soc - before, 10) if soc is not None and before is not None else None
        if change != delta or (delta is not None and numeric(change) is None):
            return ""
        hours, remainder = divmod(seconds, 3600)
        minutes, secs = divmod(remainder, 60)
        clock = f"{hours:02d}:{minutes:02d}:{secs:02d}"
        if not (first_time := _receipt_time(began)):
            return ""
        text = (
            f"充电中，自 {first_time} 起已观测 {clock}。"
            if zh
            else f"First observed charging at {first_time}, tracked for {clock}."
        )
        if delta is None:
            text += "电量变化未知。" if zh else " Change in charge is unknown."
        else:
            text += (
                f"电量变化 {delta:+g} 个百分点。"
                if zh
                else f" Change {delta:+g} percentage points."
            )
    elif state == "start_unobserved":
        text = (
            "充电中，未连续观测到起点，时长和电量变化未知。"
            if zh
            else "Charging. No continuous start observation, so duration and change are unknown."
        )
    elif state == "not_charging":
        text = "当前未充电。" if zh else "Currently not charging."
    elif state == "not_reported":
        text = "充电状态未上报。" if zh else "Charging state was not reported."
    else:
        return ""
    if soc is not None:
        text += f"主电池 {soc:g}%。" if zh else f" Main battery {soc:g}%."
    if not (last_time := _receipt_time(observed)):
        return ""
    return f"{text} · {last_time}"


def _route_prefix(query: dict[str, Any], evidence: dict[str, Any]) -> str | None:
    """Name the historical basis without claiming two paths actually coincide."""
    zh = query.get("language") == "zh-Hans"
    mode, count, position = (
        query.get("route_mode"),
        query.get("selected_rides"),
        query.get("ride_position"),
    )
    if "distance_basis" not in evidence and not query.keys() & {
        "route_mode",
        "selected_rides",
        "ride_position",
    }:
        return ""
    if (
        evidence.get("distance_basis") != "account_archive"
        or type(count) is not int
        or not 1 <= count <= 5
    ):
        return None
    if mode == "continuous" and "ride_position" not in query:
        return f"连骑 {count} 段 · " if zh else f"{count} legs combined · "
    if type(position) is not int or not 1 <= position <= count:
        return None
    if mode == "round_trip":
        return f"第 {position} 趟往返 · " if zh else f"Ride {position} both ways · "
    if mode == "same_route":
        return f"同路参考第 {position} 趟 · " if zh else f"Reference ride {position} · "
    return None


def status_reading(payload: dict[str, Any]) -> str:
    query = _object(payload.get("query"))
    metric = query.get("metric")
    if metric == "battery_packs":
        return _battery_packs(payload)
    if metric == "charge_progress":
        return charge_progress_summary(payload)
    evidence = _object(payload.get("evidence"))
    data, quality = _object(payload.get("data")), _object(payload.get("quality"))
    if metric == "precise_range_km" and "distance_km" in query:
        if evidence.get("access_mode") != "local_only":
            return ""
        report = {
            **data,
            "distance_km": query.get("distance_km"),
            "reserve_km": query.get("reserve_km"),
            "target_percent": query.get("target_percent"),
            "received_at": quality.get("received_at"),
            "source": evidence.get("source_kind"),
            "source_field": evidence.get("source_field"),
        }
        view = trip_range_view(
            report,
            query.get("distance_km"),
            query.get("reserve_km"),
            str(query.get("language")),
            target=query.get("target_percent"),
        )
        prefix = _route_prefix(query, evidence)
        if view is None or prefix is None:
            return ""
        return prefix + str(view.evidence["summary"])
    if evidence.get("source_kind") != "runtime_snapshot":
        return ""
    if metric is None:
        return _status_overview(quality, query.get("language") == "zh-Hans")
    if metric == "charging_report":
        return _charging_report(
            data, quality, query.get("language") == "zh-Hans", query.get("target_percent")
        )
    if not isinstance(metric, str) or metric not in STATUS_READINGS:
        return ""
    zh = query.get("language") == "zh-Hans"
    reading = _reading(metric, data, quality, zh)
    if reading is None:
        return ""
    display, state, group_info = reading
    name, _, group = STATUS_READINGS[metric]
    if zh:
        observed = local_time(group_info.get("received_at"))
        source = "车辆状态" if group == "status" else "电池"
        suffix = f" · {observed}" if observed else ""
        if group_info["status"] == "stale":
            suffix += "。这是上次回报，当前值待更新。"
        elif state == "missing" and observed:
            suffix += "。这次回报缺少该项。"
        label = READING_NAMES_ZH.get(metric, name)
        condition = "未上报" if state == "missing" and observed else READING_STATE_ZH[state]
        return f"{label} {display}（{condition}）· {source}回报{suffix}"
    return (
        f"{name}: {display} ({state}). "
        f"Local {group} snapshot observed at {_observation(group_info.get('received_at'))}."
    )


def _receipt_time(value: object) -> str | None:
    """Keep precise timestamps in tool data, show the business clock to the second."""
    if stamp := local_time(value):
        return datetime.fromisoformat(stamp).isoformat(" ", timespec="seconds")
    return None


def range_summary(payload: dict[str, Any]) -> str:
    """Verify the order, each margin and the three possible outcomes before presenting them."""
    query, evidence = _object(payload.get("query")), _object(payload.get("evidence"))
    data, quality = _object(payload.get("data")), _object(payload.get("quality"))
    refs, rows = query.get("vehicle_refs"), data.get("vehicles")
    distance, reserve = numeric(query.get("distance_km")), numeric(query.get("reserve_km"))
    if (
        evidence.get("access_mode") != "local_only"
        or not isinstance(refs, list)
        or not 2 <= len(refs) <= 5
        or not all(
            isinstance(ref, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ref) for ref in refs
        )
        or len(set(refs)) != len(refs)
        or not isinstance(rows, list)
        or len(rows) != len(refs)
        or distance is None
        or reserve is None
    ):
        return ""
    language = "zh-Hans" if query.get("language") == "zh-Hans" else "en"
    zh = language == "zh-Hans"
    lines = []
    known = within = 0
    target = query.get("target_percent")
    decisions: list[bool | None] = []
    labels = Counter(
        row["label"] for row in rows if isinstance(row, dict) and isinstance(row.get("label"), str)
    )
    for index, (ref, row) in enumerate(zip(refs, rows, strict=True), start=1):
        if not isinstance(row, dict) or row.get("vehicle_ref") != ref:
            return ""
        label = row.get("label")
        if not isinstance(label, str) or not 1 <= len(label) <= 96 or not label.isprintable():
            return ""
        view = trip_range_view(
            {
                **row,
                "source": evidence.get("source_kind"),
                "source_field": evidence.get("source_field"),
                "distance_km": distance,
                "reserve_km": reserve,
                "target_percent": target,
            },
            distance,
            reserve,
            language,
            target=target,
            include_plan=False,
        )
        if view is None:
            return ""
        known += int(view.data["margin_km"] is not None)
        within += int(view.data["state"] == "within_reported_range")
        if target is not None:
            decisions.append(view.data["meets_plan"])
        name = _prose(label)
        if labels[label] > 1:
            name += f" `{ref}`"
        line = f"{index}. {name} · {view.evidence['summary']}"
        if row.get("received_at") is not None:
            if not (stamp := _receipt_time(row["received_at"])):
                return ""
            line += f" · {stamp}"
        lines.append(line)
    any_match = bool(within) if within or known == len(refs) else None
    if (
        type(quality.get("known_count")) is not int
        or quality["known_count"] != known
        or type(data.get("within_count")) is not int
        or data["within_count"] != within
        or "any_within_range" not in data
        or data["any_within_range"] is not any_match
    ):
        return ""
    if zh:
        outcome = (
            "读数不全，暂时无法确认有车符合。"
            if any_match is None
            else f"按上报续航，{within} 辆符合计划。"
        )
        plan = f"全程 {distance:g} km，预留 {reserve:g} km。"
    else:
        outcome = (
            "Incomplete readings. No match confirmed."
            if any_match is None
            else f"Reported range covers the plan for {within} of {len(refs)} vehicles."
        )
        plan = f"Trip {distance:g} km with {reserve:g} km in reserve. "
    if target is not None:
        count, unknown = decisions.count(True), decisions.count(None)
        if (
            type(data.get("matching_count")) is not int
            or data["matching_count"] != count
            or "any_meets_plan" not in data
            or data["any_meets_plan"] is not (True if count else None if unknown else False)
        ):
            return ""
        if zh:
            outcome = f"主电池至少 {target}%。"
            if count:
                outcome += f"{count} 辆满足两项要求。"
            else:
                outcome += "暂未确认有车达标。" if unknown else "没有车辆同时满足两项要求。"
            if unknown:
                outcome += f"{unknown} 辆依据不足。"
        else:
            outcome = (
                f"Minimum main battery {target}%. "
                f"Both criteria met by {count} of {len(refs)} vehicles."
            )
            if unknown:
                outcome += f" Undetermined for {unknown}."
    prefix = _route_prefix(query, evidence)
    return "" if prefix is None else "\n".join([f"{prefix}{plan}{outcome}", *lines])


def household_summary(payload: dict[str, Any], *, brief: bool = False) -> str:
    """Render the same checked account-free totals for the model and native answer."""
    query, evidence = _object(payload.get("query")), _object(payload.get("evidence"))
    data, quality = _object(payload.get("data")), _object(payload.get("quality"))
    first, last = _date(query.get("start_date")), _date(query.get("end_date"))
    monthly = first is not None and last is not None and full_month(first, last)
    count, rows = data.get("vehicle_count"), data.get("vehicles")
    if (
        evidence.get("source_kind") != "local_household_statistics"
        or evidence.get("access_mode") != "local_only"
        or query.get("business_timezone") != BUSINESS_TIMEZONE
        or first is None
        or last is None
        or not (0 <= (last - first).days < 7 or (monthly and quality.get("period_closed") is True))
        or type(count) is not int
        or not 2 <= count <= 5
        or not isinstance(rows, list)
        or len(rows) != count
    ):
        return ""
    zh = query.get("language") == "zh-Hans"
    lines = (
        []
        if brief
        else [
            f"{first} – {last} · "
            + (
                f"上海时间 · 所选 {count} 辆车的本地档案"
                if zh
                else f"Asia/Shanghai · local archive for {count} selected vehicles"
            )
        ]
    )
    if quality.get("period_closed") is False:
        lines.append("所选时段仍在进行中。" if zh else "This period is still in progress.")
    paired = _object(data.get("energy_intensity_coverage"))
    totals, known = _object(data.get("totals")), _object(data.get("known_vehicles"))
    units = _object(data.get("units"))
    bases = _object(data.get("metric_basis"))
    readings = (
        [_object(_object(row).get("measurements_by_basis")) for row in rows] if monthly else []
    )
    basis_labels = {
        "server_month_summary": "月结归档" if zh else "archived month report",
        "whole_ride_end_business_date": "按行程结束日" if zh else "ride end date",
    }
    for metric, en, cn, unit in (
        ("ride_count", "Rides", "行程数", None),
        ("distance_km", "Daily mileage total", "按日汇总里程", "km"),
        ("duration_s", "Duration", "时长", "s"),
        ("energy_wh", "Energy", "耗电", "Wh"),
        ("energy_intensity_wh_per_km", "Average energy", "平均能耗", "Wh/km"),
    ):
        n = (
            paired.get("vehicles_with_paired_days")
            if metric == "energy_intensity_wh_per_km"
            else known.get(metric)
        )
        if type(n) is not int or not 0 <= n <= count or units.get(metric) != unit:
            return ""
        value = totals.get(metric)
        if value is not None and (numeric(value) is None or value < 0 or n != count):
            return ""
        rendered = ("未知" if zh else "unknown") if value is None else f"{value:g}"
        unit_label = ("趟" if zh else "rides") if metric == "ride_count" else unit
        observed = f"{n}/{count} 辆有据" if zh else f"{n}/{count} vehicles covered"
        if monthly:
            basis = bases.get(metric)
            if not isinstance(basis, str) or basis not in basis_labels:
                return ""
            observed += f" · {basis_labels[basis]}"
            if metric == "distance_km":
                en, cn = "Distance", "里程"
            subtotal = numeric(_object(data.get("known_subtotals")).get(metric))
            if n < count and subtotal is not None:
                positions = [
                    str(pos)
                    for pos, values in enumerate(readings, 1)
                    if numeric(_object(values.get(basis)).get(metric)) is not None
                ]
                if len(positions) != n:
                    return ""
                included = "、".join(positions) if zh else ", ".join(positions)
                observed += (
                    f"，已覆盖小计 {subtotal:g} {unit_label}（第 {included} 辆）"
                    if zh
                    else f", covered subtotal {subtotal:g} {unit_label} (vehicle {included})"
                )
        if not brief or n < count or monthly:
            lines.append(f"{cn if zh else en} · {rendered} {unit_label} ({observed})")
    paired_km, paired_wh = (
        numeric(paired.get("ride_distance_km")),
        numeric(paired.get("ride_energy_wh")),
    )
    if monthly and paired_km is not None and paired_wh is not None:
        matched = paired.get("matched_vehicles")
        rate = numeric(paired.get("energy_intensity_wh_per_km"))
        if type(matched) is not int or not 1 <= matched <= count:
            return ""
        sample = f"{matched}/{count} 辆车" if zh else f"{matched}/{count} vehicles"
        pair_days = paired.get("matched_ride_days")
        if type(pair_days) is int:
            sample += f"，合计 {pair_days} 个车辆日" if zh else f", {pair_days} vehicle-days"
        ratio = (
            f"{rate:g} Wh/km"
            if rate is not None
            else ("无法计算每公里能耗" if zh else "rate unavailable")
        )
        lines.append(
            f"配对数据覆盖 {sample}，{paired_wh:g} Wh、{paired_km:g} km，{ratio}。"
            if zh
            else f"Matched {sample} with {paired_wh:g} Wh over {paired_km:g} km, {ratio}."
        )
    elif (
        paired.get("vehicles_with_paired_days") == count
        and paired_km is not None
        and paired_wh is not None
    ):
        if paired_km > 0 and paired_wh >= 0:
            lines.append(
                f"平均能耗按同批行程的 {paired_wh:g} Wh 和 {paired_km:g} km 计算。"
                if zh
                else f"Matched rides supplied {paired_wh:g} Wh over {paired_km:g} km."
            )
        elif paired_km == 0:
            lines.append(
                "覆盖行程的里程为零，无法计算每公里能耗。"
                if zh
                else "The covered rides have zero distance, so a per-kilometre rate is unavailable."
            )
    if monthly:
        for pos, values in enumerate(readings, 1):
            server = _object(values.get("server_month_summary"))
            ended = _object(values.get("whole_ride_end_business_date"))
            differences = [
                f"{server[key]:g} / {ended[key]:g} {unit}"
                for key, unit in (
                    ("distance_km", "km"),
                    ("energy_wh", "Wh"),
                    ("ride_count", "趟" if zh else "rides"),
                    ("duration_s", "s"),
                )
                if numeric(server.get(key)) is not None
                and numeric(ended.get(key)) is not None
                and not math.isclose(server[key], ended[key], rel_tol=1e-9, abs_tol=1e-9)
            ]
            if differences:
                label = (
                    f"第 {pos} 辆（月结 / 行程结束日）"
                    if zh
                    else f"Vehicle {pos} (month report / end date)"
                )
                lines.append(f"{label} · {', '.join(differences)}")
    if data.get("daily_chart_included") is True:
        distance = numeric(totals.get("distance_km"))
        if distance is not None:
            lines.append(
                f"按日汇总的 {distance:g} km 包含日里程图。"
                if zh
                else f"The daily total of {distance:g} km includes chart mileage."
            )
    if brief:
        return "\n".join(lines) or ("按各指标查看覆盖。" if zh else "See coverage for each metric.")
    dates = [_observation(_object(row).get("last_observed_at")) for row in rows]
    for pos, observed_at in enumerate(dates, 1):
        if observed_at != "unrecorded":
            lines.append(
                f"第 {pos} 辆最近观测 {observed_at}"
                if zh
                else f"Vehicle {pos} last observed {observed_at}"
            )
    return "\n".join(lines)


def _departure_hours(payload: dict[str, Any]) -> str:
    query, evidence = _object(payload.get("query")), _object(payload.get("evidence"))
    start, end = _date(query.get("start_date")), _date(query.get("end_date"))
    if (
        start is None
        or end is None
        or query.get("metric") != "departure_hours"
        or evidence.get("source_kind") != "local_departure_hours"
        or evidence.get("coverage_basis") != "completed_departures"
        or evidence.get("access_mode") != "local_only"
    ):
        return ""
    report = departure_profile_view(
        {
            **_object(payload.get("data")),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "time_zone": query.get("business_timezone"),
        },
        start,
        end,
        "zh-Hans" if query.get("language") == "zh-Hans" else "en",
    )
    if report is None:
        return ""
    return str(report.evidence["summary"])


def _statistics(
    payload: dict[str, Any], selected_metric: str | None = None, *, zh: bool = False
) -> str:
    query = _object(payload.get("query"))
    data, quality = _object(payload.get("data")), _object(payload.get("quality"))
    evidence = _object(payload.get("evidence"))
    start, end = _date(query.get("start_date")), _date(query.get("end_date"))
    source, coverage = evidence.get("source_kind"), evidence.get("coverage_basis")
    if (
        start is None
        or end is None
        or start > end
        or query.get("business_timezone") != "Asia/Shanghai"
        or not isinstance(source, str)
        or (source, coverage)
        not in (
            ("account_archive", "business_day_projection"),
            ("server_month_summary", "server_month_summary"),
        )
    ):
        return ""
    label = f"{start}" if start == end else f"{start} through {end}"
    lines = [f"**Local statistics for {label} (Asia/Shanghai)**"]
    diagnostic = selected_metric is not None
    if selected_metric is None:
        selected_metric = query.get("metric")
    if selected_metric is not None and (
        not isinstance(selected_metric, str) or selected_metric not in METRIC_LABELS
    ):
        return ""
    metrics = [selected_metric] if selected_metric is not None else list(METRIC_LABELS)
    complete_period = statistics_period_complete(quality, source)
    qualified_metric = False
    for metric in metrics:
        name, unit = METRIC_LABELS[metric]
        measured = _object(_object(quality.get("metrics")).get(metric))
        value, status, reason = data.get(metric), measured.get("status"), measured.get("reason")
        if (
            not isinstance(status, str)
            or status not in STATUS
            or not isinstance(reason, str)
            or not CODE.fullmatch(reason)
            or metric not in data
            or metric not in _object(data.get("units"))
            or data["units"][metric] != unit
            or (value is None) != (status == "missing")
            or (value is not None and type(value) not in (int, float))
            or (type(value) is float and not math.isfinite(value))
        ):
            return ""
        if value is None:
            displayed = "unknown"
        else:
            displayed = f"{value} {unit}" if unit else str(value)
        if diagnostic:
            explanation = explain_metric(quality, source, metric, value, reason, zh)
            observed = local_time(quality.get("received_at"))
            if zh:
                period = str(start) if start == end else f"{start} 至 {end}"
                source_label = (
                    "本地行程档案" if source == "account_archive" else "本地保存的月度汇总"
                )
                if (
                    metric == "distance_km"
                    and evidence.get("distance_basis") == "server_daily_chart"
                ):
                    source_label = "本地保存的日图里程"
                reading = displayed if value is not None else "未知"
                return (
                    f"**{period} · {METRIC_ZH[metric]} {reading}**（上海时间）\n\n"
                    f"{explanation}\n\n{source_label} · 最近观测 {observed or '无记录'}"
                )
            return (
                f"{lines[0]}\n\n{name}: {displayed} ({status}, `{reason}`). {explanation}\n\n"
                f"Local source `{source}` · observed at {observed or 'unrecorded'}."
            )
        lines.append(f"- {name}: {displayed} ({status}, recorded reason `{reason}`).")
        qualified_metric |= status != "available"
    lines.append(f"- Local source `{source}` with coverage basis `{coverage}`.")
    if evidence.get("ride_date_assignment") == "whole_ride_end_business_date":
        if any(metric != "distance_km" for metric in metrics):
            lines.append("- Ride-based metrics count the entire ride on its ending business date.")
        if "distance_km" in metrics and evidence.get("distance_basis") == "server_daily_chart":
            lines.append("- Distance comes from the server's daily mileage chart.")
    lines.append(f"- Observation time: {_observation(quality.get('received_at'))}.")
    if (basis := quality.get("completeness_basis")) in (
        "upstream_complete",
        "verified_pages",
        "unverified",
        "local_reconciled",
        "incomplete",
        "unknown",
        "server_month_summary",
    ):
        lines.append(f"- Reported completeness basis `{basis}`.")
    if quality.get("period_closed") is True:
        lines.append("- The requested business period has closed.")
    elif quality.get("period_closed") is False:
        lines.append("- The requested business period is still open.")
    if source == "account_archive" and quality.get("ride_window_complete") is True:
        lines.append("- The local archive reports a complete ride window.")
    if source == "account_archive" and (adjacent := quality.get("adjacent_received_at")):
        lines.append(f"- Adjacent month observation: {_observation(adjacent)}.")
    if not complete_period:
        lines.append("- Reported coverage leaves the complete period total unverified.")
    if not complete_period or qualified_metric:
        lines.append("- The cause of any data gap remains unverified.")
    return lines[0] + "\n\n" + "\n".join(lines[1:])


def _local_archive(evidence: dict[str, Any]) -> bool:
    return (
        evidence.get("source_kind") == "account_archive"
        and evidence.get("access_mode") == "local_only"
        and evidence.get("adapter_contract") == "ninebot-assistant-v1"
    )


def _ride_fields(ride: dict[str, Any]) -> str:
    identifier, month = ride.get("ride_id"), ride.get("query_month")
    if (
        not isinstance(identifier, str)
        or opaque_id(identifier) != identifier
        or not _matches(QUERY_MONTH, month)
    ):
        return ""
    fields = [
        f"Started: {_observation(ride.get('started_at'))}",
        f"Ended: {_observation(ride.get('ended_at'))}",
        f"Archive query month: {month}",
    ]
    for key, label in RIDE_LABELS.items():
        if key not in ride:
            return ""
        value = ride[key]
        if value is not None and (numeric(value) is None or value < 0):
            return ""
        fields.append(
            f"{label}: unknown" if value is None else f"{label}: {value} {RIDE_UNITS[key]}"
        )
    return " · ".join(fields)


def _month_observations(quality: dict[str, Any], start: date, end: date) -> list[str] | None:
    months = quality.get("months")
    if not isinstance(months, list) or len(months) > 3:
        return None
    lines, seen = [], set()
    for row in months:
        row = _object(row)
        month, complete = row.get("month"), row.get("observed_list_complete")
        if (
            not isinstance(month, str)
            or QUERY_MONTH.fullmatch(month) is None
            or not start.strftime("%Y%m") <= month <= end.strftime("%Y%m")
            or month in seen
            or (complete is not None and type(complete) is not bool)
        ):
            return None
        seen.add(month)
        coverage = (
            "complete" if complete is True else "incomplete" if complete is False else "unknown"
        )
        observed = _observation(row.get("received_at"))
        lines.append(f"- {month} list: {coverage}. Archive observation: {observed}.")
    return lines


def _window_lines(summary: dict[str, Any], zh: bool) -> list[str]:
    n, missing = summary["observed_rides"], summary["missing_details"]
    if summary["status"] == "complete":
        first = (
            f"所选日期本机共 {n} 趟，未保存详情 {missing} 趟。"
            if zh
            else f"Local period total: {n} rides, {missing} without saved details."
        )
    else:
        why = ("、" if zh else ", ").join(
            TRACK_REVIEW_REASONS[key][int(zh)] for key in summary["reasons"]
        )
        first = (
            f"范围未查全（{why}），仅核对了 {n} 趟，缺详情总数未知。"
            if zh
            else f"Partial review ({why}). Checked {n} rides. Total missing details unknown."
        )
    counts = [
        f"{TRACK_REVIEW_STATES[key][int(zh)]} {count}"
        for key, count in summary["counts"].items()
        if key != "missing_detail" or missing is None
    ]
    if saved := summary["preserved_after_simplification"]:
        counts.append(
            f"其中 {saved} 趟保住了简化前的轨迹" if zh else f"{saved} kept before simplification"
        )
    return [first, ("，" if zh else ", ").join(counts)] if counts else [first]


def _recorded_trips(payload: dict[str, Any]) -> str:
    query, data = _object(payload.get("query")), _object(payload.get("data"))
    quality, evidence = _object(payload.get("quality")), _object(payload.get("evidence"))
    start, end = _date(query.get("start_date")), _date(query.get("end_date"))
    review = query.get("projection") == "track_availability"
    rides = data.get("track_availability" if review else "rides")
    returned, limit = data.get("returned"), query.get("limit")
    cursor, has_more = data.get("next_cursor"), data.get("has_more")
    sort = query.get("sort")
    try:
        basis = recorded_date_basis(query.get("date_basis"), query.get("departures_only", False))
    except ValueError:
        return ""
    if (
        not _local_archive(evidence)
        or evidence.get("selection_basis") != SELECTION_BASIS
        or sort not in ("asc", "desc")
        or evidence.get("sort") != sort
        or evidence.get("date_basis", "overlap") != basis
        or query.get("business_timezone") != BUSINESS_TIMEZONE
        or start is None
        or end is None
        or not (2000 <= start.year <= end.year <= 2099 and 0 <= (end - start).days < 31)
        or ("cursor" in query and not _matches(REQUEST_ID, query["cursor"]))
        or not isinstance(rides, list)
        or type(limit) is not int
        or not 1 <= limit <= 20
        or type(returned) is not int
        or returned != len(rides)
        or returned > limit
        or (cursor is not None and not _matches(REQUEST_ID, cursor))
        or has_more is not (cursor is not None)
        or (not review and data.get("units") != RIDE_UNITS)
        or quality.get("upstream_history_complete") != "unverified"
    ):
        return ""
    if (months := _month_observations(quality, first_observation_day(start, basis), end)) is None:
        return ""
    missing = quality.get("missing_month_count")
    if missing is not None and (type(missing) is not int or not 0 <= missing <= 3):
        return ""
    if review:
        if basis != "end":
            return ""
        zh = query.get("language") == "zh-Hans"
        cutoff = _observation(quality.get("page_as_of"))
        lines = [
            f"{start} – {end} · {BUSINESS_TIMEZONE}",
            (
                f"本机轨迹档案，本页 {returned} 趟，按行程结束日查询。截止 {cutoff}。"
                if zh
                else f"Local archive, {returned} rides on this page by end date. As of {cutoff}."
            ),
        ]
        counts: Counter[str] = Counter()
        for pos, row in enumerate(rides, 1):
            ride = _object(row)
            status = ride.get("status")
            identifier, month = ride.get("ride_id"), ride.get("query_month")
            if (
                not isinstance(status, str)
                or status not in TRACK_REVIEW_STATES
                or not isinstance(identifier, str)
                or opaque_id(identifier) != identifier
                or not _matches(QUERY_MONTH, month)
            ):
                return ""
            counts[status] += 1
            label = TRACK_REVIEW_STATES[status][int(zh)]
            line = f"{pos}. {_observation(ride.get('ended_at'))} · {label}"
            if ride.get("latest_simplified") is True and status == "sampled_unverified":
                line += "（后续云端返回简化轨迹）" if zh else " (later cloud response simplified)"
            lines.append(line)
        if dict(counts) != data.get("counts_on_page"):
            return ""
        summary = None
        if "track_summary" in data:
            summary = track_summary_view(data["track_summary"], dict(counts), has_more)
            if summary is None or "cursor" in query:
                return ""
            if summary["status"] == "complete" and (
                missing != 0
                or quality.get("has_unplaced_endings") is not False
                or quality.get("skipped_conflicting_times_this_page") != 0
            ):
                return ""
            lines[1:1] = _window_lines(summary, zh)
        if has_more:
            lines.append("另有本地记录可翻页。" if zh else "Another local page is available.")
        if quality.get("has_unplaced_endings") is True or quality.get(
            "skipped_conflicting_times_this_page"
        ):
            lines.append(
                "部分记录的结束时刻缺失或冲突，无法确认是否属于所选日期。"
                if zh
                else "Missing or conflicting times can leave some rides outside the date result."
            )
        if summary is None and (
            quality.get("all_observed_lists_complete") is not True or missing != 0
        ):
            lines.append("月份覆盖尚不完整。" if zh else "Month coverage is incomplete or unknown.")
        lines.append(
            "本页只说明已保存的内容，云端目前能否补取需另行核实。"
            if zh
            else "This page describes saved data. Cloud availability is unverified."
        )
        return "\n".join(lines)
    page = "Continuation page" if "cursor" in query else "First page"
    remaining = (
        "Another local page is available." if has_more else "No further local page is indicated."
    )
    ordering = "earliest departure first" if sort == "asc" else "latest departure first"
    matching = {
        "departure": "started in the date range",
        "end": "ended in the date range",
        "overlap": "overlapped the date range",
    }[basis]
    lines = [
        f"**Recorded trips for {start} through {end} ({BUSINESS_TIMEZONE})**\n",
        f"{page}: {returned} returned (limit {limit}). {remaining} "
        "This page count leaves the period total unverified.",
        f"- Selection: rides that {matching}, {ordering}.",
        "- Source: local account archive, latest lists and retained partial observations. "
        "Cloud completeness is unverified.",
        f"- Page selection cutoff: {_observation(quality.get('page_as_of'))}. "
        f"Tool query time: {_observation(query.get('as_of'))}.",
        f"- Months without a recorded list: {'unknown' if missing is None else missing}.",
        *months,
    ]
    unplaced = quality.get("has_unplaced_departures")
    skipped = quality.get("skipped_conflicting_times_this_page")
    if unplaced is not None and (
        type(unplaced) is not bool or basis != "departure" or "cursor" in query
    ):
        return ""
    if skipped is not None and (type(skipped) is not int or skipped < 0):
        return ""
    if unplaced is True:
        lines.append(
            "Some saved rides have incomplete times and may belong to these dates. "
            "Only departures with usable times can be ordered."
        )
    if skipped:
        lines.append(f"Saved rides omitted on this page because their times conflict: {skipped}.")
    for row in rides:
        ride = _object(row)
        fields, saved = _ride_fields(ride), ride.get("detail_saved")
        if not fields or (saved is not None and type(saved) is not bool):
            return ""
        detail = "saved" if saved is True else "not saved" if saved is False else "unknown"
        lines.append(
            f"- {fields} · Detail: {detail} · Archive observation: "
            f"{_observation(ride.get('received_at'))}."
        )
    return "\n".join(lines)


def _ride_answer(lines: list[str], data: dict[str, Any], *, zh: bool = False) -> str:
    """Use only local links issued by the ride-view authorization check."""
    link = data.get("map_url")
    if isinstance(link, str) and re.fullmatch(r"/ninebot-archive\?view=[0-9a-f]{32}", link):
        caption = "在地图中查看所选行程" if zh else "Open these rides on the map"
        lines.extend(["", f"[{caption}]({link})"])
    return "\n".join(lines)


def _clock_comparison(data: dict[str, Any], rides: list[dict[str, Any]], language: str) -> str:
    calculated = clock_overlap(rides)
    if data.get("clock_overlap") != calculated or len(rides) < 2:
        return ""
    zh = language == "zh-Hans"
    zone = ZoneInfo(BUSINESS_TIMEZONE)
    lines = ["所选行程 · 上海时间" if zh else "Selected ride intervals · Shanghai time"]
    for position, row in enumerate(rides, 1):
        if not isinstance(row.get("ride_id"), str) or opaque_id(row["ride_id"]) != row["ride_id"]:
            return ""
        lines.append(
            f"{position}. {_prose(str(row.get('vehicle_label', '')))} · {_prose(row['ride_id'])}"
        )
    for pair in calculated["pairs"]:
        left, right = pair["positions"]
        seconds = pair["overlap_s"]
        label = f"第{left}、{right}趟" if zh else f"Rides {left} and {right}"
        if seconds is None:
            detail = "起止时间不完整，无法比较" if zh else "timing unavailable"
        elif seconds == 0:
            detail = "重叠 0 秒" if zh else "0 seconds of overlap"
        else:
            start, end = (
                datetime.fromisoformat(pair[k]).astimezone(zone) for k in ("starts_at", "ends_at")
            )
            unit = "秒" if zh else "s"
            precision = "microseconds" if start.microsecond or end.microsecond else "seconds"
            left_time = start.isoformat(" ", timespec=precision)
            right_time = end.isoformat(" ", timespec=precision)
            interval = f"{left_time} – {right_time}"
            detail = (
                f"重叠 {seconds:g} {unit}" if zh else f"{seconds:g} {unit} of overlap"
            ) + f" ({interval})"
        lines.append(f"{label} · {detail}")
    lines.append(
        "依据为本地档案中的出发与结束时刻。"
        if zh
        else "Based on departure and arrival times in the local ride archive."
    )
    return _ride_answer(lines, data, zh=zh)


def _ride_comparison(payload: dict[str, Any]) -> str:
    data, evidence = _object(payload.get("data")), _object(payload.get("evidence"))
    rides = data.get("rides")
    if (
        not _local_archive(evidence)
        or evidence.get("selection_basis") != "selected_recorded_rides"
        or not isinstance(rides, list)
        or not 1 <= len(rides) <= 5
    ):
        return ""
    query = _object(payload.get("query"))
    if query.get("include_clock_overlap") is True:
        if any(not isinstance(ride, dict) for ride in rides):
            return ""
        return _clock_comparison(data, rides, evidence.get("language", "en"))
    distance_only = query.get("metric") == "distance_km"
    zh = query.get("language") == "zh-Hans"
    sections = []
    for position, row in enumerate(rides, 1):
        ride = _object(row)
        identity = ride.get("ride_id")
        if not isinstance(identity, str) or opaque_id(identity) != identity:
            return ""
        ride_label = (
            f"{position}. {_prose(identity)} ({_prose(str(ride.get('vehicle_label', '')))})"
        )
        if distance_only:
            metres = recorded_metres(ride)
            km = f"{float(metres / 1000):.12g} km" if metres is not None else None
            sections.append(f"{ride_label} · {km or ('未知' if zh else 'unknown')}")
            continue
        sections.append(ride_label)
        for key, label, unit in (
            ("energy_wh", "Total energy", "Wh"),
            ("energy_intensity_wh_per_km", "Average energy per distance", "Wh/km"),
        ):
            value = numeric(ride.get(key))
            sections.append(
                f"   {label}: "
                + (f"{value:g} {unit}" if value is not None else f"unknown ({unit})")
            )
    combined = _object(data.get("combined"))
    lines = []
    if "distance_km" in combined or distance_only:
        total, known = selected_distance(rides)
        quality = _object(payload.get("quality"))
        reported = combined.get("distance_km")
        count = _object(quality.get("known")).get("distance_km")
        if (
            "distance_km" not in combined
            or quality.get("selected") != len(rides)
            or query.get("selected_rides") != len(rides)
            or type(count) is not int
            or count != known
            or (reported is not None and numeric(reported) is None)
            or reported != total
            or _object(data.get("units")).get("distance_km") != "km"
        ):
            return ""
        coverage = f"{known}/{len(rides)}"
        value_km = f"{total:.12g} km" if total is not None else None
        if distance_only:
            summary = (
                f"所选行程总里程：{value_km or '未知'}（{coverage} 趟有里程记录）。"
                if zh
                else f"Total distance: {value_km or 'unknown'} ({coverage} rides with distance)."
            )
            source = "来源：本地行程档案。" if zh else "Source: local ride archive."
            return _ride_answer([summary, *sections, source], data, zh=zh)
        lines.append(f"Total distance: {value_km or 'unknown'} ({coverage} rides with distance).")
    lowest = _object(data.get("lowest_ride_positions"))
    known_positions = []
    for key, label, unit in (
        ("energy_wh", "total energy", "Wh"),
        ("energy_intensity_wh_per_km", "average energy per distance", "Wh/km"),
    ):
        measured = [
            p for p, ride in enumerate(rides, 1) if numeric(_object(ride).get(key)) is not None
        ]
        known = len(measured)
        if key == "energy_intensity_wh_per_km":
            known_positions = measured
        positions = lowest.get(key)
        if (
            known == len(rides)
            and isinstance(positions, list)
            and positions
            and all(type(p) is int and 1 <= p <= len(rides) for p in positions)
        ):
            order = ", ".join(str(p) for p in positions)
            lines.append(
                f"Lowest {label}: ride {order}."
                if len(positions) == 1
                else f"Tied lowest {label}: rides {order}."
            )
        else:
            lines.append(f"Lowest {label}: unknown ({known}/{len(rides)} rides measured).")
        value = numeric(combined.get(key)) if known == len(rides) else None
        result = f"{value:.6g} {unit}" if value is not None else f"unknown ({unit})"
        lines.append(f"Combined {label}: {result} ({known}/{len(rides)} rides).")
    subset = _object(data.get("known_subset"))
    if subset.get("positions") == known_positions and len(known_positions) < len(rides):
        distance = numeric(subset.get("distance_km"))
        energy = numeric(subset.get("energy_wh"))
        intensity = numeric(subset.get("energy_intensity_wh_per_km"))
        if not known_positions:
            lines.append("No selected rides have both recorded energy and positive distance.")
        elif distance is not None and distance > 0 and energy is not None and intensity is not None:
            order = ", ".join(str(position) for position in known_positions)
            lines.append(
                f"Known subset ({len(known_positions)}/{len(rides)} selected, "
                f"ride positions {order}) used {energy:.6g} Wh over {distance:.6g} km "
                f"({intensity:.6g} Wh/km, weighted by distance)."
            )
    tradeoffs = _object(data.get("time_energy_tradeoffs"))
    eligible, choices = tradeoffs.get("eligible"), tradeoffs.get("choices")
    if (
        isinstance(eligible, list)
        and isinstance(choices, list)
        and all(type(p) is int and 1 <= p <= len(rides) for p in eligible)
        and all(type(p) is int and p in eligible for p in choices)
    ):
        if choices:
            order = ", ".join(str(p) for p in choices)
            lines.append(
                f"Time and energy together: ride positions {order} "
                f"({len(eligible)}/{len(rides)} rides comparable). Each is unbeaten "
                "on recorded duration and Wh/km together."
            )
        elif not eligible:
            lines.append("No selected rides have a reliable duration and measured Wh/km together.")
    return _ride_answer([*sections, "", *lines, "Source: local ride archive."], data)


def _saved_detail(payload: dict[str, Any]) -> str:
    query, ride = _object(payload.get("query")), _object(payload.get("data"))
    quality, evidence = _object(payload.get("quality")), _object(payload.get("evidence"))
    if (
        not _local_archive(evidence)
        or query.get("business_timezone") != BUSINESS_TIMEZONE
        or query.get("ride_id") != ride.get("ride_id")
        or query.get("query_month") != ride.get("query_month")
        or ride.get("detail_saved") is not True
        or ride.get("units") != RIDE_UNITS
        or not (fields := _ride_fields(ride))
    ):
        return ""
    partial = quality.get("partial_payload")
    integrity = (
        "partial"
        if partial is True
        else "no partial payload reported"
        if partial is False
        else "unknown"
    )
    text = (
        f"**Saved trip detail ({BUSINESS_TIMEZONE} business dates)**\n\n"
        f"{fields}\n\n"
        "- Source: local account archive.\n"
        f"- Archive observation: {_observation(quality.get('received_at'))}.\n"
        f"- Saved payload integrity: {integrity}."
    )
    if "map_url" in ride:
        link = ride["map_url"]
        if isinstance(link, str) and re.fullmatch(r"/ninebot-archive\?view=[0-9a-f]{32}", link):
            text += f"\n\n[Open this ride on the map]({link})"
        else:
            text += "\n\nMap replay is unavailable for this request."
    return text


def _error(row: dict[str, Any]) -> Any:
    return (
        _object(_object(row.get("result")).get("error")).get("code")
        if row.get("error") is True
        else None
    )


def _history_health(payload: dict[str, Any], *, brief: bool = False) -> str:
    data = _object(payload.get("data"))
    evidence = _object(payload.get("evidence"))
    state = data.get("state")
    if not _local_archive(evidence) or evidence.get("operation") != "sync_status":
        return ""
    query = _object(payload.get("query"))
    zh = query.get("language") == "zh-Hans"
    lines = ["**所选车辆的本地档案**" if zh else "**Local history for the selected vehicle**"]
    if isinstance(state, str) and state in SYNC_STATES:
        if schedule := sync_schedule(data, query.get("as_of"), zh, brief=brief):
            lines.append(f"- `{state}` · {schedule}")
        elif not brief or state in {
            "paused",
            "disabled",
            "needs_login",
            "waiting_connection",
            "storage_full",
            "storage_error",
        }:
            lines.append(
                f"- 同步状态 `{state}`"
                if zh
                else f"- Local synchronization reported the state `{state}`."
            )
    if brief:
        return "\n".join(lines[1:])
    if evidence.get("archive_counts_scope") == "all_saved_vehicle_trips":
        if (counts := archive_counts_view(data.get("archive_counts"))) is None:
            lines.append("- 全档案数量未知。" if zh else "- Whole-archive counts are unavailable.")
        else:
            lines.append(
                f"- 本地共 {counts['total']} 趟，已保存 {counts['saved_details']} 份详情，"
                f"其中 {counts['simplified']} 趟为已确认的简化轨迹。"
                if zh
                else f"- Whole archive: {counts['total']} saved trips, {counts['saved_details']} "
                f"with details, {counts['simplified']} with a confirmed simplified route."
            )
            lines.append(
                f"- {counts['total'] - counts['saved_details']} 趟仅有摘要，"
                f"{counts['details_pending_classification']} 份详情的轨迹类型待确认。"
                if zh
                else f"- Trips with only a summary: {counts['total'] - counts['saved_details']}. "
                f"Saved details with unverified route classification: "
                f"{counts['details_pending_classification']}."
            )
    verified, months = data.get("verified_months"), data.get("total_months")
    if type(verified) is int and type(months) is int and 0 <= verified <= months:
        lines.append(
            f"- 同步计划已核对 {verified}/{months} 个月。"
            if zh
            else f"- Synchronization plan: {verified}/{months} verified months."
        )
    details = _object(data.get("details"))
    saved, discovered = details.get("saved"), details.get("discovered")
    if (
        evidence.get("details_scope") == "discovered_history_plan"
        and type(saved) is int
        and type(discovered) is int
        and 0 <= saved <= discovered
    ):
        lines.append(
            f"- 计划内已保存详情 {saved}/{discovered} 趟。"
            if zh
            else f"- Details in that plan: {saved}/{discovered} discovered trips saved."
        )
    if len(lines) == 1:
        return ""
    lines.append(
        "- 以上来自本地档案，云端覆盖范围待核实。"
        if zh
        else "- Source: local account archive. Cloud history coverage remains unverified."
    )
    return "\n".join(lines)


def _daily_coverage(payload: dict[str, Any]) -> str:
    data, evidence = _object(payload.get("data")), _object(payload.get("evidence"))
    day = _date(_object(payload.get("query")).get("resolved_period"))
    if evidence.get("scope") != "ride_list" or data.get("metric") != "ride_coverage" or day is None:
        return ""
    zh = evidence.get("language") == "zh-Hans"
    verdicts = {
        "matched": (
            "该日已保存的行程与日里程对得上。",
            "The saved rides reconcile with the reported daily mileage.",
        ),
        "partial": (
            "月份分页不完整，无法确认当天是否记全。",
            "Monthly pages are incomplete, so coverage of this day is uncertain.",
        ),
        "mismatch": (
            "分页已齐，每日里程的不同来源仍有出入。",
            "The pages are complete, but the daily mileage sources disagree.",
        ),
        "day_open": (
            "还没有覆盖日终的记录。",
            "There is no observation covering the end of this day yet.",
        ),
        "unverified": (
            "现有记录不足以确认当天是否记全。",
            "The available records cannot establish coverage for this day.",
        ),
    }
    pages = {
        "complete": ("分页已齐", "complete pages"),
        "repeated_page": ("再次返回了同一批行程", "a repeated page added no new ride IDs"),
        "missing_pages": ("已知缺页", "missing pages"),
        "unverified": ("分页未核实", "unverified pages"),
    }
    verdict, page = data.get("verdict"), data.get("pages")
    if (
        not isinstance(verdict, str)
        or not isinstance(page, str)
        or verdict not in verdicts
        or page not in pages
    ):
        return ""
    lang = 0 if zh else 1
    parts = [f"{day.isoformat()} · {verdicts[verdict][lang]} ({pages[page][lang]})"]
    if type(count := data.get("recorded_rides")) is int and count >= 0:
        parts.append(f"本地已见 {count} 趟" if zh else f"{count} locally observed trips")
    for key, chinese, english in (
        ("recorded_km", "已见行程合计", "saved ride distance"),
        ("chart_km", "云端日里程图", "archived daily chart"),
        ("row_total_km", "行程行内日总计", "daily total reported on ride rows"),
    ):
        if (value := numeric(data.get(key))) is not None:
            parts.append(f"{chinese if zh else english} {value:g} km")
    page_at = _observation(data.get("page_observed_at"))
    observed = _observation(data.get("received_at"))
    if page_at != "unrecorded" and page_at != observed:
        parts.append(f"分页记录 {page_at}" if zh else f"Page receipt {page_at}")
    parts.append(
        f"来源：本地月份档案（{observed}）" if zh else f"Source: local month archive ({observed})"
    )
    return " · ".join(parts)


def _riding_days(payload: dict[str, Any]) -> str:
    query = _object(payload.get("query"))
    zh = _object(payload.get("evidence")).get("language") == "zh-Hans"
    view = riding_days_view(
        payload.get("data"),
        query.get("resolved_period"),
        query.get("through_date"),
        "zh-Hans" if zh else "en",
    )
    if view is None:
        return ""
    row = view.data
    active, idle = row["active_days"], row["idle_days"]
    low, high = row["longest_confirmed_days"], row["longest_possible_days"]
    lines = [
        f"{row['start_date']} – {row['end_date']} · "
        + ("按上海行程结束日" if zh else "Shanghai ride end dates")
    ]
    lines.append(
        f"有行程 {active} 天，确认无行程 {idle} 天"
        if zh
        else f"{active} riding days, {idle} confirmed days without an ended ride"
    )
    span = f" ({row['confirmed_start']} – {row['confirmed_end']})" if low else ""
    streak = (
        f"已确认最长连续 {low} 天" if zh else f"Longest confirmed streak of {low} days"
    ) + span
    if high != low:
        streak += (
            f"，按现有覆盖最多可能 {high} 天"
            if zh
            else f", with up to {high} possible across unresolved dates"
        )
    lines.append(streak)
    if row["unknown_days"] or row["pending_days"]:
        lines.append(
            f"趟数待核对 {row['unknown_days']} 天，仍待观察 {row['pending_days']} 天"
            if zh
            else f"{row['unknown_days']} days lack full ride counts. "
            f"{row['pending_days']} open days have no confirmed ride yet"
        )
    if row["mileage_only_days"]:
        lines.append(
            f"其中 {row['mileage_only_days']} 天有里程，趟数待核对"
            if zh
            else f"Mileage without a confirmed ride count on {row['mileage_only_days']} days"
        )
    stamp = _observation(row["observed_at"])
    lines.append(
        ("本地行程档案" if zh else "Local ride archive")
        + (f" · {stamp}" if stamp != "unrecorded" else "")
    )
    return "\n".join(lines)


def _monthly_records(payload: dict[str, Any]) -> str:
    period = _object(payload.get("query")).get("resolved_period")
    if not isinstance(period, str) or not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", period):
        return ""
    zh = _object(payload.get("evidence")).get("language") == "zh-Hans"
    view = monthly_records_view(
        payload.get("data"), period.replace("-", ""), "zh-Hans" if zh else "en"
    )
    if view is None:
        return ""
    row = view.data
    saved, reported = row["observed_rides"], row["reported_rides"]
    coverage = f"本地 {saved} 趟" if zh else f"{saved} saved rides"
    if reported is not None:
        coverage += f"，云端上报 {reported} 趟" if zh else f", {reported} reported"
    lines = [f"{period} · {coverage}"]
    for key, title, unit in (
        ("distance_km", "最长距离" if zh else "Longest distance", "km"),
        ("duration_s", "最长时长" if zh else "Longest duration", "s"),
    ):
        result = row["metrics"][key]
        value = result["observed_max"]
        if result["complete"] and not row["observed_rides"]:
            label = "已确认无行程" if zh else "no rides"
        elif value is None:
            label = "尚无可用读数" if zh else "no recorded measurement"
        else:
            scope = (
                ("全月" if zh else "whole month")
                if result["complete"]
                else ("已保存行程" if zh else "saved rides only")
            )
            label = f"{value:g} {unit} · {scope}"
            if result["observed_ties"] > 1:
                ties = result["observed_ties"]
                label += f" · {ties} 趟并列" if zh else f" · {ties} tied rides"
        lines.append(f"{title} · {label} ({result['known_rides']}/{row['observed_rides']})")
    stamp = _observation(row["received_at"])
    lines.append(
        ("本地行程档案" if zh else "Local ride archive")
        + (f" · {stamp}" if stamp != "unrecorded" else "")
    )
    return "\n".join(lines)


def _weekly_energy(payload: dict[str, Any]) -> str:
    data, query, evidence = (_object(payload.get(key)) for key in ("data", "query", "evidence"))
    first, last = _date(query.get("start_date")), _date(query.get("end_date"))
    if (
        data.get("metric") != "weekly_energy_comparison"
        or evidence.get("date_assignment") != "whole_ride_end_business_date"
        or first is None
        or last is None
        or first.weekday() != 0
        or (last - first).days != 6
    ):
        return ""
    zh = evidence.get("language") == "zh-Hans"
    lines = ["按行程结束日统计（上海时间）" if zh else "Rides by end date (Shanghai time)"]
    observations: set[str] = set()
    periods = _object(data.get("periods"))
    for name, offset in (("previous", timedelta(days=7)), ("selected", timedelta(0))):
        row = _object(periods.get(name))
        if (first - offset).isoformat() != row.get("start_date") or (
            last - offset
        ).isoformat() != row.get("end_date"):
            return ""
        readings = []
        for metric, count_key, unit in (
            ("energy_wh", "energy_known_days", "Wh"),
            ("energy_intensity_wh_per_km", "paired_days", "Wh/km"),
        ):
            count, value = row.get(count_key), numeric(row.get(metric))
            if (
                type(count) is not int
                or not 0 <= count <= 7
                or (value is not None and (value < 0 or count != 7))
            ):
                return ""
            number = f"{value:g}" if value is not None else ("未知" if zh else "unknown")
            readings.append(f"{number} {unit} ({count}/7)")
        lines.append(f"{first - offset} – {last - offset} · " + " · ".join(readings))
        stamps = row.get("source_observations")
        if isinstance(stamps, list):
            observations.update(
                stamp for raw in stamps[:14] if (stamp := _observation(raw)) != "unrecorded"
            )
    changes = _object(data.get("difference"))
    parts = []
    for key, unit in (("energy_wh", "Wh"), ("energy_intensity_wh_per_km", "Wh/km")):
        diff = numeric(_object(changes.get(key)).get("selected_minus_previous"))
        parts.append(
            f"{diff:+g} {unit}"
            if diff is not None
            else f"{unit} " + ("无法比较" if zh else "unavailable")
        )
    lines.append(
        ("所选周比前周 " if zh else "Selected week minus previous week ") + " · ".join(parts)
    )
    lines.append(
        ("本地行程档案" if zh else "Local ride archive")
        + ((" · " + ", ".join(sorted(observations))) if observations else "")
    )
    return "\n".join(lines)


def _weekly_activity(payload: dict[str, Any]) -> str:
    data, query, evidence = (_object(payload.get(key)) for key in ("data", "query", "evidence"))
    start, end = _date(query.get("start_date")), _date(query.get("end_date"))
    days = data.get("days")
    if (
        data.get("metric") != "weekly_activity"
        or evidence.get("date_assignment") != "ride_end_business_date"
        or start is None
        or start.weekday() != 0
        or end is None
        or not 0 <= (end - start).days <= 6
        or not isinstance(days, list)
        or len(days) != (end - start).days + 1
    ):
        return ""
    zh = evidence.get("language") == "zh-Hans"
    labels = {
        "rides_ended": ("有行程结束", "rides ended"),
        "no_ended_rides": ("已核实当日结束 0 趟", "verified zero rides ending this day"),
        "mileage_reported": ("上报了里程", "mileage reported"),
        "day_open": ("当天尚未结束", "day still open"),
        "unverified": ("车次待核实", "ride count unverified"),
    }
    lines = [
        f"{start} – {end} · "
        + ("本地行程档案（上海时间）" if zh else "Local ride archive (Shanghai dates)")
    ]
    observations = set()
    for n, item in enumerate(days):
        row = _object(item)
        day, state = _date(row.get("date")), row.get("state")
        if (
            day is None
            or (day - start).days != n
            or not isinstance(state, str)
            or state not in labels
        ):
            return ""
        weekday = (
            ("周一", "周二", "周三", "周四", "周五", "周六", "周日")[n]
            if zh
            else ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")[n]
        )
        parts = [f"{weekday} {day}", labels[state][0 if zh else 1]]
        count = row.get("ride_count")
        if type(count) is int and count >= 0 and state != "no_ended_rides":
            parts.append(f"结束 {count} 趟" if zh else f"{count} ended")
        elif count is None and state == "mileage_reported":
            parts.append("车次未知" if zh else "ride count unknown")
        if count is None:
            reasons = {
                "missing_month": ("缺少该月记录", "month record missing"),
                "day_not_observed": ("缺少覆盖该日的观测", "no observation covering the day"),
                "adjacent_month_not_observed": (
                    "上月行程范围尚未核实",
                    "previous month’s ride window unverified",
                ),
                "incomplete_month_list": ("该月行程清单不完整", "month ride list incomplete"),
            }
            reason = row.get("ride_count_reason")
            if isinstance(reason, str) and reason in reasons:
                parts.append(reasons[reason][0 if zh else 1])
        if (distance := numeric(row.get("distance_km"))) is not None:
            basis = row.get("distance_basis")
            if basis == "server_daily_chart":
                parts.append(("日里程图 " if zh else "daily chart ") + f"{distance:g} km")
            elif basis == "returned_unique_rides":
                parts.append(("车次合计 " if zh else "ride distance ") + f"{distance:g} km")
        lines.append(" · ".join(parts))
        for key in ("received_at", "adjacent_received_at"):
            if (stamp := _observation(row.get(key))) != "unrecorded":
                observations.add(datetime.fromisoformat(stamp))
    if observations:
        earliest, latest = min(observations), max(observations)
        interval = earliest.isoformat(timespec="minutes")
        if earliest != latest:
            interval += " – " + latest.isoformat(timespec="minutes")
        lines.append(("档案观测 " if zh else "Archive observations ") + interval)
    return "\n".join(lines)


def _workflow(payload: dict[str, Any]) -> str:
    data = _object(payload.get("data"))
    steps, metric = data.get("steps"), data.get("metric")
    if (
        _object(payload.get("evidence")).get("source_kind") != "local_statistics_check"
        or not isinstance(steps, list)
        or not 1 <= len(steps) <= 3
        or not isinstance(metric, str)
        or metric not in METRIC_LABELS
    ):
        return ""
    query = _object(payload.get("query"))
    zh = query.get("language") == "zh-Hans"
    sections = []
    outside = "sync_health_outside_grant" in payload.get("warnings", [])
    for step in steps:
        step = _object(step)
        result = _object(step.get("result"))
        tool = step.get("tool")
        if isinstance(code := _error(step), str) and code in ERROR_TEXT:
            if code == "retry_later" and "retry_after_seconds" in _object(result.get("error")):
                sections.append(
                    "助手的本地读取次数暂时受限，稍后再查。"
                    if zh
                    else "The Assistant's local read limit was reached. Retry later."
                )
            elif zh:
                sections.append(
                    "本次本地读取超时。" if code == "timeout" else "本次本地读取未取得结果。"
                )
            else:
                sections.append(ERROR_TEXT[code])
        elif step.get("error") is False and tool == "ninebot__get_statistics":
            child = _object(result.get("query"))
            if child.get("metric", metric) != metric or any(
                query.get(k, child.get(k)) != child.get(k) for k in ("start_date", "end_date")
            ):
                return ""
            sections.append(_statistics(result, metric, zh=zh))
        elif step.get("error") is False and tool == "ninebot__search_help":
            sections.append(_help(result, citation_only=True))
        elif step.get("error") is False and tool == "ninebot__get_sync_health" and not outside:
            if section := _history_health(result, brief=True):
                sections.append(section)
    if outside:
        sections.append(
            "这辆车未授权助手读取同步状态，未查询同步进度。"
            if zh
            else "Sync health is outside this vehicle's Assistant permissions."
        )
    elif _object(payload.get("quality")).get("partial") is True:
        sections.append(
            "本次排查依据不完整。"
            if zh
            else "The local statistics check returned incomplete evidence."
        )
    evidence = _object(payload.get("evidence"))
    if (
        any(sections)
        and evidence.get("outcome") != "metric_verified"
        and _object(evidence.get("diagnosis")).get("value_state")
        not in ("observed_zero", "observed")
    ):
        sections.append(
            "以上记录无法确定数据缺口的具体原因。"
            if zh
            else "These observations leave the underlying cause unverified."
        )
    return "\n\n".join(filter(None, sections))


def _answer(text: str, request_ids: list[str]) -> dict[str, Any]:
    return {"contract": CONTRACT, "text": text, "request_ids": request_ids}


def render_evidence_answer(
    results: list[dict[str, Any]], *, denied: bool = False
) -> dict[str, Any] | None:
    """Render a host's authorized read receipts. Model-supplied rows cannot establish provenance."""
    if denied:
        return _answer(DENIED_TEXT, [])
    if len(results) > MAX_RECEIPTS:
        return None
    sections, request_ids = [], []
    for row in results:
        payload = _object(row.get("result"))
        tool = row.get("tool")
        code = _error(row)
        if tool == "ninebot__explain_statistics":
            children = _object(payload.get("data")).get("steps")
            if isinstance(children, list) and any(
                _error(_object(step)) == "not_authorized"
                or _object(_object(step).get("result")).get(
                    "vehicle_ref", payload.get("vehicle_ref")
                )
                != payload.get("vehicle_ref")
                for step in children
            ):
                return _answer(DENIED_TEXT, [])
        if code == "not_authorized":
            return _answer(DENIED_TEXT, [])
        request_id = payload.get("request_id")
        if type(payload.get("schema_version")) is not int or payload["schema_version"] != 1:
            continue
        if not isinstance(request_id, str) or REQUEST_ID.fullmatch(request_id) is None:
            continue
        if isinstance(code, str):
            text = ERROR_TEXT.get(code, "")
        elif row.get("error") is not False or "error" in payload:
            continue
        elif tool == "ninebot__search_help":
            text = _help(payload)
        elif tool == "ninebot__get_vehicle_status":
            text = status_reading(payload)
        elif tool == "ninebot__get_household_statistics":
            text = household_summary(payload)
        elif tool == "ninebot__compare_trip_range":
            text = range_summary(payload)
        elif tool == "ninebot__get_statistics":
            text = (
                _departure_hours(payload)
                if _object(payload.get("query")).get("metric") == "departure_hours"
                else _statistics(payload)
            )
        elif tool == "ninebot__get_recorded_trips":
            text = _recorded_trips(payload)
        elif tool == "ninebot__compare_recorded_trips":
            text = _ride_comparison(payload)
        elif tool == "ninebot__get_trip_detail":
            text = _saved_detail(payload)
        elif tool == "ninebot__get_sync_health":
            text = _history_health(payload)
        elif tool == "ninebot__explain_statistics":
            match _object(payload.get("evidence")).get("source_kind"):
                case "local_month_records":
                    text = _monthly_records(payload)
                case "local_riding_days":
                    text = _riding_days(payload)
                case "local_week_energy_comparison":
                    text = _weekly_energy(payload)
                case "local_day_coverage":
                    text = _daily_coverage(payload)
                case "local_week_activity":
                    text = _weekly_activity(payload)
                case _:
                    text = _workflow(payload)
        else:
            continue
        if text:
            ref = payload.get("vehicle_ref")
            if (
                tool != "ninebot__search_help"
                and isinstance(ref, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", ref)
            ):
                zh = _object(payload.get("query")).get("language") == "zh-Hans"
                label = "HA 车辆" if zh else "Home Assistant vehicle"
                text = f"{label} `{ref}`\n\n{text}"
            sections.append(text)
            request_ids.append(request_id)
    if not sections:
        return None
    answer = _answer("\n\n".join(sections), request_ids)
    return (
        answer if len(json.dumps(answer, ensure_ascii=False).encode()) <= MAX_ANSWER_BYTES else None
    )
