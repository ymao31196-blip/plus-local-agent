'use strict';
// Modern Provider Card Rendering - V2
const node = (tag,text,className) => {const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(className)el.className=className;return el;};
const button = (text,fn) => {const el=node('button',text);el.onclick=()=>action(fn);return el;};
const output = (id,value) => {$(id).textContent=typeof value==='string'?value:JSON.stringify(value,null,2);};
const unwrap = value => value?.data ?? value;

let providerCatalog, importPreview, installPreview;
let watchedInstallJob=null;
let customPackagePreview=null;
let starterBundlePreview=null;
let providerEditVersion, providerEditPreview;
let skillInventory=[];
const providerLabels = {
  computer: ['操作电脑', '用键盘、鼠标和截图操作 Windows 应用。'],
  browser: ['操作网页', '在受支持的浏览器中打开和操作网页。'],
  playwright: ['操作网页', '在受支持的浏览器中打开和操作网页。'],
  office: ['处理 Office 文档', '处理文档、表格和演示文稿。'],
  'browser-playwright': ['操作网页', '使用 Edge 打开并操作网页。'],
  'office-enhancement': ['Office 文档进阶工具', '处理文档、表格和演示文稿。'],
  'wps-office': ['使用 WPS 处理文档', '通过 WPS 操作文档、表格和演示文稿。'],
  pdf: ['处理 PDF', '读取并处理 PDF 文件。'],
  markitdown: ['提取文档内容', '把常见文档转换成可读文本。'],
  'skill-library': ['技能库', '查找、启用和同步可供 AI 参考的工作方法。'],
  'windows-management': ['查看 Windows 状态', '检查本机进程、服务和系统状态。'],
  'software-migration': ['迁移应用', '检查和管理应用迁移。']
};
const providerTitle = id => providerLabels[id]?.[0] || id;
let currentPet = null;
let inlineInstallBusy = false;
let activeInlineJob = null;
const installFeedback = new Map();
const setInstallFeedback = (id, result) => installFeedback.set(id, result);

function installFailureText(id, error) {
  const detail = friendlyError(error);
  if (id === 'skill-library' && /reviewed skill library wheel.*(missing|hash mismatch)/i.test(detail)) {
    return {message:'内置技能库安装包缺失或校验未通过。请检查并修复或重新安装 PLA Desktop；没有开始安装技能库。', detail};
  }
  return {message:'没有完成这一步。请查看详情后再决定是否重试。', detail};
}

function drawInstallFeedback(host, feedback) {
  host.replaceChildren();
  if (!feedback) return;
  const message = node('p', feedback.message, 'installation-status ' + (feedback.kind || ''));
  message.tabIndex = -1;
  message.setAttribute?.('role', 'status');
  host.append(message);
  if (feedback.detail) {
    const details = node('details', undefined, 'tech-details');
    details.append(node('summary','查看日志和技术详情'),node('pre',feedback.detail));
    host.append(details);
  }
}

function inlineProviderInstall(row, trigger, host, afterChange = null) {
  if (activeInlineJob?.id===row.provider_id) {
    activeInlineJob.host=host;activeInlineJob.trigger=trigger;
    activeInlineJob.afterChange=afterChange;
    trigger.disabled=true;
  }
  trigger.onclick = async () => {
    if (inlineInstallBusy || trigger.disabled) return;
    const id = row.provider_id;
    let review;
    trigger.disabled = true;
    drawInstallFeedback(host, {message:'正在检查安装条件…'});
    try {
      review = await prepareInstallReview(id, null);
    } catch (error) {
      const result = {...installFailureText(id,error),kind:'error'};
      setInstallFeedback(id,result);drawInstallFeedback(host,result);
      trigger.disabled = false;
      trigger.focus?.({preventScroll:true});
      return;
    }
    const {plan, active, needsDisable} = review;
    const previous = active?.repository_installation?.version ||
      active?.installation_version?.installed_version || active?.installation_version?.recorded_version;
    const target = plan.version || plan.target_version || active?.installation_version?.supported_version ||
      (id === 'skill-library' ? (plan.skill_package || '').match(/chatgpt_skill_library-([^-]+)/)?.[1] : null);
    const impact = needsDisable ? '确认后先停用此组件，相关工具会暂时不可用。' : '不会为你启用组件或扩大授权。';
    const origin = installOriginLabel(plan);
    host.replaceChildren(node('p', '来源：'+origin+'。'+impact+' 安装完成后请单独启用。', 'installation-status'));
    if (previous || target) host.append(node('p', previous && target ? '版本：'+previous+' → '+target :
      previous ? '当前版本：'+previous+'；安装计划未提供目标版本号。' : '目标版本：'+target+'；无法核对当前安装版本。','text-small'));
    else if(active?.execution_files_present)host.append(node('p','此组件未提供单一版本号；可展开安装计划核对具体依赖。','text-small'));
    if (active?.execution_files_present) {
      host.append(node('p',id==='skill-library'?'会修复或替换安装环境；不会改动个人技能来源、收录结果或权限设置。':
        '会替换或修复本机组件的安装依赖。','text-small'));
    }
    const details = node('details',undefined,'tech-details');
    details.append(node('summary','查看安装计划'),node('pre',JSON.stringify(plan,null,2)));
    const confirm = node('button','确认'+(active?.execution_files_present?'更新或修复':'安装'),'primary');
    const cancel = node('button','取消');
    host.append(details, confirm, cancel);
    const restore = feedback => {
      setInstallFeedback(id,feedback);drawInstallFeedback(host,feedback);
      trigger.disabled = false;trigger.focus?.({preventScroll:true});
    };
    cancel.onclick = () => restore({message:'已取消，没有停用组件，也没有开始安装。'});
    confirm.onclick = async () => {
      if (inlineInstallBusy) return;
      inlineInstallBusy = true;
      confirm.disabled = true;cancel.disabled = true;
      drawInstallFeedback(host,{message:needsDisable?'正在停用组件并准备安装…':'正在启动安装…'});
      try {
        const result = await startReviewedInstall(review, {verifyCurrent:true});
        if (!result.started || !result.job) throw new Error('未获得安装任务回执');
        activeInlineJob = {id,job:result.job,host,trigger,afterChange,needsDisable};
        const feedback = {message:'正在安装。完成后会在这里显示结果。'};
        setInstallFeedback(id,feedback);drawInstallFeedback(host,feedback);
        host.firstElementChild?.focus({preventScroll:true});
      } catch (error) {
        let feedback = {...installFailureText(id,error), kind:'error'};
        if (review.disabled) feedback.message = '组件已停用，但未确认安装启动。请检查状态；如需继续用原组件，可在确认安装未运行后重新启用。';
        else if (review.disableAttempted) feedback.message = '未确认组件是否停用，也未继续安装。请先重新检查组件状态。';
        restore(feedback);
        try { if (afterChange) await afterChange(); } catch (_) {}
      } finally { inlineInstallBusy = false; }
    };
    confirm.focus?.({preventScroll:true});
  };
}

function installOriginLabel(plan) {
  return plan.skill_package_origin === 'bundled' ? 'PLA Desktop 内置并审核的技能库安装包' :
    plan.skill_package_origin === 'local' ? '你选定的本地安装包' :
    plan.source === 'bundled' ? 'PLA Desktop 审核的组件安装计划' : '此组件的已审核安装计划';
}

async function prepareInstallReview(provider_id,skill_package) {
  const jobs = await rpc('installation_status');
  if ((jobs.jobs || []).some(job => job.state === 'running')) throw '已有组件正在安装，完成后再重试。';
  const plan = await rpc('provider_install', {provider_id,skill_package,confirmed:false,expected_sha256:null});
  const catalog = await rpc('provider_catalog');
  const active = catalog.providers?.find(row=>row.provider_id === plan.provider_id);
  return {plan,active,needsDisable:active?.lifecycle?.enabled === true,disabled:false,disableAttempted:false};
}

async function startReviewedInstall(review, {verifyCurrent = false} = {}) {
  const {plan,needsDisable} = review;
  if (verifyCurrent) {
    const [jobs,catalog] = await Promise.all([rpc('installation_status'),rpc('provider_catalog')]);
    if ((jobs.jobs || []).some(job=>job.state==='running')) throw '已有组件正在安装。请先查看正在运行的任务。';
    const current = catalog.providers?.find(row=>row.provider_id===plan.provider_id);
    if (Boolean(current?.lifecycle?.enabled) !== needsDisable) throw '组件启停状态有变化，请重新检查安装计划。';
  }
  if (needsDisable) {
    review.disableAttempted = true;
    await rpc('provider_action',{action:'disable',provider_id:plan.provider_id,confirmed:true});
    review.disabled = true;
  }
  try {
    const result = await rpc('provider_install', {
      provider_id:plan.provider_id,
      skill_package:plan.skill_package_origin === 'bundled' ? null : plan.skill_package || null,
      confirmed:true,expected_sha256:plan.sha256
    });
    if (result?.started !== true || !result.job) throw new Error('未获得安装任务回执');
    return result;
  } catch (error) {
    if (!review.disabled) throw error;
    throw new Error('组件已停用；未确认安装已启动。请重新检查组件及安装任务。\n'+friendlyError(error));
  }
}
// Modern status badge creator
function createStatusBadge(text, type = 'neutral') {
  const badge = node('span', text, `status-badge ${type}`);
  return badge;
}

// Provider status analyzer - returns semantic status information
function analyzeProviderStatus(row) {
  const lifecycle = row.lifecycle;
  const installedFiles = row.execution_files_present === true;
  const recoveryPending = row.installation_version?.reasons?.some(reason=>/recovery_pending$/.test(reason));
  const disabled = lifecycle?.enabled === false || row.temporarily_disabled === true;
  const live = lifecycle?.state === 'ready' && !disabled && lifecycle?.enabled === true;
  const failed = !disabled && ['error', 'failed'].includes(lifecycle?.state);

  let installStatus, enableStatus, connectionStatus;
  let primaryAction = null;
  let warnings = [];
  let errors = [];

  // Analyze installation
  if (!installedFiles) {
    installStatus = { type: 'error', text: '未安装', detail: '缺少运行组件' };
    errors.push(row.provider_id === 'skill-library'
      ? 'Skill Library尚未安装，可使用随Desktop提供的审核安装包一键安装。'
      : row.directory_exists === false
        ? 'MCP 源码目录缺失，需要安装依赖。'
        : '缺少运行文件，需要先安装或检查系统前提。');
    if (row.install_supported) primaryAction = { label: row.provider_id === 'skill-library' ? '安装技能库' : '安装组件', type: 'install' };
    else errors.push('此组件没有可用的自动安装方案。请查看详情了解需要准备什么。');
  } else if (row.installation_version?.update_required === true) {
    installStatus = { type: 'warning', text: '待更新 / 修复', detail: '安装收据或文件与当前审核版本不一致' };
    warnings.push(recoveryPending
      ? '上次安装留下待恢复状态。请先检查恢复与修复计划，不要反复尝试安装。'
      : '已安装版本与当前计划不一致。可先预览更新影响，不会自动替换运行中的组件。');
    if (row.install_supported) primaryAction = { label: recoveryPending?'检查待恢复安装':'更新组件', type: 'install' };
  } else if (row.installation_version?.state === 'unverified') {
    installStatus = { type: 'warning', text: '已安装 · 待核验', detail: '缺少版本校验依据' };
    warnings.push('现有安装记录缺少完整版本证据或无法核验；可继续使用，按需执行审核后的修复。');
  } else {
    installStatus = { type: 'success', text: '已安装', detail: row.repository_installation ? `v${row.repository_installation.version}` : null };
  }

  // Analyze enable status
  if (!installedFiles) {
    enableStatus = { type: 'neutral', text: '未启用', detail: '需先安装' };
  } else if (disabled) {
    enableStatus = { type: 'neutral', text: '已停用', detail: null };
    if (!primaryAction) primaryAction = { label: row.provider_id === 'skill-library' ? '启用技能库' : '启用并连接', type: 'enable' };
  } else if (lifecycle?.enabled === true) {
    enableStatus = { type: 'success', text: '已启用', detail: null };
  } else {
    enableStatus = { type: 'warning', text: '待连接', detail: null };
    if (!primaryAction) primaryAction = { label: row.provider_id === 'skill-library' ? '启用技能库' : '启用并连接', type: 'enable' };
  }

  // Analyze connection status
  if (!installedFiles) {
    connectionStatus = { type: 'neutral', text: '缺少运行组件', detail: '需先安装' };
  } else if (disabled) {
    connectionStatus = { type: 'neutral', text: '未连接', detail: '已停用' };
    warnings.push('Provider 已停用；历史工具发现记录不代表当前可调用。请点击「启用并连接」，无需重新安装依赖。');
  } else if (live) {
    connectionStatus = { type: 'success', text: 'MCP 已连接', detail: lifecycle?.tool_count ? `${lifecycle.tool_count} 工具` : null };
    if (!primaryAction) primaryAction = { label: '停用', type: 'disable' };
  } else if (failed) {
    connectionStatus = { type: 'error', text: '连接失败', detail: null };
    errors.push(`MCP 启动失败：${lifecycle?.error_message || '连接未建立'}。可尝试重连；持续失败请停用后修复依赖。`);
    primaryAction = { label: '重试连接', type: 'reload' };
  } else {
    connectionStatus = { type: 'warning', text: '待连接', detail: null };
  }

  if (row.manifest_missing) {
    errors.push('安装记录仍在，组件清单已缺失；请检查安装完整性后处理。');
  }

  return { installStatus, enableStatus, connectionStatus, primaryAction, warnings, errors, installedFiles, disabled, live, failed };
}

// A managed Desktop companion shares the components page but does not expose
// ChatGPT MCP tools. Lifecycle is owned by Desktop Runtime, never by AI calls.
function renderPetCompanion(row) {
  const card = node('div', undefined, 'provider-card');
  card.dataset.companion = 'agent-pet';
  const header = node('div', undefined, 'provider-card-header');
  header.append(node('h3', 'PLA Agent Pet · 桌宠'));
  const badges = node('div', undefined, 'provider-statuses');
  const stateText = {
    running: '运行中', waiting_runtime: '等待 Runtime', disabled: '已停用',
    not_installed: '缺少素材', not_running: '已关闭',
  };
  badges.append(
    createStatusBadge('本地伴随组件', 'neutral'),
    createStatusBadge(stateText[row.state] || '未知状态', row.state === 'running' ? 'success' : 'neutral')
  );
  header.append(badges);
  card.append(header);
  card.append(node('p', 'Q版角色同步展示最近的MCP组件、程序与内部Action活动；不占用ChatGPT工具名额。', 'provider-description'));
  if (!row.installed) {
    card.append(node('div', '首次启用前需准备自有或获授权的32张PNG素材，详见桌宠使用说明；不会从网络自动下载。', 'provider-warning'));
  }
  if (row.error) card.append(node('div', row.error, 'provider-warning'));
  const actions = node('div', undefined, 'provider-quick-actions');
  const label = row.enabled ? '停用桌宠' : '启用桌宠';
  const toggle = button(label, async () => {
    const enabled = !row.enabled;
    if (!window.confirm(enabled
      ? '启用PLA桌宠？Runtime运行时将在桌面显示宠物；不会启动额外的ChatGPT工具。'
      : '停用PLA桌宠？将关闭由PLA管理的桌宠窗口。')) return;
    const result = await rpc('pet_action', { enabled, confirmed: true });
    output('provider-result', result);
    await loadProviders();
    notice(result.state === 'waiting_runtime' ? '桌宠已启用，启动Runtime后会自动出现。'
      : result.state === 'running' ? '桌宠已启动。'
      : '桌宠已停用。');
  });
  toggle.disabled = !row.enabled && !row.installed;
  if (!row.enabled && row.installed) toggle.classList.add('primary');
  actions.append(toggle);
  card.append(actions);
  return card;
}

// Render modern provider card
function renderProviderCard(row) {
  const status = analyzeProviderStatus(row);
  const card = node('div', undefined, 'provider-card');
  if (card.dataset) card.dataset.providerId = row.provider_id;
  const feedback = node('div', undefined, 'component-inline-feedback');
  drawInstallFeedback(feedback, installFeedback.get(row.provider_id));

  // Card Header
  const header = node('div', undefined, 'provider-card-header');
  const title = node('h3', providerTitle(row.provider_id));
  title.tabIndex = -1;

  const statuses = node('div', undefined, 'provider-statuses');
  statuses.append(
    createStatusBadge(`连接：${status.connectionStatus.text}`, status.connectionStatus.type),
    createStatusBadge(`启停：${status.enableStatus.text}`, status.enableStatus.type === 'success' ? 'success' : 'neutral')
  );

  header.append(title, statuses);
  card.append(header);

  const purpose = providerLabels[row.provider_id]?.[1] || row.description;
  if (purpose) card.append(node('p',purpose,'provider-description'));

  // Repository info
  if (row.repository_installation) {
    const repoInfo = node('div', undefined, 'provider-repo-info');
    repoInfo.append(
      node('span', '仓库安装'),
      node('code', `v${row.repository_installation.version}`)
    );
    card.append(repoInfo);
  }

  // Errors
  for (const error of status.errors) {
    card.append(node('div', error, 'provider-error'));
  }

  // Warnings
  for (const warning of status.warnings) {
    card.append(node('div', warning, 'provider-warning'));
  }

  // Quick Actions
  const quickActions = node('div', undefined, 'provider-quick-actions');

  if (status.primaryAction) {
    const type = status.primaryAction.type;
    const btn = type === 'install' ? node('button',status.primaryAction.label) :
      button(status.primaryAction.label, async () => handlePrimaryAction(row,type,status));
    if (type === 'install') inlineProviderInstall(row,btn,feedback);
    if (status.primaryAction.type === 'enable' || status.primaryAction.type === 'install') {
      btn.classList.add('primary');
    }
    quickActions.append(btn);
  }

  // A failed, still enabled provider must always offer a visible disable
  // action in addition to retry. Repeated retries alone may be ineffective.
  if (status.failed && row.lifecycle?.enabled === true) {
    quickActions.append(button('停用', async () => handlePrimaryAction(row, 'disable', status)));
    if (row.install_supported) {
      const repair=node('button','修复依赖');
      inlineProviderInstall(row,repair,feedback);
      quickActions.append(repair);
    }
  }

  // Repository actions
  if (row.repository_installation) {
    quickActions.append(
      button('检查完整性', async () => {
        await window.componentManager.handleHealthCheck({ provider_id: row.provider_id, name: row.provider_id });
      }),
      button('卸载', async () => {
        const result = await window.componentManager.uninstallProvider(row.provider_id,feedback);
        if (result) {
          await loadProviders();
          notice(`${row.provider_id} 已卸载；未登记文件按原规则保留。`);
        }
      })
    );
  }

  card.append(quickActions,feedback);

  // Advanced section
  const advanced = node('details', undefined, 'provider-advanced');
  advanced.append(node('summary', '详细信息与高级管理'));

  const advancedContent = node('div', undefined, 'provider-advanced-content');

  // Technical info
  const techInfo = node('div', undefined, 'provider-tech-info');
  techInfo.append(
    createTechInfoRow('技术名称', row.provider_id),
    createTechInfoRow('运行类型', row.runtime_kind),
    createTechInfoRow('启动偏好', row.requested_enabled ? '启用' : '停用'),
    createTechInfoRow('已发现工具', row.lifecycle?.tool_count?.toString() ?? '未检测')
  );

  if (row.url || row.python || row.command) {
    techInfo.append(createTechInfoRow('执行命令', row.url || row.python || row.command));
  }

  advancedContent.append(techInfo);

  // Advanced actions
  const advancedActions = node('div', undefined, 'provider-advanced-actions');

  if (status.installedFiles) {
    advancedActions.append(
      button('工具与参数', async () => {
        const result = await rpc('provider_details', { provider_id: row.provider_id });
        renderTools(result);
        output('provider-result', result);
        $('component-advanced').open=true;
        $('provider-tools-panel').scrollIntoView({ block: 'start' });
      }),
      button('查看 / 编辑清单', async () => {
        providerEditVersion = await rpc('provider_configuration', { provider_id: row.provider_id, content: null, confirmed: false, expected_sha256: null, expected_content_sha256: null });
        providerEditPreview = null;
        $('edit-provider-id').textContent = row.provider_id;
        $('edit-manifest-content').value = providerEditVersion.content;
        output('edit-manifest-preview', providerEditVersion.sha256);
        $('component-advanced').open=true;
        $('edit-manifest-panel').classList.remove('hidden');
        $('edit-manifest-panel').scrollIntoView({ block: 'start' });
      })
    );
  }

  if (row.install_supported) {
    const repair = node('button',status.installedFiles ? '检查 / 修复依赖' : '安装组件');
    inlineProviderInstall(row,repair,feedback);
    advancedActions.append(repair);
  } else if (!status.installedFiles) {
    advancedContent.append(node('div', '此清单暂无受控安装规格。可在下方接入自选 MCP 依赖，或检查外部软件前提。', 'provider-info'));
  }

  advancedContent.append(advancedActions);
  advanced.append(advancedContent);
  card.append(advanced);

  return card;
}

function createTechInfoRow(label, value) {
  const row = node('div', undefined, 'provider-tech-info-row');
  row.append(
    node('span', label, 'provider-tech-info-label'),
    node('span', value, 'provider-tech-info-value')
  );
  return row;
}

async function handlePrimaryAction(row, actionType, status) {
  switch (actionType) {
    case 'enable':
      if (!window.confirm(`启用 ${row.provider_id} 并连接真实 MCP？\n此组件可能访问本机资源，请确认其工具权限。`)) return;
      const enableResult = await rpc('provider_action', { action: 'enable', provider_id: row.provider_id, confirmed: true });
      output('provider-result', enableResult);
      await loadProviders();
      notice(enableResult.status === 'selection_saved' ? '启用偏好已保存；启动 Runtime 后才会连接。' : `${row.provider_id} 已发起连接；请以实际 MCP 状态为准。`);
      break;

    case 'disable':
      if (!window.confirm(`停用 ${row.provider_id}？\n工具调用将立即变为不可用；安装文件和 Skill 缓存保留。`)) return;
      const disableResult = await rpc('provider_action', { action: 'disable', provider_id: row.provider_id, confirmed: true });
      output('provider-result', disableResult);
      await loadProviders();
      notice(`${row.provider_id} 已执行停用，实际状态见组件卡片。`);
      break;

    case 'reload':
      if (!window.confirm(`重新发现 ${row.provider_id} 的 MCP 工具？\n${row.lifecycle?.error_message || '此前连接失败'}`)) return;
      const reloadResult = await rpc('provider_action', { action: 'reload', provider_id: row.provider_id, confirmed: true });
      output('provider-result', reloadResult);
      await loadProviders();
      break;
  }
}

function providerPriority(row) {
  const state=analyzeProviderStatus(row);
  if (state.failed || row.manifest_missing || row.installation_version?.update_required) return 0;
  if (state.installedFiles) return 1;
  return 2;
}
function renderProviderList({focusId=null}={}) {
  if (!providerCatalog) return;
  const list=$('provider-list');
  const q=$('local-component-query').value.trim().toLowerCase();
  const rows=providerCatalog.providers.filter(row=>[row.provider_id,...(providerLabels[row.provider_id]||[]),row.description||''].join(' ').toLowerCase().includes(q));
  list.replaceChildren();
  let focused=null;
  for (const row of rows.sort((a,b)=>providerPriority(a)-providerPriority(b))) {
    const card=renderProviderCard(row);
    if(row.provider_id===focusId) focused=card.querySelector?.('h3');
    list.append(card);
  }
  if (currentPet && (!q || '桌宠 pet'.includes(q))) list.append(renderPetCompanion(currentPet));
  if (!rows.length && !(currentPet && (!q || '桌宠 pet'.includes(q)))) {
    list.append(node('p',q?'没有符合搜索的本机组件。可清空搜索后重试。':'尚未读取到本机组件。','text-muted'));
  }
  if (focused) focused.focus?.({preventScroll:true});
}
$('local-component-query').addEventListener('input',()=>renderProviderList());

async function loadProviders({poll=true,focusId=null}={}) {
  try {
    providerCatalog = await rpc('provider_catalog');
    $('provider-path').textContent = providerCatalog.manifest_directory;
    $('provider-observation').textContent = providerCatalog.runtime_observed
      ? '已检查本机组件的实际连接。' : '本机服务未运行，只能检查已安装文件；尚未验证连接。';
    try { currentPet=await rpc('pet_status'); } catch (_) { currentPet=null; }
    renderProviderList({focusId});
    if (poll) await refreshInstallationStatus();
  } catch (error) {
    $('provider-observation').textContent='暂时无法读取本机组件。请点击「重新检查状态」。如果列表仍显示，它是上次读到的状态。';
    throw error;
  }
}

async function refreshInstallationStatus() {
  const now = activeInlineJob;
  let jobs;
  try { jobs = await rpc('installation_status'); }
  catch (error) {
    if (now) drawInstallFeedback(now.host,{message:'暂时无法读取安装进度。安装可能仍在进行，请勿重复启动。',detail:friendlyError(error),kind:'error'});
    throw error;
  }
  if (now) {
    const result = jobs.jobs.find(job=>job.job===now.job);
    if (!result || result.state==='running') {
      const feedback = result ?
        {message:'正在安装。请等待结果，不要重复启动。',detail:(result.logs||[]).join('\n')} :
        {message:'暂时未找到安装任务回执。请重新检查状态，不要重复启动。',kind:'error'};
      setInstallFeedback(now.id,feedback);drawInstallFeedback(now.host,feedback);
    } else {
      activeInlineJob=null;
      const ok=result.state==='installed' || result.state==='completed';
      const feedback = {
        message:ok?'已安装。请单独启用，安装并不代表已连接。':
          '安装失败。'+(now.needsDisable?'组件已先停用；请查看日志后判断是否可以重新启用。':'请查看日志后再决定是否重试。'),
        detail:(result.logs||[]).join('\n')||(ok?'':`退出码：${result.exit_code??'未知'}`),kind:ok?'success':'error'
      };
      setInstallFeedback(now.id,feedback);drawInstallFeedback(now.host,feedback);
      now.trigger.disabled=false;
      const wasFocused = document.activeElement===now.trigger || Boolean(now.host.contains?.(document.activeElement)) || (document.activeElement===document.body && !now.afterChange);
      if (now.afterChange) await now.afterChange();
      else await loadProviders({poll:false,focusId:wasFocused?now.id:null});
    }
  }
  output('install-jobs', jobs.jobs.length ? jobs : `当前无执行中的安装任务。已有安装记录：${(jobs.installed_receipts || []).join('、') || '无'}`);

  const running = jobs.jobs.find(job => job.state === 'running');
  const finished = watchedInstallJob && jobs.jobs.find(job => job.job === watchedInstallJob && job.state !== 'running');

  if (finished) {
    watchedInstallJob = null;
    $('install-live').textContent = finished.state === 'installed'
      ? `${finished.provider_id} 的依赖已安装；请检查文件后单独启用，验证真实 MCP 工具。`
      : `${finished.provider_id} 安装失败（退出码 ${finished.exit_code}）；查看下方日志，可修复后重试。`;
    $('install-live').className = finished.state === 'installed' ? 'installation-status success' : 'installation-status error';
    await loadProviders();
    return;
  }

  if (running) {
    $('install-live').textContent = `${running.provider_id} 正在安装（PID ${running.pid}）…请查看任务日志，安装过程中勿重复启动。`;
    $('install-live').className = 'installation-status';
  }
}

function renderTools(result) {
  const list = $('provider-tools');
  list.replaceChildren();

  if (!result.capabilities || !result.capabilities.length) {
    list.append(node('p', '未发现工具', 'text-muted'));
    return;
  }

  for (const tool of result.capabilities) {
    const detail = node('details');
    const summary = node('summary');

    const badge = createStatusBadge(tool.available ? '可用' : '不可用', tool.available ? 'success' : 'neutral');
    const riskBadge = node('span', tool.risk_level, 'status-badge neutral');

    summary.append(
      node('strong', tool.id),
      document.createTextNode(' '),
      badge,
      document.createTextNode(' '),
      riskBadge
    );

    detail.append(
      summary,
      node('p', tool.description),
      node('pre', JSON.stringify(tool, null, 2))
    );
    list.append(detail);
  }
}

async function previewInstall({ detail = true } = {}) {
  installPreview = null;
  try {
    const provider_id = $('install-provider').value.trim();
    const skill_package = $('skill-package').value.trim() || null;

    if (!provider_id) throw '请选择要安装的组件。';
    if (provider_id !== 'skill-library' && skill_package) throw '非 Skill Library 组件请清空本地包路径。';

    $('install-live').textContent = `正在核对 ${provider_id} 的版本、来源与安装条件…`;
    $('install-live').className = 'installation-status';

    installPreview = await rpc('provider_install', { provider_id, skill_package, confirmed: false, expected_sha256: null });
    output('install-preview', installPreview);

    if (detail) {
      $('install-live').textContent = `${provider_id} 依赖已验证。点击「安装 / 修复」将展示一次安装确认，无须再打开技术计划。`;
      $('install-live').className = 'installation-status success';
    }
    return installPreview;
  } catch (error) {
    $('install-live').textContent = '安装条件不满足：' + friendlyError(error);
    $('install-live').className = 'installation-status error';
    throw error;
  }
}

// Bundle management
function bundleItems(plan) {
  return (plan.plans?.map(row=>row.provider_id) || plan.providers || []).map(providerTitle);
}
$('preview-bundle').onclick = () => action(async () => {
  starterBundlePreview = null;
  starterBundlePreview = await rpc('provider_bundle', { confirmed: false, expected_sha256: null });
  output('bundle-preview', starterBundlePreview);
  const names=bundleItems(starterBundlePreview);
  $('bundle-status').textContent='已检查 '+names.length+' 个组件（尚未安装）：'+names.join('、')+'。';
  $('bundle-status').className = 'installation-status';
});

$('start-bundle').onclick = () => action(async () => {
  const running = await rpc('installation_status');
  if ((running.jobs || []).some(job => job.state === 'running')) throw '已有组件正在安装，请等待完成。';

  starterBundlePreview = await rpc('provider_bundle', { confirmed: false, expected_sha256: null });
  output('bundle-preview', starterBundlePreview);

  const names=bundleItems(starterBundlePreview);

  if (!window.confirm(`确认准备 ${names.length} 个常用组件？\n${names.join('、')}\n\n可能联网下载较多文件；安装后仍需单独启用。可在详情查看已审核安装计划。`)) return;

  const result = await rpc('provider_bundle', { confirmed: true, expected_sha256: starterBundlePreview.sha256 });
  starterBundlePreview = null;
  watchedInstallJob = result.job || null;

  $('bundle-status').textContent = result.started ? '已启动常用组件准备任务；请查看下面的安装任务状态。' : '没有启动，请查看安装日志。';
  $('bundle-status').className = result.started ? 'installation-status success' : 'installation-status error';
  output('bundle-preview', result);
  await refreshInstallationStatus();
});

$('reload-providers').onclick = () => action(loadProviders);
$('rescan-providers').onclick = () => action(async () => {
  if (!window.confirm('应用已编辑的组件配置？可能重新连接受影响的组件，不会关闭本机主服务。')) return;
  output('provider-result', await rpc('provider_action', { action: 'rescan', provider_id: null, confirmed: true }));
  await loadProviders();
});

// Invalidate approval whenever the draft changes, including during an awaited preview.
for(const [field,button,outputId,clear] of [
  ['manifest-content','apply-import','manifest-preview',()=>{importPreview=null;}],
  ['edit-manifest-content','save-manifest-edit','edit-manifest-preview',()=>{providerEditPreview=null;}]
]) {
  $(button).disabled=true;
  $(field).addEventListener('input',()=>{clear();$(button).disabled=true;$(outputId).textContent='清单已更改，请重新预览。';});
}
// Manifest import
$('preview-import').onclick = () => action(async () => {
  const content=$('manifest-content').value;
  importPreview=null; $('apply-import').disabled=true;
  const preview=await rpc('provider_import', { content, confirmed: false, expected_sha256: null });
  if(content!==$('manifest-content').value)return;
  importPreview=preview; $('apply-import').disabled=false;
  output('manifest-preview', importPreview);
});

$('apply-import').onclick = () => action(async () => {
  if (!importPreview) throw '请先预览当前清单。';
  if (!window.confirm(`保存 ${importPreview.provider_id} 的这份已审阅清单？\nSHA-256 ${importPreview.sha256}\n保存后仍需单独启用。`)) return;
  output('manifest-preview', await rpc('provider_import', { content: $('manifest-content').value, confirmed: true, expected_sha256: importPreview.sha256 }));
  importPreview = null;
  await loadProviders();
});

// Manifest editing
$('preview-manifest-edit').onclick = () => action(async () => {
  if (!providerEditVersion) throw '请先选择要编辑的组件。';
  const content=$('edit-manifest-content').value, version=providerEditVersion;
  providerEditPreview=null; $('save-manifest-edit').disabled=true;
  const preview = await rpc('provider_configuration', {
    provider_id: version.provider_id,
    content,
    confirmed: false,
    expected_sha256: providerEditVersion.sha256,
    expected_content_sha256: null
  });
  if(content!==$('edit-manifest-content').value || version!==providerEditVersion)return;
  providerEditPreview=preview; $('save-manifest-edit').disabled=false;
  output('edit-manifest-preview', providerEditPreview);
});

$('save-manifest-edit').onclick = () => action(async () => {
  if (!providerEditPreview) throw '请先预览当前修改。';
  if (!window.confirm(`保存 ${providerEditVersion.provider_id} 的已审阅配置？\n${providerEditPreview.content_sha256}\n保存后需单独重载或重扫。`)) return;
  output('edit-manifest-preview', await rpc('provider_configuration', {
    provider_id: providerEditVersion.provider_id,
    content: $('edit-manifest-content').value,
    confirmed: true,
    expected_sha256: providerEditVersion.sha256,
    expected_content_sha256: providerEditPreview.content_sha256
  }));
  providerEditVersion = null;
  providerEditPreview = null;
  await loadProviders();
});

// Custom package management
function customPackageArgs() {
  return {
    provider_id: $('custom-package-id').value.trim(),
    package_kind: $('custom-package-kind').value,
    packages: $('custom-package-pins').value.split(/\r?\n/).map(s => s.trim()).filter(Boolean),
    confirmed: false,
    expected_sha256: null
  };
}

$('custom-package-preview').onclick = () => action(async () => {
  const args = customPackageArgs();
  customPackagePreview = null;
  customPackagePreview = await rpc('provider_package', args);
  output('custom-package-result', customPackagePreview);
});

$('custom-package-save').onclick = () => action(async () => {
  const args = customPackageArgs();
  if (!customPackagePreview || args.provider_id !== customPackagePreview.provider_id ||
      args.package_kind !== customPackagePreview.package_kind ||
      JSON.stringify(args.packages) !== JSON.stringify(customPackagePreview.packages))
    throw '依赖清单已改变，请重新审核。';
  if (!window.confirm(`登记 ${args.provider_id} 的 ${args.package_kind} 依赖？\n${args.packages.join('\n')}\n\n第三方依赖包含可执行代码，安装后仍需单独启用 MCP。`)) return;
  const result = await rpc('provider_package', { ...args, confirmed: true, expected_sha256: customPackagePreview.sha256 });
  customPackagePreview = null;
  output('custom-package-result', result);
  $('install-provider').value = result.provider_id;
  $('skill-package').value = '';
  await loadProviders();
  $('install-panel').scrollIntoView({ block: 'start' });
  $('install-live').textContent = '自定义依赖已登记。点击「安装 / 修复」，系统会自动复核依赖并让你确认一次。';
  $('install-live').className = 'installation-status success';
});

$('preview-install').onclick = () => action(previewInstall);

function installReviewText(plan, needsDisable = false) {
  const disconnect = needsDisable ? '将先停用组件，相关工具会暂时不可用。\n' : '';
  return `确认安装或修复 ${providerTitle(plan.provider_id)}？\n\n来源：${installOriginLabel(plan)}\n${disconnect}可能联网下载依赖；安装后需单独启用。\n完整安装计划和校验信息可在详情查看。`;
}

async function installSelectedComponent() {
  let acceptedJob=null;
  try {
    const jobs = await rpc('installation_status');
    if ((jobs.jobs || []).some(job => job.state === 'running')) throw '已有组件正在安装，完成后再重试。';

    const plan = await previewInstall({ detail: false });
    const catalog = await rpc('provider_catalog');
    const active = catalog.providers?.find(row => row.provider_id === plan.provider_id);
    const needsDisable = active?.lifecycle?.enabled === true;

    if (!window.confirm(installReviewText(plan, needsDisable))) {
      $('install-live').textContent = '已取消安装，组件及配置保持不变。';
      $('install-live').className = 'installation-status';
      return;
    }

    if (needsDisable) {
      $('install-live').textContent = `正在停用 ${providerTitle(plan.provider_id)}，准备修复依赖…`;
      $('install-live').className = 'installation-status';
    }
    const result = await startReviewedInstall({plan,needsDisable,disabled:false});

    output('install-preview', result);
    installPreview = null;
    watchedInstallJob = result.job || null;
    acceptedJob=result.started || watchedInstallJob;

    $('install-live').textContent = result.started
      ? `${result.provider_id} 安装任务已启动；安装成功后可单独启用并检查 MCP 连接。`
      : '没有启动安装，请检查安装状态。';
    $('install-live').className = result.started ? 'installation-status success' : 'installation-status error';
    await refreshInstallationStatus();
  } catch (error) {
    $('install-live').textContent = acceptedJob
      ? '已收到安装作业回执，但暂时无法读取进度。请刷新安装状态；不要重复提交。'
      : '未能确认安装已启动：' + friendlyError(error);
    $('install-live').className = 'installation-status error';
    throw error;
  }
}

$('start-install').onclick = () => action(installSelectedComponent);
$('installation-refresh').onclick = () => action(refreshInstallationStatus);

// Auto-refresh installation status
setInterval(() => {
  if ((activeInlineJob || (!$('component-management').classList.contains('hidden') &&
      !$('providers').classList.contains('hidden'))) && !busy) {
    action(refreshInstallationStatus);
  }
}, 2000);

// Skill Library user interface lives in skill-library-page.js; MCP capabilities remain unchanged.
