"""Built on Home Assistant's own Nanoleaf integration: that one pairs with a controller and has its light, and this adds to its device."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora.const import CONF_ICON_GIVEN, CORE_DOMAIN, DOMAIN, ICON
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir

from .conftest import core_has, entry_for, their_light
from .fake import FakeController

SERIAL = "S00000A0000"
SCENE = "select.main_top_leaf_scene"


async def set_up(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
    entry.add_to_hass(hass)
    done = await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return done


def alone(hass: HomeAssistant) -> MockConfigEntry:
    """This integration for a controller the Nanoleaf integration does not have."""
    return MockConfigEntry(domain=DOMAIN, title="Main top leaf", unique_id=SERIAL, data={})


def ours(hass: HomeAssistant, domain: str, key: str) -> er.RegistryEntry | None:
    """One of this integration's entities, by what it is."""
    entities = er.async_get(hass)
    return entities.async_get(entities.async_get_entity_id(domain, DOMAIN, f"{SERIAL}_{key}" if key else SERIAL) or "")


def needs_nanoleaf(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
    """Whether Home Assistant is saying the controller needs the Nanoleaf integration."""
    return ir.async_get(hass).async_get_issue(DOMAIN, f"needs_nanoleaf_{entry.entry_id}") is not None


async def test_it_adds_to_the_nanoleaf_integration(hass: HomeAssistant, fake: FakeController, hass_ws_client) -> None:
    entry = entry_for(hass, fake)
    assert await set_up(hass, entry)
    device = entry.runtime_data.core.device
    light = their_light(hass, device)

    # one page for the controller: theirs, with ours on it, and no device of its own
    assert dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id) == []
    for domain, key in (("select", "scene"), ("number", "orientation"), ("update", "firmware"), ("event", "changes"), ("button", "backup")):
        assert ours(hass, domain, key).device_id == device.id, key

    # their light is the light, with the triangle of panels for its icon
    assert ours(hass, "light", "") is None
    assert ours(hass, "button", "identify") is None
    assert er.async_get(hass).async_get(light).icon == ICON

    # what this adds works with their pairing
    other = next(name for name in fake.names() if name != fake.selected)
    await hass.services.async_call("select", "select_option", {"entity_id": SCENE, "option": other}, blocking=True)
    assert fake.selected == other

    # an action takes the one device there is
    out = await hass.services.async_call(DOMAIN, "backup", {"device_id": [device.id]}, blocking=True, return_response=True)
    assert out["backups"][0]["scenes"] == len(fake.names())

    # and the card is told to use their light and their button
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    view = (await ws.receive_json())["event"]["controllers"][0]
    assert view["device_id"] == device.id
    assert view["entities"]["light"] == light
    assert view["entities"]["identify"] == "button.main_top_leaf_identify"
    assert view["entities"]["scene"] == SCENE

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_it_waits_for_the_nanoleaf_integration(hass: HomeAssistant, fake: FakeController) -> None:
    entry = alone(hass)
    assert not await set_up(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert needs_nanoleaf(hass, entry)

    # it takes the controller on: this starts by itself
    core_has(hass, fake)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert not needs_nanoleaf(hass, entry)
    assert hass.states.get(SCENE).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_it_stops_when_the_nanoleaf_integration_lets_go(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(hass, fake)
    assert await set_up(hass, entry)

    dr.async_get(hass).async_remove_device(entry.runtime_data.core.device.id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert needs_nanoleaf(hass, entry)
    assert hass.states.get(SCENE).state == "unavailable"

    # and comes back, on the new device, as it was
    device = core_has(hass, fake)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert ours(hass, "select", "scene").entity_id == SCENE
    assert ours(hass, "select", "scene").device_id == device.id
    assert hass.states.get(SCENE).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_nanoleaf_integration_switched_off_does_not_count(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(hass, fake)
    assert await set_up(hass, entry)
    device = entry.runtime_data.core.device

    dr.async_get(hass).async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY

    # back on, everything of this one's is back on with it
    dr.async_get(hass).async_update_device(device.id, disabled_by=None)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert ours(hass, "select", "scene").disabled_by is None
    assert hass.states.get(SCENE).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_new_pairing_is_picked_up(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(hass, fake)
    assert await set_up(hass, entry)
    theirs = hass.config_entries.async_entries(CORE_DOMAIN)[0]

    # the controller forgets the pairing: this waits, and never asks for one itself
    fake.tokens.clear()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(SCENE).state == "unavailable"
    assert hass.config_entries.flow.async_progress_by_handler(DOMAIN) == []

    # the Nanoleaf integration pairs again
    hass.config_entries.async_update_entry(theirs, data={CONF_HOST: fake.host, CONF_TOKEN: fake.token()})
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get(SCENE).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_controller_that_does_not_answer_is_not_asked_in_a_loop(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(hass, fake)
    fake.tokens.clear()
    assert not await set_up(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    before = len(fake.requests)

    # nothing about the Nanoleaf integration changed, so nothing is tried again until Home Assistant's own next try
    await hass.async_block_till_done()
    assert len(fake.requests) == before
    assert not needs_nanoleaf(hass, entry)


async def test_it_takes_over_from_a_version_that_was_a_light_itself(hass: HomeAssistant, fake: FakeController) -> None:
    # as an earlier version left it: its own device, its own light and flash button, in use
    entry = MockConfigEntry(domain=DOMAIN, title="Main top leaf", unique_id=SERIAL, data={CONF_HOST: fake.host, CONF_TOKEN: fake.token(), "device_name": fake.info["name"]})
    entry.add_to_hass(hass)
    own = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, SERIAL)}, name="Main top leaf")
    dr.async_get(hass).async_update_device(own.id, area_id="living_room")
    entities = er.async_get(hass)
    entities.async_get_or_create("light", DOMAIN, SERIAL, config_entry=entry, device_id=own.id, suggested_object_id="main_top_leaf")
    entities.async_get_or_create("button", DOMAIN, f"{SERIAL}_identify", config_entry=entry, device_id=own.id, suggested_object_id="main_top_leaf_identify")
    entities.async_get_or_create("select", DOMAIN, f"{SERIAL}_scene", config_entry=entry, device_id=own.id, suggested_object_id="main_top_leaf_scene")

    # the Nanoleaf integration is added for the controller: its light gets a second-best entity id
    device = core_has(hass, fake, "Light Panels 00:00:00")
    their_light(hass, device)
    er.async_get(hass).async_update_entity("light.light_panels_00_00_00", new_entity_id="light.main_top_leaf_2")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # their light takes over the entity id dashboards and automations name, and this one's own are gone
    assert ours(hass, "light", "") is None
    assert ours(hass, "button", "identify") is None
    assert their_light(hass, device) == "light.main_top_leaf"
    assert dr.async_get(hass).async_get(own.id) is None

    # and their device the name and area this one's had
    device = dr.async_get(hass).async_get(device.id)
    assert (device.name_by_user, device.area_id) == ("Main top leaf", "living_room")
    assert ours(hass, "select", "scene").entity_id == SCENE
    assert ours(hass, "select", "scene").device_id == device.id
    assert hass.states.get(SCENE).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_light_that_was_switched_off_hands_nothing_on(hass: HomeAssistant, fake: FakeController) -> None:
    device = core_has(hass, fake)
    entry = MockConfigEntry(domain=DOMAIN, title="Main top leaf", unique_id=SERIAL, data={})
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("light", DOMAIN, SERIAL, config_entry=entry, device_id=device.id, suggested_object_id="main_top_leaf_2", disabled_by=er.RegistryEntryDisabler.INTEGRATION)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert ours(hass, "light", "") is None
    assert their_light(hass, device) == "light.main_top_leaf"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_taking_over_waits_for_their_light(hass: HomeAssistant, fake: FakeController) -> None:
    # the Nanoleaf integration is still starting: its device is there, its light is not yet
    device = core_has(hass, fake, light=False)
    entry = MockConfigEntry(domain=DOMAIN, title="Main top leaf", unique_id=SERIAL, data={})
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("light", DOMAIN, SERIAL, config_entry=entry, suggested_object_id="main_top_leaf")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert ours(hass, "light", "").entity_id == "light.main_top_leaf"

    assert their_light(hass, device) == "light.main_top_leaf_2"
    await hass.async_block_till_done()
    assert ours(hass, "light", "") is None
    assert their_light(hass, device) == "light.main_top_leaf"
    assert er.async_get(hass).async_get("light.main_top_leaf").icon == ICON

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_icon_is_given_once_and_taken_back(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(hass, fake)
    assert await set_up(hass, entry)
    entities = er.async_get(hass)
    light = their_light(hass, entry.runtime_data.core.device)
    assert entities.async_get(light).icon == ICON
    assert entry.data[CONF_ICON_GIVEN] is True

    # one picked instead is left alone, and so is none at all
    for picked in ("mdi:triangle", None):
        entities.async_update_entity(light, icon=picked)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entities.async_get(light).icon == picked

    # removed, this takes its icon with it: nothing else can draw it
    entities.async_update_entity(light, icon=ICON)
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert entities.async_get(light).icon is None
