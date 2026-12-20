"""The scene actions, end to end against fake controllers."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.nanoleaf_aurora.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr

from .conftest import entry_for
from .fake import FakeController


def device_id(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    return dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id


async def call(hass: HomeAssistant, service: str, data: dict) -> dict:
    return await hass.services.async_call(DOMAIN, service, data, blocking=True, return_response=True)


@pytest.fixture
async def two(hass: HomeAssistant, fake: FakeController, make_fake) -> tuple[FakeController, FakeController, str, str]:
    """Two controllers set up: the fake as the main top leaf, and another as the main left leaf."""
    other = await make_fake()
    first, second = entry_for(fake), entry_for(other, "Main left leaf", "S11111A1111")
    for entry in (first, second):
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    yield fake, other, device_id(hass, first), device_id(hass, second)
    for entry in (first, second):
        await hass.config_entries.async_unload(entry.entry_id)


async def test_copy(hass: HomeAssistant, two) -> None:
    source, target, from_id, to_id = two
    target.effects = [s for s in target.effects if s.name != "kt Northern Lights"]

    out = await call(hass, "copy_scene", {"from_device_id": from_id, "scene": "KT northern lights", "to_device_id": to_id, "dry_run": True})
    assert out["results"][0]["results"][0]["outcome"] == "added"
    assert out["results"][0]["requests"][0]["path"] == "/api/v1/<token>/effects"
    assert target.writes() == []

    out = await call(hass, "copy_scene", {"from_device_id": from_id, "scene": "kt Northern Lights", "to_device_id": to_id, "select": True})
    assert out["results"][0]["results"][0]["outcome"] == "added"
    assert target.effect("kt Northern Lights").to_json() == source.effect("kt Northern Lights").to_json()
    assert target.selected == "kt Northern Lights"
    assert source.writes() == []


async def test_copy_to_itself_needs_a_new_name(hass: HomeAssistant, two) -> None:
    _, _, from_id, _ = two
    with pytest.raises(ServiceValidationError):
        await call(hass, "copy_scene", {"from_device_id": from_id, "scene": "Forest", "to_device_id": from_id})


async def test_a_scene_that_is_not_there(hass: HomeAssistant, two) -> None:
    _, _, from_id, to_id = two
    with pytest.raises(ServiceValidationError):
        await call(hass, "copy_scene", {"from_device_id": from_id, "scene": "Nope", "to_device_id": to_id})


async def test_delete_and_restore(hass: HomeAssistant, two) -> None:
    fake, _, dev, _ = two
    out = await call(hass, "delete_scene", {"device_id": dev, "scenes": ["Forest"]})
    assert out["results"][0]["outcome"] == "refused"
    assert "Forest" in fake.names()

    out = await call(hass, "delete_scene", {"device_id": dev, "scenes": ["Forest"], "force": True})
    assert out["results"][0]["outcome"] == "deleted"
    assert "Forest" not in fake.names()

    backup = out["backup"].split("/backups/", 1)[1]
    out = await call(hass, "restore", {"device_id": dev, "backup": backup, "scenes": ["Forest"]})
    assert out["results"][0]["outcome"] == "added"
    assert "Forest" in fake.names()


async def test_push_from_the_library(hass: HomeAssistant, two) -> None:
    _, other, _, dev = two
    out = await call(hass, "push_scene", {"device_id": [dev], "scene": "kt Northern Lights", "as_name": "Aurora"})
    assert out["results"][0]["results"][0]["outcome"] == "added"
    assert "Aurora" in other.names()


async def test_paint(hass: HomeAssistant, two) -> None:
    fake, _, dev, _ = two
    panels = [p["panelId"] for p in fake.layout["positionData"] if p.get("shapeType") != 1]
    out = await call(hass, "paint", {"device_id": [dev], "panels": {"all": "off", str(panels[0]): "ff0000"}, "transition": 1})
    assert out["results"][0]["painted"][str(panels[0])] == "#ff0000"
    assert fake.selected == "*Static*"
    sent = fake.writes()[-1].body
    assert f"{panels[0]} 1 255 0 0 0 10" in sent

    with pytest.raises(ServiceValidationError):
        await call(hass, "paint", {"device_id": [dev], "panels": {"999": "red"}})
    with pytest.raises(ServiceValidationError):
        await call(hass, "paint", {"device_id": [dev], "panels": {"all": "not a colour"}})


async def test_rename(hass: HomeAssistant, two) -> None:
    fake, _, dev, _ = two
    out = await call(hass, "rename_scene", {"device_id": dev, "scene": "Forest", "new_name": "Woods"})
    assert out["results"][0]["outcome"] == "renamed"
    assert "Woods" in fake.names()


async def test_backup(hass: HomeAssistant, two) -> None:
    fake, _, dev, _ = two
    out = await call(hass, "backup", {"device_id": [dev]})
    assert out["backups"][0]["scenes"] == len(fake.effects)
    assert out["backups"][0]["path"].startswith("main_top_leaf/")


async def test_the_card_never_sees_a_token(hass: HomeAssistant, two, hass_ws_client) -> None:
    fake, _, _, _ = two
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": f"{DOMAIN}/subscribe"})
    assert (await ws.receive_json())["success"]
    event = (await ws.receive_json())["event"]
    names = {c["name"] for c in event["controllers"]}
    assert names == {"Main top leaf", "Main left leaf"}
    text = str(event)
    for token in fake.tokens:
        assert token not in text
    assert fake.host not in text


async def test_the_card_hears_of_each_write_at_once(hass: HomeAssistant, two) -> None:
    _, _, dev, _ = two
    await call(hass, "rename_scene", {"device_id": dev, "scene": "Forest", "new_name": "Woods"})
    await call(hass, "delete_scene", {"device_id": dev, "scenes": ["Woods"], "force": True})
    coordinator = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    assert "Woods" not in [s.name for s in coordinator.data.scenes]
