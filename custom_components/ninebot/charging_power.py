"""Resolve one vehicle's HA charging power without changing the raw API snapshot."""

import re
from dataclasses import dataclass
from typing import Literal

from .models import VehicleSnapshot
from .parsing import boolean, number

_CLOCK = re.compile(r"(\d{1,3}):([0-5]\d)(?::([0-5]\d))?", re.ASCII)
_DURATION = re.compile(
    r"(?:(\d{1,3}(?:\.\d+)?)\s*(?:小时|小時|时|時|hours?|hrs?|h)\s*)?"
    r"(?:(\d{1,5}(?:\.\d+)?)\s*(?:分钟|分鐘|分|minutes?|mins?|m)\s*)?"
    r"(?:(\d{1,6}(?:\.\d+)?)\s*(?:秒钟|秒鐘|秒|seconds?|secs?|s))?",
    re.IGNORECASE | re.ASCII,
)


def remaining_seconds(raw: object) -> float | None:
    """Only accept positive durations. Bare numbers and timestamps lack a proven unit."""
    if not isinstance(raw, str) or not raw or len(raw) > 128:
        return None
    text = raw.strip().replace("：", ":")
    if match := _CLOCK.fullmatch(text):
        hours, minutes, seconds = map(float, match.groups("0"))
    elif match := _DURATION.fullmatch(text):
        hours, minutes, seconds = map(float, match.groups("0"))
        if (match[1] and minutes >= 60) or ((match[1] or match[2]) and seconds >= 60):
            return None
    else:
        return None
    total = hours * 3600 + minutes * 60 + seconds
    return total if total > 0 else None


@dataclass(frozen=True)
class ChargingPower:
    watts: float | None
    source: Literal["api", "estimated", "unknown"]
    reason: str | None = None
    time_source: str | None = None


def charging_power(
    snapshot: VehicleSnapshot,
    nominal_kwh: float | None,
    *,
    battery_fresh: bool,
    status_fresh: bool,
) -> ChargingPower:
    """Prefer a valid battery report, including zero. Estimate mean pack power to full."""
    battery, status = snapshot.battery, snapshot.status
    if battery_fresh and battery.charging_power_raw is not None:
        return ChargingPower(battery.charging_power_raw, "api")
    if not status_fresh or status.charging is not True:
        return ChargingPower(None, "unknown", "charging_not_confirmed")
    energy = number(nominal_kwh, 0)
    if not energy:
        return ChargingPower(None, "unknown", "rated_energy_missing")
    soc = number(status.battery, 0, 100)
    if soc is None or soc >= 100:
        return ChargingPower(None, "unknown", "soc_missing_or_full")

    seconds = remaining_seconds(status.charge_remaining)
    time_source = "status.remain_charge_time"
    if seconds is None and battery_fresh:
        # A battery report explicitly indicating no charge may belong to a prior session.
        if boolean(battery.observations.get("charging")) is not False:
            seconds = remaining_seconds(battery.observations.get("remain_charge_time"))
            time_source = "battery.remain_charge_time"
    if seconds is None:
        return ChargingPower(None, "unknown", "remaining_time_missing_or_invalid")

    remaining_wh = energy * 1000 * (100 - soc) / 100
    watts = remaining_wh * 3600 / seconds
    # Use the same upper bound as the API adapter. Do not clip or invent a zero.
    if not 0 < watts <= 100_000:
        return ChargingPower(None, "unknown", "estimate_out_of_range")
    return ChargingPower(watts, "estimated", time_source=time_source)
