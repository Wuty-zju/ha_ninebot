"""Current charge progress and optional wall-meter readings for completed observations."""

import asyncio
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components.recorder import get_instance, history
from homeassistant.core import HomeAssistant, ServiceCall, State
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from sqlalchemy.exc import SQLAlchemyError

from .compat import validation as vol
from .const import DOMAIN
from .parsing import number
from .runtime import NinebotConfigEntry
from .services import status_sensor_scope, validation_error
from .vehicle_events import ChargeSession


def _validate_options(data: dict[str, Any]) -> dict[str, Any]:
    if data.get("current") and (
        data.get("meter_entity_id") or data.get("dedicated") or "ended_at" in data
    ):
        raise vol.Invalid("Meter readings and end times require a completed charge")
    return data


CHARGE_REPORT_SCHEMA = vol.Schema(
    vol.All(
        {
            vol.Required("device_id"): cv.string,
            vol.Optional("current", default=False): cv.boolean,
            vol.Optional("meter_entity_id"): vol.All(cv.entity_id, vol.Match(r"^sensor\.")),
            vol.Optional("dedicated", default=False): cv.boolean,
            vol.Optional("ended_at"): vol.All(str, cv.datetime),
        },
        _validate_options,
    )
)

MAX_DURATION = timedelta(hours=24)
MAX_EDGE_S = 120
MAX_GAP_S = 300


def measure_outlet(
    rows: Iterable[State | dict[str, Any]], start: datetime, end: datetime
) -> dict[str, Any]:
    """Use two actual readings inside the observation. Never extrapolate a counter."""
    result: dict[str, Any] = {
        "status": "missing_readings",
        "kwh": None,
        "samples": 0,
        "max_gap_s": None,
    }
    first: datetime | None = None
    previous: datetime | None = None
    unit = state_class = reset = None
    baseline = last = 0.0
    largest_gap = 0.0
    for row in rows:
        if not isinstance(row, State):
            return {**result, "status": "invalid_reading"}
        at = row.last_updated
        if not start <= at <= end:
            continue
        attrs = row.attributes
        value = number(row.state, 0)
        current_unit = attrs.get("unit_of_measurement")
        if value is None:
            return {**result, "status": "invalid_reading"}
        if (
            attrs.get("device_class") != "energy"
            or attrs.get("state_class") not in ("total", "total_increasing")
            or current_unit not in ("Wh", "kWh")
            or (unit is not None and current_unit != unit)
            or (state_class is not None and attrs.get("state_class") != state_class)
        ):
            return {**result, "status": "incompatible_meter"}
        if previous is None:
            first, baseline, unit = at, value, current_unit
            state_class, reset = attrs.get("state_class"), attrs.get("last_reset")
        else:
            if at <= previous:
                return {**result, "status": "clock_conflict"}
            if value < last or attrs.get("last_reset") != reset:
                return {**result, "status": "counter_reset"}
            largest_gap = max(largest_gap, (at - previous).total_seconds())
        previous, last = at, value
        result["samples"] += 1

    if first is None or previous is None or previous == first:
        return result
    opening, closing = (first - start).total_seconds(), (end - previous).total_seconds()
    result.update(
        first_at=first.isoformat(),
        last_at=previous.isoformat(),
        start_offset_s=opening,
        end_offset_s=closing,
        max_gap_s=largest_gap,
        source_unit=unit,
    )
    # Bound the edges proportionally for a short charge as well as absolutely.
    tolerance = min(MAX_EDGE_S, (end - start).total_seconds() / 4)
    if max(opening, closing) > tolerance:
        result["status"] = "missing_boundary"
    elif largest_gap > MAX_GAP_S:
        result["status"] = "reading_gap"
    else:
        result.update(
            status="measured", kwh=round((last - baseline) / (1000 if unit == "Wh" else 1), 9)
        )
    return result


def _read_meter(hass: HomeAssistant, meter: str, start: datetime, end: datetime) -> dict[str, Any]:
    """Keep Recorder access and reduction together in the Recorder executor."""
    tick = timedelta(microseconds=1)
    states = history.get_significant_states(
        hass,
        start - tick,
        end + tick,
        [meter],
        include_start_time_state=False,
        significant_changes_only=False,
    )
    return measure_outlet(states.get(meter, ()), start, end)


async def _outlet(hass: HomeAssistant, meter: str, session: ChargeSession) -> dict[str, Any]:
    start, end = session.start.received_at, session.end.received_at
    if end <= start or end > dt_util.utcnow():
        return {"status": "clock_conflict", "kwh": None}
    if end - start > MAX_DURATION:
        return {"status": "window_too_long", "kwh": None}
    if "recorder" not in hass.config.components:
        return {"status": "recorder_unavailable", "kwh": None}
    try:
        recorder = get_instance(hass)
        async with asyncio.timeout(12):
            # The last meter update can still be queued when the stop event fires.
            if commit := recorder.async_get_commit_future():
                await asyncio.shield(commit)
            return await recorder.async_add_executor_job(_read_meter, hass, meter, start, end)
    except (HomeAssistantError, SQLAlchemyError, OSError, ValueError):
        return {"status": "recorder_unavailable", "kwh": None}


def charge_scope(
    hass: HomeAssistant,
    call: ServiceCall,
    user: User | None,
    *,
    current: bool,
) -> tuple[NinebotConfigEntry, str, er.RegistryEntry | None]:
    """Check the current entities as one read, including the charging flag for live reports."""
    entry, sn = status_sensor_scope(hass, call, user, "battery", match_translation_key=True)
    if current:
        status_sensor_scope(
            hass, call, user, "charging", platform="binary_sensor", match_translation_key=True
        )
    event = next(
        (
            row
            for row in er.async_entries_for_device(er.async_get(hass), call.data["device_id"])
            if row.config_entry_id == entry.entry_id
            and row.platform == DOMAIN
            and row.domain == "event"
            and row.translation_key == "vehicle_event"
            and row.disabled_by is None
        ),
        None,
    )
    if user and not user.permissions.access_all_entities(POLICY_READ):
        meter = call.data.get("meter_entity_id")
        if (
            event is None
            or not user.permissions.check_entity(event.entity_id, POLICY_READ)
            or (meter and not user.permissions.check_entity(meter, POLICY_READ))
        ):
            raise Unauthorized(context=call.context, permission=POLICY_READ)
    return entry, sn, event


def _progress(entry: NinebotConfigEntry, sn: str, tracking: bool) -> dict[str, Any]:
    runtime = entry.runtime_data
    sample = runtime.coordinator.status_observation(sn)
    state = "unavailable"
    interval = None
    if sample is not None:
        charging = sample.values[1]
        if charging is True:
            cursor = runtime.charge_cursors.get(sn) if tracking else None
            interval = cursor.active_interval(sample) if cursor else None
            state = "charging" if interval else "start_unobserved"
        else:
            state = "not_charging" if charging is False else "not_reported"
    return {
        "status": state,
        "received_at": sample.received_at.isoformat() if sample else None,
        "battery_soc_percent": sample.battery_percent if sample else None,
        "session": interval,
        "outlet": {"status": "not_checked", "kwh": None},
    }


async def async_charge_report(hass: HomeAssistant, call: ServiceCall) -> dict[str, Any]:
    """Return a live local observation on request, or the latest completed receipt by default."""
    meter: str | None = call.data.get("meter_entity_id")
    user_id = call.context.user_id
    if call.data.get("current"):
        user = await hass.auth.async_get_user(user_id) if user_id else None
        entry, sn, event = charge_scope(hass, call, user, current=True)
        return _progress(entry, sn, event is not None)

    async def scope() -> tuple[ChargeSession | None, str | None, er.RegistryEntry | None]:
        user = await hass.auth.async_get_user(user_id) if user_id else None
        entry, sn, event = charge_scope(hass, call, user, current=False)
        runtime = entry.runtime_data
        session = runtime.charge_sessions.get(sn)
        identity = runtime.coordinator.event_receipt_identity(sn, "status")
        if event is None or not session or not identity or session.end.identity[:2] != identity[:2]:
            return None, None, None
        return session, event.id, er.async_get(hass).async_get(meter) if meter else None

    session, event_key, meter_row = await scope()
    if not session or (
        "ended_at" in call.data and call.data["ended_at"] != session.end.received_at
    ):
        return {
            "status": "no_complete_session",
            "session": None,
            "outlet": {"status": "not_checked", "kwh": None},
        }

    outlet: dict[str, Any]
    if not meter:
        outlet = {"status": "not_configured", "kwh": None}
    elif not call.data["dedicated"]:
        outlet = {"status": "shared_or_unknown", "kwh": None}
    elif hass.states.get(meter) is None or (
        meter_row
        and (meter_row.disabled_by is not None or meter_row.created_at > session.start.received_at)
    ):
        outlet = {"status": "missing_readings", "kwh": None}
    else:
        outlet = await _outlet(hass, meter, session)
        latest, current_event, current_meter = await scope()
        if (
            latest is not session
            or current_event != event_key
            or current_meter is not meter_row
            or hass.states.get(meter) is None
        ):
            raise validation_error("query_unavailable")
    return {"status": "observed", "session": session.receipt(), "outlet": outlet}
