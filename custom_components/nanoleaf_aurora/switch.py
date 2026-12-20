"""What Nanoleaf's app sets that the documentation never listed: the buttons on the controller, the fade between scenes, and whether the
panels come back on after a power cut. A controller does not say what these are, so each shows what was last set from here.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .api import AuroraError, Client
from .const import DOMAIN
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .entity import AuroraEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SettingDescription(SwitchEntityDescription):
    set_fn: Callable[[Client, bool], Awaitable[None]]


SETTINGS = (
    SettingDescription(key="buttons", translation_key="buttons", entity_category=EntityCategory.CONFIG, set_fn=lambda c, on: c.set_controller_buttons(on)),
    SettingDescription(key="fade", translation_key="fade", entity_category=EntityCategory.CONFIG, set_fn=lambda c, on: c.set_scene_transition(on)),
    SettingDescription(key="recovery", translation_key="recovery", entity_category=EntityCategory.CONFIG, set_fn=lambda c, on: c.set_power_loss_recovery(on)),
)


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities(Setting(entry.runtime_data, d) for d in SETTINGS)


class Setting(AuroraEntity, SwitchEntity, RestoreEntity):
    """A setting that can be set and not read: it is on or off as it was last set from here, and unknown until then."""

    entity_description: SettingDescription
    _attr_assumed_state = True

    def __init__(self, coordinator: AuroraCoordinator, description: SettingDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_is_on = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and last.state in ("on", "off"):
            self._attr_is_on = last.state == STATE_ON

    async def _set(self, on: bool) -> None:
        try:
            await self.entity_description.set_fn(self.coordinator.client, on)
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err
        self._attr_is_on = on
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
