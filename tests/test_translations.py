"""Release-level localization consistency, not a test of generated wording."""

import json
import re
from pathlib import Path

import pytest
from homeassistant.helpers.translation import async_get_translations

from custom_components.ninebot.const import DOMAIN
from custom_components.ninebot.passport import RENEWAL_WINDOWS
from custom_components.ninebot.renewal_history import RenewalResult

DIRECTORY = Path(__file__).parents[1] / "custom_components/ninebot"


def leaves(value, prefix=()):
    result = {}
    for key, child in value.items():
        if isinstance(child, dict):
            result.update(leaves(child, (*prefix, key)))
        else:
            result[(*prefix, key)] = child
    return result


def test_translation_resources_have_matching_structure_and_placeholders():
    english = json.loads((DIRECTORY / "translations/en.json").read_text())
    assert english == json.loads((DIRECTORY / "strings.json").read_text())
    base = leaves(english)
    locales = list((DIRECTORY / "translations").glob("*.json"))
    assert len(locales) >= 21
    for file in locales:
        content = json.loads(file.read_text())
        translated = leaves(content)
        assert translated.keys() == base.keys(), file.name
        for path, text in translated.items():
            assert isinstance(text, str) and text.strip(), (file.name, path)
            assert set(re.findall(r"\{([a-zA-Z0-9_]+)\}", text)) == set(
                re.findall(r"\{([a-zA-Z0-9_]+)\}", base[path])
            ), (file.name, path)
        for platform in content["entity"].values():
            for entity in platform.values():
                assert not re.search(r"\braw\b|原值|experimental", entity["name"], re.I)
    assert not any(key.startswith("estimated_") for key in english["entity"]["sensor"])


@pytest.mark.usefixtures("enable_custom_integrations")
@pytest.mark.parametrize(
    "language,expected",
    [
        ("en", "Precise range"),
        ("zh-Hans", "精准续航"),
        ("de", "Präzise Reichweite"),
        ("ja", "精密推定航続距離"),
    ],
)
async def test_real_ha_loads_localized_entity_resources(hass, language, expected):
    result = await async_get_translations(hass, language, "entity", {DOMAIN})
    assert result["component.ninebot.entity.sensor.endurance.name"] == expected


@pytest.mark.usefixtures("enable_custom_integrations")
@pytest.mark.parametrize(
    "language,name,on", [("en", "Add account", "Supported"), ("zh-Hans", "添加账号", "支持")]
)
async def test_ha_loads_account_entry_and_capability_translations(hass, language, name, on):
    result = await async_get_translations(hass, language, "config", {DOMAIN})
    assert result["component.ninebot.config.initiate_flow.user"] == name
    result = await async_get_translations(hass, language, "entity", {DOMAIN})
    assert result["component.ninebot.entity.binary_sensor.cycle_support.state.on"] == on


def test_public_configuration_is_password_only_and_hides_backend_names():
    for path in (DIRECTORY / "translations").glob("*.json"):
        content = json.loads(path.read_text())
        for name in ("user", "reauth_confirm", "reconfigure"):
            step = content["config"]["step"][name]
            assert set(step["data"]) == {"account", "password"}, path.name
        assert "ninecli" not in json.dumps({k: content[k] for k in ("config", "options")}).lower()
        step = content["options"]["step"]["init"]
        assert list(step["data"])[-2:] == ["renew_credentials_once", "debug_mode"]
        assert "{renewal_cycle_days}" in step["data_description"]["renewal_profile"]
        for key in ("credential_expires", "renewal_next", "renewal_automatic", "renewal_manual"):
            assert f"{{{key}}}" in step["data_description"]["renewal_profile"]
        assert set(content["selector"]["renewal_result"]["options"]) == {
            *RenewalResult,
            "next_request",
        }
        assert step["data_description"]["renew_credentials_once"]
        labels = content["selector"]["renewal_profile"]["options"]
        for profile, seconds in RENEWAL_WINDOWS.items():
            assert str(round(seconds / 86400)) in labels[profile]
        assert "enable_estimation" not in step["data"]
