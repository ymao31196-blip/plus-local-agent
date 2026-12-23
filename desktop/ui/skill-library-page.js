'use strict';
// One user-facing Skill Library page. Agent-only authoring and publication
// capabilities stay registered in the MCP provider, not this GUI.
let skillSources = [], skillPermissionSnapshot = null, skillSummaries = new Map();
let skillLastReadError = null, skillReadRef = null;
function resetSkillReader() {
  skillReadRef=null;$('skill-list-reader').classList.add('hidden');$('skill-list-reading').textContent='';
  $('skill-list-content').textContent='';
}
const skillPanelStatus = ()=>$('skill-entry-action');
const skillDisplayState = skill => skill.effective_enabled?'可用':skill.source_enabled?'技能已停用':'来源已停用';

let skillSearchTimer=null, skillSearchSerial=0;
function searchSkillPurpose() {
  const serial=++skillSearchSerial;
  const query=$('skill-list-query').value.trim();
  clearTimeout(skillSearchTimer);
  renderSkillList();
  if(!query || skillLastReadError)return;
  skillSearchTimer=setTimeout(async()=>{
    try {
      const reply=await skillRpc('find',{query,limit:20,include_best_content:false});
      if(serial!==skillSearchSerial || skillLastReadError || query!==$('skill-list-query').value.trim())return;
      for(const item of reply?.matches||[]) if(typeof item.ref==='string'&&typeof item.description==='string')
        skillSummaries.set(item.ref,item.description);
      renderSkillList();
    } catch (_) { /* Local name/source search remains useful when purpose lookup fails. */ }
  },250);
}
function showActiveSkillInstallation() {
  if (activeInlineJob?.id !== 'skill-library') return false;
  const panel = skillPanelStatus();
  const control = node('button', '正在安装技能库');
  const feedback = node('div', undefined, 'component-inline-feedback');
  control.disabled = true;
  drawInstallFeedback(feedback, installFeedback.get('skill-library') ||
    {message:'正在安装技能库，请等待结果。'});
  panel.replaceChildren(control, feedback);
  // Poll the existing receipt, including when the install began on another page.
  activeInlineJob.host = feedback;
  activeInlineJob.trigger = control;
  activeInlineJob.afterChange = loadSkillList;
  return true;
}
function renderSkillSetup(catalog) {
  const panel=skillPanelStatus();
  panel.replaceChildren();
  const row=catalog?.providers?.find(item=>item.provider_id==='skill-library');
  if (!row) {
    panel.append(node('p','暂时无法确认技能库组件的状态。请重新检查；如有错误，查看组件或诊断详情。'));
    return;
  }
  if (!row.execution_files_present) {
    panel.append(node('p','技能库尚未安装。它是可选组件，普通安装使用 PLA Desktop 内置并审核的安装包，不用填写地址。'));
    if (!row.install_supported) {
      panel.append(node('p','当前安装没有可用的自动安装方案，请检查或修复 PLA Desktop。','provider-error'));
      return;
    }
    const install=node('button','安装技能库（使用内置安装包）','primary');
    const state=node('div',undefined,'component-inline-feedback');
    drawInstallFeedback(state,installFeedback.get(row.provider_id));
    inlineProviderInstall(row,install,state,loadSkillList);
    panel.append(install,state);
    return;
  }
  const saved=installFeedback.get(row.provider_id);
  if (saved) {
    const state=node('div',undefined,'component-inline-feedback');
    drawInstallFeedback(state,saved);panel.append(state);
  }
  const s=analyzeProviderStatus(row);
  if (!catalog.runtime_observed) {
    panel.append(node('p','已安装技能库，本机服务没有运行。请到运行概览启动服务，再检查技能库是否启用。'),
      button('打开运行概览',()=>view('overview')));
    return;
  }
  if (!s.live && s.failed) {
    panel.append(node('p','技能库已安装，但暂时连接不上。可重试连接，不必重新填地址或安装。'),
      button('重试连接', async()=>{await handlePrimaryAction(row,'reload',s);await loadSkillList();}));
  } else if (!s.live) {
    panel.append(node('p','技能库已安装，尚未连接。启用后仍可自行决定是否添加自己的技能。'),
      button('启用技能库', async()=>{await handlePrimaryAction(row,'enable',s);await loadSkillList();}));
  } else {
    panel.append(node('p','技能库组件已经连接，但当前无法读取技能列表。请重新检查，不需要重新安装。'));
  }
}
const skillSyncStatuses = new Map();
const skillDraftKey = 'pla.desktop.skill-library.quick-source.v1';
const skillRpc = (action, args={}) => rpc('skill_action',{action,arguments:args,confirmed:false}).then(unwrap);
const skillKind = kind => ({local:'本地目录',github:'GitHub',git:'Git仓库'})[kind] || kind;
const skillPathKey = value => String(value).trim().replace(/\//g,'\\').replace(/\\+$/,'').toLowerCase();
function sourceLocationKey(kind, location) {
  return kind==='local' ? skillPathKey(location) : String(location).trim().replace(/\.git$/i,'').toLowerCase();
}
function suggestSkillSourceId(kind,location) {
  const last = kind==='local' ? location.replace(/[\\/]+$/,'').split(/[\\/]/).pop() : location.split('/').pop();
  let base=(last||'skills').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'');
  if(!/^[a-z]/.test(base))base='skills-'+base;
  base=base.slice(0,48).replace(/-+$/,'')||'skills';
  let candidate=base,number=2;
  while(skillSources.some(s=>s.id===candidate))candidate=base+'-'+number++;
  return candidate;
}
function draftSkillSource() {
  return {kind:$('skill-source-kind').value,location:$('skill-source-location').value,branch:$('skill-source-branch').value};
}
function saveSkillDraft(){
  try{window.localStorage?.setItem(skillDraftKey,JSON.stringify(draftSkillSource()));}catch(_e){}
}
function restoreSkillDraft(){
  let value;
  try{value=JSON.parse(window.localStorage?.getItem(skillDraftKey)||'null');}catch(_e){}
  if(!value||typeof value!=='object'||Array.isArray(value))return;
  if(['local','github'].includes(value.kind))$('skill-source-kind').value=value.kind;
  if(typeof value.location==='string'&&value.location.length<=4096)$('skill-source-location').value=value.location;
  if(typeof value.branch==='string'&&value.branch.length<=120)$('skill-source-branch').value=value.branch;
}
function updateSkillDraftUI(){
  const kind=$('skill-source-kind').value;
  $('skill-source-branch-field').classList.toggle('hidden',kind!=='github');
  $('skill-source-label').textContent=kind==='github'?'要导入技能的 GitHub 仓库':'已允许读取的技能文件夹';
  $('skill-source-location').placeholder=kind==='github'?'例如 https://github.com/owner/my-skills':'例如 D:\\我的技能（请先授权读取）';
  const loc=$('skill-source-location').value.trim();
  const normalized=kind==='github'?loc.replace(/^https:\/\/github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/i,''):loc;
  const found=skillSources.find(x=>x.kind===kind&&sourceLocationKey(kind,x.location)===sourceLocationKey(kind,normalized));
  const mismatch=found && kind==='github' && (draftSkillSource().branch.trim()||'main')!==(found.branch||'main');
  $('skill-source-candidate').textContent=mismatch
    ? '此仓库已登记分支「'+(found.branch||'main')+'」。所填分支不同，不会同步；请填回已登记分支。'
    : found?'已存在：'+found.id+(kind==='github'?' · 分支「'+(found.branch||'main')+'」':'')+'。可以同步这份来源。'
    : '只登记用于读取技能的位置，不会授权写入。';
  $('skill-source-add').textContent=mismatch?'分支不同，无法同步':found?'同步已有来源':'添加并同步';
  $('skill-source-add').disabled=Boolean(mismatch);
}
let skillReaderOpener = null;
$('skill-close-reader').onclick = () => {
  resetSkillReader();
  (skillReaderOpener?.isConnected ? skillReaderOpener : $('skill-list-query')).focus();
};
function showSkillSources(open){
  $('skill-list-panel').classList.toggle('hidden',open);
  $('skill-sources-panel').classList.toggle('hidden',!open);
  if(open){renderSkillSources();action(loadSkillPermissions);}
  const focus = open ? $('skill-show-add-source') : $('skill-open-sources');
  focus.focus();
}
async function loadSkillList(){
  $('skill-list-status').textContent='正在检查技能库…';
  try {
    const [states,sources]=await Promise.all([skillRpc('states'),skillRpc('sources')]);
    if(!Array.isArray(states?.skills)||!Array.isArray(sources?.sources))throw Error('服务返回的目录格式异常');
    skillInventory=states.skills;skillSources=sources.sources;
    if(skillReadRef&&!skillInventory.some(skill=>skill.ref===skillReadRef&&skill.effective_enabled))resetSkillReader();
    skillSummaries=new Map(states.skills.filter(item=>item.effective_enabled&&typeof item.description==='string').map(item=>[item.ref,item.description]));
    ++skillSearchSerial; clearTimeout(skillSearchTimer);
    skillLastReadError=null;
    $('skill-sync-all').disabled=!skillSources.length;
    if (!showActiveSkillInstallation()) skillPanelStatus().replaceChildren();
    const select=$('skill-list-source'),previous=select.value;
    select.replaceChildren();
    const all=node('option','全部来源');all.value='';select.append(all);
    for(const source of skillSources){const option=node('option',source.id);option.value=source.id;select.append(option);}
    if(skillSources.some(s=>s.id===previous))select.value=previous;
    searchSkillPurpose();renderSkillSources();updateSkillDraftUI();
    return true;
  } catch(error) {
    skillLastReadError=friendlyError(error);
    resetSkillReader();
    $('skill-list-status').textContent='暂时无法读取技能列表。';
    $('skill-sync-all').disabled=true;
    renderSkillSources();
    const list=$('skill-list-items');
    list.replaceChildren();
    const detail=node('details',undefined,'tech-details');
    detail.append(node('summary','查看读取详情'),node('pre',skillLastReadError));list.append(detail);
    if(!showActiveSkillInstallation()) {
      try { renderSkillSetup(await rpc('provider_catalog')); } catch (_) { renderSkillSetup(null); }
    }
    return false;
  }
}
function renderSkillList(){
  if (skillLastReadError) return;
  const q=$('skill-list-query').value.trim().toLowerCase(),
        sourceId=$('skill-list-source').value,state=$('skill-list-state').value;
  const rows=skillInventory.filter(s=>(!sourceId||s.source_id===sourceId)
    &&(!state||(state==='enabled')===s.effective_enabled)
    &&(!q||[s.name,s.ref,s.source_id,skillSummaries.get(s.ref)||''].join(' ').toLowerCase().includes(q)));
  $('skill-list-status').textContent=!skillSources.length?'技能库已连接，尚未添加技能来源。':
    '已收录 '+skillInventory.length+' 个技能 · '+skillInventory.filter(s=>s.effective_enabled).length+' 个当前可用 · 显示 '+rows.length+' 个';
  const list=$('skill-list-items');list.replaceChildren();
  if(!rows.length){
    if (!skillSources.length) list.append(node('p','可先不添加。想使用自己的技能时，再选择一个已授权的文件夹或 GitHub 仓库。','text-muted'),
      button('添加自己的技能来源（可稍后）',()=>{showSkillSources(true);$('skill-source-add-details').open=true;$('skill-source-location').focus();}));
    else if (!skillInventory.length) list.append(node('p','已登记来源，但尚未收录技能。请到来源卡查看同步结果；没有成功同步不表示来源为空。','text-muted'));
    else {
      if(sourceId && !skillInventory.some(item=>item.source_id===sourceId))
        list.append(node('p','所选来源尚未收录技能。请到来源卡检查同步状态。','text-muted'));
      else list.append(node('p','没有符合当前筛选的技能。','text-muted'));
      list.append(button('清除筛选',()=>{
        $('skill-list-query').value='';$('skill-list-source').value='';$('skill-list-state').value='';
        searchSkillPurpose();$('skill-list-query').focus();
      }));
    }
    return;
  }
  for(const skill of rows){
    const source=skillSources.find(s=>s.id===skill.source_id);
    const line=node('div',undefined,'skill-library-row');
    const info=node('div',undefined,'skill-library-meta');
    info.append(node('strong',skill.name),node('span',skill.source_id+' · '+skillKind(source?.kind),'text-muted'));
    const description=skillSummaries.get(skill.ref);
    if (description) info.append(node('span',description,'text-small text-muted'));
    const status=createStatusBadge(skillDisplayState(skill),skill.effective_enabled?'success':'neutral');
    const actions=node('div',undefined,'skill-source-actions');
    if(skill.effective_enabled) actions.append(button('查看',()=>readSkill(skill)));
    else info.append(node('span',skill.source_enabled?'此技能已停用，不能读取正文。':'请先启用来源；这不会自动启用关闭的单个技能。','text-small text-muted'));
    if(skill.source_enabled) actions.append(button(skill.enabled?'停用':'启用',()=>setSkillEnabled(skill,!skill.enabled)));
    line.append(info,status,actions);list.append(line);
  }
}
async function readSkill(skill){
  skillReaderOpener=document.activeElement;
  skillReadRef=skill.ref;
  $('skill-list-reader').classList.remove('hidden');
  $('skill-list-reading').textContent=skill.ref;
  $('skill-list-reading').focus();
  $('skill-list-content').textContent='正在读取…';
  try{
    const result=await skillRpc('load',{name:skill.ref,source_id:skill.source_id});
    if(skillReadRef!==skill.ref)return;
    if(typeof result?.content!=='string')throw Error('服务未返回正文');
    $('skill-list-content').textContent=result.content;
    $('skill-list-reader').scrollIntoView({block:'nearest'});
  }catch(error){if(skillReadRef===skill.ref)$('skill-list-content').textContent='读取失败：'+friendlyError(error);throw error;}
}
async function setSkillEnabled(skill,enabled){
  const result=await skillRpc('toggle',{source_id:skill.source_id,name:skill.name,enabled});
  if(result?.enabled!==enabled)throw Error('服务未确认启停结果');
  await loadSkillList();notice('已'+(enabled?'启用':'停用')+'Skill：'+skill.name);
}
async function syncSkills(sourceId=null){
  const sourceIds=sourceId?[sourceId]:skillSources.map(source=>source.id);
  const previous=new Map(skillSources.map(source=>[source.id,source]));
  const summary=$('skill-sync-status');
  const sourceSummary=$('skill-source-page-status');
  const publish=(message,kind='')=>{
    for(const target of [summary,sourceSummary]) {
      target.textContent=message;target.className='installation-status '+kind;
    }
  };
  publish(sourceId?'正在同步 '+sourceId+'…':'正在同步技能来源…');
  for(const id of sourceIds)skillSyncStatuses.set(id,{status:'running'});
  renderSkillSources();
  try {
    const result=await skillRpc('sync',sourceId?{source_id:sourceId}:{});
    if(!result?.results||typeof result.results!=='object')throw Error('未收到同步结果');
    const rows=Object.entries(result.results);
    for(const [id,status] of rows)skillSyncStatuses.set(id,{
      ...status,hadCache:Boolean(previous.get(id)?.cached_version || previous.get(id)?.cached_skill_count)
    });
    if(!await loadSkillList())throw Error('已收到同步结果，但当前无法刷新技能列表');
    const failures=rows.filter(([,status])=>status?.status==='error' || hasPendingSkillRecovery(status));
    const invalid=rows.filter(([,status])=>status?.invalid_skills?.length);
    const skipped=rows.filter(([,status])=>status?.status==='disabled');
    const completed=rows.filter(([,status])=>['updated','unchanged'].includes(status?.status)).length;
    if(failures.length) publish(completed
      ? '部分来源已检查，另有来源失败或有待恢复步骤。请看各来源卡片。'
      : '未能完成同步。请看各来源卡片的原因和现有结果。','error');
    else publish(rows.length?'已检查 '+completed+' 个来源。'+(skipped.length?' '+skipped.length+' 个来源已停用，未同步。':'')+
      (invalid.length?' 有技能未收录，可查看各来源详情。':''):'没有可以同步的来源。',completed&&!invalid.length?'success':'');
    return !failures.length&&!invalid.length&&!skipped.length&&completed>0;
  } catch(error) {
    for(const id of sourceIds) {
      if (skillSyncStatuses.get(id)?.status==='running') skillSyncStatuses.set(id,{
        status:'unknown',error:friendlyError(error),hadCache:Boolean(previous.get(id)?.cached_version||previous.get(id)?.cached_skill_count)
      });
    }
    renderSkillSources();
    publish('无法确认同步是否完成。不要重复添加来源；先重新读取来源并检查结果。','error');
    return false;
  }
}
function hasPendingSkillRecovery(status){
  const pending=status?.mutation_recovery?.pending;
  return Array.isArray(pending)?pending.length>0:Boolean(pending);
}
function describeSkillSync(status){
  if(!status)return null;
  const pending=hasPendingSkillRecovery(status);
  const hadCache=Boolean(status.cached_version||status.hadCache);
  let message = ({
    running:'正在检查来源并同步…',
    error:hadCache?'本次同步失败。仍保留上次成功收录的结果。':'本次同步失败。没有可继续使用的上次收录结果。',
    unknown:hadCache?'未收到完整回执；上次读到有已收录结果，但本次是否完成未知。':'未收到完整回执，无法确认已收录任何结果。',
    disabled:'来源已停用，没有同步。',
    updated:'已更新这个来源的收录内容。',
    unchanged:'已检查这个来源，没有新变化。'
  })[status.status]||'同步状态未知，请重新检查来源。';
  if(status.invalid_skills?.length) message+=' 有 '+status.invalid_skills.length+' 项未能收录。';
  if(pending) message+=' 还有待恢复的技能变更。启用来源后可手动「检查并恢复索引」；不要重复原写入操作。';
  else if(status.mutation_recovery?.resolved?.length) message+=' 已核对并恢复待处理的收录记录。';
  return {message,detail:[status.error,status.invalid_skills?.length?JSON.stringify(status.invalid_skills,null,2):null,
    pending?JSON.stringify(status.mutation_recovery.pending,null,2):null].filter(Boolean).join('\n'),kind:pending||['error','unknown'].includes(status.status)?'error':''};
}
async function addSkillSource(){
  let {kind,location,branch}=draftSkillSource();
  location=location.trim();if(!location)throw '请填写来源位置。';
  if(kind==='github'){
    location=location.replace(/^https:\/\/github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/i,'');
    if(!/^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9_.-]+$/.test(location))throw '请输入有效的owner/repo或github.com仓库地址。';
  }else if(!/^[A-Za-z]:[\\/]/.test(location))throw '请输入Windows本地目录完整路径。';
  saveSkillDraft();
  const latest=await skillRpc('sources');
  if(!Array.isArray(latest?.sources))throw Error('无法检查已有来源，已停止添加');
  skillSources=latest.sources;
  const existing=skillSources.find(s=>s.kind===kind&&sourceLocationKey(kind,s.location)===sourceLocationKey(kind,location));
  if(existing){
    if(kind==='github' && (branch.trim()||'main')!==(existing.branch||'main')){
      updateSkillDraftUI();
      $('skill-source-result').textContent='已登记分支「'+(existing.branch||'main')+'」，与你填写的不同。没有执行同步。';
      return;
    }
    const ok=await syncSkills(existing.id);
    $('skill-source-result').textContent=(ok?'已检查已有来源：':'未完全同步；查看来源详情：')+existing.id;
    return;
  }
  const source_id=suggestSkillSourceId(kind,location);
  if(!window.confirm('添加并同步'+skillKind(kind)+'来源？\n'+location+
    (kind==='github'?'\n同步分支：'+(branch.trim()||'main'):'')+
    '\n不会修改原始文件，也不会自动授予写入权限。'))return;
  try{
    await skillRpc('manage',{action:'add',source_id,kind,location,...(kind==='github'?{branch:branch.trim()||'main'}:{})});
    await loadSkillList();
    const ok=await syncSkills(source_id);
    $('skill-source-result').textContent=(ok?'已登记并同步：':'来源已登记，但同步未成功：')+source_id+'。';
    if(ok)$('skill-source-add-details').open=false;
  }catch(error){
    $('skill-source-result').textContent='操作失败：'+friendlyError(error)+'。如为本地权限问题，请检查下方读取授权。';
    throw error;
  }
}
async function setSourceEnabled(source,enabled){
  const result=await skillRpc('manage',{action:'update',source_id:source.id,enabled});
  if(result?.action!=='updated')throw Error('服务未确认来源更新');
  await loadSkillList();notice('已'+(enabled?'启用':'停用')+'来源：'+source.id);
}
async function removeSource(source){
  if(!window.confirm('取消登记「'+source.id+'」？\n原文件和 GitHub 仓库不会删除。\n本机对此来源的收录内容及单项启停记录会清理。'))return;
  try {
    const result=await skillRpc('manage',{action:'remove',source_id:source.id});
    if(result?.action!=='removed')throw Error('服务未确认移除');
    skillSyncStatuses.delete(source.id);
    await loadSkillList();notice('已取消登记，原文件未删除：'+source.id);
  } catch(error) {
    skillSyncStatuses.set(source.id,{status:'unknown',error:'未确认取消登记：'+friendlyError(error),hadCache:!!source.cached_version});
    renderSkillSources();
    $('skill-source-page-status').textContent='没有确认移除来源。如果详情显示有待恢复的变更，请先手动重新检查并同步，以核对索引。';
  }
}
function renderSkillSources(){
  const list=$('skill-source-items');list.replaceChildren();
  $('skill-source-summary').textContent=skillLastReadError
    ? '当前无法重新读取来源；如显示卡片，那是上次读取的登记结果。' : '已登记 '+skillSources.length+' 个来源';
  if(!skillSources.length){list.append(node('p',skillLastReadError?'暂时看不到来源。请重新检查。':'尚无来源。可添加已允许读取的文件夹或 GitHub 仓库。','text-muted'));return;}
  for(const source of skillSources){
    const card=node('div',undefined,'skill-source-card');
    const info=node('div',undefined,'skill-library-meta');
    info.append(node('strong',source.id),node('span',skillKind(source.kind)+' · 已收录 '+(source.cached_skill_count??0)+' 个技能','text-muted'),
      node('span',source.location,'text-small text-muted'));
    if(source.kind!=='local')info.append(node('span','登记分支：'+(source.branch||'main'),'text-small text-muted'));
    const recent=skillSyncStatuses.get(source.id);
    const state=createStatusBadge(source.enabled?'已启用':'来源已停用',source.enabled?'success':'neutral');
    const controls=node('div',undefined,'skill-source-actions');
    if(source.enabled && !skillLastReadError) {
      const sync=button(hasPendingSkillRecovery(recent)?'检查并恢复索引':'同步此来源',()=>syncSkills(source.id));
      sync.disabled=recent?.status==='running'; controls.append(sync);
    }
    if(!skillLastReadError) {
      controls.append(button(source.enabled?'停用来源':'启用来源',()=>setSourceEnabled(source,!source.enabled)));
      if (!hasPendingSkillRecovery(recent)) controls.append(button('取消登记',()=>removeSource(source)));
    }
    const feedback=node('div',undefined,'component-inline-feedback');
    drawInstallFeedback(feedback,describeSkillSync(recent));
    if(!source.enabled) info.append(node('span','此来源的技能目前不可用；停用不会删除收录记录。','text-small text-muted'));
    card.append(info,state,controls,feedback);list.append(card);
  }
}
async function loadSkillPermissions(){
  const roots=$('skill-roots'), save=$('save-skill-permissions');
  const request=Symbol(); loadSkillPermissions.request=request;
  skillPermissionSnapshot=null;
  save.disabled=true;
  roots.replaceChildren(node('p','正在读取当前文件夹权限…'));
  try{
    const data=await rpc('skill_permissions');
    if(loadSkillPermissions.request!==request)return false;
    if(!data?.available_roots || !Array.isArray(data.local_roots) || !Array.isArray(data.writable_roots))throw new Error('权限回执不完整');
    roots.replaceChildren();
    if(!Object.keys(data.available_roots).length)roots.append(node('p','已读取：没有可选的文件夹。'));
    for(const [name,root] of Object.entries(data.available_roots||{})){
      const row=node('div',undefined,'permission-row');
      const label=node('div');label.append(node('strong',name),node('p',root.path,'text-small text-muted'));row.append(label);
      const selections={};
      for(const [mode,text,allowed,enabled] of [
        ['read','允许读取',root.read,(data.local_roots||[]).includes(name)],
        ['write','允许写入',root.write,(data.writable_roots||[]).includes(name)]]){
        const group=node('div',undefined,'checkbox-group'),check=node('input');
        check.type='checkbox';check.dataset.root=name;check.dataset.permission=mode;
        check.id='skill-root-'+mode+'-'+Object.keys(selections).length+'-'+roots.children.length;
        const caption=node('label',text);caption.htmlFor=check.id;
        check.checked=enabled;check.disabled=!allowed;group.append(check,caption);row.append(group);
        selections[mode]=check;
      }
      const update=()=>{
        selections.write.disabled=!root.write||!selections.read.checked;
        if (!selections.read.checked && selections.write.checked) {
          selections.write.checked=false;
          $('skill-permission-status').textContent='移除读取时，也会移除此文件夹的写入选择。请核对后再保存。';
        }
      };
      selections.read.addEventListener('change',update);
      update();
      roots.append(row);
    }
    skillPermissionSnapshot=data;
    save.disabled=false;
    return true;
  }catch(error){
    if(loadSkillPermissions.request===request)roots.replaceChildren(node('p','无法读取授权，不能保存。请重新读取：'+friendlyError(error),'provider-error'));
    return false;
  }
}
async function saveSkillPermissions(){
  if(!skillPermissionSnapshot)throw '请先读取当前权限。';
  const selections=mode=>[...$('skill-roots').querySelectorAll('input[data-permission="'+mode+'"]:checked')].map(el=>el.dataset.root);
  const local_roots=selections('read'),writable_roots=selections('write');
  if(writable_roots.some(name=>!local_roots.includes(name))){
    $('skill-permission-status').textContent='写入也需要读取。请检查你的选择；没有保存。';return;
  }
  if(!window.confirm('确认保存技能库的文件夹权限？\n读取：'+(local_roots.join(', ')||'无')+
    '\n写入：'+(writable_roots.join(', ')||'无')+'\n先停用组件；保存后需要重新启用。'))return;
  try {
    await rpc('skill_permissions',{local_roots,writable_roots,confirmed:true});
    const verified=await loadSkillPermissions();
    const same=(a,b)=>a.length===b.length && a.every(name=>b.includes(name));
    const matches=verified && skillPermissionSnapshot && same(local_roots,skillPermissionSnapshot.local_roots) && same(writable_roots,skillPermissionSnapshot.writable_roots);
    $('skill-permission-status').textContent=verified && !matches ? '已收到保存回执，但读到的权限与确认的不同。页面显示实际读到的权限；请核对，不会自动重写。' : verified ? '已保存并读回。重新启用技能库后生效。' : '已收到保存回执，但未能读回权限。请重新读取并核对，不要重复提交。';
  } catch(error) {
    const detail=friendlyError(error);
    $('skill-permission-status').textContent=/Disable Skill Library/i.test(detail)
      ? '没有保存。技能库仍在运行，请先到本机组件停用，再回来保存。'
      : '没有确认已保存。请核对允许访问的文件夹后重试。 '+detail;
  }
}
$('skill-open-sources').onclick=()=>showSkillSources(true);
$('skill-close-sources').onclick=()=>showSkillSources(false);
$('skill-show-add-source').onclick=()=>{$('skill-source-add-details').open=true;$('skill-source-location').focus();};
$('skill-source-add').onclick=()=>action(addSkillSource);
$('skill-sync-all').onclick=()=>action(()=>syncSkills());
$('reload-skill-list').onclick=()=>action(loadSkillList);
$('skill-source-reload').onclick=()=>action(loadSkillList);
$('skill-permissions-reload').onclick=()=>action(loadSkillPermissions);
$('save-skill-permissions').onclick=()=>action(saveSkillPermissions);
$('skill-install-link').onclick=()=>{showSkillSources(false);action(loadSkillList);};
for(const id of ['skill-source-kind','skill-source-location','skill-source-branch'])
  $(id).addEventListener(id==='skill-source-kind'?'change':'input',()=>{saveSkillDraft();updateSkillDraftUI();});
for(const id of ['skill-list-query','skill-list-source','skill-list-state'])
  $(id).addEventListener(id==='skill-list-query'?'input':'change',searchSkillPurpose);
restoreSkillDraft();updateSkillDraftUI();
document.querySelectorAll('[data-view="skill-list"]').forEach(el=>el.addEventListener('click',()=>{showSkillSources(false);action(loadSkillList);}));
