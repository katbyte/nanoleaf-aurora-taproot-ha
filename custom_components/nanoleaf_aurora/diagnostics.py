"""What to attach to a bug report, with the token, the address and the serial number taken out."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_DEVICE_NAME
from .coordinator import AuroraConfigEntry

REDACT = {CONF_TOKEN, CONF_HOST, CONF_DEVICE_NAME, "serialNo", "name", "cloudHash"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: AuroraConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(dict(entry.data), REDACT),
        "info": async_redact_data(data.info, REDACT),
        "firmware": data.firmware,
        "upgrading": coordinator.upgrading is not None,
        "scenes": [s.to_value() for s in data.scenes],
        "plugins": data.plugins,
    }
