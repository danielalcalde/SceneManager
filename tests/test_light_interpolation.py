"""Regression tests for scene interpolation and Home Assistant service validation."""
import json
from unittest.mock import MagicMock

import pytest
import voluptuous as vol
from homeassistant.components.light import LIGHT_TURN_OFF_SCHEMA, LIGHT_TURN_ON_SCHEMA
from homeassistant.helpers import config_validation as cv
from homeassistant.util.yaml import parse_yaml

from custom_components.scene_manager.light import (
    AdaptiveSceneLight,
    _apply_interpolated_attribute,
)


@pytest.fixture
def interpolate_scene(hass, tmp_path):
    """Load real scene YAML and dispatch through HA's service validation."""
    hass.config.config_dir = str(tmp_path)
    config = {
        "interpolation_enabled": True,
        "mapping": {"scene.kitchen_low": 0, "scene.kitchen_high": 100},
    }
    store = MagicMock()
    store.get_virtual_light_config.return_value = config
    hass.data["scene_manager"] = {"store": store, "cycle_state": {}}
    calls = []

    async def record_call(call):
        calls.append((call.service, dict(call.data)))

    for service, schema in (
        ("turn_on", LIGHT_TURN_ON_SCHEMA),
        ("turn_off", LIGHT_TURN_OFF_SCHEMA),
    ):
        hass.services.async_register(
            "light", service, record_call,
            schema=vol.Schema(cv.make_entity_service_schema(schema)),
        )

    async def run(lower, upper, brightness=128):
        # JSON is valid YAML and is read through HA's real YAML loader.
        scenes = [
            {"name": "Kitchen Low", "entities": {"light.kitchen_counter": lower}},
            {"name": "Kitchen High", "entities": {"light.kitchen_counter": upper}},
        ]
        (tmp_path / "scenes.yaml").write_text(json.dumps(scenes))
        light = AdaptiveSceneLight(hass, "kitchen", "Kitchen")
        light.async_write_ha_state = MagicMock()
        await light.async_turn_on(brightness=brightness)
        # Service execution is deferred; checking async_turn_on alone misses errors.
        await light._active_task
        await hass.async_block_till_done()
        assert len(calls) == 1
        service, data = calls[0]
        assert service == "turn_on"
        assert data["entity_id"] == ["light.kitchen_counter"]
        return data

    return run


@pytest.mark.parametrize("off_first", [True, False])
async def test_interpolate_null_yaml_rgb(interpolate_scene, off_first):
    """A YAML RGB list paired with null must never be converted to an integer."""
    off = {"state": "off", "brightness": None, "color_mode": None, "rgb_color": None}
    on = {"state": "on", "brightness": 200, "color_mode": "rgb", "rgb_color": [255, 128, 64]}
    data = await interpolate_scene(off if off_first else on, on if off_first else off)
    assert data["rgb_color"] == (255, 128, 64)
    assert data["brightness"] == (100 if off_first else 99)


@pytest.mark.parametrize("brightness,expected", [(32, 25), (64, 50), (127, 99)])
@pytest.mark.parametrize("on_mode", ["color_temp", None])
async def test_dim_from_null_color_mode(interpolate_scene, brightness, expected, on_mode):
    """Off scenes must not cause both RGB and temperature to be sent."""
    off = {
        "state": "off", "brightness": None, "color_mode": None,
        "color_temp_kelvin": None, "rgb_color": None,
    }
    on = {
        "state": "on", "brightness": 200, "color_mode": on_mode,
        "color_temp_kelvin": 3000, "rgb_color": [255, 177, 110],
    }
    data = await interpolate_scene(off, on, brightness)
    assert data == {
        "entity_id": ["light.kitchen_counter"],
        "brightness": expected, "color_temp_kelvin": 3000,
    }


@pytest.mark.parametrize("legacy_only", [True, False])
async def test_temperature_uses_one_kelvin_descriptor(interpolate_scene, legacy_only):
    """Prefer Kelvin, converting old mired scenes when Kelvin is unavailable."""
    state = {
        "state": "on", "brightness": 200, "color_mode": "color_temp",
        "color_temp": 250, "rgb_color": [255, 206, 166],
    }
    if not legacy_only:
        state["color_temp_kelvin"] = 4000
    data = await interpolate_scene(state, state)
    assert data == {
        "entity_id": ["light.kitchen_counter"],
        "brightness": 200, "color_temp_kelvin": 4000,
    }


@pytest.mark.parametrize("lower,upper", [
    ({"rgb_color": None}, {"rgb_color": None}),
    ({"state": "off"}, {"rgb_color": None}),
    ({"rgb_color": None}, {"state": "off"}),
])
def test_null_colors_are_omitted(lower, upper):
    """Unknown colors must not become null service parameters or raise errors."""
    states = parse_yaml(json.dumps({"lower": lower, "upper": upper}))
    data = {}
    _apply_interpolated_attribute(data, "rgb_color", states["lower"], states["upper"], 0.5)
    assert data == {}


async def test_mixed_legacy_and_kelvin_temperatures(interpolate_scene):
    lower = {'state':'on','brightness':100,'color_mode':'color_temp','color_temp':250}
    upper = {'state':'on','brightness':200,'color_mode':'color_temp','color_temp_kelvin':3000}
    data = await interpolate_scene(lower, upper)
    assert data['color_temp_kelvin'] == 3498
    assert 'color_temp' not in data
