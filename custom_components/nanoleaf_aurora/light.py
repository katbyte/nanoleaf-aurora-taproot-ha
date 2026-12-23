"""The panels as a light: power, brightness, one colour or one white, and the controller's scenes as effects."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_COLOR_TEMP_KELVIN, ATTR_EFFECT, ATTR_HS_COLOR, ATTR_TRANSITION, EFFECT_OFF, ColorMode, LightEntity, LightEntityFeature
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.restore_state import RestoreEntity

from .api import AuroraError
from .const import CONF_SCENE_COLOUR, DOMAIN, RESERVED_EFFECTS
from .coordinator import AuroraConfigEntry, AuroraCoordinator, AuroraData
from .entity import AuroraEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(hass: HomeAssistant, entry: AuroraConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    async_add_entities([AuroraLight(entry.runtime_data)])


def to_ha(level: int) -> int:
    """The controller's brightness, 0 to 100, as Home Assistant's, 0 to 255."""
    return round(level * 255 / 100)


def to_controller(brightness: float) -> int:
    return max(0, min(100, round(brightness * 100 / 255)))


class AuroraLight(AuroraEntity, LightEntity, RestoreEntity):
    _attr_name = None
    _attr_translation_key = "panels"
    _doubles_core = True
    # a triangle of panels, from the card's script; icons.json takes only Material Design Icons. An icon set in the entity's settings wins
    _attr_icon = "nanoleaf-aurora:panels"
    _attr_supported_color_modes = {ColorMode.HS, ColorMode.COLOR_TEMP}
    _attr_supported_features = LightEntityFeature.EFFECT | LightEntityFeature.TRANSITION

    def __init__(self, coordinator: AuroraCoordinator) -> None:
        super().__init__(coordinator, "")
        ct = coordinator.data.state.get("ct") or {}
        self._attr_min_color_temp_kelvin = int(ct.get("min") or 1200)
        self._attr_max_color_temp_kelvin = int(ct.get("max") or 6500)
        # the brightness to come back to after a fade to nothing, and the turning off at the end of a fade
        self._last_level = 100
        self._off_later: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) and (level := last.attributes.get("last_level")):
            self._last_level = int(level)

    @property
    def _data(self) -> AuroraData:
        return self.coordinator.data

    @property
    def is_on(self) -> bool:
        return bool(self._data.value("on", False))

    @callback
    def _handle_coordinator_update(self) -> None:
        if (level := int(self._data.value("brightness", 0))) > 0:
            self._last_level = level
        super()._handle_coordinator_update()

    @property
    def brightness(self) -> int:
        return to_ha(int(self._data.value("brightness", 0)))

    @property
    def hs_color(self) -> tuple[float, float]:
        # the controller keeps the last single colour while a scene plays, so a scene's own is the truer one, and tints the icon to match
        if self.coordinator.config_entry.options.get(CONF_SCENE_COLOUR, True) and (effect := self.effect) != EFFECT_OFF and (scene := self._data.scene(effect)) and (colour := scene.colour):
            return colour
        return float(self._data.value("hue", 0)), float(self._data.value("sat", 0))

    @property
    def color_temp_kelvin(self) -> int:
        return int(self._data.value("ct", 4000))

    @property
    def color_mode(self) -> ColorMode:
        # Home Assistant has no colour mode for a scene: like core, a scene reads as hs
        return ColorMode.COLOR_TEMP if self._data.state.get("colorMode") == "ct" else ColorMode.HS

    @property
    def effect_list(self) -> list[str]:
        return self._data.effects_list

    @property
    def effect(self) -> str:
        selected = self._data.selected
        if self._data.state.get("colorMode") != "effect" or not selected or selected in RESERVED_EFFECTS:
            return EFFECT_OFF
        return selected

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"last_level": self._last_level}

    def _cancel_off(self) -> None:
        if self._off_later:
            self._off_later()
            self._off_later = None

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_off()
        await super().async_will_remove_from_hass()

    async def async_turn_on(self, **kwargs: Any) -> None:
        client = self.coordinator.client
        effect = kwargs.get(ATTR_EFFECT)
        transition = int(kwargs.get(ATTR_TRANSITION) or 0)
        self._cancel_off()
        was_on = self.is_on
        try:
            if not was_on and transition:
                # from nothing, so the panels come up over the time rather than at once
                await client.set_brightness(0)
            if not was_on:
                await client.set_on(True)
            if effect and effect != EFFECT_OFF:
                if effect not in self.effect_list:
                    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_such_scene", translation_placeholders={"scene": effect})
                # the scene playing is left to play: asking again would start it over, as a Home Assistant scene does each time it is set
                if not (was_on and effect == self.effect):
                    await client.select_effect(effect)
            elif (hs := kwargs.get(ATTR_HS_COLOR)) is not None:
                await client.set_hue(round(hs[0]) % 360)
                await client.set_saturation(round(hs[1]))
            elif (kelvin := kwargs.get(ATTR_COLOR_TEMP_KELVIN)) is not None:
                await client.set_color_temperature(max(self.min_color_temp_kelvin, min(self.max_color_temp_kelvin, int(kelvin))))

            if ATTR_BRIGHTNESS in kwargs:
                await client.set_brightness(max(1, to_controller(kwargs[ATTR_BRIGHTNESS])), transition)
            elif transition or int(self._data.value("brightness", 0)) == 0:
                # a fade in, or coming back from a fade to nothing: to where it was
                await client.set_brightness(self._last_level, transition)
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        client = self.coordinator.client
        transition = int(kwargs.get(ATTR_TRANSITION) or 0)
        self._cancel_off()
        try:
            if transition:
                # the controller fades brightness only: down to nothing over the time, then off, and the level kept to come back to
                self._last_level = int(self._data.value("brightness", 0)) or self._last_level
                await client.set_brightness(0, transition)
                self._off_later = async_call_later(self.hass, transition, self._off_after_fade)
            else:
                await client.set_on(False)
        except AuroraError as err:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="write_failed", translation_placeholders={"error": str(err)}) from err
        await self.coordinator.async_request_refresh()

    async def _off_after_fade(self, _now: Any) -> None:
        self._off_later = None
        try:
            await self.coordinator.client.set_on(False)
        except AuroraError:
            pass  # the next reading shows it as it is
        await self.coordinator.async_request_refresh()
