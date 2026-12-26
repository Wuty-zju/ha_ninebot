"""Optional native model task with bounded, authorized local evidence responses."""

import asyncio
import copy
import inspect
import json
import re
from collections.abc import Callable
from dataclasses import replace
from typing import Any, NoReturn
from uuid import uuid4

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import llm
from homeassistant.helpers.importlib import async_import_module
from homeassistant.util import dt as dt_util

from .assistant import current_access
from .assistant_catalog import (
    BOUND_RIDES,
    DEPARTURE_METRIC,
    HOUSEHOLD_VEHICLES,
    MULTI_VEHICLE_TOOLS,
    QUERY_SPECS,
    RANGE_TOOL,
    RIDE_COMPARISON_HELP,
    RIDE_COMPARISON_OPTIONS,
    ToolSpec,
    business_month,
    changed_statistic,
    date_span,
    receipt_arguments,
    ride_selections,
    statistic_change,
    vehicle_reference,
)
from .assistant_departure import current_departure
from .assistant_evidence import CONTRACT, MAX_RECEIPTS, render_evidence_answer
from .assistant_policy import (
    AssistantError,
    AssistantScope,
    async_authorize,
    async_require_admin,
)
from .assistant_queries import (
    MAX_VEHICLES,
    async_other_vehicle_choices,
    async_query,
    async_vehicle_scopes,
    async_visible_keys,
    other_vehicle_step,
    period_dates,
    vehicle_selection_step,
)
from .assistant_ride_question import RIDE_QUESTION_HINT, departure_changes, ride_question_arguments
from .assistant_views import METRIC_UNITS
from .compat import validation as vol
from .const import BUSINESS_TIMEZONE, DOMAIN
from .recorded_actions import business_date
from .ride_comparison import async_check_ride_scopes, current_ride_selection

ACTION = "ask"
COMPARE_RIDES = "compare_recorded_trips"
COMPARE_TOOL = f"ninebot__{COMPARE_RIDES}"
MULTI_TOOL_NAMES = {f"ninebot__{key}": key for key in MULTI_VEHICLE_TOOLS}
MAX_TOOL_CALLS = MAX_RECEIPTS
MAX_SECONDS = 180
MAX_RESPONSE_BYTES = 32 * 1024
SELECTION_REF = re.compile(r"[0-9a-f]{32}\Z")


def question(value: object) -> str:
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 1000
        or any(not char.isprintable() and char != "\n" for char in value)
    ):
        raise vol.Invalid("Use a question of at most 1000 characters")
    return value.strip()


# These words are meaningful only as a whole reply to an outstanding numbered menu.
_ORDINALS_EN = (
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth"
).split()
_ORDINALS_ZH = (
    "一 二 三 四 五 六 七 八 九 十 十一 十二 十三 十四 十五 十六 十七 十八 十九 二十"
).split()


def reply_position(text: str) -> int | None:
    """Recognize one explicit ordinal without interpreting additional instructions."""
    reply = text.strip().casefold().rstrip(".。!！")
    match = re.fullmatch(
        r"(?:选(?:择)?\s*)?第?\s*([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*(?:辆|台|个)?", reply
    )
    if match:
        number = match[1]
        if number.isascii():
            return int(number)
        return _ORDINALS_ZH.index(number) + 1 if number in _ORDINALS_ZH else None
    match = re.fullmatch(r"(?:the )?([a-z]+)(?: one| vehicle)?", reply)
    return _ORDINALS_EN.index(match[1]) + 1 if match and match[1] in _ORDINALS_EN else None


def monthly_context(value: dict[str, Any]) -> dict[str, Any]:
    if value["through_date"][:7] != value["month"]:
        raise vol.Invalid("The end date must belong to the selected month")
    return value


def departure_context(value: dict[str, Any]) -> dict[str, Any]:
    date_span(f"{value['start_date']}/{value['end_date']}")
    return value


QUERY_SELECTION = {
    vol.Required("device_id"): vehicle_reference,
    vol.Required("metric"): vol.In(tuple(METRIC_UNITS)),
    vol.Optional("selection"): vol.In(("other_vehicle",)),
    vol.Optional("choice_ids"): vol.All(
        [vehicle_reference], vol.Length(min=2, max=MAX_VEHICLES), vol.Unique()
    ),
}
QUERY_CONTEXT = vol.Any(
    vol.Schema({**QUERY_SELECTION, vol.Required("date"): business_date}),
    vol.All(
        vol.Schema(
            {
                **QUERY_SELECTION,
                vol.Required("metric"): vol.In((DEPARTURE_METRIC,)),
                vol.Required("start_date"): business_date,
                vol.Required("end_date"): business_date,
            }
        ),
        departure_context,
    ),
    vol.All(
        vol.Schema(
            {
                **QUERY_SELECTION,
                vol.Required("month"): business_month,
                vol.Required("through_date"): business_date,
            }
        ),
        monthly_context,
    ),
)


def _validate_ask_input(value: dict[str, Any]) -> dict[str, Any]:
    refs = value.keys() & {"selection_ref", "departure_ref", "query_context"}
    if len(refs) > 1:
        raise vol.Invalid("Use one previous receipt at a time")
    if (
        not refs.intersection({"selection_ref", "departure_ref"})
        and "ai_task_entity_id" not in value
    ):
        raise vol.Invalid("Choose an AI task or a previous ride or departure reference")
    return value


SCHEMA = vol.Schema(
    vol.All(
        {
            vol.Required("question"): question,
            vol.Optional("ai_task_entity_id"): vol.Match(r"^ai_task\.[a-z0-9_]+$"),
            vol.Optional("device_id"): vol.All(str, vol.Length(min=1, max=128)),
            vol.Optional("query_context"): QUERY_CONTEXT,
            vol.Optional("selection_ref"): vol.Match(SELECTION_REF),
            vol.Optional("departure_ref"): vol.Match(SELECTION_REF),
        },
        _validate_ask_input,
    )
)


class TurnStopped(Exception):
    """A fixed local stop; no provider or user text is exposed."""


class EvidenceTurn:
    def __init__(self, hass: HomeAssistant, call: ServiceCall) -> None:
        self.hass, self.call = hass, call
        self.started_at = dt_util.utcnow()
        self.business_date = period_dates("today", self.started_at)[0].isoformat()
        self.scopes: dict[str, AssistantScope] = {}
        self.archive_scopes: dict[tuple[str, str], AssistantScope] = {}
        self.precise_ranges: set[str] = set()
        self.departures: set[str] = set()
        self.main_batteries: set[str] = set()
        self.charge_vehicle: str | None = None
        self.previous: dict[str, Any] | None = call.data.get("query_context")
        self.selected: str | None = call.data.get("device_id") or (
            self.previous["device_id"] if self.previous else None
        )
        self.next_step: dict[str, Any] | None = None
        self.selected_reads: list[str] = []
        self.results: list[dict[str, Any]] = []
        self.calls = 0
        self.stop: str | None = None
        self.denied = False

    def deny(self) -> NoReturn:
        self.denied = True
        raise AssistantError("not_authorized")

    async def async_validate(self) -> None:
        if self.denied:
            self.deny()
        try:
            await async_require_admin(self.hass, self.call.context)
            for scope in tuple(self.scopes.values()):
                await scope.async_validate(self.hass)
            if (
                self.archive_scopes
                or self.precise_ranges
                or self.main_batteries
                or self.charge_vehicle
            ):
                await async_check_ride_scopes(
                    self.hass,
                    self.call.context,
                    tuple(self.archive_scopes.values()),
                    track=False,
                    precise_ranges=self.precise_ranges,
                    main_batteries=self.main_batteries,
                    charge_vehicle=self.charge_vehicle,
                )
            # A later permission await may revoke an already checked vehicle.
            for scope in self.scopes.values():
                scope.assert_current(self.hass)
            for token in self.departures:
                current_departure(self.hass, self.call.context, token)
        except (AssistantError, Unauthorized):
            self.denied = True
            raise

    async def async_prepare(self) -> None:
        if self.selected is not None:
            scope = await async_authorize(
                self.hass,
                self.call.context,
                self.selected,
                operation="get_statistics" if self.previous else "get_vehicles",
            )
            scopes = [scope]
        else:
            await async_require_admin(self.hass, self.call.context)
            scopes = await async_vehicle_scopes(
                self.hass, self.call.context, limit=MAX_VEHICLES + 1, operation="get_vehicles"
            )
        self.scopes = {scope.vehicle_ref: scope for scope in scopes}
        if len(scopes) == 1:
            scope = scopes[0]
            self.selected = scope.vehicle_ref
            scope.assert_current(self.hass)
            self.selected_reads = sorted(current_access(scope.entry).vehicles[scope.sn].reads)

    async def async_complete_choice(self, pending: dict[str, Any]) -> dict[str, Any]:
        """The user resolved the last unknown. Read once using this call's HA identity."""
        chosen = self.call.data.get("device_id")
        ordered = pending.get("choice_ids", [])
        position = reply_position(self.call.data["question"])
        if ordered and position is not None:
            if not 1 <= position <= len(ordered) or (chosen and chosen != ordered[position - 1]):
                return failed("invalid_arguments")
            chosen = ordered[position - 1]
        if not chosen or (ordered and chosen not in ordered):
            return failed("invalid_arguments")
        arguments = {
            "vehicle_ref": pending["device_id"],
            "selected_other_vehicle": chosen,
            **receipt_arguments(pending),
        }
        payload, error = await async_query(
            self.hass, "get_statistics", arguments, self.call.context, _period_now=self.started_at
        )
        if error and payload["error"]["code"] == "not_authorized":
            return failed("not_authorized")
        self.results.append(
            {
                "tool": "ninebot__get_statistics",
                "arguments": arguments,
                "result": payload,
                "error": error,
            }
        )
        return self.response()

    async def async_compare_selection(self, selection_ref: str) -> dict[str, Any]:
        """Read the previous ride selection with the current caller and device pin."""
        try:
            arguments = ride_question_arguments(selection_ref, self.call.data["question"])
        except vol.Invalid:
            await async_require_admin(self.hass, self.call.context)
            response = failed("invalid_arguments")
            response["answer"] = {
                "contract": CONTRACT,
                "text": RIDE_QUESTION_HINT,
                "request_ids": [],
            }
            return response
        payload, error = await async_query(
            self.hass, COMPARE_RIDES, arguments, self.call.context, _selected_vehicle=self.selected
        )
        if error:
            return failed(payload["error"]["code"])
        self.results.append(
            {"tool": COMPARE_TOOL, "arguments": arguments, "result": payload, "error": False}
        )
        return self.response()

    async def async_departure(self, token: str) -> dict[str, Any]:
        """A deterministic follow-up, with no model task or cached response."""
        await async_require_admin(self.hass, self.call.context)
        plan = current_departure(self.hass, self.call.context, token)
        try:
            changes = departure_changes(self.call.data["question"])
        except vol.Invalid:
            return failed("invalid_arguments")
        args = {"departure_ref": token, **changes}
        payload, error = await async_query(
            self.hass, plan.tool, args, self.call.context, _selected_vehicle=self.selected
        )
        if error:
            return failed(payload["error"]["code"])
        self.results.append(
            {"tool": f"ninebot__{plan.tool}", "arguments": args, "result": payload, "error": False}
        )
        return self.response()

    async def async_call(
        self,
        tool: Any,
        tool_input: llm.ToolInput,
        context: llm.LLMContext,
        *,
        bound_vehicle: str | None = None,
    ) -> Any:
        if context.context is not self.call.context:
            self.deny()
        await self.async_validate()
        if self.calls >= (1 if self.previous else MAX_TOOL_CALLS):
            self.stop = self.stop or "tool_budget"
            raise TurnStopped
        self.calls += 1  # Reserve before awaiting a possibly parallel native tool call.
        expected = self.selected
        if bound_vehicle is not None and self.previous is not None:
            bound_vehicle, tool_input = await self._async_followup(bound_vehicle, tool_input)
            expected = bound_vehicle
        if bound_vehicle is not None:
            if "vehicle_ref" in tool_input.tool_args:
                self.deny()
            tool_input = replace(
                tool_input, tool_args={**tool_input.tool_args, "vehicle_ref": bound_vehicle}
            )
        if "vehicle_ref" in tool_input.tool_args:
            if self.selected is None:
                self.stop = "vehicle_selection_required"
                raise TurnStopped
            if tool_input.tool_args["vehicle_ref"] != expected:
                self.deny()
        selection: tuple[str, list[str]] | None = None
        if tool_input.tool_name == COMPARE_TOOL:
            if self.selected is not None:
                items = BOUND_RIDES(tool_input.tool_args.get("rides"))
                tool_input = replace(
                    tool_input,
                    tool_args={
                        **tool_input.tool_args,
                        "rides": [{**item, "vehicle_ref": self.selected} for item in items],
                    },
                )
            rides = ride_selections(tool_input.tool_args.get("rides"))
            selection = COMPARE_RIDES, list(dict.fromkeys(row["vehicle_ref"] for row in rides))
        elif tool_input.tool_name in MULTI_TOOL_NAMES:
            if self.selected is not None:
                self.deny()
            selection = (
                MULTI_TOOL_NAMES[tool_input.tool_name],
                HOUSEHOLD_VEHICLES(tool_input.tool_args.get("vehicle_refs")),
            )
        if selection is not None:
            operation, targets = selection
            for target in targets:
                if target not in self.scopes:
                    self.deny()
                scope = replace(self.scopes[target], operation=operation)
                scope.assert_current(self.hass)
                if operation == RANGE_TOOL:
                    self.precise_ranges.add(target)
                    if "target_percent" in tool_input.tool_args:
                        self.main_batteries.add(target)
                    self.scopes[target] = replace(
                        scope, precise_range=True, main_battery=target in self.main_batteries
                    )
                else:
                    self.archive_scopes[(operation, target)] = scope
        result = await tool.async_call(self.hass, tool_input, context)
        if not result.error and (token := result.data.get("departure_ref")):
            plan = current_departure(self.hass, self.call.context, token)
            self.departures.add(token)
            for planned in plan.targets:
                self.precise_ranges.add(planned.vehicle_ref)
                if planned.main_battery:
                    self.main_batteries.add(planned.vehicle_ref)
            if ref := plan.inputs.get("selection_ref"):
                original = current_ride_selection(self.hass, self.call.context, ref)
                for captured in original.scopes:
                    self.archive_scopes[(COMPARE_RIDES, captured.vehicle_ref)] = captured
        if tool_input.tool_name == "ninebot__get_vehicle_status" and not result.error:
            status_target = tool_input.tool_args.get("vehicle_ref")
            if not isinstance(status_target, str) or status_target not in self.scopes:
                self.deny()
            if "precise_range_km" in result.data.get("data", {}):
                self.precise_ranges.add(status_target)
            if "battery_soc_percent" in result.data.get("data", {}):
                self.main_batteries.add(status_target)
            if tool_input.tool_args.get("metric") == "charge_progress":
                self.charge_vehicle = status_target
                self.scopes[status_target] = replace(
                    self.scopes[status_target], operation="get_vehicle_status"
                )
        await self.async_validate()
        payload = copy.deepcopy(result.data)
        if tool_input.tool_name == "ninebot__get_vehicles" and not result.error:
            rows = payload["data"]["vehicles"]
            allowed = {self.selected} if self.selected is not None else self.scopes.keys()
            payload["data"]["vehicles"] = [row for row in rows if row["vehicle_ref"] in allowed]
        if result.error and payload.get("error", {}).get("code") == "not_authorized":
            self.deny()
        self.results.append(
            {
                "tool": tool_input.tool_name,
                "arguments": dict(tool_input.tool_args),
                "error": result.error,
                "result": payload,
            }
        )
        # Only the bounded safe result, never the original Action/raw payload, reaches the model.
        from .assistant_api import native_result

        return native_result(copy.deepcopy(payload), error=result.error)

    async def _async_followup(
        self, anchor: str, tool_input: llm.ToolInput
    ) -> tuple[str, llm.ToolInput]:
        """Resolve a statistic from the current grants and the preceding selection."""
        assert self.previous is not None
        supplied = tool_input.tool_args
        if tool_input.tool_name != "ninebot__get_statistics" or supplied.keys() - {"change"}:
            self.deny()
        previous = self.previous
        args = receipt_arguments(previous)
        if "change" in supplied:
            try:
                args = changed_statistic({**args, "change": supplied["change"]})
            except vol.Invalid as err:
                self.stop = "invalid_arguments"
                raise TurnStopped from err
        if args.pop("other_vehicle", False):
            if self.call.data.get("device_id"):
                self.deny()
            choices = await async_other_vehicle_choices(self.hass, self.call.context, anchor)
            self.scopes.update((scope.vehicle_ref, scope) for scope in choices)
            await self.async_validate()
            if len(choices) != 1:
                self.stop = "vehicle_selection_required" if choices else "no_other_vehicle"
                try:
                    self.next_step = (
                        other_vehicle_step(self.hass, choices, anchor, args, self.started_at)
                        if choices
                        else {"type": "no_other_vehicle"}
                    )
                except AssistantError as err:
                    if err.code not in {"period_changed", "invalid_arguments"}:
                        raise
                    self.stop = err.code
                raise TurnStopped
            anchor = choices[0].vehicle_ref
            scope = await async_authorize(
                self.hass, self.call.context, anchor, operation="get_statistics"
            )
            choices[0].assert_current(self.hass)
            self.scopes[anchor] = scope
        return anchor, replace(tool_input, tool_args=args)

    def response(self) -> dict[str, Any]:
        if self.denied:
            return failed("not_authorized")
        has_evidence = any(
            not row["error"] and row["tool"] != "ninebot__get_vehicles" for row in self.results
        )
        if (
            self.stop is not None
            and self.stop in {"model_task_failed", "invalid_arguments", "period_changed"}
            and not has_evidence
        ):
            return failed(self.stop)
        response = {
            "schema_version": 1,
            "answer_mode": "verified_tool_results",
            "outcome": "partial"
            if self.stop and has_evidence
            else "evidence"
            if has_evidence
            else "needs_input",
            "results": self.results,
            "stop_reason": self.stop,
        }
        if not has_evidence and any(row["error"] for row in self.results):
            response["outcome"] = "failed"
        if self.next_step is not None:
            response["next_step"] = self.next_step
        elif (
            self.selected is None
            and len(self.scopes) > 1
            and (self.stop == "vehicle_selection_required" or response["outcome"] == "needs_input")
        ):
            response["next_step"] = vehicle_selection_step(self.hass, list(self.scopes.values()))
        elif response["outcome"] == "needs_input" and self.selected_reads:
            response["selection"] = {
                "device_id": self.selected,
                "allowed_reads": self.selected_reads,
                "business_date": self.business_date,
                "business_timezone": BUSINESS_TIMEZONE,
            }
        contexts = [
            row["result"].get("query_context")
            for row in self.results
            if row["tool"] in {"ninebot__get_statistics", "ninebot__explain_statistics"}
        ]
        if contexts and contexts[0] and all(item == contexts[0] for item in contexts):
            response["query_context"] = contexts[0]
        ride_refs = {
            reference
            for row in self.results
            if row["tool"] == COMPARE_TOOL
            and not row["error"]
            and isinstance(reference := row["result"].get("data", {}).get("selection_ref"), str)
            and SELECTION_REF.fullmatch(reference)
        }
        if len(ride_refs) == 1:
            response["selection_ref"] = ride_refs.pop()
        departures = [
            row["result"]["departure_ref"]
            for row in self.results
            if not row["error"] and "departure_ref" in row["result"]
        ]
        if len(departures) == 1:
            response["departure_ref"] = departures[0]
        if (
            len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode())
            > MAX_RESPONSE_BYTES
        ):
            return failed("response_too_large")
        if (answer := render_evidence_answer(self.results)) is not None:
            response["answer"] = answer
        elif self.next_step and "query_context" in self.next_step:
            response["answer"] = {
                "contract": CONTRACT,
                "text": "\n".join(
                    f"{row['position']}. {row['label']} ({row['device_id']})"
                    for row in self.next_step["choices"]
                ),
                "request_ids": [],
            }
        if "answer" in response and (
            len(json.dumps(response, ensure_ascii=False, allow_nan=False).encode())
            > MAX_RESPONSE_BYTES
        ):
            del response["answer"]  # Prefer complete tool results over a truncated display.
        return response


def failed(code: str) -> dict[str, Any]:
    denied = code == "not_authorized"
    result: dict[str, Any] = {
        "schema_version": 1,
        "answer_mode": "verified_tool_results",
        "outcome": "denied" if denied else "failed",
        "error": {"code": code},
        "results": [],
    }
    if denied:
        result["answer"] = render_evidence_answer([], denied=True)
    return result


def turn_api(turn: EvidenceTurn) -> llm.API:
    """A fresh native collection per task; no registry entry or model provider."""
    from .assistant_api import PROMPT, NinebotTool, tool_serializer

    class EvidenceTool(NinebotTool):
        def __init__(self, spec: ToolSpec) -> None:
            super().__init__(
                spec,
                selected_vehicle=None
                if turn.previous and not turn.call.data.get("device_id")
                else turn.selected,
                period_now=turn.started_at,
            )
            parameters = {
                key: value
                for key, value in spec.parameters.schema.items()
                if getattr(key, "schema", key) != "vehicle_ref"
            }
            self.bound_vehicle = (
                turn.selected if len(parameters) != len(spec.parameters.schema) else None
            )
            if spec.key == COMPARE_RIDES:
                validate_rides = BOUND_RIDES if turn.selected is not None else ride_selections
                self.parameters = vol.Schema(
                    {vol.Required("rides"): validate_rides, **RIDE_COMPARISON_OPTIONS}
                )
                vehicle_instruction = (
                    "Use rides of the selected vehicle. "
                    if turn.selected is not None
                    else "Include each ride's exact vehicle_ref. "
                )
                self.description = (
                    "Compare two to five recorded rides in order. "
                    + vehicle_instruction
                    + "Use each ride_id and query_month exactly as listed. "
                    + RIDE_COMPARISON_HELP
                )
            if spec.key == RANGE_TOOL:
                # Within an AI Task the caller must explicitly select each target.
                self.parameters = spec.parameters
            if self.bound_vehicle is not None:
                parameters = {
                    key: value
                    for key, value in parameters.items()
                    if getattr(key, "schema", key)
                    not in {"other_vehicle", "selected_other_vehicle", "change", "through_date"}
                }
                self.parameters = vol.Schema(parameters)
                self.description = "Uses this Action's selected vehicle. " + spec.description
                if turn.previous and spec.key == "get_statistics":
                    allow_other = not turn.call.data.get("device_id")
                    self.parameters = vol.Schema(
                        {vol.Optional("change"): statistic_change(allow_other=allow_other)}
                    )
                    example = (
                        '{"vehicle":"other","period":"last_month","metric":"energy_wh"}'
                        if allow_other
                        else '{"vehicle":"previous","period":"last_month","metric":"energy_wh"}'
                    )
                    self.description = (
                        "Change only what the question asks. For a single change, pass a "
                        "string: last_month, yesterday, energy_wh or other_vehicle if offered. "
                        "For multiple changes pass one object, for example "
                        f"{example}. "
                        "For an object, choose the previous or other vehicle explicitly. "
                        "Omit unchanged period and metric. Omit change to reread."
                    )

        async def async_call(
            self, hass: HomeAssistant, tool_input: llm.ToolInput, llm_context: llm.LLMContext
        ) -> Any:
            return await turn.async_call(
                super(), tool_input, llm_context, bound_vehicle=self.bound_vehicle
            )

    class EvidenceAPI(llm.API):
        requires_admin = True

        async def async_get_api_instance(self, llm_context: llm.LLMContext) -> llm.APIInstance:
            if llm_context.context is not turn.call.context:
                raise AssistantError("not_authorized")
            visible = await async_visible_keys(
                turn.hass, turn.call.context, vehicle_ref=turn.selected, queries_only=True
            )
            await turn.async_validate()
            if turn.previous:
                visible = visible.intersection({"get_statistics"})
            elif turn.selected is None:
                visible = visible.intersection(
                    {"get_vehicles", "search_help", "compare_recorded_trips", *MULTI_VEHICLE_TOOLS}
                )
            tools: list[llm.Tool] = [
                EvidenceTool(spec) for spec in QUERY_SPECS if spec.key in visible
            ]
            if not tools:
                turn.deny()
            if turn.previous:
                scope_prompt = (
                    "Read a fresh statistic for this follow-up. The previous vehicle is the "
                    "reference point. For multiple changes, select vehicle=other when the user "
                    "asks about another vehicle, or vehicle=previous for the same vehicle. "
                    "Combine the vehicle, requested month or day, and requested measure in ONE "
                    "change object. Omit unchanged fields. Energy use is energy_wh. "
                    "For a single change its short string also works. Use only the new receipt."
                )
            elif turn.selected is not None:
                scope_prompt = (
                    PROMPT + " This Action has already selected a vehicle. Its vehicle tools are "
                    "bound to that selection; call them directly without vehicle_ref. If the "
                    "question requires another vehicle, ask the user to select it in the Action."
                )
            else:
                scope_prompt = (
                    PROMPT + " Multiple vehicles are available. For a vehicle question, list the "
                    "choices and ask the user to select the HA device. For a comparison with exact "
                    "ride and vehicle references, use compare_recorded_trips. For explicitly "
                    "selected vehicles and a shared day, week or closed month, use "
                    "get_household_statistics. For a planned trip with selected vehicles, "
                    "use compare_trip_range. "
                    "For general help, search the guide directly."
                )
            if COMPARE_RIDES in visible:
                scope_prompt += (
                    " For this Action use explicit rides with compare_recorded_trips. "
                    "To follow up on the existing selection, the caller can supply selection_ref "
                    "in a separate Action call."
                )
            return llm.APIInstance(
                api=self,
                api_prompt=scope_prompt
                + f" Use the Action's starting business date, {turn.business_date} "
                f"({BUSINESS_TIMEZONE}), for relative periods. When the scope excludes a "
                "requested read, report that limit without supplying a date or count.",
                llm_context=llm_context,
                tools=tools,
                custom_serializer=tool_serializer,
            )

    api = EvidenceAPI(hass=turn.hass, id=f"ninebot_turn_{uuid4().hex}", name="Ninebot query")
    api.requires_admin = True
    return api


def async_register(hass: HomeAssistant) -> Callable[[], None]:
    """Share the optional native API lifecycle; cancel work on final withdrawal."""
    active: set[asyncio.Task[Any]] = set()

    async def handle(call: ServiceCall) -> dict[str, Any]:
        turn = EvidenceTurn(hass, call)
        task = asyncio.current_task()
        if active or task is None:
            return failed("retry_later")
        active.add(task)
        try:
            async with asyncio.timeout(MAX_SECONDS):
                if departure_ref := call.data.get("departure_ref"):
                    return await turn.async_departure(departure_ref)
                if selection_ref := call.data.get("selection_ref"):
                    return await turn.async_compare_selection(selection_ref)
                if turn.previous and turn.previous.get("selection") == "other_vehicle":
                    return await turn.async_complete_choice(turn.previous)
                await turn.async_prepare()
                native = await async_import_module(hass, "homeassistant.components.ai_task")
                generate = getattr(native, "async_generate_data", None)
                if (
                    not callable(generate)
                    or "llm_api" not in inspect.signature(generate).parameters
                ):
                    return failed("unsupported_capability")
                selection: dict[str, Any] = {
                    "vehicle_selected": turn.selected is not None
                    and (not turn.previous or bool(call.data.get("device_id"))),
                    "business_timezone": BUSINESS_TIMEZONE,
                    "business_date": turn.business_date,
                }
                if turn.selected_reads:
                    selection["allowed_reads"] = turn.selected_reads
                if turn.previous:
                    selection["previous_vehicle"] = (
                        "explicitly_selected" if call.data.get("device_id") else "from_last_receipt"
                    )
                    if "date" in turn.previous:
                        selection["previous_date"] = turn.previous["date"]
                    elif "start_date" in turn.previous:
                        selection["previous_start_date"] = turn.previous["start_date"]
                        selection["previous_end_date"] = turn.previous["end_date"]
                    else:
                        selection["previous_month"] = turn.previous["month"]
                        selection["previous_through_date"] = turn.previous["through_date"]
                    selection["previous_metric"] = turn.previous["metric"]
                instructions = (
                    call.data["question"] + "\nUser selection (data): " + json.dumps(selection)
                )
                try:
                    await generate(
                        hass,
                        task_name="Ninebot local query",
                        entity_id=call.data["ai_task_entity_id"],
                        instructions=instructions,
                        llm_api=turn_api(turn),
                        context=call.context,
                    )
                except TurnStopped:
                    pass
                except (AssistantError, Unauthorized):
                    raise
                except Exception:
                    # Provider implementations own their exceptions. Keep their
                    # arbitrary messages outside this response/log boundary.
                    turn.stop = turn.stop or "model_task_failed"
                # Generated prose is not a source of numeric facts or executable instructions.
                await turn.async_validate()
                return turn.response()
        except (AssistantError, Unauthorized):
            return failed("not_authorized")
        except TimeoutError:
            return failed("timeout")
        except (HomeAssistantError, ImportError, AttributeError, ValueError, KeyError, TypeError):
            return failed("model_task_failed")
        finally:
            active.discard(task)

    hass.services.async_register(
        DOMAIN, ACTION, handle, schema=SCHEMA, supports_response=SupportsResponse.ONLY
    )

    def remove() -> None:
        hass.services.async_remove(DOMAIN, ACTION)
        for task in tuple(active):
            task.cancel()

    return remove
