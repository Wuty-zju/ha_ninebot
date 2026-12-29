"""Battery observation identity, separate from unverified physical device identity."""

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any, NamedTuple

from .models import Battery, BatteryInfo


def trip_range_margin(reported: float, distance: float, reserve: float) -> float:
    """Subtract decimal kilometre readings without rounding at the reserve boundary."""
    return float(Fraction(str(reported)) - Fraction(str(distance)) - Fraction(str(reserve)))


def charge_gap_points(target: int, reported_soc: object, fresh: bool) -> float | None:
    """Percentage points from a fresh main-battery reading to a chosen target."""
    if (
        not fresh
        or not isinstance(reported_soc, (int, float))
        or isinstance(reported_soc, bool)
        or not 0 <= reported_soc <= 100
    ):
        return None
    return float(max(Decimal(0), Decimal(target) - Decimal(str(reported_soc))))


def meets_trip_plan(margin_km: float | None, gap_pp: float | None) -> bool | None:
    """A known shortfall rules a vehicle out even if the other reading is missing."""
    if (margin_km is not None and margin_km < 0) or (gap_pp is not None and gap_pp > 0):
        return False
    if margin_km is None or gap_pp is None:
        return None
    return True


class ChargeThreshold(NamedTuple):
    soc: float | None
    remaining_pp: float | None


@dataclass(frozen=True, slots=True)
class TripRangeReading:
    """One authorized status receipt shared by every alternative on a map."""

    state: str
    precise_range_km: float | None
    received_at: str | None
    charge: ChargeThreshold | None

    def summary(self) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "state": self.state,
            "precise_range_km": self.precise_range_km,
            "received_at": self.received_at,
        }
        if self.charge is not None:
            fields.update(
                battery_soc_percent=self.charge.soc, remaining_to_target_pp=self.charge.remaining_pp
            )
        return fields

    def assess(self, distance: float | None, reserve: float) -> dict[str, Any]:
        """A missing route never qualifies. Keep the range and SOC decisions separate."""
        margin = None
        state = self.state
        if distance is None:
            state = "missing_distance"
        elif self.precise_range_km is not None:
            margin = trip_range_margin(self.precise_range_km, distance, reserve)
            state = "within_reported_range" if margin >= 0 else "exceeds_reported_range"
        decision: dict[str, Any] = {"state": state, "margin_km": margin}
        if self.charge is not None:
            decision["meets_plan"] = meets_trip_plan(margin, self.charge.remaining_pp)
        return decision


def current_battery(info: BatteryInfo) -> Battery | None:
    """Legacy vehicle measurements describe its sole currently reported pack.

    An array's first row is not a primary-pack contract. A later replacement
    remains a vehicle measurement; its history must not be reassigned to a pack.
    """
    return info.batteries[0] if len(info.batteries) == 1 else None


def identified_battery(info: BatteryInfo, identity: str) -> Battery | None:
    """Retain a pack measurement across ordering changes, never slot fallback."""
    return next((pack for pack in info.batteries if pack.identified and pack.key == identity), None)


def battery_summary(info: BatteryInfo) -> dict[str, int | bool | str]:
    """Explain grouping without serials, hashes, measurements or guessed topology."""
    identified = sum(pack.identified for pack in info.batteries)
    return {
        "reported_row_count": len(info.batteries),
        "identified_row_count": identified,
        "unidentified_row_count": len(info.batteries) - identified,
        "vehicle_measurement_unambiguous": current_battery(info) is not None,
        "device_assignment": "vehicle",
        "component_model": "unverified",
    }
