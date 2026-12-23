"""Actions on scenes, for automations and for the card: back up, restore, copy, push, rename, delete, paint, show, and keep in the library.

Every write goes by taproot's rules (writes.py). Each action takes dry_run, which reads as usual and sends no write, answering with what
would have been sent.
"""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import probatio

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.util.color import color_name_to_rgb
from homeassistant.util.json import JsonValueType

from .api import AuroraError, Client, Request
from .backup import BackupError, read as read_backup, take
from .const import DOMAIN
from .coordinator import AuroraCoordinator, backups_root, library_root
from .library import LibraryError, read_scene as read_library, write_scene as write_library
from .scene import Scene, SceneError, static_scene
from .writes import ADDED, REPLACED, UNCHANGED, Options, Report, WriteError, delete_scenes, push_scenes, rename_scene

ATTR_SCENE = "scene"
ATTR_SCENES = "scenes"
ATTR_FROM = "from_device_id"
ATTR_TO = "to_device_id"
ATTR_AS = "as_name"
ATTR_NEW_NAME = "new_name"
ATTR_FORCE = "force"
ATTR_SELECT = "select"
ATTR_DRY_RUN = "dry_run"
ATTR_BACKUP = "backup"
ATTR_PANELS = "panels"
ATTR_TRANSITION = "transition"
ATTR_SAVE_AS = "save_as"
ATTR_SCENE_DATA = "scene_data"

DEVICES = probatio.All(cv.ensure_list, [cv.string])
FLAGS = {probatio.Optional(ATTR_FORCE, default=False): cv.boolean, probatio.Optional(ATTR_DRY_RUN, default=False): cv.boolean}
START = {probatio.Optional(ATTR_SELECT, default=False): cv.boolean}

SCHEMAS = {
    "backup": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): DEVICES}),
    "restore": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): cv.string, probatio.Required(ATTR_BACKUP): cv.string, probatio.Optional(ATTR_SCENES): probatio.All(cv.ensure_list, [cv.string]), **FLAGS}),
    "copy_scene": probatio.Schema({probatio.Required(ATTR_FROM): cv.string, probatio.Required(ATTR_SCENE): cv.string, probatio.Required(ATTR_TO): DEVICES, probatio.Optional(ATTR_AS): cv.string, **FLAGS, **START}),
    "push_scene": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): DEVICES, probatio.Exclusive(ATTR_SCENE, "what"): cv.string, probatio.Exclusive(ATTR_SCENE_DATA, "what"): dict, probatio.Optional(ATTR_AS): cv.string, **FLAGS, **START}),
    "rename_scene": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): cv.string, probatio.Required(ATTR_SCENE): cv.string, probatio.Required(ATTR_NEW_NAME): cv.string, probatio.Optional(ATTR_DRY_RUN, default=False): cv.boolean}),
    "delete_scene": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): cv.string, probatio.Required(ATTR_SCENES): probatio.All(cv.ensure_list, [cv.string]), probatio.Optional(ATTR_FORCE, default=False): cv.boolean, probatio.Optional(ATTR_DRY_RUN, default=False): cv.boolean}),
    "paint": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): DEVICES, probatio.Required(ATTR_PANELS): dict, probatio.Optional(ATTR_TRANSITION, default=0): probatio.All(probatio.Coerce(float), probatio.Range(min=0, max=600)), probatio.Optional(ATTR_SAVE_AS): cv.string, **FLAGS}),
    "show_scene": probatio.Schema({probatio.Required(ATTR_DEVICE_ID): DEVICES, probatio.Exclusive(ATTR_SCENE, "what"): cv.string, probatio.Exclusive(ATTR_SCENE_DATA, "what"): dict, probatio.Optional(ATTR_DRY_RUN, default=False): cv.boolean}),
    "save_to_library": probatio.Schema({probatio.Exclusive(ATTR_DEVICE_ID, "where"): cv.string, probatio.Optional(ATTR_SCENE): cv.string, probatio.Exclusive(ATTR_SCENE_DATA, "where"): dict, probatio.Optional(ATTR_AS): cv.string}),
}


def _error(key: str, **placeholders: Any) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key, translation_placeholders={k: str(v) for k, v in placeholders.items()})


def _failed(err: Exception) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)})


def coordinator_for(hass: HomeAssistant, device_id: str) -> AuroraCoordinator:
    """The controller behind a device."""
    device = dr.async_get(hass).async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device is not None and device.config_entry_id else None
    coordinator = getattr(entry, "runtime_data", None) if entry is not None and entry.domain == DOMAIN else None
    if isinstance(coordinator, AuroraCoordinator):
        return coordinator

    # a controller the Nanoleaf integration also has is on that integration's device
    for ours in hass.config_entries.async_loaded_entries(DOMAIN):
        coordinator = getattr(ours, "runtime_data", None)
        if device is not None and isinstance(coordinator, AuroraCoordinator) and coordinator.core_device is not None and coordinator.core_device.id == device.id:
            return coordinator
    raise _error("not_a_controller_device", device=device_id)


def match_scene(held: list[str], typed: str) -> str:
    """The scene a person means, spelt as the controller spells it: exactly, or failing that the one it matches ignoring capitals."""
    typed = typed.strip()
    if typed in held:
        return typed
    near = [name for name in held if name.casefold() == typed.casefold()]
    if len(near) == 1:
        return near[0]
    if near:
        raise _error("scene_unclear", scene=typed, could_be=" or ".join(near))
    raise _error("no_such_scene", scene=typed)


class Writer:
    """One action's writes to one controller: its client, under a dry run when asked, and what was sent."""

    def __init__(self, hass: HomeAssistant, coordinator: AuroraCoordinator, dry_run: bool) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self.sent: list[Request] = []
        self.client: Client = coordinator.client.with_dry_run(self.sent.append) if dry_run else coordinator.client
        self.dry_run = dry_run

    def options(self, force: bool = False) -> Options:
        return Options(self.coordinator.config_entry.title, self.coordinator.backup_path(), self.hass.async_add_executor_job, force, self.dry_run)

    def answer(self, report: Report | None = None, **more: Any) -> dict[str, Any]:
        out = report.as_dict() if report else {"controller": self.coordinator.config_entry.title, "dry_run": self.dry_run}
        if self.dry_run:
            out["requests"] = [asdict(r) for r in self.sent]
        return out | more

    async def select_after(self, report: Report, name: str) -> None:
        """Starts a scene that is now there, when asked to."""
        if any(r.outcome in (ADDED, REPLACED, UNCHANGED) for r in report.results):
            try:
                await self.client.select_effect(name)
            except AuroraError as err:
                report.results[0].reason = f"it is there, but would not start: {err}"

    async def done(self) -> None:
        if not self.dry_run:
            await self.coordinator.async_refresh_scenes()


def _scene_given(hass: HomeAssistant, call: ServiceCall) -> Scene:
    """The scene an action names: from the library by name, or given whole."""
    if (data := call.data.get(ATTR_SCENE_DATA)) is not None:
        try:
            return Scene.from_value(data)
        except (SceneError, TypeError, ValueError) as err:
            raise _error("bad_scene", error=err) from err
    if (name := call.data.get(ATTR_SCENE)) is None:
        raise _error("bad_scene", error="say which scene: a library scene's name, or the scene itself")
    try:
        return read_library(library_root(hass), name).scene
    except LibraryError as err:
        raise _error("library_error", error=err) from err


def _backup_path(hass: HomeAssistant, given: str) -> Path:
    """A backup named under the backups folder, or anywhere Home Assistant is allowed to read."""
    root = backups_root(hass).resolve()
    path = Path(given)
    path = path.resolve() if path.is_absolute() else (root / path).resolve()
    if not (path.is_relative_to(root) or hass.config.is_allowed_path(str(path))):
        raise _error("bad_backup", error=f"{given} is outside the backups folder and not an allowed folder")
    return path


def _colour(value: Any) -> tuple[int, int, int]:
    if isinstance(value, list | tuple) and len(value) == 3 and all(isinstance(v, int) and 0 <= v <= 255 for v in value):
        return value[0], value[1], value[2]
    text = str(value).strip().lower()
    if text in ("off", "black", "none"):
        return 0, 0, 0
    hexed = text.removeprefix("#")
    if len(hexed) == 6:
        try:
            return int(hexed[0:2], 16), int(hexed[2:4], 16), int(hexed[4:6], 16)
        except ValueError:
            pass
    try:
        return color_name_to_rgb(text)
    except ValueError:
        raise _error("bad_colour", colour=value) from None


def paint_colours(layout: dict[str, Any], panels: dict[str, Any]) -> list[tuple[int, tuple[int, int, int]]]:
    """Panel ids to colours, "all" for every panel; later ones win, so all=off then one red is one red panel and the rest off."""
    ids = sorted(p["panelId"] for p in layout.get("positionData", []) if p.get("shapeType") != 1)  # the Rhythm module has no light
    chosen: dict[int, tuple[int, int, int]] = {}
    for key, value in panels.items():
        colour = _colour(value)
        if str(key).lower() == "all":
            chosen |= dict.fromkeys(ids, colour)
            continue
        try:
            panel = int(key)
        except ValueError:
            panel = -1
        if panel not in ids:
            raise _error("bad_panel", panel=key, panels=", ".join(map(str, ids)))
        chosen[panel] = colour
    return [(panel, chosen[panel]) for panel in ids if panel in chosen]


def async_setup_services(hass: HomeAssistant) -> None:
    async def backup(call: ServiceCall) -> ServiceResponse:
        out: list[JsonValueType] = []
        for device_id in call.data[ATTR_DEVICE_ID]:
            coordinator = coordinator_for(hass, device_id)
            path = coordinator.backup_path()
            try:
                manifest = await take(coordinator.client, path, hass.async_add_executor_job)
            except BackupError as err:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="backup_failed", translation_placeholders={"error": str(err)}) from err
            out.append({"controller": coordinator.config_entry.title, "path": str(path.relative_to(backups_root(hass))), "scenes": len(manifest["scenes"]), "running": manifest["running"]})
        return {"backups": out}

    async def restore(call: ServiceCall) -> ServiceResponse:
        writer = Writer(hass, coordinator_for(hass, call.data[ATTR_DEVICE_ID]), call.data[ATTR_DRY_RUN])
        try:
            saved = await hass.async_add_executor_job(read_backup, _backup_path(hass, call.data[ATTR_BACKUP]))
        except BackupError as err:
            raise _error("bad_backup", error=err) from err
        scenes = saved.scenes
        if wanted := call.data.get(ATTR_SCENES):
            scenes = [s for s in scenes if s.name in wanted]
            if missing := set(wanted) - {s.name for s in scenes}:
                raise _error("bad_backup", error=f"the backup holds no scene called {', '.join(sorted(missing))}")
        try:
            report = await push_scenes(writer.client, scenes, writer.options(call.data[ATTR_FORCE]))
        except WriteError as err:
            raise _failed(err) from err
        await writer.done()
        return writer.answer(report)

    async def copy_scene(call: ServiceCall) -> ServiceResponse:
        source = coordinator_for(hass, call.data[ATTR_FROM])
        name = match_scene(source.data.effects_list, call.data[ATTR_SCENE])
        # the controller a scene comes from is only read: its client could not write if it tried
        try:
            scene = await source.client.with_dry_run(lambda _: None).effect(name)
        except AuroraError as err:
            raise _failed(err) from err
        if as_name := call.data.get(ATTR_AS):
            scene = scene.with_name(as_name)
        out: list[JsonValueType] = []
        for device_id in call.data[ATTR_TO]:
            target = coordinator_for(hass, device_id)
            if target is source and not as_name:
                raise _error("copy_to_itself", controller=source.config_entry.title)
            out.append(await _push(hass, target, scene, call))
        return {"results": out}

    async def push_scene(call: ServiceCall) -> ServiceResponse:
        scene = _scene_given(hass, call)
        if as_name := call.data.get(ATTR_AS):
            scene = scene.with_name(as_name)
        return {"results": [await _push(hass, coordinator_for(hass, d), scene, call) for d in call.data[ATTR_DEVICE_ID]]}

    async def rename(call: ServiceCall) -> ServiceResponse:
        writer = Writer(hass, coordinator_for(hass, call.data[ATTR_DEVICE_ID]), call.data[ATTR_DRY_RUN])
        name = match_scene(writer.coordinator.data.effects_list, call.data[ATTR_SCENE])
        try:
            report = await rename_scene(writer.client, name, call.data[ATTR_NEW_NAME], writer.options())
        except WriteError as err:
            raise _failed(err) from err
        await writer.done()
        return writer.answer(report)

    async def delete(call: ServiceCall) -> ServiceResponse:
        writer = Writer(hass, coordinator_for(hass, call.data[ATTR_DEVICE_ID]), call.data[ATTR_DRY_RUN])
        names = [match_scene(writer.coordinator.data.effects_list, n) for n in call.data[ATTR_SCENES]]
        try:
            report = await delete_scenes(writer.client, names, writer.options(call.data[ATTR_FORCE]))
        except WriteError as err:
            raise _failed(err) from err
        await writer.done()
        return writer.answer(report)

    async def paint(call: ServiceCall) -> ServiceResponse:
        out: list[JsonValueType] = []
        tenths = round(call.data[ATTR_TRANSITION] * 10)
        for device_id in call.data[ATTR_DEVICE_ID]:
            writer = Writer(hass, coordinator_for(hass, device_id), call.data[ATTR_DRY_RUN])
            colours = paint_colours(writer.coordinator.data.section("panelLayout", "layout"), call.data[ATTR_PANELS])
            try:
                await writer.client.display_effect(static_scene("", colours, tenths))
            except AuroraError as err:
                raise _failed(err) from err
            painted = {str(panel): "#{:02x}{:02x}{:02x}".format(*rgb) for panel, rgb in colours}
            if save_as := call.data.get(ATTR_SAVE_AS):
                try:
                    report = await push_scenes(writer.client, [static_scene(save_as, colours, tenths)], writer.options(call.data[ATTR_FORCE]))
                except WriteError as err:
                    raise _failed(err) from err
                await writer.done()
                out.append(writer.answer(report, painted=painted))
            else:
                out.append(writer.answer(painted=painted))
        return {"results": out}

    async def show_scene(call: ServiceCall) -> ServiceResponse:
        scene = _scene_given(hass, call)
        out: list[JsonValueType] = []
        for device_id in call.data[ATTR_DEVICE_ID]:
            writer = Writer(hass, coordinator_for(hass, device_id), call.data[ATTR_DRY_RUN])
            try:
                await writer.client.display_effect(scene.without("command"))
            except AuroraError as err:
                raise _failed(err) from err
            out.append(writer.answer())
        return {"results": out}

    async def save_to_library(call: ServiceCall) -> ServiceResponse:
        if (device_id := call.data.get(ATTR_DEVICE_ID)) is not None:
            coordinator = coordinator_for(hass, device_id)
            name = match_scene(coordinator.data.effects_list, call.data.get(ATTR_SCENE, ""))
            try:
                scene = await coordinator.client.with_dry_run(lambda _: None).effect(name)
            except AuroraError as err:
                raise _failed(err) from err
        else:
            scene = _scene_given(hass, call)
        if as_name := call.data.get(ATTR_AS):
            scene = scene.with_name(as_name)
        try:
            path = await hass.async_add_executor_job(write_library, library_root(hass), scene.without("command"))
        except (LibraryError, OSError) as err:
            raise _error("library_error", error=err) from err
        return {"scene": scene.name, "file": path.name}

    handlers = {"backup": backup, "restore": restore, "copy_scene": copy_scene, "push_scene": push_scene, "rename_scene": rename, "delete_scene": delete, "paint": paint, "show_scene": show_scene, "save_to_library": save_to_library}
    for name, handler in handlers.items():
        hass.services.async_register(DOMAIN, name, handler, schema=SCHEMAS[name], supports_response=SupportsResponse.OPTIONAL)


async def _push(hass: HomeAssistant, coordinator: AuroraCoordinator, scene: Scene, call: ServiceCall) -> dict[str, Any]:
    """Puts one scene on one controller, and starts it there when asked."""
    writer = Writer(hass, coordinator, call.data[ATTR_DRY_RUN])
    try:
        report = await push_scenes(writer.client, [scene], writer.options(call.data[ATTR_FORCE]))
    except WriteError as err:
        return writer.answer(error=str(err))
    if call.data[ATTR_SELECT]:
        await writer.select_after(report, scene.name)
    await writer.done()
    return writer.answer(report)
