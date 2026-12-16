// Loads the actual merged recorders (not the control fixture) in Chrome.
// A disposable localhost listener refuses all CoS requests; native host name
// is substituted in the temp copy and all real ChatGPT network is blocked.
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),http=require('node:http');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const stage=process.env.PLA_COS_SINGLE;
if(!stage)throw Error('Set PLA_COS_SINGLE');
const chrome=process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const A='11111111-1111-4111-8111-111111111111';
const html=`<!doctype html><html><head><style>body{margin:0}*,::before,::after{box-sizing:border-box}.dock{position:fixed;left:18%;right:18%;bottom:24px;display:flex;flex-direction:column}form{display:flex;flex-direction:column;background:white;border:1px solid #ddd;border-radius:26px;padding:12px}textarea{min-height:48px;width:100%}form button{align-self:flex-end}</style></head><body><div class="dock"><form id="composer"><textarea id="prompt-textarea">原生草稿，不得改变</textarea><button type="submit" data-testid="send-button">Send</button></form></div><script>window.nativeSends=0;document.querySelector('form').addEventListener('submit',e=>{e.preventDefault();window.nativeSends++})</script></body></html>`;
(async()=>{
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'pla-cos-single-smoke-'));
 const listener=http.createServer((_req,res)=>{res.writeHead(503);res.end('isolated offline fixture');});
 let ctx;
 try{
   await new Promise((resolve,reject)=>{listener.once('error',reject);listener.listen(0,'127.0.0.1',resolve);});
   const port=listener.address().port;assert.ok(port>=49152&&port<=65535,'isolated ephemeral port');
   const dir=path.join(profile,'ext');fs.cpSync(path.join(stage,'extension'),dir,{recursive:true});
   const manifestPath=path.join(dir,'manifest.json');const manifest=JSON.parse(fs.readFileSync(manifestPath,'utf8'));
   const metadata=JSON.parse(fs.readFileSync(path.join(stage,'PLA_COS_SINGLE_STAGE.json'),'utf8'));
   assert.equal(metadata.extension_count,1);assert.equal(metadata.legacy_driver_loaded,false);assert.equal(manifest.externally_connectable,undefined);
   const workerPath=path.join(dir,'background.js');const worker=fs.readFileSync(workerPath,'utf8');
   const ports=/const PORTS = \[[^\]\r\n]+\];/g;assert.equal((worker.match(ports)||[]).length,1);
   fs.writeFileSync(workerPath,worker.replace(ports,`const PORTS = [${port}];`));
   const monitor=path.join(dir,'pla-monitor.js');fs.writeFileSync(monitor,fs.readFileSync(monitor,'utf8').replace('io.pla.browser_companion','io.pla.browser_companion.cos_single_smoke'));
   manifest.host_permissions=['http://127.0.0.1/*','https://chatgpt.com/*'];fs.writeFileSync(manifestPath,JSON.stringify(manifest));
   ctx=await chromium.launchPersistentContext(profile,{executablePath:chrome,headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1']});
   const cdp=await ctx.browser().newBrowserCDPSession();const loaded=await cdp.send('Extensions.loadUnpacked',{path:dir});assert.equal(loaded.id,metadata.pla_extension_id);
   const prefix='chrome-extension://'+loaded.id+'/';const sw=ctx.serviceWorkers().find(w=>w.url().startsWith(prefix))||await ctx.waitForEvent('serviceworker',{predicate:w=>w.url().startsWith(prefix)});
   await ctx.route('https://chatgpt.com/**',r=>r.fulfill({contentType:'text/html; charset=utf-8',body:html}));
   const page=await ctx.newPage();await page.setViewportSize({width:1125,height:705});
   await page.goto('https://chatgpt.com/c/'+A);await page.locator('#pla-companion-entry').waitFor({state:'visible',timeout:15000});
   const tab=await sw.evaluate(async url=>(await chrome.tabs.query({url}))[0].id,page.url());
   const ping=await sw.evaluate(id=>chrome.tabs.sendMessage(id,{type:'clf-recorder-ping'}),tab);assert.equal(ping?.ok,true);assert.ok(ping.recorderVersion>0);
   const panel=await ctx.newPage();await panel.goto(prefix+'panel.html');
   const detail=await panel.evaluate(id=>chrome.tabs.sendMessage(id,{op:'layout_diagnostic'}),tab);
   assert.equal(detail.mode.engine,'cos-port');assert.equal(detail.mode.connected,false);assert.equal(detail.mode.available,false);
   const snapshot=await panel.evaluate(()=>chrome.runtime.sendMessage({op:'snapshot'}));assert.ok(snapshot?.state&&snapshot.error!=='unknown_message');
   await panel.close();await page.bringToFront();
   assert.equal(await page.locator('#pla-companion-entry').count(),1);
   assert.equal(await page.locator('textarea#prompt-textarea').inputValue(),'原生草稿，不得改变');assert.equal(await page.evaluate(()=>window.nativeSends),0);
   await page.reload();await page.locator('#pla-companion-entry').waitFor({state:'visible'});
   assert.equal(await page.locator('#pla-companion-entry').count(),1);
   await page.goto('https://chatgpt.com/c/'+A+'?temporary-chat=true');await page.waitForTimeout(1200);
   assert.equal(await page.locator('#pla-companion-entry').isVisible(),false);
   console.log(JSON.stringify({actualRecorder:true,worker:true,monitor:true,singleExtension:true,offlineFailClosed:true,reloadSingleEntry:true,helperHidden:true,nativeSends:0,production:false}));
 }finally{await ctx?.close();await new Promise(resolve=>listener.close(resolve));fs.rmSync(profile,{recursive:true,force:true,maxRetries:3,retryDelay:300});}
})().catch(e=>{console.error(e);process.exitCode=1;});
