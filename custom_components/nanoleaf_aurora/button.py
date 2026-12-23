"""Buttons: flash the panels to tell which controller is which, and back up every scene."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import AuroraError
from .backup import BackupError, take
from .const import DOMAIN
from .coordinator import AuroraConfigEntry, AuroraCoordinator
from .entity import AuroraEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities([IdentifyButton(coordinator), BackupButton(coordinator)])


class IdentifyButton(AuroraEntity, ButtonEntity):
    _attr_device_class = ButtonDeviceClass.IDENTIFY
    _attr_entity_category = EntityCategory.CONFIG
    _doubles_core = True

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "identify")

    async def async_press(self) -> None:
        try:
            await self.coordinator.client.identify()
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err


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
