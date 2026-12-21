"""Nanoleaf Aurora Light Panels (NL22), with everything taproot does: scenes backed up, copied and restored, firmware, and its own card."""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url, async_register_built_in_panel
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_HOST, CONF_TOKEN, Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import Client
from .const import CARD_FILE, CARD_URL, CONF_DEVICE_NAME, DOMAIN, PAGE_ELEMENT, PAGE_PATH, PAGE_TITLE, SIGNAL_CONTROLLERS
from .coordinator import AuroraConfigEntry, AuroraCoordinator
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

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    coordinator.start_listening()
    entry.async_on_unload(coordinator.async_add_listener(_follow_firmware(hass, coordinator)))
    entry.async_on_unload(entry.add_update_listener(_options_changed))
    _warn_of_core(hass, entry)
    async_dispatcher_send(hass, SIGNAL_CONTROLLERS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: AuroraConfigEntry) -> bool:
    ir.async_delete_issue(hass, DOMAIN, f"core_nanoleaf_{entry.entry_id}")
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
def _warn_of_core(hass: HomeAssistant, entry: AuroraConfigEntry) -> None:
    """Says so when Home Assistant's own Nanoleaf integration also has this controller: both would drive it, and fight."""
    for other in hass.config_entries.async_entries("nanoleaf"):
        same = other.data.get(CONF_HOST) == entry.data[CONF_HOST] or (other.unique_id and other.unique_id == entry.data.get(CONF_DEVICE_NAME))
        if same:
            ir.async_create_issue(hass, DOMAIN, f"core_nanoleaf_{entry.entry_id}", is_fixable=False, severity=ir.IssueSeverity.WARNING, translation_key="core_nanoleaf", translation_placeholders={"ours": entry.title, "theirs": other.title})
            return
