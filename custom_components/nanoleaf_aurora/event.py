"""Changes the controller reports as they happen, wherever they were made, for automations: a scene started at its button, the panels
turned, the layout changed. Nothing has to poll for them.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SIGNAL_EVENT
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .entity import AuroraEntity

# what the controller calls each change, and the event type it is here
TYPES = {"on": "power", "brightness": "brightness", "hue": "colour", "sat": "colour", "ct": "colour_temperature", "colorMode": "colour_mode", "effect": "scene", "layout": "layout", "globalOrientation": "orientation"}


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([Changes(entry.runtime_data)])


class Changes(AuroraEntity, EventEntity):
    _attr_translation_key = "changes"
    _attr_event_types = sorted(set(TYPES.values()))

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "changes")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_EVENT.format(self.coordinator.config_entry.entry_id), self._on_change))

    @callback
    def _on_change(self, name: str, value: Any) -> None:
        if (kind := TYPES.get(name)) is None:
            return
        self._trigger_event(kind, {"value": value} if kind != "layout" else None)
        self.async_write_ha_state()
