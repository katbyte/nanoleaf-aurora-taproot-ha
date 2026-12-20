"""Firmware: whether the controller says an update is waiting, and having it fetch and install that from Nanoleaf's cloud.

A controller that has not heard from the cloud says nothing at all, which is not the same as up to date, so the latest version is then
unknown. Every scene is backed up before an install, since an upgrade can change or drop the built-in ones.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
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
    async_add_entities([Firmware(entry.runtime_data)])


class Firmware(AuroraEntity, UpdateEntity):
    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS
    _attr_title = "Light Panels firmware"

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "firmware")

    @property
    def available(self) -> bool:
        # while it installs the controller goes quiet for minutes: that is the update, not a fault
        return super().available or self.coordinator.upgrading is not None

    @property
    def installed_version(self) -> str | None:
        return self.coordinator.data.info.get("firmwareVersion")

    @property
    def latest_version(self) -> str | None:
        firmware = self.coordinator.data.firmware
        if not firmware:
            return None  # it has not heard from Nanoleaf's cloud, or not been asked
        if firmware.get("firmwareAvailability") and firmware.get("newFirmwareVersion"):
            return str(firmware["newFirmwareVersion"])
        return self.installed_version

    @property
    def in_progress(self) -> bool:
        return self.coordinator.upgrading is not None

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        coordinator = self.coordinator
        target = self.latest_version
        if not target or target == self.installed_version:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_firmware_update")
        try:
            await take(coordinator.client, coordinator.backup_path(), self.hass.async_add_executor_job)
        except BackupError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="backup_failed", translation_placeholders={"error": f"{err} (the update was not started)"}) from err
        try:
            await coordinator.client.trigger_firmware_upgrade()
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err
        coordinator.start_upgrade(target)
        self.async_write_ha_state()
