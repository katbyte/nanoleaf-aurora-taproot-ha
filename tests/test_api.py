"""The client against the fake controller."""

from __future__ import annotations

import asyncio

import aiohttp
import pytest

from custom_components.nanoleaf_aurora.api import EVENT_EFFECTS, EVENT_STATE, CannotConnect, Client, NotPairing, Request, StatusError

from .fake import FakeController


async def test_reads(client: Client, fake: FakeController) -> None:
    info = await client.info()
    assert info["model"] == "NL22"
    assert info["firmwareUpgrade"] == {}
    scenes = await client.effects()
    assert [s.name for s in scenes] == fake.names()
    assert (await client.effect("Flames")).to_json() == fake.effect("Flames").to_json()
    assert {p["name"] for p in await client.plugins()} >= {"Wheel", "Flow", "Burst"}


async def test_an_answer_in_pieces_is_read_whole(client: Client, fake: FakeController) -> None:
    # a real controller's longer answers come in more than one piece; reading only the first broke setting one up
    fake.pieces = 3
    info = await client.info()
    assert info["serialNo"] == fake.info["serialNo"]
    assert [s.name for s in await client.effects()] == fake.names()


async def test_a_token_needs_the_button(fake: FakeController, session: aiohttp.ClientSession) -> None:
    client = Client(session, fake.host)
    with pytest.raises(NotPairing):
        await client.new_token()
    fake.pair()
    token = await client.new_token()
    assert token in fake.tokens


async def test_an_unknown_token(fake: FakeController, session: aiohttp.ClientSession) -> None:
    with pytest.raises(StatusError) as err:
        await Client(session, fake.host, "nope").info()
    assert err.value.unauthorized


async def test_errors_never_carry_the_token(fake: FakeController, session: aiohttp.ClientSession) -> None:
    token = fake.token()
    await fake.stop()
    with pytest.raises(CannotConnect) as err:
        await Client(session, fake.host, token).info()
    assert token not in str(err.value)


async def test_a_dry_run_sends_no_writes(client: Client, fake: FakeController) -> None:
    sent: list[Request] = []
    dry = client.with_dry_run(sent.append)
    await dry.set_on(False)
    await dry.delete_effect("Flames")
    assert await dry.effect_names() == fake.names()
    assert fake.writes() == []
    assert [r.path for r in sent] == ["/api/v1/<token>/state", "/api/v1/<token>/effects"]
    assert "Flames" in fake.names()


async def test_writes(client: Client, fake: FakeController) -> None:
    await client.set_brightness(70, 3)
    assert fake.state["brightness"]["value"] == 70
    await client.set_orientation(90)
    assert fake.orientation["value"] == 90
    await client.select_effect("Forest")
    assert fake.selected == "Forest"
    await client.set_controller_buttons(False)
    await client.set_scene_transition(False)
    await client.set_power_loss_recovery(False)
    assert not fake.buttons
    assert not fake.fade
    assert not fake.plr
    await client.trigger_firmware_upgrade()
    assert fake.triggered == 1


async def test_events(client: Client, fake: FakeController) -> None:
    seen = []

    async def listen() -> None:
        async for event in client.events():
            seen.append(event)
            if len(seen) == 2:
                return

    task = asyncio.create_task(listen())
    await asyncio.wait_for(fake.listening.wait(), 5)
    fake.emit(EVENT_STATE, 2, 40)
    fake.emit(EVENT_EFFECTS, 1, "Forest")
    await asyncio.wait_for(task, 5)
    assert [(e.kind, e.attr, e.value) for e in seen] == [(EVENT_STATE, 2, 40), (EVENT_EFFECTS, 1, "Forest")]
