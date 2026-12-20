"""The action definitions, their text, and the English translation agree, as Home Assistant's checks want."""

from __future__ import annotations

import json
from pathlib import Path
import re

from homeassistant.util.yaml import load_yaml

HERE = Path(__file__).parent.parent / "custom_components" / "nanoleaf_aurora"
STRINGS = json.loads((HERE / "strings.json").read_text())


def test_the_translation_is_the_strings() -> None:
    assert json.loads((HERE / "translations" / "en.json").read_text()) == STRINGS


def test_every_action_and_field_has_text() -> None:
    services = load_yaml(HERE / "services.yaml")
    assert set(services) == set(STRINGS["services"])
    for name, service in services.items():
        text = STRINGS["services"][name]
        assert text["name"]
        assert text["description"]
        assert set(service["fields"]) == set(text["fields"]), name


def test_every_error_has_text() -> None:
    used = set()
    for source in HERE.glob("*.py"):
        used |= set(re.findall(r'translation_key="([a-z_]+)"', source.read_text()))
        used |= set(re.findall(r'_error\("([a-z_]+)"', source.read_text()))
    known = set(STRINGS["exceptions"]) | set(STRINGS["issues"]) | {"panels", "backup", "orientation", "buttons", "fade", "recovery", "rhythm_source", "changes"}
    assert used <= known, used - known


def test_every_icon_is_for_something_that_exists() -> None:
    icons = json.loads((HERE / "icons.json").read_text())
    assert set(icons["services"]) == set(STRINGS["services"])
    for platform, keys in icons["entity"].items():
        assert set(keys) <= set(STRINGS["entity"][platform]), platform
