"""The integration set up in Home Assistant, against the fake controller."""

from __future__ import annotations

import asyncio
import hashlib
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora import FRONTEND
from custom_components.nanoleaf_aurora.const import CARD_FILE, CARD_URL, PAGE_ELEMENT, PAGE_PATH
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import entry_for
from .fake import FakeController

SCENE = "select.main_top_leaf_scene"


async def test_setup_and_unload(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    assert setup.state is ConfigEntryState.LOADED
    state = hass.states.get(SCENE)
    assert state.state == fake.selected
    assert state.attributes["options"] == fake.names()

    # the light and the button that flashes the panels are the Nanoleaf integration's: this has neither
    mine = er.async_entries_for_config_entry(er.async_get(hass), setup.entry_id)
    assert sorted({e.domain for e in mine}) == ["button", "event", "number", "select", "switch", "update"]
    assert [e.unique_id for e in mine if e.domain == "button"] == ["S00000A0000_backup"]

    assert await hass.config_entries.async_unload(setup.entry_id)
    assert setup.state is ConfigEntryState.NOT_LOADED


async def test_changes_at_the_controller_arrive_without_polling(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    await asyncio.wait_for(fake.listening.wait(), 5)
    fake.emit(1, 2, 10)
    fake.emit(3, 1, "Forest")
    for _ in range(100):
        await hass.async_block_till_done()
        if hass.states.get(SCENE).state == "Forest":
            break
        await asyncio.sleep(0.01)
    assert hass.states.get(SCENE).state == "Forest"
    assert setup.runtime_data.data.value("brightness") == 10
    assert hass.states.get("event.main_top_leaf_changes").attributes["event_type"] == "scene"


async def test_orientation_and_settings(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    await hass.services.async_call("number", "set_value", {"entity_id": "number.main_top_leaf_orientation", "value": 90}, blocking=True)
    assert fake.orientation["value"] == 90
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.main_top_leaf_controller_buttons"}, blocking=True)
    assert fake.buttons is False
    assert hass.states.get("switch.main_top_leaf_controller_buttons").state == "off"


async def test_a_scene_is_picked_from_the_device_page(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    other = next(name for name in fake.names() if name != fake.selected)
    fake.state["on"]["value"] = False
    await setup.runtime_data.async_refresh()
    await hass.services.async_call("select", "select_option", {"entity_id": SCENE, "option": other}, blocking=True)
    await hass.async_block_till_done()
    assert fake.selected == other
    assert fake.state["on"]["value"] is True
    assert hass.states.get(SCENE).state == other

    # the scene playing is not started over
    before = len(fake.writes())
    await hass.services.async_call("select", "select_option", {"entity_id": SCENE, "option": other}, blocking=True)
    assert fake.writes()[before:] == []

    # one colour is no scene
    fake.state["colorMode"] = "hs"
    await setup.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(SCENE).state == "unknown"


async def test_firmware(hass: HomeAssistant, fake: FakeController) -> None:
    fake.set_firmware_upgrade(True, "5.3.2")
    entry = entry_for(hass, fake)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    state = hass.states.get("update.main_top_leaf_firmware")
    assert state.state == "on"
    assert state.attributes["latest_version"] == "5.3.2"
    await hass.services.async_call("update", "install", {"entity_id": "update.main_top_leaf_firmware"}, blocking=True)
    assert fake.triggered == 1
    assert hass.states.get("update.main_top_leaf_firmware").attributes["in_progress"] is True
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_firmware_unknown_when_the_cloud_has_not_answered(hass: HomeAssistant, setup: MockConfigEntry) -> None:
    state = hass.states.get("update.main_top_leaf_firmware")
    assert state.state == "unknown"


async def test_the_card_address_changes_with_the_card(hass: HomeAssistant, fake: FakeController) -> None:
    hass.config.components.add("frontend")
    with patch("custom_components.nanoleaf_aurora.add_extra_js_url") as added:
        entry = entry_for(hass, fake)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    stamp = hashlib.sha256((FRONTEND / CARD_FILE).read_bytes()).hexdigest()[:12]
    added.assert_called_once_with(hass, f"{CARD_URL}?v={stamp}")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_page_of_its_own(hass: HomeAssistant, fake: FakeController) -> None:
    hass.config.components.add("frontend")
    with patch("custom_components.nanoleaf_aurora.add_extra_js_url"):
        entry = entry_for(hass, fake)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    # the page is drawn by the card's own script
    page = hass.data[DATA_PANELS][PAGE_PATH].config["_panel_custom"]
    assert page["name"] == PAGE_ELEMENT
    assert page["module_url"].startswith(f"{CARD_URL}?v=")

    assert await hass.config_entries.async_unload(entry.entry_id)
