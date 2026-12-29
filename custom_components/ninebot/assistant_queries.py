"""Bounded local queries and public help shared by native tools; no model or cloud transport."""

import asyncio
import json
import re
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from functools import partial
from time import monotonic
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .archive_browse import recorded_date_basis
from .archive_runtime import ArchiveStatistics
from .assistant import current_access, tasks_ready
from .assistant_catalog import (
    BY_KEY,
    COMPLETED_FOUR_WEEKS,
    DEPARTURE_METRIC,
    HOUSEHOLD_TOOL,
    MULTI_VEHICLE_TOOLS,
    QUERY_SPECS,
    RANGE_TOOL,
    RELATIVE_PERIODS,
    STATISTIC_METRICS,
    TASK_SPECS,
    changed_statistic,
    receipt_arguments,
)
from .assistant_departure import (
    STATUS_TOOL,
    async_resolve_departure,
    remember_departure,
    resume_departure,
)
from .assistant_errors import TOOL_ERRORS, TOOL_TIMEOUT, checked_result, tool_failure
from .assistant_evidence import (
    charge_progress_summary,
    household_summary,
    range_summary,
    status_reading,
)
from .assistant_knowledge import KnowledgeUnavailable, search_help
from .assistant_limits import ReadLimitExceeded, read_slot
from .assistant_policy import (
    AssistantError,
    AssistantScope,
    async_authorize,
    async_require_admin,
    operation_allowed,
)
from .assistant_references import STATISTIC_MENUS
from .assistant_views import (
    RIDE_UNITS,
    STATUS_GROUPS,
    AssistantView,
    archive_vehicle_label,
    departure_profile_view,
    detail_view,
    mapping,
    monthly_records_view,
    riding_days_view,
    safe_label,
    statistic_diagnosis,
    statistics_view,
    status_view,
    sync_view,
    trip_range_view,
    trips_view,
    weekly_activity_view,
    weekly_energy_view,
)
from .backup import backup_active
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE, CONF_ACCOUNT, CONF_BUSINESS_UID, CONF_SESSION_KEY, DOMAIN
from .history_actions import cursor_value
from .history_budget import configured_budget, request_interval
from .household_month import ENDED_RIDES, RATE, SERVER_MONTH, household_window
from .identity import device_sn
from .parsing import full_month, numeric
from .period_statistics import business_week
from .recorded_actions import business_date
from .ride_archive import ArchiveError, ArchiveFailure
from .ride_comparison import (
    VIEW_LIFETIME,
    RideView,
    async_check_ride_scopes,
    async_compare_rides,
    async_ride_map_link,
    async_ride_selection,
    current_ride_selection,
)
from .statistics_actions import METRICS, UNITS
from .track_review import PRESERVATION_AGE

MAX_RIDE_BYTES = 2 * 1024
MAX_VEHICLES = 20
TOOL_SPECS = {spec.key: spec for spec in QUERY_SPECS}


def period_dates(period: str, now: datetime) -> tuple[date, date]:
    today = now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    if period == "today":
        return today, today
    if period == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if period == "this_month":
        return today.replace(day=1), today
    if period == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if re.fullmatch(r"20[0-9]{2}-(0[1-9]|1[0-2])", period):
        start = date.fromisoformat(f"{period}-01")
        if start > today:
            raise AssistantError("invalid_arguments")
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return start, min(today, next_month - timedelta(days=1))
    try:
        selected = date.fromisoformat(business_date(period))
    except vol.Invalid as err:
        raise AssistantError("invalid_arguments") from err
    if selected > today:
        raise AssistantError("invalid_arguments")
    return selected, selected


def _statistic_window(args: dict[str, Any], now: datetime) -> tuple[date, date, bool]:
    period = args["period"]
    if args.get("metric") == DEPARTURE_METRIC:
        today = now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
        monthly = period in ("last_month", "this_month") or len(period) == 7
        if "through_date" in args and not monthly:
            raise AssistantError("invalid_arguments")
        if period == COMPLETED_FOUR_WEEKS:
            start, end = today - timedelta(days=28), today - timedelta(days=1)
        elif "/" in period:
            start, end = (date.fromisoformat(part) for part in period.split("/"))
        else:
            start, end = period_dates(period, now)
            if "through_date" in args:
                cutoff = date.fromisoformat(args["through_date"])
                if not start <= cutoff <= end:
                    raise AssistantError("invalid_arguments")
                end = cutoff
            if end == today and monthly:
                end -= timedelta(days=1)
        if not start <= end < today:
            raise AssistantError("invalid_arguments")
        return start, end, False
    start, end = period_dates(period, now)
    monthly = period in {"this_month", "last_month"} or len(period) == 7
    if "through_date" in args:
        if not monthly:
            raise AssistantError("invalid_arguments")
        if args["through_date"] != end.isoformat():
            raise AssistantError("period_changed")
    return start, end, monthly


def _receipt_dates(period: str, start: str, end: str) -> dict[str, str]:
    if "/" in period:
        return {"start_date": start, "end_date": end}
    if len(period) == 7:
        return {"month": period, "through_date": end}
    return {"date": period}


async def _action(
    hass: HomeAssistant,
    scope: AssistantScope,
    name: str,
    arguments: dict[str, Any],
    *,
    retry_busy: bool = False,
) -> tuple[dict[str, Any], int]:
    for attempt in (1, 2):
        try:
            response = await hass.services.async_call(
                DOMAIN,
                name,
                {"device_id": scope.vehicle_ref, **arguments},
                blocking=True,
                return_response=True,
                context=scope.context,
            )
            break
        except HomeAssistantError as err:
            if (
                attempt != 1
                or not retry_busy
                or err.translation_domain != DOMAIN
                or err.translation_key != "busy"
            ):
                raise
            await scope.async_validate(hass)
    if not isinstance(response, dict):
        raise AssistantError("local_data_missing")
    return response, attempt


def _vehicle_refs(hass: HomeAssistant, operation: str | None = None) -> Iterator[str]:
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        access = current_access(entry)
        if not access.enabled or not access.vehicles:
            continue
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if (sn := device_sn(entry, device)) is not None and operation_allowed(
                access, sn, operation
            ):
                yield device.id


async def async_vehicle_scopes(
    hass: HomeAssistant, context: Context | None, *, limit: int, operation: str = "get_vehicles"
) -> list[AssistantScope]:
    """Use stable ordering for paged discovery; help needs only one witness."""
    candidates: Iterable[str] = _vehicle_refs(hass, operation)
    if limit > 1:
        candidates = sorted(set(candidates))
    scopes: list[AssistantScope] = []
    for device_id in candidates:
        try:
            scope = await async_authorize(hass, context, device_id, operation=operation)
        except AssistantError:
            continue
        scopes.append(scope)
        if len(scopes) == limit:
            break
    if not scopes:
        raise AssistantError("not_authorized")
    return scopes


async def async_visible_keys(
    hass: HomeAssistant,
    context: Context | None,
    *,
    vehicle_ref: str | None = None,
    queries_only: bool = False,
) -> frozenset[str]:
    """Advertise the union of authorized operations; calls always recheck their target."""
    await async_require_admin(hass, context)
    include_tasks = not queries_only and tasks_ready(hass) and not backup_active(hass)
    specs = (*QUERY_SPECS, *TASK_SPECS) if include_tasks else QUERY_SPECS
    witnesses: dict[str, AssistantScope] = {}
    targets = (vehicle_ref,) if vehicle_ref is not None else _vehicle_refs(hass)
    pairs: dict[str, dict[str, AssistantScope]] = {key: {} for key in MULTI_VEHICLE_TOOLS}
    for target in targets:
        try:
            scope = await async_authorize(hass, context, target)
        except AssistantError:
            continue
        access = current_access(scope.entry)
        for spec in specs:
            if spec.key in witnesses or not operation_allowed(access, scope.sn, spec.key):
                continue
            if spec.key in pairs:
                if vehicle_ref is not None:
                    continue
                selected = replace(scope, operation=spec.key, precise_range=spec.key == RANGE_TOOL)
                if selected.precise_range:
                    try:
                        await selected.async_validate(hass)
                    except AssistantError:
                        continue
                pairs[spec.key].setdefault(scope.sn, selected)
                if len(pairs[spec.key]) < 2:
                    continue
            witnesses[spec.key] = scope
        if len(witnesses) == len(specs):
            break
    await async_require_admin(hass, context)
    task_access = include_tasks and tasks_ready(hass) and not backup_active(hass)
    visible: set[str] = set()
    for key, scope in witnesses.items():
        try:
            scope.assert_current(hass)
        except AssistantError:
            continue
        if not BY_KEY[key].task or task_access:
            visible.add(key)
    for key, pair in pairs.items():
        if key in visible:
            try:
                for witness in pair.values():
                    witness.assert_current(hass)
            except AssistantError:
                visible.discard(key)
    return frozenset(visible)


async def async_other_vehicle_choices(
    hass: HomeAssistant, context: Context | None, reference: str
) -> list[AssistantScope]:
    """Exclude the anchor from visible vehicles before checking the requested read grant."""
    # One extra slot for the anchor and one for a truncated choice list.
    visible = await async_vehicle_scopes(hass, context, limit=MAX_VEHICLES + 2)
    return [scope for scope in visible if scope.vehicle_ref != reference]


def vehicle_list_view(hass: HomeAssistant, scopes: list[AssistantScope]) -> AssistantView:
    registry = dr.async_get(hass)
    rows: list[dict[str, Any]] = []
    for scope in scopes[:MAX_VEHICLES]:
        device = registry.async_get(scope.vehicle_ref)
        if device is None:
            raise AssistantError("not_authorized")
        scope.assert_current(hass)
        snapshot = scope.runtime.coordinator.data[scope.sn]
        private_ids = [scope.sn]
        private_ids.extend(
            value
            for key in (CONF_ACCOUNT, CONF_BUSINESS_UID, CONF_SESSION_KEY)
            if isinstance(value := scope.entry.data.get(key), str)
        )
        grant = current_access(scope.entry).vehicles[scope.sn]
        capabilities = {}
        if "status" in grant.reads:
            capabilities["cached_status"] = snapshot.status_freshness.succeeded_at is not None
        if grant.reads.intersection(("statistics", "trips", "sync")):
            capabilities["local_history"] = scope.runtime.coordinator.statistics.archive_ready
        rows.append(
            {
                "vehicle_ref": device.id,
                "label": safe_label(
                    device.name_by_user or snapshot.profile.name,
                    *private_ids,
                ),
                "allowed_reads": sorted(grant.reads),
                "capabilities": capabilities,
            }
        )
    more = len(scopes) > MAX_VEHICLES
    return AssistantView(
        data={"vehicles": rows, "more_available": more},
        evidence={
            "source_kind": "runtime_snapshot",
            "capabilities_basis": "local_cache_and_archive_readiness",
        },
        warnings=["narrow_the_account_ai_selection"] if more else [],
    )


def vehicle_selection_step(hass: HomeAssistant, choices: list[AssistantScope]) -> dict[str, Any]:
    roster = vehicle_list_view(hass, choices).data
    return {
        "type": "select_vehicle",
        "parameter": "device_id",
        "choices": [
            {"device_id": row["vehicle_ref"], "label": row["label"]} for row in roster["vehicles"]
        ],
        "more_available": roster["more_available"],
    }


def other_vehicle_step(
    hass: HomeAssistant,
    choices: list[AssistantScope],
    anchor: str,
    args: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Freeze the user's requested statistic while waiting for a vehicle choice."""
    step = vehicle_selection_step(hass, choices)
    if "metric" in args:
        start, end, monthly = _statistic_window(args, now)
        period = (
            f"{start}/{end}"
            if args["metric"] == DEPARTURE_METRIC
            else start.strftime("%Y-%m")
            if monthly
            else start.isoformat()
        )
        for position, row in enumerate(step["choices"], 1):
            row["position"] = position
        step["query_context"] = {
            "selection": "other_vehicle",
            "choice_ids": [row["device_id"] for row in step["choices"]],
            "device_id": anchor,
            "metric": args["metric"],
            **_receipt_dates(period, start.isoformat(), end.isoformat()),
        }
    return step


# Per-instance native menus hold only query parameters; every use enters the ordinary read gate.
_MENU_LIFETIME = 15 * 60
_MENU_LIMIT = 64


@dataclass(frozen=True)
class _StatisticMenu:
    expires: float
    arguments: dict[str, Any]
    order: tuple[str, ...]
    entry_ids: frozenset[str]


def _numbered_read(
    hass: HomeAssistant,
    user_id: str,
    request_id: str,
    step: dict[str, Any],
    scopes: list[AssistantScope],
) -> None:
    pending = step.get("query_context")
    if pending is None:
        return
    menus = hass.data.setdefault(STATISTIC_MENUS, {})
    now = monotonic()
    while menus:
        oldest = next(iter(menus))
        if menus[oldest].expires > now and len(menus) < _MENU_LIMIT:
            break
        del menus[oldest]
    key = request_id[:12]
    if (user_id, key) in menus:
        key = request_id
    arguments = {
        "vehicle_ref": pending["device_id"],
        **receipt_arguments(pending),
    }
    menus[user_id, key] = _StatisticMenu(
        now + _MENU_LIFETIME,
        arguments,
        tuple(pending["choice_ids"]),
        frozenset(s.entry.entry_id for s in scopes),
    )
    for row in step["choices"]:
        row["choice"] = f"{key}.{row['position']}"
    step["on_reply"] = "Call get_statistics with only the selected row's choice."


def _resume_numbered_read(hass: HomeAssistant, user_id: str, choice: object) -> dict[str, Any]:
    if not isinstance(choice, str) or not re.fullmatch(
        r"(?:[a-f0-9]{12}|[a-f0-9]{32})\.[1-9][0-9]?", choice
    ):
        raise AssistantError("invalid_arguments")
    key, _, position = choice.partition(".")
    menus = hass.data.get(STATISTIC_MENUS, {})
    menu = menus.get((user_id, key))
    if menu is None or menu.expires <= monotonic():
        menus.pop((user_id, key), None)
        raise AssistantError("vehicle_selection_required")
    if int(position) > len(menu.order):
        raise AssistantError("invalid_arguments")
    return {**menu.arguments, "selected_other_vehicle": menu.order[int(position) - 1]}


async def _status_scope(
    hass: HomeAssistant, scope: AssistantScope, args: dict[str, Any]
) -> AssistantScope:
    """Validate explicit requests before reading and again when delivering the result."""
    metric = args.get("metric")
    if metric is None:
        return await scope.async_status_overview(hass)
    if metric == "charge_progress":
        return replace(scope, charge_progress=True)
    precise = metric == "precise_range_km"
    battery = metric in ("battery_soc_percent", "charging_report") or (
        precise and "target_percent" in args
    )
    if precise or battery:
        scope = replace(scope, precise_range=precise, main_battery=battery)
        await scope.async_validate(hass)
    return scope


async def _vehicle_query(
    hass: HomeAssistant,
    scope: AssistantScope,
    key: str,
    args: dict[str, Any],
    now: datetime,
    period_now: datetime | None = None,
) -> tuple[AssistantView, dict[str, Any]]:
    query: dict[str, Any] = {}
    if key == "get_vehicle_status":
        co = scope.runtime.coordinator
        failure = getattr(co, "query_failure", None)
        metric = args.get("metric")
        pack_index = args.get("pack_index")
        if pack_index is not None and metric != "battery_packs":
            raise AssistantError("invalid_arguments")
        target = args.get("target_percent")
        if target is not None and metric != "charging_report" and "distance_km" not in args:
            raise AssistantError("invalid_arguments")
        if "reserve_km" in args and "distance_km" not in args:
            raise AssistantError("invalid_arguments")
        if "distance_km" in args and metric != "precise_range_km":
            raise AssistantError("invalid_arguments")
        groups = ("profile", "status", "battery") if metric is None else STATUS_GROUPS[metric]
        query["language"] = args.get("language") or (
            "zh-Hans" if hass.config.language.startswith("zh") else "en"
        )
        if metric is not None:
            query["metric"] = metric
        if metric == "charge_progress":
            result, attempts = await _action(hass, scope, "get_charge_report", {"current": True})
            interval = mapping(result.get("session"))
            return AssistantView(
                data={
                    "status": result.get("status"),
                    "battery_soc_percent": result.get("battery_soc_percent"),
                    **{
                        key: interval.get(key)
                        for key in (
                            "started_at",
                            "observed_duration_s",
                            "start_percent",
                            "change_percentage_points",
                        )
                    },
                },
                quality={"received_at": result.get("received_at")},
                evidence={"source_kind": "local_charge_observation"},
            ), {**query, "local_action_attempts": attempts}
        if "distance_km" in args:
            plan = {"distance_km": args["distance_km"], "reserve_km": args.get("reserve_km", 0)}
            if target is not None:
                plan["target_percent"] = target
            result, attempts = await _action(hass, scope, "check_trip_range", plan)
            view = trip_range_view(
                result, plan["distance_km"], plan["reserve_km"], query["language"], target=target
            )
            if view is None:
                raise AssistantError("unsupported_capability")
            return view, {**query, **plan, "local_action_attempts": attempts}
        if target is not None:
            query["target_percent"] = target
        if pack_index is not None:
            query["pack_index"] = pack_index
        return status_view(
            co.data[scope.sn],
            {group: co.fresh(scope.sn, group) for group in groups},
            {group: failure(scope.sn, group) for group in groups} if callable(failure) else None,
            metric=metric,
            pack_index=pack_index,
            target_percent=target,
            include_precise_range=scope.precise_range,
            include_main_battery=scope.main_battery,
        ), query
    if key == "get_statistics":
        start, end, monthly = _statistic_window(args, period_now or now)
        if args.get("metric") == DEPARTURE_METRIC:
            dates = {"start_date": start.isoformat(), "end_date": end.isoformat()}
            result, attempts = await _action(
                hass, scope, "get_recorded_trips", {**dates, "projection": "departure_profile"}
            )
            language = "zh-Hans" if hass.config.language.startswith("zh") else "en"
            view = departure_profile_view(result, start, end, language)
            if view is None:
                raise AssistantError("unsupported_capability")
            return view, {
                **dates,
                "period": args["period"],
                "resolved_period": f"{start}/{end}",
                "metric": DEPARTURE_METRIC,
                "language": language,
                "local_action_attempts": attempts,
            }
        daily = not monthly
        query = {
            "period": args["period"],
            "resolved_period": start.isoformat() if daily else start.strftime("%Y-%m"),
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        }
        selection = (
            {"period": start.isoformat()}
            if daily
            else {"start_month": start.strftime("%Y%m"), "end_month": end.strftime("%Y%m")}
        )
        response, attempts = await _action(
            hass,
            scope,
            "get_statistics",
            {**selection, "include_daily": daily, "refresh": False},
            retry_busy=True,
        )
        rows = response.get("days" if daily else "months", [])
        if not isinstance(rows, list):
            raise AssistantError("unsupported_capability")
        target_key, target = (
            ("date", start.isoformat()) if daily else ("month", start.strftime("%Y%m"))
        )
        row = next(
            (row for row in rows if isinstance(row, dict) and row.get(target_key) == target), {}
        )
        if not daily and period_dates(start.strftime("%Y-%m"), dt_util.utcnow())[1] != end:
            # The summary for this particular month now covers a longer window.
            raise AssistantError("retry_later")
        metric = args.get("metric")
        return statistics_view(row, daily=daily, now=now, metric=metric), {
            **query,
            **({"metric": metric} if metric is not None else {}),
            "local_action_attempts": attempts,
        }
    if key == "get_recorded_trips":
        review = args.get("projection") == "track_availability" or "preservation_days" in args
        if review and (args.get("date_basis", "end") != "end" or args.get("departures_only")):
            raise AssistantError("invalid_arguments")
        if "preservation_days" in args:
            if (
                "start_date" in args
                or "end_date" in args
                or "cursor" in args
                or args.get("projection") == "rides"
            ):
                raise AssistantError("invalid_arguments")
            today = (period_now or now).astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
            first = today - timedelta(days=PRESERVATION_AGE)
            last = first + timedelta(days=args["preservation_days"] - 1)
        elif "start_date" in args and "end_date" in args:
            first, last = (date.fromisoformat(args[key]) for key in ("start_date", "end_date"))
        else:
            raise AssistantError("invalid_arguments")
        if not 0 <= (last - first).days < 31:
            raise AssistantError("invalid_arguments")
        data: dict[str, Any] = {
            name: args[name]
            for name in (
                "limit",
                "cursor",
                "sort",
                "date_basis",
                "departures_only",
            )
            if name in args
        }
        data.update(start_date=first.isoformat(), end_date=last.isoformat())
        if review:
            data.update(projection="track_availability", date_basis="end")
        try:
            basis = recorded_date_basis(data.get("date_basis"), args.get("departures_only", False))
        except ValueError as err:
            raise AssistantError("invalid_arguments") from err
        if review and "cursor" not in data:
            # Keep the public tool and follow-up dates unchanged. Only the
            # local Action takes a whole-window view. An AI call cannot notify.
            response, attempts = await _action(
                hass,
                scope,
                "review_track_window",
                {k: data[k] for k in ("start_date", "end_date", "sort", "limit")},
            )
            if "track_summary" not in response:
                raise AssistantError("local_data_missing")
        else:
            response, attempts = await _action(hass, scope, "get_recorded_trips", data)
        row_key = "track_availability" if review else "rides"
        rides = response.get(row_key)
        if not isinstance(rides, list) or any(not isinstance(row, dict) for row in rides):
            raise AssistantError("unsupported_capability")
        if len(rides) > args["limit"]:
            raise AssistantError("response_too_large")
        if response.get("sort") != args["sort"] or response.get("date_basis") != basis:
            raise AssistantError("unsupported_capability")
        if response.get("next_cursor") is not None:
            cursor_value(response["next_cursor"])
        if review:
            native_range = mapping(response.get("range"))
            if (
                response.get("source_mode") != "ride_archive"
                or native_range.get("time_zone") != BUSINESS_TIMEZONE
                or any(native_range.get(key) != data[key] for key in ("start_date", "end_date"))
            ):
                raise AssistantError("local_data_missing")
        view = trips_view(response, rides, track_review=review)
        for ride in view.data[row_key]:
            if len(json.dumps(ride, ensure_ascii=False).encode()) > MAX_RIDE_BYTES:
                raise AssistantError("response_too_large")
        return view, {
            **data,
            **({"language": args.get("language", "en")} if review else {}),
            "local_action_attempts": attempts,
        }
    if key == "get_trip_detail":
        response, attempts = await _action(
            hass,
            scope,
            "get_trip_detail",
            {
                "ride_id": args["ride_id"],
                "query_month": args["query_month"],
                "local_only": True,
                "include_track": False,
                "refresh": False,
            },
            retry_busy=True,
        )
        ride = mapping(response.get("ride"))
        if (
            response.get("source_mode") != "ride_archive"
            or ride.get("ride_id") != args["ride_id"]
            or ride.get("query_month") != args["query_month"]
        ):
            raise AssistantError("local_data_missing")
        view = detail_view(response)
        if args.get("open_map"):
            view.data["map_url"] = None
            if view.data["detail_saved"] is True and (view.quality["valid_points"] or 0) > 0:
                device = dr.async_get(hass).async_get(scope.vehicle_ref)
                label = device.name_by_user or device.name if device else None
                row = {
                    "device_id": scope.vehicle_ref,
                    "vehicle_label": archive_vehicle_label(label, scope.sn, scope.entry.data),
                    "ride_id": view.data["ride_id"],
                    "query_month": view.data["query_month"],
                    "start_time": view.data["started_at"],
                    "end_time": view.data["ended_at"],
                    "detail_saved": True,
                    **{key: view.data[key] for key in RIDE_UNITS},
                }
                view.data["map_url"] = await async_ride_map_link(
                    hass, scope.context, (scope,), [row], expires=monotonic() + VIEW_LIFETIME
                )
        return view, {
            "ride_id": args["ride_id"],
            "query_month": args["query_month"],
            "local_action_attempts": attempts,
        }
    if key == "get_sync_health":
        response, attempts = await _action(
            hass, scope, "sync_history", {"operation": "sync_status"}, retry_busy=True
        )
        view = sync_view(response)
        budget = configured_budget(scope.entry.options)
        view.data["request_policy"] = {
            "configured_requests_per_hour": budget,
            "minimum_interval_s": request_interval(budget),
            "basis": "paced_account_requests",
        }
        return view, {
            "language": args.get("language")
            or ("zh-Hans" if hass.config.language.startswith("zh") else "en"),
            "local_action_attempts": attempts,
        }
    raise AssistantError("unsupported_capability")


async def _explain_statistics(
    hass: HomeAssistant, scope: AssistantScope, args: dict[str, Any], now: datetime
) -> tuple[AssistantView, dict[str, Any]]:
    start, end = period_dates(args["period"], now)
    monthly = args["period"] in {"this_month", "last_month"} or len(args["period"]) == 7
    period = start.strftime("%Y-%m") if monthly else start.isoformat()
    metric = args["metric"]
    may_read_sync = operation_allowed(current_access(scope.entry), scope.sn, "get_sync_health")
    steps: list[dict[str, Any]] = []
    help_data: dict[str, Any] = {}
    metric_verified = False
    diagnosis = {"observation": "unverified", "coverage": "unverified", "value_state": "unknown"}
    sync_check = "not_checked" if may_read_sync else "outside_grant"
    for key, arguments in (
        ("get_statistics", {"vehicle_ref": scope.vehicle_ref, "period": period, "metric": metric}),
        ("get_sync_health", {"vehicle_ref": scope.vehicle_ref, "language": args["language"]}),
        (
            "search_help",
            {
                "query": "unknown missing zero",
                "language": args["language"],
                "include_procedures": True,
            },
        ),
    ):
        if key == "get_sync_health" and not may_read_sync:
            continue
        await scope.async_validate(hass)
        result, error = await async_query(
            hass,
            key,
            arguments,
            scope.context,
            _period_now=now,
            _selected_vehicle=scope.vehicle_ref,
        )
        await scope.async_validate(hass)
        if error and result["error"]["code"] == "not_authorized":
            raise AssistantError("not_authorized")
        steps.append({"tool": f"ninebot__{key}", "error": error, "result": result})
        if key == "get_sync_health":
            sync_check = "unavailable" if error else "observed"
        if error:
            if "retry_after_seconds" in result["error"]:
                break
        elif key == "get_statistics":
            diagnosis = statistic_diagnosis(
                result["quality"], result["evidence"]["source_kind"], metric, result["data"][metric]
            )
            metric_verified = diagnosis["value_state"] in ("verified", "verified_zero")
            if metric_verified:
                sync_check = "not_needed"
                break
        elif key == "search_help":
            help_data = result["data"]
    if all(step["error"] for step in steps):
        failure = steps[0]["result"]["error"]
        if "retry_after_seconds" in failure:
            raise ReadLimitExceeded(failure["retry_after_seconds"])
        raise AssistantError(failure["code"])
    statistics = steps[0]
    metric_quality = (
        statistics["result"]["quality"]["metrics"][args["metric"]]
        if not statistics["error"]
        else {"status": "unknown", "reason": "statistics_query_failed"}
    )
    help_complete = any(
        match["source_id"] == "statistics_missing" for match in help_data.get("matches", [])
    ) and any(procedure["id"] == "SK05" for procedure in help_data.get("procedures", []))
    warnings = []
    if not metric_verified:
        warnings.append("observed_conditions_do_not_establish_root_cause")
        if not may_read_sync:
            warnings.append("sync_health_outside_grant")
    return AssistantView(
        data={"metric": metric, "steps": steps},
        quality={
            "partial": not metric_verified
            and (not may_read_sync or not help_complete or any(step["error"] for step in steps)),
            "metric": metric_quality,
        },
        evidence={
            "source_kind": "local_statistics_check",
            "workflow": "statistics-check-v2",
            "outcome": "metric_verified" if metric_verified else "coverage_review",
            "diagnosis": {**diagnosis, "sync_check": sync_check},
        },
        warnings=warnings,
    ), {
        "period": args["period"],
        "resolved_period": period,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "language": args["language"],
    }


async def _daily_coverage(
    hass: HomeAssistant, scope: AssistantScope, args: dict[str, Any], now: datetime
) -> tuple[AssistantView, dict[str, Any]]:
    day, _, monthly = _statistic_window(args, now)
    if monthly:
        raise AssistantError("invalid_arguments")
    statistics = scope.runtime.coordinator.statistics
    if not isinstance(statistics, ArchiveStatistics) or not statistics.archive_ready:
        raise AssistantError("local_data_missing")
    archive = statistics.archive

    def guard() -> bool:
        scope.assert_current(hass)
        return (
            scope.runtime.coordinator.statistics is statistics
            and statistics.archive_ready
            and statistics.archive is archive
        )

    try:
        result = await archive.async_daily_coverage(scope.sn, day, now, guard=guard)
    except ArchiveError as err:
        await scope.async_validate(hass)
        code = {
            ArchiveFailure.OWNER: "not_authorized",
            ArchiveFailure.BUDGET: "response_too_large",
        }.get(err.kind, "retry_later")
        raise AssistantError(code) from None
    if not guard():
        raise AssistantError("not_authorized")
    return AssistantView(
        data={"metric": "ride_coverage", **asdict(result)},
        evidence={
            "source_kind": "local_day_coverage",
            "scope": "ride_list",
            "language": args["language"],
        },
    ), {
        "period": args["period"],
        "resolved_period": day.isoformat(),
        "start_date": day.isoformat(),
        "end_date": day.isoformat(),
    }


async def _weekly_statistics(
    hass: HomeAssistant, scope: AssistantScope, args: dict[str, Any], now: datetime
) -> tuple[AssistantView, dict[str, Any]]:
    today = now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    period = args["period"]
    if period in ("this_week", "last_week"):
        anchor = today - timedelta(days=7 if period == "last_week" else 0)
    else:
        start, end, monthly = _statistic_window(args, now)
        if monthly or start != end:
            raise AssistantError("invalid_arguments")
        anchor = start
    monday, through = business_week(anchor, today)
    compare = args["metric"] == "weekly_energy_comparison"
    if monday.year < 2000 or (
        compare and (through >= today or (monday - timedelta(days=7)).year < 2000)
    ):
        raise AssistantError("invalid_arguments")
    result, attempts = await _action(
        hass,
        scope,
        "get_statistics",
        {
            "period": f"{monday.isoformat()}/{through.isoformat()}",
            "include_daily": not compare,
            "refresh": False,
            **({"compare_previous_week": True} if compare else {}),
        },
    )
    if compare:
        view = weekly_energy_view(result, monday, through, args["language"])
        if view is None:
            raise AssistantError("unsupported_capability")
    else:
        if not isinstance(rows := result.get("days"), list):
            raise AssistantError("unsupported_capability")
        view = weekly_activity_view(rows, monday, through, today, args["language"])
    return view, {
        "period": period,
        "start_date": monday.isoformat(),
        "end_date": through.isoformat(),
        "local_action_attempts": attempts,
    }


async def _validate_scopes(hass: HomeAssistant, scopes: list[AssistantScope]) -> None:
    for scope in scopes:
        await scope.async_validate(hass)
    for scope in scopes:
        scope.assert_current(hass)


async def _response(
    hass: HomeAssistant,
    scopes: list[AssistantScope],
    args: dict[str, Any],
    view: AssistantView,
    query: dict[str, Any],
    request_id: str,
    now: datetime,
    selection: RideView | None = None,
) -> tuple[dict[str, Any], bool]:
    if selection or (
        scopes and scopes[0].operation in ("compare_recorded_trips", *MULTI_VEHICLE_TOOLS)
    ):
        await async_check_ride_scopes(
            hass,
            scopes[0].context,
            (*scopes, *selection.scopes) if selection else tuple(scopes),
            track=False,
            precise_ranges=[scope.vehicle_ref for scope in scopes if scope.precise_range],
            main_batteries=[scope.vehicle_ref for scope in scopes if scope.main_battery],
        )
    else:
        await _validate_scopes(hass, scopes)
    if selection:
        query.update(route_mode=args["route_mode"], selected_rides=len(selection.rides))
        if "ride_position" in args:
            query["ride_position"] = args["ride_position"]
    response: dict[str, Any] = {
        "schema_version": 1,
        "request_id": request_id,
        **({"vehicle_ref": args["vehicle_ref"]} if "vehicle_ref" in args else {}),
        "query": {"as_of": now.isoformat(), "business_timezone": BUSINESS_TIMEZONE, **query},
        "data": view.data,
        "quality": view.quality,
        "evidence": {
            "adapter_contract": "ninebot-assistant-v1",
            "access_mode": "local_only",
            **view.evidence,
        },
        "warnings": view.warnings,
    }
    summary: str | None = None
    if selection:
        response["evidence"]["distance_basis"] = "account_archive"
    if selection and scopes[0].operation == STATUS_TOOL:
        summary = status_reading(response)
    elif query.get("metric") == "charge_progress":
        summary = charge_progress_summary(response)
    elif scopes and scopes[0].operation in MULTI_VEHICLE_TOOLS:
        summary = (
            range_summary(response)
            if scopes[0].operation == RANGE_TOOL
            else household_summary(response, brief=True)
        )
    if summary is not None:
        if not summary:
            raise AssistantError("unsupported_capability")
        response["evidence"]["summary"] = summary
    if scopes and "distance_km" in query and scopes[0].operation in (STATUS_TOOL, RANGE_TOOL):
        response["departure_ref"] = remember_departure(hass, scopes, args, query["language"])
    period = query.get("resolved_period")
    if args.get("metric") in STATISTIC_METRICS and isinstance(period, str):
        response["query_context"] = {
            "device_id": args["vehicle_ref"],
            **_receipt_dates(period, query.get("start_date", period), query["end_date"]),
            "metric": args["metric"],
        }
    return checked_result(response)


SERVICE_ERRORS = {
    "query_device": "not_authorized",
    "query_coordinates": "not_authorized",
    "history_cursor": "retry_later",
    "auth": "auth_required",
    "busy": "retry_later",
    "query_unavailable": "retry_later",
    "query_detail_not_recorded": "local_data_missing",
    "query_ride": "local_data_missing",
    "statistics_unavailable": "local_data_missing",
    "household_duplicate_vehicle": "invalid_arguments",
    "household_period": "invalid_arguments",
    "calendar_unavailable": "local_data_missing",
}


async def _range_query(
    hass: HomeAssistant, context: Context, args: dict[str, Any]
) -> tuple[list[AssistantScope], AssistantView, dict[str, Any], RideView | None]:
    """One authorized HA action. Only return the requested readings in selection order."""
    refs = args["vehicle_refs"]
    with_target = "target_percent" in args
    scopes = [
        replace(
            await async_authorize(hass, context, ref, operation=RANGE_TOOL),
            precise_range=True,
            main_battery=with_target,
        )
        for ref in refs
    ]
    await async_check_ride_scopes(
        hass,
        context,
        tuple(scopes),
        track=False,
        precise_ranges=refs,
        main_batteries=refs if with_target else (),
    )
    selection = await async_resolve_departure(hass, context, RANGE_TOOL, args, None)
    plan = {"distance_km": args["distance_km"], "reserve_km": args["reserve_km"]}
    if with_target:
        plan["target_percent"] = args["target_percent"]
    report = await hass.services.async_call(
        DOMAIN,
        RANGE_TOOL,
        {"device_id": refs, **plan},
        blocking=True,
        return_response=True,
        context=context,
    )
    if not isinstance(report, dict) or any(numeric(report.get(k)) != v for k, v in plan.items()):
        raise AssistantError("local_data_missing")
    rows = report.get("vehicles")
    if not isinstance(rows, list) or len(rows) != len(refs):
        raise AssistantError("local_data_missing")
    labels = vehicle_list_view(hass, scopes).data["vehicles"]
    readings = []
    fields: tuple[str, ...] = ("state", "precise_range_km", "margin_km", "received_at")
    if with_target:
        fields += ("battery_soc_percent", "remaining_to_target_pp", "meets_plan")
    for ref, row, vehicle in zip(refs, rows, labels, strict=True):
        if not isinstance(row, dict) or row.get("device_id") != ref:
            raise AssistantError("local_data_missing")
        readings.append(
            {
                "vehicle_ref": ref,
                "label": vehicle["label"],
                **{key: row[key] for key in fields if key in row},
            }
        )
    view = AssistantView(
        data={
            "vehicles": readings,
            "within_count": report.get("within_count"),
            "any_within_range": report.get("any_within_range"),
            **(
                {k: report[k] for k in ("matching_count", "any_meets_plan") if k in report}
                if with_target
                else {}
            ),
        },
        quality={"known_count": report.get("known_count")},
        evidence={"source_kind": report.get("source"), "source_field": report.get("source_field")},
    )
    return scopes, view, {**plan, "vehicle_refs": refs, "language": args["language"]}, selection


async def _household_query(
    hass: HomeAssistant,
    context: Context,
    args: dict[str, Any],
    now: datetime,
) -> tuple[list[AssistantScope], AssistantView, dict[str, Any]]:
    refs = args["vehicle_refs"]
    scopes = [await async_authorize(hass, context, ref, operation=HOUSEHOLD_TOOL) for ref in refs]
    await async_check_ride_scopes(hass, context, tuple(scopes), track=False)
    first, last = household_window(
        args["period"], now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
    )
    monthly = full_month(first, last)
    # Freeze this turn's dates before the native action takes its own observation time.
    response = await hass.services.async_call(
        DOMAIN,
        HOUSEHOLD_TOOL,
        {"device_id": refs, "period": first.strftime("%Y-%m") if monthly else f"{first}/{last}"},
        blocking=True,
        return_response=True,
        context=context,
    )
    if not isinstance(response, dict) or (
        response.get("start_date") != first.isoformat()
        or response.get("end_date") != last.isoformat()
    ):
        raise AssistantError("local_data_missing")
    vehicles = response.get("vehicles")
    if not isinstance(vehicles, list):
        raise AssistantError("local_data_missing")
    rows = [row for row in vehicles if isinstance(row, dict)]
    days = (last - first).days + 1
    units = {**UNITS, "energy_intensity_wh_per_km": "Wh/km"}
    if (
        response.get("source") != "local_vehicle_statistics"
        or response.get("time_zone") != BUSINESS_TIMEZONE
        or response.get("units") != units
        or response.get("ride_date_basis") != ("per_metric" if monthly else ENDED_RIDES)
        or type(response.get("period_closed")) is not bool
        or (monthly and not response["period_closed"])
        or type(response.get("days_per_vehicle")) is not int
        or response.get("days_per_vehicle") != days
        or len(rows) != len(vehicles)
        or [row.get("device_id") for row in rows] != refs
    ):
        raise AssistantError("local_data_missing")
    totals = mapping(response.get("totals"))
    known = mapping(response.get("known_vehicles"))
    paired = mapping(response.get("energy_intensity_coverage"))

    def quantity(value: object) -> int | float | None:
        if value is None:
            return None
        number = numeric(value)
        if number is None or number < 0:
            raise AssistantError("local_data_missing")
        return number

    def count(value: object, maximum: int) -> int:
        if type(value) is not int or not 0 <= value <= maximum:
            raise AssistantError("local_data_missing")
        return value

    # Treat query time separately from the last observation of each archive.
    def local_observation(value: object) -> str | None:
        if not isinstance(value, str):
            return None
        try:
            stamp = datetime.fromisoformat(value)
            return (
                stamp.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).isoformat() if stamp.tzinfo else None
            )
        except (OverflowError, ValueError):
            return None

    # Completed household totals need no duplicate table of individual values.
    # When a total is unknown, retain each vehicle’s contribution and coverage.
    known_vehicles = {key: count(known.get(key), len(refs)) for key in METRICS}
    incomplete = [key for key in METRICS if known_vehicles[key] != len(refs)]
    data: dict[str, Any] = {
        "totals": {key: quantity(totals.get(key)) for key in units},
        "known_vehicles": known_vehicles,
        "energy_intensity_coverage": {
            "vehicles_with_paired_days": count(paired.get("vehicles_with_paired_days"), len(refs)),
            "ride_distance_km": quantity(paired.get("ride_distance_km")),
            "ride_energy_wh": quantity(paired.get("ride_energy_wh")),
        },
        "vehicle_count": len(refs),
        "daily_chart_included": any(
            count(mapping(row.get("distance_days_by_basis")).get("server_daily_chart", 0), days)
            for row in rows
        ),
        "units": units,
        "vehicles": [
            {
                "vehicle_ref": row["device_id"],
                "last_observed_at": local_observation(row.get("last_observed_at")),
                **(
                    {
                        "partial_metrics": {
                            key: {
                                "known_days": count(mapping(row.get("known_days")).get(key), days),
                                "value": quantity(mapping(row.get("measurements")).get(key)),
                            }
                            for key in incomplete
                        }
                    }
                    if incomplete
                    else {}
                ),
            }
            for row in rows
        ],
    }
    if monthly:
        basis = mapping(response.get("metric_basis"))
        if set(basis) != set(units) or any(
            v not in (SERVER_MONTH, ENDED_RIDES) for v in basis.values()
        ):
            raise AssistantError("local_data_missing")
        data["metric_basis"] = basis
        data["known_subtotals"] = {
            k: quantity(mapping(response.get("known_subtotals")).get(k)) for k in METRICS
        }
        coverage = data["energy_intensity_coverage"]
        coverage["matched_vehicles"] = count(paired.get("matched_vehicles"), len(refs))
        matched = paired.get("matched_device_ids")
        if (
            not isinstance(matched, list)
            or len(matched) != coverage["matched_vehicles"]
            or matched != [ref for ref in refs if ref in matched]
        ):
            raise AssistantError("local_data_missing")
        coverage["matched_vehicle_refs"] = matched
        coverage["matched_ride_days"] = (
            count(paired.get("matched_ride_days"), days * len(refs))
            if basis[RATE] == ENDED_RIDES
            else None
        )
        coverage[RATE] = quantity(paired.get(RATE))
        for source, target in zip(rows, data["vehicles"], strict=True):
            readings = mapping(source.get("measurements_by_basis"))
            target["measurements_by_basis"] = {
                b: {k: quantity(mapping(readings.get(b)).get(k)) for k in METRICS}
                for b in (SERVER_MONTH, ENDED_RIDES)
            }
            target["end_date_known_days"] = {
                k: count(mapping(source.get("known_days")).get(k), days) for k in METRICS
            }
    return (
        scopes,
        AssistantView(
            data=data,
            quality={
                "period_closed": response["period_closed"],
                "days_per_vehicle": days,
            },
            evidence={
                "source_kind": "local_household_statistics",
                "ride_date_basis": response["ride_date_basis"],
            },
        ),
        {
            "start_date": first.isoformat(),
            "end_date": last.isoformat(),
            "language": args["language"],
        },
    )


async def _compare_selection(
    hass: HomeAssistant,
    context: Context,
    args: dict[str, Any],
    pinned: str | None,
    request_id: str,
    now: datetime,
) -> tuple[dict[str, Any], bool]:
    source_ref = args.get("selection_ref")
    exclude = args.get("exclude_position")
    timing = args.get("include_clock_overlap", False)
    if timing and "metric" in args:
        raise AssistantError("invalid_arguments")
    if source_ref is None:
        if args.keys() - {"include_clock_overlap", "language", "metric"} != {"rides"}:
            raise AssistantError("invalid_arguments")
        rides = args["rides"]
        targets = list(dict.fromkeys(row["vehicle_ref"] for row in rides))
        if pinned is not None and targets != [pinned]:
            raise AssistantError("not_authorized")
        scopes = [
            await async_authorize(hass, context, target, operation="compare_recorded_trips")
            for target in targets
        ]
        expires = None
    else:
        if "rides" in args:
            raise AssistantError("invalid_arguments")
        saved = await async_ride_selection(hass, context, source_ref)
        scopes = [replace(scope, context=context) for scope in saved.scopes]
        if pinned is not None and any(scope.vehicle_ref != pinned for scope in scopes):
            raise AssistantError("not_authorized")
        rides = list(saved.rides)
        if exclude is not None:
            if len(rides) == 1 or exclude > len(rides):
                raise AssistantError("invalid_arguments")
            del rides[exclude - 1]
        expires = saved.expires
    if timing and len(rides) < 2:
        raise AssistantError("invalid_arguments")
    roster = vehicle_list_view(hass, scopes).data["vehicles"]
    view = await async_compare_rides(
        hass,
        context,
        {scope.vehicle_ref: scope for scope in scopes},
        {row["vehicle_ref"]: row["label"] for row in roster},
        rides,
        selection_ref=source_ref if exclude is None else None,
        expires=expires,
        overlap_language=args.get("language", "en") if timing else None,
    )
    response = await _response(
        hass,
        scopes,
        args,
        view,
        {
            "selected_rides": len(rides),
            **({"include_clock_overlap": True} if timing else {}),
            **(
                {"metric": args["metric"], "language": args.get("language", "en")}
                if "metric" in args
                else {}
            ),
        },
        request_id,
        now,
    )
    # Expiry or eviction can race the last local read or permission check.
    if source_ref is not None and source_ref != view.data["selection_ref"]:
        current_ride_selection(hass, context, source_ref)
    current_ride_selection(hass, context, view.data["selection_ref"])
    return response


async def async_query(
    hass: HomeAssistant,
    key: str,
    arguments: dict[str, Any],
    context: Context | None,
    *,
    _period_now: datetime | None = None,
    _selected_vehicle: str | None = None,
) -> tuple[dict[str, Any], bool]:
    """Authenticate, validate, read, reauthorize and bound every native tool call."""
    request_id, now = uuid4().hex, dt_util.utcnow()
    try:
        async with asyncio.timeout(TOOL_TIMEOUT):
            user_id = await async_require_admin(hass, context)
            if (
                _selected_vehicle is not None
                and arguments.get("vehicle_ref", _selected_vehicle) != _selected_vehicle
            ):
                raise AssistantError("not_authorized")
            query: dict[str, Any]
            if key == "explain_statistics":
                with read_slot(hass, user_id):
                    args = TOOL_SPECS[key].parameters(arguments)
                    scope = await async_authorize(hass, context, args["vehicle_ref"], operation=key)
                    if args["metric"] in ("weekly_activity", "weekly_energy_comparison"):
                        view, query = await _weekly_statistics(
                            hass, scope, args, _period_now or now
                        )
                        return await _response(hass, [scope], args, view, query, request_id, now)
                    if args["metric"] in ("monthly_ride_records", "monthly_riding_days"):
                        first, last, monthly = _statistic_window(args, _period_now or now)
                        if not monthly:
                            raise AssistantError("invalid_arguments")
                        month = first.strftime("%Y%m")
                        wants_days = args["metric"] == "monthly_riding_days"
                        result, attempts = await _action(
                            hass,
                            scope,
                            "get_statistics",
                            {
                                "start_month": month,
                                "end_month": month,
                                "include_daily": wants_days,
                                "include_ride_records": not wants_days,
                                "refresh": False,
                            },
                        )
                        days = result.get("riding_days")
                        through = days.get("end_date") if isinstance(days, dict) else None
                        records = (
                            riding_days_view(days, first.isoformat()[:7], through, args["language"])
                            if wants_days
                            else monthly_records_view(
                                result.get("ride_records"), month, args["language"]
                            )
                        )
                        if records is None:
                            raise AssistantError("unsupported_capability")
                        if wants_days and through != last.isoformat():
                            raise AssistantError("period_changed")
                        query = {
                            "period": args["period"],
                            "resolved_period": first.isoformat()[:7],
                            **({"through_date": last.isoformat()} if wants_days else {}),
                            "local_action_attempts": attempts,
                        }
                        return await _response(hass, [scope], args, records, query, request_id, now)
                    if args["metric"] == "ride_coverage":
                        view, query = await _daily_coverage(hass, scope, args, _period_now or now)
                        return await _response(hass, [scope], args, view, query, request_id, now)
                # Child reads acquire their own slots; never nest active admissions.
                view, query = await _explain_statistics(hass, scope, args, _period_now or now)
                return await _response(hass, [scope], args, view, query, request_id, now)
            with read_slot(hass, user_id):
                if key not in TOOL_SPECS:
                    raise AssistantError("invalid_arguments")
                if key == "get_statistics" and "choice" in arguments:
                    if _selected_vehicle is not None or arguments.keys() != {"choice"}:
                        raise AssistantError("invalid_arguments")
                    arguments = _resume_numbered_read(hass, user_id, arguments["choice"])
                selection = None
                if key in (RANGE_TOOL, STATUS_TOOL) and "departure_ref" in arguments:
                    assert context is not None
                    arguments = resume_departure(hass, context, key, arguments)
                args = TOOL_SPECS[key].parameters(arguments)
                if (
                    key == STATUS_TOOL
                    and _selected_vehicle
                    and args["vehicle_ref"] != _selected_vehicle
                ):
                    raise AssistantError("not_authorized")
                selected_other = args.get("selected_other_vehicle")
                if selected_other is not None and (
                    "change" in args
                    or "other_vehicle" in args
                    or "metric" not in args
                    or args["period"] in (*RELATIVE_PERIODS, COMPLETED_FOUR_WEEKS)
                    or (len(args["period"]) == 7) != ("through_date" in args)
                ):
                    raise AssistantError("invalid_arguments")
                if key == "get_statistics" and "change" in args:
                    args = changed_statistic(args)
                if key in {"get_vehicles", "search_help"}:
                    if _selected_vehicle is not None:
                        scopes = [
                            await async_authorize(hass, context, _selected_vehicle, operation=key)
                        ]
                    else:
                        scopes = await async_vehicle_scopes(
                            hass,
                            context,
                            operation=key,
                            limit=1 if key == "search_help" else MAX_VEHICLES + 1,
                        )
                    query = {}
                    if key == "get_vehicles":
                        view = vehicle_list_view(hass, scopes)
                    else:
                        integration = await async_get_integration(hass, DOMAIN)
                        try:
                            help_data = await hass.async_add_executor_job(
                                partial(
                                    search_help,
                                    args["query"],
                                    args["language"],
                                    str(integration.version),
                                    include_procedures=args["include_procedures"],
                                )
                            )
                        except KnowledgeUnavailable as err:
                            raise AssistantError("unsupported_capability") from err
                        view = AssistantView(
                            data=help_data,
                            evidence={"source_kind": "bundled_public_help"},
                            warnings=["documentation_is_not_vehicle_evidence"],
                        )
                elif key in MULTI_VEHICLE_TOOLS:
                    if _selected_vehicle is not None:
                        raise AssistantError("not_authorized")
                    assert context is not None
                    if key == RANGE_TOOL:
                        args.setdefault("reserve_km", 0)
                        args.setdefault("language", "en")
                        scopes, view, query, selection = await _range_query(hass, context, args)
                    else:
                        scopes, view, query = await _household_query(
                            hass, context, args, _period_now or now
                        )
                elif key == "compare_recorded_trips":
                    assert context is not None
                    return await _compare_selection(
                        hass, context, args, _selected_vehicle, request_id, now
                    )
                else:
                    scope = await async_authorize(hass, context, args["vehicle_ref"], operation=key)
                    if key == "get_vehicle_status":
                        scope = await _status_scope(hass, scope, args)
                        selection = await async_resolve_departure(
                            hass, scope.context, key, args, _selected_vehicle
                        )
                    scopes = [scope]
                    if key == "get_statistics" and (selected_other or args.get("other_vehicle")):
                        if _selected_vehicle is not None:
                            raise AssistantError("not_authorized")
                        if selected_other == scope.vehicle_ref:
                            raise AssistantError("invalid_arguments")
                        if selected_other is None:
                            choices = await async_other_vehicle_choices(
                                hass, context, scope.vehicle_ref
                            )
                            await _validate_scopes(hass, [scope, *choices])
                            if not choices:
                                raise AssistantError("no_other_vehicle")
                            if len(choices) > 1:
                                pending, _ = tool_failure(request_id, "vehicle_selection_required")
                                pending["next_step"] = other_vehicle_step(
                                    hass, choices, scope.vehicle_ref, args, _period_now or now
                                )
                                _numbered_read(
                                    hass,
                                    user_id,
                                    request_id,
                                    pending["next_step"],
                                    [scope, *choices],
                                )
                                checked_result(pending)
                                return pending, True
                            scopes.append(choices[0])
                            selected_other = choices[0].vehicle_ref
                        scope = await async_authorize(hass, context, selected_other, operation=key)
                        scopes.append(scope)
                        # The anchor may have lost its grant while the target was being resolved.
                        for captured in scopes:
                            captured.assert_current(hass)
                        args = {**args, "vehicle_ref": scope.vehicle_ref}
                    view, query = await _vehicle_query(hass, scope, key, args, now, _period_now)
                return await _response(hass, scopes, args, view, query, request_id, now, selection)
    except TOOL_ERRORS as err:
        return tool_failure(request_id, err, service_errors=SERVICE_ERRORS)
