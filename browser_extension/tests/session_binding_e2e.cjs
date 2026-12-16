// Isolated Chromium: actual MV3/iframe postMessage, simulated read-only Native
// Host evidence. No logged-in page, real tool calls or production storage.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),{createHash}=require('node:crypto');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222',C='33333333-3333-4333-8333-333333333333';
const route=id=>createHash('sha256').update('openai-session-v1:'+id).digest('hex');
const tokenA='a'.repeat(64),tokenB='b'.repeat(64),conflict='c'.repeat(64),proofA='d'.repeat(64),proofB='e'.repeat(64);
const tokenB2='f'.repeat(64),callB='1'.repeat(32),callB2='2'.repeat(32);
const pageHTML='<!doctype html><html><body><main></main><form style="position:fixed;left:20%;right:20%;bottom:20px;border:1px solid gray;border-radius:20px;padding:12px"><div id="prompt-textarea" role="textbox" contenteditable="true" style="height:60px"></div><button type="button" data-testid="send-button" disabled>Send</button></form></body></html>';
const widgetHTML=`<!doctype html><script>let receipt=null,done=false;const host='https://chatgpt.com';function ready(){if(receipt&&!done)top.postMessage({type:'pla-browser-receipt-ready',protocol:1},host)}addEventListener('message',e=>{if(e.origin!==host||e.source!==top)return;const d=e.data;if(d.fixtureToken){receipt=d.fixtureToken;ready()}if(d.type==='pla-browser-receipt-challenge'&&receipt&&!done)top.postMessage({type:'pla-browser-receipt-proof',protocol:1,nonce:d.nonce,receipt},host);if(d.type==='pla-browser-receipt-accepted'){done=true;document.documentElement.dataset.accepted='yes'}});setInterval(ready,500)</script>`;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function waitFor(fn,label,ms=15000){const until=Date.now()+ms;while(Date.now()<until){try{const v=await fn();if(v)return v;}catch{}await sleep(100);}throw Error(label);}
(async()=>{
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),'pla-session-binding-')),ext=path.join(profile,'ext');let ctx;
  try{
    fs.cpSync(path.join(__dirname,process.argv.includes('--source')?'../extension':'../dist/extension'),ext,{recursive:true});
    const workerFile=path.join(ext,'background.js');
    const notice={status:'review',checks:{passed:2,failed:0,unverified:1},remaining:1};
    const fixture={ [tokenA]:{number:1,proof:proofA},[tokenB]:{number:2,proof:proofB,call_receipt:{call_id:callB,tool:'capability_invoke',finish:{status:'review',checks:{passed:3,failed:0,unverified:0},remaining:0}}},[tokenB2]:{number:2,proof:proofB,call_receipt:{call_id:callB2,tool:'capability_invoke',finish:notice}},[conflict]:{number:1,proof:proofA} };
    fs.appendFileSync(workerFile,`\n;globalThis.fixtureReceipts=[];const fixtureEvidence=${JSON.stringify(fixture)};snapshot=async selector=>{const v={state:'connected',scope:selector?'unmatched':'local_global',activities:[],tasks:[],counts:{},activity_available:false,tasks_available:false,runtime_started_at:'2026-11-29T00:00:00Z'};if(selector?.receipt){fixtureReceipts.push({route:selector.route,receipt:selector.receipt});const match=fixtureEvidence[selector.receipt];return match?{...v,scope:'conversation',call_receipt:match.call_receipt,match:{number:match.number,proof:match.proof,method:'widget'}}:v;}if(selector?.binding)return {...v,scope:'conversation',match:{...selector.binding,method:'confirmed'},activities:[{tool:'fixture_tool',outcome:'success',started_at:new Date().toISOString()}],activity_available:true,tasks_available:true,mode:selector.turn?{available:true,pending_tools:true,report:null}:undefined};return v;};\n`);
    ctx=await chromium.launchPersistentContext(profile,{executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps']});
    const cdp=await ctx.browser().newBrowserCDPSession();await cdp.send('Extensions.loadUnpacked',{path:ext});
    await ctx.route('**/*',r=>{const origin=new URL(r.request().url()).origin;if(origin==='https://chatgpt.com')return r.fulfill({contentType:'text/html',body:pageHTML});if(['https://web-sandbox.oaiusercontent.com','https://example.invalid'].includes(origin))return r.fulfill({contentType:'text/html',body:widgetHTML});return r.abort();});
    const main=await ctx.newPage(),ax=await ctx.newCDPSession(main);let isolated=null;
    const mainFrame=(await ax.send('Page.getFrameTree')).frameTree.frame.id;
    ax.on('Runtime.executionContextCreated',e=>{const c=e.context;if(c.auxData?.frameId===mainFrame&&(c.name==='PLA Browser Companion'||c.origin==='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea'))isolated=c.id;});await ax.send('Runtime.enable');
    await main.goto('https://chatgpt.com/c/'+A);await main.bringToFront();await waitFor(()=>isolated,'isolated content document');
    const worker=await waitFor(()=>ctx.serviceWorkers().find(w=>w.url().endsWith('/background.js')),'worker');
    const map=()=>worker.evaluate(async()=> (await chrome.storage.local.get({conversationBindings:{}})).conversationBindings);
    const seen=()=>worker.evaluate(()=>fixtureReceipts.slice());
    const run=async(expr)=>{const res=await ax.send('Runtime.evaluate',{expression:expr,contextId:isolated,awaitPromise:true,returnByValue:true});if(res.exceptionDetails)throw Error(res.exceptionDetails.text);return res.result.value;};
    const mount=(token,origin='https://web-sandbox.oaiusercontent.com',delay=0,owner=null)=>main.evaluate(({token,origin,delay,owner})=>{
      const f=document.createElement('iframe');f.src=origin+'/fixture';f.addEventListener('load',()=>setTimeout(()=>f.contentWindow?.postMessage({fixtureToken:token},origin),delay),{once:true});(owner?document.querySelector(owner):document.body).append(f);
    },{token,origin,delay,owner});
    await waitFor(()=>run('globalThis.__plaPairingDiagnostic?.().enabled'), 'pairing ready');
    await mount(tokenA,'https://example.invalid');await sleep(1800);assert.equal((await seen()).length,0);assert.deepEqual(await map(),{});
    await main.evaluate(()=>document.querySelectorAll('iframe').forEach(f=>f.remove()));
    const other=await ctx.newPage();await other.goto('https://chatgpt.com/');await other.bringToFront();
    // Headless Chrome may treat each document as visible. Replay visibility in
    // the fixture's actual extension world while another real tab is active.
    await run('Object.defineProperty(document,"hidden",{configurable:true,value:true});document.dispatchEvent(new Event("visibilitychange"));true');
    await mount(tokenA);await waitFor(async()=> (await map())[route(A)]?.proof===proofA,'valid receipt in background');
    assert.equal((await seen()).length,1);assert.equal(await worker.evaluate(async()=> (await chrome.tabs.query({active:true,currentWindow:true}))[0].url),'https://chatgpt.com/');
    const matched=await run(`chrome.runtime.sendMessage({op:'status',route:'${route(A)}',observeTools:true})`);assert.equal(matched.scope,'conversation');assert.equal(matched.match_method,'widget');assert.equal(matched.pending_tools,true);
    await mount(tokenB,'https://web-sandbox.oaiusercontent.com',2200);await sleep(300);await main.evaluate(id=>history.pushState({},'', '/c/'+id),B);await sleep(3000);
    assert.equal((await seen()).length,1);assert.equal((await map())[route(B)],undefined);
    const old=await run(`chrome.runtime.sendMessage({op:'status',route:'${route(A)}'})`);assert.equal(old.scope,'unmatched');assert.equal(old.latest_tool,null);
    await main.evaluate(()=>document.querySelectorAll('iframe').forEach(f=>f.remove()));
    await mount(conflict);await waitFor(async()=> (await seen()).length>=2,'conflicting proof checked');await sleep(300);assert.equal((await map())[route(B)],undefined);
    await main.evaluate(()=>document.querySelectorAll('iframe').forEach(f=>f.remove()));await mount(tokenB);await waitFor(async()=> (await map())[route(B)]?.proof===proofB,'new valid receipt in same SPA document');
    assert.equal((await map())[route(A)].proof,proofA);assert.equal((await run(`chrome.runtime.sendMessage({op:'status',route:'${route(B)}'})`)).scope,'conversation');
    const count=()=>run('globalThis.__plaTurnToolEvidence()');
    const finish=()=>run('globalThis.__plaTurnFinishEvidence(PlaDom.roleNode("user"))');
    const expectedFinish={calls:[callB2],noticeCount:1,notices:[{call_id:callB2,notice}]};
    assert.equal(await count(),0,'unanchored widget proves only conversation');
    await main.evaluate(()=>{document.querySelector('main').innerHTML='<div data-message-author-role="user" data-message-id="u1">Earlier task</div><div id="a1" data-message-author-role="assistant" data-message-id="a1">Earlier result</div><div data-message-author-role="user" data-message-id="u2">Current task</div><div id="a2" data-message-author-role="assistant" data-message-id="a2">Current result</div>';});
    const anchored=async(token,owner)=>{
      await mount(token,'https://web-sandbox.oaiusercontent.com',0,owner);
      await waitFor(()=>main.locator(owner+' iframe').last().contentFrame().locator('html').getAttribute('data-accepted').then(x=>x==='yes'),'anchored receipt accepted');
    };
    await anchored(tokenB,'#a1');assert.equal(await count(),0,'historical tool not attached to latest user');assert.equal(await finish(),null);
    await anchored(tokenB,'#a2');assert.equal(await count(),0,'same call cannot claim two turns');assert.equal(await finish(),null);
    await anchored(tokenB2,'#a2');assert.equal(await count(),1,'exact current user and assistant');assert.deepEqual(await finish(),expectedFinish);
    await anchored(tokenB2,'#a2');assert.equal(await count(),1,'duplicate receipt deduplicated');assert.deepEqual(await finish(),expectedFinish);
    await main.evaluate(()=>document.querySelector('#a2').removeAttribute('data-message-id'));
    assert.equal(await count(),0,'reused or unidentified assistant cannot publish evidence');assert.equal(await finish(),null);
    await main.evaluate(()=>document.querySelector('#a2').setAttribute('data-message-id','a2'));
    assert.equal(await count(),1,'same native message remains recognized');
    await main.evaluate(()=>{const a=document.querySelector('#a2'),other=document.querySelector('#a1');other.after(a);});
    assert.equal(await count(),0,'moved assistant cannot remain associated with the current user');assert.equal(await finish(),null);
    await main.evaluate(()=>document.querySelector('main').append(document.querySelector('#a2')));
    assert.equal(await count(),1);
    await main.evaluate(()=>{const n=document.createElement('div');n.hidden=true;n.id='hidden-user';n.dataset.messageAuthorRole='user';n.dataset.messageId='hidden-u';document.querySelector('#a2').before(n);});
    assert.equal(await count(),0,'a nearer hidden user cannot be skipped');assert.equal(await finish(),null);
    await main.evaluate(()=>document.querySelector('#hidden-user').remove());
    assert.equal(await count(),1);
    await main.bringToFront();
    await run('Object.defineProperty(document,"hidden",{configurable:true,value:false});document.dispatchEvent(new Event("visibilitychange"));true');
    const inline=async()=>{const tree=await ax.send('Accessibility.getFullAXTree');return tree.nodes.find(n=>!n.ignored&&n.role?.value==='button'&&n.name?.value?.startsWith('PLA '))?.name?.value||'';};
    await waitFor(async()=> (await inline()).includes('本轮已核验 1 次'),'verified count in native composer UI');
    await main.evaluate(()=>{const n=document.createElement('div');n.dataset.messageAuthorRole='user';n.dataset.messageId='u3';n.textContent='Next task';document.querySelector('main').append(n);});
    assert.equal(await count(),0,'next user does not inherit old calls');assert.equal(await finish(),null);
    await waitFor(async()=> {const s=await inline();return s.includes('当前会话')&&!s.includes('本轮已核验');},'next user clears visible count');
    const before=(await seen()).length;await main.evaluate(id=>{document.querySelectorAll('iframe').forEach(f=>f.remove());history.pushState({},'', '/c/'+id+'?temporary-chat=true');},C);await sleep(500);await mount(tokenA);await sleep(1500);assert.equal((await seen()).length,before);assert.equal((await map())[route(C)],undefined);
    assert.equal((await run(`chrome.runtime.sendMessage({op:'status',route:'${route(C)}'})`)).scope,'unmatched');
    console.log('PASS background widget receipt, no tab activation, exact document SPA, stale frame and wrong route refused, conflict rejected, temporary chat excluded, scoped pending tool projection, exact current turn, historical exclusion, cross-turn conflict, duplicate deduplication; Finish notice exact current turn, historical/moved/hidden/new user exclusion and duplicate deduplication');
  }finally{if(ctx)await ctx.close();fs.rmSync(profile,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
