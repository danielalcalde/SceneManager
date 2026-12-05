"""Exercise documented configuration and packaged frontend delivery."""
from pathlib import Path
import re

from homeassistant.util.yaml import parse_yaml
import custom_components.scene_manager as scene_manager

ROOT = Path(__file__).resolve().parents[1]


def test_installation_documents_activation_config():
    """A user following installation must receive valid activation YAML."""
    snippets = re.findall(r'```yaml\n(.*?)```', (ROOT / 'README.md').read_text(), re.S)
    configs = [parse_yaml(snippet) for snippet in snippets]
    assert any(isinstance(config, dict) and config.get('scene_manager') == {} for config in configs)


async def test_packaged_frontend_is_served_without_copying_www(hass, hass_client, monkeypatch):
    import aiohttp
    from homeassistant.helpers import aiohttp_client
    from unittest.mock import AsyncMock
    from homeassistant.setup import async_setup_component

    # Numeric localhost needs no async DNS; avoid pycares' process-lifetime thread.
    monkeypatch.setattr(aiohttp.connector, 'DefaultResolver', aiohttp.ThreadedResolver)
    monkeypatch.setattr(aiohttp_client, 'AsyncResolver', aiohttp.ThreadedResolver)
    monkeypatch.setattr(scene_manager.discovery, 'async_load_platform', AsyncMock())
    from homeassistant.helpers.entity_platform import async_get_platforms
    try:
        assert await async_setup_component(hass, 'scene_manager', {'scene_manager': {}})
        panel = hass.data['frontend_panels']['scene_manager']
        url = panel.config['_panel_custom']['module_url']
        client = await hass_client()
        response = await client.get(url)
        assert response.status == 200
        assert await response.text() == (ROOT / 'custom_components/scene_manager/www/scene-manager-panel.js').read_text()
    finally:
        await hass.async_block_till_done()
        for platform in async_get_platforms(hass, 'sun'):
            await platform.async_reset()
