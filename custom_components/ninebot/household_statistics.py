"""One local ride report for the vehicles selected in a Home Assistant action."""

import asyncio
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .archive_statistics import StatisticsReader
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE, DOMAIN
from .household_month import household_window, month_report
from .parsing import full_month, previous_month
from .ride_archive import ArchiveError
from .runtime import NinebotConfigEntry, RuntimeData
from .services import check_user_history_access, resolve_vehicle, validation_error
from .statistics_actions import (
    METRICS,
    UNITS,
    finite_sum,
    months_between,
    statistics_receipt,
)
from .statistics_store import timestamp
from .travel_statistics import energy_statistics

HOUSEHOLD_SCHEMA = vol.Schema(
    {
        vol.Required("device_id"): vol.All(
            cv.ensure_list,
            vol.Length(min=1, max=5),
            [vol.All(str, vol.Length(min=1, max=128))],
        ),
        vol.Optional("period", default="last_week"): str,
    }
)


@dataclass(frozen=True, slots=True)
class _Vehicle:
    device_id: str
    entry: NinebotConfigEntry
    sn: str
    runtime: RuntimeData
    generation: int
    ownership: int

    @classmethod
    def capture(cls, hass: HomeAssistant, device_id: str) -> "_Vehicle":
        entry, sn = resolve_vehicle(hass, device_id, require_live=False)
        runtime = entry.runtime_data
        co = runtime.coordinator
        return cls(device_id, entry, sn, runtime, co._generation, co._ownership.get(sn, 0))

    async def read(self, months: tuple[str, ...]) -> StatisticsReader | None:
        statistics = self.runtime.coordinator.statistics
        if not statistics.available:
            return None
        try:
            return await statistics.async_view(self.sn, months)
        except ArchiveError as err:
            statistics.record_error(err)
            return None


async def _check_access(
    hass: HomeAssistant, call: ServiceCall, vehicles: tuple[_Vehicle, ...]
) -> None:
    user_id = call.context.user_id
    user = await hass.auth.async_get_user(user_id) if user_id else None
    for vehicle in vehicles:
        entry, sn = resolve_vehicle(hass, vehicle.device_id, require_live=False)
        co = vehicle.runtime.coordinator
        if (
            entry is not vehicle.entry
            or entry.runtime_data is not vehicle.runtime
            or sn != vehicle.sn
            or co._generation != vehicle.generation
            or co._ownership.get(sn, 0) != vehicle.ownership
        ):
            raise validation_error("query_unavailable")
        if user_id:
            scoped = ServiceCall(
                hass, DOMAIN, call.service, {"device_id": vehicle.device_id}, context=call.context
            )
            check_user_history_access(hass, scoped, user, entry.entry_id)


def _daily_report(
    vehicles: tuple[_Vehicle, ...],
    views: list[StatisticsReader | None],
    window: tuple[date, date],
    now: datetime,
) -> dict[str, Any]:
    days = (window[1] - window[0]).days + 1
    rows: list[dict[str, Any]] = []
    paired_distance: list[float | None] = []
    paired_energy: list[float | None] = []
    for vehicle, view in zip(vehicles, views, strict=True):
        receipt = (
            statistics_receipt(view, vehicle.sn, window, now, True) if view is not None else {}
        )
        summary = receipt.get("summary", {})
        observations = (
            timestamp(day[key])
            for day in receipt.get("days", ())
            for key in ("received_at", "adjacent_received_at")
            if day[key] is not None
        )
        observed_at = max((at for at in observations if at <= now), default=None)
        coverage = summary.get("energy_intensity_coverage", {})
        paired = coverage.get("covered_days") == days
        paired_distance.append(coverage.get("distance_km") if paired else None)
        paired_energy.append(coverage.get("energy_wh") if paired else None)
        rows.append(
            {
                "device_id": vehicle.device_id,
                "archive_available": view is not None,
                "last_observed_at": observed_at.isoformat() if observed_at else None,
                "distance_days_by_basis": summary.get("distance_days_by_basis", {}),
                "measurements": {metric: summary.get(metric) for metric in METRICS},
                "known_days": {
                    metric: summary.get("known_days", {}).get(metric, 0) for metric in METRICS
                },
                "energy_intensity_wh_per_km": summary.get("energy_intensity_wh_per_km"),
            }
        )
    totals = {
        metric: finite_sum([row["measurements"][metric] for row in rows]) for metric in METRICS
    }
    paired = energy_statistics(
        finite_sum(paired_distance), finite_sum(paired_energy), basis="returned_unique_rides"
    )
    return {
        "ride_date_basis": "whole_ride_end_business_date",
        "vehicles": rows,
        "totals": {**totals, "energy_intensity_wh_per_km": paired["energy_intensity_wh_per_km"]},
        "known_vehicles": {
            metric: sum(row["measurements"][metric] is not None for row in rows)
            for metric in METRICS
        },
        "energy_intensity_coverage": {
            "vehicles_with_paired_days": sum(value is not None for value in paired_distance),
            "ride_distance_km": paired["distance_km"],
            "ride_energy_wh": paired["energy_wh"],
        },
    }


async def async_household_statistics(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    now = dt_util.utcnow()
    today = now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    window = household_window(call.data["period"], today)
    months = months_between(window[0].strftime("%Y%m"), window[1].strftime("%Y%m"))
    if window[0].day == 1:
        months = (previous_month(months[0]), *months)
    vehicles = tuple(_Vehicle.capture(hass, ref) for ref in dict.fromkeys(call.data["device_id"]))
    await _check_access(hass, call, vehicles)
    if len({vehicle.sn for vehicle in vehicles}) != len(vehicles):
        raise validation_error("household_duplicate_vehicle")
    views = await asyncio.gather(*(vehicle.read(months) for vehicle in vehicles))
    first, last = window
    if full_month(first, last):
        selected = [(v.device_id, v.sn, view) for v, view in zip(vehicles, views, strict=True)]
        result = await hass.async_add_executor_job(month_report, selected, last, now)
    else:
        result = await hass.async_add_executor_job(_daily_report, vehicles, views, window, now)
    await _check_access(hass, call, vehicles)
    return {
        "start_date": first.isoformat(),
        "end_date": last.isoformat(),
        "time_zone": BUSINESS_TIMEZONE,
        "as_of": now.isoformat(),
        "source": "local_vehicle_statistics",
        "period_closed": last < today,
        "vehicle_count": len(vehicles),
        "days_per_vehicle": (last - first).days + 1,
        "units": {**UNITS, "energy_intensity_wh_per_km": "Wh/km"},
        **result,
    }
