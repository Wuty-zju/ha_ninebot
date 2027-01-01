"""Short, localized explanations of observations already authorized for one vehicle."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from .assistant_views import mapping, statistic_diagnosis, timestamp
from .const import BUSINESS_TIMEZONE
from .history_budget import request_interval, valid_budget
from .parsing import numeric

METRIC_ZH = {
    "ride_count": "行程次数",
    "duration_s": "行程时长",
    "distance_km": "里程",
    "energy_wh": "行程耗电",
    "energy_intensity_wh_per_km": "平均能耗",
}

# A missing value and its observation window can tell different stories.
EXPLANATIONS = {
    "before_period": (
        "The latest observation predates this day. Check again after the next trip update.",
        "最近的档案观测早于所查日期。等行程数据更新后再核对。",
    ),
    "awaiting_close": (
        "The period ended without a later observation to confirm the total.",
        "周期已经结束，还没有结束后的观测来核实总数。",
    ),
    "stale": (
        "The latest observation is too old for a current total.",
        "最近一次观测已过期，无法确认当前累计值。",
    ),
    "clock_conflict": (
        "The observation is later than the query. Check the timestamps.",
        "观测时间晚于查询时间，请核对时间戳。",
    ),
    "missing_month": ("No usable month record is saved locally.", "本地缺少可用的月度记录。"),
    "adjacent_month_not_observed": (
        "A first-of-month total also needs the preceding month's ride window.",
        "月初还需核对上月跨日行程，目前相邻月覆盖不足。",
    ),
    "day_not_observed": ("This day is outside the observed window.", "观测范围未覆盖这一天。"),
    "incomplete_month_list": (
        "The ride list is incomplete. A separate chart can still supply daily mileage.",
        "行程列表覆盖不完整。每日里程可以单独来自日图，无法据此推算次数、时长或耗电。",
    ),
    "missing_metric": (
        "The records lack a complete set of inputs for this metric.",
        "所选记录缺少计算这一项所需的完整数据。",
    ),
    "missing_daily_chart": (
        "Neither chart mileage nor a verified ride distance is available.",
        "缺少日图里程，也没有核实过的行程里程。",
    ),
    "zero_distance": (
        "Average energy per kilometre is undefined at zero distance.",
        "里程为零，无法计算每公里平均能耗。",
    ),
    "not_reported": ("The source did not report this metric.", "数据源未提供这项指标。"),
}


def local_time(value: object) -> str | None:
    """Show the same business clock as the period boundaries."""
    if not (iso := timestamp(value)):
        return None
    try:
        return datetime.fromisoformat(iso).astimezone(ZoneInfo(BUSINESS_TIMEZONE)).isoformat()
    except OverflowError:
        return None


def explain_metric(
    quality: dict[str, Any], source: str, metric: str, value: object, reason: str, zh: bool
) -> str:
    verdict = statistic_diagnosis(quality, source, metric, value)
    timing, state = verdict["observation"], verdict["value_state"]
    if state == "verified_zero":
        return (
            "周期已结束，覆盖完整，零值已核实。"
            if zh
            else "The closed period confirms a measured zero."
        )
    if state == "verified":
        return "周期已结束，覆盖完整。" if zh else "The closed period has verified coverage."
    message = EXPLANATIONS.get(timing) or EXPLANATIONS.get(reason)
    if message:
        return message[int(zh)]
    if verdict["coverage"] == "incomplete":
        return "行程窗口覆盖不足，尚未核实总数。" if zh else "The ride window is incomplete."
    if state in ("observed_zero", "observed"):
        return (
            "这是截至观测时的累计值，周期尚未结束。" if zh else "This total is still accumulating."
        )
    return "观测依据不足，暂时无法核实。" if zh else "Insufficient evidence to confirm the total."


def sync_schedule(data: dict[str, Any], as_of: object, zh: bool, *, brief: bool) -> str:
    """A scheduler deadline only gives a lower bound on when work could resume."""
    state = data.get("state")
    if state not in ("waiting_budget", "waiting_retry"):
        return ""
    if state == "waiting_budget":
        lines = [
            "历史同步正在等待本地账号的请求间隔。"
            if zh
            else "History sync is waiting for the local account request interval."
        ]
        policy = mapping(data.get("request_policy"))
        budget = policy.get("configured_requests_per_hour")
        if (
            policy.get("basis") == "paced_account_requests"
            and valid_budget(budget)
            and budget
            and numeric(policy.get("minimum_interval_s")) == request_interval(budget)
        ):
            interval = request_interval(budget)
            lines.append(
                f"账号每小时 {budget} 次，月份与详情共享，最短间隔 {interval:g} 秒。"
                if zh
                else f"Months and details share {budget} requests/hour, at least "
                f"{interval:g} s apart."
            )
    else:
        lines = ["历史同步正在等待重试。" if zh else "History sync is waiting to retry."]
    at = local_time(data.get("next_request_at"))
    if state == "waiting_retry":
        retry = local_time(data.get("retry_at"))
        if retry and (not at or datetime.fromisoformat(retry) > datetime.fromisoformat(at)):
            at = retry
    observed = local_time(as_of)
    if observed and at:
        if datetime.fromisoformat(at) > datetime.fromisoformat(observed):
            lines.append(
                f"最早可再次请求的时间为 {at}，实际执行时间待定。"
                if zh
                else f"Next request eligible at {at} at the earliest. Execution may be later."
            )
        else:
            lines.append(
                "记录的等待时间已到，请重新查看同步状态。"
                if zh
                else "The recorded deadline has passed. Recheck local sync status."
            )
    if state == "waiting_budget" and not brief:
        lines.append(
            "仅凭排队状态无法判断云端权限或统计缺失原因。"
            if zh
            else "This wait alone cannot explain a data gap or establish cloud permissions."
        )
    return ("" if zh else " ").join(lines)
