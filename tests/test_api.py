"""Authorization and validation of Scene Manager websocket commands."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.exceptions import Unauthorized

from custom_components.scene_manager import api


@pytest.mark.parametrize("handler,method,payload", [
    (api.ws_save_schedules, "async_update_area_schedules", {"schedules": []}),
    (api.ws_save_rotation_config, "async_update_rotation_config", {}),
    (api.ws_save_virtual_light_config, "async_update_virtual_light_config", {"config": {}}),
])
async def test_configuration_writes_require_admin(hass, handler, method, payload):
    store = MagicMock()
    write = AsyncMock()
    setattr(store, method, write)
    hass.data["scene_manager"] = {"store": store}
    connection = MagicMock()
    connection.user.is_admin = False
    with pytest.raises(Unauthorized):
        handler(hass, connection, {"id": 1, "area_id": "kitchen", **payload})
    await asyncio.sleep(0)
    write.assert_not_awaited()


@pytest.mark.parametrize("handler,key,value", [
    (api.ws_save_schedules, "schedules", [7]),
    (api.ws_save_schedules, "schedules", [{"scene_id":"scene.day", "start_type":"time", "start_time":"99:99"}]),
    (api.ws_save_virtual_light_config, "config", {"mapping":{"scene.day":None}}),
    (api.ws_save_virtual_light_config, "config", {"mapping":{"scene.day":101}}),
    (api.ws_save_virtual_light_config, "config", {"double_trigger_delay":-1}),
])
def test_invalid_configuration_is_rejected(handler, key, value):
    import voluptuous as vol
    with pytest.raises(vol.Invalid):
        handler._ws_schema({"id":1, "type":handler._ws_command,
                            "area_id":"kitchen", key:value})


@pytest.mark.parametrize("handler,method,payload,expected", [
    (api.ws_save_schedules, "async_update_area_schedules", {"schedules":[]}, []),
    (api.ws_save_rotation_config, "async_update_rotation_config", {}, {"excluded_scenes":[],"scene_order":[]}),
    (api.ws_save_virtual_light_config, "async_update_virtual_light_config", {"config":{"enabled":True}}, {"enabled":True}),
])
async def test_admin_can_save_configuration(hass, handler, method, payload, expected):
    store = MagicMock()
    write = AsyncMock()
    setattr(store, method, write)
    hass.data['scene_manager'] = {'store':store}
    connection = MagicMock()
    connection.user.is_admin = True
    handler(hass, connection, {'id':1,'area_id':'kitchen',**payload})
    await asyncio.sleep(0)
    write.assert_awaited_once_with('kitchen', expected)
    connection.send_result.assert_called_once_with(1, {'success':True})
    connection.async_handle_exception.assert_not_called()
