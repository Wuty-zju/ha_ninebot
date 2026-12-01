"""A short, local window of tracker observations for the archive map."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import history
from homeassistant.core import HomeAssistant, State

from .parsing import number

MAX_WINDOW = timedelta(hours=6)
MAX_ROWS = 16000
GAP_SECONDS = 300


class PositionWindowFull(ValueError):
    """The selected range has too many observations to display."""


def timeline(
    rows: Iterable[State | dict[str, Any]], *, since: datetime | None = None
) -> list[list[float | None]]:
    """Fold consecutive writes at one position, keeping the first and last observed times.

    A null position is a real break. A quiet interval also breaks continuity, even
    when the first observation after it repeats the old coordinates.
    """
    spans: list[list[float | None]] = []
    last_seen: float | None = None
    last_position: tuple[float | None, float | None] | None = None
    for row in rows:
        if not isinstance(row, State) or (since is not None and row.last_updated < since):
            continue
        at = row.last_updated.timestamp()
        lat = number(row.attributes.get("latitude"), -90, 90)
        lon = number(row.attributes.get("longitude"), -180, 180)
        position = (lat, lon)
        if row.state in {"unavailable", "unknown"} or lat is None or lon is None:
            position = (None, None)
        if last_seen is not None and at < last_seen:
            continue
        if position == last_position and last_seen is not None and at - last_seen <= GAP_SECONDS:
            spans[-1][1] = at
        else:
            spans.append([at, at, *position])
        last_seen, last_position = at, position
    return spans


def read_positions(
    hass: HomeAssistant, start: datetime, end: datetime, trackers: dict[str, datetime]
) -> dict[str, list[list[float | None]]]:
    """Use Recorder's history reader in its executor, without a synthetic initial state."""
    active = [
        entity_id for entity_id, since in trackers.items() if 2000 <= since.year and since < end
    ]
    if not active:
        return {entity_id: [] for entity_id in trackers}
    start = max(start, min(trackers[entity_id] for entity_id in active))
    data = history.get_significant_states(
        hass, start, end, active, include_start_time_state=False, significant_changes_only=False
    )
    if sum(len(rows) for rows in data.values()) > MAX_ROWS:
        raise PositionWindowFull
    return {
        entity_id: timeline(data.get(entity_id, ()), since=since)
        for entity_id, since in trackers.items()
    }
