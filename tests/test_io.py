"""Keep scene file reads away from Home Assistant's event loop."""
import asyncio
import threading
from unittest.mock import MagicMock

from homeassistant.helpers import entity_registry as er
from custom_components.scene_manager import api, light


async def test_brightness_reads_run_in_executor(hass, monkeypatch):
    entry = er.async_get(hass).async_get_or_create('scene','homeassistant','scene-id')
    main_thread = threading.get_ident()
    threads = []
    def lookup(*args):
        threads.append(threading.get_ident())
        return {'light.bulb': {'state':'on','brightness':100}}
    monkeypatch.setattr(light, '_get_scene_entity_states', lookup)
    result = hass.loop.create_future()
    connection = MagicMock()
    connection.send_result.side_effect = lambda _, data: result.set_result(data)
    api.ws_get_scene_brightnesses(hass, connection, {'id':1})
    assert await asyncio.wait_for(result, 2) == {entry.entity_id:100}
    assert threads and all(thread != main_thread for thread in threads)


async def test_cycle_sorting_reads_run_in_executor(hass, monkeypatch):
    from homeassistant.helpers import area_registry as ar
    from custom_components.scene_manager.services import async_setup_services

    area = ar.async_get(hass).async_create('Kitchen')
    registry = er.async_get(hass)
    entry = registry.async_get_or_create('scene','homeassistant','scene-id')
    registry.async_update_entity(entry.entity_id, area_id=area.id)
    store = MagicMock()
    store.get_rotation_config.return_value = {}
    store.get_virtual_light_config.return_value = {}
    hass.data['scene_manager'] = {'store':store}
    main_thread, threads = threading.get_ident(), []
    def lookup(*args):
        threads.append(threading.get_ident())
        return {'light.bulb':{'state':'on','brightness':100}}
    monkeypatch.setattr(light, '_get_scene_entity_states', lookup)
    async def activate(call):
        pass
    hass.services.async_register('scene','turn_on',activate)
    await async_setup_services(hass, store)
    await hass.services.async_call('scene_manager','cycle_scene',{'area_id':area.id},blocking=True)
    assert threads and all(thread != main_thread for thread in threads)
    assert hass.data['scene_manager']['cycle_state'][area.id] == entry.entity_id
