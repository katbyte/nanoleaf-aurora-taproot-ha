"""Nanoleaf Aurora Light Panels (NL22), with everything taproot does: scenes backed up, copied and restored, firmware, and its own card."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url, async_register_built_in_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_HOST, CONF_TOKEN, Platform
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import Client
from .const import CARD_FILE, CARD_URL, DOMAIN, PAGE_ELEMENT, PAGE_PATH, PAGE_TITLE, SIGNAL_CONTROLLERS
from .coordinator import AuroraConfigEntry, AuroraCoordinator, core_device
from .services import async_setup_services
from .websocket import async_setup_websocket

PLATFORMS = [Platform.BUTTON, Platform.EVENT, Platform.LIGHT, Platform.NUMBER, Platform.SELECT, Platform.SWITCH, Platform.UPDATE]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

FRONTEND = Path(__file__).parent / "frontend"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """The actions, what the card reads, and the card itself, served from here so there is nothing else to install."""
    async_setup_services(hass)
    async_setup_websocket(hass)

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
    client = Client(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_TOKEN])
    coordinator = AuroraCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # a controller the Nanoleaf integration also has keeps that integration's device and light, and this one adds to them
    coordinator.core_device = core_device(hass, coordinator.serial)
    _back_on(hass, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _leave_own_device(hass, coordinator)
    entry.async_on_unload(hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, _follow_core(hass, coordinator)))

    coordinator.start_listening()
    entry.async_on_unload(coordinator.async_add_listener(_follow_firmware(hass, coordinator)))
    entry.async_on_unload(entry.add_update_listener(_options_changed))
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


def _follow_firmware(hass: HomeAssistant, coordinator: AuroraCoordinator) -> CALLBACK_TYPE:
    """Keeps the device's firmware version as the controller says, after an upgrade."""

    @callback
    def check() -> None:
        registry = dr.async_get(hass)
        device = registry.async_get_device_by_identifier((DOMAIN, coordinator.serial), coordinator.config_entry.entry_id)
        version = coordinator.data.info.get("firmwareVersion") if coordinator.data else None
        if device is not None and version and device.sw_version != version:
            registry.async_update_device(device.id, sw_version=version)

    return check


async def _options_changed(hass: HomeAssistant, entry: AuroraConfigEntry) -> None:
    """Shows a changed option at once: the entities say again what they are."""
    entry.runtime_data.async_update_listeners()


@callback
def _back_on(hass: HomeAssistant, coordinator: AuroraCoordinator) -> None:
    """Switches back on what was off only because of the Nanoleaf integration, once a controller is no longer beside it."""
    if coordinator.core_device is not None:
        return

    own = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, coordinator.serial), coordinator.config_entry.entry_id)
    entities = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(entities, coordinator.config_entry.entry_id):
        # the light and flash button, off from the start beside the Nanoleaf integration's own: alone, they are the only ones
        if entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION:
            entities.async_update_entity(entity.entity_id, disabled_by=None)

        # switched off with the Nanoleaf integration's device. One switched off with this controller's own device stays off: that was asked for
        elif entity.disabled_by is er.RegistryEntryDisabler.DEVICE and (own is None or entity.device_id != own.id):
            entities.async_update_entity(entity.entity_id, device_id=None, disabled_by=None)


@callback
def _leave_own_device(hass: HomeAssistant, coordinator: AuroraCoordinator) -> None:
    """Takes away the device a controller had of its own, once its entities are on the Nanoleaf integration's."""
    shared = coordinator.core_device
    devices = dr.async_get(hass)
    own = devices.async_get_device_by_identifier((DOMAIN, coordinator.serial), coordinator.config_entry.entry_id)
    if shared is None or own is None:
        return

    # an entity left on the device would be deleted with it
    entities = er.async_get(hass)
    for entity in er.async_entries_for_device(entities, own.id, include_disabled_entities=True):
        entities.async_update_entity(entity.entity_id, device_id=shared.id)
    devices.async_remove_device(own.id)


def _follow_core(hass: HomeAssistant, coordinator: AuroraCoordinator) -> Callable[[Event[dr.EventDeviceRegistryUpdatedData]], None]:
    """Sets a controller up again when the Nanoleaf integration takes it on or lets it go, so its entities move to the right device."""
    moving = False

    @callback
    def changed(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        nonlocal moving
        was = coordinator.core_device
        now = core_device(hass, coordinator.serial)
        if moving or (was.id if was else None) == (now.id if now else None):
            return

        moving = True
        hass.config_entries.async_schedule_reload(coordinator.config_entry.entry_id)

    return changed
