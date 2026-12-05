"""Immutable domain snapshots independent of HA entity metadata."""

from dataclasses import dataclass, field
from datetime import datetime

from .capabilities import VehicleCapabilities
from .exceptions import ErrorKind
from .month_summary import MonthSummary
from .parsing import JsonScalar, boolean, integer
from .ride_models import Ride


@dataclass(frozen=True)
class VehicleProfile:
    sn: str
    name: str
    model: str
    image_url: str | None = None
    observations: dict[str, JsonScalar] = field(default_factory=dict)


@dataclass(frozen=True)
class VehicleStatus:
    battery: float | None = None
    locked: bool | None = None
    powered: bool | None = None
    charging: bool | None = None
    range_precise: float | None = None
    range_estimated: float | None = None
    range_ai: float | None = None
    charge_remaining: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    capabilities: VehicleCapabilities = field(default_factory=VehicleCapabilities)
    observations: dict[str, JsonScalar] = field(default_factory=dict)
    precision: tuple[tuple[str, int], ...] = ()

    @property
    def acc_active(self) -> bool | None:
        return boolean(self.observations.get("loc.acc"))

    @property
    def seat_latch_locked(self) -> bool | None:
        code = integer(self.observations.get("barrel_lock_status"), 0, 1)
        return code == 0 if code is not None else None


@dataclass(frozen=True)
class Battery:
    key: str
    identified: bool
    voltage: float | None
    temperature: float | None
    cycles: int | None
    cycle_supported: bool | None
    cycle_raw: JsonScalar = None
    score_raw: JsonScalar = None
    electricity_raw: JsonScalar = None
    precision: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class BatteryInfo:
    batteries: tuple[Battery, ...] = ()
    charging_power_raw: float | None = None
    observations: dict[str, JsonScalar] = field(default_factory=dict)
    emergency_soc: int | None = None
    battery_type: str | None = None
    precision: tuple[tuple[str, int], ...] = ()
    pack_list_reported: bool = False

    @property
    def returned_pack_count(self) -> int | None:
        """Only an explicit pack list can establish that zero rows were returned."""
        return len(self.batteries) if self.pack_list_reported or self.batteries else None


@dataclass(frozen=True)
class LastRide:
    month: str
    mileage: float | None
    energy_raw: float | None
    ride_id: str | None
    ride: Ride | None = None


@dataclass(frozen=True)
class TravelMonth:
    month: str
    mileage: float | None = None
    energy_raw: float | None = None
    last_ride: LastRide | None = None
    rides: tuple[Ride, ...] = ()
    reported_ride_count: int | None = None
    reported_duration_s: float | None = None
    summary: MonthSummary | None = None
    precision: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class Freshness:
    attempted_at: datetime | None = None
    succeeded_at: datetime | None = None
    error: ErrorKind | None = None

    def valid(self, now: datetime, ttl: float) -> bool:
        """A successful query does not imply a known vehicle report time."""
        return (
            self.succeeded_at is not None and 0 <= (now - self.succeeded_at).total_seconds() <= ttl
        )


@dataclass(frozen=True)
class VehicleSnapshot:
    profile: VehicleProfile
    status: VehicleStatus = field(default_factory=VehicleStatus)
    battery: BatteryInfo = field(default_factory=BatteryInfo)
    travel: TravelMonth | None = None
    status_freshness: Freshness = field(default_factory=Freshness)
    battery_freshness: Freshness = field(default_factory=Freshness)
    travel_freshness: Freshness = field(default_factory=Freshness)
    present: bool = True
    profile_freshness: Freshness = field(default_factory=Freshness)
