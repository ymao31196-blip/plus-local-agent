// Runs shipped settings and tray handlers against isolated desktop IPC fixtures.
'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../ui/app.js'), 'utf8');
function between(start, end) {
  const first = source.indexOf(start);
  const last = source.indexOf(end, first);
  assert.ok(first >= 0 && last > first, 'Shipped Desktop section found');
  return source.slice(first, last);
}
const settings = between('let signedUpdateCandidate = false;', 'setTimeout(() =>');
const ready = {ready: true, active_roles: [], unfinished_tasks: 0};

function fixture({gate, fail = false, confirm = true, signed, release, preselected = true} = {}) {
  const controls = new Map([
    ['desktop-current-version', {textContent: '待确认'}],
    ['desktop-update-state', {textContent: '发现已签名更新', hidden: false}],
    ['desktop-update-preflight', {textContent: ''}],
    ['check-desktop-update', {hidden: false}],
    ['check-update-readiness', {hidden: !preselected}],
    ['install-signed-update', {hidden: !preselected}],
  ]);
  const errors = [];
  const calls = [];
  const rendered = [];
  let unlistened = false, listener;
  const sandbox = vm.createContext({
    $: id => controls.get(id),
    window: {
      confirm: () => confirm,
      __TAURI__: {event: {listen: async (name, fn) => {
        assert.equal(name, 'desktop-update-progress');
        listener = fn;
        return () => { unlistened = true; };
      }}}
    },
    localStorage: {setItem() {}},
    action: async fn => fn(),
    rpc: async name => {
      calls.push(name);
      if (name === 'update_check') return release;
      assert.equal(name, 'update_preflight');
      if (gate instanceof Error) throw gate;
      return gate;
    },
    invoke: async name => {
      calls.push(name);
      if (name === 'signed_update_check') return signed;
      assert.equal(name, 'signed_update_install');
      listener({payload: {phase: 'downloading', received: 10, total: 100}});
      rendered.push(controls.get('desktop-update-state').textContent);
      listener({payload: {phase: 'validating'}});
      rendered.push(controls.get('desktop-update-state').textContent);
      if (fail) throw Error('test download refused');
      listener({payload: {phase: 'installing'}});
      rendered.push(controls.get('desktop-update-state').textContent);
    },
    notice: (message, isError) => { if (isError) errors.push(message); },
    friendlyError: error => String(error),
    updateInstalling: false,
    renderLaunchControls: () => {}
  });
  vm.runInContext(settings, sandbox);
  if (preselected) vm.runInContext('signedUpdateCandidate = true;', sandbox);
  return {
    click: () => controls.get('install-signed-update').onclick(),
    check: () => controls.get('check-desktop-update').onclick(),
    recheck: () => controls.get('check-update-readiness').onclick(),
    controls, errors, calls, rendered, unlistened: () => unlistened,
    installing: () => sandbox.updateInstalling
  };
}

test('preflight shows specific blockers without attempting installation', async () => {
  const f = fixture({gate: {ready: false, active_roles:
    ['component_installation_lock', 'unfinished_background_tasks', 'task_store_unavailable'], unfinished_tasks: 2}});
  await f.click();
  assert.deepEqual(f.calls, ['update_preflight']);
  const text = f.controls.get('desktop-update-preflight').textContent;
  assert.match(text, /组件正在安装/);
  assert.match(text, /2 项后台任务/);
  assert.match(text, /无法确认后台任务状态/);
  assert.equal(f.installing(), false);
  assert.equal(f.controls.get('install-signed-update').hidden, true);
});

test('a failed signed download exits progress and requires fresh discovery', async () => {
  const f = fixture({gate: ready, fail: true});
  await f.click();
  assert.deepEqual(f.calls, ['update_preflight', 'signed_update_install']);
  assert.match(f.rendered[0], /10%/);
  assert.match(f.rendered[1], /校验签名/);
  assert.match(f.controls.get('desktop-update-state').textContent, /升级未完成.*立即检查/);
  assert.equal(f.controls.get('install-signed-update').hidden, true);
  assert.equal(f.errors.length, 1);
  assert.equal(f.installing(), false);
  assert.equal(f.unlistened(), true);
});

test('installation progress does not claim it completed before Windows takes over', async () => {
  const f = fixture({gate: ready});
  await f.click();
  assert.match(f.controls.get('desktop-update-state').textContent, /即将打开 Windows 安装器/);
  assert.equal(f.unlistened(), true);
});

test('dismissing the confirmation runs no RPC', async () => {
  const f = fixture({gate: ready, confirm: false});
  await f.click();
  assert.deepEqual(f.calls, []);
  assert.equal(f.installing(), false);
});

const available = {status: 'available', installable: true, current_version: '1.3.0', version: '1.4.0'};

test('signed candidate shows the running version and blockers before exposing install', async () => {
  const f = fixture({signed: available, preselected: false,
    gate: {ready: false, active_roles: ['runtime'], unfinished_tasks: 0}});
  await f.check();
  assert.equal(f.controls.get('desktop-current-version').textContent, '1.3.0');
  assert.match(f.controls.get('desktop-update-preflight').textContent, /PLA 服务还在运行/);
  assert.equal(f.controls.get('install-signed-update').hidden, true);
  assert.equal(f.controls.get('check-update-readiness').hidden, false);
  await f.recheck();
  assert.deepEqual(f.calls, ['signed_update_check', 'update_preflight', 'update_preflight']);
});

test('a verified local preflight exposes only the signed candidate', async () => {
  const f = fixture({signed: available, preselected: false, gate: ready});
  await f.check();
  assert.match(f.controls.get('desktop-update-preflight').textContent, /检查通过/);
  assert.equal(f.controls.get('install-signed-update').hidden, false);
  assert.deepEqual(f.calls, ['signed_update_check', 'update_preflight']);
});

test('incomplete, missing, and failed preflights do not expose install', async () => {
  for (const gate of [{ready: true}, null, Error('unknown')]) {
    const f = fixture({signed: available, preselected: false, gate});
    await f.check();
    assert.equal(f.controls.get('install-signed-update').hidden, true);
    assert.match(f.controls.get('desktop-update-preflight').textContent, /未能确认/);
  }
});

test('an unsigned build may discover a release but cannot offer local install', async () => {
  const f = fixture({signed: {status: 'unconfigured'}, preselected: false,
    release: {status: 'available_manual', current_version: '1.3.0', latest_version: '1.4.0'}});
  await f.check();
  assert.equal(f.controls.get('desktop-current-version').textContent, '1.3.0');
  assert.match(f.controls.get('desktop-update-preflight').textContent, /不支持应用内签名安装/);
  assert.equal(f.controls.get('install-signed-update').hidden, true);
  assert.deepEqual(f.calls, ['signed_update_check', 'update_check']);
});

function trayFixture(confirmed) {
  const calls = [], prompts = [], pane = {name: 'settings'}, quit = {};
  let onTray;
  const sandbox = vm.createContext({
    $: id => id === 'quit-app' ? quit : null,
    snapshot: {runtime: 'ready', tunnel: 'ready'}, stopPending: false,
    launchPending: false, updateInstalling: false, launchSequence: 0, launchMessage: '',
    trayRequestedOverview: false,
    view: name => { pane.name = name; },
    window: {
      confirm: text => { prompts.push(text); return confirmed; },
      __TAURI__: {event: {listen: async (name, handler) => {
        assert.equal(name, 'desktop-tray-request');
        assert.equal(onTray, undefined);
        onTray = handler;
      }}}
    },
    refresh: async () => {},
    invoke: async command => { calls.push(command); },
    notice: () => {},
    renderLaunchControls: () => {},
  });
  const stop = between('async function stopService()', "$('start').onclick");
  const tray = between('async function quitCurrentApp()', '// Component Manager Integration');
  vm.runInContext(stop + tray, sandbox);
  return {send: payload => onTray({payload}), sandbox, pane, prompts, calls, quit};
}

test('tray uses explicit routing and confirmation, not a native stop or exit fallback', async () => {
  const f = trayFixture(false);
  f.send('unrecognized');
  assert.equal(f.pane.name, 'settings');
  f.send('overview');
  assert.equal(f.pane.name, 'overview');
  f.send('stop');
  f.send('quit');
  await new Promise(setImmediate);
  assert.match(f.prompts[0], /停止 PLA 服务.*中断/);
  assert.match(f.prompts[1], /彻底退出 PLA.*中断/);
  assert.deepEqual(f.calls, []);
  const rust = fs.readFileSync(path.join(__dirname, '../src-tauri/src/main.rs'), 'utf8');
  assert.match(rust, /"open"\s*=>\s*show\(app\)/);
  assert.match(rust, /"status" => request_main_window\(app, TrayRequest::Overview\)/);
  assert.match(rust, /"stop" => request_main_window\(app, TrayRequest::Stop\)/);
  assert.match(rust, /"quit" => request_main_window\(app, TrayRequest::Quit\)/);
});

test('tray stop and quit share the same button decisions and fail closed without status', async () => {
  const noStatus = trayFixture(true);
  noStatus.sandbox.snapshot = null;
  noStatus.send('stop');
  noStatus.send('quit');
  assert.deepEqual(noStatus.prompts, []);
  assert.deepEqual(noStatus.calls, []);
  const acceptedStop = trayFixture(true);
  acceptedStop.send('stop');
  await new Promise(setImmediate);
  assert.deepEqual(acceptedStop.calls, ['desktop_stop']);
  const acceptedQuit = trayFixture(true);
  acceptedQuit.send('quit');
  await new Promise(setImmediate);
  assert.deepEqual(acceptedQuit.calls, ['quit_app']);
  const buttonQuit = trayFixture(true);
  await buttonQuit.quit.onclick();
  assert.deepEqual(buttonQuit.prompts, acceptedQuit.prompts);
  assert.deepEqual(buttonQuit.calls, acceptedQuit.calls);
});
