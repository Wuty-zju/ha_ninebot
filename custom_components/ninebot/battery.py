"""Battery observation identity, separate from unverified physical device identity."""

from decimal import Decimal
from fractions import Fraction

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
