"""Bounded live report changes; never mistake power-on or old imports for a ride."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .ride_events import LATE_WINDOW, SEEN_LIMIT, completed_report, ride_key
from .ride_lifecycle import fingerprint
from .ride_models import Ride


@dataclass
class RideReportCursor:
    previous: dict[str, str] = field(default_factory=dict)
    identity: tuple[int, int, int] | None = None
    received_at: datetime | None = None

    def observe(
        self, rides: tuple[Ride, ...], received_at: datetime, identity: tuple[int, int, int]
    ) -> tuple[tuple[str, Ride], ...]:
        if self.identity is not None and identity <= self.identity:
            return ()
        valid: dict[str, Ride] = {}
        conflicting: set[str] = set()
        for ride in rides:
            if not completed_report(ride, received_at):
                continue
            assert ride.ride_id is not None
            key = ride.ride_id
            previous_ride = valid.get(key)
            if previous_ride and fingerprint(previous_ride) != fingerprint(ride):
                conflicting.add(key)
            valid[key] = ride
        ordered = sorted(
            (ride for key, ride in valid.items() if key not in conflicting),
            key=lambda ride: (ride.ended_at, ride.ride_id or ""),
        )[-SEEN_LIMIT:]
        reports = [(ride_key(ride.ride_id or ""), ride) for ride in ordered]
        latest = {key: fingerprint(ride) for key, ride in reports}
        previous = self.previous
        baseline = (
            self.identity is None
            or self.identity[:2] != identity[:2]
            or self.received_at is None
            or not timedelta(0) <= received_at - self.received_at <= timedelta(hours=1)
        )
        self.identity, self.received_at = identity, received_at
        if baseline:
            self.previous = latest
            return ()

        # Keep every current ride ahead of omitted rows when the window fills.
        # Updating a dict in place would leave re-observed rides at their old positions.
        omitted = {key: value for key, value in previous.items() if key not in latest}
        self.previous = dict(list((omitted | latest).items())[-SEEN_LIMIT:])
        return tuple(
            ("reported" if key not in previous else "updated", ride)
            for key, ride in reports
            if ride.ended_at is not None
            and ride.ended_at >= received_at - LATE_WINDOW
            and previous.get(key) != latest[key]
        )
