"""Saves everything a controller holds to a folder, and reads it back, in the same format as taproot's backups.

Every scene is its own file, exactly as the controller sent it, with what the controller says about itself beside them. A backup is never
written over: its files are read-only, and taking one into a folder that already holds something is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from typing import Any

from .api import AuroraError, Client
from .scene import Scene, SceneError, compact

MANIFEST = "manifest.json"
SCENES = "scenes"
ALL_SCENES = "all-scenes.json"
INFO = "info.json"
PLUGINS = "plugins.json"

STAMP = "%Y%m%d-%H%M%S"


class BackupError(Exception):
    """A backup that could not be taken or read."""


@dataclass
class Backup:
    """A backup read back from disk. manifest is None for a folder of scene files with no manifest, which is still a backup."""

    path: Path
    manifest: dict[str, Any] | None
    scenes: list[Scene]


def backup_dir(root: Path, controller: str, at: datetime) -> Path:
    """Where a backup taken now goes: a folder named for the second, or name-2, name-3 and so on when one is taken within the same second."""
    base = root / controller / at.strftime(STAMP)
    path = base
    for n in range(2, 1000):
        if not path.exists():
            break
        path = Path(f"{base}-{n}")
    return path


def file_name(scene: str, taken: set[str]) -> str:
    """A scene's file: its own name with the characters a file system would not take swapped out, and a number where two would clash."""
    base = "".join("_" if ch in "/\\:" or ch < " " else ch for ch in scene)
    if base in ("", ".", ".."):
        base = "_"
    name = base
    n = 2
    while name.lower() in taken:  # some file systems fold case
        name = f"{base} ({n})"
        n += 1
    taken.add(name.lower())
    return name + ".json"


async def take(client: Client, path: Path, run_in_executor: Any) -> dict[str, Any]:
    """Reads everything from the controller and writes it into path, which must not hold anything yet.

    Each scene is asked for by itself and checked against the answer for all of them, so a scene that reads two ways is caught here, while
    the controller still has it, rather than at a restore. Everything is read before anything is written, so a controller that drops off
    part way leaves no half backup.
    """
    if await run_in_executor(_holds_files, path):
        raise BackupError(f"{path} already holds files: a backup is never written over")

    try:
        info_text = await client.info_text()
        info = json.loads(info_text)
        every = await client.effects()
        plugins = await client.plugins()
        scenes = []
        for name in info.get("effects", {}).get("effectsList", []):
            scene = await client.effect(name)
            listed = next((s for s in every if s.name == name), None)
            if listed is None or listed != scene:
                raise BackupError(f"scene {name!r} reads differently by itself than among all of them: not saving a backup that cannot be trusted")
            scenes.append(scene)
    except AuroraError as err:
        raise BackupError(f"reading the controller: {err}") from err

    manifest = {
        "controller": {"name": info.get("name", ""), "ip": client.host, "model": info.get("model", ""), "serialNo": info.get("serialNo", ""), "firmwareVersion": info.get("firmwareVersion", "")},
        "taken": datetime.now().astimezone().isoformat(timespec="seconds"),
        "running": info.get("effects", {}).get("select", ""),
        "scenes": [],
        "files": {},
    }
    all_text = '{"animations":[' + ",".join(s.to_json() for s in every) + "]}"
    await run_in_executor(_write, path, manifest, compact(info_text), json.dumps({"plugins": plugins}, separators=(",", ":"), ensure_ascii=False), all_text, scenes)

    return manifest


def _holds_files(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def _write(path: Path, manifest: dict[str, Any], info: str, plugins: str, all_scenes: str, scenes: list[Scene]) -> None:
    (path / SCENES).mkdir(parents=True, exist_ok=True, mode=0o700)

    def save(rel: str, text: str) -> int:
        data = text.encode("utf-8")
        target = path / rel
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        manifest["files"][rel] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        return len(data)

    save(INFO, info)
    save(PLUGINS, plugins)
    save(ALL_SCENES, all_scenes)
    taken: set[str] = set()
    for scene in scenes:
        rel = f"{SCENES}/{file_name(scene.name, taken)}"
        size = save(rel, scene.to_json())
        manifest["scenes"].append({"name": scene.name, "file": rel, "animType": scene.anim_type, "pluginType": scene.plugin_type, "pluginUuid": scene.plugin_uuid, "colours": len(scene.palette), "bytes": size})

    fd = os.open(path / MANIFEST, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


def read(path: Path) -> Backup:
    """A backup, checked: every file the manifest lists must be there with the checksum it had when it was taken."""
    manifest: dict[str, Any] | None = None
    try:
        manifest = json.loads((path / MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as err:
        raise BackupError(f"{path}: the manifest cannot be read: {err}") from err

    if manifest is not None:
        for rel, want in manifest.get("files", {}).items():
            try:
                data = (path / rel).read_bytes()
            except OSError as err:
                raise BackupError(f"the backup is missing {rel}") from err
            if hashlib.sha256(data).hexdigest() != want.get("sha256"):
                raise BackupError(f"{rel} has changed since the backup was taken: its checksum does not match the manifest")
        files = [path / s["file"] for s in manifest.get("scenes", [])]
    else:
        files = sorted((path / SCENES).glob("*.json"))
        if not files:
            raise BackupError(f"{path} is not a backup: no {MANIFEST} and no {SCENES}/*.json")

    scenes = []
    for f in files:
        try:
            scene = Scene.parse(f.read_bytes())
        except (OSError, SceneError, UnicodeDecodeError) as err:
            raise BackupError(f"{f.name}: {err}") from err
        if not scene.name:
            raise BackupError(f"{f.name}: a scene with no name")
        scenes.append(scene)

    return Backup(path, manifest, scenes)


def list_backups(root: Path) -> list[dict[str, Any]]:
    """The backups under root, newest first: every folder two levels down that holds a manifest."""
    out = []
    for manifest_path in root.glob(f"*/*/{MANIFEST}"):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"controller": manifest_path.parent.parent.name, "path": str(manifest_path.parent.relative_to(root)), "taken": manifest.get("taken", ""), "scenes": len(manifest.get("scenes", []))})
    out.sort(key=lambda b: (b["taken"], b["path"]), reverse=True)
    return out
