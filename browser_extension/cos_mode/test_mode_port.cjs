const { test } = require('node:test');
const assert = require('node:assert/strict');
const { createPlaCosModePort } = require('./mode_port.js');

function fixture() {
  let where = { state: 'chat', id: 'A' };
  let config = { enabled: false, own: true, mode: 'goal', objective: '' };
  let connected = true;
  const calls = [];
  const api = {
    composerChat: () => where, configuration: () => config,
    connected: () => connected, eligible: () => true, usable: () => config.enabled,
    phase: () => 'drafting', reason: () => '',
    setMode: async (next, now) => {
      calls.push([next, now]);
      config = { ...config, enabled: next !== 'off', mode: next };
    },
    saveObjective: async (text, mode) => {
      calls.push(['objective', text, mode]);
      config = { ...config, enabled: true, mode, objective: text.trim() };
    }
  };
  return { api, calls, route: value => { where = value; }, connection: value => { connected = value; },
    setConfig: value => { config = value; }, port: createPlaCosModePort(api) };
}
const click = { isTrusted: true };

test('Goal, Loop and Chat delegate to the same upstream owner; no independent mode state', async () => {
  const f = fixture();
  assert.equal(f.port.snapshot().mode, 'chat');
  assert.equal((await f.port.requestMode(click, 'A', 'goal')).ok, true);
  assert.equal((await f.port.requestMode(click, 'A', 'loop')).ok, true);
  assert.equal((await f.port.requestMode(click, 'A', 'chat')).ok, true);
  assert.deepEqual(f.calls, [['goal', 'off'], ['loop', 'goal'], ['off', 'loop']]);
  f.setConfig({ enabled: true, mode: 'loop', own: true });
  assert.equal(f.port.snapshot().mode, 'loop');
});

test('Reject no trusted gesture, foreign route, moving page, offline, blocked and not-yet-ported Plan', async () => {
  const f = fixture();
  assert.equal((await f.port.requestMode({}, 'A', 'goal')).reason, 'user_gesture_required');
  assert.equal((await f.port.requestMode(click, 'B', 'goal')).reason, 'scope_unavailable');
  assert.equal((await f.port.requestMode(click, 'A', 'plan')).reason, 'unsupported_mode');
  f.route({ state: 'moving', id: '' });
  assert.equal((await f.port.requestMode(click, 'A', 'goal')).ok, false);
  f.route({ state: 'chat', id: 'A' });
  f.connection(false);
  assert.equal((await f.port.requestMode(click, 'A', 'goal')).ok, false);
  f.connection(true);
  f.setConfig({ enabled: false, blocked: 'worker' });
  assert.equal((await f.port.requestMode(click, 'A', 'goal')).ok, false);
  f.setConfig({ enabled: false, own: true });
  const helper = createPlaCosModePort({ ...f.api, eligible: () => false });
  assert.equal((await helper.requestMode(click, 'A', 'goal')).ok, false);
  assert.deepEqual(f.calls, []);
});

test('Save and start is an explicit action, forwards original text, verifies authoritative state', async () => {
  const f = fixture();
  assert.equal((await f.port.saveAndStart({}, 'A', ' Test ', 'goal')).ok, false);
  assert.equal((await f.port.saveAndStart(click, 'A', '', 'goal')).ok, false);
  assert.equal((await f.port.saveAndStart(click, 'A', ' Test ', 'goal')).ok, true);
  assert.deepEqual(f.calls, [['objective', ' Test ', 'goal']]);
  assert.equal(f.port.snapshot().objective, 'Test');
});

test('Treat no authority update as unconfirmed and changed route as stale', async () => {
  const f = fixture();
  const port = createPlaCosModePort({ ...f.api, setMode: async () => {} });
  assert.equal((await port.requestMode(click, 'A', 'goal')).reason, 'not_confirmed');
  const moving = createPlaCosModePort({ ...f.api, setMode: async () => f.route({ state: 'chat', id: 'B' }) });
  assert.equal((await moving.requestMode(click, 'A', 'goal')).reason, 'scope_changed');
});
