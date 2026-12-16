// Exact candidate clock handler in a disposable Chrome MV3 extension. The
// cloned fixture removes native messaging, disables discovery and replaces
// content scripts with a small synthetic probe. No real account or service.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const stage=process.argv[2];assert.ok(stage);
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const root=fs.mkdtempSync(path.join(os.tmpdir(),'pla-r5-return-clock-'));
(async()=>{
 let ctx;
 try{
   const ext=path.join(root,'extension');fs.cpSync(path.join(stage,'extension'),ext,{recursive:true});
   const manifestFile=path.join(ext,'manifest.json'),manifest=JSON.parse(fs.readFileSync(manifestFile,'utf8'));
   manifest.permissions=manifest.permissions.filter(p=>p!=='nativeMessaging');
   manifest.host_permissions=['https://chatgpt.com/*'];
   manifest.content_scripts=[{matches:['https://chatgpt.com/*'],js:['receipt-clock-probe.js'],run_at:'document_idle'}];
   fs.writeFileSync(manifestFile,JSON.stringify(manifest));
   const workerFile=path.join(ext,'background.js'),worker=fs.readFileSync(workerFile,'utf8');
   const ports=/const PORTS = \[[^\]\r\n]+\];/g;assert.equal((worker.match(ports)||[]).length,1);
   fs.writeFileSync(workerFile,worker.replace(ports,'const PORTS = [];'));
   const probe="(async()=>{const b=document.body, t=Number(b.dataset.anchor),route=b.dataset.requestRoute,id=b.dataset.callId;"+
     "const call={messageId:id,source:'pla',tool:'diagnose_client',firstSeenAt:t};"+
     "let result;try{result=await chrome.runtime.sendMessage({type:'pla-receipt-clock-v1',conversationId:route,calls:b.dataset.duplicate==='true'?[call,call]:[call]});}catch(e){result={error:String(e)}}"+
     "const out=document.createElement('pre');out.id='receipt-result';out.textContent=JSON.stringify(result);b.append(out);})();";
   fs.writeFileSync(path.join(ext,'receipt-clock-probe.js'),probe);
   ctx=await chromium.launchPersistentContext(path.join(root,'profile'),{executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps','--disable-background-networking','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND']});
   const cdp=await ctx.browser().newBrowserCDPSession(),installed=await cdp.send('Extensions.loadUnpacked',{path:ext});
   assert.equal(installed.id,'idkmjhpfmbbhkopfhijahbigpdbfacea');
   const current=new Map();
   await ctx.route('**/*',route=>{
     const u=new URL(route.request().url());
     if(u.origin!=='https://chatgpt.com')return route.abort();
     const here=u.pathname.split('/').at(-1),data=current.get(here);
     if(!data)return route.abort();
     return route.fulfill({contentType:'text/html',body:'<!doctype html><html><body data-anchor="'+data.anchor+'" data-request-route="'+data.route+'" data-call-id="fixture-call" data-duplicate="'+Boolean(data.duplicate)+'"></body></html>'});
   });
   const read=async page=>JSON.parse(await page.locator('#receipt-result').textContent({timeout:10000}));
   const t=Date.now()-65_000;
   current.set(A,{anchor:t,route:A});const p=await ctx.newPage();await p.goto('https://chatgpt.com/c/'+A);
   const first=await read(p);assert.equal(first.ok,true,JSON.stringify(first));assert.equal(first.anchors[0].firstSeenAt,t);
   current.set(A,{anchor:Date.now(),route:A});await p.reload();
   const refreshed=await read(p);assert.equal(refreshed.ok,true);assert.equal(refreshed.anchors[0].firstSeenAt,t,'refresh must restore original deadline');
   current.set(B,{anchor:Date.now(),route:B});const q=await ctx.newPage();await q.goto('https://chatgpt.com/c/'+B);
   const other=await read(q);assert.equal(other.ok,true);assert.equal(other.anchors[0].firstSeenAt,current.get(B).anchor,'same call id on different chat not shared');
   // A second tab of the same chat shares only timing metadata, not success.
   const p2=await ctx.newPage();await p2.goto('https://chatgpt.com/c/'+A);assert.equal((await read(p2)).anchors[0].firstSeenAt,t);
   current.set(B,{anchor:Date.now(),route:A});await q.reload();assert.equal((await read(q)).ok,false,'wrong sender route');
   current.set(B,{anchor:Date.now(),route:B,duplicate:true});await q.reload();assert.equal((await read(q)).ok,false,'duplicate call id');
   let sw=ctx.serviceWorkers().find(w=>w.url().startsWith('chrome-extension://'+installed.id+'/'));
   assert.ok(sw,'actual unpacked worker');
   const data=await sw.evaluate(async()=> (await chrome.storage.local.get('plaR5ToolReceiptClockV1')).plaR5ToolReceiptClockV1);
   assert.equal(Object.keys(data).length,2);
   assert.ok(Object.keys(data).every(k=>/^[0-9a-f]{64}$/.test(k)));
   assert.ok(Object.values(data).every(Number.isSafeInteger));
   console.log('PASS actual MV3 worker + extension storage: page reload, two tabs/same conversation, separate conversations, wrong route and duplicate denied; two hashed timing anchors only');
 }finally{if(ctx)await ctx.close();fs.rmSync(root,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
