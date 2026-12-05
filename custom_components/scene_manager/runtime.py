"""Coordinate pending lighting actions for each area."""
import asyncio
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN


def area_light_entities(hass, area_id):
    """Resolve physical lights without including Scene Manager's own proxies."""
    devices = dr.async_get(hass)
    entities = []
    for entry in er.async_get(hass).entities.values():
        if entry.domain != "light" or entry.platform == DOMAIN or entry.disabled_by:
            continue
        assigned_area = entry.area_id
        if assigned_area is None and entry.device_id is not None:
            device = devices.async_get(entry.device_id)
            assigned_area = device.area_id if device is not None else None
        if assigned_area == area_id:
            entities.append(entry.entity_id)
    return entities


def cancel_area_activation(hass, area_id):
    """Cancel delayed commands before an explicit off or replacement command."""
    for key in ("activation_tasks", "double_trigger_tasks"):
        task = hass.data[DOMAIN].get(key, {}).pop(area_id, None)
        if task is not None and task is not asyncio.current_task():
            task.cancel()


def begin_area_command(hass, area_id):
    """Invalidate work still loading scene data as well as scheduled commands."""
    cancel_area_activation(hass, area_id)
    versions = hass.data[DOMAIN].setdefault("command_versions", {})
    versions[area_id] = versions.get(area_id, 0) + 1
    return versions[area_id]


def area_command_is_current(hass, area_id, version):
    """Check that an off or replacement command has not superseded this work."""
    return hass.data[DOMAIN].get("command_versions", {}).get(area_id, 0) == version


def cancel_area_retry(hass, area_id):
    """Discard a previous scene retry before selecting another scene."""
    task = hass.data[DOMAIN].get("double_trigger_tasks", {}).pop(area_id, None)
    if task is not None and task is not asyncio.current_task():
        task.cancel()
