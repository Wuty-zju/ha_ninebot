import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ninebot.assistant_access import (
    ALL_READS,
    CONF_ASSISTANT,
    CONF_ASSISTANT_ACCESS,
    CONF_ASSISTANT_TASKS,
    CONF_ASSISTANT_VEHICLES,
    READ_STATUS,
    TASK_OFF,
    TASK_PREVIEW,
    TASK_REQUEST,
    parse_assistant_access,
)
from custom_components.ninebot.config_flow import ERRORS
from custom_components.ninebot.exceptions import ErrorKind, NinebotError
from custom_components.ninebot.session import Candidate, session_uid

pytestmark = pytest.mark.usefixtures("enable_custom_integrations")


async def finish_onboarding(hass, result, **options):
    """Old Core finishes features in-flow; new Core opens native options."""
    if result.get("step_id") == "features":
        result = await hass.config_entries.flow.async_configure(result["flow_id"], options)
    return result


@pytest.fixture
async def flow_manager(hass, tmp_path):
    from custom_components.ninebot import manager_for

    hass.config.config_dir = str(tmp_path)
    manager = manager_for(hass)

    async def prepare(account, password):
        directory = await hass.async_add_executor_job(manager._candidate_dir)
        await hass.async_add_executor_job(
            (directory / "tokens.json").write_text,
            json.dumps(
                {"business_uid": "synthetic-business", "access_token": "synthetic-new-token"}
            ),
        )
        return Candidate(directory, "synthetic-business")

    with (
        patch.object(manager, "async_prepare", side_effect=prepare),
        patch("custom_components.ninebot.async_setup_entry", return_value=True),
        patch("custom_components.ninebot.async_unload_entry", return_value=True),
    ):
        yield manager
        # Setup is deliberately mocked in these flow-only tests; unload while
        # that matching mock is still active, without invoking a real runtime.
        await hass.async_block_till_done()
        for stored in hass.config_entries.async_entries("ninebot"):
            if stored.state.name == "LOADED":
                await hass.config_entries.async_unload(stored.entry_id)


async def test_user_success_no_password_stored(hass, flow_manager):
    form = await hass.config_entries.flow.async_init("ninebot", context={"source": SOURCE_USER})
    assert form["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"account": " fake-account ", "password": "synthetic-password"}
    )
    result = await finish_onboarding(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.unique_id == "synthetic-business"
    assert entry.data["account"] == "fake-account"
    assert "password" not in entry.data
    assert session_uid(flow_manager.path(entry.data["session_key"])) == "synthetic-business"
    assert not list(flow_manager.root.glob(".candidate-*"))
    assert entry.title == "fake-account"
    assert entry.options["enable_controls"] is True
    assert entry.options["control_vehicles"] == []
    assert entry.options["polling_profile"] == "balanced"
    assert entry.options["enable_coordinates"] is True
    assert entry.options["enable_calendar"] is False
    assert entry.options["preserve_history"] is False
    assert entry.options["auto_history_sync"] is False


async def test_account_title_metadata_and_explicit_location_off(hass, flow_manager):
    from dataclasses import replace

    from custom_components.ninebot.account import AccountDisplay

    prepare = flow_manager.async_prepare.side_effect

    async def with_display(account, password):
        return replace(
            await prepare(account, password),
            display=AccountDisplay("Rider", "bj"),
            vehicles=("SyntheticSN",),
        )

    flow_manager.async_prepare.side_effect = with_display
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={
            "account": "test-account",
            "password": "synthetic-password",
        },
    )
    result = await finish_onboarding(hass, result, enable_coordinates=False)
    entry = result["result"]
    assert entry.title == "Rider：test-account"
    assert entry.data["account_display"] == {"username": "Rider", "region": "bj"}
    if result.get("next_flow"):
        _, flow_id = result["next_flow"]
        configured = await hass.config_entries.options.async_configure(
            flow_id, {"polling_profile": "slower", "enable_coordinates": False}
        )
        assert configured["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["enable_coordinates"] is False


async def test_reauth_keeps_custom_entry_title(hass, entry, flow_manager):
    hass.config_entries.async_update_entry(entry, title="My vehicles")
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    with patch.object(hass.config_entries, "async_reload", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
        )
    assert result["reason"] == "reauth_successful"
    assert entry.title == "My vehicles"


@pytest.mark.parametrize("kind", list(ErrorKind))
async def test_error_categories_keep_form_without_commit(hass, flow_manager, kind):
    flow_manager.async_prepare.side_effect = NinebotError(kind)
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={"account": "fake", "password": "synthetic-password"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"]["base"] == ERRORS[kind]
    assert not flow_manager.root.exists()


async def test_duplicate_validated_candidate_never_replaces_old_session(hass, entry, flow_manager):
    path = flow_manager.path(entry.data["session_key"])
    path.mkdir(parents=True)
    before = json.dumps({"business_uid": "synthetic-business", "access_token": "prior"})
    (path / "tokens.json").write_text(before)
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={"account": "fake-account", "password": "synthetic-password"},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert (path / "tokens.json").read_text() == before
    assert not list(flow_manager.root.glob(".candidate-*"))


async def test_wrong_account_reauth_discards_candidate(hass, entry, flow_manager):
    async def wrong(account, password):
        directory = flow_manager._candidate_dir()
        return Candidate(directory, "other-business")

    flow_manager.async_prepare.side_effect = wrong
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
    )
    assert result["reason"] == "wrong_account"
    assert not list(flow_manager.root.glob(".candidate-*"))


@pytest.mark.parametrize(
    "source,reason",
    [(SOURCE_REAUTH, "reauth_successful"), (SOURCE_RECONFIGURE, "reconfigure_successful")],
)
async def test_same_account_reauth_and_reconfigure(hass, entry, flow_manager, source, reason):
    form = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": source, "entry_id": entry.entry_id},
        data=entry.data if source == SOURCE_REAUTH else None,
    )
    with patch.object(hass.config_entries, "async_reload", return_value=True) as reload:
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
        )
    assert result["reason"] == reason
    reload.assert_awaited_once_with(entry.entry_id)
    assert session_uid(flow_manager.path(entry.data["session_key"])) == "synthetic-business"
    assert "password" not in entry.data


async def test_storage_failure_rolls_back_session_and_config(hass, entry, flow_manager):
    path = flow_manager.path(entry.data["session_key"])
    path.mkdir(parents=True)
    before = json.dumps({"business_uid": "synthetic-business", "access_token": "prior"})
    (path / "tokens.json").write_text(before)
    old_data = dict(entry.data)
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    with patch.object(
        flow_manager, "async_finalize", side_effect=OSError("synthetic-disk-failure")
    ):
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "session_update_failed"
    assert (path / "tokens.json").read_text() == before
    assert dict(entry.data) == old_data


@pytest.mark.parametrize(
    ("profile", "days", "assistant"),
    [("faster", "20", True), ("default", "22", False), ("slower", "23", True)],
)
async def test_account_options_show_renewal_example_separately_from_polling(
    hass, entry, flow_manager, profile, days, assistant
):
    hass.config_entries.async_update_entry(
        entry, options={"polling_profile": "faster", "renewal_profile": profile}
    )
    with patch(
        "custom_components.ninebot.config_flow.native_api_supported", return_value=assistant
    ):
        form = await hass.config_entries.options.async_init(entry.entry_id)
    fields = [key.schema for key in form["data_schema"].schema]
    assert ("configure_assistant" in fields) is assistant
    assert fields[-2:] == ["renew_credentials_once", "debug_mode"]
    assert form["data_schema"]({})["renew_credentials_once"] is False
    assert form["description_placeholders"]["renewal_cycle_days"] == days
    assert form["description_placeholders"]["polling_setting"] == "30/30/600 s"
    assert form["description_placeholders"]["renewal_automatic"] == "—"
    assert form["description_placeholders"]["renewal_manual"] == "—"


async def test_options_show_saved_outcomes_without_live_client(hass, entry):
    from custom_components.ninebot.renewal_history import renewal_store

    await renewal_store(hass, entry.entry_id).async_save(
        {
            "automatic": {"attempted_at": 1800000000, "result": "success"},
            "manual": {"attempted_at": 1800003600, "result": "reauth_required"},
        }
    )
    form = await hass.config_entries.options.async_init(entry.entry_id)
    hints = form["description_placeholders"]
    assert hints["renewal_automatic"].endswith(" · Succeeded")
    assert hints["renewal_manual"].endswith(" · Sign in again")
    assert hints["credential_expires"] == hints["renewal_next"] == "—"


async def test_options_defaults_are_safe(hass, entry, flow_manager):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        form["flow_id"],
        {
            "polling_profile": "slower",
            "enable_coordinates": False,
            "enable_controls": False,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["enable_controls"] is False


@pytest.mark.parametrize("cancelled", [False, True])
async def test_reload_failure_or_cancel_restores_prior_session(
    hass, entry, flow_manager, cancelled
):
    path = flow_manager.path(entry.data["session_key"])
    path.mkdir(parents=True)
    before = json.dumps({"business_uid": "synthetic-business", "access_token": "prior"})
    (path / "tokens.json").write_text(before)
    old_data = dict(entry.data)
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    attempts = []

    async def reload(entry_id):
        await flow_manager.async_recover(entry.data["session_key"])
        attempts.append((path / "tokens.json").read_text())
        if len(attempts) == 1:
            assert json.loads(attempts[0])["access_token"] == "synthetic-new-token"
            if cancelled:
                raise asyncio.CancelledError
            return False
        assert attempts[-1] == before
        return True

    with patch.object(hass.config_entries, "async_reload", side_effect=reload):
        if cancelled:
            with pytest.raises(asyncio.CancelledError):
                await hass.config_entries.flow.async_configure(
                    form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
                )
        else:
            result = await hass.config_entries.flow.async_configure(
                form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
            )
            assert result["errors"] == {"base": "cannot_connect"}
    assert len(attempts) == 2
    assert dict(entry.data) == old_data
    assert (path / "tokens.json").read_text() == before
    assert not list(flow_manager.root.glob(".*"))


async def test_cancellation_after_finalize_keeps_accepted_metadata(hass, entry, flow_manager):
    path = flow_manager.path(entry.data["session_key"])
    path.mkdir(parents=True)
    (path / "tokens.json").write_text(
        json.dumps({"business_uid": "synthetic-business", "access_token": "prior"})
    )
    original = flow_manager.async_finalize

    async def finalize(key):
        await original(key)
        raise asyncio.CancelledError

    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    with (
        patch.object(flow_manager, "async_finalize", side_effect=finalize),
        patch.object(hass.config_entries, "async_reload", return_value=True) as reload,
    ):
        with pytest.raises(asyncio.CancelledError):
            await hass.config_entries.flow.async_configure(
                form["flow_id"], {"account": "updated-alias", "password": "synthetic-password"}
            )
    assert entry.data["account"] == "updated-alias"
    assert json.loads((path / "tokens.json").read_text())["access_token"] == "synthetic-new-token"
    reload.assert_awaited_once()
    assert not list(flow_manager.root.glob(".*"))


async def test_loaded_runtime_must_unload_before_replacing_session(hass, entry, flow_manager):
    assert await hass.config_entries.async_setup(entry.entry_id)
    path = flow_manager.path(entry.data["session_key"])
    path.mkdir(parents=True)
    before = json.dumps({"business_uid": "synthetic-business", "access_token": "prior"})
    (path / "tokens.json").write_text(before)
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    with patch.object(hass.config_entries, "async_unload", return_value=False):
        result = await hass.config_entries.flow.async_configure(
            form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
        )
    assert result["errors"] == {"base": "busy"}
    assert (path / "tokens.json").read_text() == before
    assert not list(flow_manager.root.glob(".*"))


async def test_failed_unload_never_revalidates_or_replaces_private_session(
    hass, entry, flow_manager
):
    from homeassistant.config_entries import ConfigEntryState

    assert await hass.config_entries.async_setup(entry.entry_id)
    with patch("custom_components.ninebot.async_unload_entry", return_value=False):
        assert not await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.FAILED_UNLOAD
    flow_manager.async_prepare.reset_mock()
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
    )
    assert result["errors"] == {"base": "busy"}
    flow_manager.async_prepare.assert_not_awaited()
    assert not flow_manager.root.exists()


@pytest.mark.parametrize("cancelled", [False, True])
async def test_failed_rollback_unload_retains_journal_and_reports_recovery(
    hass, entry, flow_manager, cancelled
):
    from homeassistant.helpers import issue_registry as ir

    from custom_components.ninebot.session import SessionManager

    path = flow_manager.path(entry.data["session_key"])
    path.mkdir(parents=True)
    before = json.dumps({"business_uid": "synthetic-business", "access_token": "prior"})
    (path / "tokens.json").write_text(before)
    form = await hass.config_entries.flow.async_init(
        "ninebot", context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
    )
    with (
        patch.object(
            flow_manager,
            "async_finalize",
            side_effect=asyncio.CancelledError() if cancelled else OSError("synthetic-disk"),
        ),
        patch.object(hass.config_entries, "async_unload", return_value=False),
    ):
        if cancelled:
            with pytest.raises(asyncio.CancelledError):
                await hass.config_entries.flow.async_configure(
                    form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
                )
        else:
            result = await hass.config_entries.flow.async_configure(
                form["flow_id"], {"account": "fake-account", "password": "synthetic-password"}
            )
            assert result["type"] is FlowResultType.ABORT
            assert result["reason"] == "session_recovery_pending"
    assert ir.async_get(hass).async_get_issue("ninebot", f"session_recovery_{entry.entry_id}")
    assert await flow_manager.async_is_pending(entry.data["session_key"])
    assert json.loads((path / "tokens.json").read_text())["access_token"] == "synthetic-new-token"
    # A fresh manager represents restart, with no live flow owning the journal.
    recovery = SessionManager(flow_manager.root, None)
    await recovery.async_recover(entry.data["session_key"])
    assert (path / "tokens.json").read_text() == before
    assert not await recovery.async_is_pending(entry.data["session_key"])


async def test_two_account_entries_keep_metadata_and_token_directories_separate(hass, flow_manager):
    from custom_components.ninebot.account import AccountDisplay

    async def prepare(account, password):
        directory = await hass.async_add_executor_job(flow_manager._candidate_dir)
        uid = f"business-{account}"
        await hass.async_add_executor_job(
            (directory / "tokens.json").write_text,
            json.dumps({"business_uid": uid, "access_token": "synthetic"}),
        )
        return Candidate(directory, uid, AccountDisplay(f"Rider-{account}", "bj"))

    flow_manager.async_prepare.side_effect = prepare
    results = []
    for account in ("one", "two"):
        result = await hass.config_entries.flow.async_init(
            "ninebot",
            context={"source": SOURCE_USER},
            data={"account": account, "password": "synthetic"},
        )
        result = await finish_onboarding(hass, result)
        results.append(result["result"])
    first, second = results
    assert first.unique_id != second.unique_id
    assert first.data["session_key"] != second.data["session_key"]
    assert first.title == "Rider-one：one" and second.title == "Rider-two：two"
    for entry in results:
        assert session_uid(flow_manager.path(entry.data["session_key"])) == entry.unique_id


async def test_history_options_expose_capacity_and_keep_explicit_auto_off(
    hass, entry, flow_manager
):
    from custom_components.ninebot.history_capacity import history_capacity_bytes

    hass.config_entries.async_update_entry(
        entry,
        options={"preserve_history": True, "auto_history_sync": False, "history_storage_mib": 256},
    )
    form = await hass.config_entries.options.async_init(entry.entry_id)
    defaults = form["data_schema"]({"polling_profile": "slower"})
    assert defaults["auto_history_sync"] is False and defaults["history_storage_mib"] == 256
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"polling_profile": "very_slow"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["auto_history_sync"] is False
    assert history_capacity_bytes(entry.options) == 256 * 1024 * 1024


async def test_password_only_form_and_public_sms_steps_never_send(hass, flow_manager):
    form = await hass.config_entries.flow.async_init("ninebot", context={"source": SOURCE_USER})
    assert [key.schema for key in form["data_schema"].schema] == ["account", "password"]
    for source in ("sms_account", "sms_code"):
        result = await hass.config_entries.flow.async_init(
            "ninebot", context={"source": source}, data={"account": "fake"}
        )
        assert result["reason"] == "sms_unavailable"
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={"account": "fake", "login_method": "sms"},
    )
    assert result["reason"] == "sms_unavailable"
    assert not flow_manager.root.exists()


@pytest.mark.parametrize("calendar", [False, True])
async def test_old_core_features_candidate_has_no_password_or_held_lock(
    hass, flow_manager, calendar
):
    with patch(
        "custom_components.ninebot.config_flow.post_create_options_supported", return_value=False
    ):
        result = await hass.config_entries.flow.async_init(
            "ninebot",
            context={"source": SOURCE_USER},
            data={"account": "fake", "password": "synthetic-secret"},
        )
        assert result["step_id"] == "features"
        assert result["data_schema"]({})["enable_calendar"] is False
        assert not hass.config_entries.async_entries("ninebot")
        assert not flow_manager._live_transactions
        flow = hass.config_entries.flow.async_get(result["flow_id"])
        assert "synthetic-secret" not in repr(flow)
        assert [key.schema for key in result["data_schema"].schema][-1] == "debug_mode"
        done = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"enable_coordinates": False, "enable_calendar": calendar, "enable_estimation": True},
        )
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert done["result"].options["enable_estimation"] is True
    assert done["result"].options["enable_calendar"] is calendar
    assert not list(flow_manager.root.glob(".candidate-*"))


@pytest.mark.parametrize("expire", [False, True])
async def test_old_core_cancel_or_timeout_discards_onboarding_candidate(
    hass, flow_manager, freezer, expire
):
    with patch(
        "custom_components.ninebot.config_flow.post_create_options_supported", return_value=False
    ):
        form = await hass.config_entries.flow.async_init(
            "ninebot",
            context={"source": SOURCE_USER},
            data={"account": "fake", "password": "synthetic"},
        )
        assert list(flow_manager.root.glob(".candidate-*"))
        if expire:
            from datetime import timedelta

            from homeassistant.util import dt as dt_util
            from pytest_homeassistant_custom_component.common import async_fire_time_changed

            freezer.move_to(dt_util.utcnow() + timedelta(seconds=601))
            async_fire_time_changed(hass, dt_util.utcnow())
        else:
            hass.config_entries.flow.async_abort(form["flow_id"])
        await hass.async_block_till_done()
    assert not list(flow_manager.root.glob(".candidate-*"))
    assert not hass.config_entries.async_entries("ninebot")


async def test_native_post_create_hook_chains_options_when_supported(hass, flow_manager):
    from custom_components.ninebot.compat import post_create_options_supported

    if not post_create_options_supported():
        pytest.skip("Native hook is absent on the minimum supported Core")
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={"account": "fake", "password": "synthetic"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    kind, flow_id = result["next_flow"]
    assert kind == "options_flow"
    form = hass.config_entries.options.async_get(flow_id)
    assert form["handler"] == result["result"].entry_id
    form = await hass.config_entries.options.async_configure(flow_id)
    defaults = form["data_schema"]({})
    assert defaults["enable_calendar"] is False
    assert defaults["preserve_history"] is False
    assert defaults["auto_history_sync"] is False
    assert defaults["history_requests_per_hour"] == 60
    assert defaults["enable_vehicle_events"] is True


async def test_options_single_parameters_entry_debug_last_preserves_old_options(
    hass, entry, flow_manager
):
    hass.config_entries.async_update_entry(
        entry,
        options={
            "enable_estimation": True,
            "enable_coordinates": False,
            "debug_mode": True,
            "enable_calendar": True,
            "preserve_history": True,
            "auto_history_sync": False,
            "history_requests_per_hour": 0,
        },
    )
    form = await hass.config_entries.options.async_init(entry.entry_id)
    keys = [key.schema for key in form["data_schema"].schema]
    assert "configure_model" in keys and "enable_estimation" not in keys
    assert keys[:2] == ["enable_controls", "control_vehicles"]
    assert keys[-1] == "debug_mode"
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"polling_profile": "slower"}
    )
    assert entry.options["enable_estimation"] is True
    assert entry.options["enable_coordinates"] is False
    assert entry.options["debug_mode"] is True
    assert entry.options["enable_calendar"] is True
    assert entry.options["preserve_history"] is True
    assert entry.options["auto_history_sync"] is False
    assert entry.options["history_requests_per_hour"] == 0


@pytest.mark.parametrize("budget", [0, 60, 120])
async def test_history_budget_default_sixty_and_explicit_120(hass, entry, flow_manager, budget):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    defaults = form["data_schema"]({"polling_profile": "slower"})
    assert defaults["history_requests_per_hour"] == 60
    assert defaults["enable_vehicle_events"] is True
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"polling_profile": "slower", "history_requests_per_hour": budget}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["history_requests_per_hour"] == budget
    assert type(entry.options["history_requests_per_hour"]) is int


@pytest.mark.parametrize("value", [True, False, -1, 121, 1.5, "NaN", "Infinity", None])
def test_budget_input_rejects_non_integer_or_invalid_values(value):
    from custom_components.ninebot.config_flow import HistoryBudgetSelector, vol

    with pytest.raises(vol.Invalid):
        HistoryBudgetSelector()(value)


async def test_controls_require_selection_and_use_native_dropdown(hass, entry, flow_manager):
    # A retained selection must survive temporary vehicle discovery failure.
    hass.config_entries.async_update_entry(
        entry, options={"enable_controls": False, "control_vehicles": ["synthetic-vehicle"]}
    )
    form = await hass.config_entries.options.async_init(entry.entry_id)
    selectors = {key.schema: value for key, value in form["data_schema"].schema.items()}
    assert selectors["control_vehicles"].config["mode"] == "dropdown"
    assert selectors["control_vehicles"].config["multiple"] is True
    assert selectors["history_requests_per_hour"].config["mode"] == "box"
    invalid = await hass.config_entries.options.async_configure(
        form["flow_id"], {"enable_controls": True, "control_vehicles": []}
    )
    assert invalid["errors"] == {"control_vehicles": "control_vehicles_required"}
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"enable_controls": True, "control_vehicles": ["synthetic-vehicle"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["control_vehicles"] == ["synthetic-vehicle"]
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(form["flow_id"], {"enable_controls": False})
    assert entry.options["control_vehicles"] == ["synthetic-vehicle"]


async def test_new_account_controls_select_verified_vehicles_once(hass, flow_manager):
    from dataclasses import replace

    prepare = flow_manager.async_prepare.side_effect

    async def discovered(account, password):
        return replace(await prepare(account, password), vehicles=("SyntheticA", "SyntheticB"))

    flow_manager.async_prepare.side_effect = discovered
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={"account": "fake", "password": "synthetic"},
    )
    result = await finish_onboarding(hass, result)
    stored = result["result"]
    assert stored.options["enable_controls"] is True
    assert stored.options["control_vehicles"] == ["SyntheticA", "SyntheticB"]
    assert stored.options["polling_profile"] == "balanced"
    hass.config_entries.async_update_entry(
        stored,
        options={
            **{k: v for k, v in stored.options.items() if k != "polling_profile"},
            "enable_controls": False,
            "control_vehicles": ["SyntheticB"],
            "poll_interval": 180,
        },
    )
    form = await hass.config_entries.options.async_init(stored.entry_id)
    defaults = form["data_schema"]({})
    assert defaults["enable_controls"] is False
    assert defaults["control_vehicles"] == ["SyntheticB"]
    assert defaults["polling_profile"] == "balanced"
    assert stored.options["poll_interval"] == 180


@pytest.mark.parametrize("kind", [ErrorKind.AUTH, ErrorKind.SERVICE, ErrorKind.PROTOCOL])
async def test_pre_entry_failure_logs_one_safe_support_record(hass, flow_manager, caplog, kind):
    import logging

    from custom_components.ninebot.exceptions import FailurePhase

    private = "PRIVATE-account-token-location"
    error = NinebotError(kind)
    error.at_phase(FailurePhase.AUTH_LOGIN)
    error.observe_response(
        502,
        {"error": {"code": "upstream_error", "message": private, "upstream_code": private}},
    )
    flow_manager.async_prepare.side_effect = error
    caplog.set_level(logging.DEBUG, logger="custom_components.ninebot")
    result = await hass.config_entries.flow.async_init(
        "ninebot",
        context={"source": SOURCE_USER},
        data={"account": private, "password": private},
    )
    assert result["errors"]["base"] == ERRORS[kind]
    records = [r for r in caplog.records if r.name == "custom_components.ninebot.config_flow"]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == (logging.DEBUG if kind is ErrorKind.AUTH else logging.WARNING)
    assert "phase=auth_login" in record.message
    assert "proxy_http_status=502" in record.message
    assert "envelope_code=upstream_error" in record.message
    assert "support=" in record.message
    assert record.exc_info is None
    assert private not in caplog.text
    flow_manager.async_prepare.assert_awaited_once_with(private, private)
    assert not hass.config_entries.async_entries("ninebot")


async def test_hidden_option_omission_keeps_saved_choices_and_explicit_disable(hass, entry):
    previous = {
        "enable_controls": True,
        "control_vehicles": ["SyntheticSN"],
        "preserve_history": True,
        "auto_history_sync": True,
        "history_storage_mib": 256,
        "history_requests_per_hour": 0,
        "enable_calendar": False,
        "debug_mode": False,
    }
    hass.config_entries.async_update_entry(entry, options=previous)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    # New Core omits hidden fields. Preserve their saved values on old Core too,
    # using the same accepted input shape; no network or runtime is needed.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"enable_controls": False, "preserve_history": False, "polling_profile": "slower"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["enable_controls"] is False
    assert entry.options["preserve_history"] is False
    for key in previous.keys() - {"enable_controls", "preserve_history"}:
        assert entry.options[key] == previous[key]


@pytest.fixture
def assistant_options_available():
    with patch("custom_components.ninebot.config_flow.native_api_supported", return_value=True):
        yield


@pytest.fixture
def legacy_assistant_options(hass, entry, assistant_options_available):
    options = {
        CONF_ASSISTANT: True,
        CONF_ASSISTANT_VEHICLES: ["VehicleA", "VehicleB"],
        CONF_ASSISTANT_TASKS: True,
        "enable_coordinates": False,
    }
    hass.config_entries.async_update_entry(entry, options=options)
    return options


def options_fields(form):
    return {key.schema: value for key, value in form["data_schema"].schema.items()}


async def test_ordinary_options_save_preserves_offline_vehicles_and_pending_task_consent(
    hass, entry, legacy_assistant_options
):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    assert "configure_assistant" in options_fields(form)
    assert not {CONF_ASSISTANT, CONF_ASSISTANT_TASKS, CONF_ASSISTANT_VEHICLES}.intersection(
        options_fields(form)
    )
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"polling_profile": "slower"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["polling_profile"] == "slower"
    assert entry.options["enable_coordinates"] is False
    access = parse_assistant_access(entry.options)
    assert access == parse_assistant_access(legacy_assistant_options)
    assert CONF_ASSISTANT_ACCESS in entry.options
    assert entry.options[CONF_ASSISTANT_TASKS] is False


@pytest.mark.parametrize("confirm", [False, True])
async def test_assistant_options_stage_each_vehicle_before_an_explicit_confirmation(
    hass, entry, legacy_assistant_options, confirm
):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = form["flow_id"]
    form = await hass.config_entries.options.async_configure(
        flow_id, {"configure_assistant": True, "polling_profile": "slower"}
    )
    assert form["step_id"] == "assistant_access"
    choices = options_fields(form)["assistant_vehicle"].config["options"]
    assert {choice["value"] for choice in choices} == {"VehicleA", "VehicleB"}
    form = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_vehicle": "VehicleA"}
    )
    assert form["step_id"] == "assistant_vehicle"
    fields = options_fields(form)
    assert fields["assistant_reads"].config["options"] == ["status", "statistics", "trips", "sync"]
    assert fields["assistant_reads"].config["multiple"] is True
    assert fields["assistant_task_access"].config["options"] == ["off", "preview", "request"]
    assert form["data_schema"]({})["assistant_task_access"] == "off"

    form = await hass.config_entries.options.async_configure(
        flow_id,
        {
            "assistant_reads": ["status"],
            "assistant_task_access": "request",
            "edit_another_assistant_vehicle": True,
        },
    )
    assert form["step_id"] == "assistant_access"
    form = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_vehicle": "VehicleB"}
    )
    assert form["step_id"] == "assistant_vehicle"
    form = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_task_access": "preview"}
    )
    assert form["step_id"] == "assistant_confirm_tasks"
    assert form["data_schema"]({})["assistant_confirmation"] == "later"
    assert entry.options == legacy_assistant_options

    result = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_confirmation": "apply"} if confirm else {}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    access = parse_assistant_access(entry.options)
    assert access.pending_confirmation is not confirm
    assert access.vehicles["VehicleA"].reads == {READ_STATUS}
    assert access.vehicles["VehicleB"].reads == ALL_READS
    assert access.vehicles["VehicleA"].tasks == (TASK_REQUEST if confirm else TASK_OFF)
    assert access.vehicles["VehicleB"].tasks == (TASK_PREVIEW if confirm else TASK_OFF)
    assert access.durable_task_vehicles == ({"VehicleA"} if confirm else {"VehicleA", "VehicleB"})
    assert entry.options[CONF_ASSISTANT_VEHICLES] == ["VehicleB"]
    assert entry.options[CONF_ASSISTANT_TASKS] is False
    assert entry.options["polling_profile"] == "slower"
    assert "configure_assistant" not in entry.options


async def test_confirming_without_task_grants_withdraws_legacy_task_access(
    hass, entry, legacy_assistant_options
):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = form["flow_id"]
    await hass.config_entries.options.async_configure(flow_id, {"configure_assistant": True})
    form = await hass.config_entries.options.async_configure(
        flow_id, {"review_assistant_tasks": True}
    )
    assert form["step_id"] == "assistant_confirm_tasks"
    result = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_confirmation": "apply"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    access = parse_assistant_access(entry.options)
    assert not access.pending_confirmation
    assert not access.durable_task_vehicles
    assert all(vehicle.reads == ALL_READS for vehicle in access.vehicles.values())


async def test_assistant_new_vehicle_starts_without_read_or_task_grants(
    hass, entry, assistant_options_available
):
    entry.runtime_data = SimpleNamespace(
        coordinator=SimpleNamespace(
            data={
                "NewVehicle": SimpleNamespace(
                    present=True, profile=SimpleNamespace(name="Scooter")
                ),
                "Unavailable": SimpleNamespace(present=False),
            }
        )
    )
    form = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = form["flow_id"]
    form = await hass.config_entries.options.async_configure(flow_id, {"configure_assistant": True})
    assert form["data_schema"]({})["assistant_enabled"] is False
    assert options_fields(form)["assistant_vehicle"].config["options"] == [
        {"value": "NewVehicle", "label": "Scooter · ehicle"}
    ]
    form = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_enabled": True, "assistant_vehicle": "NewVehicle"}
    )
    defaults = form["data_schema"]({})
    assert defaults["assistant_reads"] == []
    assert defaults["assistant_task_access"] == "off"
    result = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_reads": ["sync"], "assistant_task_access": "preview"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    access = parse_assistant_access(entry.options)
    assert access.vehicles["NewVehicle"].reads == {"sync"}
    assert access.vehicles["NewVehicle"].tasks == TASK_PREVIEW
    assert not access.durable_task_vehicles


async def test_assistant_edit_cannot_override_consent_changed_in_another_flow(
    hass, entry, legacy_assistant_options
):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    flow_id = form["flow_id"]
    await hass.config_entries.options.async_configure(flow_id, {"configure_assistant": True})
    form = await hass.config_entries.options.async_configure(
        flow_id, {"review_assistant_tasks": True}
    )
    assert form["step_id"] == "assistant_confirm_tasks"
    withdrawn = {**legacy_assistant_options, CONF_ASSISTANT: False}
    hass.config_entries.async_update_entry(entry, options=withdrawn)
    result = await hass.config_entries.options.async_configure(
        flow_id, {"assistant_confirmation": "apply"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "assistant_access_changed"
    assert entry.options == withdrawn
