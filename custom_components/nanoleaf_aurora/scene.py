"""A scene kept exactly as a controller sent it.

What a scene is made of differs between firmware versions, and only a controller knows what it will take back. So a scene is never rebuilt
from parts: it is the controller's own document, field by field in its order with each value's text untouched, and it goes back the way it
came. Copying a scene is reading it from one controller and adding it to another, nothing in between.
"""

from __future__ import annotations

import colorsys
import json
from typing import Any

FIELD_NAME = "animName"
FIELD_TYPE = "animType"
FIELD_PLUGIN_TYPE = "pluginType"
FIELD_PLUGIN_UUID = "pluginUuid"
FIELD_PLUGIN_OPTIONS = "pluginOptions"
FIELD_PALETTE = "palette"

PLUGIN_TYPE_RHYTHM = "rhythm"

# Fields a controller writes into a scene by itself when it stores one, whatever it was sent: firmware 5.3.2 adds rhythmFeatureSource to
# every scene, 5.2.1 has none. They are the firmware's bookkeeping, not the scene, so a scene and its copy on other firmware still match.
CONTROLLER_FIELDS = ("rhythmFeatureSource",)

_decoder = json.JSONDecoder()
_SPACE = " \t\n\r"


class SceneError(ValueError):
    """A scene that cannot be read."""


def _skip(text: str, i: int) -> int:
    while i < len(text) and text[i] in _SPACE:
        i += 1
    return i


def split_object(text: str) -> list[tuple[str, str]]:
    """The fields of a JSON object, each with its value's text as written. A name given twice keeps its first place and its last value."""
    i = _skip(text, 0)
    if text[i : i + 1] != "{":
        raise SceneError("not a JSON object")
    i = _skip(text, i + 1)

    fields: list[tuple[str, str]] = []
    index: dict[str, int] = {}
    if text[i : i + 1] == "}":
        i += 1
    else:
        while True:
            try:
                key, i = _decoder.raw_decode(text, i)
            except json.JSONDecodeError as err:
                raise SceneError(f"a field without a name: {err}") from err
            if not isinstance(key, str):
                raise SceneError("a field without a name")

            i = _skip(text, i)
            if text[i : i + 1] != ":":
                raise SceneError(f"field {key}: no value")
            i = _skip(text, i + 1)
            try:
                _, end = _decoder.raw_decode(text, i)
            except json.JSONDecodeError as err:
                raise SceneError(f"field {key}: {err}") from err
            raw = text[i:end]
            if key in index:
                fields[index[key]] = (key, raw)
            else:
                index[key] = len(fields)
                fields.append((key, raw))

            i = _skip(text, end)
            if text[i : i + 1] == ",":
                i = _skip(text, i + 1)
                continue
            if text[i : i + 1] == "}":
                i += 1
                break
            raise SceneError(f"after field {key}: expected , or }}")

    if _skip(text, i) != len(text):
        raise SceneError("more after the object")

    return fields


def split_array(text: str) -> list[str]:
    """The items of a JSON array, each as its text as written."""
    i = _skip(text, 0)
    if text[i : i + 1] != "[":
        raise SceneError("not a JSON array")
    i = _skip(text, i + 1)

    items: list[str] = []
    if text[i : i + 1] == "]":
        return items
    while True:
        try:
            _, end = _decoder.raw_decode(text, i)
        except json.JSONDecodeError as err:
            raise SceneError(str(err)) from err
        items.append(text[i:end])

        i = _skip(text, end)
        if text[i : i + 1] == ",":
            i = _skip(text, i + 1)
            continue
        if text[i : i + 1] == "]":
            return items
        raise SceneError("expected , or ]")


def compact(raw: str) -> str:
    """JSON text without the spaces between its parts; strings and numbers are left exactly as they are."""
    out: list[str] = []
    in_string = escaped = False
    for ch in raw:
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
            out.append(ch)
        elif ch not in _SPACE:
            out.append(ch)

    return "".join(out)


def indent(raw: str, step: str = "  ") -> str:
    """JSON text laid out a value a line, as a person would read it; strings and numbers are left exactly as they are."""
    text = compact(raw)
    out: list[str] = []
    depth = 0
    in_string = escaped = False
    for i, ch in enumerate(text):
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
        elif ch in "{[":
            out.append(ch)
            if text[i + 1 : i + 2] not in ("}", "]"):
                depth += 1
                out.append("\n" + step * depth)
        elif ch in "}]":
            if text[i - 1] not in "{[":
                depth -= 1
                out.append("\n" + step * depth)
            out.append(ch)
        elif ch == ",":
            out.append(",\n" + step * depth)
        elif ch == ":":
            out.append(": ")
        else:
            out.append(ch)

    return "".join(out)


def _meaning(value: Any) -> Any:
    """A value as what it means: 0 and 0.0 are the same number, true is not 1, and an object's fields have no order."""
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, int | float):
        return ("number", float(value))
    if isinstance(value, list):
        return ("list", tuple(_meaning(v) for v in value))
    if isinstance(value, dict):
        return ("object", frozenset((k, _meaning(v)) for k, v in value.items()))
    return value


def same_json(a: str, b: str) -> bool:
    """Whether two pieces of JSON text say the same thing."""
    try:
        return bool(_meaning(json.loads(a)) == _meaning(json.loads(b)))
    except ValueError:
        return a == b


class Scene:
    """One scene, as the controller wrote it."""

    __slots__ = ("_fields",)

    def __init__(self, fields: list[tuple[str, str]] | None = None) -> None:
        self._fields = list(fields or [])

    @classmethod
    def parse(cls, data: str | bytes) -> Scene:
        """A scene from JSON: what a controller sent, or a file saved from one."""
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        return cls(split_object(data))

    @classmethod
    def from_value(cls, value: dict[str, Any]) -> Scene:
        """A scene from a parsed object, for one that never came from a controller: a painted one, or one given to an action."""
        return cls([(k, json.dumps(v, separators=(",", ":"), ensure_ascii=False)) for k, v in value.items()])

    def to_json(self, lead: list[tuple[str, str]] | None = None) -> str:
        """The scene as JSON, fields in order, values untouched; lead goes in front, in place of any field of the same name."""
        lead = lead or []
        taken = {k for k, _ in lead}
        parts = [json.dumps(k, ensure_ascii=False) + ":" + compact(v) for k, v in [*lead, *((k, v) for k, v in self._fields if k not in taken)]]
        return "{" + ",".join(parts) + "}"

    def to_value(self) -> dict[str, Any]:
        """The scene as a parsed object, for showing it; not for sending it back."""
        return {k: json.loads(v) for k, v in self._fields}

    def __repr__(self) -> str:
        return f"Scene({self.name!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Scene) and not self.differences(other)

    __hash__ = None  # type: ignore[assignment]

    @property
    def fields(self) -> list[str]:
        return [k for k, _ in self._fields]

    def raw(self, key: str) -> str | None:
        """A field's value as the controller wrote it."""
        for k, v in self._fields:
            if k == key:
                return v
        return None

    def value(self, key: str, default: Any = None) -> Any:
        raw = self.raw(key)
        if raw is None:
            return default
        try:
            return json.loads(raw)
        except ValueError:
            return default

    def _text(self, key: str) -> str:
        value = self.value(key)
        return value if isinstance(value, str) else ""

    @property
    def name(self) -> str:
        return self._text(FIELD_NAME)

    @property
    def anim_type(self) -> str:
        return self._text(FIELD_TYPE)

    @property
    def plugin_type(self) -> str:
        return self._text(FIELD_PLUGIN_TYPE)

    @property
    def plugin_uuid(self) -> str:
        return self._text(FIELD_PLUGIN_UUID)

    @property
    def palette(self) -> list[dict[str, float]]:
        """The scene's colours, hue 0 to 360 and saturation and brightness 0 to 100; the documentation's examples spell it with a capital."""
        value = self.value(FIELD_PALETTE)
        if value is None:
            value = self.value("Palette")
        if not isinstance(value, list):
            return []
        return [c for c in value if isinstance(c, dict)]

    @property
    def colour(self) -> tuple[float, float] | None:
        """The one colour the scene is shown as, hue and saturation: its second, as the first is often a backdrop. The card picks the same."""
        palette = self.palette
        if not palette:
            return None

        c = palette[min(1, len(palette) - 1)]
        hue, sat = c.get("hue"), c.get("saturation")
        if not isinstance(hue, int | float) or not isinstance(sat, int | float):
            return None
        return float(hue), float(sat)

    @property
    def options(self) -> dict[str, Any]:
        """The settings of the motion the scene runs, by name."""
        value = self.value(FIELD_PLUGIN_OPTIONS)
        if not isinstance(value, list):
            return {}
        return {o["name"]: o.get("value") for o in value if isinstance(o, dict) and isinstance(o.get("name"), str)}

    def with_field(self, key: str, value: Any) -> Scene:
        """The scene with a field set, in its place if it has it and at the end if not."""
        raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        fields = list(self._fields)
        for n, (k, _) in enumerate(fields):
            if k == key:
                fields[n] = (key, raw)
                return Scene(fields)
        fields.append((key, raw))
        return Scene(fields)

    def with_name(self, name: str) -> Scene:
        return self.with_field(FIELD_NAME, name)

    def without(self, key: str) -> Scene:
        return Scene([(k, v) for k, v in self._fields if k != key])

    def differences(self, other: Scene) -> list[str]:
        """The fields the two do not share or hold different values for, this scene's first."""
        diff = [k for k, v in self._fields if (theirs := other.raw(k)) is None or not same_json(v, theirs)]
        diff += [k for k in other.fields if self.raw(k) is None]
        return diff

    def scene_differences(self, other: Scene) -> list[str]:
        """The differences as scenes: a field a controller adds by itself, which only one of the two has, does not count."""
        return [k for k in self.differences(other) if not (k in CONTROLLER_FIELDS and (self.raw(k) is None) != (other.raw(k) is None))]

    def same_scene(self, other: Scene) -> bool:
        return not self.scene_differences(other)

    def command(self, name: str, extra: list[tuple[str, Any]] | None = None) -> str:
        """The body of an effect command carrying the scene: the command first, as the documentation asks, then the scene's own fields."""
        lead = [("command", json.dumps(name))] + [(k, json.dumps(v, separators=(",", ":"), ensure_ascii=False)) for k, v in extra or []]
        return '{"write":' + self.to_json(lead) + "}"


def command(name: str, *args: tuple[str, Any]) -> str:
    """The body of an effect command that carries no scene."""
    return Scene().command(name, list(args))


def colour_rgb(colour: dict[str, float]) -> tuple[int, int, int]:
    """A palette colour as red, green and blue, 0 to 255 each."""
    hue = float(colour.get("hue", 0)) % 360 / 360
    sat = min(max(float(colour.get("saturation", 0)), 0), 100) / 100
    val = min(max(float(colour.get("brightness", 0)), 0), 100) / 100
    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
    return round(r * 255), round(g * 255), round(b * 255)


def static_scene(name: str, colours: list[tuple[int, tuple[int, int, int]]], transition_tenths: int = 0) -> Scene:
    """A scene that holds each panel at a colour: the documentation's static type. Without a name it is for showing, not keeping."""
    if not colours:
        raise SceneError("a painted scene needs at least one panel")

    parts = [str(len(colours))] + [f"{panel} 1 {r} {g} {b} 0 {max(0, transition_tenths)}" for panel, (r, g, b) in colours]
    value: dict[str, Any] = {}
    if name:
        value[FIELD_NAME] = name
    value |= {FIELD_TYPE: "static", "animData": " ".join(parts), "loop": False, "colorType": "HSB", FIELD_PALETTE: []}

    return Scene.from_value(value)
