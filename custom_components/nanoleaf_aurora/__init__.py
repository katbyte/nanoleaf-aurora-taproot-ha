"""Nanoleaf Aurora Light Panels (NL22), built on Home Assistant's own Nanoleaf integration.

That one pairs with a controller and has its light. This adds what taproot does to the same device: scenes backed up, copied and restored, a
scene editor, firmware, the controller's settings, and its own card.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url, async_register_built_in_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, SOURCE_INTEGRATION_DISCOVERY, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv, device_registry as dr, discovery_flow, entity_registry as er, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.typing import ConfigType
from homeassistant.util.hass_dict import HassKey

from .api import Client
from .const import CARD_FILE, CARD_URL, CONF_ICON_GIVEN, CORE_DOMAIN, DOMAIN, ICON, PAGE_ELEMENT, PAGE_PATH, PAGE_TITLE, SIGNAL_CONTROLLERS
from .coordinator import AuroraConfigEntry, AuroraCoordinator, core_controller, core_controllers
from .services import async_setup_services
from .websocket import async_setup_websocket

PLATFORMS = [Platform.BUTTON, Platform.EVENT, Platform.NUMBER, Platform.SELECT, Platform.SWITCH, Platform.UPDATE]


@dataclass
class Following:
    """What is remembered of the Nanoleaf integration, to act on a change once."""

    # what each of this integration's controllers was last set up with there: its device, address and pairing, or None when it had none
    tried: dict[str, tuple[str, str, str] | None] = field(default_factory=dict)
    # the Auroras it has that were offered to be added here
    offered: set[str] = field(default_factory=set)


FOLLOWING: HassKey[Following] = HassKey(DOMAIN)

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

FRONTEND = Path(__file__).parent / "frontend"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """The actions, what the card reads, and the card itself, served from here so there is nothing else to install."""
    async_setup_services(hass)
    async_setup_websocket(hass)

    # everything here follows the Nanoleaf integration: a controller it takes on, lets go, or pairs with again
    hass.data[FOLLOWING] = Following()
    follow = _follow_core(hass)
    hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, follow)
    async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, follow)
    follow()

    card = FRONTEND / CARD_FILE
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(card), cache_headers=False)])

    # every dashboard loads it, so the card is there to pick without adding it as a resource. Its address carries a fingerprint of the card, so
    # a browser fetches it again whenever it changes, not only when the version does.
    if "frontend" in hass.config.components:
        script = f"{CARD_URL}?v={await hass.async_add_executor_job(card_stamp)}"
        add_extra_js_url(hass, script)

        # a page of its own with every controller's card, so the panels and the scene editor are there with no dashboard to set up
        async_register_built_in_panel(hass, component_name="custom", sidebar_title=PAGE_TITLE, sidebar_icon="mdi:triangle-outline", frontend_url_path=PAGE_PATH, config={"_panel_custom": {"name": PAGE_ELEMENT, "embed_iframe": False, "trust_external": False, "module_url": script}})

    return True


def card_stamp() -> str:
    """A short fingerprint of the card, which changes whenever the card does."""
    return hashlib.sha256((FRONTEND / CARD_FILE).read_bytes()).hexdigest()[:12]


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry) -> bool:
    serial = entry.unique_id or ""
    issue = f"needs_nanoleaf_{entry.entry_id}"
    core = core_controller(hass, serial)
    hass.data[FOLLOWING].tried[entry.entry_id] = core.key if core else None

    # there is nothing to build on until the Nanoleaf integration has the controller: this is set up by itself when it does
    if core is None:
        ir.async_create_issue(hass, DOMAIN, issue, is_fixable=False, severity=ir.IssueSeverity.ERROR, translation_key="needs_nanoleaf", translation_placeholders={"name": entry.title})
        raise ConfigEntryNotReady(translation_domain=DOMAIN, translation_key="needs_nanoleaf", translation_placeholders={"name": entry.title})
    ir.async_delete_issue(hass, DOMAIN, issue)

    client = Client(async_get_clientsession(hass), core.host, core.token)
    coordinator = AuroraCoordinator(hass, entry, client, core)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    _hand_over(hass, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _leave_own_device(hass, coordinator)
    _give_icon(hass, entry)
    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _when_their_light_comes(hass, coordinator)))

    coordinator.start_listening()
    entry.async_on_unload(coordinator.async_add_listener(_follow_firmware(hass, coordinator)))
    # earlier versions warned that both integrations had the controller
    ir.async_delete_issue(hass, DOMAIN, f"core_nanoleaf_{entry.entry_id}")
    async_dispatcher_send(hass, SIGNAL_CONTROLLERS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: AuroraConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        # the card follows the controllers that are loaded: tell it after this one has gone from that list
        hass.loop.call_soon(async_dispatcher_send, hass, SIGNAL_CONTROLLERS)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: AuroraConfigEntry) -> None:
    """Takes back what was left with the Nanoleaf integration: the icon on its light, which is drawn by this one's script."""
    ir.async_delete_issue(hass, DOMAIN, f"needs_nanoleaf_{entry.entry_id}")
    if FOLLOWING in hass.data:
        hass.data[FOLLOWING].tried.pop(entry.entry_id, None)

    entities = er.async_get(hass)
    light = entities.async_get(_core_entity(hass, "light", entry.unique_id or "") or "")
    if light is not None and light.icon == ICON:
        entities.async_update_entity(light.entity_id, icon=None)


def _follow_core(hass: HomeAssistant) -> Callable[..., None]:
    """Sets a controller up again when the Nanoleaf integration takes it on, lets it go or pairs with it again, and offers each Aurora it gains."""

    @callback
    def changed(*_: object) -> None:
        following = hass.data[FOLLOWING]
        ours = hass.config_entries.async_entries(DOMAIN, include_ignore=True)
        for entry in ours:
            core = core_controller(hass, entry.unique_id or "")
            now = core.key if core else None
            if entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY) and entry.entry_id in following.tried and following.tried[entry.entry_id] != now:
                # said once: what follows the first of a burst of changes sees it as already tried
                following.tried[entry.entry_id] = now
                hass.config_entries.async_schedule_reload(entry.entry_id)

        for serial in core_controllers(hass).keys() - {entry.unique_id for entry in ours} - following.offered:
            following.offered.add(serial)
            discovery_flow.async_create_flow(hass, DOMAIN, context={"source": SOURCE_INTEGRATION_DISCOVERY}, data={"serial": serial})

    return changed


def _follow_firmware(hass: HomeAssistant, coordinator: AuroraCoordinator) -> CALLBACK_TYPE:
    """Keeps the device's firmware version as the controller says, after an upgrade: the Nanoleaf integration reads it only when it starts."""

    @callback
    def check() -> None:
        registry = dr.async_get(hass)
        device = registry.async_get(coordinator.core.device.id)
        version = coordinator.data.info.get("firmwareVersion") if coordinator.data else None
        if isinstance(device, dr.DeviceEntry) and version and device.sw_version != version:
            registry.async_update_device(device.id, sw_version=version)

    return check


@callback
def _core_entity(hass: HomeAssistant, domain: str, serial: str) -> str | None:
    """The Nanoleaf integration's light or flash button for a controller."""
    return er.async_get(hass).async_get_entity_id(domain, CORE_DOMAIN, f"{serial}_identify" if domain == "button" else serial)


def _when_their_light_comes(hass: HomeAssistant, coordinator: AuroraCoordinator) -> Callable[[Event[er.EventEntityRegistryUpdatedData]], None]:
    """Hands over to the Nanoleaf integration's light when it turns up after this was set up, as it can while that integration is starting."""

    @callback
    def created(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        if event.data["action"] == "create" and event.data["entity_id"] == _core_entity(hass, "light", coordinator.serial):
            _hand_over(hass, coordinator)
            _give_icon(hass, coordinator.config_entry)

    return created


@callback
def _hand_over(hass: HomeAssistant, coordinator: AuroraCoordinator) -> None:
    """Tidies what a version that was a light itself left behind, so the Nanoleaf integration's light takes over where this one's was."""
    entities = er.async_get(hass)
    entry_id = coordinator.config_entry.entry_id
    serial = coordinator.serial

    button = entities.async_get(entities.async_get_entity_id("button", DOMAIN, f"{serial}_identify") or "")
    if button is not None and button.config_entry_id == entry_id:
        entities.async_remove(button.entity_id)

    # a light that was in use hands on its entity id, so the dashboards and automations that name it go on working. It waits for their light
    light = entities.async_get(entities.async_get_entity_id("light", DOMAIN, serial) or "")
    theirs = _core_entity(hass, "light", serial)
    if light is not None and light.config_entry_id == entry_id and (theirs or light.disabled_by is not None):
        entities.async_remove(light.entity_id)
        if theirs and light.disabled_by is None:
            try:
                entities.async_update_entity(theirs, new_entity_id=light.entity_id)
            except ValueError as err:
                _LOGGER.warning("%s could not take the entity id %s: %s", theirs, light.entity_id, err)

    # switched off with a device they are no longer on
    for entity in er.async_entries_for_config_entry(entities, entry_id):
        if entity.disabled_by is er.RegistryEntryDisabler.DEVICE:
            entities.async_update_entity(entity.entity_id, device_id=coordinator.core.device.id, disabled_by=None)


@callback
def _leave_own_device(hass: HomeAssistant, coordinator: AuroraCoordinator) -> None:
    """Takes away the device a controller had of its own in earlier versions, once its entities are on the Nanoleaf integration's."""
    devices = dr.async_get(hass)
    own = devices.async_get_device_by_identifier((DOMAIN, coordinator.serial), coordinator.config_entry.entry_id)
    theirs = devices.async_get(coordinator.core.device.id)
    if own is None or not isinstance(theirs, dr.DeviceEntry):
        return

    # the name and area it was given here go with it, where theirs has not been given its own
    name = own.name_by_user or own.name
    devices.async_update_device(theirs.id, name_by_user=theirs.name_by_user or (name if name != theirs.name else None), area_id=theirs.area_id or own.area_id)

    # an entity left on the device would be deleted with it
    entities = er.async_get(hass)
    for entity in er.async_entries_for_device(entities, own.id, include_disabled_entities=True):
        entities.async_update_entity(entity.entity_id, device_id=theirs.id)
    devices.async_remove_device(own.id)


@callback
def _give_icon(hass: HomeAssistant, entry: AuroraConfigEntry) -> None:
    """Gives the Nanoleaf integration's light the triangle of panels, once: an icon picked for it, then or later, is left alone."""
    entities = er.async_get(hass)
    light = entities.async_get(_core_entity(hass, "light", entry.unique_id or "") or "")
    if light is None or entry.data.get(CONF_ICON_GIVEN):
        return

    if light.icon is None:
        entities.async_update_entity(light.entity_id, icon=ICON)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_ICON_GIVEN: True})
