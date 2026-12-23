"""A button to back up every scene. The button that flashes the panels is the Nanoleaf integration's."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .backup import BackupError, take
from .const import DOMAIN
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .entity import AuroraEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities([BackupButton(coordinator)])


class BackupButton(AuroraEntity, ButtonEntity):
    _attr_translation_key = "backup"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "backup")

    async def async_press(self) -> None:
        try:
            await take(self.coordinator.client, self.coordinator.backup_path(), self.hass.async_add_executor_job)
        except BackupError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="backup_failed", translation_placeholders={"error": str(err)}) from err
