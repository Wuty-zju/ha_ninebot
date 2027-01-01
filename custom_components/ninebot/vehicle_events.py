"""Evidence-based transitions between successful, ordered status observations."""

from dataclasses import dataclass
from datetime import datetime

EVENT_CHARGE_RECEIPT = "ninebot_charge_receipt"

TRANSITIONS = (
    ("powered_off", "powered_on"),
    ("charging_stopped", "charging_started"),
    ("unlocked", "locked"),
    ("seat_unlocked", "seat_locked"),
)


@dataclass(frozen=True)
class StatusObservation:
    identity: tuple[int, int, int]  # runtime generation, vehicle ownership, receipt revision
    received_at: datetime
    values: tuple[bool | None, bool | None, bool | None, bool | None]
    battery_percent: float | None = None


@dataclass(frozen=True, slots=True)
class ChargeSession:
    """One pair of observed transitions. Keep the ownership stamp out of public data."""

    start: StatusObservation
    end: StatusObservation

    def receipt(self) -> dict[str, str | float | None]:
        return {
            **charge_interval(self.start, self.end),
            "ended_at": self.end.received_at.isoformat(),
            "end_percent": self.end.battery_percent,
        }


def charge_interval(
    start: StatusObservation, current: StatusObservation
) -> dict[str, str | float | None]:
    """Measure only the interval between successful status receipts."""
    before, after = start.battery_percent, current.battery_percent
    return {
        "started_at": start.received_at.isoformat(),
        "observed_duration_s": int((current.received_at - start.received_at).total_seconds()),
        "start_percent": before,
        "change_percentage_points": (
            round(after - before, 10) if before is not None and after is not None else None
        ),
    }


@dataclass
class StatusEventCursor:
    """A runtime-only baseline: reconnection is never a history replay."""

    previous: StatusObservation | None = None
    charge_started: StatusObservation | None = None
    completed_charge: tuple[StatusObservation, StatusObservation] | None = None

    def active_interval(self, sample: StatusObservation) -> dict[str, str | float | None] | None:
        """Require a continuous edge and the exact receipt the event listener processed."""
        if self.charge_started is None or self.previous != sample or sample.values[1] is not True:
            return None
        return charge_interval(self.charge_started, sample)

    def observe(self, sample: StatusObservation | None, *, max_gap_s: int) -> tuple[str, ...]:
        previous = self.previous
        self.completed_charge = None
        if sample is None:
            self.previous = None
            self.charge_started = None
            return ()
        if previous is not None and sample.identity <= previous.identity:
            return ()
        self.previous = sample
        if (
            previous is None
            or sample.identity[:2] != previous.identity[:2]
            or not 0 <= (sample.received_at - previous.received_at).total_seconds() <= max_gap_s
        ):
            self.charge_started = None
            return ()
        changes = tuple(
            TRANSITIONS[index][int(current)]
            for index, (old, current) in enumerate(zip(previous.values, sample.values, strict=True))
            if type(old) is bool and type(current) is bool and old != current
        )
        if "charging_started" in changes:
            self.charge_started = sample
        elif sample.values[1] is not True:
            if (
                "charging_stopped" in changes
                and self.charge_started is not None
                and sample.received_at > self.charge_started.received_at
            ):
                self.completed_charge = (self.charge_started, sample)
            self.charge_started = None
        return changes
