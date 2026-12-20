"""Shared set-up: a fake controller per test, and Home Assistant with this integration loaded from custom_components."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Coroutine, Iterator
from typing import Any

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora.api import Client
from custom_components.nanoleaf_aurora.const import CONF_DEVICE_NAME, DOMAIN
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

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


def entry_for(fake: FakeController, title: str = "Main top leaf", serial: str = "S00000A0000") -> MockConfigEntry:
    fake.info["serialNo"] = serial
    return MockConfigEntry(domain=DOMAIN, title=title, unique_id=serial, data={CONF_HOST: fake.host, CONF_TOKEN: fake.token(), CONF_DEVICE_NAME: fake.info["name"]})


@pytest.fixture
async def setup(hass: HomeAssistant, fake: FakeController) -> MockConfigEntry:
    """The integration set up with one controller."""
    entry = entry_for(fake)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
