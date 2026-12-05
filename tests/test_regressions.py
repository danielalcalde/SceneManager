"""Regression coverage for reviewed Scene Manager bugs."""
import asyncio
import json
from unittest.mock import MagicMock

import pytest
from homeassistant.components.homeassistant.scene import STATES_SCHEMA
from homeassistant.components.light import filter_turn_on_params, filter_turn_off_params
from homeassistant.core import ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.helpers.service import async_extract_referenced_entity_ids

from custom_components.scene_manager import light as light_module, services, switch as switch_module
from custom_components.scene_manager.light import AdaptiveSceneLight


def make_light(hass, config=None):
    area = ar.async_get(hass).async_get_area('kitchen') or ar.async_get(hass).async_create('Kitchen')
    registry = er.async_get(hass)
    physical = registry.async_get_or_create('light', 'test', 'physical')
    registry.async_update_entity(physical.entity_id, area_id=area.id)
    store = MagicMock()
    store.get_virtual_light_config.return_value = config or {}
    hass.data['scene_manager'] = {'store': store, 'cycle_state': {}}
    entity = AdaptiveSceneLight(hass, 'kitchen', 'Kitchen')
    entity.entity_id = 'light.kitchen_virtual'
    entity.async_write_ha_state = MagicMock()
    return entity, store


def record_services(hass):
    calls = []
    async def record(call):
        calls.append((call.domain, call.service, dict(call.data)))
    for domain, service in [('light','turn_on'), ('light','turn_off'), ('scene','turn_on'), ('scene','apply')]:
        hass.services.async_register(domain, service, record)
    return calls


def configure_interpolation(hass, monkeypatch, lower, upper):
    entity, store = make_light(hass, {
        'interpolation_enabled': True,
        'mapping': {'scene.low': 0, 'scene.high': 100},
    })
    states = {'scene.low': lower, 'scene.high': upper}
    monkeypatch.setattr(light_module, '_get_scene_entity_states', lambda h, s: states[s])
    calls = record_services(hass)
    return entity, calls


async def test_off_cancels_debounced_on(hass):
    entity, _ = make_light(hass)
    calls = record_services(hass)
    await entity.async_turn_on(brightness=100)
    await entity.async_turn_off()
    await asyncio.gather(entity._active_task, return_exceptions=True)
    await hass.async_block_till_done()
    assert [call[1] for call in calls] == ['turn_off']


async def setup_adaptive(hass):
    entity, store = make_light(hass, {'double_trigger': True, 'double_trigger_delay': 0.01})
    store.get_area_schedules.return_value = [{'start_type':'time', 'start_time':'00:00', 'scene_id':'scene.night'}]
    calls = record_services(hass)
    await services.async_setup_services(hass, store)
    return entity, calls


async def test_off_cancels_adaptive_scene_retry(hass):
    entity, calls = await setup_adaptive(hass)
    await hass.services.async_call('scene_manager', 'turn_on_adaptive', {'area_id':'kitchen'}, blocking=True)
    await entity.async_turn_off()
    await asyncio.gather(*hass.data['scene_manager'].get('double_trigger_tasks', {}).values(), return_exceptions=True)
    await hass.async_block_till_done()
    assert calls[-1][1] == 'turn_off'


@pytest.mark.parametrize("command", ["off", "dim"])
async def test_area_target_excludes_virtual_light(hass, command):
    area = ar.async_get(hass).async_get_area('kitchen') or ar.async_get(hass).async_create('Kitchen')
    registry = er.async_get(hass)
    entry = registry.async_get_or_create('light', 'scene_manager', 'virtual')
    registry.async_update_entity(entry.entity_id, area_id=area.id)
    entity, _ = make_light(hass)
    entity.entity_id = entry.entity_id
    calls = record_services(hass)
    if command == "off":
        await entity.async_turn_off()
    else:
        await entity.async_turn_on(brightness=100)
        await entity._active_task
    await hass.async_block_till_done()
    domain, service, data = calls[-1]
    selected = async_extract_referenced_entity_ids(hass, ServiceCall(hass, domain, service, data))
    targets = selected.referenced | selected.indirectly_referenced
    assert entry.entity_id not in targets
    assert targets == {"light.test_physical"}


async def test_slow_old_brightness_does_not_cancel_newer_request(hass, monkeypatch):
    state = {'light.bulb':{'state':'on','brightness':0}}
    other = {'light.bulb':{'state':'on','brightness':255}}
    entity, calls = configure_interpolation(hass, monkeypatch, state, other)
    entered, release = asyncio.Event(), asyncio.Event()
    loads = 0
    async def delayed_executor(fn, *args):
        nonlocal loads
        loads += 1
        if loads == 1:
            entered.set()
            await release.wait()
        return fn(*args)
    monkeypatch.setattr(hass, 'async_add_executor_job', delayed_executor)
    older = asyncio.create_task(entity.async_turn_on(brightness=64))
    await entered.wait()
    await entity.async_turn_on(brightness=192)
    release.set()
    await older
    await entity._active_task
    await hass.async_block_till_done()
    assert calls[-1][2]['brightness'] == 192


async def test_double_trigger_means_two_not_four(hass):
    entity, calls = await setup_adaptive(hass)
    await entity.async_turn_on()
    await entity._active_task
    await asyncio.gather(*hass.data['scene_manager'].get('double_trigger_tasks', {}).values())
    await hass.async_block_till_done()
    assert len([c for c in calls if c[0] == 'scene']) == 2


def test_renamed_scene_uses_registry_unique_id(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    registry = er.async_get(hass)
    entry = registry.async_get_or_create('scene', 'homeassistant', '12345', suggested_object_id='renamed')
    (tmp_path / 'scenes.yaml').write_text(json.dumps([
        {'id':'12345', 'name':'Original Name', 'entities':{'light.bulb':{'state':'on'}}}
    ]))
    assert light_module._get_scene_entity_states(hass, entry.entity_id) == {'light.bulb':{'state':'on'}}


@pytest.mark.parametrize('filter_params', [filter_turn_on_params, filter_turn_off_params])
def test_transition_reaches_virtual_light(hass, filter_params):
    entity, _ = make_light(hass)
    assert filter_params(entity, {'transition':5}).get('transition') == 5


async def test_failed_cycle_does_not_advance_tracked_scene(hass):
    _, store = make_light(hass)
    area = ar.async_get(hass).async_get_area('kitchen') or ar.async_get(hass).async_create('Kitchen')
    registry = er.async_get(hass)
    entry = registry.async_get_or_create('scene', 'homeassistant', 'scene-id')
    registry.async_update_entity(entry.entity_id, area_id=area.id)
    store.get_rotation_config.return_value = {}
    async def reject_scene(call):
        raise HomeAssistantError('bulb rejected command')
    hass.services.async_register('scene', 'turn_on', reject_scene)
    await services.async_setup_services(hass, store)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call('scene_manager', 'cycle_scene', {'area_id':area.id}, blocking=True)
    assert area.id not in hass.data['scene_manager']['cycle_state']


async def test_on_light_with_null_brightness_does_not_crash(hass):
    entity, _ = make_light(hass)
    entity._light_entities = ['light.bulb']
    hass.states.async_set('light.bulb', 'on', {'brightness':None})
    entity._update_state_from_lights()
    assert entity.is_on
    assert entity.brightness == 255


def test_off_scene_brightness_is_zero():
    assert light_module._get_brightness({'state':'off', 'brightness':200}) == 0


async def test_mixed_domain_scene_is_not_sent_to_light_service(hass, monkeypatch):
    lower = {'switch.kitchen_fan':{'state':'off'}}
    upper = {'switch.kitchen_fan':{'state':'on'}}
    entity, calls = configure_interpolation(hass, monkeypatch, lower, upper)
    await entity.async_turn_on(brightness=255)
    await entity._active_task
    await hass.async_block_till_done()
    assert calls == [('scene', 'apply', {'entities': {'switch.kitchen_fan': {'state': 'on'}}})]


async def test_scalar_scene_states_are_normalized(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    scenes = [
        {'name':'Low', 'entities':{'light.bulb':'off'}},
        {'name':'High', 'entities':{'light.bulb':True}},
    ]
    for scene in scenes:
        STATES_SCHEMA(scene['entities'])
    (tmp_path / 'scenes.yaml').write_text(json.dumps(scenes))
    entity, _ = make_light(hass, {'interpolation_enabled':True,
        'mapping':{'scene.low':0,'scene.high':100}})
    calls = record_services(hass)
    await entity.async_turn_on(brightness=128)
    await entity._active_task
    await hass.async_block_till_done()
    assert calls == [('light','turn_on',{'entity_id':'light.bulb','brightness':128})]


@pytest.mark.parametrize("mode,channels", [("rgbw", [0,0,0,255]), ("rgbww", [0,0,0,128,255])])
async def test_rgbw_scene_preserves_white_channel(hass, monkeypatch, mode, channels):
    states = {'light.bulb':{
        'state':'on', 'brightness':200, 'color_mode':mode,
        f'{mode}_color':channels, 'rgb_color':[255,255,255],
    }}
    entity, calls = configure_interpolation(hass, monkeypatch, states, states)
    await entity.async_turn_on(brightness=128)
    await entity._active_task
    await hass.async_block_till_done()
    assert calls[0][2].get(f'{mode}_color') == channels


@pytest.mark.parametrize("platform", [light_module, switch_module])
async def test_area_assignment_creates_virtual_light(hass, platform):
    _, store = make_light(hass)
    store.data = {'areas':{}}
    area = ar.async_get(hass).async_get_area('kitchen') or ar.async_get(hass).async_create('Kitchen')
    added = []
    await platform.async_setup_platform(hass, {}, lambda entities: added.extend(entities))
    registry = er.async_get(hass)
    entry = registry.async_get_or_create('scene', 'homeassistant', 'scene-id')
    await hass.async_block_till_done()
    registry.async_update_entity(entry.entity_id, area_id=area.id)
    await hass.async_block_till_done()
    assert len(added) == 1


async def test_new_area_light_is_tracked(hass):
    entity, _ = make_light(hass)
    area = ar.async_get(hass).async_get_area('kitchen') or ar.async_get(hass).async_create('Kitchen')
    entity._area_id = area.id
    registry = er.async_get(hass)
    first = registry.async_get_or_create('light','test','first')
    registry.async_update_entity(first.entity_id, area_id=area.id)
    await entity.async_added_to_hass()
    second = registry.async_get_or_create('light','test','second')
    registry.async_update_entity(second.entity_id, area_id=area.id)
    await hass.async_block_till_done()
    assert second.entity_id in entity._light_entities


async def test_off_during_scene_activation_prevents_late_retry(hass):
    entity, calls = await setup_adaptive(hass)
    started, release = asyncio.Event(), asyncio.Event()
    async def slow_scene(call):
        calls.append(('scene', 'turn_on', dict(call.data)))
        started.set()
        await release.wait()
    hass.services.async_register('scene', 'turn_on', slow_scene)
    activation = asyncio.create_task(hass.services.async_call(
        'scene_manager', 'turn_on_adaptive', {'area_id':'kitchen'}, blocking=True))
    await started.wait()
    await entity.async_turn_off()
    release.set()
    await activation
    retries = list(hass.data['scene_manager'].get('double_trigger_tasks', {}).values())
    await asyncio.gather(*retries, return_exceptions=True)
    await hass.async_block_till_done()
    assert not retries
    assert 'kitchen' not in hass.data['scene_manager']['cycle_state']


async def test_device_area_inheritance_and_entity_override_refresh_tracking(hass):
    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entity, _ = make_light(hass)
    bedroom = ar.async_get(hass).async_create('Bedroom')
    config_entry = MockConfigEntry(domain='test')
    config_entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(config_entry_id=config_entry.entry_id,
                                        identifiers={('test','bulb')})
    devices.async_update_device(device.id, area_id='kitchen')
    registry = er.async_get(hass)
    bulb = registry.async_get_or_create('light','test','inherited',device_id=device.id)
    await entity.async_added_to_hass()
    assert bulb.entity_id in entity._light_entities
    registry.async_update_entity(bulb.entity_id, area_id=bedroom.id)
    await hass.async_block_till_done()
    assert bulb.entity_id not in entity._light_entities
    registry.async_update_entity(bulb.entity_id, area_id=None)
    await hass.async_block_till_done()
    assert bulb.entity_id in entity._light_entities
    devices.async_update_device(device.id, area_id=bedroom.id)
    await hass.async_block_till_done()
    assert bulb.entity_id not in entity._light_entities
