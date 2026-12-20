"""A canned Light Panels controller for tests, ported from taproot's: a web server on 127.0.0.1 that answers as a real NL22 on firmware
5.2.1 did (fixtures/), and remembers what is done to it. No test talks to a real controller.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from aiohttp import web

from custom_components.nanoleaf_aurora.scene import Scene, split_array, split_object

FIXTURES = Path(__file__).parent / "fixtures"
DEFAULT_FIXTURE = "nl22-5.2.1"

EVENT_STATE, EVENT_LAYOUT, EVENT_EFFECTS = 1, 2, 3
ATTR_ON, ATTR_BRIGHTNESS = 1, 2
ATTR_ORIENTATION = 2
ATTR_SELECTED = 1

# effect commands that only ask, and change nothing
ASKS_ONLY = {"request", "requestAll", "requestPlugins"}


@dataclass
class Received:
    method: str
    # the path after the token; "/new" for a token request
    path: str
    body: str

    @property
    def command(self) -> str:
        try:
            write = json.loads(self.body).get("write") or {}
        except (ValueError, AttributeError):
            return ""
        return write.get("command", "") if isinstance(write, dict) else ""


class FakeController:
    """Start it with start(), stop it with stop(); host is its address once started."""

    def __init__(self, fixture: str = DEFAULT_FIXTURE) -> None:
        folder = FIXTURES / fixture
        self.info: dict[str, Any] = json.loads((folder / "info.json").read_text())
        animations = dict(split_object((folder / "effects.json").read_text()))["animations"]
        self.effects: list[Scene] = [Scene.parse(raw) for raw in split_array(animations)]
        self.plugins_text = (folder / "plugins.json").read_text()

        self.state: dict[str, Any] = self.info["state"]
        self.selected: str = self.info["effects"]["select"]
        self.orientation: dict[str, int] = self.info["panelLayout"]["globalOrientation"]
        self.layout: dict[str, Any] = self.info["panelLayout"]["layout"]
        self.rhythm: dict[str, Any] = self.info["rhythm"]
        # how many pieces an answer is sent in, with a pause between, as a real controller's longer answers arrive
        self.pieces = 1

        self.firmware: dict[str, Any] = {}
        self.triggered = 0
        self.buttons = self.fade = self.plr = True

        self.tokens: set[str] = set()
        self.issued = 0
        self.pairing = False
        self.pair_after = -1
        self.requests: list[Received] = []
        self.failures: dict[str, int] = {}
        self.watchers: set[asyncio.Queue[str]] = set()
        # set once something listens for events
        self.listening = asyncio.Event()

        self._runner: web.AppRunner | None = None
        self.host = ""

    # ---- running ---------------------------------------------------------------------------------------------------------------------

    async def start(self) -> None:
        app = web.Application()
        app.router.add_route("*", "/{tail:.*}", self._serve)
        self._runner = web.AppRunner(app, handle_signals=False, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.host = f"127.0.0.1:{port}"

    async def stop(self) -> None:
        for queue in list(self.watchers):
            queue.put_nowait("")
        if self._runner:
            await self._runner.cleanup()
            self._runner = None

    # ---- what a test sets up ---------------------------------------------------------------------------------------------------------

    def token(self) -> str:
        """A token the controller accepts, as if paired some time ago."""
        self.issued += 1
        token = f"{self.issued:032d}"
        self.tokens.add(token)
        return token

    def pair(self) -> None:
        """Opens the pairing window, as holding the power button does."""
        self.pairing = True

    def fail(self, method: str, path: str, status: int) -> None:
        """Answers status to that method on that path until told 0; method "command" fails one effect command by name."""
        if status:
            self.failures[f"{method} {path}"] = status
        else:
            self.failures.pop(f"{method} {path}", None)

    def set_firmware_upgrade(self, available: bool, version: str | None) -> None:
        self.firmware = {"firmwareAvailability": available, "newFirmwareVersion": version}

    def emit(self, kind: int, attr: int, value: Any) -> None:
        """An event, as a change made at the controller itself sends."""
        self._broadcast([_event(kind, attr, value)])

    # ---- what a test checks ----------------------------------------------------------------------------------------------------------

    def writes(self) -> list[Received]:
        return [r for r in self.requests if r.method != "GET" and r.command not in ASKS_ONLY]

    def names(self) -> list[str]:
        return [s.name for s in self.effects]

    def effect(self, name: str) -> Scene | None:
        return next((s for s in self.effects if s.name == name), None)

    def put_effect(self, scene: Scene) -> None:
        self._store(scene)

    # ---- serving ---------------------------------------------------------------------------------------------------------------------

    async def _serve(self, request: web.Request) -> web.StreamResponse:
        body = await request.text()
        rest = request.path.removeprefix("/api/v1")
        if rest == request.path:
            return web.Response(status=404)

        if rest == "/new":
            self.requests.append(Received(request.method, rest, body))
            return self._new_token(request.method)

        token, _, path = rest.removeprefix("/").partition("/")
        path = "/" + path if _ else ""
        got = Received(request.method, path, body)
        self.requests.append(got)

        status = self.failures.get(f"{request.method} {path}") or self.failures.get(f"command {got.command}")
        if token not in self.tokens:
            return web.Response(status=401)
        if status:
            return web.Response(status=status)
        if path == "/events" and request.method == "GET":
            return await self._events(request)

        status, answer, events = self._handle(request.method, path, token, body)
        self._broadcast(events)
        if answer is None:
            return web.Response(status=status)
        text = answer if isinstance(answer, str) else json.dumps(answer, separators=(",", ":"))
        if self.pieces <= 1:
            return web.Response(status=status, text=text, content_type="application/json")

        data = text.encode()
        res = web.StreamResponse(status=status, headers={"Content-Type": "application/json"})
        res.content_length = len(data)
        await res.prepare(request)
        size = -(-len(data) // self.pieces)
        for start in range(0, len(data), size):
            await res.write(data[start : start + size])
            await asyncio.sleep(0.02)
        await res.write_eof()
        return res

    def _new_token(self, method: str) -> web.Response:
        if method != "POST":
            return web.Response(status=404)
        if not self.pairing and self.pair_after == 0:
            self.pairing, self.pair_after = True, -1
        if not self.pairing:
            if self.pair_after > 0:
                self.pair_after -= 1
            return web.Response(status=403)  # as a real one: 403 with nothing in it
        self.pairing = False
        return web.json_response({"auth_token": self.token()})

    def _whole(self) -> dict[str, Any]:
        out = dict(self.info)
        out["state"] = self.state
        out["effects"] = {"effectsList": self.names(), "select": self.selected}
        out["panelLayout"] = {"globalOrientation": self.orientation, "layout": self.layout}
        out["rhythm"] = self.rhythm
        # as a real one: the whole answer says {} here even while GET /firmwareUpgrade says an update is waiting
        out["firmwareUpgrade"] = {}
        return out

    def _handle(self, method: str, path: str, token: str, body: str) -> tuple[int, Any, list[str]]:
        get, put = method == "GET", method == "PUT"
        if path == "" and method == "DELETE":
            self.tokens.discard(token)
            return 204, None, []
        if path == "/" and get:
            return 200, self._whole(), []
        if path == "/identify" and put:
            return 204, None, []
        if path == "/firmwareUpgrade" and get:
            return 200, self.firmware, []
        if path == "/firmwareUpgrade" and put:
            if _loads(body).get("command") != "triggerFirmwareUpgrade":
                return 400, None, []
            self.triggered += 1
            return 204, None, []
        if path == "/state" and get:
            return 200, self.state, []
        if path == "/state" and put:
            return self._put_state(_loads(body))
        if path == "/effects/effectsList" and get:
            return 200, self.names(), []
        if path == "/effects/select" and get:
            return 200, json.dumps(self.selected), []
        if path == "/effects" and put:
            return self._put_effects(body)
        if path == "/panelLayout/layout" and get:
            return 200, self.layout, []
        if path == "/panelLayout" and put:
            change = _loads(body).get("globalOrientation") or {}
            if not _apply(self.orientation, change):
                return 422, None, []
            return 204, None, [_event(EVENT_LAYOUT, ATTR_ORIENTATION, self.orientation["value"])]
        if path == "/rhythm/rhythmMode" and put:
            mode = _loads(body).get("rhythmMode")
            if not isinstance(mode, int):
                return 400, None, []
            self.rhythm["rhythmMode"] = mode
            return 204, None, []
        return 404, None, []

    def _put_state(self, changes: dict[str, Any]) -> tuple[int, Any, list[str]]:
        if not changes:
            return 400, None, []
        events = []
        for key, change in changes.items():
            if key == "on":
                if not isinstance(change, dict) or not isinstance(change.get("value"), bool):
                    return 422, None, []
                self.state["on"]["value"] = change["value"]
                events.append(_event(EVENT_STATE, ATTR_ON, change["value"]))
            elif key in ("brightness", "hue", "sat", "ct"):
                if not _apply(self.state[key], change):
                    return 422, None, []
                if key == "brightness":
                    events.append(_event(EVENT_STATE, ATTR_BRIGHTNESS, self.state[key]["value"]))
                else:
                    self.state["colorMode"] = "ct" if key == "ct" else "hs"
                    self.selected = "*Solid*"
            else:
                return 400, None, []
        return 204, None, events

    def _put_effects(self, body: str) -> tuple[int, Any, list[str]]:
        parsed = _loads(body)
        if isinstance(parsed.get("select"), str):
            if parsed["select"] not in self.names():
                return 404, None, []
            return 204, None, self._run(parsed["select"])
        if not isinstance(parsed.get("write"), dict):
            return 400, None, []

        # the scene's fields are kept as sent, so what is read back is what was written, byte for byte
        write = Scene(split_object(dict(split_object(body))["write"]))
        command, name = write.value("command", ""), write.name
        if command == "request":
            found = self.effect(name)
            return (200, found.to_json(), []) if found else (404, None, [])
        if command == "requestAll":
            return 200, '{"animations":[' + ",".join(s.to_json() for s in self.effects) + "]}", []
        if command == "requestPlugins":
            return 200, self.plugins_text, []
        if command == "add":
            if not name:
                return 400, None, []
            self._store(write.without("command"))
            return 204, None, []
        if command == "delete":
            found = self.effect(name)
            if not found:
                return 404, None, []
            self.effects.remove(found)
            return 204, None, []
        if command == "rename":
            found, to = self.effect(name), write.value("newName", "")
            if not found or not to:
                return 404, None, []
            self.effects.remove(found)
            self._store(found.with_name(to))
            return 204, None, []
        if command == "display":
            if write.anim_type == "static":
                if "animData" not in write.fields:
                    return 400, None, []
                return 204, None, self._run("*Static*")
            return 204, None, self._run("*Dynamic*")
        if command in ("enableAllControllerButtons", "disableAllControllerButtons"):
            self.buttons = command.startswith("enable")
            return 204, None, []
        if command in ("enableSceneChangeAnimation", "disableSceneChangeAnimation"):
            self.fade = command.startswith("enable")
            return 204, None, []
        if command == "setPLRConfig":
            if not isinstance(write.value("PLRConfig"), bool):
                return 400, None, []
            self.plr = write.value("PLRConfig")
            return 204, None, []
        return 400, None, []

    def _store(self, scene: Scene) -> None:
        """Keeps a scene under its name, in the order a controller lists them: by byte, so capitals first."""
        if found := self.effect(scene.name):
            self.effects[self.effects.index(found)] = scene
            return
        self.effects.append(scene)
        self.effects.sort(key=lambda s: s.name.encode())

    def _run(self, name: str) -> list[str]:
        self.selected = name
        self.state["colorMode"] = "effect"
        return [_event(EVENT_EFFECTS, ATTR_SELECTED, name)]

    def _broadcast(self, events: list[str]) -> None:
        for note in events:
            for queue in self.watchers:
                queue.put_nowait(note)

    async def _events(self, request: web.Request) -> web.StreamResponse:
        res = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream"})
        await res.prepare(request)
        queue: asyncio.Queue[str] = asyncio.Queue()
        self.watchers.add(queue)
        self.listening.set()
        try:
            while note := await queue.get():
                await res.write(note.encode())
        finally:
            self.watchers.discard(queue)
        return res


def _loads(body: str) -> dict[str, Any]:
    try:
        out = json.loads(body)
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _apply(ranged: dict[str, int], change: Any) -> bool:
    """Moves a ranged value as the documentation says: a value outside the range is refused, an increment stops at the limits."""
    if not isinstance(change, dict):
        return False
    if isinstance(change.get("value"), int) and not isinstance(change["value"], bool):
        if not ranged.get("min", 0) <= change["value"] <= ranged.get("max", 1 << 30):
            return False
        ranged["value"] = change["value"]
        return True
    if isinstance(change.get("increment"), int):
        ranged["value"] = max(ranged.get("min", 0), min(ranged.get("max", 1 << 30), ranged["value"] + change["increment"]))
        return True
    return False


def _event(kind: int, attr: int, value: Any) -> str:
    return f"id: {kind}\ndata: {json.dumps({'events': [{'attr': attr, 'value': value}]})}\n\n"
