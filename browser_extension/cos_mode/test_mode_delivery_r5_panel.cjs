// Exact delivered service worker and panel, disposable Chrome profile, real
// isolated Electron transport. No actual ChatGPT document or production host.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const [stage,rawPort,browserId]=process.argv.slice(2),port=Number(rawPort);
assert.ok(stage&&Number.isInteger(port)&&port>=49152&&port<=65535);
assert.match(browserId,/^[a-z0-9]{16,64}$/);
const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'pla-r5-panel-'));
(async()=>{
 let ctx;
 try{
  const ext=path.join(tmp,'extension');fs.cpSync(path.join(stage,'extension'),ext,{recursive:true});
  const worker=path.join(ext,'background.js'), original=fs.readFileSync(worker,'utf8');
  const ports=/const PORTS = \[[^\]\r\n]+\];/g;
  assert.equal((original.match(ports)||[]).length,1);
  const generation="browserId = [...globalThis.crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, '0')).join('');";
  assert.ok(original.includes(generation));
  fs.writeFileSync(worker,original.replace(ports,`const PORTS = [${port}];`).replace(generation,`browserId = ${JSON.stringify(browserId)};`));
  const monitor=path.join(ext,'pla-monitor.js'),mon=fs.readFileSync(monitor,'utf8');
  assert.ok(mon.includes('io.pla.browser_companion'));
  fs.writeFileSync(monitor,mon.replace('io.pla.browser_companion','io.pla.browser_companion.r5_fixture_not_registered'));
  const manifestFile=path.join(ext,'manifest.json'),manifest=JSON.parse(fs.readFileSync(manifestFile,'utf8'));
  manifest.host_permissions=['http://127.0.0.1/*'];manifest.content_scripts=[];
  fs.writeFileSync(manifestFile,JSON.stringify(manifest));
  ctx=await chromium.launchPersistentContext(path.join(tmp,'profile'),{executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps','--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1']});
  const cdp=await ctx.browser().newBrowserCDPSession(),loaded=await cdp.send('Extensions.loadUnpacked',{path:ext});
  const id='idkmjhpfmbbhkopfhijahbigpdbfacea';assert.equal(loaded.id,id);
  const page=await ctx.newPage();await page.goto('chrome-extension://'+id+'/panel.html');
  page.on('dialog',d=>d.accept());
  const settings=page.locator('#pla-mode-settings');await settings.locator('summary').click();
  // The extension may still be establishing its authenticated pairing.
  for(let i=0;i<15&&await page.locator('#pla-ms-fields').isDisabled();i++){
    await page.waitForTimeout(350);if(await page.locator('#pla-ms-load').isEnabled())await page.locator('#pla-ms-load').click();
  }
  assert.equal(await page.locator('#pla-ms-fields').isDisabled(),false,await page.locator('#pla-ms-status').innerText());
  assert.equal(await page.locator('#pla-ms-automaticApp').inputValue(),'none');
  await page.locator('#pla-ms-helperModel').selectOption('fixture-delivery-model');
  await page.locator('#pla-ms-helperReasoning').selectOption('low');
  for(const [key,value] of Object.entries({prompt:'delivery goal prompt',objectivePrompt:'delivery explicit objective prompt',loopPrompt:'delivery loop prompt',planPrompt:'delivery plan prompt',planMaxStages:'3',goalRoundLimit:'2',loopRoundLimit:'3',automaticApp:'pla'})){
    const field=page.locator('#pla-ms-'+key);
    if(key==='automaticApp') await field.selectOption(value);else await field.fill(value);
  }
  await page.locator('#pla-ms-save').click();
  await page.waitForFunction(()=>document.getElementById('pla-ms-status').textContent.startsWith('已保存'));
  await page.reload();await settings.locator('summary').click();
  await page.waitForFunction(()=>!document.getElementById('pla-ms-fields').disabled);
  for(const [key,value] of Object.entries({helperModel:'fixture-delivery-model',helperReasoning:'low',prompt:'delivery goal prompt',objectivePrompt:'delivery explicit objective prompt',loopPrompt:'delivery loop prompt',planPrompt:'delivery plan prompt',planMaxStages:'3',goalRoundLimit:'2',loopRoundLimit:'3',automaticApp:'pla'})) assert.equal(await page.locator('#pla-ms-'+key).inputValue(),value,key);
  const popup=await ctx.newPage();await popup.goto('chrome-extension://'+id+'/popup.html');
  const denied=await popup.evaluate(()=>chrome.runtime.sendMessage({type:'pla_mode_settings_r5',action:'get'}));
  assert.equal(denied?.ok,false);assert.equal(denied?.error,'mode_settings_panel_required');
  console.log('PASS delivered extension panel -> worker -> authenticated engine, actual fields saved and reloaded, non-panel origin denied');
 }finally{if(ctx)await ctx.close();fs.rmSync(tmp,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
