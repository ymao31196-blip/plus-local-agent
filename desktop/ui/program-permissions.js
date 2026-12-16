'use strict';
// User-owned executable grants. This script can only call the private Desktop
// management bridge; it is not exposed to MCP or external Providers.
let executablePermissionState = null;
let hostShellAuthorizationState = null;

function paintExecutablePermissions() {
  const host = $('program-permissions-list');
  host.replaceChildren();
  const programs = executablePermissionState?.programs || [];
  if (!programs.length) {
    const empty = document.createElement('p');
    empty.className = 'text-muted';
    empty.textContent = '尚未添加自定义exe授权，当前使用PLA预置程序策略。';
    host.append(empty);
    return;
  }
  programs.forEach(item => {
    const card = document.createElement('div');
    card.className = 'card mb-md';
    const body = document.createElement('div');
    body.className = 'card-body';
    const path = document.createElement('p');
    path.className = 'text-small';
    path.textContent = item.path;
    const status = document.createElement('span');
    status.className = 'status-badge ' + (item.enabled ? 'success' : 'neutral');
    status.textContent = item.enabled ? '已授权' : '已停用';
    body.append(path, status);
    const controls = document.createElement('div');
    controls.className = 'card-actions';
    const toggle = document.createElement('button');
    toggle.textContent = item.enabled ? '停用' : '重新授权';
    const remove = document.createElement('button');
    remove.className = 'secondary';
    remove.textContent = '撤销';
    toggle.onclick = () => changeExecutablePermission(item.enabled ? 'disable' : 'grant', item.path);
    remove.onclick = () => changeExecutablePermission('revoke', item.path);
    controls.append(toggle, remove);
    card.append(body, controls);
    host.append(card);
  });
}

async function loadExecutablePermissions() {
  executablePermissionState = await rpc('program_permissions', { operation: 'list' });
  paintExecutablePermissions();
}

function changeExecutablePermission(operation, path) {
  return action(async () => {
    if (!executablePermissionState) await loadExecutablePermissions();
    const verbs = { grant: '允许执行', disable: '停用', revoke: '撤销' };
    const risk = operation === 'grant'
      ? '\n此程序可使用当前Windows账户的权限，包括访问PLA工作区以外的文件。'
      : '\n已启动的进程不会被此操作自动终止。';
    if (!window.confirm('确认' + verbs[operation] + '以下程序？\n' + path + risk)) return;
    executablePermissionState = await rpc('program_permissions', {
      operation, path, expected_sha256: executablePermissionState.config_sha256
    });
    paintExecutablePermissions();
    notice('程序权限已更新；新请求立即使用最新策略。');
  });
}

$('program-permissions-refresh').onclick = () => action(loadExecutablePermissions);
$('program-permissions-add').onclick = () => {
  const path = $('program-permissions-path').value.trim();
  if (!path) { notice('请填写已安装exe的完整路径。', true); return; }
  changeExecutablePermission('grant', path);
};
document.querySelector('nav [data-view="about"]').addEventListener('click', () => {
  loadExecutablePermissions().catch(e => notice(friendlyError(e), true));
});

async function loadReviewedShellRequests() {
  const state = await rpc('reviewed_shell', { operation: 'list' });
  const host = $('reviewed-shell-list');
  host.replaceChildren();
  for (const item of state.errors || []) {
    const warning = document.createElement('p');
    warning.className = 'text-small text-danger';
    warning.textContent = `${item.record}: ${item.message}`;
    host.append(warning);
  }
  if (!state.pending.length) {
    const empty = document.createElement('p');
    empty.textContent = '当前没有待审核命令。';
    host.append(empty);
    return;
  }
  for (const item of state.pending) {
    const proposal = item.proposal;
    const card = document.createElement('div');
    card.className = 'card mb-md';
    const body = document.createElement('div');
    body.className = 'card-body';
    const details = document.createElement('p');
    details.textContent = `${proposal.shell} | ${proposal.resolved_cwd} | ${proposal.timeout} 秒`;
    const command = document.createElement('pre');
    command.style.whiteSpace = 'pre-wrap';
    command.style.overflowWrap = 'anywhere';
    command.textContent = proposal.cmd;
    const digest = document.createElement('p');
    digest.className = 'text-small';
    digest.textContent = `SHA-256: ${item.proposal_sha256}`;
    body.append(details, command, digest);
    const controls = document.createElement('div');
    controls.className = 'card-actions';
    const accept = document.createElement('button');
    accept.textContent = '仅批准本次命令';
    const grant = document.createElement('button');
    grant.className = 'secondary';
    grant.textContent = '授权未来相同命令';
    grant.onclick = () => action(async () => {
      if (!window.confirm('确认长期授权以后完全相同的命令（Shell、命令全文、工作目录、超时均一致）？本次请求仍需单次批准。命令引用的文件、脚本、环境和外部资源可能变化；仅授权你理解且信任的操作，可随时撤销后续授权。')) return;
      const rules = await rpc('reviewed_shell', { operation: 'rules' });
      await rpc('reviewed_shell', { operation: 'grant_exact', request_id: item.request_id,
        expected_sha256: item.proposal_sha256, config_sha256: rules.config_sha256 });
      await loadReviewedShellRules();
      notice('未来完全匹配的请求会自动执行；本次待审请求仍需单次批准。');
    });
    const reject = document.createElement('button');
    reject.textContent = '拒绝';
    reject.className = 'secondary';
    const decide = approve => action(async () => {
      if (approve && !window.confirm('确认执行上方完整命令？此操作不是沙箱，可能读取或修改当前账户可访问的资源。只批准你已审核并理解的命令。')) return;
      await rpc('reviewed_shell', {
        operation: 'decide', request_id: item.request_id,
        expected_sha256: item.proposal_sha256, approve
      });
      await loadReviewedShellRequests();
      notice(approve ? '已提交本次命令的执行决定。' : '已拒绝本次命令。');
    });
    accept.onclick = () => decide(true);
    reject.onclick = () => decide(false);
    controls.append(accept, grant, reject);
    card.append(body, controls);
    host.append(card);
  }
}

async function loadReviewedShellRules() {
  const state = await rpc('reviewed_shell', { operation: 'rules' });
  const host = $('reviewed-shell-rules');
  host.replaceChildren();
  if (!state.rules.length) {
    host.textContent = '尚未授权任何自动执行规则。';
    return;
  }
  for (const rule of state.rules) {
    const card = document.createElement('div');
    card.className = 'card mb-md';
    const body = document.createElement('div');
    body.className = 'card-body';
    const details = document.createElement('p');
    details.textContent = `${rule.proposal.shell} | ${rule.proposal.resolved_cwd} | ${rule.proposal.timeout} 秒`;
    const command = document.createElement('pre');
    command.style.whiteSpace = 'pre-wrap';
    command.style.overflowWrap = 'anywhere';
    command.textContent = rule.proposal.cmd;
    const controls = document.createElement('div');
    controls.className = 'card-actions';
    const revoke = document.createElement('button');
    revoke.className = 'secondary';
    revoke.textContent = '撤销后续授权';
    revoke.onclick = () => action(async () => {
      if (!window.confirm('撤销这条精确命令的后续自动执行？已启动的进程不会被自动终止。')) return;
      await rpc('reviewed_shell', { operation: 'revoke_exact', rule_id: rule.rule_id,
        config_sha256: state.config_sha256 });
      await loadReviewedShellRules();
      notice('授权已撤销；未来请求需要重新审核。');
    });
    body.append(details, command);
    controls.append(revoke);
    card.append(body, controls);
    host.append(card);
  }
}

async function loadSandboxPolicy() {
  const state = await rpc('reviewed_shell', { operation: 'sandbox_policy' });
  const toggle = $('sandbox-policy-toggle');
  $('sandbox-policy-status').textContent = state.enabled ? '已授权隔离执行' : '未授权（默认关闭）';
  toggle.disabled = false;
  toggle.textContent = state.enabled ? '停用沙箱执行' : '启用沙箱执行';
  toggle.onclick = () => action(async () => {
    const prompt = state.enabled ? '停用未来沙箱任务？已启动任务须单独取消。' : '允许在一次性AppContainer中执行完整脚本？仅复制显式授权的输入文件，不自动发布结果，不授予网络能力。仍可能消耗本机资源。';
    if (!window.confirm(prompt)) return;
    await rpc('reviewed_shell', { operation: 'sandbox_set_enabled', enabled: !state.enabled, expected_sha256: state.config_sha256 });
    await loadSandboxPolicy();
    notice('沙箱授权已更新。');
  });
}

async function loadHostShellAuthorization() {
  const status = $('host-shell-authorization-status');
  try {
    hostShellAuthorizationState = await rpc('host_shell_authorization', { operation: 'get' });
    const state = hostShellAuthorizationState;
    const labels = { reviewed: 'Reviewed（逐次本地审核）', trusted: 'Trusted（限时本地信任）', unrestricted: 'Unrestricted（持续自动授权）' };
    const expiry = state.mode === 'trusted'
      ? (state.expired ? ' · 信任已过期，新请求需逐次审核' : ` · 剩余${Math.ceil((state.remaining_seconds || 0) / 60)}分钟`)
      : '';
    const scope = state.mode === 'trusted' ? ` · 工作区：${(state.allowed_roots || []).join('、')}` : '';
    status.textContent = `当前模式：${labels[state.mode] || '未知'}${expiry}${scope}`;
    status.className = state.mode === 'unrestricted' ? 'text-small text-danger' : 'text-small';
    $('host-shell-mode-reviewed').disabled = state.mode === 'reviewed';
    $('host-shell-mode-trusted').disabled = state.mode === 'trusted' && !state.expired;
    $('host-shell-mode-unrestricted').disabled = state.mode === 'unrestricted';
  } catch (error) {
    hostShellAuthorizationState = null;
    status.textContent = `授权策略不可读取，Shell自动执行已阻断：${friendlyError(error)}`;
    status.className = 'text-small text-danger';
    $('host-shell-mode-reviewed').disabled = false;
    $('host-shell-mode-trusted').disabled = true;
    $('host-shell-mode-unrestricted').disabled = true;
  }
}

async function setHostShellAuthorization(mode) {
  return action(async () => {
    if (!hostShellAuthorizationState) await loadHostShellAuthorization();
    if (!hostShellAuthorizationState) {
      if (mode !== 'reviewed') throw new Error('本机Shell授权策略不可读取；自动授权模式已禁用。');
      if (!window.confirm('授权策略文件不可读取或已损坏。是否将本地策略修复为默认Reviewed模式？这会撤销Trusted/Unrestricted自动授权；已经启动的会话不会自动终止。')) return;
      const repairResult = await rpc('host_shell_authorization', { operation: 'repair_reviewed' });
      await loadHostShellAuthorization();
      const revoked = repairResult?.revoked_active_work || {};
      notice(`授权策略已安全恢复为Reviewed；已请求终止${revoked.interactive_termination_requested || 0}个交互会话并取消${revoked.one_shot_cancelled || 0}个一次性命令。${revoked.complete === false ? `撤销未完全确认：${(revoked.errors || []).join('；')}` : ''}`, revoked.complete === false);
      return;
    }
    const expected_sha256 = hostShellAuthorizationState.config_sha256;
    let args;
    if (mode === 'reviewed') {
      if (!window.confirm('切换到Reviewed？此后新的一次性命令和交互会话都需要逐次本地审核（已单独授予的精确命令规则除外）。PLA将请求取消当前由Trusted/Unrestricted自动授权的一次性命令，并终止相应交互会话。已经创建的系统持久化任务或外部副作用无法自动撤销。')) return;
      args = { operation: 'set', mode, expected_sha256 };
    } else if (mode === 'trusted') {
      const duration_seconds = Number($('host-shell-trusted-duration').value);
      const duration = { 900: '15分钟', 3600: '1小时', 28800: '8小时' }[duration_seconds];
      if (!duration) throw new Error('请选择有效的Trusted有效期。');
      if (!window.confirm(`启用Trusted ${duration}？在有效期内，ChatGPT可在当前已配置工作区和全部支持的Shell中自动执行任意命令，不再逐次询问。工作区范围只限制初始工作目录，不是文件系统沙箱。命令拥有当前Windows用户权限，可访问该账户有权访问的其他文件、凭据和网络，也可能修改PLA本地配置或创建持久化任务。切换模式时会请求终止旧策略启动的活动Shell；信任到期本身不会终止已经启动的会话。`)) return;
      args = { operation: 'set', mode, duration_seconds, expected_sha256 };
    } else if (mode === 'unrestricted') {
      if (!window.confirm('高风险：启用Unrestricted？ChatGPT之后可直接启动PowerShell、CMD、Git Bash及已注册的WSL，并执行任意命令，不再逐次审批，直到你手动切回其他模式。命令拥有当前Windows账户的实际权限，可访问该账户有权访问的文件、凭据和网络，也可能修改PLA本地配置或创建持久化任务；工作目录不是沙箱，也不会静默提权。切换模式时会请求终止旧策略启动的活动Shell，但已经创建的系统持久化任务或外部副作用无法自动撤销。')) return;
      args = { operation: 'set', mode, confirm_unrestricted: true, expected_sha256 };
    } else {
      throw new Error('未知Shell授权模式。');
    }
    const changeResult = await rpc('host_shell_authorization', args);
    await loadHostShellAuthorization();
    await loadHostShellSessions();
    const revoked = changeResult?.revoked_active_work || {};
    notice(`Shell授权模式已切换为${mode}；已请求终止${revoked.interactive_termination_requested || 0}个交互会话并取消${revoked.one_shot_cancelled || 0}个一次性命令。${revoked.complete === false ? `撤销未完全确认：${(revoked.errors || []).join('；')}` : ''}`, revoked.complete === false);
  });
}

async function loadHostShellSessions() {
  const state = await rpc('host_shell_session', { operation: 'list' });
  const pendingHost = $('host-shell-session-pending');
  const activeHost = $('host-shell-session-active');
  const recentHost = $('host-shell-session-recent');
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
    pendingHost.textContent = '当前没有待批准的Host Shell会话请求。';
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
      body.append(details, warning, digest);
      const controls = document.createElement('div');
      controls.className = 'card-actions';
      const approve = document.createElement('button');
      approve.textContent = '批准并启动会话';
      const reject = document.createElement('button');
      reject.className = 'secondary';
      reject.textContent = '拒绝';
      const decide = allow => action(async () => {
        if (allow && !window.confirm(`确认启动${proposal.display_name || proposal.shell}${proposal.distribution ? ` (${proposal.distribution})` : ''}会话？ChatGPT将在最长15分钟内拥有当前非提权Windows账户权限下的交互式命令执行能力，可访问该账户有权访问的文件、凭据和网络。该会话不是沙箱，也不会请求管理员权限。`)) return;
        await rpc('host_shell_session', {
          operation: 'decide', request_id: item.request_id,
          expected_sha256: item.proposal_sha256, approve: allow
        });
        await loadHostShellSessions();
        notice(allow ? '已批准Host Shell会话，Runtime正在启动。' : '已拒绝Host Shell会话请求。');
      });
      approve.onclick = () => decide(true);
      reject.onclick = () => decide(false);
      controls.append(approve, reject);
      card.append(body, controls);
      pendingHost.append(card);
    }
  }

  if (!state.active?.length && !state.errors?.length) {
    activeHost.textContent = '当前没有Host Shell会话。';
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
      expiry.textContent = item.expires_at ? `自动到期：${item.expires_at}`
        : item.status === 'approved' ? 'Runtime启动后最长运行15分钟'
        : item.status === 'termination_requested' ? '正在等待Runtime确认终止'
        : item.status === 'uncertain' ? '执行或进程清理状态不确定；请检查后强制终止'
        : '到期状态待Runtime确认';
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
        terminate.disabled = item.status === 'termination_requested';
        terminate.onclick = () => action(async () => {
          if (!window.confirm('取消或终止这个Host Shell会话及其受管理的进程组？对于WSL，会尝试终止会话Linux进程组；脱离进程组的后台守护进程可能需要单独检查。')) return;
          await rpc('host_shell_session', { operation: 'terminate', request_id: item.request_id });
          await loadHostShellSessions();
          notice('已请求Runtime终止Host Shell会话。');
        });
        controls.append(terminate);
      }
      card.append(body, controls);
      activeHost.append(card);
    }
  }

  if (recentHost) {
    if (!state.recent?.length) {
      recentHost.textContent = '暂无已结束的Host Shell会话记录。';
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
        cleanup.textContent = `进程清理：${item.cleanup_verified === true ? '已验证' : item.cleanup_verified === false ? '未验证' : '未记录'} · 审计：${item.audit_events_truncated ? '不完整' : '完整'} · 事件：${item.audit_events?.length || 0}`;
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
}

if ($('reviewed-shell-refresh')) {
  $('reviewed-shell-refresh').onclick = () => action(async () => {
    await loadReviewedShellRequests();
    await loadReviewedShellRules();
  });
  document.querySelector('nav [data-view="about"]').addEventListener('click', () => {
    loadReviewedShellRequests().catch(e => notice(friendlyError(e), true));
    loadReviewedShellRules().catch(e => notice(friendlyError(e), true));
    if ($('sandbox-policy-toggle')) loadSandboxPolicy().catch(e => notice(friendlyError(e), true));
    if ($('host-shell-authorization-status')) loadHostShellAuthorization().catch(e => notice(friendlyError(e), true));
    if ($('host-shell-session-refresh')) loadHostShellSessions().catch(e => notice(friendlyError(e), true));
  });
}

if ($('host-shell-session-refresh')) {
  $('host-shell-session-refresh').onclick = () => action(async () => {
    await loadHostShellAuthorization();
    await loadHostShellSessions();
  });
}

if ($('host-shell-mode-reviewed')) {
  $('host-shell-mode-reviewed').onclick = () => setHostShellAuthorization('reviewed');
  $('host-shell-mode-trusted').onclick = () => setHostShellAuthorization('trusted');
  $('host-shell-mode-unrestricted').onclick = () => setHostShellAuthorization('unrestricted');
}
