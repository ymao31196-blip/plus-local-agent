// Only fixture values; never opens any installed window or calls a live manager.
'use strict';
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLA_TEST_PLAYWRIGHT || '../browser-component/node_modules/playwright');
const {pathToFileURL} = require('node:url');
const path = require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 try {
  const page=await browser.newPage({viewport:{width:900,height:760}});
  const errors=[]; page.on('pageerror', e=>errors.push(e.message));
  await page.route(/^https?:/, r=>r.abort());
  await page.addInitScript(()=>{
   const original='tunnel_'+'a'.repeat(32);
   const state={calls:[],badStatus:false,oldActivity:false,ready:true,holdConfigure:false,
     badKey:false,failReadAfterKey:false,tunnel_id:original,key:'fixture-initial-key',runtime_port:18766,health_port:18082};
   window.fixture=state;
   window.__TAURI__={core:{invoke:async(method,req)=>{
    if(method==='autostart_status')return false;
    if(method!=='manage')return {};
    state.calls.push(req);
    switch(req.command){
     case 'status':
      if(state.badStatus)throw Error('synthesized connection failure');
      return {runtime:state.ready?'ready':'stopped',tunnel:state.ready?'ready':'stopped',browser:'provider_ready',config:{
       onboarding_complete:true,version:'fixture',data_directory:'F:/do-not-access',tunnel_id:state.tunnel_id,
       credential_saved:!!state.key && !state.pending,connection_pending:!!state.pending,runtime_port:state.runtime_port,health_port:state.health_port,browser_port:18931
      },workspaces:{roots:{},config_sha256:'fixture'}};
     case 'activity_recent':
      return {available:true,runtime_alive:state.ready,runtime_started_at:new Date(Date.now()-300000).toISOString(),
       activities:[{id:'slow',source:'native_mcp',tool:'list_directory',started_at:new Date(Date.now()-(state.oldActivity?150000:5000)).toISOString(),outcome:'unknown'}]};
     case 'connection_save': {
      if(state.holdConfigure)await new Promise(resolve=>state.release=resolve);
      const {secret,...fields}=req.args; Object.assign(state,fields);
      if(state.badKey){state.pending=true;return {configuration_saved:true,key_saved:false,connection_pending:true,completed:false};}
      if(secret)state.key=secret;
      state.pending=false;
      if(state.failReadAfterKey)state.badStatus=true;
      return {configuration_saved:true,key_saved:!!secret,completed:true};
     }
     default:return {};
    }
   }}};
  });
  await page.goto(pathToFileURL(path.join(__dirname,'../ui/index.html')).href);
  const has=async(id,t)=>page.waitForFunction(([i,v])=>document.getElementById(i).textContent.includes(v),[id,t]);
  await has('tunnel-status','已就绪'); await has('verified-status','调用进行中');
  await page.evaluate(()=>{fixture.oldActivity=true; return refreshActivity();});
  await has('verified-status','调用状态未知');
  assert.match(await page.locator('.activity-outcome').first().innerText(),/状态未知/);
  await page.evaluate(()=>fixture.badStatus=true);
  await page.locator('#refresh').click();
  for(const id of ['runtime-status','tunnel-status','verified-status']){
   await has(id,'当前未确认'); assert.doesNotMatch(await page.locator('#'+id).getAttribute('class'),/success/);
  }
  await has('status-readback','上次确认');
  await has('browser-preference-state','当前未确认');
  await page.evaluate(()=>fixture.badStatus=false);
  await page.locator('#start').click(); // A recheck must not start or stop anything.
  await has('tunnel-status','已就绪');
  await page.evaluate(()=>{fixture.ready=false; return refreshReadOnly();});
  await page.locator('nav [data-view="setup"]').click();
  const idA='tunnel_'+'b'.repeat(32), idB='tunnel_'+'c'.repeat(32);
  const keyA='fixture-key-submit-a',keyB='fixture-key-draft-b';
  await page.locator('#tunnel-id').fill(idA);
  await page.locator('#secret').fill(keyA);
  await page.evaluate(()=>fixture.holdConfigure=true);
  await page.locator('#save-connection').click();
  await page.waitForFunction(()=>!!fixture.release);
  await page.locator('#tunnel-id').fill(idB); await page.locator('#secret').fill(keyB);
  await page.evaluate(()=>{fixture.holdConfigure=false;fixture.release();});
  await has('connection-feedback','后续编辑尚未保存');
  assert.equal(await page.locator('#tunnel-id').inputValue(),idB);
  assert.equal(await page.locator('#secret').inputValue(),keyB);
  assert.deepEqual(await page.evaluate(()=>[fixture.tunnel_id,fixture.key]),[idA,keyA]);
  assert.deepEqual(await page.evaluate(()=>Object.keys(localStorage).filter(k=>localStorage.getItem(k)?.includes('fixture-key'))),[]);
  await page.evaluate(()=>fixture.badKey=true);
  await page.locator('#save-connection').click();
  await has('connection-feedback','端口已保存');
  await has('connection-feedback','没有完成成套设置');
  assert.deepEqual(await page.evaluate(()=>[fixture.tunnel_id,fixture.key]),[idB,keyA]);
  assert.equal(await page.locator('#secret').inputValue(),keyB);
  assert.match(await page.locator('#launch-status').textContent(),/上次保存未能确认/);
  await page.locator('#refresh').click();
  await has('credential-status','远程启动已阻止');
  await page.evaluate(()=>{fixture.badKey=false;fixture.failReadAfterKey=true;});
  await page.locator('#save-connection').click();
  await has('connection-feedback','暂未读回');
  assert.equal(await page.locator('#secret').inputValue(),'');
  assert.doesNotMatch(await page.locator('#connection-feedback').innerText(),/已连通/);
  await page.evaluate(()=>{fixture.badStatus=false;fixture.failReadAfterKey=false;});
  await page.locator('#refresh').click();
  await has('connection-feedback','已保存并读回');
  assert.doesNotMatch(await page.locator('#connection-feedback').innerText(),/已连通/);
  const before=await page.evaluate(()=>fixture.calls.filter(x=>x.command==='connection_save').length);
  await page.locator('#tunnel-id').fill('incomplete-id');
  await page.locator('#save-connection').click();
  await has('connection-feedback','格式不正确');
  assert.equal(await page.locator('#tunnel-id').getAttribute('aria-invalid'),'true');
  assert.equal(await page.evaluate(()=>fixture.calls.filter(x=>x.command==='connection_save').length),before);
  assert.deepEqual(errors,[]);
  console.log('PASS: stopped/unknown/readback recovery, uniform activity expiry, frozen credential/ID, intact newer draft, partial credential failure, confirmed settings without premature remote success');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
