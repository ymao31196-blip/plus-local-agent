// Offline Edge, mocked IPC: no real repository, permission or installation changes.
'use strict';
const a=require('node:assert/strict');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium}=require(process.env.PLA_TEST_PLAYWRIGHT||'../browser-component/node_modules/playwright');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:760,height:600}});
  page.setDefaultTimeout(6000);
  await page.route(/^https?:/,r=>r.abort()); const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
    const repo='https://localhost.invalid/'+'abcdefghijklmnop'.repeat(22);
    window.testState={repo,calls:[],phase:'partial',perm:'ok'};
    window.confirm=()=>true;
    window.__TAURI__={core:{invoke:async(method,req)=>{
      const t=window.testState;
      if(method==='autostart_status')return false;
      if(method!=='manage')return {};
      t.calls.push(req);
      switch(req.command){
        case 'status':return {config:{onboarding_complete:true,version:'fixture',tunnel_id:'',data_directory:'fixture',runtime_port:18766,health_port:18082},
          runtime:'stopped',tunnel:'stopped',browser:'disabled',workspaces:{roots:{},config_sha256:'fixture'}};
        case 'activity_recent':return {available:true,runtime_alive:false,activities:[]};
        case 'repository_list':return {repositories:[{url:t.repo,name:'验证仓库',repository_id:'fixture',enabled:true}]};
        case 'repository_add':throw Error('fixture 仓库不可用');
        case 'provider_discover':{
          const providers=t.phase==='partial' ? ['pdf','sample'].map((id,i)=>({
            provider_id:id,name:id,description:id,category:i===0?'documents':'general',
            repository_url:t.repo,installed:i===1,latest_version:i===1?'1.0.0':'2.0.0',
            installed_version:'2.0.0',upgrade_available:false})):[];
          const checks=t.phase==='failed'?{succeeded:0,failed:1}:t.phase==='empty'?{succeeded:1,failed:0}:{succeeded:1,failed:1};
          return {providers,repository_checks:checks};
        }
        case 'provider_catalog':return {providers:[],runtime_observed:false};
        case 'provider_installed_list':return {providers:[]};
        case 'installation_status':return {jobs:[],installed_receipts:[]};
        case 'provider_details':return null;
        case 'skill_action':return {data:{sources:[],skills:[]}};
        case 'skill_permissions':
          if(req.args.confirmed){t.perm='fail'; return {saved:true};}
          if(t.perm==='fail')throw Error('fixture 无法读取');
          if(t.perm==='empty')return {available_roots:{},local_roots:[],writable_roots:[]};
          return {available_roots:{sample:{path:'D:/fixture',read:true,write:true}},local_roots:['sample'],writable_roots:[]};
        default:return {};
      }
    }}};
  });
  await page.goto(pathToFileURL(path.join(__dirname,'../ui/index.html')).href);
  const nav = n=>page.locator('nav [data-view="'+n+'"]').click();
  const click=id=>page.locator('#'+id).click();
  const has=(id,s)=>page.waitForFunction(([id,s])=>document.getElementById(id)?.textContent.includes(s),[id,s],{timeout:6000});
  const focus=()=>page.evaluate(()=>document.activeElement.id);
  await has('launch-status','保存远程通道');
  a.equal(await page.locator('#overview #start').count(),1);
  a.ok((await page.locator('#start').boundingBox()).y<530);
  await nav('component-management');
  await click('view-repositories'); await page.locator('.repository-item').first().waitFor();
  await page.setViewportSize({width:506,height:400});
  const overflow=await page.locator('.repository-info').evaluate(el=>el.scrollWidth-el.clientWidth);
  a.ok(overflow <= 1, 'repository URL overflows by '+overflow);
  await click('add-repository-btn'); a.equal(await focus(),'repo-url');
  await click('confirm-add-repo'); await has('repo-url-error','请填写');
  a.equal(await page.locator('#repo-url').getAttribute('aria-invalid'),'true');
  await page.locator('#repo-url').fill('https://localhost.invalid/fixture');
  await click('confirm-add-repo'); await has('repo-url-error','仓库不可用');
  a.equal(await page.locator('#repo-url').inputValue(),'https://localhost.invalid/fixture');
  const hint=await page.locator('#repo-url-error').boundingBox();
  a.ok(hint.y>=0 && hint.y + hint.height <=400);
  await page.locator('#confirm-add-repo').focus(); await page.keyboard.press('Tab');
  a.ok(await page.evaluate(()=>document.activeElement.matches('.modal-close')));
  await page.keyboard.press('Escape'); await page.locator('dialog.modal-overlay').waitFor({state:'detached'});
  a.equal(await focus(),'add-repository-btn');
  await page.locator('.repository-item [data-action=remove]').click();
  a.equal(await focus(),'cancel-add-repo');
  await page.keyboard.press('Enter'); await page.locator('dialog.modal-overlay').waitFor({state:'detached'});
  a.equal(await page.evaluate(()=>testState.calls.filter(q=>q.command==='repository_remove').length),0);
  await page.locator('.repository-item [data-action=browse]').click();
  await has('marketplace-status','部分仓库'); await has('marketplace-status','匹配 2');
  await page.locator('#provider-search').fill('pdf'); await has('marketplace-status','匹配 1');
  await page.locator('#provider-search').fill('absent'); await has('marketplace-status','匹配 0');
  await click('clear-provider-filters'); await has('marketplace-status','匹配 2');
  a.equal(await page.evaluate(()=>testState.calls.filter(q=>q.command==='provider_discover').at(-1).args.repository_url),undefined);
  await page.evaluate(()=>testState.phase='failed'); await click('refresh-providers-btn');
  await has('marketplace-content','所有已检查仓库都读取失败');
  await page.evaluate(()=>testState.phase='empty'); await click('refresh-providers-btn');
  await has('marketplace-content','没有可浏览的组件');
  await nav('skill-list'); await click('skill-open-sources');
  const permBox=page.locator('details:has(#skill-permissions-reload)').last();
  if(!(await permBox.evaluate(el=>el.open))) { const disclosure=permBox.locator(':scope > summary'); await disclosure.focus(); await page.keyboard.press('Enter'); }
  await click('skill-permissions-reload');
  await page.waitForFunction(()=>!document.getElementById('save-skill-permissions').disabled);
  await page.evaluate(()=>testState.perm='fail'); await click('skill-permissions-reload');
  await has('skill-roots','不能保存');
  a.ok(await page.locator('#save-skill-permissions').isDisabled());
  a.equal(await page.evaluate(()=>testState.calls.filter(q=>q.command==='skill_permissions'&&q.args.confirmed).length),0);
  await page.evaluate(()=>testState.perm='empty'); await click('skill-permissions-reload');
  await has('skill-roots','没有可选');
  a.ok(await page.locator('#save-skill-permissions').isEnabled());
  await click('save-skill-permissions'); await has('skill-permission-status','未能读回');
  a.ok(await page.locator('#save-skill-permissions').isDisabled());
  a.deepEqual(errors,[]);
  console.log('PASS: one visible start; no horizontal repository overflow; modal focus, retained error/field, Tab and Escape; destructive default cancels; repository partial/fail/empty, clear scope and 2/1/0; skill read and readback failures are not editable empty grants');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
