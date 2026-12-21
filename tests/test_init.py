"""The integration set up in Home Assistant, against the fake controller."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import hashlib
from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.nanoleaf_aurora import FRONTEND
from custom_components.nanoleaf_aurora.const import CARD_FILE, CARD_URL, PAGE_ELEMENT, PAGE_PATH
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_EFFECT, ATTR_EFFECT_LIST, ATTR_HS_COLOR, ATTR_TRANSITION
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .conftest import entry_for
from .fake import FakeController

LIGHT = "light.main_top_leaf"


async def test_setup_and_unload(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    assert setup.state is ConfigEntryState.LOADED
    state = hass.states.get(LIGHT)
    assert state is not None
    assert state.attributes[ATTR_EFFECT] == fake.selected
    assert state.attributes[ATTR_EFFECT_LIST] == fake.names()
    assert state.attributes[ATTR_BRIGHTNESS] == round(fake.state["brightness"]["value"] * 255 / 100)

    assert await hass.config_entries.async_unload(setup.entry_id)
    assert setup.state is ConfigEntryState.NOT_LOADED


async def test_light(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, ATTR_EFFECT: "Forest", ATTR_BRIGHTNESS: 255}, blocking=True)
    assert fake.selected == "Forest"
    assert fake.state["brightness"]["value"] == 100

    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    assert fake.state["on"]["value"] is False
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == "off"

    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "hs_color": (120, 50)}, blocking=True)
    assert fake.state["on"]["value"] is True
    assert (fake.state["hue"]["value"], fake.state["sat"]["value"]) == (120, 50)
    assert fake.state["colorMode"] == "hs"


async def test_fade_off_turns_off_at_the_end(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT, ATTR_TRANSITION: 5}, blocking=True)
    assert fake.state["brightness"]["value"] == 0
    assert fake.state["on"]["value"] is True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert fake.state["on"]["value"] is False


async def test_changes_at_the_controller_arrive_without_polling(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    await asyncio.wait_for(fake.listening.wait(), 5)
    fake.emit(1, 2, 10)
    fake.emit(3, 1, "Forest")
    for _ in range(100):
        await hass.async_block_till_done()
        if hass.states.get(LIGHT).attributes[ATTR_EFFECT] == "Forest":
            break
        await asyncio.sleep(0.01)
    state = hass.states.get(LIGHT)
    assert state.attributes[ATTR_EFFECT] == "Forest"
    assert state.attributes[ATTR_BRIGHTNESS] == round(10 * 255 / 100)
    assert hass.states.get("event.main_top_leaf_changes").attributes["event_type"] == "scene"


async def test_orientation_and_settings(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    await hass.services.async_call("number", "set_value", {"entity_id": "number.main_top_leaf_orientation", "value": 90}, blocking=True)
    assert fake.orientation["value"] == 90
    await hass.services.async_call("switch", "turn_off", {"entity_id": "switch.main_top_leaf_controller_buttons"}, blocking=True)
    assert fake.buttons is False
    assert hass.states.get("switch.main_top_leaf_controller_buttons").state == "off"
    await hass.services.async_call("button", "press", {"entity_id": "button.main_top_leaf_identify"}, blocking=True)
    assert [r.path for r in fake.writes()][-1] == "/identify"


async def test_a_scene_is_picked_from_the_device_page(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    scene = "select.main_top_leaf_scene"
    state = hass.states.get(scene)
    assert state.attributes["options"] == fake.names()
    assert state.state == fake.selected

    other = next(name for name in fake.names() if name != fake.selected)
    await hass.services.async_call("light", "turn_off", {"entity_id": LIGHT}, blocking=True)
    await hass.services.async_call("select", "select_option", {"entity_id": scene, "option": other}, blocking=True)
    await hass.async_block_till_done()
    assert fake.selected == other
    assert fake.state["on"]["value"] is True
    assert hass.states.get(scene).state == other
    assert hass.states.get(LIGHT).attributes[ATTR_EFFECT] == other

    # the scene playing is not started over
    before = len(fake.writes())
    await hass.services.async_call("select", "select_option", {"entity_id": scene, "option": other}, blocking=True)
    assert fake.writes()[before:] == []

    # one colour is no scene
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "hs_color": (120, 50)}, blocking=True)
    await setup.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(scene).state == "unknown"


async def test_firmware(hass: HomeAssistant, fake: FakeController) -> None:
    fake.set_firmware_upgrade(True, "5.3.2")
    entry = entry_for(fake)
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


async def test_wrong_token_asks_to_connect_again(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(fake)
    fake.tokens.clear()
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress())


async def test_the_card_address_changes_with_the_card(hass: HomeAssistant, fake: FakeController) -> None:
    hass.config.components.add("frontend")
    with patch("custom_components.nanoleaf_aurora.add_extra_js_url") as added:
        entry = entry_for(fake)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    stamp = hashlib.sha256((FRONTEND / CARD_FILE).read_bytes()).hexdigest()[:12]
    added.assert_called_once_with(hass, f"{CARD_URL}?v={stamp}")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_page_of_its_own_and_a_link_to_it(hass: HomeAssistant, fake: FakeController) -> None:
    hass.config.components.add("frontend")
    with patch("custom_components.nanoleaf_aurora.add_extra_js_url"):
        entry = entry_for(fake)
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    # the page is drawn by the card's own script
    page = hass.data[DATA_PANELS][PAGE_PATH].config["_panel_custom"]
    assert page["name"] == PAGE_ELEMENT
    assert page["module_url"].startswith(f"{CARD_URL}?v=")

    # and the device page's Visit link opens it at this controller
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    assert device.configuration_url == f"homeassistant://{PAGE_PATH}/{entry.entry_id}"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_playing_scene_gives_the_light_its_colour(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    # the controller still says the last single colour, white; the scene's second colour is what it is shown as
    state = hass.states.get(LIGHT)
    assert state.attributes[ATTR_EFFECT] == "kt Northern Lights"
    assert state.attributes[ATTR_HS_COLOR] == (182, 100)

    result = await hass.config_entries.options.async_init(setup.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"scene_colour": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).attributes[ATTR_HS_COLOR] == (0, 0)

    result = await hass.config_entries.options.async_init(setup.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {"scene_colour": True})
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).attributes[ATTR_HS_COLOR] == (182, 100)

    # a single colour is the controller's own
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, "hs_color": (120, 50)}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).attributes[ATTR_HS_COLOR] == (120, 50)


async def test_a_scene_already_playing_is_not_started_over(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    # as a Home Assistant scene sets it: the effect, and the white core reported while it played
    before = len(fake.writes())
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, ATTR_EFFECT: "kt Northern Lights", ATTR_HS_COLOR: (0, 0)}, blocking=True)
    assert [r.path for r in fake.writes()[before:] if r.path.startswith("/effects")] == []
    assert fake.state["colorMode"] == "effect"

    other = next(name for name in fake.names() if name != "kt Northern Lights")
    await hass.services.async_call("light", "turn_on", {"entity_id": LIGHT, ATTR_EFFECT: other, ATTR_HS_COLOR: (0, 0)}, blocking=True)
    assert fake.selected == other
    assert fake.state["colorMode"] == "effect"
