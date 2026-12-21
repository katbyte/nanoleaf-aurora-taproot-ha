"""What every entity of a controller shares: its device, and its coordinator."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, PAGE_PATH
from .coordinator import AuroraCoordinator


class AuroraEntity(CoordinatorEntity[AuroraCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AuroraCoordinator, key: str) -> None:
        super().__init__(coordinator)
        info = coordinator.data.info
        serial = coordinator.serial
        self._attr_unique_id = f"{serial}_{key}" if key else serial
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            name=coordinator.config_entry.title,
            manufacturer=info.get("manufacturer") or "Nanoleaf",
            model="Aurora Light Panels",
            model_id=info.get("model"),
            serial_number=serial,
            sw_version=info.get("firmwareVersion"),
            hw_version=info.get("hardwareVersion"),
            # the Visit link on the device page: the page with this controller's panels, scenes and editor
            configuration_url=f"homeassistant://{PAGE_PATH}/{coordinator.config_entry.entry_id}",
        )
