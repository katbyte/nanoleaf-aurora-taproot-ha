"""What every entity of a controller shares: its coordinator, and the device it is shown on."""

from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import AuroraCoordinator


class AuroraEntity(CoordinatorEntity[AuroraCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AuroraCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.serial}_{key}"
        # on the Nanoleaf integration's device for the controller, beside its light: one page for the controller, and no device of this one's own
        self.device_entry = coordinator.core.device
