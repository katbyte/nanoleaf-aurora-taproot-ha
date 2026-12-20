"""What the Rhythm module listens to, on a controller that has one plugged in: its microphone, or the aux socket."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import RHYTHM_AUX, RHYTHM_MICROPHONE, AuroraError
from .const import DOMAIN
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .entity import AuroraEntity

PARALLEL_UPDATES = 1

SOURCES = {"microphone": RHYTHM_MICROPHONE, "aux": RHYTHM_AUX}


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    if coordinator.data.rhythm.get("rhythmConnected"):
        async_add_entities([RhythmSource(coordinator)])


class RhythmSource(AuroraEntity, SelectEntity):
    _attr_translation_key = "rhythm_source"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(SOURCES)

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "rhythm_source")

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.data.rhythm.get("rhythmConnected"))

    @property
    def current_option(self) -> str:
        return "aux" if self.coordinator.data.rhythm.get("rhythmMode") == RHYTHM_AUX else "microphone"

    async def async_select_option(self, option: str) -> None:
        try:
            await self.coordinator.client.set_rhythm_mode(SOURCES[option])
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err
        await self.coordinator.async_request_refresh()
