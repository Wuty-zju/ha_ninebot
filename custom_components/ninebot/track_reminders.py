"""Opt-in, restart-safe local reminders for missing ride details."""

import hashlib
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers.storage import Store

from .ride_archive import vehicle_key
from .track_review import MAX_EXAMPLES, MAX_REVIEW_DAYS, TrackReview


async def async_check_reminder_access(hass: HomeAssistant, call: ServiceCall) -> None:
    """Only administrators and HA's own automations can issue a shared notice."""
    if call.context.user_id is not None:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user is None or not user.is_active or not user.is_admin:
            raise Unauthorized(context=call.context)


def _store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, dict[str, int]]]:
    return Store[dict[str, dict[str, int]]](
        hass, 1, f"ninebot.{entry_id}.track_alerts", private=True, atomic_writes=True
    )


def _notice(entry_id: str, vehicle: str) -> str:
    return "ninebot_tracks_" + hashlib.sha256(f"{entry_id}:{vehicle}".encode()).hexdigest()


def _key(vehicle: str, ride: str) -> str:
    return hashlib.sha256(f"{vehicle}:missing_detail:{ride}".encode()).hexdigest()


async def async_remind(
    hass: HomeAssistant,
    entry_id: str,
    sn: str,
    review: TrackReview,
    oldest: date,
    validate: Callable[[], Awaitable[None]],
) -> dict[str, Any]:
    """Called under the entry's lock. A partial pass cannot clear or send alerts."""
    if review.reasons:
        return {"status": "incomplete", "new_missing_count": None}
    vehicle = vehicle_key(sn)
    store = _store(hass, entry_id)
    try:
        previous = await store.async_load() or {}
        lower = oldest.toordinal()
        current = {
            owner: {
                key: day for key, day in entries.items() if lower <= day < lower + MAX_REVIEW_DAYS
            }
            for owner, entries in previous.items()
        }
        known = current.setdefault(vehicle, {})
        for ride in review.seen.difference(review.missing):
            known.pop(_key(vehicle, ride), None)
        new: list[str] = []
        for ride, ended in review.missing.items():
            identity = _key(vehicle, ride)
            if identity not in known:
                new.append(ride)
            known[identity] = ended.toordinal()
        current = {owner: entries for owner, entries in current.items() if entries}
    except (HomeAssistantError, OSError, ValueError, AttributeError, TypeError):
        return {"status": "storage_unavailable", "new_missing_count": None}

    await validate()
    if current != previous:
        try:
            await store.async_save(current)
        except (HomeAssistantError, OSError):
            return {"status": "storage_unavailable", "new_missing_count": None}
        await validate()
    for expired in previous.keys() - current.keys():
        persistent_notification.async_dismiss(hass, _notice(entry_id, expired))
    notification_id = _notice(entry_id, vehicle)
    if new:
        # Persistent notifications are visible beyond the requesting user's scope.
        message = (
            "有新的行程详情尚未保存在本机。请在九号行程档案中复查。"
            if hass.config.language.startswith("zh")
            else "New rides need a detail check. Review the Ninebot ride archive."
        )
        persistent_notification.async_create(
            hass, message, title="Ninebot", notification_id=notification_id
        )
    return {
        "status": "sent" if new else "no_change",
        "new_missing_count": len(new),
        "new_ride_ids": new[:MAX_EXAMPLES],
    }


async def async_remove_reminders(hass: HomeAssistant, entry_id: str) -> None:
    store = _store(hass, entry_id)
    try:
        saved = await store.async_load()
        if isinstance(saved, dict):
            for vehicle in saved:
                persistent_notification.async_dismiss(hass, _notice(entry_id, vehicle))
    finally:
        await store.async_remove()
