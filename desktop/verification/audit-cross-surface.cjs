'use strict';
// Offline desktop acceptance across releases. Uses an uncredentialed, ephemeral browser
// and an allowlisted in-memory private bridge, never the installed Desktop or Tauri.
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require(process.env.PLA_AUDIT_PLAYWRIGHT || '../browser-component/node_modules/playwright');
const views = ['overview','setup','workspaces','component-management','skill-list','logs','about'];
const entry = pathToFileURL(path.join(__dirname,'../ui/index.html')).href;
const cases = [];
const test = (name,fn) => cases.push({name,fn});
const nav = (page,id) => page.locator('nav [data-view="'+id+'"]');
function stub(){
  const state = window.fixture = {calls:[],unexpected:[],review:'empty',runtime:'stopped',tunnel:'stopped',hasCredentials:true,activities:[]};
  const list = () => ({pending:[],errors:[],rules:[],active:[],recent:[],review_ttl_seconds:900});
  const status = () => ({
    config:{version:'fixture',onboarding_complete:true,tunnel_id:state.tunnelId??(state.hasCredentials?'fixture-id':''),credential_saved:state.hasCredentials,
      data_directory:'fixture',runtime_port:18081,health_port:18082,browser_port:18931,browser_enabled:false,autostart:false},
    runtime:state.runtime,tunnel:state.tunnel,browser:'disabled',workspaces:{roots:{},config_sha256:'fixture'}
  });
  window.__TAURI__ = {event:{listen:async()=>()=>{}},core:{invoke:async(method,payload={})=>{
    const cmd = method==='manage'?payload.command:method, args = method==='manage'?(payload.args||{}):payload;
    state.calls.push({cmd,args});
    const unexpected=()=>{state.unexpected.push({cmd,args});throw Error('Unexpected fixture call '+cmd);};
    switch(cmd){
      case 'status': return status();
      case 'pet_status': return {installed:false,enabled:false};
      case 'autostart_status': if(state.autostartReadFailed)throw Error('fixture login setting unavailable');return false;
      case 'activity_recent': return {available:true,runtime_alive:state.runtime==='ready',runtime_started_at:state.runtime==='ready'?'2026-01-01T00:00:00Z':null,activities:state.activities,component_activities:[]};
      case 'desktop_start': return new Promise(resolve=>{state.finishStart=resolve;});
      case 'desktop_start_progress': return {phase:'local'};
      case 'desktop_stop': state.runtime='stopped';state.tunnel='stopped';return {};
      case 'provider_catalog': if(state.skillScenario)return {manifest_directory:'fixture',runtime_observed:true,providers:[{provider_id:'skill-library',execution_files_present:state.skillJob==='installed',install_supported:true,lifecycle:{enabled:false,state:'stopped'}}]};
        return {manifest_directory:'fixture',runtime_observed:true,providers:[
        {provider_id:'pdf',runtime_kind:'python',execution_files_present:true,requested_enabled:true,
         install_supported:true,installation_version:{update_required:true,installed_version:'1.0'},lifecycle:{enabled:true,state:'ready'}}]};
      case 'provider_install':
        if(state.skillScenario&&args.provider_id==='skill-library'&&args.skill_package===null){
          if(args.confirmed===false)return {provider_id:'skill-library',skill_package_origin:'bundled',sha256:'fixture-reviewed-skill'};
          if(args.confirmed===true&&args.expected_sha256==='fixture-reviewed-skill'&&!state.skillJob){state.skillJob='running';return {started:true,job:'installer:skill-library'};}
          return unexpected();
        }
        if(args.confirmed!==false)return unexpected();
        return {provider_id:'pdf',sha256:'fixture-preview',source:'bundled',version:'2.0',environment:'fixture'};
      case 'repository_list': return {repositories:[]};
      case 'provider_installed_list': return {providers:[]};
      case 'installation_status': return {jobs:state.skillJob?[{state:state.skillJob,provider_id:'skill-library',job:'installer:skill-library'}]:[],installed_receipts:[]};
      case 'skill_action':
        if(state.skillScenario&&['states','sources'].includes(args.action))throw Error('fixture optional component inactive');
        if(!['sources','states','status','permissions','list'].includes(args.action))return unexpected();
        return {sources:[],skills:[],states:[],permissions:{},status:'ok'};
      case 'program_permissions': if(args.operation==='list') return {programs:[]};return unexpected();
      case 'reviewed_shell':
        if(args.operation==='list' && state.review==='fail') throw Error('fixture read unavailable');
        if(args.operation==='list' || args.operation==='rules')return list();
        if(args.operation==='sandbox_policy')return {enabled:false,config_sha256:'fixture'};return unexpected();
      case 'host_shell_authorization': if(args.operation==='get')return {mode:'reviewed',config_sha256:'fixture'};return unexpected();
      case 'host_shell_session': if(args.operation==='list')return list();return unexpected();
      default: return unexpected();
    }
  }}};
}
async function fresh(browser, fn){
  const ctx=await browser.newContext({viewport:{width:1024,height:768},serviceWorkers:'block'});
  try {
    await ctx.route(/^https?:/i,route=>route.abort('blockedbyclient'));
    if(ctx.routeWebSocket) await ctx.routeWebSocket(/^wss?:/i,ws=>ws.close());
    const page=await ctx.newPage();
    const errors=[]; page.on('pageerror',e=>errors.push(String(e)));
    page.on('dialog',dialog=>dialog.type()==='confirm'?dialog.accept():dialog.dismiss());
    page.setDefaultTimeout(3200);
    await page.addInitScript(stub);await page.goto(entry);await page.waitForFunction(()=>window.fixture?.calls.some(x=>x.cmd==='status'));
    await fn(page);
    assert.deepEqual(errors,[],'unhandled browser errors');
    assert.deepEqual(await page.evaluate(()=>fixture.unexpected),[],'unreviewed fixture calls: extend only with independently inspected read contracts');
  } finally {await ctx.close();}
}
test('seven views expose the selected page and fit a small viewport',async page=>{
  const ids=await page.locator('nav [data-view]').evaluateAll(nodes=>nodes.map(n=>n.dataset.view));
  assert.deepEqual(ids.slice().sort(),views.slice().sort());
  for(const width of [760,1024]){
    await page.setViewportSize({width,height:600});
    for(const id of views){
      await nav(page,id).click();assert.equal(await nav(page,id).getAttribute('aria-current'),'page',id+' current page');
      assert.equal(await page.locator('nav [aria-current="page"]').count(),1);
      assert.ok((await page.locator('#heading').innerText()).trim());
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+2),id+' page width '+width);
    }
  }
});
test('activity row keeps keyboard focus on the same operation when new activity arrives',async page=>{
  await page.evaluate(async()=>{const a = id=>({id,tool:'read_text',source:'native_mcp',started_at:'2026-01-01T01:00:00Z',outcome:'success'});
    fixture.activities=[a('first'),a('selected')];await refreshActivity();});
  const second=page.locator('.activity-row summary').nth(1);await second.focus();
  const before=await second.evaluate(node=>node.parentElement.outerHTML.match(/data-[^=]+="selected"/)?.[0]);
  await page.evaluate(async()=>{fixture.activities.unshift({...fixture.activities[0],id:'new-arrival'});await refreshActivity();});
  assert.ok(await page.locator('.activity-row summary').nth(2).evaluate(n=>n===document.activeElement),
    'refresh lost focus or left it on the old list index; initial row marker '+ before);
});
test('failed approval read is not a valid empty list and retry is read-only',async page=>{
  await nav(page,'about').click();const list=page.locator('#reviewed-shell-list'),refresh=page.locator('#reviewed-shell-refresh');
  const empty=/没有待|无待|暂无待/;const unavailable=/无法|失败|不可|未能/;
  await page.waitForFunction(()=>/没有待|无待|暂无待/.test(document.querySelector('#reviewed-shell-list').innerText));
  await page.evaluate(()=>fixture.review='fail');await refresh.click();
  const feedback=async()=>page.locator('#reviewed-shell-list, #reviewed-shell-feedback').allInnerTexts().then(x=>x.join(' '));
  await page.waitForFunction(()=>/无法|失败|不可|未能/.test([...document.querySelectorAll('#reviewed-shell-list,#reviewed-shell-feedback')].map(n=>n.innerText).join(' ')));
  assert.doesNotMatch(await list.innerText(),empty);assert.match(await feedback(),unavailable);
  assert.equal(await list.getByRole('button',{name:/批准|同意|允许/}).count(),0);
  await page.evaluate(()=>fixture.review='empty');await refresh.click();await page.waitForFunction(()=>/没有待|无待|暂无待/.test(document.querySelector('#reviewed-shell-list').innerText));
  assert.doesNotMatch(await list.innerText(),unavailable);
});
test('launch stays single across pages; a late success cannot undo explicit stop',async page=>{
  await page.locator('#start').click();await page.waitForFunction(()=>typeof fixture.finishStart==='function');
  await nav(page,'setup').click();assert.ok(await page.locator('#setup [data-command=start]').isDisabled());
  await nav(page,'overview').click();await page.locator('#stop').click();
  await page.waitForFunction(()=>/已停止/.test(document.querySelector('#launch-status').innerText));
  await page.evaluate(async()=>{fixture.finishStart({outcome:'connected'});await new Promise(r=>setTimeout(r,50));});
  assert.match(await page.locator('#launch-status').innerText(),/已停止/);
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>x.cmd==='desktop_start').length),1);
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>x.cmd==='desktop_stop').length),1);
});
test('remote failure leaves local readiness visible and does not verify ChatGPT',async page=>{
  await page.locator('#start').click();await page.waitForFunction(()=>typeof fixture.finishStart==='function');
  await page.evaluate(()=>{fixture.runtime='ready';fixture.tunnel='disconnected';fixture.finishStart({outcome:'remote_failed',message:'fixture remote unavailable'});});
  await page.waitForFunction(()=>/远程.*(未|失败|无法)/.test(document.querySelector('#launch-status').innerText));
  assert.match(await page.locator('#launch-status').innerText(),/本机.*(可用|就绪|已启动)/);
  assert.doesNotMatch(await page.locator('#verified-status').innerText(),/验证成功|调用成功/);
});
test('component update cancellation returns focus to the originating card without executing',async page=>{
  await nav(page,'component-management').click();
  const card=page.locator('[data-provider-id="pdf"]'), open=card.getByRole('button',{name:'更新组件',exact:true});
  await open.scrollIntoViewIfNeeded();await open.focus();
  const scroll=()=>page.evaluate(()=>({y:scrollY,main:document.querySelector('main').scrollTop}));
  const before=await scroll();await open.click();const cancel=card.getByRole('button',{name:'取消',exact:true});await cancel.waitFor();
  assert.ok(await card.getByRole('button',{name:/确认更新|确认.*修复/}).isVisible());await cancel.click();
  assert.ok(await open.evaluate(n=>n===document.activeElement),'focus returns to originating control');
  const after=await scroll();assert.ok(Math.abs(after.y-before.y)<45&&Math.abs(after.main-before.main)<45,'viewport jumped to shared controls');
  assert.equal(await page.evaluate(()=>fixture.calls.filter(({cmd,args})=>cmd==='provider_action'||cmd==='provider_install'&&args.confirmed===true).length),0);
});
test('one unavailable login setting must not conceal independently confirmed service stop',async page=>{
  await page.locator('#start').click();await page.waitForFunction(()=>typeof fixture.finishStart==='function');
  await page.evaluate(()=>{fixture.autostartReadFailed=true;});
  await page.locator('#stop').click();
  await page.waitForFunction(()=>/已停止/.test(document.querySelector('#launch-status').innerText));
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>x.cmd==='desktop_stop').length),1);
  assert.doesNotMatch(await page.locator('#launch-status').innerText(),/尚未确认|无法确认/);
  assert.ok(await page.locator('#autostart').evaluate(box=>box.indeterminate));
  assert.match(await page.locator('#autostart-state').textContent(),/未知|无法读取/);
  await page.evaluate(()=>fixture.finishStart({outcome:'cancelled'}));
});
test('skill page and components show the same approved installation without duplicate setup or enable',async page=>{
  await page.evaluate(()=>fixture.skillScenario=true);
  await nav(page,'component-management').click();
  const card=page.locator('[data-provider-id="skill-library"]');
  await card.getByRole('button',{name:'安装技能库',exact:true}).click();
  await card.getByRole('button',{name:'确认安装',exact:true}).click();
  await page.waitForFunction(()=>fixture.skillJob==='running');
  await nav(page,'skill-list').click();
  const panel=page.locator('#skill-entry-action');
  await page.waitForFunction(()=>/正在安装|安装中|等待.*安装/.test(document.querySelector('#skill-entry-action').innerText));
  const installs = panel.getByRole('button',{name:/安装技能库/});
  if(await installs.count())assert.ok(await installs.isDisabled(),'cannot confirm the same install twice');
  await page.evaluate(async()=>{fixture.skillJob='installed';await refreshInstallationStatus();});
  await panel.getByRole('button',{name:'启用技能库',exact:true}).waitFor();
  assert.match(await panel.innerText(),/已安装/);
  await nav(page,'component-management').click();
  await card.getByRole('button',{name:'启用技能库',exact:true}).waitFor();
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>x.cmd==='provider_install'&&x.args.confirmed).length),1);
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>x.cmd==='provider_action').length),0);
});
test('missing configuration directs focus to the absent field, never starts or changes a credential',async page=>{
  for(const tunnelId of ['', 'fixture-id']){
    await page.evaluate(async id=>{fixture.hasCredentials=false;fixture.tunnelId=id;await refresh();},tunnelId);
    await nav(page,'overview').click();await page.locator('#start').click();
    assert.ok(await page.locator('#setup').isVisible());
    assert.equal(await page.evaluate(()=>document.activeElement.id),tunnelId?'secret':'tunnel-id');
  }
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>['desktop_start','credential','configure'].includes(x.cmd)).length),0);
});
test('successful launch receipt is checked against current state; no real call is implied',async page=>{
  await page.locator('#start').click();await page.waitForFunction(()=>typeof fixture.finishStart==='function');
  await page.evaluate(()=>{fixture.runtime='ready';fixture.tunnel='local_ready_waiting_control_plane';fixture.finishStart({outcome:'connected'});});
  await page.waitForFunction(()=>/远程连接.*待确认/.test(document.querySelector('#launch-status').innerText));
  await page.locator('#start').click();
  await page.evaluate(()=>{fixture.runtime='ready';fixture.tunnel='ready';fixture.finishStart({outcome:'connected'});});
  await page.waitForFunction(()=>/验证.*真实调用/.test(document.querySelector('#launch-status').innerText));
  await page.evaluate(()=>refreshActivity());
  assert.match(await page.locator('#verified-status').innerText(),/等待工具调用|未验证|尚未/);
});
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-background-networking','--disable-sync']});
  let failed=0;
  try {for(const {name,fn} of cases){
    if(process.argv[2]&&!name.includes(process.argv[2]))continue;
    try {await fresh(browser,fn); console.log('PASS: '+name);}
    catch(err){failed++;console.error('FAIL: '+name+'\n'+String(err.stack||err));}
  }} finally {await browser.close();}
  if(failed)process.exitCode=1;
})().catch(err=>{console.error(err);process.exitCode=1;});
