"""Adding this to a controller Home Assistant's own Nanoleaf integration has. There is no pairing here: that integration's is used."""

from __future__ import annotations

from typing import Any

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import CORE_DOMAIN, DOMAIN
from .coordinator import core_controllers

CONF_CONTROLLER = "controller"
CONF_SERIAL = "serial"


class AuroraConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._serial = ""
        self._name = ""

    def _waiting(self) -> dict[str, str]:
        """The Auroras the Nanoleaf integration has that this is not on yet, as serial number and name."""
        added = {entry.unique_id for entry in self._async_current_entries(include_ignore=False)}
        return {serial: name for serial, name in core_controllers(self.hass).items() if serial not in added}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        waiting = self._waiting()
        if not waiting:
            return self.async_abort(reason="all_added" if core_controllers(self.hass) else "needs_nanoleaf")

        if user_input is not None:
            self._serial = user_input[CONF_CONTROLLER]
            self._name = waiting[self._serial]
            return await self._add()

        schema = probatio.Schema({probatio.Required(CONF_CONTROLLER, default=next(iter(waiting))): probatio.In(waiting)})
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """An Aurora seen on the network: offered when the Nanoleaf integration has it, which knows it by the name it gives itself."""
        name = discovery_info.name.removesuffix(f".{discovery_info.type}")
        entry = next((e for e in self.hass.config_entries.async_entries(CORE_DOMAIN) if e.unique_id == name), None)
        devices = dr.async_entries_for_config_entry(dr.async_get(self.hass), entry.entry_id) if entry else []
        serial = next((value for device in devices for domain, value in device.identifiers if domain == CORE_DOMAIN), "")
        return await self._offer(serial)

    async def async_step_integration_discovery(self, discovery_info: dict[str, Any]) -> ConfigFlowResult:
        """An Aurora the Nanoleaf integration took on while this was running."""
        return await self._offer(discovery_info[CONF_SERIAL])

    async def _offer(self, serial: str) -> ConfigFlowResult:
        waiting = self._waiting()
        await self.async_set_unique_id(serial or None)
        self._abort_if_unique_id_configured()
        if serial not in waiting:
            return self.async_abort(reason="needs_nanoleaf")

        self._serial, self._name = serial, waiting[serial]
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self._add()
        return self.async_show_form(step_id="confirm", description_placeholders={"name": self._name})

    async def _add(self) -> ConfigFlowResult:
        await self.async_set_unique_id(self._serial, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=self._name, data={})
