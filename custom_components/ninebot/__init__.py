"""Ninebot App integration with typed runtime and conservative migration."""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .account import ACCOUNT_METADATA, AUTOMATIC_TITLE, AccountDisplay, account_update
from .account_archive import (
    CONF_RETAIN_ARCHIVE,
    async_prepare_account,
    async_recorder_entries,
    async_remove_account,
)
from .archive_lifecycle import async_remove_archive
from .archive_options import register_download
from .assistant import (
    ASSISTANT_OPTIONS,
    TASK_POLICY_EPOCH,
    async_close_task_owner,
    async_resume_task_execution,
    async_sync_task_policy,
    async_update_assistant_api,
)
from .assistant_access import normalize_assistant_options
from .async_utils import async_drain
from .backup import backup_active, defer_removal
from .client import NinecliClient
from .const import (
    CONF_ACCOUNT,
    CONF_BUSINESS_UID,
    CONF_COORDINATES,
    CONF_SESSION_KEY,
    DOMAIN,
    PLATFORMS,
    SESSION_DIRECTORY,
)
from .coordinator import NinebotCoordinator
from .entity import async_audit_device_identities
from .event_store import RideEventPipeline
from .exceptions import NinebotError
from .frontend import async_register_frontend, async_update_archive_panel
from .history_capacity import history_capacity_mib
from .history_websocket import async_register_history_websocket, async_revoke_coordinate_access
from .identity import IdentityStore
from .migration import async_migrate
from .models import VehicleSnapshot
from .passport import CONF_RENEWAL_PROFILE, CONF_RENEWAL_REVISION, renewal_profile
from .polling_policy import CONF_POLLING_PROFILE, POLLING_OPTIONS, PollingPolicy
from .registry import (
    async_configure_debug_entities,
    async_configure_event_entities,
    async_enable_configured_controls,
    async_enable_standard_entities,
    async_migrate_entity_ids,
    async_remove_obsolete_entities,
)
from .renewal_history import RenewalHistory, renewal_store
from .ride_archive import ArchiveError, ArchiveFailure
from .runtime import NinebotConfigEntry, RuntimeData
from .services import async_register_actions
from .session import SessionManager, session_uid
from .statistics_store import TravelStatisticsStore
from .storage import ModelStorage
from .track_reminders import async_remove_reminders


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    register_download(hass)
    async_register_actions(hass)
    async_register_history_websocket(hass)
    await async_register_frontend(hass)
    return True


def manager_for(hass: HomeAssistant) -> SessionManager:
    key = f"{DOMAIN}_sessions"
    if key not in hass.data:
        hass.data[key] = SessionManager(
            Path(hass.config.path(".storage", SESSION_DIRECTORY)), async_get_clientsession(hass)
        )
    manager: SessionManager = hass.data[key]
    lifecycle = f"{key}_lifecycle"
    if lifecycle not in hass.data:
        hass.data[lifecycle] = True
        hass.async_create_task(manager.async_cleanup_sms())

        async def cleanup(_: object) -> None:
            await manager.async_cleanup_sms(shutdown=True)

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, cleanup)
    return manager


async def async_setup_entry(hass: HomeAssistant, entry: NinebotConfigEntry) -> bool:
    if backup_active(hass):
        raise ConfigEntryNotReady("Ninebot archive backup is in progress")
    profile = PollingPolicy.from_options(entry.options).name
    options = dict(entry.options)
    if ASSISTANT_OPTIONS.intersection(options):
        options = normalize_assistant_options(options)
    if options.get(CONF_POLLING_PROFILE) != profile:
        options[CONF_POLLING_PROFILE] = profile
        options.pop("poll_interval", None)
    if options != entry.options:
        hass.config_entries.async_update_entry(entry, options=options)
    manager = manager_for(hass)
    key = entry.data[CONF_SESSION_KEY]
    await manager.async_recover(key)
    try:
        uid = await hass.async_add_executor_job(session_uid, manager.path(key))
    except NinebotError as err:
        raise ConfigEntryAuthFailed("auth") from err
    if uid != entry.data.get(CONF_BUSINESS_UID):
        raise ConfigEntryAuthFailed("auth")
    ir.async_delete_issue(hass, DOMAIN, f"session_recovery_{entry.entry_id}")
    client = NinecliClient(
        manager.path(key),
        async_get_clientsession(hass),
        expected_uid=uid,
        renewal_profile=renewal_profile(entry.options),
        renewal_history=await RenewalHistory.async_load(hass, entry.entry_id),
    )
    store = ModelStorage(hass, entry.entry_id)
    try:
        await async_prepare_account(hass, uid, history_capacity_mib(entry.options) * 1024 * 1024)
    except (ArchiveError, OSError, ValueError):
        raise ConfigEntryNotReady(
            "Local history could not be restored; originals are retained"
        ) from None
    coordinator = NinebotCoordinator(hass, entry, client)
    entry.runtime_data = RuntimeData(
        client,
        coordinator,
        manager,
        store,
        events=RideEventPipeline(hass, entry.entry_id, coordinator),
        identities=IdentityStore(hass, entry),
    )
    try:
        await store.async_load()
        await coordinator.statistics.async_load()
        if coordinator.statistics.archive.backup_paused or (
            not coordinator.statistics.archive_ready
            and coordinator.statistics.error is ArchiveFailure.BUSY
        ):
            raise ConfigEntryNotReady("Ninebot archive backup is in progress")
        assert entry.runtime_data.identities is not None
        await entry.runtime_data.identities.async_load()
        cached = await coordinator.statistics.async_cached_profiles()
        coordinator.data = {profile.sn: VehicleSnapshot(profile) for profile in cached}
        try:
            await coordinator.async_config_entry_first_refresh()
        except (ConfigEntryNotReady, ConfigEntryAuthFailed) as err:
            if not cached:
                raise
            # This is historical availability, never a successful cloud sample.
            if isinstance(err, ConfigEntryAuthFailed):
                entry.async_start_reauth(hass)

        display = AccountDisplay.parse(entry.data.get(ACCOUNT_METADATA))
        if display.username is None and coordinator._list_freshness.succeeded_at is not None:
            try:
                display = AccountDisplay.parse(await client.async_get_account())
            except NinebotError:
                # Display enrichment cannot invalidate a loaded account; no retry loop.
                pass
        metadata, automatic, title = account_update(
            dict(entry.data),
            str(entry.data.get(CONF_ACCOUNT, "")),
            display,
            entry.title,
        )
        if metadata != entry.data.get(ACCOUNT_METADATA) or entry.title != title:
            hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, ACCOUNT_METADATA: metadata, AUTOMATIC_TITLE: automatic},
                title=title,
            )
        await entry.runtime_data.identities.async_prepare(
            s.profile for s in coordinator.data.values()
        )
        entry.runtime_data.obsolete_entities_removed = async_remove_obsolete_entities(hass, entry)
        async_configure_debug_entities(hass, entry)
        async_configure_event_entities(hass, entry)
        entry.runtime_data.standard_entities_enabled = async_enable_standard_entities(hass, entry)
        entry.runtime_data.configured_controls_enabled = async_enable_configured_controls(
            hass, entry
        )
        await async_migrate_entity_ids(hass, entry)
        async_audit_device_identities(hass, entry)
        if any(sn not in coordinator.preservation.progress for sn in coordinator.data):
            await coordinator.preservation.async_refresh_progress(
                tuple(coordinator.data), dt_util.utcnow()
            )
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        coordinator.realtime.start()
        coordinator.preservation.start()
        coordinator.async_schedule_statistics_refresh()
        async_sync_task_policy(hass, entry)
        await async_update_assistant_api(hass)
        await async_resume_task_execution(hass, entry)
        await async_update_archive_panel(hass, entry.entry_id, loaded=True)
    except BaseException:
        await async_update_archive_panel(hass, entry.entry_id, loaded=False)
        await async_close_task_owner(hass, entry, permanent=True)
        if entry.runtime_data.events:
            await entry.runtime_data.events.async_close()
        await coordinator.async_close()
        await async_update_assistant_api(hass)
        raise
    entry.runtime_data.applied_options = dict(entry.options)
    entry.runtime_data.applied_data = dict(entry.data)
    entry.async_on_unload(entry.add_update_listener(_async_options_listener))
    entry.async_on_unload(
        coordinator.async_add_listener(lambda: async_audit_device_identities(hass, entry))
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NinebotConfigEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await async_close_task_owner(hass, entry, permanent=True)
        if entry.runtime_data.events:
            await entry.runtime_data.events.async_close()
        await entry.runtime_data.coordinator.async_close()
        await async_update_archive_panel(hass, entry.entry_id, loaded=False)
        await async_update_assistant_api(hass)
        await entry.runtime_data.models.async_save()
        return True
    return False


def _async_options_listener(
    hass: HomeAssistant, entry: NinebotConfigEntry
) -> Coroutine[Any, Any, None]:
    # ConfigEntries evaluates this callback before scheduling its returned coroutine/save.
    async_sync_task_policy(hass, entry)
    if entry.options.get(CONF_COORDINATES) is False:
        async_revoke_coordinate_access(hass, entry.entry_id)
    return async_update_options(hass, entry)


async def async_update_options(hass: HomeAssistant, entry: NinebotConfigEntry) -> None:
    async_sync_task_policy(hass, entry)
    runtime = getattr(entry, "runtime_data", None)
    if (
        not isinstance(runtime, RuntimeData)
        or runtime.applied_options is None
        or runtime.applied_data is None
    ):
        await hass.config_entries.async_reload(entry.entry_id)
        return
    async with runtime.options_update_lock:
        if not hasattr(entry, "runtime_data") or entry.runtime_data is not runtime:
            return
        options, data = dict(entry.options), dict(entry.data)
        changed = {
            key
            for key in runtime.applied_options.keys() | options.keys()
            if runtime.applied_options.get(key) != options.get(key)
        }
        same_data = {k: v for k, v in data.items() if k != TASK_POLICY_EPOCH} == {
            k: v for k, v in (runtime.applied_data or {}).items() if k != TASK_POLICY_EPOCH
        }
        policy_changed = data.get(TASK_POLICY_EPOCH) != (runtime.applied_data or {}).get(
            TASK_POLICY_EPOCH
        )
        if same_data and not changed and not policy_changed:
            runtime.applied_data = data
            return
        # Treat a new revision as an edge. Setup takes the stored revision as
        # its baseline, so starting HA never repeats a previous manual request.
        revision = options.get(CONF_RENEWAL_REVISION)
        renew_once = (
            same_data
            and type(revision) is int
            and revision > runtime.applied_options.get(CONF_RENEWAL_REVISION, 0)
        )
        if renew_once:
            runtime.applied_options[CONF_RENEWAL_REVISION] = revision
        if same_data and changed <= POLLING_OPTIONS | ASSISTANT_OPTIONS | {
            CONF_RENEWAL_PROFILE,
            CONF_RENEWAL_REVISION,
        }:
            if CONF_RENEWAL_PROFILE in changed:
                await runtime.client.async_set_renewal_profile(renewal_profile(options))
            if renew_once:
                await runtime.coordinator.async_renew_credentials()
            if changed & POLLING_OPTIONS:
                await runtime.coordinator.async_reconfigure_polling(options)
            if policy_changed:
                await async_close_task_owner(hass, entry, remove=True, revoke_policy=False)
            if changed & ASSISTANT_OPTIONS or policy_changed:
                await async_update_assistant_api(hass)
                await async_resume_task_execution(hass, entry)
            runtime.applied_options = options
            # Only the internal epoch may change during this awaited hot update.
            runtime.applied_data = {
                **data,
                **(
                    {TASK_POLICY_EPOCH: entry.data[TASK_POLICY_EPOCH]}
                    if TASK_POLICY_EPOCH in entry.data
                    else {}
                ),
            }
            return
    # Changes that require a reload must use the new client. Its setup may
    # already have renewed the account, or established a shared retry delay.
    if await hass.config_entries.async_reload(entry.entry_id) and renew_once:
        if entry.data.get(CONF_SESSION_KEY) == data.get(CONF_SESSION_KEY) and entry.data.get(
            CONF_BUSINESS_UID
        ) == data.get(CONF_BUSINESS_UID):
            await entry.runtime_data.coordinator.async_renew_credentials()


async def async_migrate_entry(hass: HomeAssistant, entry: NinebotConfigEntry) -> bool:
    return await async_migrate(hass, entry, manager_for(hass))


async def async_remove_entry(hass: HomeAssistant, entry: NinebotConfigEntry) -> None:
    await async_update_archive_panel(hass, entry.entry_id, loaded=False)
    await async_close_task_owner(hass, entry, remove=True, permanent=True)
    if isinstance(runtime := getattr(entry, "runtime_data", None), RuntimeData):
        # HA still calls remove when platform unload failed. No SQL actor may
        # remain open over a file that is about to be removed.
        if runtime.events:
            await runtime.events.async_close()
        await runtime.coordinator.async_close()
        await async_update_assistant_api(hass)

    async def remove() -> None:
        try:
            if not entry.options.get(CONF_RETAIN_ARCHIVE, True):
                await async_remove_account(hass, str(entry.data[CONF_BUSINESS_UID]), entry.entry_id)
                await async_remove_archive(hass, entry.entry_id)
        except (ArchiveError, OSError):
            ir.async_create_issue(
                hass,
                DOMAIN,
                f"ride_archive_remove_{entry.entry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="ride_archive_removal",
            )
            return
        ir.async_delete_issue(hass, DOMAIN, f"ride_archive_remove_{entry.entry_id}")
        ir.async_delete_issue(hass, DOMAIN, f"ride_archive_{entry.entry_id}")
        ir.async_delete_issue(hass, DOMAIN, f"ride_archive_objects_{entry.entry_id}")

    async def cleanup() -> None:
        failed = False

        async def remove_store(operation: Callable[[], Awaitable[None]]) -> None:
            nonlocal failed
            try:
                await operation()
            except (OSError, ValueError):
                failed = True

        uid = entry.data.get(CONF_BUSINESS_UID)
        if isinstance(uid, str) and uid and uid == entry.unique_id:
            try:
                await async_recorder_entries(hass, uid, entry.entry_id)
            except (OSError, ValueError):
                failed = True
        if not defer_removal(hass, remove):
            await remove()
        await remove_store(TravelStatisticsStore(hass, entry.entry_id).async_remove)
        await remove_store(renewal_store(hass, entry.entry_id).async_remove)
        await remove_store(IdentityStore(hass, entry).async_remove)

        key = entry.data.get(CONF_SESSION_KEY)
        if isinstance(key, str):
            try:
                await manager_for(hass).async_remove(
                    key,
                    str(entry.data[CONF_BUSINESS_UID]),
                    lambda: any(
                        other.entry_id != entry.entry_id and other.data.get(CONF_SESSION_KEY) == key
                        for other in hass.config_entries.async_entries(DOMAIN)
                    ),
                )
            except (NinebotError, OSError, ValueError):
                ir.async_create_issue(
                    hass,
                    DOMAIN,
                    f"session_cleanup_{entry.entry_id}",
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="session_cleanup",
                )
        models = (
            runtime.models
            if isinstance(runtime, RuntimeData)
            else ModelStorage(hass, entry.entry_id)
        )
        await remove_store(models.async_remove)
        await remove_store(lambda: RideEventPipeline.async_remove_store(hass, entry.entry_id))
        await remove_store(lambda: async_remove_reminders(hass, entry.entry_id))
        issue = f"entry_cleanup_{entry.entry_id}"
        if failed:
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="entry_cleanup",
            )
        else:
            ir.async_delete_issue(hass, DOMAIN, issue)

    await async_drain(asyncio.create_task(cleanup()))
