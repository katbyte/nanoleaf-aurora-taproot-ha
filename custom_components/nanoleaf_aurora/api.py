"""A client for the local API of Nanoleaf Aurora Light Panels (NL22), ported from taproot's Go SDK.

It talks to one controller on the local network over plain HTTP on port 16021, with the token in the path. The token is never logged or
put in an error: paths are shown with a placeholder in its place.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
import json
import logging
from typing import Any

import aiohttp

from .const import PORT
from .scene import Scene, SceneError, command, split_array, split_object

_LOGGER = logging.getLogger(__name__)

API = "/api/v1"
TIMEOUT = aiohttp.ClientTimeout(total=30)
STREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=None)
MAX_ANSWER = 8 << 20

# what the event stream reports
EVENT_STATE = 1
EVENT_LAYOUT = 2
EVENT_EFFECTS = 3

STATE_ATTRS = {1: "on", 2: "brightness", 3: "hue", 4: "sat", 5: "ct", 6: "colorMode"}
LAYOUT_ATTRS = {1: "layout", 2: "globalOrientation"}

RHYTHM_MICROPHONE = 0
RHYTHM_AUX = 1

# the commands that travel as writes but only ask
ASKS = ("request", "requestAll", "requestPlugins", "getShortIdMap", "getAdjacencyData")


class AuroraError(Exception):
    """Something went wrong talking to a controller."""


class CannotConnect(AuroraError):
    """The controller did not answer."""


class NotPairing(AuroraError):
    """The controller is not handing out tokens: nobody has held its power button."""


class StatusError(AuroraError):
    """The controller answered with anything but success."""

    def __init__(self, method: str, path: str, status: int, body: str = "") -> None:
        self.method, self.path, self.status, self.body = method, path, status, body
        msg = f"{method} {path}: HTTP {status}"
        if body:
            msg += f": {body}"
        if status == 401:
            msg += " (the controller does not know this token: it was deleted, or the controller was reset)"
        elif status == 422:
            msg += " (the controller understood the request and refused its contents)"
        super().__init__(msg)

    @property
    def not_found(self) -> bool:
        return self.status == 404

    @property
    def unauthorized(self) -> bool:
        return self.status == 401


@dataclass
class Request:
    """A write the client would have sent, under a dry run. The path has the token taken out."""

    method: str
    path: str
    body: str


@dataclass
class Event:
    """One change the controller reports as it happens."""

    kind: int
    attr: int
    value: Any


def host_port(host: str) -> str:
    """What a person types for a controller, as host:port."""
    h = host.strip().removeprefix("http://").rstrip("/")
    if not h:
        raise ValueError("a controller address is required")
    if h.startswith("["):
        return h if "]:" in h else f"{h}:{PORT}"
    if h.count(":") == 1:
        return h
    if ":" in h:
        return f"[{h}]:{PORT}"
    return f"{h}:{PORT}"


async def _whole(res: aiohttp.ClientResponse, shown: str) -> bytes:
    """The whole answer, however many pieces it arrives in; a read takes only what has arrived so far. Over MAX_ANSWER is an AuroraError."""
    out = bytearray()
    async for piece in res.content.iter_chunked(64 << 10):
        out += piece
        if len(out) > MAX_ANSWER:
            raise AuroraError(f"{shown}: the answer is over {MAX_ANSWER} bytes")
    return bytes(out)


class Client:
    """Talks to one controller. With dry_run set, every write is handed to it instead of sent, and reads go as usual."""

    def __init__(self, session: aiohttp.ClientSession, host: str, token: str = "", dry_run: Callable[[Request], None] | None = None) -> None:
        self._session = session
        self.host = host_port(host)
        self._token = token
        self._dry_run = dry_run

    @property
    def base(self) -> str:
        return f"http://{self.host}"

    def with_dry_run(self, record: Callable[[Request], None]) -> Client:
        """A copy of the client that sends no writes."""
        return Client(self._session, self.host, self._token, record)

    async def _send(self, method: str, path: str, body: str | None = None, changes: bool = False, token: bool = True) -> str | None:
        """One request; the answer's text, empty when there was none, None when a dry run kept it."""
        if token and not self._token:
            raise AuroraError("no token for this controller")
        full = f"{API}/{self._token}{path}" if token else f"{API}{path}"
        shown = path or "/"

        if changes and self._dry_run is not None:
            self._dry_run(Request(method, f"{API}/<token>{path}" if token else full, body or ""))
            return None

        headers = {"Content-Type": "application/json"} if body is not None else None
        try:
            async with self._session.request(method, self.base + full, data=body.encode() if body is not None else None, headers=headers, timeout=TIMEOUT, allow_redirects=False) as res:
                if res.status < 200 or res.status > 299:
                    preview = (await res.content.read(300)).decode(errors="replace").strip()
                    raise StatusError(method, shown, res.status, preview)
                data = await _whole(res, f"{method} {shown}")
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            # the error may carry the url, and with it the token: keep what went wrong and drop where
            raise CannotConnect(f"{method} {shown} on {self.host}: {type(err).__name__}") from None

        return data.decode("utf-8", errors="replace")

    async def _get(self, path: str) -> Any:
        text = await self._send("GET", path)
        return self._decode("GET", path, text)

    async def _read[T](self, path: str, kind: type[T]) -> T:
        """What the controller answers at a path, which must be the kind of thing it sends there; anything else is an AuroraError."""
        out = await self._get(path)
        if not isinstance(out, kind):
            raise AuroraError(f"GET {path or '/'}: the controller sent {type(out).__name__} where it sends {kind.__name__}")
        return out

    def _decode(self, method: str, path: str, text: str | None) -> Any:
        if not text or not text.strip():
            raise AuroraError(f"{method} {path or '/'}: the controller answered with nothing where it sends data")
        try:
            return json.loads(text)
        except ValueError as err:
            raise AuroraError(f"{method} {path or '/'}: reading the answer: {err}") from err

    async def _put(self, path: str, body: Any) -> None:
        await self._send("PUT", path, body if isinstance(body, str) else json.dumps(body), changes=True)

    async def _ask(self, body: str) -> str:
        """An effect command that only reads: it travels as a write but changes nothing, so it is sent under a dry run too."""
        text = await self._send("PUT", "/effects", body)
        if not text or not text.strip():
            raise AuroraError("PUT /effects: the controller answered with nothing where it sends data")
        return text

    # ---- the token -------------------------------------------------------------------------------------------------------------------

    async def new_token(self) -> str:
        """Asks for a token, which the controller hands out for about 30 seconds after its power button is held 5 to 7 seconds."""
        try:
            text = await self._send("POST", "/new", changes=True, token=False)
        except StatusError as err:
            if err.status in (401, 403):
                raise NotPairing("the controller is not handing out tokens: hold its power button for 5 to 7 seconds until the light flashes") from None
            raise
        if text is None:
            return ""
        token = self._decode("POST", "/new", text).get("auth_token")
        if not isinstance(token, str) or not token:
            raise AuroraError("POST /new: the controller answered without a token")
        return token

    async def delete_token(self) -> None:
        """Has the controller forget this client's token; nothing else works afterwards."""
        await self._send("DELETE", "", changes=True)

    # ---- reading ---------------------------------------------------------------------------------------------------------------------

    async def info(self) -> dict[str, Any]:
        """Everything the controller says about itself in one answer."""
        return await self._read("/", dict)

    async def info_text(self) -> str:
        """The same answer as the controller sent it, for a backup."""
        text = await self._send("GET", "/")
        self._decode("GET", "/", text)
        return text or ""

    async def state(self) -> dict[str, Any]:
        return await self._read("/state", dict)

    async def effect_names(self) -> list[str]:
        return await self._read("/effects/effectsList", list)

    async def selected_effect(self) -> str:
        return await self._read("/effects/select", str)

    async def layout(self) -> dict[str, Any]:
        return await self._read("/panelLayout/layout", dict)

    async def firmware_upgrade(self) -> dict[str, Any]:
        """What the controller says about a firmware update; {} means it has not heard from Nanoleaf's cloud, not that it is up to date."""
        out = await self._get("/firmwareUpgrade")
        return out if isinstance(out, dict) else {}

    async def effect(self, name: str) -> Scene:
        """One scene by name, exactly as held. A name it does not hold is a StatusError that is not_found."""
        text = await self._ask(command("request", ("animName", name)))
        try:
            return Scene.parse(text)
        except SceneError as err:
            raise AuroraError(f"reading scene {name!r}: {err}") from err

    async def effects(self) -> list[Scene]:
        """Every scene the controller holds, each exactly as held."""
        text = await self._ask(command("requestAll"))
        try:
            animations = dict(split_object(text)).get("animations")
            return [Scene.parse(item) for item in split_array(animations)] if animations else []
        except SceneError as err:
            raise AuroraError(f"reading the scenes: {err}") from err

    async def plugins(self) -> list[dict[str, Any]]:
        """The motions the controller has; a scene can only run on a controller that has the one it names."""
        text = await self._ask(command("requestPlugins", ("version", "2.0")))
        out = self._decode("PUT", "/effects", text)
        plugins = out.get("plugins") if isinstance(out, dict) else None
        return plugins if isinstance(plugins, list) else []

    # ---- power, brightness, colour --------------------------------------------------------------------------------------------------

    async def set_on(self, on: bool) -> None:
        await self._put("/state", {"on": {"value": on}})

    async def set_brightness(self, value: int, duration: int = 0) -> None:
        """Brightness 0 to 100; a duration in seconds has the controller move there over that long."""
        change: dict[str, int] = {"value": value}
        if duration > 0:
            change["duration"] = duration
        await self._put("/state", {"brightness": change})

    async def set_hue(self, value: int) -> None:
        """Hue 0 to 360; turns every panel one colour, in place of the scene."""
        await self._put("/state", {"hue": {"value": value}})

    async def set_saturation(self, value: int) -> None:
        await self._put("/state", {"sat": {"value": value}})

    async def set_color_temperature(self, kelvin: int) -> None:
        """A white of that temperature, 1200 to 6500 kelvin, on every panel in place of the scene."""
        await self._put("/state", {"ct": {"value": kelvin}})

    async def set_orientation(self, degrees: int) -> None:
        """How the whole layout is turned to match the wall, 0 to 360; a scene's direction follows it."""
        await self._put("/panelLayout", {"globalOrientation": {"value": degrees}})

    async def set_rhythm_mode(self, mode: int) -> None:
        """What the Rhythm module listens to: RHYTHM_MICROPHONE or RHYTHM_AUX."""
        await self._put("/rhythm/rhythmMode", {"rhythmMode": mode})

    async def identify(self) -> None:
        """Flashes the panels, to tell one controller from another."""
        await self._send("PUT", "/identify", changes=True)

    # ---- scenes ----------------------------------------------------------------------------------------------------------------------

    async def select_effect(self, name: str) -> None:
        await self._put("/effects", {"select": name})

    async def add_effect(self, scene: Scene) -> None:
        """Stores a scene under its name. One there of that name is replaced without a word: look first."""
        if not scene.name:
            raise AuroraError("a scene needs a name to be added")
        await self._put("/effects", scene.command("add"))

    async def delete_effect(self, name: str) -> None:
        await self._put("/effects", command("delete", ("animName", name)))

    async def rename_effect(self, name: str, new_name: str) -> None:
        await self._put("/effects", command("rename", ("animName", name), ("newName", new_name)))

    async def display_effect(self, scene: Scene) -> None:
        """Shows a scene without storing it; the controller goes back to its own when another starts."""
        await self._put("/effects", scene.command("display"))

    # ---- what the app sends that the documentation does not list ---------------------------------------------------------------------

    async def trigger_firmware_upgrade(self) -> None:
        """Has the controller fetch and install the firmware Nanoleaf's cloud has for it, as the app's update button does."""
        await self._put("/firmwareUpgrade", {"command": "triggerFirmwareUpgrade"})

    async def set_controller_buttons(self, enabled: bool) -> None:
        await self._put("/effects", command("enableAllControllerButtons" if enabled else "disableAllControllerButtons"))

    async def set_scene_transition(self, enabled: bool) -> None:
        await self._put("/effects", command("enableSceneChangeAnimation" if enabled else "disableSceneChangeAnimation"))

    async def set_power_loss_recovery(self, on: bool) -> None:
        await self._put("/effects", command("setPLRConfig", ("PLRConfig", on)))

    # ---- changes as they happen ------------------------------------------------------------------------------------------------------

    async def events(self, kinds: tuple[int, ...] = (EVENT_STATE, EVENT_LAYOUT, EVENT_EFFECTS)) -> AsyncIterator[Event]:
        """Each change of those kinds, as it happens, until the controller ends the stream."""
        if not self._token:
            raise AuroraError("no token for this controller")
        url = f"{self.base}{API}/{self._token}/events?id={','.join(str(k) for k in kinds)}"
        try:
            async with self._session.get(url, headers={"Accept": "text/event-stream"}, timeout=STREAM_TIMEOUT, allow_redirects=False) as res:
                if res.status != 200:
                    raise StatusError("GET", "/events", res.status)
                kind = 0
                async for line in res.content:
                    field, _, value = line.decode("utf-8", errors="replace").partition(":")
                    value = value.strip()
                    if field == "id":
                        kind = int(value) if value.isdigit() else 0
                    elif field == "data":
                        try:
                            batch = json.loads(value)
                        except ValueError:
                            continue  # not something this knows how to read: skip it rather than end the stream
                        for e in batch.get("events", []) if isinstance(batch, dict) else []:
                            if isinstance(e, dict):
                                yield Event(kind, int(e.get("attr", 0)), e.get("value"))
        except (aiohttp.ClientError, OSError) as err:
            raise CannotConnect(f"GET /events on {self.host}: {type(err).__name__}") from None
