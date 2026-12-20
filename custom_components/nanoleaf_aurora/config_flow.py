"""Connecting a controller: found on the network or given by address, then a token from holding its power button."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
import time
from typing import Any

import probatio

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from . import const
from .api import AuroraError, CannotConnect, Client, NotPairing, StatusError
from .const import CONF_DEVICE_NAME, CONF_SCENE_COLOUR, DOMAIN, MODEL, PORT

_LOGGER = logging.getLogger(__name__)


class AuroraConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._host = ""
        self._name = ""
        self._device_name = ""
        self._token = ""
        self._pairing: asyncio.Task[str] | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AuroraOptionsFlow()

    def _client(self, token: str = "") -> Client:
        return Client(async_get_clientsession(self.hass), self._host, token)

    async def _reachable(self) -> str | None:
        """Whether a controller answers at the address: an error key when not. One already handing out tokens gives one here."""
        try:
            self._token = await self._client().new_token()
        except NotPairing:
            return None
        except CannotConnect:
            return "cannot_connect"
        except (AuroraError, ValueError):
            return "not_a_controller"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            self._name = user_input.get(CONF_NAME, "").strip()
            self._async_abort_entries_match({CONF_HOST: self._host})
            if not (error := await self._reachable()):
                return await self.async_step_pair()
            errors["base"] = error

        schema = probatio.Schema({probatio.Required(CONF_HOST, default=self._host): str, probatio.Optional(CONF_NAME, default=self._name): str})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors, last_step=False)

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        if str(discovery_info.properties.get("md") or "").upper() != MODEL:
            return self.async_abort(reason="not_aurora")
        host = f"[{discovery_info.host}]" if ":" in discovery_info.host else discovery_info.host
        self._host = host if discovery_info.port in (None, PORT) else f"{host}:{discovery_info.port}"
        # the name it gives itself carries the end of its MAC address and does not change
        self._device_name = discovery_info.name.removesuffix(f".{discovery_info.type}")
        for entry in self._async_current_entries(include_ignore=False):
            if entry.data.get(CONF_DEVICE_NAME) == self._device_name:
                if entry.data.get(CONF_HOST) != self._host:
                    self.hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: self._host})
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)
                return self.async_abort(reason="already_configured")
        self._async_abort_entries_match({CONF_HOST: self._host})

        await self.async_set_unique_id(self._device_name)
        self._abort_if_unique_id_configured()
        self.context["title_placeholders"] = {"name": self._device_name}
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._name = user_input.get(CONF_NAME, "").strip()
            return await self.async_step_pair()
        schema = probatio.Schema({probatio.Optional(CONF_NAME, default=""): str})
        return self.async_show_form(step_id="discovery_confirm", data_schema=schema, description_placeholders={"name": self._device_name}, last_step=False)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._host = entry_data[CONF_HOST]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(step_id="reauth_confirm", description_placeholders={"name": self._get_reauth_entry().title})

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            try:
                info = await self._client(entry.data[CONF_TOKEN]).info()
            except StatusError as err:
                errors["base"] = "invalid_auth" if err.unauthorized else "not_a_controller"
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except (AuroraError, ValueError):
                errors["base"] = "not_a_controller"
            else:
                await self.async_set_unique_id(str(info.get("serialNo", "")))
                self._abort_if_unique_id_mismatch(reason="wrong_controller")
                return self.async_update_reload_and_abort(entry, data_updates={CONF_HOST: self._host})

        schema = probatio.Schema({probatio.Required(CONF_HOST, default=self._host or entry.data[CONF_HOST]): str})
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)

    async def _pair(self) -> str:
        """Asks for a token every couple of seconds until the power button has been held, or time runs out; empty when it did."""
        client = self._client()
        until = time.monotonic() + const.PAIR_FOR
        while time.monotonic() < until:
            try:
                return await client.new_token()
            except (NotPairing, CannotConnect):
                pass  # not yet, or the controller missed one: ask again
            await asyncio.sleep(const.PAIR_EVERY)
        return ""

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._token:
            return await self.async_step_finish()
        if self._pairing is None:
            self._pairing = self.hass.async_create_task(self._pair())
        if not self._pairing.done():
            return self.async_show_progress(step_id="pair", progress_action="pair", progress_task=self._pairing, description_placeholders={"minutes": str(const.PAIR_FOR // 60)})

        try:
            self._token = self._pairing.result()
        except AuroraError as err:
            _LOGGER.debug("asking for a token: %s", err)
        self._pairing = None
        return self.async_show_progress_done(next_step_id="finish" if self._token else "pair_timeout")

    async def async_step_pair_timeout(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(step_id="pair_timeout", last_step=False)

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        # a flow that stops here hands its token back, and says why: the stop's words alone did not say enough to put it right
        try:
            info = await self._client(self._token).info()
        except CannotConnect as err:
            _LOGGER.warning("reading the controller after pairing: %s", err)
            await self._drop_token()
            return self.async_abort(reason="cannot_connect")
        except AuroraError as err:
            _LOGGER.warning("reading the controller after pairing: %s", err)
            await self._drop_token()
            return self.async_abort(reason="not_a_controller", description_placeholders={"error": str(err)})
        if info.get("model") != MODEL:
            await self._drop_token()
            return self.async_abort(reason="not_aurora")

        data = {CONF_HOST: self._host, CONF_TOKEN: self._token, CONF_DEVICE_NAME: info.get("name", "")}
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=data)

        await self.async_set_unique_id(str(info.get("serialNo", "")), raise_on_progress=False)
        try:
            self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
        except AbortFlow:
            await self._drop_token()
            raise
        return self.async_create_entry(title=self._name or info.get("name") or "Light Panels", data=data)

    async def _drop_token(self) -> None:
        """Hands back a token this flow will not use, so it is not left on the controller."""
        try:
            await self._client(self._token).delete_token()
        except AuroraError as err:
            _LOGGER.debug("handing back a token: %s", err)

    @callback
    def async_remove(self) -> None:
        """Stops asking for a token when the flow is closed."""
        if self._pairing and not self._pairing.done():
            self._pairing.cancel()


class AuroraOptionsFlow(OptionsFlow):
    """What can be changed for a controller after it is set up."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        schema = probatio.Schema({probatio.Required(CONF_SCENE_COLOUR, default=self.config_entry.options.get(CONF_SCENE_COLOUR, True)): bool})
        return self.async_show_form(step_id="init", data_schema=schema)
