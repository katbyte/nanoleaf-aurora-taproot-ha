"""Backups are in taproot's format, read-only, and checked when read."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from custom_components.nanoleaf_aurora.api import Client
from custom_components.nanoleaf_aurora.backup import BackupError, list_backups, read, take

from .fake import FakeController


async def run(func, *args):
    return await asyncio.to_thread(func, *args)


async def test_take_and_read(client: Client, fake: FakeController, tmp_path: Path) -> None:
    path = tmp_path / "main" / "20261220-101500"
    manifest = await take(client, path, run)
    assert manifest["running"] == fake.selected
    assert len(manifest["scenes"]) == len(fake.effects)

    back = read(path)
    assert [s.to_json() for s in back.scenes] == [s.to_json() for s in fake.effects]
    assert not os.access(path / "manifest.json", os.W_OK)
    assert json.loads((path / "info.json").read_text())["model"] == "NL22"
    assert [b["path"] for b in list_backups(tmp_path)] == ["main/20261220-101500"]


async def test_a_changed_file_is_noticed(client: Client, tmp_path: Path) -> None:
    path = tmp_path / "b"
    await take(client, path, run)
    scene = next((path / "scenes").iterdir())
    scene.chmod(0o600)
    scene.write_text(scene.read_text().replace("animName", "animname"))
    with pytest.raises(BackupError):
        read(path)


async def test_never_into_a_folder_that_holds_files(client: Client, tmp_path: Path) -> None:
    (tmp_path / "x").write_text("x")
    with pytest.raises(BackupError):
        await take(client, tmp_path, run)
