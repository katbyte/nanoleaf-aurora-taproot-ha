"""Scenes kept apart from any controller: the ones built in, and files in the config folder, in the format taproot's library uses.

Each file is one scene in the controller's own format, so a file taproot scene dump wrote can be dropped in, and one kept here can be pushed
by taproot. A file there of a built-in scene's name stands in for it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .backup import file_name
from .scene import Scene, SceneError, indent

BUILT_IN = Path(__file__).parent / "scenes"


class LibraryError(Exception):
    """A library scene that cannot be found, read or kept."""


@dataclass
class Entry:
    name: str
    scene: Scene
    file: Path
    built_in: bool = False


def list_scenes(root: Path) -> list[Entry]:
    """Every scene in the library, by name. A file that is not a scene is skipped: the folder is one a person may put things in."""
    out: dict[str, Entry] = {}
    for path, built_in in [*((p, True) for p in sorted(BUILT_IN.glob("*.json"))), *((p, False) for p in sorted(root.glob("*.json")) if root.is_dir())]:
        try:
            scene = Scene.parse(path.read_bytes())
        except (OSError, SceneError, UnicodeDecodeError):
            continue
        if scene.name:
            out[scene.name] = Entry(scene.name, scene, path, built_in)

    return sorted(out.values(), key=lambda e: e.name.lower())


def read_scene(root: Path, name: str) -> Entry:
    for entry in list_scenes(root):
        if entry.name == name:
            return entry
    raise LibraryError(f"the library has no scene called {name!r}")


def write_scene(root: Path, scene: Scene) -> Path:
    """Keeps a scene in the library, over the file of the same scene if there is one."""
    if not scene.name:
        raise LibraryError("a scene needs a name")
    root.mkdir(parents=True, exist_ok=True)

    path = None
    taken: set[str] = set()
    for entry in list_scenes(root):
        if entry.built_in:
            continue  # its file is in the integration, not the folder: a file of its name is the one that stands in for it
        taken.add(entry.file.stem.lower())
        if entry.name == scene.name:
            path = entry.file
    if path is None:
        path = root / file_name(scene.name, taken)
    path.write_text(indent(scene.to_json()) + "\n", encoding="utf-8")

    return path


def delete_scene(root: Path, name: str) -> None:
    entry = read_scene(root, name)
    if entry.built_in:
        raise LibraryError("the scene is built in and cannot be deleted; a library scene of the same name stands in for it")
    entry.file.unlink()
