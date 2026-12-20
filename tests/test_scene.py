"""Scenes are sent exactly as read: no field reordered, no number reformatted."""

from __future__ import annotations

import json

import pytest

from custom_components.nanoleaf_aurora.scene import Scene, SceneError, command, compact, indent, same_json, static_scene

RAW = '{"animName":"Glow","animType":"plugin","colorType":"HSB","palette":[{"hue":10,"saturation":100.0,"brightness":50,"probability":1.50}],"pluginOptions":[{"name":"transTime","value":24}],"pluginType":"color","pluginUuid":"027842e4-e1d6-4a4c-a731-be74a1ebd4cf","hasOverlay":false}'


def test_round_trip_keeps_every_byte() -> None:
    assert Scene.parse(RAW).to_json() == RAW


def test_indent_and_compact_keep_numbers_as_written() -> None:
    pretty = indent(RAW)
    assert "100.0" in pretty
    assert "1.50" in pretty
    assert compact(pretty) == RAW


def test_same_json_is_by_meaning() -> None:
    assert same_json('{"a":1,"b":[1,2]}', '{"b":[1,2],"a":1.0}')
    assert not same_json('{"a":true}', '{"a":1}')
    assert not same_json('{"a":[1,2]}', '{"a":[2,1]}')


def test_a_field_the_controller_adds_is_not_a_difference() -> None:
    scene = Scene.parse(RAW)
    newer = scene.with_field("rhythmFeatureSource", 0)
    assert scene.same_scene(newer)
    assert scene.differences(newer) == ["rhythmFeatureSource"]
    assert not scene.same_scene(scene.with_field("hasOverlay", True))


def test_rename_changes_only_the_name() -> None:
    renamed = Scene.parse(RAW).with_name("Dusk")
    assert renamed.to_json() == RAW.replace('"Glow"', '"Dusk"')


def test_commands_put_the_command_first() -> None:
    sent = Scene.parse(RAW).command("add")
    assert sent.startswith('{"write":{"command":"add","animName":"Glow"')
    assert json.loads(command("delete", ("animName", "Glow"))) == {"write": {"command": "delete", "animName": "Glow"}}


def test_static_scene_holds_each_panel() -> None:
    scene = static_scene("Red", [(10, (255, 0, 0)), (20, (0, 0, 0))], 5)
    assert scene.anim_type == "static"
    assert scene.value("animData") == "2 10 1 255 0 0 0 5 20 1 0 0 0 0 5"


@pytest.mark.parametrize("bad", ["", "[]", '{"animName":', '{"a":1} trailing'])
def test_not_a_scene(bad: str) -> None:
    with pytest.raises(SceneError):
        Scene.parse(bad)
