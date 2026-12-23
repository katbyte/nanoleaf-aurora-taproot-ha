"""Adding this to a controller the Nanoleaf integration has: picked from the ones it has, or offered when one is seen."""

from __future__ import annotations

from collections.abc import Iterator
from ipaddress import ip_address
from unittest.mock import patch

import pytest

from custom_components.nanoleaf_aurora.const import DOMAIN
from homeassistant.config_entries import SOURCE_INTEGRATION_DISCOVERY, SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import core_has, entry_for
from .fake import FakeController

SERIAL = "S00000A0000"


@pytest.fixture(autouse=True)
def not_set_up() -> Iterator[None]:
    """These are about the form: what it adds is not set up."""
    with patch("custom_components.nanoleaf_aurora.async_setup_entry", return_value=True):
        yield


def seen(fake: FakeController) -> ZeroconfServiceInfo:
    """A controller as it shows on the network, under the name it gives itself."""
    host, port = fake.host.split(":")
    return ZeroconfServiceInfo(ip_address=ip_address(host), ip_addresses=[ip_address(host)], port=int(port), hostname="panels.local.", type="_nanoleafapi._tcp.local.", name=f"{fake.info['name']}._nanoleafapi._tcp.local.", properties={"md": "NL22", "srcvers": "5.2.1"})


async def test_pick_a_controller_the_nanoleaf_integration_has(hass: HomeAssistant, fake: FakeController) -> None:
    core_has(hass, fake)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"controller": SERIAL})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Main top leaf"
    assert result["result"].unique_id == SERIAL
    # no pairing of its own: the Nanoleaf integration's is used
    assert result["data"] == {}


async def test_nothing_to_add_to(hass: HomeAssistant, fake: FakeController) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "needs_nanoleaf"

    entry_for(hass, fake).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "all_added"


async def test_only_auroras_are_offered(hass: HomeAssistant, fake: FakeController) -> None:
    device = core_has(hass, fake)
    dr.async_get(hass).async_update_device(device.id, model="NL42")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "needs_nanoleaf"


async def test_one_seen_on_the_network_is_offered(hass: HomeAssistant, fake: FakeController) -> None:
    core_has(hass, fake)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=seen(fake))
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "confirm"
    assert result["description_placeholders"] == {"name": "Main top leaf"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == SERIAL


async def test_one_seen_that_the_nanoleaf_integration_lacks_is_not(hass: HomeAssistant, fake: FakeController) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=seen(fake))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "needs_nanoleaf"


async def test_one_already_added_is_not_offered_again(hass: HomeAssistant, fake: FakeController) -> None:
    entry_for(hass, fake).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=seen(fake))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_one_the_nanoleaf_integration_gains_is_offered(hass: HomeAssistant, fake: FakeController, make_fake) -> None:
    first = entry_for(hass, fake)
    first.add_to_hass(hass)
    assert await hass.config_entries.async_setup(first.entry_id)
    await hass.async_block_till_done()

    core_has(hass, await make_fake(), "Main left leaf", "S11111A1111")
    await hass.async_block_till_done()
    flows = [f for f in hass.config_entries.flow.async_progress_by_handler(DOMAIN) if f["context"]["source"] == SOURCE_INTEGRATION_DISCOVERY]
    assert [f["context"]["unique_id"] for f in flows] == ["S11111A1111"]

    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Main left leaf"
