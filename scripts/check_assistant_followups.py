"""Synthetic statistics shared by the native Action and optional model smoke."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

PERIODS = json.loads(
    (
        Path(__file__).resolve().parents[1] / "tests/fixtures/assistant/evaluation-fixtures.json"
    ).read_text()
)["periods"]


def fixture_statistics(call, store):
    """Project synthetic observations through the same daily or monthly Action as HA."""
    from homeassistant.util import dt as dt_util

    from custom_components.ninebot.const import BUSINESS_TIMEZONE
    from custom_components.ninebot.statistics_actions import (
        months_between,
        receipt_window,
        statistics_receipt,
        statistics_response,
    )

    now = dt_util.utcnow()
    daily = call.data["include_daily"]
    if "period" in call.data:
        window = receipt_window(
            call.data["period"], now.astimezone(ZoneInfo(BUSINESS_TIMEZONE)).date()
        )
        return statistics_receipt(store, "synthetic-vehicle", window, now, daily)
    months = months_between(call.data["start_month"], call.data["end_month"])
    return statistics_response(store, "synthetic-vehicle", months, now, daily)


async def check(hass, entry, co, primary, other, ask, *, model_smoke=False):
    from homeassistant.core import Context, SupportsResponse
    from homeassistant.helpers import device_registry as dr
    from homeassistant.util import dt as dt_util

    from custom_components.ninebot.assistant_access import (
        READ_STATISTICS,
        READ_STATUS,
        AssistantAccess,
        VehicleAccess,
        with_assistant_access,
    )
    from custom_components.ninebot.assistant_queries import async_query
    from custom_components.ninebot.identity import device_sn

    primary_sn, other_sn = device_sn(entry, primary), device_sn(entry, other)
    assert primary_sn and other_sn

    first_date = PERIODS["yesterday"]["start_date"]
    midnight = datetime.fromisoformat(first_date).replace(tzinfo=UTC, hour=16) + timedelta(days=1)
    after = midnight + timedelta(seconds=1)
    next_date = midnight.date().isoformat()
    full, zero = PERIODS["yesterday"]["ride_count"], PERIODS["verified_empty"]["ride_count"]
    counts = {primary.id: {first_date: full, next_date: zero}, other.id: {next_date: full}}
    statistics = VehicleAccess(frozenset({READ_STATISTICS}))
    status = VehicleAccess(frozenset({READ_STATUS}))
    reads = []

    def grants(**vehicles):
        hass.config_entries.async_update_entry(
            entry, options=with_assistant_access(entry.options, AssistantAccess(True, vehicles))
        )

    async def archive(call):
        target = call.data["device_id"]
        assert call.context.user_id == "synthetic-admin"
        assert call.data["refresh"] is False and call.data["include_daily"] is True
        reads.append(target)
        return {
            "days": [
                {
                    "date": day,
                    "ride_count": count,
                    "period_closed": True,
                    "ride_window_complete": True,
                    "completeness_basis": "upstream_complete",
                    "received_at": dt_util.utcnow().isoformat(),
                }
                for day, count in counts[target].items()
                if day == call.data["period"]
            ],
        }

    hass.services.async_register(
        "ninebot", "get_statistics", archive, supports_response=SupportsResponse.ONLY
    )
    both = {primary_sn: statistics, other_sn: statistics}
    grants(**both)
    context = None
    summary = []
    for question, args, instant, target, date, count in (
        (
            "这辆车昨天骑了几趟？",
            {"period": "yesterday", "metric": "ride_count"},
            midnight - timedelta(seconds=1),
            primary.id,
            first_date,
            full,
        ),
        ("那昨天呢？", {"change": "yesterday"}, after, primary.id, next_date, zero),
        (
            "另一辆呢？",
            {"change": "other_vehicle"},
            after + timedelta(days=1),
            other.id,
            next_date,
            full,
        ),
    ):
        selection = {"device_id": primary.id} if context is None else {"query_context": context}
        with patch.object(dt_util, "utcnow", return_value=instant):
            response = await ask(question, args, selection)
        assert response["outcome"] == "evidence", response
        context = {"device_id": target, "date": date, "metric": "ride_count"}
        assert response["query_context"] == context, response
        (receipt,) = response["results"]
        payload = receipt["result"]
        assert payload["data"]["ride_count"] == count
        assert payload["evidence"]["source_kind"] == "account_archive"
        assert response["answer"]["request_ids"] == [payload["request_id"]]
        answer = response["answer"]["text"]
        assert all(
            fragment in answer
            for fragment in (target, date, f"Ride count: {count}", "Asia/Shanghai")
        )
        summary.append(
            {
                "turn": question,
                "vehicle": "A" if target == primary.id else "B",
                "date": date,
                "count": count,
                "fresh_receipt": True,
            }
        )

    # Yesterday's successful B read cannot be replayed after B loses its grant.
    grants(**{**both, other_sn: status})
    denied = await ask("那昨天呢？", {}, {"query_context": context})
    assert denied["outcome"] == "denied" and denied["results"] == []
    assert "query_context" not in denied and "Ride count:" not in denied["answer"]["text"]
    assert reads == [primary.id, primary.id, other.id], reads
    if model_smoke:
        return summary

    anchor = {**context, "device_id": primary.id}
    denied = await ask("另一辆呢？", {"change": "other_vehicle"}, {"query_context": anchor})
    assert denied["outcome"] == "denied" and denied["results"] == []
    grants(**{primary_sn: statistics})
    absent = await ask("另一辆呢？", {"change": "other_vehicle"}, {"query_context": anchor})
    assert absent["stop_reason"] == "no_other_vehicle"
    assert absent["next_step"] == {"type": "no_other_vehicle"} and absent["results"] == []
    third_sn = "third-synthetic-sn"
    snapshot = co.data[primary_sn]
    co.data[third_sn] = replace(snapshot, profile=replace(snapshot.profile, sn=third_sn))
    third = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("ninebot", third_sn)}, name="Vehicle A"
    )
    grants(**{**both, other_sn: status, third_sn: statistics})
    registry = dr.async_get(hass)
    for device in (primary, other, third):
        registry.async_update_device(device.id, name_by_user="City")
    question = "那另一辆车上个月耗电多少？"
    change = {"change": {"vehicle": "other", "period": "last_month", "metric": "energy_wh"}}
    before_midnight = datetime(2026, 11, 30, 15, 59, 59, tzinfo=UTC)
    with patch.object(dt_util, "utcnow", return_value=before_midnight):
        ambiguous = await ask(question, change, {"query_context": anchor})
    assert ambiguous["outcome"] == "needs_input" and ambiguous["results"] == [], ambiguous
    assert {choice["device_id"] for choice in ambiguous["next_step"]["choices"]} == {
        other.id,
        third.id,
    }
    assert reads == [primary.id, primary.id, other.id]
    assert {item["label"] for item in ambiguous["next_step"]["choices"]} == {"City"}
    choices = ambiguous["next_step"]["choices"]
    order = [row["device_id"] for row in choices]
    assert [row["position"] for row in choices] == [1, 2]
    assert ambiguous["answer"]["text"].splitlines() == [
        f"{i}. City ({vehicle})" for i, vehicle in enumerate(order, 1)
    ]
    pending = ambiguous["next_step"]["query_context"]
    assert pending == {
        "device_id": primary.id,
        "month": "2026-10",
        "through_date": "2026-10-31",
        "metric": "energy_wh",
        "selection": "other_vehicle",
        "choice_ids": order,
    }
    assert "query_context" not in ambiguous
    with patch.object(dt_util, "utcnow", return_value=before_midnight):
        native, error = await async_query(
            hass,
            "get_statistics",
            {
                "vehicle_ref": primary.id,
                "period": anchor["date"],
                "metric": anchor["metric"],
                **change,
            },
            Context(user_id="synthetic-admin"),
        )
    assert error and native["error"]["code"] == "vehicle_selection_required"
    assert native["next_step"]["query_context"] == pending and "data" not in native
    native_choices = native["next_step"]["choices"]
    assert [row["device_id"] for row in native_choices] == order
    picked = {"choice": native_choices[1]["choice"]}
    # The menu belongs to its requester, even when the other requester is also an admin.
    with patch(
        "custom_components.ninebot.assistant_queries.async_require_admin",
        return_value="second-admin",
    ):
        hidden, error = await async_query(
            hass, "get_statistics", picked, Context(user_id="second-admin")
        )
    assert (
        error and hidden["error"]["code"] == "vehicle_selection_required" and "data" not in hidden
    )

    monthly = PERIODS["last_month"]

    target = order[1]
    target_sn = other_sn if target == other.id else third_sn
    grants(**{primary_sn: statistics, target_sn: statistics})

    async def selected_archive(call):
        assert call.context.user_id == "synthetic-admin"
        assert call.data["device_id"] == target
        assert call.data["start_month"] == call.data["end_month"] == "202610"
        assert not call.data["refresh"] and not call.data["include_daily"]
        reads.append(target)
        return {
            "months": [
                {
                    "month": "202610",
                    "energy_wh": monthly["energy_wh"],
                    "period_closed": True,
                    "observed_after_period_end": True,
                }
            ]
        }

    hass.services.async_register(
        "ninebot", "get_statistics", selected_archive, supports_response=SupportsResponse.ONLY
    )
    selected = {"query_context": pending}
    with patch.object(dt_util, "utcnow", return_value=before_midnight + timedelta(seconds=2)):
        for invalid in ("第三辆", "第一辆还是第二辆"):
            assert (await ask(invalid, {}, selected))["error"]["code"] == "invalid_arguments"
        conflict = await ask("第二辆", {}, {**selected, "device_id": order[0]})
        assert conflict["error"]["code"] == "invalid_arguments"
        resumed = await ask("第二辆", {}, selected)
        assert resumed["outcome"] == "evidence", resumed
        assert resumed["query_context"] == {
            "device_id": target,
            "month": "2026-10",
            "through_date": monthly["end_date"],
            "metric": "energy_wh",
        }
        (receipt,) = resumed["results"]
        assert receipt["result"]["data"] == {
            "energy_wh": monthly["energy_wh"],
            "units": {"energy_wh": "Wh"},
        }
        assert resumed["answer"]["request_ids"] == [receipt["result"]["request_id"]]
        receipt, error = await async_query(
            hass, "get_statistics", picked, Context(user_id="synthetic-admin")
        )
        assert not error and receipt["query_context"] == resumed["query_context"]
        # An older client can still send a selected HA device without an ordered menu.
        legacy = {k: v for k, v in pending.items() if k != "choice_ids"}
        assert (await ask("选这辆", {}, {"query_context": legacy, "device_id": target}))[
            "outcome"
        ] == "evidence"
        grants(**{primary_sn: statistics, target_sn: status})
        revoked, failed = await async_query(
            hass, "get_statistics", picked, Context(user_id="synthetic-admin")
        )
        assert failed and "data" not in revoked and "query_context" not in revoked
        denied = await ask("第二辆", {}, selected)
        assert denied["outcome"] == "denied" and not denied["results"]
        assert (
            "query_context" not in denied
            and str(monthly["energy_wh"]) not in denied["answer"]["text"]
        )
    with patch("custom_components.ninebot.assistant_queries.monotonic", return_value=float("inf")):
        expired, error = await async_query(
            hass, "get_statistics", picked, Context(user_id="synthetic-admin")
        )
    assert (
        error and expired["error"]["code"] == "vehicle_selection_required" and "data" not in expired
    )
    assert reads == [primary.id, primary.id, other.id, target, target, target]
    return summary


async def check_period_metrics(hass, entry, primary, other, ask, *, model_smoke=False):
    """Replay the same-name vehicle, month and measure across separate business months."""
    from homeassistant.core import SupportsResponse
    from homeassistant.util import dt as dt_util

    from custom_components.ninebot.assistant_access import (
        READ_STATISTICS,
        READ_STATUS,
        AssistantAccess,
        VehicleAccess,
        with_assistant_access,
    )
    from custom_components.ninebot.assistant_limits import DATA_KEY as READ_LIMITS
    from custom_components.ninebot.identity import device_sn

    # This separate simulated month starts with its own request budget.
    hass.data.pop(READ_LIMITS, None)
    primary_sn, other_sn = device_sn(entry, primary), device_sn(entry, other)
    assert primary_sn and other_sn

    def grant(read):
        hass.config_entries.async_update_entry(
            entry,
            options=with_assistant_access(
                entry.options,
                AssistantAccess(
                    True,
                    {
                        primary_sn: VehicleAccess(frozenset({READ_STATISTICS})),
                        other_sn: VehicleAccess(frozenset({read})),
                    },
                ),
            ),
        )

    full = PERIODS["last_month"]
    month = full["start_date"][:7]
    november = datetime.fromisoformat(PERIODS["yesterday"]["start_date"]).replace(tzinfo=UTC)
    december = november.replace(month=12)
    reads = []
    revoke_in_flight = False
    energy = full["energy_wh"]

    async def archive(call):
        assert call.context.user_id == "synthetic-admin"
        assert call.data["refresh"] is False
        target = call.data["device_id"]
        reads.append(target)
        if call.data["include_daily"]:
            daily = PERIODS["yesterday"]
            assert call.data["period"] == daily["start_date"]
            return {
                "days": [
                    {
                        "date": daily["start_date"],
                        "ride_count": daily["ride_count"],
                        "ride_window_complete": True,
                        "period_closed": True,
                        "completeness_basis": "upstream_complete",
                        "received_at": november.isoformat(),
                    }
                ]
            }
        assert call.data["start_month"] == call.data["end_month"] == month.replace("-", "")
        sample = full if target == other.id else PERIODS["verified_empty"]
        if revoke_in_flight:
            grant(READ_STATUS)
        return {
            "months": [
                {
                    "month": call.data["start_month"],
                    "ride_count": sample["ride_count"],
                    "energy_wh": energy if target == other.id else sample["energy_wh"],
                    "period_closed": True,
                    "observed_after_period_end": True,
                    "received_at": november.isoformat(),
                }
            ]
        }

    hass.services.async_register(
        "ninebot", "get_statistics", archive, supports_response=SupportsResponse.ONLY
    )
    grant(READ_STATISTICS)
    question = "那另一辆车上个月耗电多少？"
    compound = {"change": {"vehicle": "other", "period": "last_month", "metric": "energy_wh"}}
    with patch.object(dt_util, "utcnow", return_value=november):
        first = await ask(
            "这辆车今天骑了几趟？",
            {"period": "today", "metric": "ride_count"},
            {"device_id": primary.id},
        )
        anchor = first["query_context"]
        assert anchor == {
            "device_id": primary.id,
            "metric": "ride_count",
            "date": november.date().isoformat(),
        }
        assert (
            first["results"][0]["result"]["data"]["ride_count"]
            == PERIODS["yesterday"]["ride_count"]
        )
        combined = await ask(question, compound, {"query_context": anchor})
    assert combined["outcome"] == "evidence", combined
    (receipt,) = combined["results"]
    payload = receipt["result"]
    assert combined["query_context"] == {
        "device_id": other.id,
        "metric": "energy_wh",
        "month": month,
        "through_date": full["end_date"],
    }
    assert payload["data"] == {"energy_wh": energy, "units": {"energy_wh": "Wh"}}
    assert (
        payload["query"]["start_date"] == full["start_date"]
        and payload["query"]["end_date"] == full["end_date"]
    )
    assert (
        payload["evidence"]["source_kind"] == "server_month_summary"
        and payload["quality"]["observed_after_period_end"] is True
    )
    assert combined["answer"]["request_ids"] == [payload["request_id"]]
    assert all(
        fragment in combined["answer"]["text"]
        for fragment in (other.id, full["start_date"], full["end_date"], f"Energy: {energy} Wh")
    )
    assert reads == [primary.id, other.id], reads
    grant(READ_STATUS)
    with patch.object(dt_util, "utcnow", return_value=november):
        denied_other = await ask(question, compound, {"query_context": anchor})
    assert (
        denied_other["outcome"] == "denied"
        and denied_other["results"] == []
        and "query_context" not in denied_other
    )
    assert reads == [primary.id, other.id]
    grant(READ_STATISTICS)
    if not model_smoke:
        from custom_components.ninebot.assistant_catalog import changed_statistic
        from custom_components.ninebot.compat import validation as vol

        previous = {"period": month, "through_date": full["end_date"], "metric": "ride_count"}
        assert changed_statistic(
            {**previous, "change": {"vehicle": "other", "metric": "energy_wh"}}
        ) == {**previous, "metric": "energy_wh", "other_vehicle": True}
        for key, value in (("period", "last_month"), ("metric", "energy_wh")):
            assert changed_statistic({**previous, "change": {key: value}}) == changed_statistic(
                {**previous, "change": value}
            )
        for invalid in (
            {},
            {"period": "last_month", "metric": "energy_wh"},
            {"vehicle": other.id},
            {"metric": "watts"},
            {"fresh": True},
        ):
            try:
                changed_statistic({**previous, "change": invalid})
            except vol.Invalid:
                pass
            else:
                raise AssertionError("Accepted an invalid statistics change")
        pinned = await ask(question, compound, {"query_context": anchor, "device_id": primary.id})
        assert not pinned["results"] and "query_context" not in pinned
        assert reads == [primary.id, other.id]
    reads.clear()
    context = {**anchor, "device_id": other.id}
    steps = [
        {
            "turn": question,
            "vehicle": "B",
            "month": month,
            "through_date": full["end_date"],
            "metric": "energy_wh",
            "value": energy,
            "target_archive_reads": 1,
        }
    ]
    for text, arguments, instant, metric, value in (
        ("那上个月呢？", {"change": "last_month"}, november, "ride_count", full["ride_count"]),
        ("耗电量呢？", {"change": "energy_wh"}, december, "energy_wh", energy),
    ):
        with patch.object(dt_util, "utcnow", return_value=instant):
            result = await ask(text, arguments, {"query_context": context})
        assert result["outcome"] == "evidence", result
        context = {
            "device_id": other.id,
            "month": month,
            "through_date": full["end_date"],
            "metric": metric,
        }
        assert result["query_context"] == context, result
        (receipt,) = result["results"]
        payload = receipt["result"]
        assert payload["data"] == {
            metric: value,
            "units": {metric: "Wh" if metric == "energy_wh" else None},
        }
        assert payload["query"]["start_date"] == full["start_date"]
        assert payload["query"]["end_date"] == full["end_date"]
        assert payload["evidence"]["source_kind"] == "server_month_summary"
        assert payload["quality"]["metrics"][metric]["status"] == "available"
        assert result["answer"]["request_ids"] == [payload["request_id"]]
        assert all(
            fragment in result["answer"]["text"]
            for fragment in (full["start_date"], full["end_date"], str(value), other.id)
        )
        steps.append(
            {
                "turn": text,
                "vehicle": "B",
                "month": month,
                "through_date": full["end_date"],
                "metric": metric,
                "value": value,
            }
        )
    assert reads == [other.id, other.id]
    grant(READ_STATUS)
    denied = await ask("耗电量呢？", {"change": "energy_wh"}, {"query_context": context})
    assert denied["outcome"] == "denied" and not denied["results"] and "query_context" not in denied
    assert str(energy) not in denied["answer"]["text"] and reads == [other.id, other.id]
    if model_smoke:
        return steps

    grant(READ_STATISTICS)
    from custom_components.ninebot.assistant_ask import QUERY_CONTEXT
    from custom_components.ninebot.compat import validation as vol

    for bad in (
        {**context, "through_date": november.date().isoformat()},
        {**context, "date": november.date().isoformat()},
        {key: val for key, val in context.items() if key != "through_date"},
    ):
        try:
            QUERY_CONTEXT(bad)
        except vol.Invalid:
            pass
        else:
            raise AssertionError("An inconsistent monthly receipt was accepted")
    open_month = {
        **context,
        "month": november.strftime("%Y-%m"),
        "through_date": november.date().isoformat(),
    }
    for args in ({"change": "energy_wh"}, {"change": open_month["month"]}):
        with patch.object(dt_util, "utcnow", return_value=december):
            changed = await ask("耗电量呢？", args, {"query_context": open_month})
        assert changed["outcome"] == "failed" and "query_context" not in changed
        assert changed["results"][0]["result"]["error"]["code"] == "period_changed"
    assert reads == [other.id, other.id]

    revoke_in_flight = True
    with patch.object(dt_util, "utcnow", return_value=november):
        denied = await ask(question, compound, {"query_context": anchor})
    assert (
        denied["outcome"] == "denied" and denied["results"] == [] and "query_context" not in denied
    )
    revoke_in_flight = False
    grant(READ_STATISTICS)
    energy = PERIODS["partial"]["energy_wh"]
    refreshed = await ask("耗电量呢？", {"change": "energy_wh"}, {"query_context": context})
    assert refreshed["outcome"] == "evidence", refreshed
    payload = refreshed["results"][0]["result"]
    assert (
        payload["data"]["energy_wh"] is None
        and payload["quality"]["metrics"]["energy_wh"]["status"] == "missing"
    )
    assert f"Energy: {full['energy_wh']} Wh" not in refreshed["answer"]["text"], refreshed[
        "answer"
    ]["text"]
    assert reads == [other.id] * 4
    return steps
