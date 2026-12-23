"""What the card reads: every controller as it draws it, sent again whenever one changes. Writes go through actions and entities."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import probatio

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .backup import list_backups
from .const import CORE_DOMAIN, DOMAIN, SIGNAL_CONTROLLERS
from .coordinator import AuroraCoordinator, backups_root, library_root
from .library import list_scenes


def _coordinators(hass: HomeAssistant) -> list[AuroraCoordinator]:
    return [e.runtime_data for e in hass.config_entries.async_loaded_entries(DOMAIN) if isinstance(getattr(e, "runtime_data", None), AuroraCoordinator)]


def _scene_view(coordinator: AuroraCoordinator, scene: Any) -> dict[str, Any]:
    return {"name": scene.name, "type": scene.anim_type, "kind": scene.plugin_type, "pluginUuid": scene.plugin_uuid, "plugin": coordinator.data.plugin_name(scene.plugin_uuid), "palette": scene.palette, "options": scene.options}


def controller_view(hass: HomeAssistant, coordinator: AuroraCoordinator) -> dict[str, Any]:
    """One controller as the card draws it. It carries no token and no address."""
    entry = coordinator.config_entry
    data = coordinator.data
    registry = er.async_get(hass)
    serial = coordinator.serial
    # one switched off is left out, so the card never opens or presses what is not there
    entities = {e.unique_id.removeprefix(serial).lstrip("_") or "light": e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id) if not e.disabled}
    lights = [entities["light"]] if "light" in entities else []
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, serial), entry.entry_id)

    # beside the Nanoleaf integration the controller is on its device, and its light and flash button stand in for ours when ours are off
    if (shared := coordinator.core_device) is not None:
        device = shared
        for key, domain, unique_id in (("light", "light", serial), ("identify", "button", f"{serial}_identify")):
            theirs = registry.async_get(registry.async_get_entity_id(domain, CORE_DOMAIN, unique_id) or "")
            if theirs is None or theirs.disabled:
                continue
            entities.setdefault(key, theirs.entity_id)
            if key == "light":
                lights.append(theirs.entity_id)

    firmware = data.firmware or {}
    return {
        "entry_id": entry.entry_id,
        "device_id": device.id if device else None,
        "name": entry.title,
        "device": data.info.get("name", ""),
        "model": data.info.get("model", ""),
        "firmware": data.info.get("firmwareVersion", ""),
        "firmware_update": firmware.get("newFirmwareVersion") if firmware.get("firmwareAvailability") else None,
        "upgrading": {"from": coordinator.upgrading["from"], "to": coordinator.upgrading["to"]} if coordinator.upgrading else None,
        "reachable": coordinator.last_update_success,
        "last_heard": coordinator.last_heard.isoformat() if coordinator.last_heard else None,
        "entities": entities,
        "lights": lights,
        "on": bool(data.value("on", False)),
        "brightness": int(data.value("brightness", 0)),
        "colorMode": data.state.get("colorMode", ""),
        "hue": int(data.value("hue", 0)),
        "sat": int(data.value("sat", 0)),
        "ct": int(data.value("ct", 0)),
        "running": data.selected,
        "orientation": data.orientation,
        "layout": data.section("panelLayout", "layout"),
        "scenes": [_scene_view(coordinator, s) for s in data.scenes],
    }


def _views(hass: HomeAssistant, entry_id: str | None) -> list[dict[str, Any]]:
    return [controller_view(hass, c) for c in _coordinators(hass) if c.data is not None and (entry_id is None or c.config_entry.entry_id == entry_id)]


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/subscribe", probatio.Optional("entry_id"): str})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Sends every controller now, and again each time one changes."""
    entry_id = msg.get("entry_id")

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"controllers": _views(hass, entry_id)}))

    removers: list[Callable[[], None]] = []

    @callback
    def follow() -> None:
        """Listens to each controller loaded now; again whenever one is set up or taken down, and says so."""
        while removers:
            removers.pop()()
        removers.extend(c.async_add_listener(send) for c in _coordinators(hass) if entry_id is None or c.config_entry.entry_id == entry_id)

    @callback
    def changed() -> None:
        follow()
        send()

    follow()
    stop_following = async_dispatcher_connect(hass, SIGNAL_CONTROLLERS, changed)

    @callback
    def stop() -> None:
        stop_following()
        while removers:
            removers.pop()()

    connection.subscriptions[msg["id"]] = stop
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/library"})
@websocket_api.async_response
async def ws_library(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The scene library and the backups, for the card's menus and the editor."""
    root = library_root(hass)
    entries = await hass.async_add_executor_job(list_scenes, root)
    backups = await hass.async_add_executor_job(list_backups, backups_root(hass))
    scenes = [{"name": e.name, "builtIn": e.built_in, "scene": e.scene.to_value()} for e in entries]
    connection.send_result(msg["id"], {"scenes": scenes, "backups": backups})


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/plugins", probatio.Required("entry_id"): str})
@callback
def ws_plugins(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The motions a controller has, with the options each takes: what the editor's form is built from."""
    for coordinator in _coordinators(hass):
        if coordinator.config_entry.entry_id == msg["entry_id"] and coordinator.data is not None:
            connection.send_result(msg["id"], {"plugins": coordinator.data.plugins})
            return
    connection.send_error(msg["id"], "not_found", "no such controller")


@websocket_api.websocket_command({probatio.Required("type"): f"{DOMAIN}/scene", probatio.Required("entry_id"): str, probatio.Required("scene"): str})
@callback
def ws_scene(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One of a controller's scenes whole, to edit a copy of."""
    for coordinator in _coordinators(hass):
        if coordinator.config_entry.entry_id == msg["entry_id"] and coordinator.data is not None and (scene := coordinator.data.scene(msg["scene"])):
            connection.send_result(msg["id"], {"scene": scene.to_value()})
            return
    connection.send_error(msg["id"], "not_found", "no such scene")


def async_setup_websocket(hass: HomeAssistant) -> None:
    for command in (ws_subscribe, ws_library, ws_plugins, ws_scene):
        websocket_api.async_register_command(hass, command)
