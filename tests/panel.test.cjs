// Expected-behavior probes against the actual panel class, without a browser or HA.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
let Panel;
vm.runInNewContext(fs.readFileSync(path.join(__dirname,
  '../custom_components/scene_manager/www/scene-manager-panel.js'), 'utf8'), {
  HTMLElement: class { attachShadow() { this.shadowRoot = {innerHTML: ''}; } },
  customElements: {define: (_, value) => {Panel = value;}},
  console: {error() {}, warn() {}}, setTimeout, clearTimeout,
});
const plain = value => JSON.parse(JSON.stringify(value));
function makePanel() {
  const panel = new Panel();
  panel.render = () => {};
  panel.showToast = () => {};
  panel.refreshActiveSchedule = () => {};
  return panel;
}
const deferred = () => {
  let resolve;
  const promise = new Promise(r => {resolve = r;});
  return {promise, resolve};
};

test('last selected area wins if old requests finish late', async () => {
  const p = makePanel(), a = deferred(), b = deferred();
  p._hass = {callWS: request => request.type.endsWith('/get_schedules')
    ? ({A:a, B:b}[request.area_id].promise) : Promise.resolve({})};
  const first = p.fetchSchedules('A'), second = p.fetchSchedules('B');
  b.resolve([]); await second;
  a.resolve([]); await first;
  assert.equal(p.state.selectedArea, 'B');
});

test('save stays with the area selected when Save was clicked', async () => {
  const p = makePanel(), first = deferred(), requests = [];
  p.state.selectedArea = 'A';
  p._hass = {callWS: request => {
    requests.push(plain(request));
    return requests.length === 1 ? first.promise : Promise.resolve({});
  }};
  const saving = p.saveSchedules();
  p.state.selectedArea = 'B';
  first.resolve({}); await saving;
  assert.deepEqual(requests.map(r => r.area_id), ['A','A','A']);
});

test('failed loading does not replace existing configuration with empty defaults', async () => {
  const p = makePanel();
  p.state.selectedArea = 'A'; p.state.schedules = [{scene_id:'scene.keep_me'}];
  p._hass = {callWS: async request => {
    if (request.type.endsWith('/get_rotation_state')) throw Error('temporary failure');
    return [{scene_id:'scene.keep_me'}];
  }};
  await p.fetchSchedules('A');
  assert.equal(p.state.schedules.length, 1);
});

test('reordering uses visible indices after a scene has been deleted', () => {
  const p = makePanel(); p.state.selectedArea = 'A';
  p.state.rotation.scene_order = ['scene.deleted', 'scene.a', 'scene.b'];
  p.getScenesForArea = () => [{id:'scene.a'}, {id:'scene.b'}];
  p.draggedItem = 0;
  p.drop({preventDefault() {}}, 1);
  assert.deepEqual(plain(p.state.rotation.scene_order.filter(s => s !== 'scene.deleted')),
    ['scene.b','scene.a']);
});

test('new HA registry state refreshes the area selector', () => {
  const p = makePanel(); let renders = 0;
  p.render = () => renders++;
  p._hass = {entities:{}, areas:{}};
  p.hass = {entities:{'scene.new':{}}, areas:{kitchen:{name:'Kitchen'}}};
  assert.ok(renders > 0);
});

test('panel unsubscribes from events when removed', async () => {
  const p = makePanel(); let unsubscribed = 0;
  p._hass = {callWS:async () => ({}), connection:{
    subscribeEvents: async () => () => unsubscribed++,
  }};
  await p.init(); p.disconnectedCallback?.();
  assert.equal(unsubscribed, 1);
});

test('scene names are text instead of injected HTML', () => {
  const p = new Panel();
  p.state.selectedArea = 'kitchen';
  p.state.virtual_light.interpolation_enabled = true;
  const label = '<img src=x onerror="globalThis.__sceneInjected=1">';
  p._hass = {
    entities:{'scene.a':{entity_id:'scene.a', area_id:'kitchen'}},
    areas:{kitchen:{area_id:'kitchen', name:'Kitchen'}},
    states:{'scene.a':{attributes:{friendly_name:label}}},
  };
  p.render();
  assert.ok(!p.shadowRoot.innerHTML.includes(label));
});

test('the displayed default sun bound is included when saved', async () => {
  const p = makePanel(), requests = [];
  p.state.selectedArea = 'kitchen';
  p.state.schedules = [{scene_id:'scene.night', start_type:'sun'}];
  p._hass = {callWS:async r => {requests.push(plain(r)); return {};}};
  p.updateSchedule(0, 'start_type', 'bounded_sun');
  p.updateSchedule(0, 'start_limit_type', 'latest');
  assert.ok(p.renderCondition(p.state.schedules[0], 0).includes('value="18:00"'));
  await p.saveSchedules();
  assert.equal(requests[0].schedules[0].start_limit_time, '18:00');
});

test('zero double-trigger delay stays zero', () => {
  const p = makePanel(); p.updateDoubleTriggerDelay('0');
  assert.equal(p.state.virtual_light.double_trigger_delay, 0);
});

test('failed loading also blocks subsequent saving', async () => {
  const p = makePanel(); p.state.selectedArea = 'A';
  let requests = 0;
  p._hass = {callWS: async () => {requests++; throw Error('temporary failure');}};
  await p.fetchSchedules('A');
  const afterFailure = requests;
  await p.saveSchedules();
  assert.equal(requests, afterFailure);
  assert.equal(p.state.loadError, true);
});

test('a subscription that finishes after disconnect is immediately removed', async () => {
  const p = makePanel(), pending = deferred(); let removed = 0;
  p._hass = {connection:{subscribeEvents:() => pending.promise}};
  const subscribing = p.subscribeSceneEvents();
  p.disconnectedCallback();
  pending.resolve(() => removed++);
  await subscribing;
  assert.equal(removed, 1);
  assert.equal(p._unsubscribeScenes, null);
});
