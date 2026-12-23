"""Shared set-up: a fake controller per test, and Home Assistant with this integration loaded from custom_components."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from typing import Any

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora.api import Client
from custom_components.nanoleaf_aurora.const import CORE_DOMAIN, DOMAIN
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import slugify

from .fake import FakeController


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Lets Home Assistant load this integration in every test."""


@pytest.fixture(autouse=True)
def nothing_that_will_stop_working(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    """Fails a test whose code Home Assistant says will stop working in a later version. It says so in its log, not as a Python warning."""
    yield
    said = [r.getMessage() for when in ("setup", "call") for r in caplog.get_records(when) if "Detected that custom integration" in r.getMessage()]
    assert not said, said


@pytest.fixture
async def fake(socket_enabled: None) -> AsyncIterator[FakeController]:
    """One controller on 127.0.0.1: tests open real sockets to it, and only to it."""
    controller = FakeController()
    await controller.start()
    yield controller
    await controller.stop()


@pytest.fixture
async def make_fake(socket_enabled: None) -> AsyncIterator[Callable[[], Coroutine[Any, Any, FakeController]]]:
    """More controllers, for tests that copy between them."""
    started: list[FakeController] = []

    async def make() -> FakeController:
        controller = FakeController()
        await controller.start()
        started.append(controller)
        return controller

    yield make
    for controller in started:
        await controller.stop()


@pytest.fixture
async def session(socket_enabled: None) -> AsyncIterator[aiohttp.ClientSession]:
    async with aiohttp.ClientSession() as s:
        yield s


@pytest.fixture
def client(fake: FakeController, session: aiohttp.ClientSession) -> Client:
    return Client(session, fake.host, fake.token())


def core_has(hass: HomeAssistant, fake: FakeController, name: str = "Main top leaf", serial: str = "S00000A0000", light: bool = True) -> dr.DeviceEntry:
    """The Nanoleaf integration with a controller, as it leaves it in Home Assistant: its entry with the pairing, its device, light and flash button.

    It is not run here: nothing of it is used but what it leaves. Its address carries the fake's port, where a real one is always on 16021.
    """
    fake.info["serialNo"] = serial
    entry = MockConfigEntry(domain=CORE_DOMAIN, title=name, unique_id=fake.info["name"], data={CONF_HOST: fake.host, CONF_TOKEN: fake.token()})
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(CORE_DOMAIN, serial)}, name=name, manufacturer="Nanoleaf", model="NL22")
    if light:
        their_light(hass, device)
    er.async_get(hass).async_get_or_create("button", CORE_DOMAIN, f"{serial}_identify", config_entry=hass.config_entries.async_get_entry(entry.entry_id), device_id=device.id, suggested_object_id=f"{slugify(name)}_identify")
    return device


def their_light(hass: HomeAssistant, device: dr.DeviceEntry) -> str:
    """The Nanoleaf integration's light for a controller."""
    serial = next(value for domain, value in device.identifiers if domain == CORE_DOMAIN)
    entry = hass.config_entries.async_get_entry(device.config_entry_id)
    return er.async_get(hass).async_get_or_create("light", CORE_DOMAIN, serial, config_entry=entry, device_id=device.id, suggested_object_id=slugify(device.name)).entity_id


def entry_for(hass: HomeAssistant, fake: FakeController, title: str = "Main top leaf", serial: str = "S00000A0000") -> MockConfigEntry:
    """This integration added to a controller, which the Nanoleaf integration has."""
    core_has(hass, fake, title, serial)
    return MockConfigEntry(domain=DOMAIN, title=title, unique_id=serial, data={})


@pytest.fixture
async def setup(hass: HomeAssistant, fake: FakeController) -> MockConfigEntry:
    """The integration set up with one controller."""
    entry = entry_for(hass, fake)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
