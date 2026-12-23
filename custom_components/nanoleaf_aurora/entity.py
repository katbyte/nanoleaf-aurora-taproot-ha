"""What every entity of a controller shares: its device, and its coordinator."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, PAGE_PATH
from .coordinator import AuroraCoordinator


class AuroraEntity(CoordinatorEntity[AuroraCoordinator]):
    _attr_has_entity_name = True
    # the Nanoleaf integration has one of these too: beside it, this one is there to switch on rather than a second from the start
    _doubles_core = False

    def __init__(self, coordinator: AuroraCoordinator, key: str) -> None:
        super().__init__(coordinator)
        info = coordinator.data.info
        serial = coordinator.serial
        self._attr_unique_id = f"{serial}_{key}" if key else serial

        # the Nanoleaf integration has this controller too: this goes on its device's page, so the controller has one page and not two
        if (shared := coordinator.core_device) is not None:
            self.device_entry = shared
            self._attr_entity_registry_enabled_default = not self._doubles_core
            return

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
