"""Puts scenes onto a controller, renames and deletes them, without losing anything that is already there.

A controller replaces a scene of the same name without a word, and has no undo. So before anything is sent this looks at what the
controller holds: a scene that is already there and the same is left alone, one that is there and different is refused unless told to
replace it, and before the first write the whole controller is backed up. After a write the scene is read back and compared with what
was sent. These are taproot's rules, word for word where it can be.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .api import AuroraError, Client
from .backup import BackupError, take
from .scene import Scene

ADDED = "added"
REPLACED = "replaced"
DELETED = "deleted"
RENAMED = "renamed"
UNCHANGED = "unchanged"
REFUSED = "refused"
FAILED = "failed"

WROTE = (ADDED, REPLACED, DELETED, RENAMED)


class WriteError(Exception):
    """A write that could not get as far as deciding what to do: a controller that cannot be read, a backup that cannot be taken."""


@dataclass
class Result:
    """What happened to one scene."""

    scene: str
    outcome: str = ""
    to: str = ""
    reason: str = ""
    differs: list[str] = field(default_factory=list)
    reads_back: list[str] = field(default_factory=list)


@dataclass
class Report:
    """What a write did, to one controller."""

    controller: str
    results: list[Result] = field(default_factory=list)
    backup: str = ""
    dry_run: bool = False

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["results"] = [{k: v for k, v in r.items() if v not in ("", [])} for r in out["results"]]
        return out

    @property
    def wrote(self) -> int:
        return sum(1 for r in self.results if r.outcome in WROTE)


@dataclass
class Options:
    """How to write: which controller, where its backups go, whether to replace, and whether the client sends nothing."""

    controller: str
    backup_path: Path
    executor: Any
    force: bool = False
    dry_run: bool = False


async def _back_up(client: Client, report: Report, opt: Options, doing: str) -> None:
    report.backup = str(opt.backup_path)
    if opt.dry_run:
        return
    try:
        await take(client, opt.backup_path, opt.executor)
    except BackupError as err:
        report.backup = ""
        raise WriteError(f"backing up {opt.controller} before {doing}: {err} (nothing was written)") from err


async def push_scenes(client: Client, scenes: list[Scene], opt: Options) -> Report:
    """Puts scenes onto the controller, in order. A scene it refuses is in the report, and the rest still go."""
    report = Report(opt.controller, dry_run=opt.dry_run)
    try:
        held = await client.effects()
        plugins = await client.plugins()
    except AuroraError as err:
        raise WriteError(f"reading what {opt.controller} holds: {err}") from err
    have = {p.get("uuid") for p in plugins}

    # decide everything first, so the backup is taken once and only when something will be written
    write: list[tuple[Result, Scene]] = []
    for given in scenes:
        # a file saved from a write carries the command it went with, which is no part of the scene
        scene = given.without("command")
        res = Result(scene.name)
        there = next((h for h in held if h.name == scene.name), None)
        if not scene.name:
            res.outcome, res.reason = REFUSED, "the scene has no name"
        elif scene.plugin_uuid and scene.plugin_uuid not in have:
            res.outcome, res.reason = REFUSED, f"the controller does not have the motion the scene runs ({scene.plugin_uuid}), so it could not play it"
        elif there is not None and there.same_scene(scene):
            res.outcome = UNCHANGED
        elif there is not None and not opt.force:
            res.outcome, res.differs = REFUSED, there.scene_differences(scene)
            res.reason = f"a different scene of that name is already there (differs in {', '.join(res.differs)}): force replaces it"
        elif there is not None:
            res.outcome, res.differs = REPLACED, there.scene_differences(scene)
            write.append((res, scene))
        else:
            res.outcome = ADDED
            write.append((res, scene))
        report.results.append(res)
    if not write:
        return report

    await _back_up(client, report, opt, "writing to it")
    for res, scene in write:
        try:
            await client.add_effect(scene)
        except AuroraError as err:
            res.outcome, res.reason = FAILED, str(err)
            continue
        if opt.dry_run:
            continue
        try:
            back = await client.effect(scene.name)
        except AuroraError as err:
            res.outcome, res.reason = FAILED, f"the controller took it but does not give it back: {err}"
            continue
        res.reads_back = back.scene_differences(scene)

    return report


async def rename_scene(client: Client, name: str, new_name: str, opt: Options) -> Report:
    """Gives a scene another name. Nothing is lost, so it needs no force, but a name another scene has is refused, the running one is left
    alone, the controller is backed up first, and afterwards the scene is read back under its new name.
    """
    report = Report(opt.controller, dry_run=opt.dry_run)
    res = Result(name, to=new_name)
    try:
        held = await client.effect_names()
        running = await client.selected_effect()
    except AuroraError as err:
        raise WriteError(f"reading what {opt.controller} holds: {err}") from err

    new_name = new_name.strip()
    res.to = new_name
    if name not in held:
        res.outcome, res.reason = REFUSED, "the controller holds no scene of that name"
    elif not new_name:
        res.outcome, res.reason = REFUSED, "the new name is empty"
    elif new_name == name:
        res.outcome, res.reason = UNCHANGED, "that is its name already"
    elif new_name in held:
        res.outcome, res.reason = REFUSED, f"the controller already holds a scene called {new_name!r}"
    elif name == running:
        res.outcome, res.reason = REFUSED, "it is the scene that is running: start another first"
    else:
        res.outcome = RENAMED
    report.results.append(res)
    if res.outcome != RENAMED:
        return report

    try:
        before = await client.effect(name)
    except AuroraError as err:
        raise WriteError(f"reading {name!r} from {opt.controller}: {err}") from err
    await _back_up(client, report, opt, "renaming on it")

    try:
        await client.rename_effect(name, new_name)
    except AuroraError as err:
        res.outcome, res.reason = FAILED, str(err)
        return report
    if opt.dry_run:
        return report

    # the controller says yes to a rename; whether the scene is now under the new name, and still the same, is for it to say
    try:
        left = await client.effect_names()
        if new_name not in left:
            res.outcome, res.reason = FAILED, "the controller took the rename and holds no scene of the new name"
        elif name in left:
            res.outcome, res.reason = FAILED, "the controller took the rename and still holds the scene under its old name"
        else:
            res.reads_back = (await client.effect(new_name)).scene_differences(before.with_name(new_name))
    except AuroraError as err:
        res.outcome, res.reason = FAILED, f"the controller took it but does not give it back: {err}"

    return report


async def delete_scenes(client: Client, names: list[str], opt: Options) -> Report:
    """Takes scenes off the controller. Nothing goes without force, the running scene never goes, the controller is backed up first, and
    afterwards it is asked whether each has really gone. A backup's scenes can be put back with the restore action.
    """
    report = Report(opt.controller, dry_run=opt.dry_run)
    try:
        held = await client.effect_names()
        running = await client.selected_effect()
    except AuroraError as err:
        raise WriteError(f"reading what {opt.controller} holds: {err}") from err

    doomed: list[Result] = []
    for name in names:
        res = Result(name)
        if name not in held:
            res.outcome, res.reason = REFUSED, "the controller holds no scene of that name"
        elif name == running:
            res.outcome, res.reason = REFUSED, "it is the scene that is running: start another first"
        elif not opt.force:
            res.outcome, res.reason = REFUSED, "not deleted without force"
        else:
            res.outcome = DELETED
            doomed.append(res)
        report.results.append(res)
    if not doomed:
        return report

    await _back_up(client, report, opt, "deleting from it")
    for res in doomed:
        try:
            await client.delete_effect(res.scene)
        except AuroraError as err:
            res.outcome, res.reason = FAILED, str(err)
    if opt.dry_run:
        return report

    try:
        left = await client.effect_names()
    except AuroraError as err:
        raise WriteError(f"reading what {opt.controller} holds after deleting: {err}") from err
    for res in doomed:
        if res.outcome == DELETED and res.scene in left:
            res.outcome, res.reason = FAILED, "the controller took the delete and still holds the scene"

    return report
