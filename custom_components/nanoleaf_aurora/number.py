"""The orientation: how far the whole layout is turned to match the wall, which a scene's direction follows."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import DEGREE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import AuroraError
from .const import DOMAIN
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .entity import AuroraEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([Orientation(entry.runtime_data)])


class Orientation(AuroraEntity, NumberEntity):
    _attr_translation_key = "orientation"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = DEGREE
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "orientation")

    @property
    def _range(self) -> dict[str, Any]:
        value = self.coordinator.data.section("panelLayout", "globalOrientation")
        return value if isinstance(value, dict) else {}

    @property
    def native_min_value(self) -> float:
        return float(self._range.get("min", 0))

    @property
    def native_max_value(self) -> float:
        return float(self._range.get("max", 360))

    @property
    def native_value(self) -> float:
        return float(self.coordinator.data.orientation)

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.coordinator.client.set_orientation(round(value))
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err
        await self.coordinator.async_request_refresh()
