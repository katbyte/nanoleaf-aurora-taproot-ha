"""A controller that Home Assistant's own Nanoleaf integration also has: this one adds to it, on its device, and leaves it its light."""

from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora.const import CORE_DOMAIN, DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import entry_for
from .fake import FakeController

SERIAL = "S00000A0000"


def core_has(hass: HomeAssistant, serial: str = SERIAL, name: str = "Light Panels 53:c3:a0") -> tuple[dr.DeviceEntry, str]:
    """The Nanoleaf integration with the controller, as it leaves it in Home Assistant: its entry, its device, its light and its flash button."""
    entry = MockConfigEntry(domain=CORE_DOMAIN, title=name, unique_id=name)
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(CORE_DOMAIN, serial)}, name=name, manufacturer="Nanoleaf", model="NL22")
    entities = er.async_get(hass)
    light = entities.async_get_or_create("light", CORE_DOMAIN, serial, config_entry=entry, device_id=device.id)
    entities.async_get_or_create("button", CORE_DOMAIN, f"{serial}_identify", config_entry=entry, device_id=device.id)
    return device, light.entity_id


def own_device(hass: HomeAssistant) -> dr.DeviceEntry | None:
    """The device this integration makes for the controller when it has it alone."""
    return next(iter(dr.async_get(hass).async_get_devices(identifiers={(DOMAIN, SERIAL)})), None)


async def set_up(hass: HomeAssistant, fake: FakeController) -> MockConfigEntry:
    entry = entry_for(fake, serial=SERIAL)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def ours(hass: HomeAssistant, domain: str, key: str = "") -> er.RegistryEntry:
    """One of this integration's entities, by what it is."""
    entities = er.async_get(hass)
    entity_id = entities.async_get_entity_id(domain, DOMAIN, f"{SERIAL}_{key}" if key else SERIAL)
    assert entity_id is not None, (domain, key)
    return entities.async_get(entity_id)


async def test_it_adds_to_the_nanoleaf_integration(hass: HomeAssistant, fake: FakeController, hass_ws_client) -> None:
    device, their_light = core_has(hass)
    entry = await set_up(hass, fake)

    # one page for the controller: theirs, with ours on it
    assert own_device(hass) is None
    assert dr.async_get(hass).async_get(device.id).config_entry_id != entry.entry_id
    for domain, key in (("select", "scene"), ("number", "orientation"), ("update", "firmware"), ("event", "changes"), ("button", "backup")):
        assert ours(hass, domain, key).device_id == device.id, key

    # their light is the light, and their flash button the button: ours are there to switch on
    assert ours(hass, "light").disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert ours(hass, "button", "identify").disabled_by is er.RegistryEntryDisabler.INTEGRATION

    # what this integration adds works as it does alone
    scene = ours(hass, "select", "scene").entity_id
    other = next(name for name in fake.names() if name != fake.selected)
    await hass.services.async_call("select", "select_option", {"entity_id": scene, "option": other}, blocking=True)
    assert fake.selected == other

    # an action takes the one device there is
    out = await hass.services.async_call(DOMAIN, "backup", {"device_id": [device.id]}, blocking=True, return_response=True)
    assert out["backups"][0]["scenes"] == len(fake.names())

    # and the card is told to use their light
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    view = (await ws.receive_json())["event"]["controllers"][0]
    assert view["device_id"] == device.id
    assert view["lights"] == [their_light]
    assert view["entities"]["light"] == their_light
    assert view["entities"]["identify"].startswith("button.")
    assert view["entities"]["scene"] == scene

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_alone_it_does_it_all(hass: HomeAssistant, fake: FakeController, hass_ws_client) -> None:
    entry = await set_up(hass, fake)

    device = own_device(hass)
    assert device.config_entry_id == entry.entry_id
    light = ours(hass, "light")
    assert light.device_id == device.id
    assert light.disabled_by is None
    assert ours(hass, "button", "identify").disabled_by is None

    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    view = (await ws.receive_json())["event"]["controllers"][0]
    assert view["device_id"] == device.id
    assert view["lights"] == [light.entity_id]

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_it_moves_when_the_nanoleaf_integration_comes_and_goes(hass: HomeAssistant, fake: FakeController) -> None:
    entry = await set_up(hass, fake)
    light = ours(hass, "light").entity_id
    scene = ours(hass, "select", "scene").entity_id
    assert hass.states.get(light) is not None

    # the Nanoleaf integration takes the controller on: ours moves to its device, and a light already in use stays on
    device, _ = core_has(hass)
    await hass.async_block_till_done()
    assert own_device(hass) is None
    assert ours(hass, "light").entity_id == light
    assert ours(hass, "light").device_id == device.id
    assert ours(hass, "light").disabled_by is None
    assert ours(hass, "select", "scene").device_id == device.id
    assert hass.states.get(light).state == "on"
    assert hass.states.get(scene).state == fake.selected

    # it lets the controller go: ours has a device of its own again, with nothing lost
    dr.async_get(hass).async_remove_device(device.id)
    await hass.async_block_till_done()
    own = own_device(hass)
    assert own is not None
    assert own.config_entry_id == entry.entry_id
    assert ours(hass, "light").device_id == own.id
    assert ours(hass, "select", "scene").entity_id == scene
    assert ours(hass, "select", "scene").device_id == own.id
    assert hass.states.get(light).state == "on"
    assert hass.states.get(scene).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_nanoleaf_integration_switched_off_does_not_count(hass: HomeAssistant, fake: FakeController) -> None:
    device, _ = core_has(hass)
    entry = await set_up(hass, fake)
    scene = ours(hass, "select", "scene").entity_id
    assert ours(hass, "select", "scene").device_id == device.id

    dr.async_get(hass).async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    own = own_device(hass)
    assert own is not None
    assert ours(hass, "select", "scene").device_id == own.id
    assert ours(hass, "select", "scene").disabled_by is None
    assert hass.states.get(scene).state == fake.selected

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_its_own_device_switched_off_stays_off(hass: HomeAssistant, fake: FakeController) -> None:
    entry = await set_up(hass, fake)
    dr.async_get(hass).async_update_device(own_device(hass).id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert ours(hass, "select", "scene").disabled_by is er.RegistryEntryDisabler.DEVICE

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_its_own_light_comes_on_when_the_nanoleaf_integration_goes(hass: HomeAssistant, fake: FakeController) -> None:
    device, _ = core_has(hass)
    entry = await set_up(hass, fake)
    light = ours(hass, "light")
    assert light.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(light.entity_id) is None

    # alone, its light is the only one
    dr.async_get(hass).async_remove_device(device.id)
    await hass.async_block_till_done()
    assert ours(hass, "light").disabled_by is None
    assert ours(hass, "button", "identify").disabled_by is None
    assert ours(hass, "light").device_id == own_device(hass).id
    assert hass.states.get(light.entity_id).state == "on"

    assert await hass.config_entries.async_unload(entry.entry_id)
