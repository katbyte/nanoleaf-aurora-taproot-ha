"""Keeps one controller's state: read whole now and then, and kept current in between by the changes it reports as they happen."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from pathlib import Path
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util, slugify

from .api import EVENT_EFFECTS, EVENT_LAYOUT, EVENT_STATE, LAYOUT_ATTRS, STATE_ATTRS, AuroraError, Client, Event, StatusError
from .backup import backup_dir
from .const import BACKUPS_DIR, CORE_DOMAIN, DATA_DIR, DOMAIN, FIRMWARE_SECONDS, MODEL, POLL_SECONDS, SCENES_DIR, SIGNAL_EVENT
from .scene import Scene

_LOGGER = logging.getLogger(__name__)

# how often a controller is asked whether it is back, while its firmware installs
UPGRADE_POLL = timedelta(seconds=10)
# how long a controller that took an upgrade may keep answering on its old firmware before the upgrade is taken not to have started
UPGRADE_START = 120

type AuroraConfigEntry = ConfigEntry[AuroraCoordinator]


@dataclass(frozen=True)
class CoreController:
    """A controller as Home Assistant's own Nanoleaf integration has it: its device there, and the pairing that integration made."""

    device: dr.DeviceEntry
    host: str
    token: str

    @property
    def key(self) -> tuple[str, str, str]:
        """What a controller is set up again for when it changes: another device, address or pairing. Not the device's other details."""
        return self.device.id, self.host, self.token


@callback
def core_controller(hass: HomeAssistant, serial: str) -> CoreController | None:
    """A controller the Nanoleaf integration has set up and switched on, or None. Everything here is built on that one's pairing and device."""
    for device in dr.async_get(hass).async_get_devices(identifiers={(CORE_DOMAIN, serial)}) if serial else []:
        entry = hass.config_entries.async_get_entry(device.config_entry_id)
        if device.disabled or entry is None or entry.domain != CORE_DOMAIN or entry.disabled_by is not None:
            continue

        host, token = entry.data.get(CONF_HOST), entry.data.get(CONF_TOKEN)
        if host and token:
            return CoreController(device, host, token)
    return None


@callback
def core_controllers(hass: HomeAssistant) -> dict[str, str]:
    """Every Aurora the Nanoleaf integration has, as its serial number and the name it has there."""
    found: dict[str, str] = {}
    for entry in hass.config_entries.async_entries(CORE_DOMAIN):
        for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
            serial = next((value for domain, value in device.identifiers if domain == CORE_DOMAIN), "")
            if device.model == MODEL and core_controller(hass, serial) is not None:
                found[serial] = device.name_by_user or device.name or serial
    return found


@dataclass
class AuroraData:
    """One reading of a controller."""

    info: dict[str, Any]
    scenes: list[Scene] = field(default_factory=list)
    plugins: list[dict[str, Any]] = field(default_factory=list)
    # what it says of a firmware update; None until it has been asked, {} when it has not heard from Nanoleaf's cloud
    firmware: dict[str, Any] | None = None

    def section(self, *keys: str) -> Any:
        value: Any = self.info
        for key in keys:
            value = value.get(key, {}) if isinstance(value, dict) else {}
        return value

    @property
    def state(self) -> dict[str, Any]:
        value = self.section("state")
        return value if isinstance(value, dict) else {}

    def value(self, key: str, default: Any = None) -> Any:
        v = self.state.get(key)
        return v.get("value", default) if isinstance(v, dict) else default

    @property
    def effects_list(self) -> list[str]:
        return list(self.section("effects").get("effectsList") or [])

    @property
    def selected(self) -> str:
        return self.section("effects").get("select") or ""

    @property
    def orientation(self) -> int:
        return int(self.section("panelLayout", "globalOrientation").get("value", 0))

    @property
    def rhythm(self) -> dict[str, Any]:
        return self.info.get("rhythm") or {}

    def scene(self, name: str) -> Scene | None:
        return next((s for s in self.scenes if s.name == name), None)

    def plugin_name(self, uuid: str) -> str:
        return next((p.get("name", "") for p in self.plugins if p.get("uuid") == uuid), "")


class AuroraCoordinator(DataUpdateCoordinator[AuroraData]):
    """One controller."""

    config_entry: AuroraConfigEntry

    def __init__(self, hass: HomeAssistant, entry: AuroraConfigEntry, client: Client, core: CoreController) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN} {entry.title}", update_interval=timedelta(seconds=POLL_SECONDS))
        self.client = client
        self.scenes_stale = True
        self._firmware_asked = 0.0
        self._listener: asyncio.Task[None] | None = None
        # an upgrade that was asked for: the version it was on, the one it is going to, and when
        self.upgrading: dict[str, Any] | None = None
        # when the controller last answered, for the card to say how long it has been quiet
        self.last_heard: datetime | None = None
        # the controller as the Nanoleaf integration has it: its entities go on that device, and the client talks with that pairing
        self.core = core

    @property
    def serial(self) -> str:
        return str(self.data.info.get("serialNo", "")) if self.data else ""

    @property
    def folder(self) -> str:
        """The name its backups are filed under."""
        return slugify(self.config_entry.title) or self.serial or "controller"

    def backup_path(self) -> Path:
        """Where a backup taken now goes."""
        return backup_dir(backups_root(self.hass), self.folder, dt_util.now())

    async def _async_update_data(self) -> AuroraData:
        try:
            info = await self.client.info()
        except StatusError as err:
            # a pairing the controller no longer knows is the Nanoleaf integration's to make again: this is set up again when it has
            raise UpdateFailed(str(err)) from err
        except AuroraError as err:
            if self.upgrading:
                self.upgrading["went_quiet"] = True
            raise UpdateFailed(str(err)) from err

        self.last_heard = dt_util.utcnow()
        old = self.data
        data = AuroraData(info, old.scenes if old else [], old.plugins if old else [], old.firmware if old else None)

        # the scenes are only read again when the list has changed, or something was written
        if self.scenes_stale or data.effects_list != [s.name for s in data.scenes]:
            try:
                data.scenes = await self.client.effects()
                self.scenes_stale = False
            except AuroraError as err:
                _LOGGER.debug("%s: reading its scenes: %s", self.config_entry.title, err)
        # the motions only change with the firmware
        if not data.plugins or (old and old.info.get("firmwareVersion") != info.get("firmwareVersion")):
            try:
                data.plugins = await self.client.plugins()
            except AuroraError as err:
                _LOGGER.debug("%s: reading its motions: %s", self.config_entry.title, err)

        self._follow_upgrade(info)
        if self.upgrading or time.monotonic() - self._firmware_asked > FIRMWARE_SECONDS or data.firmware is None:
            try:
                data.firmware = await self.client.firmware_upgrade()
                self._firmware_asked = time.monotonic()
            except AuroraError as err:
                _LOGGER.debug("%s: asking about firmware: %s", self.config_entry.title, err)

        return data

    def _follow_upgrade(self, info: dict[str, Any]) -> None:
        """Notices an upgrade that was asked for being done, or not starting at all."""
        if not self.upgrading:
            return
        took = time.monotonic() - self.upgrading["since"]
        if info.get("firmwareVersion") != self.upgrading["from"]:
            _LOGGER.info("%s is back on firmware %s after %ds", self.config_entry.title, info.get("firmwareVersion"), took)
            self.upgrading = None
        elif self.upgrading.get("went_quiet"):
            _LOGGER.warning("%s went quiet and came back still on firmware %s", self.config_entry.title, info.get("firmwareVersion"))
            self.upgrading = None
        elif took > UPGRADE_START:
            _LOGGER.warning("%s is still on firmware %s: it did not start the upgrade", self.config_entry.title, info.get("firmwareVersion"))
            self.upgrading = None
        if self.upgrading is None:
            self.update_interval = timedelta(seconds=POLL_SECONDS)
            self._firmware_asked = 0.0

    def start_upgrade(self, version: str) -> None:
        self.upgrading = {"from": self.data.info.get("firmwareVersion"), "to": version, "since": time.monotonic()}
        self.update_interval = UPGRADE_POLL

    async def async_refresh_scenes(self) -> None:
        """Reads the scenes again after something wrote to them. At once: a held-back refresh would leave a deleted scene on the card for
        seconds, and the controller says nothing of a scene added, renamed or deleted.
        """
        self.scenes_stale = True
        await self.async_refresh()

    # ---- changes as they happen ------------------------------------------------------------------------------------------------------

    def start_listening(self) -> None:
        self._listener = self.config_entry.async_create_background_task(self.hass, self._listen(), f"{DOMAIN} events {self.config_entry.title}")

    async def _listen(self) -> None:
        wait = 1
        while True:
            try:
                async for event in self.client.events():
                    wait = 1
                    self._apply(event)
                _LOGGER.debug("%s ended its event stream", self.config_entry.title)
            except AuroraError as err:
                _LOGGER.debug("%s: event stream: %s", self.config_entry.title, err)
            await asyncio.sleep(wait)
            wait = min(wait * 2, 60)

    @callback
    def _apply(self, event: Event) -> None:
        # it listens only once the first read has filled data in
        info = self.data.info
        name = ""
        if event.kind == EVENT_STATE and (name := STATE_ATTRS.get(event.attr, "")):
            state = info.setdefault("state", {})
            if name == "colorMode":
                state["colorMode"] = event.value
            else:
                state.setdefault(name, {})["value"] = event.value
        elif event.kind == EVENT_EFFECTS:
            name = "effect"
            info.setdefault("effects", {})["select"] = event.value
            # a scene it has not listed yet was added somewhere else; the names in stars are not scenes
            if isinstance(event.value, str) and not event.value.startswith("*") and event.value not in self.data.effects_list:
                self.hass.async_create_task(self.async_refresh_scenes())
        elif event.kind == EVENT_LAYOUT and (name := LAYOUT_ATTRS.get(event.attr, "")):
            if name == "globalOrientation" and isinstance(event.value, int | float):
                info.setdefault("panelLayout", {}).setdefault("globalOrientation", {})["value"] = int(event.value)
            else:
                self.hass.async_create_task(self.async_request_refresh())
        else:
            return

        self.last_heard = dt_util.utcnow()
        self.async_set_updated_data(self.data)
        async_dispatcher_send(self.hass, SIGNAL_EVENT.format(self.config_entry.entry_id), name, event.value)


def backups_root(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(DATA_DIR, BACKUPS_DIR))


def library_root(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(DATA_DIR, SCENES_DIR))
