'use strict';
// These are Desktop management controls. A summary can navigate to the inbox;
// only each original card can submit an explicit decision.
let executablePermissionState = null;
let hostShellAuthorizationState = null;
let hostPolicyExpiryTimer = null;
const pendingApprovals = { command: null, session: null };
const reviewVersions = { command: 0, session: 0 };
const reviewKinds = {
  command: { rpc: 'reviewed_shell', feedback: 'reviewed-shell-feedback', heading: 'settings-pending-heading' },
  session: { rpc: 'host_shell_session', feedback: 'host-shell-session-feedback', heading: 'settings-session-heading' }
};

function focusSettingsTarget(id) {
  const target = $(id);
  target?.focus();
  target?.scrollIntoView({ block: 'start' });
}

document.querySelectorAll('[data-settings-target]').forEach(button =>
  button.addEventListener('click', () => focusSettingsTarget(button.dataset.settingsTarget))
);

function permissionError(error) {
  const message = String(error);
  if (/expired|no longer pending|no longer active/i.test(message)) return '这条请求已过期或已处理。请刷新列表后重新确认。';
  if (/sha-?256|changed|conflict/i.test(message)) return '授权或请求内容已变化。请刷新、重新核对后再操作。';
  return friendlyError(error);
}

function readError(id, body, error) {
  settingsRowFeedback(id, body + '。' + permissionError(error), true);
}

function programActionActive(active) {
  setSettingsControlDisabled($('program-permissions-add'), !active);
}

function paintExecutablePermissions() {
  const host = $('program-permissions-list');
  host.replaceChildren();
  const programs = executablePermissionState?.programs;
  if (!Array.isArray(programs)) {
    host.textContent = '暂时无法确认已授权的程序。';
    return;
  }
  if (!programs.length) {
    host.textContent = '没有额外允许的程序。PLA 仍使用内置的程序策略。';
    return;
  }
  programs.forEach(item => {
    const row = document.createElement('div');
    row.className = 'permission-entry';
    const body = document.createElement('div');
    const path = document.createElement('p');
    path.className = 'text-small permission-path';
    path.textContent = item.path;
    const status = document.createElement('span');
    status.className = 'status-badge ' + (item.enabled ? 'success' : 'neutral');
    status.textContent = item.enabled ? '以后可以启动' : '已阻止以后启动';
    body.append(path, status);
    const controls = document.createElement('div');
    controls.className = 'settings-actions';
    const toggle = document.createElement('button');
    toggle.textContent = item.enabled ? '阻止以后启动' : '再次允许启动';
    const remove = document.createElement('button');
    remove.className = 'secondary';
    remove.textContent = '移除此条授权';
    toggle.onclick = () => changeExecutablePermission(item.enabled ? 'disable' : 'grant', item.path);
    remove.onclick = () => changeExecutablePermission('revoke', item.path);
    controls.append(toggle, remove);
    row.append(body, controls);
    host.append(row);
  });
}

async function loadExecutablePermissions() {
  try {
    const state = await rpc('program_permissions', { operation: 'list' });
    if (!Array.isArray(state?.programs)) throw new Error('缺少程序授权清单');
    executablePermissionState = state;
    settingsRowFeedback('program-permissions-feedback', '');
    programActionActive(true);
  } catch (error) {
    executablePermissionState = null;
    readError('program-permissions-feedback', '暂时无法读取授权；请点击刷新授权', error);
    programActionActive(false);
  }
  paintExecutablePermissions();
}

function changeExecutablePermission(operation, path) {
  return action(async () => {
    if (!executablePermissionState) {
      await loadExecutablePermissions();
      if (!executablePermissionState) return;
    }
    const verbs = { grant: '允许启动', disable: '阻止以后启动', revoke: '移除授权' };
    const risk = operation === 'grant'
      ? '\n此程序以当前 Windows 账户权限运行，可能访问 PLA 工作区以外的文件。'
      : '\n只更改以后是否允许启动，不会结束已运行的进程。';
    if (!window.confirm('确认' + verbs[operation] + '？\n' + path + risk)) return;
    try {
      await rpc('program_permissions', {
        operation, path, expected_sha256: executablePermissionState.config_sha256
      });
    } catch (error) {
      await loadExecutablePermissions();
      readError('program-permissions-feedback', '授权未更改', error);
      $('program-permissions-refresh').focus();
      return;
    }
    await loadExecutablePermissions();
    settingsRowFeedback('program-permissions-feedback',
      executablePermissionState ? (operation === 'grant'
        ? '已允许以后启动此程序。' : '已更新对后续启动的限制，已有进程不受此操作影响。')
        : '更改已提交，但目前不能核对。请刷新授权。', !executablePermissionState);
    $('program-permissions-refresh').focus();
  });
}

$('program-permissions-refresh').onclick = () => action(loadExecutablePermissions);
$('program-permissions-add').onclick = () => {
  const path = $('program-permissions-path').value.trim();
  if (!workspacePathIsAbsolute(path) || !/\.exe$/i.test(path)) {
    settingsRowFeedback('program-permissions-feedback', '请填写已安装 .exe 的完整路径。', true);
    $('program-permissions-path').focus();
    return;
  }
  changeExecutablePermission('grant', path);
};

function requestDeadline(item, state) {
  const created = item?.created_at;
  const ttl = state?.review_ttl_seconds;
  if (!Number.isFinite(created) || created <= 0 || !Number.isFinite(ttl) || ttl <= 0) return null;
  return (created + ttl) * 1000;
}

function deadlineLabel(deadline) {
  return new Date(deadline).toLocaleString('zh-CN', { hour12: false });
}

function allowRequest(item, state, now = Date.now()) {
  const deadline = requestDeadline(item, state);
  return Boolean(deadline && now < deadline && typeof item.request_id === 'string'
    && typeof item.proposal_sha256 === 'string'
    && !(state.errors || []).length);
}

function updatePendingApprovalBanner() {
  const commands = pendingApprovals.command;
  const sessions = pendingApprovals.session;
  const commandCount = commands?.pending?.filter(item => allowRequest(item, commands)).length || 0;
  const sessionCount = sessions?.pending?.filter(item => allowRequest(item, sessions)).length || 0;
  const total = commandCount + sessionCount;
  const outer = $('settings-approval-banner');
  const message = $('settings-approval-message');
  const link = $('settings-approval-link');
  const focusWasInBanner = outer.contains(document.activeElement);
  outer.hidden = !total;
  if (!total && focusWasInBanner) $('settings-access').focus({ preventScroll: true });
  const copy = total ? '有 ' + total + ' 个请求等你确认' : '';
  if (message.textContent !== copy) message.textContent = copy;
  link.dataset.settingsTarget = commandCount ? 'settings-pending-heading' : 'settings-session-heading';
}

function makeReviewExpiry(item, state) {
  const expiry = document.createElement('p');
  expiry.className = 'text-small settings-review-expiry';
  expiry.tabIndex = -1;
  const deadline = requestDeadline(item, state);
  if (deadline) {
    expiry.dataset.reviewExpiresAt = String(deadline);
  }
  expiry.textContent = !deadline ? '无法确认有效期，请刷新后再决定。'
    : allowRequest(item, state) ? '可确认至：' + deadlineLabel(deadline)
    : deadline <= Date.now() ? '此请求已过期，不能批准。' : '状态未通过核对，不能批准。';
  return expiry;
}

function setPendingControls(card, buttons, item, state, kind = 'command') {
  card.dataset.reviewCard = kind;
  const allowed = allowRequest(item, state);
  for (const button of buttons) {
    button.dataset.reviewDecision = 'true';
    setSettingsControlDisabled(button, !allowed);
  }
}

function enforceReviewDeadlines() {
  const now = Date.now();
  document.querySelectorAll('[data-review-card]').forEach(card => {
    const expiry = card.querySelector('[data-review-expires-at]');
    if (!expiry || Number(expiry.dataset.reviewExpiresAt) > now) return;
    if (expiry.textContent === '此请求已过期，不能批准。') return;
    expiry.textContent = '此请求已过期，不能批准。';
    const buttons = [...card.querySelectorAll('[data-review-decision]')];
    const hadFocus = buttons.includes(document.activeElement);
    buttons.forEach(button => setSettingsControlDisabled(button, true));
    if (hadFocus) expiry.focus({ preventScroll: true });
  });
  updatePendingApprovalBanner();
}

async function currentPendingRequest(kind, item) {
  const descriptor = reviewKinds[kind];
  try {
    const state = await rpc(descriptor.rpc, { operation: 'list' });
    if (!Array.isArray(state?.pending)) throw new Error('缺少待确认请求清单');
    const same = state.pending.find(candidate =>
      candidate.request_id === item.request_id && candidate.proposal_sha256 === item.proposal_sha256);
    if (same && allowRequest(same, state)) return true;
    await (kind === 'command' ? loadReviewedShellRequests() : loadHostShellSessions());
    settingsRowFeedback(descriptor.feedback, '无法确认原请求仍有效。可能已过期、变更或处理；没有提交决定。', true);
  } catch (error) {
    pendingApprovals[kind] = null;
    updatePendingApprovalBanner();
    const host = $(kind === 'command' ? 'reviewed-shell-list' : 'host-shell-session-pending');
    host.querySelectorAll('[data-review-decision]').forEach(button => setSettingsControlDisabled(button, true));
    readError(descriptor.feedback, '暂时无法核对请求，不会提交决定；请刷新列表', error);
  }
  focusSettingsTarget(descriptor.heading);
  return false;
}

async function loadReviewedShellRequests() {
  const host = $('reviewed-shell-list');
  const version = ++reviewVersions.command;
  let state;
  try {
    state = await rpc('reviewed_shell', { operation: 'list' });
    if (!Array.isArray(state?.pending)) throw new Error('缺少待确认请求清单');
  } catch (error) {
    if (version !== reviewVersions.command) return false;
    pendingApprovals.command = null;
    updatePendingApprovalBanner();
    host.textContent = '暂时无法读取请求，未能确认是否有待审核命令。';
    readError('reviewed-shell-feedback', '请刷新命令与规则', error);
    return false;
  }
  if (version !== reviewVersions.command) return false;
  if (pendingApprovals.command && JSON.stringify(pendingApprovals.command) === JSON.stringify(state)) {
    enforceReviewDeadlines();
    return !(state.errors || []).length;
  }
  pendingApprovals.command = state;
  updatePendingApprovalBanner();
  const hadFocus = host.contains(document.activeElement);
  host.replaceChildren();
  for (const item of state.errors || []) {
    const warning = document.createElement('p');
    warning.className = 'text-small text-danger';
    warning.textContent = item.record + '：' + item.message;
    host.append(warning);
  }
  if (!state.pending.length) {
    const empty = document.createElement('p');
    empty.textContent = (state.errors || []).length
      ? '部分记录无法读取，不能确认是否有待审核命令。'
      : '没有待确认的命令请求。';
    host.append(empty);
  }
  for (const item of state.pending) {
    const proposal = item.proposal;
    const card = document.createElement('div');
    card.className = 'card mb-md';
    const body = document.createElement('div');
    body.className = 'card-body';
    const details = document.createElement('p');
    details.textContent = '解释器：' + proposal.shell + ' · 目录：' + proposal.resolved_cwd + ' · 最长 ' + proposal.timeout + ' 秒';
    const command = document.createElement('pre');
    command.className = 'settings-command';
    command.textContent = proposal.cmd;
    const digest = document.createElement('code');
    digest.textContent = '请求校验值：' + item.proposal_sha256;
    const technical = document.createElement('details');
    technical.className = 'settings-disclosure';
    const summary = document.createElement('summary');
    summary.textContent = '技术校验信息';
    technical.append(summary, digest);
    body.append(details, command, makeReviewExpiry(item, state), technical);
    const controls = document.createElement('div');
    controls.className = 'card-actions';
    const accept = document.createElement('button');
    accept.className = 'primary';
    accept.textContent = '仅允许本次';
    const reject = document.createElement('button');
    reject.textContent = '拒绝本次';
    reject.className = 'secondary';
    const grant = document.createElement('button');
    grant.className = 'secondary';
    grant.textContent = '为完全相同的后续请求保存规则';
    const grantGroup = document.createElement('details');
    grantGroup.className = 'settings-disclosure';
    const grantSummary = document.createElement('summary');
    grantSummary.textContent = '后续授权（不处理本次）';
    grantGroup.append(grantSummary, grant);
    grant.onclick = () => action(async () => {
      if (!window.confirm('允许以后完全相同的命令（解释器、全文、目录、时限都一致）自动执行？这不会批准眼前这一次；命令引用的文件和环境仍可能变化。')) return;
      if (!await currentPendingRequest('command', item)) return;
      try {
        const rules = await rpc('reviewed_shell', { operation: 'rules' });
        await rpc('reviewed_shell', { operation: 'grant_exact', request_id: item.request_id,
          expected_sha256: item.proposal_sha256, config_sha256: rules.config_sha256 });
        const readback = await loadReviewedShellRules();
        settingsRowFeedback('reviewed-shell-feedback', readback
          ? '以后完全匹配的请求已保存为规则。本次请求仍待确认。'
          : '后续规则已保存，但规则列表暂未读回。本次请求仍待确认。', !readback);
      } catch (error) {
        readError('reviewed-shell-feedback', '无法确认后续规则是否保存；请刷新，不要重复提交', error);
      }
    });
    const decide = approve => action(async () => {
      if (approve && !window.confirm('是否仅允许本次命令？请核对卡片中的完整命令、目录和时限。它不是沙箱，可能改动你的文件。')) return;
      if (!await currentPendingRequest('command', item)) return;
      try {
        await rpc('reviewed_shell', { operation: 'decide', request_id: item.request_id,
          expected_sha256: item.proposal_sha256, approve });
        await loadReviewedShellRequests();
        settingsRowFeedback('reviewed-shell-feedback', approve ? '已记录同意，仅适用于本次。尚不代表命令已执行。' : '已拒绝本次命令。');
      } catch (error) {
        await loadReviewedShellRequests();
        readError('reviewed-shell-feedback', '无法确认决定已提交；没有自动重试', error);
      }
      focusSettingsTarget('settings-pending-heading');
    });
    accept.onclick = () => decide(true);
    reject.onclick = () => decide(false);
    controls.append(accept, reject);
    card.append(body, controls, grantGroup);
    setPendingControls(card, [accept, reject, grant], item, state);
    host.append(card);
  }
  if (hadFocus) $('settings-pending-heading').focus({ preventScroll: true });
  return !(state.errors || []).length;
}

async function loadReviewedShellRules() {
  const host = $('reviewed-shell-rules');
  const hadFocus = host.contains(document.activeElement);
  let state;
  try {
    state = await rpc('reviewed_shell', { operation: 'rules' });
    if (!Array.isArray(state?.rules)) throw new Error('缺少授权规则清单');
  } catch (error) {
    host.textContent = '暂时无法读取自动执行规则。请刷新命令与规则。';
    readError('reviewed-shell-feedback', '没有确认到当前规则', error);
    return false;
  }
  host.replaceChildren();
  if (!state.rules.length) host.textContent = '没有保存后续自动执行的规则。';
  for (const rule of state.rules) {
    const card = document.createElement('div');
    card.className = 'permission-entry';
    const body = document.createElement('div');
    const details = document.createElement('p');
    details.textContent = rule.proposal.shell + ' · ' + rule.proposal.resolved_cwd + ' · ' + rule.proposal.timeout + ' 秒';
    const command = document.createElement('pre');
    command.className = 'settings-command';
    command.textContent = rule.proposal.cmd;
    const revoke = document.createElement('button');
    revoke.className = 'secondary';
    revoke.textContent = '撤销后续自动执行';
    revoke.onclick = () => action(async () => {
      if (!window.confirm('以后完全相同的命令将需要重新审核。撤销不会结束已经启动的进程。是否继续？')) return;
      try {
        await rpc('reviewed_shell', { operation: 'revoke_exact', rule_id: rule.rule_id, config_sha256: state.config_sha256 });
        await loadReviewedShellRules();
        settingsRowFeedback('reviewed-shell-feedback', '已撤销后续授权，已有进程不受此操作影响。');
      } catch (error) {
        await loadReviewedShellRules();
        readError('reviewed-shell-feedback', '无法确认撤销结果；没有自动重试', error);
      }
      focusSettingsTarget('settings-pending-heading');
    });
    body.append(details, command);
    card.append(body, revoke);
    host.append(card);
  }
  if (hadFocus) $('settings-pending-heading').focus({ preventScroll: true });
  return true;
}

async function loadSandboxPolicy() {
  const toggle = $('sandbox-policy-toggle');
  let state;
  try {
    state = await rpc('reviewed_shell', { operation: 'sandbox_policy' });
    if (typeof state?.enabled !== 'boolean') throw new Error('缺少隔离执行的开关状态');
  } catch (error) {
    setSettingsControlDisabled(toggle, true);
    toggle.textContent = '状态未确认';
    readError('sandbox-policy-status', '暂时无法读取隔离状态；请刷新高级权限', error);
    return;
  }
  settingsRowFeedback('sandbox-policy-status', state.enabled ? '已开启：仅限这类隔离脚本。' : '已关闭。');
  setSettingsControlDisabled(toggle, false);
  toggle.textContent = state.enabled ? '禁止新的隔离脚本' : '允许隔离运行脚本';
  toggle.onclick = () => action(async () => {
    const prompt = state.enabled
      ? '关闭后不会启动新的隔离脚本；已经开始的脚本须单独取消。是否关闭？'
      : '允许选定脚本在临时副本中执行？默认不联网、不写回原文件。其他程序和命令不会因此进入沙箱。';
    if (!window.confirm(prompt)) return;
    try {
      await rpc('reviewed_shell', { operation: 'sandbox_set_enabled', enabled: !state.enabled, expected_sha256: state.config_sha256 });
    } catch (error) {
      await loadSandboxPolicy();
      readError('sandbox-policy-status', '无法确认隔离授权更改；没有自动重试', error);
      return;
    }
    await loadSandboxPolicy();
  });
}

async function loadHostShellAuthorization() {
  clearTimeout(hostPolicyExpiryTimer);
  const status = $('host-shell-authorization-status');
  try {
    const state = await rpc('host_shell_authorization', { operation: 'get' });
    const labels = { reviewed: '每次确认（默认）', trusted: '限时自动授权', unrestricted: '持续自动授权' };
    if (!Object.hasOwn(labels, state?.mode)) throw new Error('无法解释当前授权模式');
    hostShellAuthorizationState = state;
    const deadline = Number.isFinite(state.expires_at) ? state.expires_at * 1000 : null;
    const effective = state.effective_mode ?? (state.expired ? 'reviewed' : state.mode);
    const uncertain = state.mode === 'trusted' && effective === 'trusted' && (deadline === null || deadline <= Date.now());
    const expiry = state.mode !== 'trusted' ? ''
      : effective === 'reviewed' ? '。之前的限时授权已到期；新请求恢复每次确认。已启动会话不会仅因到期结束。'
      : uncertain ? '。到期状态暂未确认，请刷新后再修改。'
      : ' · 到期：' + deadlineLabel(deadline) + '。到期不会结束已启动会话。';
    const scope = state.mode === 'trusted' && effective === 'trusted' && !uncertain
      ? ' 初始目录：' + (state.allowed_roots || []).join('、') + '（不是文件访问边界）。' : '';
    status.textContent = '当前：' + (uncertain ? '暂未确认' : labels[effective] || '暂未确认') + expiry + scope;
    status.classList.toggle('text-danger', state.mode === 'unrestricted' || uncertain);
    setSettingsControlDisabled($('host-shell-mode-reviewed'), state.mode === 'reviewed');
    setSettingsControlDisabled($('host-shell-mode-trusted'), uncertain || (state.mode === 'trusted' && effective === 'trusted'));
    setSettingsControlDisabled($('host-shell-mode-unrestricted'), uncertain || state.mode === 'unrestricted');
    if (deadline !== null && effective === 'trusted' && !uncertain) {
      hostPolicyExpiryTimer = setTimeout(() => {
        status.textContent = '限时授权已到达显示的截止时间，正在核对实际生效模式…';
        setSettingsControlDisabled($('host-shell-mode-trusted'), true);
        setSettingsControlDisabled($('host-shell-mode-unrestricted'), true);
        void loadHostShellAuthorization();
      }, Math.max(100, deadline - Date.now() + 100));
    }
    return true;
  } catch (error) {
    hostShellAuthorizationState = null;
    status.textContent = '暂时无法读取本机授权策略；界面不会开启自动授权。可刷新复查，或明确恢复「每次确认」。';
    status.classList.add('text-danger');
    readError('host-shell-policy-feedback', '授权策略未确认', error);
    setSettingsControlDisabled($('host-shell-mode-reviewed'), false);
    setSettingsControlDisabled($('host-shell-mode-trusted'), true);
    setSettingsControlDisabled($('host-shell-mode-unrestricted'), true);
    return false;
  }
}

function renderPolicyRevocation(result, modeReadback) {
  const report = result?.revoked_active_work;
  const requested = report?.interactive_termination_requested;
  const oneShot = report?.one_shot_cancelled;
  const text = [
    modeReadback ? '已读回当前生效的授权模式。' : '更改已提交，当前模式暂未读回。',
    Number.isInteger(requested) && requested > 0
      ? '已请求停止 ' + requested + ' 个交互会话；是否停止请看活动会话或结束记录。' : '',
    Number.isInteger(oneShot) && oneShot > 0 ? '已向 ' + oneShot + ' 个一次性执行发出取消请求。' : '',
    report?.complete === false || !report ? '部分清理状态无法确认。请在下方核对，不要重复执行。' : '',
    '已经产生的修改不会被撤销。'
  ].filter(Boolean).join(' ');
  settingsRowFeedback('host-shell-policy-feedback', text, !modeReadback || report?.complete === false || !report);
}

async function setHostShellAuthorization(mode) {
  return action(async () => {
    if (!hostShellAuthorizationState) await loadHostShellAuthorization();
    if (!hostShellAuthorizationState) {
      if (mode !== 'reviewed') throw new Error('本机Shell授权策略不可读取；自动授权模式已禁用。');
      if (!window.confirm('恢复「每次确认」？这会关闭自动授权，并请求停止受影响的自动授权会话。停止结果需要另外确认；已经产生的修改不会被撤销。')) return;
      try {
        const repairResult = await rpc('host_shell_authorization', { operation: 'repair_reviewed' });
        const modeReadback = await loadHostShellAuthorization();
        await loadHostShellSessions();
        renderPolicyRevocation(repairResult, modeReadback);
      } catch (error) {
        await loadHostShellAuthorization();
        readError('host-shell-policy-feedback', '无法确认策略已恢复；没有自动重试', error);
      }
      focusSettingsTarget('settings-session-heading');
      return;
    }
    if (mode !== 'reviewed' && !await loadHostShellAuthorization()) return;
    if (mode !== 'reviewed' && $(mode === 'trusted' ? 'host-shell-mode-trusted' : 'host-shell-mode-unrestricted').dataset.domainDisabled === 'true') return;
    const expected_sha256 = hostShellAuthorizationState.config_sha256;
    let args;
    if (mode === 'reviewed') {
      if (!window.confirm('恢复「每次确认」？以后命令和会话逐次审核，已单独保存的精确规则除外。PLA 会请求取消受影响的自动授权命令并停止相应会话；停止结果需要另外确认，已经产生的修改不会被撤销。')) return;
      args = { operation: 'set', mode, expected_sha256 };
    } else if (mode === 'trusted') {
      const duration_seconds = Number($('host-shell-trusted-duration').value);
      const duration = { 900: '15分钟', 3600: '1小时', 28800: '8小时' }[duration_seconds];
      if (!duration) throw new Error('请选择有效的Trusted有效期。');
      if (!window.confirm(`启用限时自动授权 ${duration}？在有效期内，ChatGPT可在当前已配置工作区和全部支持的Shell中自动执行任意命令，不再逐次询问。工作区范围只限制初始工作目录，不是文件系统沙箱。命令拥有当前Windows用户权限，可访问该账户有权访问的其他文件、凭据和网络，也可能修改PLA本地配置或创建持久化任务。切换模式时会请求终止旧策略启动的活动Shell；信任到期本身不会终止已经启动的会话。`)) return;
      args = { operation: 'set', mode, duration_seconds, expected_sha256 };
    } else if (mode === 'unrestricted') {
      if (!window.confirm('高风险：启用持续自动授权？ChatGPT之后可直接启动PowerShell、CMD、Git Bash及已注册的WSL，并执行任意命令，不再逐次审批，直到你手动切回其他模式。命令拥有当前Windows账户的实际权限，可访问该账户有权访问的文件、凭据和网络，也可能修改PLA本地配置或创建持久化任务；工作目录不是沙箱，也不会静默提权。切换模式时会请求终止旧策略启动的活动Shell，但已经创建的系统持久化任务或外部副作用无法自动撤销。')) return;
      args = { operation: 'set', mode, confirm_unrestricted: true, expected_sha256 };
    } else {
      throw new Error('未知Shell授权模式。');
    }
    try {
      const changeResult = await rpc('host_shell_authorization', args);
      const modeReadback = await loadHostShellAuthorization();
      await loadHostShellSessions();
      renderPolicyRevocation(changeResult, modeReadback);
    } catch (error) {
      await loadHostShellAuthorization();
      readError('host-shell-policy-feedback', '无法确认新授权策略；没有自动重试', error);
    }
    focusSettingsTarget('settings-session-heading');
  });
}

async function loadHostShellSessions() {
  const version = ++reviewVersions.session;
  const pendingHost = $('host-shell-session-pending');
  const activeHost = $('host-shell-session-active');
  const recentHost = $('host-shell-session-recent');
  let state;
  try {
    state = await rpc('host_shell_session', { operation: 'list' });
    if (!Array.isArray(state?.pending) || !Array.isArray(state?.active) || !Array.isArray(state?.recent)) {
      throw new Error('会话清单不完整');
    }
  } catch (error) {
    if (version !== reviewVersions.session) return false;
    pendingApprovals.session = null;
    updatePendingApprovalBanner();
    pendingHost.textContent = '暂时无法读取待确认的会话。';
    activeHost.textContent = '不能确认是否有会话在运行。';
    recentHost.textContent = '暂时无法读取结束记录。';
    readError('host-shell-session-feedback', '请刷新会话状态', error);
    return false;
  }
  if (version !== reviewVersions.session) return false;
  if (pendingApprovals.session && JSON.stringify(pendingApprovals.session) === JSON.stringify(state)) {
    enforceReviewDeadlines();
    return !(state.errors || []).length;
  }
  pendingApprovals.session = state;
  updatePendingApprovalBanner();
  const hadFocus = [pendingHost, activeHost, recentHost].some(el => el.contains(document.activeElement));
  pendingHost.replaceChildren();
  activeHost.replaceChildren();
  recentHost?.replaceChildren();

  for (const item of state.errors || []) {
    const warning = document.createElement('p');
    warning.className = 'text-small text-danger';
    warning.textContent = `${item.record}: ${item.message}`;
    activeHost.append(warning);
  }

  if (!state.pending?.length) {
    pendingHost.textContent = (state.errors || []).length
      ? '部分记录无法读取，不能确认是否有待审核会话。' : '没有待确认的交互会话请求。';
  } else {
    for (const item of state.pending) {
      const proposal = item.proposal;
      const card = document.createElement('div');
      card.className = 'card mb-md';
      const body = document.createElement('div');
      body.className = 'card-body';
      const details = document.createElement('p');
      details.textContent = `${proposal.display_name || proposal.shell}${proposal.distribution ? ` (${proposal.distribution})` : ''} · ${proposal.interpreter_path || '解释器路径待解析'} · ${proposal.resolved_cwd} · 授权策略${item.authorization_mode_at_request || 'reviewed'} · 最长${proposal.max_lifetime_seconds}秒 · ConPTY`;
      const warning = document.createElement('p');
      warning.className = 'text-small';
      warning.textContent = '批准后ChatGPT可在会话有效期内通过所选Shell执行任意命令。工作目录不是沙箱边界；会话使用当前非提权Windows账户权限，可访问该账户有权访问的文件、凭据和网络。WSL会话还可访问所选Linux发行版及其已挂载资源。';
      const digest = document.createElement('p');
      digest.className = 'text-small';
      digest.textContent = `请求SHA-256：${item.proposal_sha256}`;
      body.append(details, warning, makeReviewExpiry(item, state), digest);
      const controls = document.createElement('div');
      controls.className = 'card-actions';
      const approve = document.createElement('button');
      approve.textContent = '仅允许此会话';
      approve.className = 'primary';
      const reject = document.createElement('button');
      reject.className = 'secondary';
      reject.textContent = '拒绝';
      const decide = allow => action(async () => {
        if (allow && !window.confirm(`确认启动${proposal.display_name || proposal.shell}${proposal.distribution ? ` (${proposal.distribution})` : ''}会话？ChatGPT将在最长15分钟内拥有当前非提权Windows账户权限下的交互式命令执行能力，可访问该账户有权访问的文件、凭据和网络。该会话不是沙箱，也不会请求管理员权限。`)) return;
        if (!await currentPendingRequest('session', item)) return;
        try {
          await rpc('host_shell_session', {
            operation: 'decide', request_id: item.request_id,
            expected_sha256: item.proposal_sha256, approve: allow
          });
          await loadHostShellSessions();
          settingsRowFeedback('host-shell-session-feedback', allow ? '已记录同意；会话是否启动请看活动会话。' : '已拒绝该会话请求。');
        } catch (error) {
          await loadHostShellSessions();
          readError('host-shell-session-feedback', '无法确认决定已提交；没有自动重试', error);
        }
        focusSettingsTarget('settings-session-heading');
      });
      approve.onclick = () => decide(true);
      reject.onclick = () => decide(false);
      controls.append(approve, reject);
      card.append(body, controls);
      setPendingControls(card, [approve, reject], item, state, 'session');
      pendingHost.append(card);
    }
  }

  if (!state.active?.length && !state.errors?.length) {
    activeHost.textContent = '没有活动会话。';
  } else {
    for (const item of state.active) {
      const card = document.createElement('div');
      card.className = 'card mb-md';
      const body = document.createElement('div');
      body.className = 'card-body';
      const details = document.createElement('p');
      details.textContent = `${item.display_name || item.shell || item.command_name}${item.distribution ? ` (${item.distribution})` : ''} · ${item.interpreter_path || ''} · ${item.root}:${item.cwd} · ${item.authorization_mode || 'reviewed'} / ${item.approval_source || 'local_review'} · ${item.status}${Number.isInteger(item.returncode) ? ` · exit ${item.returncode}` : ''} · 审计${item.audit_complete === false ? '不完整' : '正常'}`;
      const expiry = document.createElement('p');
      expiry.className = 'text-small';
      expiry.textContent = item.status === 'termination_requested' ? '已请求停止，尚未确认进程已结束。'
        : item.status === 'uncertain' ? '无法确认执行或清理结果；不要重复执行。'
        : Number.isFinite(item.expires_at) ? '预计到期：' + deadlineLabel(item.expires_at * 1000)
        : item.status === 'approved' ? '已允许，等待本机服务启动；尚未运行。'
        : '未能确认到期时间。';
      const cleanup = document.createElement('p');
      cleanup.className = 'text-small';
      cleanup.textContent = item.status === 'uncertain' ? '不要重新执行相同请求。必要时检查本机进程与WSL发行版。'
        : item.shell === 'wsl' ? 'WSL通过独立Linux进程组执行清理；脱离该进程组的守护进程可能需要单独检查。'
        : 'Windows进程树由Job Object管理。';
      body.append(details, expiry, cleanup);
      const controls = document.createElement('div');
      controls.className = 'card-actions';
      if (['approved', 'starting', 'running', 'termination_requested', 'uncertain'].includes(item.status)) {
        const terminate = document.createElement('button');
        terminate.className = item.status === 'termination_requested' ? 'secondary' : 'danger';
        terminate.textContent = item.status === 'termination_requested' ? '正在请求终止…' : item.status === 'uncertain' ? '强制终止 / 重试清理' : '取消/终止会话';
        setSettingsControlDisabled(terminate, item.status === 'termination_requested');
        terminate.onclick = () => action(async () => {
          if (!window.confirm('取消或终止这个Host Shell会话及其受管理的进程组？对于WSL，会尝试终止会话Linux进程组；脱离进程组的后台守护进程可能需要单独检查。')) return;
          try {
            await rpc('host_shell_session', { operation: 'terminate', request_id: item.request_id });
            await loadHostShellSessions();
            settingsRowFeedback('host-shell-session-feedback', '已发出停止请求；是否停止以实际会话记录为准。');
          } catch (error) {
            await loadHostShellSessions();
            readError('host-shell-session-feedback', '无法确认停止请求已送达；没有自动重试', error);
          }
          focusSettingsTarget('settings-session-heading');
        });
        controls.append(terminate);
      }
      card.append(body, controls);
      activeHost.append(card);
    }
  }

  if (recentHost) {
    if (!state.recent?.length) {
      recentHost.textContent = (state.errors || []).length
        ? '部分结束记录无法读取。' : '没有已结束的会话记录。';
    } else {
      for (const item of state.recent) {
        const card = document.createElement('div');
        card.className = 'card mb-md';
        const body = document.createElement('div');
        body.className = 'card-body';
        const details = document.createElement('p');
        details.textContent = `${item.display_name || item.shell || 'Host Shell'}${item.distribution ? ` (${item.distribution})` : ''} · ${item.interpreter_path || ''} · ${item.root}:${item.cwd} · ${item.authorization_mode || 'reviewed'} / ${item.approval_source || 'local_review'} · ${item.status}${Number.isInteger(item.returncode) ? ` · exit ${item.returncode}` : ''}`;
        const cleanup = document.createElement('p');
        cleanup.className = 'text-small';
        cleanup.textContent = `进程清理：${item.cleanup_verified === true ? '已确认停止' : item.cleanup_verified === false ? '无法确认已停止' : '没有清理回执'} · 审计：${item.audit_events_truncated ? '不完整' : '完整'} · 事件：${item.audit_events?.length || 0}`;
        body.append(details, cleanup);
        if (item.message) {
          const message = document.createElement('p');
          message.className = 'text-small';
          message.textContent = item.message;
          body.append(message);
        }
        const audit = document.createElement('details');
        const summary = document.createElement('summary');
        summary.textContent = '查看生命周期审计';
        const pre = document.createElement('pre');
        pre.className = 'text-small';
        pre.textContent = JSON.stringify(item.audit_events || [], null, 2);
        audit.append(summary, pre);
        body.append(audit);
        card.append(body);
        recentHost.append(card);
      }
    }
  }
  if (hadFocus) $('settings-session-heading').focus({ preventScroll: true });
  return !(state.errors || []).length;
}

async function refreshSettingsPermissions() {
  return Promise.allSettled([
    loadExecutablePermissions(), loadReviewedShellRequests(), loadReviewedShellRules(),
    loadHostShellAuthorization(), loadHostShellSessions(), loadSandboxPolicy()
  ]);
}

$('reviewed-shell-refresh').onclick = () => action(async () => {
  settingsRowFeedback('reviewed-shell-feedback', '正在读取命令和规则…');
  const [requests, rules] = await Promise.all([loadReviewedShellRequests(), loadReviewedShellRules()]);
  if (requests && rules) settingsRowFeedback('reviewed-shell-feedback', '已刷新，未提交任何执行决定。');
});

$('host-shell-session-refresh').onclick = () => action(async () => {
  settingsRowFeedback('host-shell-session-feedback', '正在读取会话…');
  const [mode, sessions] = await Promise.all([loadHostShellAuthorization(), loadHostShellSessions()]);
  if (mode && sessions) settingsRowFeedback('host-shell-session-feedback', '已刷新会话状态。');
});

$('sandbox-policy-refresh').onclick = () => action(loadSandboxPolicy);
$('host-shell-mode-reviewed').onclick = () => setHostShellAuthorization('reviewed');
$('host-shell-mode-trusted').onclick = () => setHostShellAuthorization('trusted');
$('host-shell-mode-unrestricted').onclick = () => setHostShellAuthorization('unrestricted');

document.querySelector('nav [data-view="about"]').addEventListener('click', () => {
  void refreshSettingsPermissions();
});
// Full lists are only re-read by the user or on entering Settings; this timer
// conservatively removes expired controls without touching the approval backend.
setInterval(() => {
  if (!$('about').classList.contains('hidden')) enforceReviewDeadlines();
}, 1000);
