"""What a bug report gets: everything that helps, nothing that lets someone reach or recognise the controller."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora.diagnostics import async_get_config_entry_diagnostics
from homeassistant.core import HomeAssistant

from .fake import FakeController


async def test_diagnostics_leave_out_the_token_address_and_serial(hass: HomeAssistant, setup: MockConfigEntry, fake: FakeController) -> None:
    out = await async_get_config_entry_diagnostics(hass, setup)
    text = json.dumps(out)

    assert out["scenes"]
    assert out["plugins"]
    for token in fake.tokens:
        assert token not in text
    assert fake.host not in text
    serial = setup.runtime_data.serial
    assert serial
    assert serial not in text
