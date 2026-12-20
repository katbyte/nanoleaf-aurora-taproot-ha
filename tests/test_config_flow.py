"""Connecting a controller: by address or found on the network, then a token from holding its power button."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from ipaddress import ip_address
from unittest.mock import patch

import pytest

from custom_components.nanoleaf_aurora.const import CONF_DEVICE_NAME, DOMAIN
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import entry_for
from .fake import FakeController


@pytest.fixture(autouse=True)
def quick() -> Iterator[None]:
    """Pairing asks every couple of seconds for minutes on a real controller; here it asks at once, for a moment."""
    with patch("custom_components.nanoleaf_aurora.const.PAIR_EVERY", 0.01), patch("custom_components.nanoleaf_aurora.const.PAIR_FOR", 2), patch("custom_components.nanoleaf_aurora.async_setup_entry", return_value=True):
        yield


def discovered(fake: FakeController, model: str = "NL22") -> ZeroconfServiceInfo:
    host, port = fake.host.split(":")
    return ZeroconfServiceInfo(ip_address=ip_address(host), ip_addresses=[ip_address(host)], port=int(port), hostname="panels.local.", type="_nanoleafapi._tcp.local.", name="Light Panels 00:00:00._nanoleafapi._tcp.local.", properties={"md": model, "srcvers": "5.2.1"})


async def test_by_address(hass: HomeAssistant, fake: FakeController) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: fake.host, "name": "Main top leaf"})
    assert result["type"] is FlowResultType.SHOW_PROGRESS

    fake.pair()
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Main top leaf"
    assert result["result"].unique_id == "S00000A0000"
    assert result["data"][CONF_HOST] == fake.host
    assert result["data"][CONF_TOKEN] in fake.tokens
    assert result["data"][CONF_DEVICE_NAME] == "Light Panels 00:00:00"


async def test_nothing_there(hass: HomeAssistant, fake: FakeController) -> None:
    host = fake.host
    await fake.stop()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: host})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_the_button_never_held(hass: HomeAssistant, fake: FakeController) -> None:
    with patch("custom_components.nanoleaf_aurora.const.PAIR_FOR", 0.05):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: fake.host})
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair_timeout"

    fake.pair()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Light Panels 00:00:00"


async def test_found_on_the_network(hass: HomeAssistant, fake: FakeController) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovered(fake))
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "discovery_confirm"

    fake.pair()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_other_models_are_left_to_core(hass: HomeAssistant, fake: FakeController) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovered(fake, "NL29"))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_aurora"


async def test_a_known_controller_at_a_new_address(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(fake)
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_HOST: "127.0.0.2:16021"})
    with patch.object(hass.config_entries, "async_schedule_reload"):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_ZEROCONF}, data=discovered(fake))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == fake.host


async def test_reauth(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(fake)
    entry.add_to_hass(hass)
    old = entry.data[CONF_TOKEN]
    fake.tokens.clear()

    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    fake.pair()
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_TOKEN] != old
    assert entry.data[CONF_TOKEN] in fake.tokens


async def test_reconfigure_refuses_another_controller(hass: HomeAssistant, fake: FakeController, make_fake) -> None:
    entry = entry_for(fake)
    entry.add_to_hass(hass)
    other = await make_fake()
    other.info["serialNo"] = "S99999A9999"
    other.tokens.add(entry.data[CONF_TOKEN])

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: other.host})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_controller"


async def test_a_controller_already_set_up_gets_no_second_token(hass: HomeAssistant, fake: FakeController) -> None:
    entry = entry_for(fake)
    entry.add_to_hass(hass)
    fake.pair()
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: fake.host})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert fake.tokens == {entry.data[CONF_TOKEN]}


async def test_closing_the_flow_stops_asking(hass: HomeAssistant, fake: FakeController) -> None:
    with patch("custom_components.nanoleaf_aurora.const.PAIR_FOR", 60):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: fake.host})
        assert result["type"] is FlowResultType.SHOW_PROGRESS
        hass.config_entries.flow.async_abort(result["flow_id"])
        await hass.async_block_till_done()
    # one may already have been on its way when the flow closed
    await asyncio.sleep(0.05)
    asked = len([r for r in fake.requests if r.path == "/new"])
    fake.pair()
    await asyncio.sleep(0.1)
    assert len([r for r in fake.requests if r.path == "/new"]) == asked
    assert not fake.tokens


async def test_a_setup_that_stops_says_why_and_hands_back_its_token(hass: HomeAssistant, fake: FakeController) -> None:
    before = set(fake.tokens)
    fake.fail("GET", "/", 500)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: fake.host})
    fake.pair()
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_a_controller"
    assert "HTTP 500" in result["description_placeholders"]["error"]
    assert fake.tokens == before


async def test_a_long_answer_in_pieces_sets_up(hass: HomeAssistant, fake: FakeController) -> None:
    # the controller that would not set up: its first answer came in two pieces
    fake.pieces = 3
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: fake.host})
    fake.pair()
    await hass.async_block_till_done()
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
