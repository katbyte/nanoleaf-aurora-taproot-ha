"""taproot's rules for writing to a controller, against the fake."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from custom_components.nanoleaf_aurora.api import Client
from custom_components.nanoleaf_aurora.backup import read
from custom_components.nanoleaf_aurora.library import read_scene
from custom_components.nanoleaf_aurora.writes import ADDED, DELETED, REFUSED, RENAMED, REPLACED, UNCHANGED, Options, WriteError, delete_scenes, push_scenes, rename_scene

from .fake import FakeController

NORTHERN = read_scene(Path("/nonexistent"), "kt Northern Lights").scene


async def run(func, *args):
    return await asyncio.to_thread(func, *args)


def options(tmp_path: Path, **kw) -> Options:
    return Options("test", tmp_path / "backup", run, **kw)


async def test_push_a_new_scene(client: Client, fake: FakeController, tmp_path: Path) -> None:
    scene = NORTHERN.with_name("Copied")
    report = await push_scenes(client, [scene], options(tmp_path))
    assert [r.outcome for r in report.results] == [ADDED]
    assert report.results[0].reads_back == []
    assert fake.effect("Copied").to_json() == scene.to_json()
    # backed up before the write, with what was there then
    assert "Copied" not in [s.name for s in read(tmp_path / "backup").scenes]


async def test_the_same_scene_again_writes_nothing(client: Client, fake: FakeController, tmp_path: Path) -> None:
    there = fake.effect("Flames")
    report = await push_scenes(client, [there.with_field("rhythmFeatureSource", 0)], options(tmp_path))
    assert [r.outcome for r in report.results] == [UNCHANGED]
    assert fake.writes() == []
    assert not (tmp_path / "backup").exists()


async def test_a_different_scene_of_the_same_name_needs_force(client: Client, fake: FakeController, tmp_path: Path) -> None:
    other = NORTHERN.with_name("Flames")
    report = await push_scenes(client, [other], options(tmp_path))
    assert report.results[0].outcome == REFUSED
    assert fake.writes() == []

    report = await push_scenes(client, [other], options(tmp_path, force=True))
    assert report.results[0].outcome == REPLACED
    assert fake.effect("Flames").to_json() == other.to_json()


async def test_a_scene_for_a_motion_it_lacks_is_refused(client: Client, fake: FakeController, tmp_path: Path) -> None:
    scene = NORTHERN.with_name("Odd").with_field("pluginUuid", "00000000-0000-0000-0000-000000000000")
    report = await push_scenes(client, [scene], options(tmp_path))
    assert report.results[0].outcome == REFUSED
    assert fake.writes() == []


async def test_a_dry_run_backs_up_nothing_and_writes_nothing(client: Client, fake: FakeController, tmp_path: Path) -> None:
    sent = []
    report = await push_scenes(client.with_dry_run(sent.append), [NORTHERN.with_name("New")], options(tmp_path, dry_run=True))
    assert report.results[0].outcome == ADDED
    assert len(sent) == 1
    assert fake.writes() == []
    assert not (tmp_path / "backup").exists()


async def test_rename(client: Client, fake: FakeController, tmp_path: Path) -> None:
    report = await rename_scene(client, "Forest", "Woods", options(tmp_path))
    assert report.results[0].outcome == RENAMED
    assert "Woods" in fake.names()
    assert "Forest" not in fake.names()

    report = await rename_scene(client, fake.selected, "Other", options(tmp_path / "2"))
    assert report.results[0].outcome == REFUSED


async def test_delete_needs_force_and_spares_the_running_scene(client: Client, fake: FakeController, tmp_path: Path) -> None:
    report = await delete_scenes(client, ["Forest"], options(tmp_path))
    assert report.results[0].outcome == REFUSED
    assert "Forest" in fake.names()

    report = await delete_scenes(client, ["Forest", fake.selected], options(tmp_path, force=True))
    assert [r.outcome for r in report.results] == [DELETED, REFUSED]
    assert "Forest" not in fake.names()
    assert "Forest" in [s.name for s in read(tmp_path / "backup").scenes]


async def test_a_failed_backup_writes_nothing(client: Client, fake: FakeController, tmp_path: Path) -> None:
    (tmp_path / "backup").mkdir()
    (tmp_path / "backup" / "something").write_text("x")
    with pytest.raises(WriteError):
        await push_scenes(client, [NORTHERN.with_name("New")], options(tmp_path))
    assert fake.writes() == []
