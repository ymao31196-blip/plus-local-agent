'use strict';
// Modern App Core - V2
const $ = id => document.getElementById(id);
const invoke = (command, args) => window.__TAURI__.core.invoke(command, args);

let snapshot, busy = false, connectionEdited = false, workspaceEditName = null;
let webApiEdited = false, webApiRuntimePid = null, webApiProbe = null;
let launchPending = false, stopPending = false, launchSequence = 0, launchMessage = '';
let updateInstalling = false, paintedLaunchState = '';
let browserPreferenceEdited = false;
let statusReadFailed = false, statusConfirmedAt = null;
let connectionRevision = 0, connectionIncomplete = false, pendingConnectionReadback = null;

// Track connection form changes
for (const id of ['runtime-port', 'health-port', 'tunnel-id', 'secret']) {
  $(id).addEventListener('input', () => {
    connectionEdited = true;
    connectionRevision += 1;
    $(id).removeAttribute('aria-invalid');
    if (!busy) settingsRowFeedback('connection-feedback', '有未保存的连接配置。');
  });
}
for (const id of ['web-api-enabled', 'web-api-origins', 'web-api-roots',
  'web-api-tool-list-directory', 'web-api-tool-read-text',
  'web-api-tool-search-text', 'web-api-tool-run-process']) {
  $(id).addEventListener('input', () => {
    webApiEdited = true;
    settingsRowFeedback('web-api-save-state', '有未保存的接口设置。');
  });
  $(id).addEventListener('change', () => {
    webApiEdited = true;
    settingsRowFeedback('web-api-save-state', '有未保存的接口设置。');
  });
}

// Legacy detection (optional feature)
const legacy = document.createElement('details');
legacy.className = 'card mt-lg';
legacy.innerHTML = '<summary class="skill-source-summary">已有源码安装？（可选检查）</summary><div class="card-body"><p class="mb-md">仅判断这个目录是不是旧版源码安装。不会导入配置、读取密钥或接管旧服务。</p><div class="form-group"><label class="form-label" for="legacy-root">现有 PLA 源码目录</label><input id="legacy-root" placeholder="D:\\AI_Tools\\plus-local-agent" class="form-input"></div></div><div class="card-actions"><button id="detect-legacy">检查已有安装</button></div>';
$('setup').append(legacy);

$('detect-legacy').onclick = () => action(async () => {
  const result = await rpc('detect_legacy', { path: $('legacy-root').value.trim() });
  notice(result.recognized_source_install
    ? '已识别 PLA 源码安装。配置和服务保持独立，不会自动导入或接管。'
    : '未识别 PLA 源码安装；该目录未被修改。');
});

// Notification state is independent of the page scroll position.
let noticeTimer = null;
let lastErrorNotice = '';
let lastBackendError = '';

function closeNotice() {
  clearTimeout(noticeTimer);
  noticeTimer = null;
  $('notice').hidden = true;
}
$('notice-close').onclick = closeNotice;

function notice(text, error = false) {
  const message = String(text);
  if (error && !$('notice').hidden && lastErrorNotice === message) return;
  if (error) lastErrorNotice = message;
  clearTimeout(noticeTimer);
  $('notice-text').textContent = message;
  $('notice').classList.toggle('error', error);
  $('notice').setAttribute('role', error ? 'alert' : 'status');
  $('notice').setAttribute('aria-live', error ? 'assertive' : 'polite');
  $('notice').hidden = false;
  noticeTimer = setTimeout(closeNotice, error ? 10000 : 4000);
}

// Friendly error messages
function friendlyError(error) {
  const text = String(error);
  const friendlyMessages = {
    'Stop services before changing configuration': '请先停止服务，再保存连接、浏览器或网页接口配置。',
    'Start Runtime before connecting Tunnel': '请先启动 Runtime，再连接 Tunnel。',
    'Configure this machine\'s Tunnel ID and runtime API key': '请填写并保存 Tunnel ID 和 Runtime API key，再连接 Tunnel。',
    'Stop Runtime before changing workspace permissions': '请先停止 Runtime，再保存工作区授权。',
    'Runtime is stopped': '请先启动 Runtime，再运行本地工具验证。',
    'Root name already exists; choose a different name or edit the existing root': '这个 root 名称已存在。新增目录请使用不同名称；修改原目录请点击它的「编辑」。',
    'Root no longer exists; refresh the workspace list': '这个 root 已被移除，请刷新列表后重新添加。'
  };
  return friendlyMessages[text] || text;
}

// Mutations stay single-flight; disabled is owned by each feature's policy/state checks.
// A background refresh must never enable an unavailable action or move keyboard focus.
let pendingStatusRead = null;
async function action(fn) {
  if (busy) { notice('上一项操作还在进行，请稍后再试。'); return; }
  busy = true;
  const button = document.activeElement?.closest('button');
  const previousBusy = button?.getAttribute('aria-busy');
  button?.setAttribute('aria-busy', 'true');
  try {
    if (pendingStatusRead) await pendingStatusRead;
    await fn();
  } catch (e) {
    notice(friendlyError(e), true);
  } finally {
    busy = false;
    if (button && button.isConnected) {
      if (previousBusy == null) button.removeAttribute('aria-busy');
      else button.setAttribute('aria-busy', previousBusy);
    }
    renderLaunchControls();
  }
}
function refreshReadOnly() {
  if (busy || pendingStatusRead) return pendingStatusRead;
  const button = $('refresh');
  button.setAttribute('aria-busy', 'true');
  pendingStatusRead = Promise.resolve().then(refresh)
    .catch(() => { /* refresh paints an explicit, non-green readback failure. */ })
    .finally(() => { button.removeAttribute('aria-busy'); pendingStatusRead = null; });
  return pendingStatusRead;
}

// RPC wrapper
async function rpc(command, args = {}) {
  return invoke('manage', { command, args });
}

// CHAGENT.md: explicit local editor, read on demand, safe version-bound saves.
let routingGuideSnapshot = null;
const routingEditor = $('routing-guide-content');
const routingPanel = $('routing-guide-panel');
function routingGuideDirty() {
  return Boolean(routingGuideSnapshot && routingEditor.value !== routingGuideSnapshot.content);
}
function updateRoutingGuideState() {
  $('routing-guide-dirty').textContent = !routingGuideSnapshot ? '尚未读取'
    : routingGuideDirty() ? '有未保存的修改' : '当前内容已加载';
}
routingEditor.addEventListener('input', updateRoutingGuideState);
async function loadRoutingGuide() {
  if (routingGuideDirty() && !window.confirm('当前规则未保存，确定放弃修改并重新读取？')) return;
  const result = await rpc('routing_guide_read');
  routingGuideSnapshot = result;
  routingEditor.value = result.content;
  const validation = result.validation?.status === 'valid'
    ? ('已校验 · ' + result.validation.route_count + '条规则')
    : ('配置需修复：' + (result.validation?.reason || '无效格式'));
  $('routing-guide-state').textContent = (result.source === 'personal' ? '个人规则' : '默认规则') + ' · ' + validation;
  updateRoutingGuideState();
}
routingPanel.addEventListener('toggle', () => {
  if (routingPanel.open && !routingGuideSnapshot) action(loadRoutingGuide);
});
$('routing-guide-reload').onclick = () => action(loadRoutingGuide);
$('routing-guide-default').onclick = () => {
  if (!routingGuideSnapshot) return;
  routingEditor.value = routingGuideSnapshot.default_content;
  updateRoutingGuideState();
};
$('routing-guide-save').onclick = () => action(async () => {
  if (!routingGuideSnapshot) throw new Error('请先读取当前规则');
  const result = await rpc('routing_guide_save', {
    content: routingEditor.value, expected_sha256: routingGuideSnapshot.expected_sha256
  });
  routingGuideSnapshot = result;
  routingEditor.value = result.content;
  $('routing-guide-state').textContent = '个人规则 · 已校验 · ' + result.validation.route_count + '条规则';
  updateRoutingGuideState();
  notice('路由规则已保存，下一次组件查询立即生效');
});

// View switching
function view(name) {
  // Handle legacy provider view redirect
  if (name === 'skills') name = 'skill-list';
  if (name === 'providers') {
    name = 'component-management';
    currentComponentView = 'runtime';
  }

  document.querySelectorAll('.view').forEach(el => el.classList.toggle('hidden', el.id !== name));
  document.querySelectorAll('nav button').forEach(el => {
    const selected = el.dataset.view === name;
    el.classList.toggle('selected', selected);
    if (selected) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
  });

  const titles = {
    overview: '运行概览',
    setup: '首次配置与连接',
    workspaces: '工作区',
    providers: 'MCP 插件',
    'component-management': '组件与 MCP 插件',
    'skill-list': '技能库',
    logs: '日志诊断',
    about: '设置'
  };

  $('heading').textContent = titles[name] || name;
  window.scrollTo(0, 0);

  if (name === 'component-management') {
    renderComponentManagement();
  }
  if (name === 'overview') refreshActivity();
}

// Navigation setup
document.querySelectorAll('[data-view]').forEach(b => b.addEventListener('click', () => { view(b.dataset.view); $('heading').focus({preventScroll:true}); }));
document.querySelectorAll('[data-link]').forEach(b => b.addEventListener('click', () => action(() => invoke('official_link', { topic: b.dataset.link }))));

// Update status display with modern badges
function updateStatusDisplay() {
  const runtimeStates = {
    ready: { text: 'MCP 已就绪', type: 'success' },
    starting: { text: '启动中', type: 'warning' },
    stopped: { text: '已停止', type: 'neutral' },
    exited: { text: '异常退出', type: 'error' }
  };

  const tunnelStates = {
    ready: { text: 'Tunnel 已就绪', type: 'success' },
    stopped: { text: '已停止', type: 'neutral' },
    exited: { text: '异常退出', type: 'error' },
    starting_or_disconnected: { text: '启动中或未连接', type: 'warning' },
    disconnected: { text: '连接失败', type: 'error' },
    local_ready_waiting_control_plane: { text: '本地就绪，远端连接待确认', type: 'warning' }
  };

  // Update Runtime status
  const runtimeState = statusReadFailed ? {text:'当前未确认', type:'warning'}
    : runtimeStates[snapshot?.runtime] || {text:'检测中', type:'neutral'};
  const runtimeBadge = $('runtime-status');
  runtimeBadge.textContent = runtimeState.text;
  runtimeBadge.className = `status-badge ${runtimeState.type}`;

  const runtimeCard = $('runtime-card');
  runtimeCard.className = `status-card ${runtimeState.type === 'success' ? 'ready' : runtimeState.type === 'error' ? 'error' : ''}`;

  // Update Tunnel status
  const tunnelState = statusReadFailed ? {text:'当前未确认', type:'warning'}
    : tunnelStates[snapshot?.tunnel] || {text:'连接待确认', type:'neutral'};
  const tunnelBadge = $('tunnel-status');
  tunnelBadge.textContent = tunnelState.text;
  tunnelBadge.className = `status-badge ${tunnelState.type}`;

  const tunnelCard = $('tunnel-card');
  tunnelCard.className = `status-card ${tunnelState.type === 'success' ? 'ready' : tunnelState.type === 'error' ? 'error' : ''}`;

  // A verification is meaningful only for this Manager-owned Runtime session.
  renderVerification();

  // Update system components
  const browserStates = {
    disabled: '未启用',
    component_missing: '组件缺失',
    starting_or_unavailable: '启动中或暂不可用',
    unavailable: '暂不可用',
    edge_missing: '未检测到 Microsoft Edge',
    provider_ready: '组件已连接'
  };
  $('browser-status-display').textContent = statusReadFailed ? '当前未确认'
    : ['timed_out','failed'].includes(snapshot?.component_observations?.browser)
      ? '暂未确认，可刷新状态' : browserStates[snapshot?.browser] || '检测中';
  const readback = $('status-readback');
  const last = statusConfirmedAt ? '上次确认：' + activityClock(statusConfirmedAt)
    : '尚无成功的状态读取';
  const detail = statusReadFailed ? '未能读取当前状态。' + last + '。点击「刷新状态」重查。' : last;
  if (readback.textContent !== detail) readback.textContent = detail;

  $('optional-status-display').textContent = '请在组件管理页面查看组件的真实状态';
  renderLaunchControls();
}

function hideWebApiToken() {
  $('web-api-credentials').classList.add('hidden');
  $('web-api-endpoint').value = '';
  $('web-api-token').value = '';
}

function settingsRowFeedback(id, message, isError = false) {
  const row = $(id);
  if (!row) return;
  row.textContent = message;
  row.classList.toggle('text-danger', isError);
}

function setSettingsControlDisabled(control, disabled) {
  control.dataset.domainDisabled = String(Boolean(disabled));
  control.disabled = Boolean(disabled);
}

function webApiProbeSummary(probe) {
  if (probe?.ok) return '本地连接检测通过，实际允许的工具和文件夹与设置一致。';
  return ({
    configuration_mismatch: '本地接口在运行，但实际权限与设置不同。请核对已保存的设置并重新启动后检测。',
    http_error: '本地接口没有接受检测请求。请核对允许的网站与工具设置，再检测一次。',
    unreachable: '暂时连不上本地接口。请确认 PLA 服务仍在运行，再检测一次。',
    request_failed: '暂时无法完成检测。请刷新状态后重试。'
  })[probe?.status] || '尚未验证本地网页能否调用工具。';
}

function renderWebApi(snapshot) {
  const config = snapshot.config;
  const api = snapshot.web_api || { enabled: false, active: false };
  const pid = snapshot.owned_processes?.runtime?.pid ?? null;
  if (pid !== webApiRuntimePid || !api.active) {
    hideWebApiToken();
    webApiProbe = null;
  }
  webApiRuntimePid = pid;
  if (!webApiEdited) {
    $('web-api-enabled').checked = Boolean(config.web_api_enabled);
    $('web-api-origins').value = (config.web_api_allowed_origins || []).join('\n');
    $('web-api-roots').value = (config.web_api_allowed_roots || ['workspace']).join(', ');
    $('web-api-tool-list-directory').checked = (config.web_api_allowed_tools || []).includes('list_directory');
    $('web-api-tool-read-text').checked = (config.web_api_allowed_tools || []).includes('read_text');
    $('web-api-tool-search-text').checked = (config.web_api_allowed_tools || []).includes('search_text');
    $('web-api-tool-run-process').checked = (config.web_api_allowed_tools || []).includes('run_process');
  }
  const badge = $('web-api-state');
  badge.textContent = api.active
    ? webApiProbe?.ok ? '已验证' : webApiProbe ? '检测未通过' : '已开启 · 待检测'
    : api.enabled ? '已保存 · 未运行' : '已关闭';
  badge.className = 'status-badge ' + (api.active
    ? webApiProbe && !webApiProbe.ok ? 'error' : webApiProbe?.ok ? 'success' : 'warning'
    : api.enabled ? 'warning' : 'neutral');
  $('web-api-endpoint-state').textContent = api.active
    ? '本地接口已监听：' + api.endpoint
    : api.enabled ? '启动 PLA 本机服务后接口才会运行。' : '接口不接受网页请求。';
  setSettingsControlDisabled($('show-web-api-token'), !api.active);
  setSettingsControlDisabled($('test-web-api'), !api.active);
  const tested = webApiProbe
    ? webApiProbeSummary(webApiProbe)
    : api.active ? '接口正在运行，尚未验证实际调用。' : api.enabled ? '启动 PLA 后可检测本地连接。' : '';
  settingsRowFeedback('web-api-public-test', tested, Boolean(webApiProbe && !webApiProbe.ok));
  $('web-api-test-state').textContent = webApiProbe && !webApiProbe.ok
    ? '排查信息：' + webApiProbe.status + (webApiProbe.http_status ? '（HTTP ' + webApiProbe.http_status + '）' : '')
    : '';
  const knownRoots = ['workspace', ...Object.keys(snapshot.workspaces?.roots || {})];
  $('web-api-roots-hint').textContent = '已配置的文件夹简称：' + knownRoots.join('、') + '。这里只授予明确填写的文件夹。';
}

function renderBrowserSettings(config) {
  if (config && !statusReadFailed && !browserPreferenceEdited) {
    $('browser-enabled').checked = Boolean(config.browser_enabled);
    $('browser-port').value = config.browser_port;
  }
  const state = statusReadFailed ? ['当前未确认','warning'] : ({
    provider_ready: ['工具已连接', 'success'],
    disabled: [config?.browser_enabled ? '已保存 · 待启动' : '已关闭', 'neutral'],
    component_missing: ['组件缺失', 'warning'],
    edge_missing: ['未找到 Microsoft Edge', 'warning'],
    starting_or_unavailable: ['启动中或暂不可用', 'warning'],
    unavailable: ['暂不可用', 'warning']
  })[snapshot?.browser] || ['暂未确认', 'neutral'];
  $('browser-preference-state').textContent = state[0];
  $('browser-preference-state').className = 'status-badge ' + state[1];
}

for (const id of ['browser-enabled', 'browser-port']) {
  $(id).addEventListener('input', () => {
    browserPreferenceEdited = true;
    settingsRowFeedback('browser-preference-feedback', '有未保存的浏览器设置。');
  });
}

let autostartReadSequence = 0, autostartChangePending = false;
async function readAutostartStatus(config) {
  const seq = ++autostartReadSequence;
  const box = $('autostart'), label = $('autostart-state');
  try {
    const loginRegistered = await invoke('autostart_status');
    if (seq !== autostartReadSequence || typeof loginRegistered !== 'boolean') {
      if (seq === autostartReadSequence) throw Error('Unknown login registration');
      return null;
    }
    box.indeterminate = false;
    box.checked = Boolean(config.autostart && loginRegistered);
    box.disabled = autostartChangePending;
    label.textContent = Boolean(config.autostart) !== loginRegistered
      ? '保存的偏好与 Windows 登录项不一致。请重新设置，再检查实际状态。'
      : loginRegistered ? '已启用。下次登录 Windows 时将在后台启动 PLA。' : '未启用登录自启动。';
    return Boolean(config.autostart) === loginRegistered ? box.checked : null;
  } catch (_) {
    if (seq !== autostartReadSequence) return null;
    box.indeterminate = true;
    box.disabled = true;
    label.textContent = '暂时无法读取 Windows 登录项；状态未知。点击「刷新状态」重新检查。';
    return null;
  }
}

// Main refresh function
async function refresh(expectedLaunchSequence = launchSequence) {
  let checked;
  try {
    checked = await rpc('status');
    if (!checked?.config || !checked?.workspaces?.roots
        || !['ready','stopped','starting','exited'].includes(checked.runtime)
        || typeof checked.tunnel !== 'string') throw new Error('Desktop status unavailable');
  } catch (error) {
    if (expectedLaunchSequence !== null && expectedLaunchSequence !== launchSequence) return;
    statusReadFailed = true;
    updateStatusDisplay();
    renderBrowserSettings(snapshot?.config);
    renderWorkspaces();
    throw error;
  }
  if (expectedLaunchSequence !== null && expectedLaunchSequence !== launchSequence) return;
  statusReadFailed = false;
  statusConfirmedAt = new Date();
  snapshot = checked;
  const c = snapshot.config;
  finishConnectionReadback(c);

  $('version').textContent = c.version;
  if ($('desktop-current-version')) $('desktop-current-version').textContent = c.version || '待确认';

  updateStatusDisplay();

  $('data-directory').textContent = c.data_directory;

  if (!connectionEdited) {
    $('runtime-port').value = c.runtime_port;
    $('health-port').value = c.health_port;
    $('tunnel-id').value = c.tunnel_id;
  }

  $('credential-status').textContent = c.connection_pending
    ? '上次未完成成套保存，远程启动已阻止。请为此通道重新填写密钥。'
    : c.credential_saved ? '已保存加密凭据' : '尚未保存凭据';
  if (!autostartChangePending) void readAutostartStatus(c);
  renderBrowserSettings(c);
  renderWebApi(snapshot);

  renderWorkspaces();

  const newError = snapshot.last_error ? friendlyError(snapshot.last_error) : '';
  if (newError && newError !== lastBackendError) notice(newError, true);
  lastBackendError = newError;
}

let workspaceEditingSnapshot = null;
let renderedWorkspaceKey = null;

function workspacePathForCompare(text) {
  const value = text.trim().replace(/\//g, '\\');
  const prefix = value.startsWith('\\\\') ? '\\\\' : '';
  const parts = value.slice(prefix.length).split(/\\+/);
  const floor = prefix ? 2 : 1;
  const out = [];
  for (const part of parts) {
    if (!part || part === '.') continue;
    if (part === '..' && out.length > floor) out.pop();
    else if (part !== '..') out.push(part);
  }
  return (prefix + out.join('\\')).toLowerCase();
}

function workspacePathIsAbsolute(text) {
  return /^(?:[a-z]:[\\/]|[\\/]{2}[^\\/]+[\\/]+[^\\/]+)/i.test(text);
}

function workspaceIsBroad(text) {
  const key = workspacePathForCompare(text);
  return /^[a-z]:$|^\\\\[^\\]+\\[^\\]+$/i.test(key);
}

function renderWorkspaceScope() {
  const value = $('workspace-path').value.trim();
  const broad = value && workspacePathIsAbsolute(value) && workspaceIsBroad(value);
  $('workspace-scope').textContent = broad
    ? '范围较广：这里不是单个子文件夹。请确认确实需要整个磁盘或网络共享。'
    : '';
  $('workspace-scope').classList.toggle('text-danger', Boolean(broad));
}

function workspaceChangesAllowed() {
  return !statusReadFailed && ['stopped', 'exited'].includes(snapshot?.runtime)
    && snapshot?.workspaces?.roots && typeof snapshot.workspaces.roots === 'object';
}

function renderWorkspaces() {
  const list = $('workspace-list');
  const roots = snapshot?.workspaces?.roots;
  const known = Boolean(roots && typeof roots === 'object' && !Array.isArray(roots));
  const allowed = Boolean(workspaceChangesAllowed() && known);
  $('workspace-availability').textContent = statusReadFailed || !known
    ? '暂时无法读取文件夹授权。请刷新状态后再修改。'
    : allowed ? '新增文件夹默认只读取；可单独选择是否允许修改或运行程序。'
    : '目前不能更改授权。若 PLA 正在运行，请先到总览停止服务。';
  setSettingsControlDisabled($('save-workspace'), !allowed);
  const key = JSON.stringify([known ? roots : null, allowed]);
  if (renderedWorkspaceKey === key) return;
  renderedWorkspaceKey = key;
  const active = document.activeElement;
  const focusKey = list.contains(active) ? active.dataset.workspaceFocus : null;
  list.replaceChildren();
  $('workspace-list-heading').textContent = known
    ? '已允许访问的文件夹（' + Object.keys(roots).length + '）'
    : '已允许访问的文件夹';

  if (!known || !Object.keys(roots).length) {
    const empty = document.createElement('p');
    empty.className = 'text-muted';
    empty.textContent = known
      ? '尚未添加文件夹。内置的 PLA 专用工作区仍可用于验证，不会因此访问你的其他文件。'
      : '未能确认现有授权范围。';
    list.append(empty);
  }

  for (const [name, root] of Object.entries(known ? roots : {})) {
    const row = document.createElement('div');
    row.className = 'workspace-row';
    const body = document.createElement('div');
    body.className = 'workspace-row-body';
    const title = document.createElement('h3');
    title.textContent = name;
    const path = document.createElement('p');
    path.className = 'workspace-path text-small';
    path.textContent = root.path;
    body.append(title, path);
    if (workspaceIsBroad(root.path)) {
      const scope = document.createElement('p');
      scope.className = 'text-small workspace-scope-warning';
      scope.textContent = /^\\\\/.test(root.path) ? '范围：整个网络共享及其子文件夹' : '范围：整个磁盘及其子文件夹';
      body.append(scope);
    }
    const perms = document.createElement('div');
    perms.className = 'workspace-permissions';
    for (const [label, state] of [
      ['读文件', root.read], ['改文件', root.write], ['运行获准程序', root.execute]
    ]) {
      const tag = document.createElement('span');
      tag.className = 'status-badge ' + (state ? 'success' : 'neutral');
      tag.textContent = label + '：' + (state ? '允许' : '不允许');
      perms.append(tag);
    }
    body.append(perms);
    const actions = document.createElement('div');
    actions.className = 'settings-actions';
    const edit = document.createElement('button');
    edit.type = 'button';
    edit.textContent = '查看／编辑';
    edit.dataset.workspaceFocus = 'edit:' + name;
    edit.onclick = () => editWorkspace(name, root);
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.textContent = '撤销访问';
    remove.className = 'secondary';
    remove.dataset.workspaceFocus = 'remove:' + name;
    setSettingsControlDisabled(remove, !allowed);
    remove.onclick = () => action(async () => {
      if (!workspaceChangesAllowed()) return;
      const expected = snapshot.workspaces.config_sha256;
      if (!window.confirm('撤销「' + name + '」的 PLA 访问权限？文件不会删除；对此文件夹的技能和网页接口授权也可能受影响。')) return;
      try {
        await rpc('workspace_remove', { name, expected_sha256: expected });
      } catch (error) {
        settingsRowFeedback('workspace-feedback', workspaceError(error), true);
        $('workspace-feedback').focus();
        return;
      }
      if (workspaceEditName === name) resetWorkspaceForm();
      await refresh();
      settingsRowFeedback('workspace-feedback', '已撤销 PLA 对该文件夹的访问，原文件保留。');
      $('workspace-list-heading').focus({ preventScroll: true });
    });
    actions.append(edit, remove);
    row.append(body, actions);
    list.append(row);
  }

  if (focusKey) {
    const replacement = [...list.querySelectorAll('[data-workspace-focus]')]
      .find(item => item.dataset.workspaceFocus === focusKey && !item.disabled);
    (replacement || $('workspace-list-heading')).focus({ preventScroll: true });
  }
}

function workspaceError(error) {
  const text = String(error);
  if (/changed|sha-?256|conflict/i.test(text)) return '授权已变化。请刷新状态，取消当前编辑后再重新打开文件夹。';
  if (text.includes('Select an existing directory')) return '没有找到该文件夹。请核对完整路径。';
  if (text.includes('must not overlap private application data')) return '该目录与 PLA 的专用数据目录重叠，不能作为普通工作区。请选择其他文件夹。';
  if (text.includes('Stop Runtime before')) return 'PLA 正在运行。请在总览停止服务后再修改授权。';
  return friendlyError(error);
}

function resetWorkspaceForm() {
  workspaceEditName = null;
  workspaceEditingSnapshot = null;
  $('workspace-name').readOnly = false;
  $('workspace-name').value = '';
  $('workspace-path').value = '';
  $('allow-read').checked = true;
  $('allow-write').checked = false;
  $('allow-execute').checked = false;
  $('workspace-form-heading').textContent = '添加文件夹';
  $('save-workspace').textContent = '允许访问';
  $('cancel-workspace-edit').classList.add('hidden');
  renderWorkspaceScope();
  settingsRowFeedback('workspace-feedback', '');
}

function editWorkspace(name, root) {
  workspaceEditName = name;
  workspaceEditingSnapshot = { ...root, version: snapshot.workspaces.config_sha256 };
  $('workspace-name').value = name;
  $('workspace-name').readOnly = true;
  $('workspace-path').value = root.path;
  $('allow-read').checked = root.read;
  $('allow-write').checked = root.write;
  $('allow-execute').checked = root.execute;
  $('workspace-form-heading').textContent = '查看或编辑：' + name;
  $('save-workspace').textContent = '保存权限';
  $('cancel-workspace-edit').classList.remove('hidden');
  settingsRowFeedback('workspace-feedback', '');
  renderWorkspaceScope();
  $('workspace-form-heading').focus();
}

$('workspace-path').addEventListener('input', renderWorkspaceScope);
$('workspace-add').onclick = () => {
  if (workspaceEditName !== null) {
    $('workspace-form-heading').focus();
    return;
  }
  $('workspace-path').focus();
};

// Button handlers
$('refresh').onclick = refreshReadOnly;

$('save-web-api').onclick = () => action(async () => {
  if (!snapshot || !['stopped', 'exited'].includes(snapshot.runtime)) {
    settingsRowFeedback('web-api-save-state', '保存前请在总览停止 PLA 服务。未保存的设置仍保留。', true);
    return;
  }
  const origins = $('web-api-origins').value.split(/\r?\n/).map(value => value.trim()).filter(Boolean);
  const roots = $('web-api-roots').value.split(/[,\s]+/).map(value => value.trim()).filter(Boolean);
  const tools = [];
  if ($('web-api-tool-list-directory').checked) tools.push('list_directory');
  if ($('web-api-tool-read-text').checked) tools.push('read_text');
  if ($('web-api-tool-search-text').checked) tools.push('search_text');
  if ($('web-api-tool-run-process').checked) tools.push('run_process');
  const enabled = $('web-api-enabled').checked;
  if (enabled && (!origins.length || !roots.length || !tools.length)) {
    settingsRowFeedback('web-api-save-state', '启用前至少选择一个允许的网站、一个文件夹和一项工具。', true);
    return;
  }
  try {
    await rpc('configure', {
      web_api_enabled: enabled,
      web_api_allowed_origins: [...new Set(origins)],
      web_api_allowed_roots: [...new Set(roots)],
      web_api_allowed_tools: [...new Set(tools)]
    });
  } catch (error) {
    settingsRowFeedback('web-api-save-state', '接口设置未保存：' + friendlyError(error), true);
    return;
  }
  webApiEdited = false;
  webApiProbe = null;
  hideWebApiToken();
  settingsRowFeedback('web-api-save-state', '已保存，正在核对实际状态。');
  try {
    await refresh();
    settingsRowFeedback('web-api-save-state', enabled ? '已保存。启动 PLA 后接口才会运行。' : '已保存。接口关闭。');
  } catch (_error) {
    settingsRowFeedback('web-api-save-state', '设置已保存，但暂时无法核对运行状态。请刷新状态。', true);
  }
});

$('test-web-api').onclick = () => action(async () => {
  if (!snapshot?.web_api?.active) return;
  try {
    webApiProbe = await rpc('web_api_test');
  } catch (_error) {
    webApiProbe = { ok: false, status: 'request_failed' };
  }
  renderWebApi(snapshot);
});

$('show-web-api-token').onclick = () => action(async () => {
  const credentials = await rpc('web_api_token');
  $('web-api-endpoint').value = credentials.endpoint;
  $('web-api-token').value = credentials.token;
  $('web-api-token-expiry').textContent = '此Token ' + credentials.expires + '；请勿放入网页源码、URL或Git仓库。';
  $('web-api-credentials').classList.remove('hidden');
  notice('已显示本次Runtime的临时Token。');
});

$('copy-web-api-token').onclick = () => action(async () => {
  const token = $('web-api-token').value;
  if (!token) throw new Error('请先显示本次访问Token');
  try {
    await navigator.clipboard.writeText(token);
    notice('Token已复制到剪贴板。');
  } catch (_error) {
    $('web-api-token').focus();
    $('web-api-token').select();
    notice('自动复制不可用，Token已选中，请手动复制。');
  }
});
$('hide-web-api-token').onclick = hideWebApiToken;
$('web-api-details').addEventListener('toggle', event => {
  if (!event.currentTarget.open) hideWebApiToken();
});

$('save-browser').onclick = () => action(async () => {
  if (!$('browser-port').checkValidity()) {
    settingsRowFeedback('browser-preference-feedback', '请填写 1024 到 65535 之间的端口。', true);
    $('browser-port').closest('details').open = true;
    $('browser-port').focus();
    return;
  }
  try {
    await rpc('configure', {
      browser_enabled: $('browser-enabled').checked,
      browser_port: Number($('browser-port').value)
    });
  } catch (error) {
    settingsRowFeedback('browser-preference-feedback', '浏览器设置未保存：' + friendlyError(error), true);
    return;
  }
  browserPreferenceEdited = false;
  try {
    await refresh();
    settingsRowFeedback('browser-preference-feedback', '已保存。是否可用以右上角的实际连接状态为准。');
  } catch (_error) {
    settingsRowFeedback('browser-preference-feedback', '设置已保存，但状态暂未确认。请刷新状态。', true);
  }
});

function savedRemoteConfiguration() {
  return Boolean(!snapshot?.config?.connection_pending && snapshot?.config?.credential_saved && snapshot.config.tunnel_id);
}

function renderLaunchControls() {
  const runtime = statusReadFailed ? null : snapshot?.runtime;
  const tunnel = statusReadFailed ? null : snapshot?.tunnel;
  const connected = runtime === 'ready' && tunnel === 'ready';
  const missingConfig = !statusReadFailed && Boolean(snapshot?.config) && !savedRemoteConfiguration();
  const working = launchPending || stopPending || updateInstalling;
  const newState = [runtime, tunnel, missingConfig].join('/');
  if (!working && paintedLaunchState && paintedLaunchState !== newState) launchMessage = '';
  paintedLaunchState = newState;
  let buttonText = '启动 PLA';
  let message = '按一次，先启动本机服务，再连接远程通道。';
  if (connected) {
    buttonText = 'PLA 已启动';
    message = '本机服务和远程通道都已就绪。ChatGPT 授权需要在 ChatGPT 里单独验证。';
  } else if (missingConfig) {
    buttonText = '去完成连接配置';
    message = runtime === 'ready'
      ? '本机服务可用。配置远程通道后，才能从 ChatGPT 调用。'
      : '第一次使用，请先保存远程通道和运行密钥。只在本机使用时可以跳过远程配置。';
  } else if (runtime === 'ready' && tunnel === 'disconnected') {
    buttonText = '检查远程连接';
    message = '本机可用，远程通道未连接。请查看诊断；无需重启本机服务。';
  } else if (runtime === 'ready' && tunnel !== 'stopped' && tunnel !== 'exited') {
    buttonText = '检查远程连接';
    message = '本机已就绪，远程连接仍待确认。';
  } else if (runtime === 'ready') {
    message = '本机已就绪；点击启动 PLA 只会补上远程连接。';
  }
  if ((connectionIncomplete || snapshot?.config?.connection_pending) && !connected) {
    buttonText = '检查连接配置';
    message = '上次保存未能确认成套连接配置。检查首次配置后再连接。';
  }
  if (statusReadFailed) {
    buttonText = '重新检查状态';
    message = '当前状态未确认。重新检查不会启动、重启或停止服务。';
  }
  if (launchPending) buttonText = '正在启动 PLA…';
  if (stopPending) buttonText = '正在停止…';
  if (updateInstalling) buttonText = '正在安装更新…';
  for (const button of [$('start'), ...document.querySelectorAll('[data-command="start"]')]) {
    if (!button) continue;
    if (button.textContent !== buttonText) button.textContent = buttonText;
    button.disabled = working || connected;
  }
  for (const button of document.querySelectorAll('[data-command="start-local"]')) {
    button.disabled = working || runtime === 'ready';
  }
  // An in-progress launch can always be stopped via its dedicated action.
  for (const button of [$('stop'), ...document.querySelectorAll('[data-command="stop"]')]) {
    if (button) button.disabled = stopPending || updateInstalling
      || (!launchPending && runtime === 'stopped' && tunnel === 'stopped');
  }
  const detail = (statusReadFailed && !working) ? message : launchMessage || message;
  for (const id of ['launch-status', 'setup-launch-status']) {
    const output = $(id);
    if (output && output.textContent !== detail) output.textContent = detail;
  }
}

async function launchAction(localOnly = false) {
  if (busy || launchPending || stopPending || updateInstalling) return;
  if (statusReadFailed) { await refreshReadOnly(); return; }
  if (!localOnly && (connectionIncomplete || snapshot?.config?.connection_pending)) {
    view('setup');
    $('save-connection').focus();
    return;
  }
  if (!localOnly && snapshot?.config && !savedRemoteConfiguration()) {
    view('setup');
    $(snapshot.config.tunnel_id ? 'secret' : 'tunnel-id').focus();
    return;
  }
  const sequence = ++launchSequence;
  launchPending = true;
  launchMessage = '正在检查本机服务和远程连接…';
  renderLaunchControls();
  let readingPhase = false;
  let previousPhase = '', phaseSince = Date.now();
  const progress = setInterval(async () => {
    if (readingPhase || sequence !== launchSequence) return;
    readingPhase = true;
    try {
      const {phase} = await invoke('desktop_start_progress', {});
      if (sequence !== launchSequence || !launchPending) return;
      const stages = {checking:'正在检查本机服务和远程连接…',
        local:'正在启动本机服务…', remote:'本机已就绪，正在连接远程通道…'};
      if (stages[phase]) {
        if (phase !== previousPhase) { previousPhase = phase; phaseSince = Date.now(); }
        launchMessage = stages[phase];
        if (Date.now() - phaseSince >= 20000) {
          launchMessage = ({checking:'仍在检查本机状态', local:'本机服务仍在启动', remote:'仍在等待远程通道确认'})[phase]
            + '，暂未收到完成回执。无需重复点击；需要取消时可点「停止 PLA 服务」。';
        }
        renderLaunchControls();
      }
    } catch (_error) {
      // The final invocation reports the actual result.
    } finally {
      readingPhase = false;
    }
  }, 500);
  try {
    const result = await invoke('desktop_start', {localOnly});
    if (sequence !== launchSequence) return;
    if (result.outcome === 'launch_unconfirmed') {
      statusReadFailed = true;
      updateStatusDisplay();
      notice(friendlyError(result.message || '远程连接结果尚未确认，请刷新状态。'), true);
      return;
    }
    await refresh(sequence);
    if (sequence !== launchSequence) return;
    const messages = {
      connected: '本机服务和远程通道已就绪。请在 ChatGPT 验证一次真实调用。',
      local_only: '本机服务已就绪；没有开始远程连接。',
      remote_waiting: '本机已就绪，远程连接待确认。可以点「检查远程连接」。',
      remote_failed: '本机可用，远程连接未建立。请查看诊断。',
      local_waiting: '本机服务还未就绪。请刷新状态或查看诊断。',
      cancelled: '启动已中止；请查看当前服务状态。',
      busy: '已有启动或停止请求；请查看当前状态。',
      needs_config: '请先保存远程通道和运行密钥。'
    };
    let outcome = result.outcome;
    if (outcome === 'connected' && (snapshot.runtime !== 'ready' || snapshot.tunnel !== 'ready')) {
      outcome = snapshot.runtime === 'ready' ? 'remote_waiting' : 'local_waiting';
    }
    launchMessage = messages[outcome] || '';
    if (result.outcome === 'needs_config') {
      view('setup');
      $('tunnel-id').focus();
    } else if (result.outcome === 'remote_failed' && result.message) {
      notice(friendlyError(result.message), true);
    }
  } catch (error) {
    if (sequence === launchSequence) {
      statusReadFailed = true;
      updateStatusDisplay();
      launchMessage = '未能确认启动结果。请查看诊断。';
      notice(friendlyError(error), true);
    }
  } finally {
    clearInterval(progress);
    if (sequence === launchSequence) {
      launchPending = false;
      renderLaunchControls();
    }
  }
}

async function stopService() {
  if (stopPending || updateInstalling) return;
  if (!window.confirm('停止 PLA 服务？远程连接会断开，正在本机执行的任务可能中断。')) return;
  const sequence = ++launchSequence;
  launchPending = false;
  stopPending = true;
  launchMessage = '已请求停止服务，正在确认…';
  renderLaunchControls();
  try {
    await invoke('desktop_stop', {});
    await refresh(sequence);
    const stopped = snapshot.runtime === 'stopped' && snapshot.tunnel === 'stopped';
    if (sequence === launchSequence) launchMessage = stopped ? 'PLA 服务已停止。' : '停止结果尚未确认，请查看诊断。';
  } catch (error) {
    if (sequence === launchSequence) {
      launchMessage = '停止结果尚未确认，请查看诊断。';
      notice(friendlyError(error), true);
    }
  } finally {
    if (sequence === launchSequence) {
      stopPending = false;
      renderLaunchControls();
    }
  }
}

$('start').onclick = () => launchAction();
$('stop').onclick = stopService;
document.querySelectorAll('[data-command="stop"]').forEach(button => button.onclick = stopService);
document.querySelectorAll('[data-command="start"]').forEach(button => button.onclick = () => launchAction());
document.querySelectorAll('[data-command="start-local"]').forEach(button => button.onclick = () => launchAction(true));

function connectionFeedback(message, revision, warning = false) {
  settingsRowFeedback('connection-feedback', message + (revision !== connectionRevision
    ? ' 后续编辑尚未保存。' : ''), warning);
}
function finishConnectionReadback(config) {
  const expected = pendingConnectionReadback;
  if (!expected) return;
  pendingConnectionReadback = null;
  const matched = !config.connection_pending && Object.entries(expected.fields).every(([key, value]) => config[key] === value)
    && (!expected.wroteSecret || config.credential_saved === true);
  connectionIncomplete = !matched;
  if (!matched) {
    connectionFeedback('保存操作已收到回执，但重新读取的配置不匹配。请核对后再保存，尚未验证远程连通。', expected.revision, true);
    return;
  }
  if (expected.revision === connectionRevision) connectionEdited = false;
  const credential = expected.wroteSecret ? '已保存新的加密密钥。'
    : config.credential_saved ? '沿用已保存的密钥。' : '尚未设置密钥。';
  connectionFeedback('已保存并读回通道与端口。' + credential + ' 远程连通与 ChatGPT 授权需分别检查。', expected.revision);
}
$('save-connection').onclick = () => {
  if (busy) return;
  // Read the submission at click time, before any await. Never store the key in localStorage.
  const revision = connectionRevision;
  const fields = Object.freeze({
    runtime_port: Number($('runtime-port').value),
    health_port: Number($('health-port').value),
    tunnel_id: $('tunnel-id').value.trim()
  });
  const secret = $('secret').value;
  const fail = (id, message) => {
    const field = $(id);
    if (field.closest('details')) field.closest('details').open = true;
    field.setAttribute('aria-invalid', 'true');
    field.focus();
    connectionFeedback(message, revision, true);
  };
  for (const [key, id] of [['runtime_port','runtime-port'],['health_port','health-port']]) {
    if (!Number.isInteger(fields[key]) || fields[key] < 1024 || fields[key] > 65535)
      return fail(id, '请填写 1024 到 65535 之间的整数端口。');
    if (fields[key] === snapshot?.config?.browser_port)
      return fail(id, '本机、远程通道和浏览器工具不能共用端口。');
  }
  if (fields.runtime_port === fields.health_port)
    return fail('health-port', '两个端口不能相同。');
  if (fields.tunnel_id && !/^tunnel_[a-z0-9]{32}$/.test(fields.tunnel_id))
    return fail('tunnel-id', '通道编号格式不正确，请从管理页重新复制。');
  if (secret && (secret.length < 10 || secret.length > 4096 || /\s/.test(secret)))
    return fail('secret', '请填写不含空格的运行密钥，或留空沿用已保存的密钥。');
  return action(async () => {
    pendingConnectionReadback = null;
    connectionFeedback('正在保存提交时的连接配置…', revision);
    let receipt;
    try {
      receipt = await rpc('connection_save', {...fields, secret});
    } catch (error) {
      const reason = String(error);
      if (reason === 'Stop services before changing configuration') {
        connectionFeedback('服务仍在运行，本次未保存。先停止服务，再重新提交。', revision, true);
        return;
      }
      if (reason === 'Provide the runtime API key for this Tunnel ID' ||
          reason === 'Enter the Tunnel ID before saving the runtime API key') {
        const field = reason.startsWith('Enter') ? 'tunnel-id' : 'secret';
        if (revision === connectionRevision) fail(field, field === 'secret'
          ? '请为这个通道重新输入密钥。项目不会沿用未确认属于它的旧密钥。'
          : '请先填写通道编号，再提交密钥。');
        else connectionFeedback('此前没有成套保存。请检查当前的通道和密钥。', revision, true);
        return;
      }
      connectionIncomplete = true;
      connectionFeedback('未收到成套保存确认。请刷新后核对，确认前不要启动远程连接。', revision, true);
      return;
    }
    if (receipt?.completed !== true || receipt.configuration_saved !== true ||
        (secret && receipt.key_saved !== true)) {
      connectionIncomplete = true;
      const detail = receipt?.configuration_saved ? '通道与端口已保存，但没有完成成套设置。' : '没有确认连接配置已保存。';
      connectionFeedback(detail + (receipt?.connection_pending
        ? ' 已阻止远程启动，重新输入此通道的密钥并保存。'
        : ' 请刷新核对后，再决定是否重试。'), revision, true);
      return;
    }
    if (secret && connectionRevision === revision && $('secret').value === secret) $('secret').value = '';
    connectionIncomplete = true;
    pendingConnectionReadback = {revision, fields, wroteSecret: Boolean(secret)};
    try {
      await refresh();
      if (pendingConnectionReadback) throw new Error('Status readback did not complete');
    } catch (_) {
      connectionFeedback('保存已收到回执，但暂未读回配置。点击「刷新状态」确认，不必重复输入密钥。', revision, true);
    }
  });
};

$('cancel-workspace-edit').onclick = () => {
  const name = workspaceEditName;
  resetWorkspaceForm();
  const previous = [...$('workspace-list').querySelectorAll('[data-workspace-focus]')]
    .find(item => item.dataset.workspaceFocus === 'edit:' + name);
  (previous || $('workspace-add')).focus();
};

$('save-workspace').onclick = () => action(async () => {
  const name = workspaceEditName ?? $('workspace-name').value.trim();
  const editing = workspaceEditName !== null;
  const path = $('workspace-path').value.trim();
  const perms = { read: $('allow-read').checked, write: $('allow-write').checked, execute: $('allow-execute').checked };
  const fail = (message, id) => {
    settingsRowFeedback('workspace-feedback', message, true);
    $(id || 'workspace-feedback').focus();
  };
  if (!workspaceChangesAllowed()) return fail('当前无法更改权限。请刷新状态，必要时先停止 PLA 服务。');
  const cfg = snapshot.workspaces;
  if (editing && cfg.config_sha256 !== workspaceEditingSnapshot?.version) {
    return fail('打开后授权已变化。请取消编辑并重新打开该文件夹，核对最新权限。');
  }
  if (!workspacePathIsAbsolute(path)) return fail('请填写已有文件夹的完整 Windows 路径。', 'workspace-path');
  if (!name) return fail('请填写文件夹的简称。', 'workspace-name');
  if (!editing && Object.hasOwn(cfg.roots, name)) {
    return fail('这个简称已被使用。请换一个简称，或编辑原有文件夹。', 'workspace-name');
  }
  const previousPath = workspacePathForCompare(workspaceEditingSnapshot?.path || '');
  const newPath = workspacePathForCompare(path);
  if ((!editing || previousPath !== newPath) && Object.entries(cfg.roots).some(([key, root]) =>
    key !== name && workspacePathForCompare(root.path) === newPath)) {
    return fail('这个文件夹已经有授权。请编辑原有项目，不必重复添加。', 'workspace-path');
  }
  if (!Object.values(perms).some(Boolean)) return fail('至少选择一种权限；如要移除全部访问，请用「撤销访问」。', 'allow-read');
  const addedScope = !editing || previousPath !== newPath;
  const enablesWrite = perms.write && (addedScope || !workspaceEditingSnapshot?.write);
  const enablesExecute = perms.execute && (addedScope || !workspaceEditingSnapshot?.execute);
  if ((addedScope && workspaceIsBroad(path)) || enablesWrite || enablesExecute) {
    const effects = [
      workspaceIsBroad(path) ? '范围包含整个磁盘或网络共享及其子文件夹。' : '范围包含所选文件夹及其子文件夹。',
      enablesWrite ? '可以创建、修改或删除文件。' : '',
      enablesExecute ? '可以在这里运行已获准的程序；工作文件夹不是沙箱。' : ''
    ].filter(Boolean);
    if (!window.confirm('确认以下访问范围与权限？\n' + path + '\n' + effects.join('\n'))) return;
  }
  try {
    await rpc('workspace_save', {
      mode: editing ? 'update' : 'create',
      name, path, ...perms,
      expected_sha256: editing ? workspaceEditingSnapshot.version : cfg.config_sha256
    });
  } catch (error) {
    return fail(workspaceError(error));
  }
  resetWorkspaceForm();
  try {
    await refresh();
    settingsRowFeedback('workspace-feedback', editing ? '已保存文件夹权限。' : '已允许 PLA 按所选权限访问该文件夹。');
  } catch (_error) {
    settingsRowFeedback('workspace-feedback', '已保存，但暂未读回新权限。请刷新状态。', true);
  }
  $('workspace-feedback').focus();
});

$('verify').onclick = () => action(async () => {
  const result = await rpc('verify');
  await refresh();
  notice(`真实本地 MCP 调用：${result.local_mcp}。Tunnel 链路及 ChatGPT 调用需分别验收。`);
});

$('complete-setup').onclick = () => action(async () => {
  if (!snapshot.local_mcp_verified) throw '请先完成真实本地工具验证。';
  await rpc('configure', { onboarding_complete: true });
  await refresh();
  view('overview');
  notice('本机设置已完成。ChatGPT 授权和远程调用仍需单独验证。');
});

// Render only allow-listed state and failure categories in the ordinary-user summary.
// Raw messages, paths and the full report remain local, separately requested details.
function activityRecovery(row) {
  const reason = row?.policy_reason;
  if (row?.failure_class === 'policy_denied') {
    if (['outside_root', 'root_access_denied', 'protected_path'].includes(reason))
      return {reason: '操作被目录权限规则拦下，并非程序崩溃。', next: '确认选对了文件夹；只检查这个任务需要的目录授权。', page:'workspaces', label:'查看已授权文件夹'};
    if (reason === 'component_disabled')
      return {reason: '所需组件未启用。', next:'检查该组件的安装、启用和连接状态。', page:'component-management', label:'查看组件'};
    if (reason === 'program_not_allowed' || reason === 'confirmation_required')
      return {reason: '操作需要程序授权或人工确认。', next:'先核对请求及程序来源，不要为了排错扩大权限。', page:'about', label:'检查权限设置'};
    return {reason: '操作被现有权限规则拦下。', next:'核对原请求，不要通过放宽全部权限来重试。'};
  }
  switch (row?.failure_class) {
    case 'dependency_error': case 'provider_error':
      return {reason:'组件没有完成调用。', next:'检查对应组件状态，再决定是否重试。', page:'component-management', label:'查看组件'};
    case 'missing_resource':
      return {reason:'所需资源未找到。', next:'核对所选文件、文件夹或已安装组件。'};
    case 'validation_error':
      return {reason:'请求未通过检查。', next:'重新核对输入；若刚修改过文件，先刷新再操作。'};
    case 'timeout':
      return {reason:'规定时间内未收到结果。', next:'先确认原操作有没有完成，尤其是会修改文件的操作。'};
    case 'cancelled':
      return {reason:'该次操作已取消。', next:'如果是你主动取消，无需处理。'};
    default:
      return {reason:'这次调用未成功；现有记录不能确定具体原因。', next:'对照调用时间，查看本次日志；不要重复执行可能已经写入的操作。'};
  }
}
function diagnosticAdvice(state) {
  if (!state || !['ready','starting','stopped','exited'].includes(state.runtime))
    return ['尚不能确认本机状态。','稍后再次检查，或查看本次日志。'];
  if (state.runtime === 'stopped') return ['本机服务未启动。','需要使用时从总览启动。','overview','前往总览'];
  if (state.runtime === 'exited') return ['本机服务意外退出。','先查看本次日志，确认没有未完成的工作，再从总览启动。','overview','前往总览'];
  if (state.runtime === 'starting') return ['本机服务尚未就绪。','等待片刻再检查；如果一直没有变化，查看本次日志。'];
  if (state.tunnel === 'stopped') return ['本机服务就绪，远程连接未启动。','只在本机使用可以保持现状。要从 ChatGPT 使用，请到总览连接。','overview','前往总览'];
  if (['starting_or_disconnected','local_ready_waiting_control_plane','starting'].includes(state.tunnel))
    return ['本机服务就绪，远程连接尚未确认。','稍后复查；持续未连接时核对网络和本机连接配置。','setup','查看连接配置'];
  if (['disconnected','exited'].includes(state.tunnel))
    return ['本机服务就绪，远程连接已断开。','检查网络和本机连接配置；不要把密钥贴到聊天中。','setup','查看连接配置'];
  if (state.tunnel !== 'ready') return ['本机服务就绪，远程状态未知。','请稍后复查，不要把未知状态当作已经连接。'];
  return ['本机服务和远程连接均已就绪。','这不是 ChatGPT 已获得授权的证明。可在 ChatGPT 中让它列出一个已授权文件夹。'];
}
function clearActivityDiagnostic() {
  $('diag-activity').hidden = true;
  $('diag-activity-summary').textContent = '';
  $('diag-activity-next').hidden = true;
  $('diag-activity-next').onclick = null;
}
function openActivityDiagnostic(activity) {
  const hint = activityRecovery(activity);
  view('logs');
  $('diag-activity-heading').textContent = '所选的本机工具调用 · ' + activityConversationLabel(activity.conversation_number)
    + ' · ' + activityClock(activity.started_at);
  $('diag-activity-summary').textContent = hint.reason + '\n' + hint.next;
  const next = $('diag-activity-next');
  next.hidden = !hint.page;
  next.onclick = hint.page ? () => { view(hint.page); $('heading').focus({preventScroll:true}); } : null;
  if (hint.page) next.textContent = hint.label;
  $('diag-activity').hidden = false;
  $('diag-activity-heading').focus();
}
for (const link of document.querySelectorAll('[data-view="logs"]')) link.addEventListener('click', clearActivityDiagnostic);

let diagChecking = false;
$('diag-check').onclick = async () => {
  clearActivityDiagnostic();
  if (diagChecking) return;
  diagChecking = true;
  const summary = $('diag-summary'), button = $('diag-check'), next = $('diag-next');
  button.setAttribute('aria-busy', 'true');
  next.hidden = true;
  next.onclick = null;
  summary.textContent = '正在检查本机状态…';
  try {
    const state = await rpc('status');
    const [what, how, page, label] = diagnosticAdvice(state);
    summary.textContent = what + '\n' + how;
    if (page) {
      next.textContent = label; next.hidden = false;
      next.onclick = () => { view(page); $('heading').focus({preventScroll:true}); };
    }
  } catch (_) {
    summary.textContent = '没有读到当前状态，不能据此判定故障。请稍后重试或查看本次日志。';
  } finally {
    diagChecking = false; button.removeAttribute('aria-busy');
  }
};
$('diag-history').addEventListener('toggle', () => {
  const dir = snapshot?.config?.data_directory;
  if ($('diag-history').open) $('diag-folder').textContent = dir ? dir.replace(/[\\/]+$/, '') + '\\logs' : '尚未取得本次安装的数据目录。请刷新状态，再展开这里。';
});
let logReading = false;
$('load-logs').onclick = async () => {
  if (logReading) return;
  logReading = true;
  try {
    const result = await rpc('logs');
    $('log-output').textContent = result.lines.join('\n') || '本次没有已记录的日志；这不代表上次运行也没有。';
  } catch (_) { $('log-output').textContent = '本次日志未读取成功。可重新读取，或查看下方历史日志位置。'; }
  finally { logReading = false; }
};
$('diagnose').onclick = () => action(async () => {
  const output = $('diag-saved'); output.textContent = '正在保存本机报告…';
  try {
    const report = await rpc('diagnose');
    output.textContent = '已保存到本机，未发送：' + report.report_path;
  } catch (_) { output.textContent = '未能确认保存成功。请检查本机日志目录，再决定是否重试。'; }
});

$('autostart').onchange = () => action(async () => {
  const box = $('autostart'), label = $('autostart-state'), desired = box.checked;
  ++autostartReadSequence;
  autostartChangePending = true; box.disabled = true;
  let error = null, actual = null;
  try {
    try { await invoke('autostart', {enabled: desired}); } catch (e) { error = e; }
    await refresh();
    actual = await readAutostartStatus(snapshot.config);
  } catch (e) {
    error = error || e;
    box.indeterminate = true;
    label.textContent = '无法确认已保存的登录偏好；点击「刷新状态」重新检查。';
  } finally {
    autostartChangePending = false;
    box.disabled = box.indeterminate;
  }
  if (error) {
    label.textContent = '本次更改未成功。' + label.textContent;
    notice(friendlyError(error), true);
  } else if (actual === desired) {
    label.textContent = '已保存。' + label.textContent;
  } else if (actual !== null) {
    label.textContent = '尚未确认更改生效。' + label.textContent;
  }
});

// Signed updater uses a fixed HTTPS endpoint and an embedded Tauri public key.
// Unsigned builds never expose the installation command.
let signedUpdateCandidate = false;
let updateDiscoveryPending = false;
let trayRequestedOverview = false;

function setUpdateCurrentVersion(value) {
  if (typeof value === 'string' && value.trim()) $('desktop-current-version').textContent = value;
}

function verifiedUpdateReady(gate) {
  return gate?.ready === true && Array.isArray(gate.active_roles)
    && gate.active_roles.length === 0 && gate.unfinished_tasks === 0;
}

async function refreshUpdateReadiness() {
  if (!signedUpdateCandidate || updateInstalling) return;
  const install = $('install-signed-update');
  const preflight = $('desktop-update-preflight');
  install.hidden = true;
  preflight.textContent = '安装前检查：正在检查本机服务和后台任务…';
  try {
    const gate = await rpc('update_preflight');
    if (!signedUpdateCandidate) return;
    const ready = verifiedUpdateReady(gate);
    preflight.textContent = ready
      ? '安装前检查通过：本机没有活动服务或待完成的后台任务，安装时会再次确认。'
      : describeUpdateBlock(gate || {});
    install.hidden = !ready;
  } catch (_error) {
    preflight.textContent = '未能确认本机可以安全升级。请重新检查，或查看日志诊断。';
  }
}

async function checkDesktopUpdate(announce = false) {
  if (updateDiscoveryPending || updateInstalling) return;
  updateDiscoveryPending = true;
  try {
    await discoverDesktopUpdate(announce);
  } finally {
    updateDiscoveryPending = false;
  }
}

async function discoverDesktopUpdate(announce) {
  const label = $('desktop-update-state');
  const install = $('install-signed-update');
  const preflight = $('desktop-update-preflight');
  const recheck = $('check-update-readiness');
  signedUpdateCandidate = false;
  install.hidden = true;
  recheck.hidden = true;
  preflight.textContent = '尚未确认有可安装的签名更新。';
  label.textContent = '正在检查 GitHub 稳定版…';
  let signedError = '';
  try {
    const signed = await invoke('signed_update_check', {});
    setUpdateCurrentVersion(signed.current_version);
    if (signed.status === 'available' && signed.installable === true) {
      label.textContent = '发现已签名更新 ' + signed.version + '。';
      signedUpdateCandidate = true;
      await refreshUpdateReadiness();
      recheck.hidden = !signedUpdateCandidate;
      localStorage.setItem('pla-desktop-last-update-check', String(Date.now()));
      if (announce) notice(label.textContent);
      return;
    }
    if (signed.status === 'latest') {
      label.textContent = '已是最新的签名稳定版。';
      preflight.textContent = '暂无可安装的更新，无需检查本机状态。';
      localStorage.setItem('pla-desktop-last-update-check', String(Date.now()));
      if (announce) notice(label.textContent);
      return;
    }
    if (signed.status === 'unconfigured') {
      preflight.textContent = '此构建不支持应用内签名安装，可从官方发布页手动更新。';
    }
  } catch (e) {
    signedError = String(e);
    preflight.textContent = '签名更新通道暂未确认，不能从这里安装。';
  }
  // Unconfigured unsigned builds and temporarily unavailable metadata fall
  // back to read-only release discovery, never to an unsigned install.
  try {
    const result = await rpc('update_check');
    setUpdateCurrentVersion(result.current_version);
    const latest = result.latest_version || '';
    const messages = {
      latest: '已是最新公开稳定版（' + latest + '）。',
      available_manual: '发现新版本 ' + latest + '；请从官方 Releases 页面手动下载安装。',
      pending_installer: '已发现新版本 ' + latest + '，安装包尚未发布。',
      unavailable: result.message || '网络连接失败，无法检查更新。',
      invalid_release: '最新版本信息格式不符合 PLA 稳定版规则。',
      unsupported_version: '当前版本格式不受支持。'
    };
    label.textContent = messages[result.status] || '更新状态未知。';
    if (signedError && result.status === 'available_manual') {
      label.textContent += '（签名更新通道暂不可用）';
    }
    if (['latest', 'available_manual', 'pending_installer'].includes(result.status)) {
      localStorage.setItem('pla-desktop-last-update-check', String(Date.now()));
    }
    if (result.status === 'available_manual' || announce) notice(label.textContent);
  } catch (e) {
    label.textContent = '暂时无法检查更新，请确认网络或代理连接。';
    if (announce) notice(friendlyError(e), true);
  }
}
$('check-desktop-update').onclick = () => action(() => checkDesktopUpdate(true));
$('check-update-readiness').onclick = () => action(refreshUpdateReadiness);
function describeUpdateBlock(gate) {
  const roles = Array.isArray(gate.active_roles) ? gate.active_roles : [];
  const reasons = [];
  if (roles.some(role => ['runtime', 'tunnel', 'runner', 'browser', 'agent-pet', 'mode-engine'].includes(role))) {
    reasons.push('PLA 服务还在运行：在总览点击「停止服务」');
  }
  if (roles.some(role => role === 'component_installation_lock' || role.startsWith('installer:'))) {
    reasons.push('组件正在安装：到组件管理查看进度，完成后再来');
  }
  if (roles.includes('unfinished_background_tasks')) {
    const count = Number.isSafeInteger(gate.unfinished_tasks) && gate.unfinished_tasks > 0 ? gate.unfinished_tasks + ' 项' : '有';
    reasons.push(count + '后台任务未结束：等待完成，或从原任务入口收尾');
  }
  if (roles.includes('task_store_unavailable')) {
    reasons.push('无法确认后台任务状态：先查看日志诊断，停止服务不一定能修复');
  }
  if (!reasons.length) reasons.push('未能确认 PLA 可以安全安装：请刷新状态并查看诊断');
  return '暂时不能升级。' + reasons.join('；') + '。';
}

$('install-signed-update').onclick = () => action(async () => {
  if (!signedUpdateCandidate || $('install-signed-update').hidden) return;
  if (!window.confirm('升级时 PLA 会退出。请先保存正在做的工作。继续检查能否安全安装吗？')) return;
  const label = $('desktop-update-state');
  const install = $('install-signed-update');
  let attemptedInstall = false;
  let unlisten;
  updateInstalling = true;
  renderLaunchControls();
  try {
    const gate = await rpc('update_preflight');
    if (!verifiedUpdateReady(gate)) {
      $('desktop-update-preflight').textContent = describeUpdateBlock(gate || {});
      install.hidden = true;
      return;
    }
    if (typeof window.__TAURI__?.event?.listen === 'function') {
      try {
        unlisten = await window.__TAURI__.event.listen('desktop-update-progress', ({payload}) => {
          if (!updateInstalling || !payload) return;
          if (payload.phase === 'downloading') {
            const percent = payload.total > 0 ? Math.min(100, Math.floor(payload.received * 100 / payload.total)) : null;
            label.textContent = percent === null ? '正在下载安装包…' : '正在下载安装包：' + percent + '%';
          } else if (payload.phase === 'validating') {
            label.textContent = '下载完成，正在校验签名…';
          } else if (payload.phase === 'installing') {
            label.textContent = '校验完成，即将打开 Windows 安装器…';
          }
        });
      } catch (_error) {
        // Lack of a progress listener must never affect signature checking.
      }
    }
    attemptedInstall = true;
    label.textContent = '正在下载并校验已签名的安装包…';
    await invoke('signed_update_install', {});
  } catch (error) {
    install.hidden = true;
    if (attemptedInstall) {
      signedUpdateCandidate = false;
      $('check-update-readiness').hidden = true;
      $('desktop-update-preflight').textContent = '安装前检查：重新检查签名更新后再继续。';
    } else {
      $('desktop-update-preflight').textContent = '无法确认本机状态。请重新检查。';
    }
    label.textContent = attemptedInstall
      ? '升级未完成。请点击「立即检查」再试；若仍失败，请查看诊断。'
      : '暂时无法核实能否安全升级，请刷新状态或查看诊断。';
    notice(friendlyError(error), true);
  } finally {
    updateInstalling = false;
    if (typeof unlisten === 'function') unlisten();
    renderLaunchControls();
  }
});
setTimeout(() => {
  const previous = Number(localStorage.getItem('pla-desktop-last-update-check')) || 0;
  if (!launchPending && !stopPending && !updateInstalling && Date.now() - previous >= 24 * 60 * 60 * 1000) checkDesktopUpdate(false);
}, 10000);

async function quitCurrentApp() {
  if (stopPending || updateInstalling) return;
  if (!window.confirm('彻底退出 PLA？本机服务和远程连接都会停止，正在执行的工作可能中断。')) return;
  ++launchSequence;
  launchPending = false;
  stopPending = true;
  launchMessage = '正在退出 PLA…';
  renderLaunchControls();
  try {
    await invoke('quit_app', {});
  } catch (error) {
    stopPending = false;
    launchMessage = '';
    renderLaunchControls();
    notice(friendlyError(error), true);
  }
}
$('quit-app').onclick = quitCurrentApp;

function dispatchDesktopTrayRequest({payload} = {}) {
  if (payload === 'overview') {
    trayRequestedOverview = true;
    view('overview');
    if (!launchPending && !stopPending && !updateInstalling) {
      void refresh().catch(error => notice(friendlyError(error), true));
    }
    return;
  }
  if (payload !== 'stop' && payload !== 'quit') return;
  // A tray request is not confirmation; an uninitialized window must not
  // run the operation. Both paths reuse the same UI button handlers.
  if (!snapshot) {
    notice('本机状态尚未读取，未停止或退出。请等状态加载后再试。', true);
    return;
  }
  if (payload === 'stop') void stopService();
  else void quitCurrentApp();
}
if (typeof window.__TAURI__?.event?.listen === 'function') {
  void window.__TAURI__.event.listen('desktop-tray-request', dispatchDesktopTrayRequest).catch(() => {});
}

// Component Manager Integration
let componentManagerInstance = null;
let currentComponentView = 'runtime';

function initComponentManager() {
  if (typeof ComponentManager !== 'undefined') {
    const appInterface = {
      invoke: async (command, args) => {
        return await rpc(command, args);
      },
      showNotification: (message, type) => {
        notice(message, type === 'error');
      },
      renderCurrentView: () => {
        renderComponentManagement();
      },
      get currentView() { return currentComponentView; },
      set currentView(value) {
        if (['runtime', 'repositories', 'marketplace'].includes(value)) currentComponentView = value;
      }
    };

    componentManagerInstance = new ComponentManager(appInterface);
    window.componentManager = componentManagerInstance;

    componentManagerInstance.init().then(() => {
      if (!$('component-management').classList.contains('hidden') && currentComponentView !== 'runtime') {
        renderComponentManagement();
      }
    }).catch(error => notice(friendlyError(error), true));
  }
}

function renderComponentManagement() {
  if (!componentManagerInstance) {
    initComponentManager();
  }

  const content = $('component-management-content');
  if (!content) return;

  const runtimeSelected = currentComponentView === 'runtime';
  $('providers').classList.toggle('hidden', !runtimeSelected);
  content.classList.toggle('hidden', runtimeSelected);

  for (const tab of ['runtime', 'repositories', 'marketplace']) {
    const selected = currentComponentView === tab;
    $('view-' + tab).classList.toggle('selected', selected);
    $('view-' + tab).setAttribute('aria-pressed', String(selected));
  }

  if (runtimeSelected) {
    if (typeof loadProviders === 'function') action(loadProviders);
    return;
  }

  if (!componentManagerInstance) return;
  content.replaceChildren();

  let viewContent;

  switch (currentComponentView) {
    case 'repositories':
      viewContent = componentManagerInstance.renderRepositoryManager();
      break;
    case 'marketplace':
      viewContent = componentManagerInstance.renderProviderMarketplace();
      break;
    default:
      viewContent = componentManagerInstance.renderProviderMarketplace();
  }

  content.appendChild(viewContent);
}

// Component management view switchers
$('view-runtime').onclick = () => {
  currentComponentView = 'runtime';
  renderComponentManagement();
};

if ($('view-repositories')) {
  $('view-repositories').onclick = () => {
    currentComponentView = 'repositories';
    renderComponentManagement();
  };
}

if ($('view-marketplace')) {
  $('view-marketplace').onclick = () => {
    currentComponentView = 'marketplace';
    renderComponentManagement();
  };
}

// Activity polling never invokes the expensive full status/probe path.
let activityLoading = false;
let lastActivityRows = [];
let lastComponentRows = [];
let lastActivitySuccess = null;
let activityResponse = null;
let activityExpanded = false;
const ACTIVITY_PREVIEW_COUNT = 6;
$('activity-filter').onchange = () => renderActivity(activityResponse?.available === true);
$('activity-more').onclick = () => {
  activityExpanded = !activityExpanded;
  renderActivity(activityResponse?.available === true);
};

function activityState(entry, now = Date.now()) {
  if (entry?.outcome === 'success') return 'success';
  if (entry?.outcome === 'failed') return entry.failure_class === 'policy_denied' ? 'blocked' : 'failed';
  const age = now - Date.parse(entry?.started_at);
  return entry?.outcome === 'unknown' && Number.isFinite(age) && age >= 0 && age <= 120000
    ? 'pending' : 'unknown';
}
function renderVerification() {
  const badge = $('verified-status');
  const card = $('verification-card');
  let label = '等待Runtime状态';
  let kind = 'neutral';

  if (statusReadFailed) {
    label = '当前未确认';
    kind = 'warning';
  } else if (!snapshot || snapshot.runtime === 'stopped' || snapshot.runtime === 'exited'
      || (activityResponse && !activityResponse.runtime_alive)) {
    label = '未连接';
  } else if (snapshot.runtime !== 'ready') {
    label = '等待Runtime就绪';
  } else if (!activityResponse || activityResponse.available !== true) {
    label = '活动状态不可用';
    kind = 'warning';
  } else {
    const start = Date.parse(activityResponse.runtime_started_at);
    const now = Date.now();
    // Never trust old events or a missing session marker.
    const session = Number.isFinite(start)
      ? activityResponse.activities.filter(entry => {
          const when = Date.parse(entry.started_at);
          return Number.isFinite(when) && when >= start && when <= now;
        })
      : [];
    const latest = session[0];
    if (latest) {
      const state = activityState(latest, now);
      [label, kind] = ({
        blocked:['按权限规则未执行','warning'], failed:['最近调用失败','error'],
        success:['本地调用已验证','success'], pending:['调用进行中','warning'], unknown:['调用状态未知','warning']
      })[state];
    } else if (snapshot.local_mcp_verified && Number.isFinite(start)) {
      // Keep the explicit diagnostic available as another valid proof.
      label = '本地诊断已通过';
      kind = 'success';
    } else {
      label = '等待工具调用';
    }
  }
  badge.textContent = label;
  badge.className = 'status-badge ' + kind;
  card.className = 'status-card ' + (
    kind === 'success' ? 'ready' : kind === 'error' ? 'error' : ''
  );
}

function activityClock(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '时间未知' : date.toLocaleTimeString('zh-CN', { hour12: false });
}

function activityProviderName(provider) {
  const names = { browser: 'Browser', core: 'PLA Core', runtime: 'PLA Runtime',
    windows: 'Windows', drawio: 'draw.io', 'skill-library': 'Skill Library' };
  return names[provider] || provider;
}

function activityConversationLabel(value) {
  return Number.isSafeInteger(value) && value > 0
    ? 'C' + String(value).padStart(2, '0') : '?';
}

function activityDescription(activity) {
  if (activity.tool === 'runtime.run_process') {
    return { title: activity.program ? '本地程序 · ' + activity.program : '本地程序执行',
      detail: 'run_process · 组件调用' };
  }
  if (activity.source === 'capability') {
    const provider = activity.provider;
    const capability = activity.capability || activity.tool;
    const action = provider && capability.startsWith(provider + '.')
      ? capability.slice(provider.length + 1) : capability;
    return { title: provider ? activityProviderName(provider) : '组件能力',
      detail: action + ' · 组件调用' };
  }
  if (activity.tool === 'run_process') {
    return { title: activity.program ? '本地程序 · ' + activity.program : '本地程序执行',
      detail: 'run_process · ' + (activity.source === 'native_mcp' ? 'MCP工具' : '内部Action') };
  }
  return { title: activity.tool,
    detail: activity.source === 'native_mcp' ? 'MCP工具' : '内部Action' };
}

function activityDetailLine(container, name, value) {
  if (value === null || value === undefined || value === '') return;
  const line = document.createElement('div');
  line.className = 'activity-detail-line';
  const label = document.createElement('span');
  label.textContent = name;
  const content = document.createElement('span');
  content.textContent = String(value);
  line.append(label, content);
  container.append(line);
}

function renderActivity(available) {
  const list = $('activity-list');
  const focused = document.activeElement;
  const focusedId = list.contains(focused) ? focused.closest('details.activity-row')?.dataset.activityId : null;
  const opened = new Set([...list.querySelectorAll('details.activity-row[open]')]
    .map(el => el.dataset.activityId));
  list.replaceChildren();
  const filter = $('activity-filter').value;
  const filtered = (filter === 'capability' ? lastComponentRows : lastActivityRows)
    .filter(a => filter === 'all'
    || (filter === 'capability' && a.source === 'capability')
    || (filter === 'process' && a.source !== 'capability'));
  const visible = activityExpanded ? filtered : filtered.slice(0, ACTIVITY_PREVIEW_COUNT);
  if (!available && !lastActivityRows.length) {
    list.textContent = '活动数据暂不可用';
  } else if (!filtered.length) {
    list.textContent = '暂无符合条件的活动';
  } else {
    for (const activity of visible) {
      const row = document.createElement('details');
      row.className = 'activity-row';
      row.dataset.activityId = activity.id;
      row.open = opened.has(String(activity.id));
      const summary = document.createElement('summary');
      summary.className = 'activity-summary';
      const meta = document.createElement('div');
      meta.className = 'activity-meta';
      const tool = document.createElement('strong');
      tool.className = 'activity-tool';
      const description = activityDescription(activity);
      tool.textContent = activityConversationLabel(activity.conversation_number)
        + ' · ' + description.title;
      const detail = document.createElement('span');
      detail.className = 'activity-subtitle';
      detail.textContent = description.detail;
      const when = document.createElement('small');
      when.className = 'text-muted';
      when.textContent = activityClock(activity.started_at);
      meta.append(tool, detail, when);
      const result = document.createElement('span');
      const state = activityState(activity);
      result.className = 'activity-outcome ' + state;
      result.textContent = ({
        success:'成功', failed:'失败', blocked:'按权限规则未执行', pending:'进行中', unknown:'状态未知'
      })[state];
      summary.append(meta, result);
      const body = document.createElement('div');
      body.className = 'activity-details';
      if (activity.outcome === 'failed') {
        const hint = activityRecovery(activity);
        activityDetailLine(body, '原因', hint.reason);
        activityDetailLine(body, '下一步', hint.next);
        const diagnostic = document.createElement('button');
        diagnostic.type = 'button';
        diagnostic.className = 'secondary sm';
        diagnostic.dataset.activityDiagnostic = 'true';
        diagnostic.textContent = '检查这次调用';
        diagnostic.onclick = () => openActivityDiagnostic(activity);
        body.append(diagnostic);
      }
      activityDetailLine(body, '来源对话', activityConversationLabel(activity.conversation_number));
      activityDetailLine(body, '工具入口', activity.tool);
      activityDetailLine(body, '组件ID', activity.provider);
      activityDetailLine(body, '能力ID', activity.capability);
      activityDetailLine(body, '可执行程序', activity.program);
      activityDetailLine(body, '开始', activity.started_at);
      activityDetailLine(body, '结束', activity.finished_at);
      activityDetailLine(body, '记录ID', activity.id);
      row.append(summary, body);
      list.append(row);
    }
  }
  if (focusedId != null) {
    const same = Array.from(list.querySelectorAll('details.activity-row'))
      .find(item => item.dataset.activityId === focusedId);
    const control = focused.dataset.activityDiagnostic === 'true'
      ? same?.querySelector('[data-activity-diagnostic]') : null;
    (control || same?.querySelector('summary') || $('activity-filter')).focus({preventScroll: true});
  }
  const more = $('activity-more');
  more.hidden = filtered.length <= ACTIVITY_PREVIEW_COUNT;
  more.textContent = activityExpanded ? '收起' : '查看更多（' + filtered.length + '条）';
  $('activity-fetched').textContent = lastActivitySuccess
    ? (available ? '最近读取：' : '数据未更新，最后成功读取：') + activityClock(lastActivitySuccess)
    : '尚未成功读取';
}

function renderConversationSummary(conversations) {
  const ready = conversations?.available === true;
  $('conversation-count').textContent = ready
    ? String(conversations.identified_count) + (conversations.truncated ? '+' : '')
    : '—';
  $('conversation-unknown').textContent = ready
    ? String(conversations.unattributed_calls ?? 0)
    : '—';
  $('conversation-period').textContent = ready ? '近60秒' : '统计不可用';

  const identities = $('conversation-identities');
  const recent = $('conversation-recent');
  identities.replaceChildren();
  recent.replaceChildren();
  recent.hidden = true;
  if (!ready) {
    identities.textContent = '编号不可用';
    return;
  }
  const rows = Array.isArray(conversations.conversations) ? conversations.conversations : [];
  const numbers = [...new Set(rows
    .map(item => item?.conversation_number)
    .filter(number => Number.isSafeInteger(number) && number > 0))];
  for (const number of numbers) {
    const chip = document.createElement('span');
    chip.className = 'conversation-chip';
    chip.textContent = activityConversationLabel(number);
    identities.append(chip);
  }
  const unlisted = Math.max(0, conversations.identified_count - numbers.length);
  if (unlisted) {
    const label = document.createElement('span');
    label.className = 'conversation-extra';
    label.textContent = '另' + unlisted + '个未列出';
    identities.append(label);
  } else if (!numbers.length) {
    identities.textContent = '未观察到近期本机调用';
  }

  const stoppedCount = Number.isSafeInteger(conversations.recently_stopped_count)
    ? Math.max(0, conversations.recently_stopped_count) : 0;
  if (stoppedCount > 0) {
    const stoppedRows = Array.isArray(conversations.recently_stopped)
      ? conversations.recently_stopped : [];
    const stoppedNumbers = [...new Set(stoppedRows
      .map(item => item?.conversation_number)
      .filter(number => Number.isSafeInteger(number) && number > 0))];
    const heading = document.createElement('span');
    heading.className = 'conversation-recent-title';
    heading.textContent = '上一分钟有调用 ' + String(stoppedCount);
    recent.append(heading);
    for (const number of stoppedNumbers) {
      const chip = document.createElement('span');
      chip.className = 'conversation-chip is-recent';
      chip.textContent = activityConversationLabel(number);
      recent.append(chip);
    }
    const omitted = Math.max(0, stoppedCount - stoppedNumbers.length);
    if (omitted) {
      const extra = document.createElement('span');
      extra.className = 'conversation-extra';
      extra.textContent = '另' + omitted + '个未列出';
      recent.append(extra);
    }
    recent.hidden = false;
  }
}

async function refreshActivity() {
  if (activityLoading || $('overview').classList.contains('hidden')) return;
  activityLoading = true;
  try {
    const response = await rpc('activity_recent');
    if (response && response.available === true && Array.isArray(response.activities)) {
      const conversations = response.conversations;
      renderConversationSummary(conversations);
      lastActivityRows = response.activities;
      lastComponentRows = Array.isArray(response.component_activities) ? response.component_activities : [];
      activityResponse = response;
      lastActivitySuccess = new Date().toISOString();
      renderActivity(true);
      renderVerification();
    } else {
      renderConversationSummary(null);
      activityResponse = null;
      renderActivity(false);
      renderVerification();
    }
  } catch (_error) {
    renderConversationSummary(null);
    activityResponse = null;
    renderActivity(false);
    renderVerification();
  } finally {
    activityLoading = false;
  }
}

// Initialize on load
if (typeof ComponentManager !== 'undefined') {
  initComponentManager();
}

// Initialize app
action(async () => {
  await refresh();
  if (!$('overview').classList.contains('hidden')) await refreshActivity();
  if (!snapshot.config.onboarding_complete && !trayRequestedOverview) {
    view('setup');
  }
});

// Auto-refresh on overview page
setInterval(() => {
  if (!busy && !launchPending && !stopPending && !updateInstalling && !$('overview').classList.contains('hidden')) {
    refreshReadOnly();
  }
}, 10000);

// Light, UI-only read. Do not run status probes or global button disabling.
setInterval(refreshActivity, 3000);
