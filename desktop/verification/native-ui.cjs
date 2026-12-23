// Actual installed Tauri/WebView2 UI test. Remote debugging is enabled ONLY for
// this owned test process, never persisted or configured in the shipped app.
const { chromium } = require('../browser-component/node_modules/playwright');
const { spawn, execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const assert = require('node:assert/strict');
const args=process.argv.slice(2);
const option=name=>args[args.indexOf(name)+1];
const executable=path.resolve(option('--executable'));
const output=path.resolve(option('--output'));
fs.mkdirSync(output,{recursive:true});
const data=fs.mkdtempSync(path.join(os.tmpdir(),'pla-native-验收-'));
const workspace=fs.mkdtempSync(path.join(os.tmpdir(),'pla-workspace-授权-'));
const evidence={mode:'native_release_payload', executable,data,workspace,clean_windows:'NOT TESTED',tunnel_e2e:'NOT TESTED',chatgpt_e2e:'NOT TESTED',tests:[]};
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function port(){const server=net.createServer();await new Promise(r=>server.listen(0,'127.0.0.1',r));const value=server.address().port;await new Promise(r=>server.close(r));return value;}
async function connect(debugPort){for(let i=0;i<100;i++){try{return await chromium.connectOverCDP(`http://127.0.0.1:${debugPort}`);}catch{await pause(300);}}throw Error('Native WebView2 debugging target not available');}
async function awaitExit(child){for(let i=0;i<60;i++){if(child.exitCode!==null || child.signalCode!==null)return;await pause(200);}throw Error('Native app failed to exit');}
function alive(pid){try{process.kill(pid,0);return true;}catch{return false;}}
let child,browser,page;
(async()=>{
  const debugPort=await port(),runtimePort=await port(),healthPort=await port();
  const env={...process.env,WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS:`--remote-debugging-port=${debugPort}`};
  child=spawn(executable,['--data-dir',data],{env,windowsHide:true,stdio:'ignore'});
  browser=await connect(debugPort);
  page=browser.contexts()[0].pages().find(p=>p.url().includes('tauri')) || browser.contexts()[0].pages()[0];
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.waitForFunction(()=>document.querySelector('#heading')?.textContent==='首次配置与连接');
  if (!(await page.locator('#desktop-advanced-ports').evaluate(el=>el.open))) {
    await page.locator('#desktop-advanced-ports summary').click();
  }
  await page.locator('#runtime-port').fill(String(runtimePort));
  await page.locator('#health-port').fill(String(healthPort));
  await page.locator('#save-connection').click();
  await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('配置已保存'));
  assert.equal(await page.locator('#data-directory').textContent(),data);
  evidence.tests.push({test:'native payload wizard and UTF-8 private directory',status:'PASS'});
  await page.locator('nav [data-view="workspaces"]').click();
  await page.locator('#workspace-name').fill('desktop_test');await page.locator('#workspace-path').fill(workspace);
  await page.locator('#allow-write').check();await page.locator('#allow-execute').check();await page.locator('#save-workspace').click();
  await page.waitForFunction(()=>document.querySelector('#workspace-list').textContent.includes('desktop_test'));
  evidence.tests.push({test:'native payload UI workspace authorization persistence',status:'PASS'});
  await page.locator('nav [data-view="setup"]').click();
  // Exercise the normal entrypoint with no saved remote credentials. The
  // isolated acceptance verifies setup guidance without starting a Tunnel.
  const primaryStart=page.locator('#setup [data-command="start"]');
  await primaryStart.waitFor({state:'visible'});
  assert.equal(await primaryStart.isEnabled(),true);
  assert.match(await primaryStart.textContent(),/连接配置/);
  const beforePrimary=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}));
  assert.equal(beforePrimary.config.credential_saved,false);
  await primaryStart.click();
  await page.waitForFunction(()=>document.activeElement?.id==='tunnel-id');
  const afterPrimary=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}));
  assert.equal(afterPrimary.runtime,'stopped');
  assert.equal(afterPrimary.tunnel,'stopped');
  evidence.tests.push({test:'native wizard primary start guides unconfigured users without opening a connection',status:'PASS'});
  if (!(await page.locator('#setup [data-command="start-local"]').isVisible())) {
    await page.locator('#setup-launch-status + details > summary').click();
  }
  await page.locator('#setup [data-command="start-local"]').click();
  await page.waitForFunction(()=>document.querySelector('#runtime-status').textContent==='MCP 已就绪',null,{timeout:45000});
  await page.locator('nav [data-view="setup"]').click();await page.locator('#verify').click();
  await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('PASS'));
  evidence.tests.push({test:'native payload frontend IPC -> frozen Runtime -> real MCP diagnostic',status:'PASS'});
  const readShellPolicy=()=>page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'host_shell_authorization',args:{operation:'get'}}));
  const waitShellMode=async expected=>{
    for(let i=0;i<40;i++){
      const state=await readShellPolicy();
      if(state.mode===expected)return state;
      await pause(100);
    }
    throw Error(`Native Shell authorization did not switch to ${expected}`);
  };
  await page.locator('nav [data-view="about"]').click();
  const initialShellPolicy=await readShellPolicy();
  assert.equal(initialShellPolicy.mode,'reviewed');
  const trustedDurationEvidence=[];
  for (const durationSeconds of [900,3600,28800]) {
    await page.locator('#host-shell-trusted-duration').selectOption(String(durationSeconds));
    page.once('dialog',dialog=>dialog.accept());
    await page.locator('#host-shell-mode-trusted').click();
    const trustedShellPolicy=await waitShellMode('trusted');
    assert.equal(trustedShellPolicy.allowed_roots.includes('workspace'),true);
    assert.ok(trustedShellPolicy.expires_at);
    // Desktop RPC returns expires_at as a Unix timestamp in seconds, not an ISO date string.
    const remainingSeconds=(Number(trustedShellPolicy.expires_at)*1000-Date.now())/1000;
    assert.ok(remainingSeconds>durationSeconds-5 && remainingSeconds<=durationSeconds+5,
      `Trusted expiry mismatch for ${durationSeconds}s: ${remainingSeconds}`);
    trustedDurationEvidence.push({duration_seconds:durationSeconds,remaining_seconds:remainingSeconds});
    page.once('dialog',dialog=>dialog.accept());
    await page.locator('#host-shell-mode-reviewed').click();
    const resetPolicy=await waitShellMode('reviewed');
    assert.equal(resetPolicy.effective_mode,'reviewed');
  }
  page.once('dialog',dialog=>dialog.accept());
  await page.locator('#host-shell-mode-unrestricted').click();
  const unrestrictedShellPolicy=await waitShellMode('unrestricted');
  assert.equal(unrestrictedShellPolicy.expires_at,null);
  page.once('dialog',dialog=>dialog.accept());
  await page.locator('#host-shell-mode-reviewed').click();
  const reviewedShellPolicy=await waitShellMode('reviewed');
  assert.equal(reviewedShellPolicy.effective_mode,'reviewed');
  evidence.tests.push({test:'native Tauri management bridge supports Reviewed/Trusted 15m-1h-8h/Unrestricted Shell policy transitions',status:'PASS',trusted_durations:trustedDurationEvidence});
  await page.locator('nav [data-view="component-management"]').click();
  await page.locator('#view-runtime').click();
  await page.waitForFunction(()=>document.querySelectorAll('#provider-list .provider-card').length>0,null,{timeout:30000});
  const providerStatuses=await page.locator('#provider-list .provider-card:not([data-companion]) .provider-statuses').allTextContents();
  const providerCount=await page.locator('#provider-list .provider-card:not([data-companion])').count();
  assert.equal(providerStatuses.length,providerCount,'All Provider cards need visible enable/connection indicators');
  assert.ok(providerStatuses.every(value=>value.includes('启停：')&&value.includes('连接：')),providerStatuses);
  evidence.tests.push({test:'native every Provider shows separate enable state and MCP connection state',status:'PASS',provider_count:providerCount});
  const petCard=page.locator('[data-companion="agent-pet"]');
  await petCard.waitFor();
  assert.ok((await petCard.textContent()).includes('缺少素材'));
  assert.equal(await petCard.getByRole('button',{name:'启用桌宠'}).isDisabled(),true);
  const petState=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'pet_status',args:{}}));
  assert.equal(petState.enabled,false);assert.equal(petState.pid,null);
  evidence.tests.push({test:'native pet defaults disabled and missing assets do not affect Runtime',status:'PASS'});
  await page.locator('nav [data-view="setup"]').click();
  const draftTunnel='tunnel_'+'0'.repeat(32);
  await page.locator('#tunnel-id').fill(draftTunnel);
  // Multiple sections contain stop buttons. Address the wizard's exact
  // control rather than relying on a globally ambiguous data-command.
  page.once('dialog', dialog=>dialog.accept());
  await page.locator('#setup [data-command="stop"]').click();
  await page.waitForFunction(()=>document.querySelector('#runtime-status').textContent==='已停止');
  assert.equal(await page.locator('#tunnel-id').inputValue(),draftTunnel);
  await page.locator('#save-connection').click();
  await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('配置已保存') && !document.querySelector('#refresh').disabled);
  await page.locator('#setup [data-command="start-local"]').click();
  await page.waitForFunction(()=>document.querySelector('#runtime-status').textContent==='MCP 已就绪' && !document.querySelector('#refresh').disabled,null,{timeout:45000});
  await page.locator('#verify').click();
  await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('PASS'));
  evidence.tests.push({test:'setup service controls preserve unsaved connection draft and permit save/restart',status:'PASS'});
  const beforeComplete=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}));
  await page.locator('#complete-setup').click();
  await page.waitForFunction(()=>document.querySelector('#heading').textContent==='运行概览' && !document.querySelector('#refresh').disabled);
  const afterComplete=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}));
  assert.equal(afterComplete.config.onboarding_complete,true);
  assert.equal(afterComplete.runtime,'ready');
  assert.equal(afterComplete.owned_processes.runtime.pid,beforeComplete.owned_processes.runtime.pid);
  assert.equal(afterComplete.local_mcp_verified,true);
  evidence.tests.push({test:'completing wizard preserves running Runtime and verified MCP session',status:'PASS'});
  const reg=path.join(process.env.SystemRoot,'System32','reg.exe');
  const startupKey='HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run';
  let hasPriorStartup=false;
  try{execFileSync(reg,['query',startupKey,'/v','PLADesktop'],{stdio:'pipe'});hasPriorStartup=true;}catch{}
  if(!hasPriorStartup){
    await page.locator('nav [data-view="about"]').click();
    await page.locator('#autostart').check();
    await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('登录启动偏好已保存'));
    assert.ok(execFileSync(reg,['query',startupKey,'/v','PLADesktop'],{encoding:'utf8',stdio:'pipe'}).toLowerCase().includes(executable.toLowerCase()));
    await page.locator('#autostart').uncheck();
    await page.waitForFunction(()=>!document.querySelector('#autostart').checked && !document.querySelector('#refresh').disabled);
    let remains=false;try{execFileSync(reg,['query',startupKey,'/v','PLADesktop'],{stdio:'pipe'});remains=true;}catch{}
    assert.equal(remains,false);
    evidence.tests.push({test:'native payload login-start opt-in registry persistence and opt-out',status:'PASS'});
  }else{evidence.tests.push({test:'native payload login-start preference',status:'NOT TESTED',detail:'Existing startup registration preserved'});}
  await page.locator('nav [data-view="overview"]').click();
  await page.screenshot({path:path.join(output,'native-overview.png')});
  const duplicate=spawn(executable,['--data-dir',data],{env,windowsHide:true,stdio:'ignore'});
  await awaitExit(duplicate);assert.equal(child.exitCode,null);
  evidence.tests.push({test:'native payload native single instance',status:'PASS'});
  await page.evaluate(()=>window.__TAURI__.window.getCurrentWindow().close());await pause(500);
  assert.equal(await page.evaluate(()=>window.__TAURI__.window.getCurrentWindow().isVisible()),false);
  assert.equal((await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}))).runtime,'ready');
  await page.evaluate(()=>window.__TAURI__.window.getCurrentWindow().show());
  evidence.tests.push({test:'native close hides to tray while owned Runtime remains ready',status:'PASS'});
  // Quit is an intentionally hidden advanced action on the Settings view.
  await page.locator('nav [data-view="about"]').click();
  page.once('dialog', dialog=>dialog.accept());
  await page.locator('#quit-app').click();await awaitExit(child);await browser.close();browser=null;
  evidence.tests.push({test:'native payload normal quit',status:'PASS'});
  child=spawn(executable,['--data-dir',data],{env,windowsHide:true,stdio:'ignore'});
  browser=await connect(debugPort);page=browser.contexts()[0].pages().find(p=>p.url().includes('tauri')) || browser.contexts()[0].pages()[0];
  await page.waitForFunction(()=>document.querySelector('#data-directory').textContent.length>0);
  const snapshot=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}));
  assert.equal(snapshot.config.runtime_port,runtimePort);assert.equal(snapshot.workspaces.roots.desktop_test.path,workspace);
  evidence.tests.push({test:'native payload reopen preserves configuration and workspace',status:'PASS'});
  await page.locator('nav [data-view="about"]').click();
  await page.locator('#browser-enabled').check();await page.locator('#browser-port').fill(String(await port()));await page.locator('#save-browser').click();
  await page.waitForFunction(()=>document.querySelector('#notice').textContent.includes('浏览器偏好已保存'));
  await page.locator('nav [data-view="setup"]').click();
  if (!(await page.locator('#setup [data-command="start-local"]').isVisible())) {
    await page.locator('#setup-launch-status + details > summary').click();
  }
  await page.locator('#setup [data-command="start-local"]').click();
  await page.waitForFunction(()=>document.querySelector('#runtime-status').textContent==='MCP 已就绪',null,{timeout:45000});
  const status=await page.evaluate(()=>window.__TAURI__.core.invoke('manage',{command:'status',args:{}}));
  const runtimePid=status.owned_processes.runtime.pid;
  assert.equal(status.browser,'provider_ready',JSON.stringify(status));
  const runnerState=JSON.parse(fs.readFileSync(path.join(data,'state','execution_runner','runtime.json'),'utf8'));
  const browserState=JSON.parse(fs.readFileSync(path.join(data,'state','browser_runtime','runtime.json'),'utf8'));
  const ownedPids=[runtimePid,status.owned_processes.browser.pid,runnerState.process_id,browserState.mcp_pid,browserState.keeper_pid];
  child.kill();await awaitExit(child);
  for(let i=0;i<60 && ownedPids.some(alive);i++)await pause(100);
  assert.ok(ownedPids.every(pid=>!alive(pid)),'Windows Job failed to reap an owned child on native crash');
  evidence.tests.push({test:'native payload native crash Job Object cleans Runtime, runner, browser and keeper',status:'PASS'});
  assert.deepEqual(errors,[]);evidence.tests.push({test:'native payload frontend JavaScript errors',status:'PASS'});
})().catch(error=>{evidence.tests.push({test:'native UI acceptance',status:'FAIL',error:error.stack});process.exitCode=1;}).finally(async()=>{
  if(child && child.exitCode===null && child.signalCode===null)child.kill();
  if(browser)try{await browser.close();}catch{}
  fs.writeFileSync(path.join(output,'native-ui-report.json'),JSON.stringify(evidence,null,2));
  console.log(JSON.stringify(evidence,null,2));
});
