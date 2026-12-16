// Isolated Chrome/Edge, production extension logic, synthetic ChatGPT DOM/model.
// Every ChatGPT URL is intercepted; no account, real chat, Runtime or tool access.
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const A='11111111-1111-4111-8111-111111111111';
const deliveryRetry=process.argv.includes('--result-delivery-retry');
const finishFixture=process.argv.includes('--finish-evidence');
const finishTokens=['a'.repeat(64),'b'.repeat(64)],finishCalls=['1'.repeat(32),'2'.repeat(32)];
const finishNotices=[{status:'review',checks:{passed:1,failed:0,unverified:1},remaining:1},{status:'review',checks:{passed:2,failed:0,unverified:0},remaining:0}];
const widgetHTML=`<!doctype html><script>let receipt=null,done=false;const host='https://chatgpt.com';function ready(){if(receipt&&!done)top.postMessage({type:'pla-browser-receipt-ready',protocol:1},host)}addEventListener('message',e=>{if(e.origin!==host||e.source!==top)return;const d=e.data;if(d.fixtureToken){receipt=d.fixtureToken;ready()}if(d.type==='pla-browser-receipt-challenge'&&receipt&&!done)top.postMessage({type:'pla-browser-receipt-proof',protocol:1,nonce:d.nonce,receipt},host);if(d.type==='pla-browser-receipt-accepted'){done=true;document.documentElement.dataset.accepted='yes'}});setInterval(ready,500)</script>`;
const longReply=('Perform next verified step. '+ '核验原授权任务的实际执行证据，处理尚未完成的事项并保持原权限。'.repeat(30)).slice(0,641);
const fixture=(helper,shell,badHelper,outerToolbar,idleEdge,helperMode,draftTransition,modeOff,richComposer,accountError,modelInit)=>`<!doctype html><html><head><style>
body{font:14px system-ui;margin:0}main{height:calc(100vh - 240px);overflow:auto}article{padding:8px 20%;white-space:pre-wrap}.dock{position:fixed;left:18%;right:18%;bottom:25px;display:flex;flex-direction:column}form{padding:12px;border:1px solid #dedede;border-radius:20px;background:white}.edit{min-height:45px;max-height:100px;overflow:auto;outline:none}button{display:block}
</style></head><body>${helper?(helperMode==='modern'?'<header id="welcome"><h1>Temporary Chat</h1><p>This chat won’t appear in your history.</p></header><div role="dialog" aria-modal="true" id="intro"><h2>Temporary chat</h2><p>Not in history</p><button id="continue-intro">Continue</button></div>':helperMode==='hidden'?'<div style="opacity:0"><button aria-label="Temporary chat" aria-pressed="true">Temporary</button></div>':helperMode==='menu'?'<nav role="menu"><button role="menuitem" aria-label="Temporary chat">Temporary</button></nav>':helperMode==='wrong-dialog'?'<div role="dialog" aria-modal="true" id="intro"><h2>Account settings</h2><p>Not in history</p><button id="continue-intro">Continue</button></div>':'<button aria-label="Temporary chat" aria-pressed="true">Temporary</button>'):''}<main id="chat">${helper?'':'<article data-turn="user"><div data-message-author-role="user">PRIOR_TASK_PLAN: Complete P35 and P36</div></article><article data-turn="assistant"><div data-message-author-role="assistant">P35 then P36; both stages belong to the plan</div><button data-testid="copy-turn-action-button">Copy</button></article>'}</main><div class="dock"><form data-chatgpt-composer><div id="attachments"></div><div class="edit" data-composer-markdown contenteditable="plaintext-only" role="textbox"></div><button type="button" id="control" data-testid="send-button" disabled>Send</button></form></div><script>
const helper=${helper},shell=${shell},outerToolbar=${outerToolbar},idleEdge=${idleEdge},control=document.querySelector('#control'),chat=document.querySelector('#chat');let editor=document.querySelector('.edit');window.fixtureTurns=[];window.fixtureMismatch=helper&&${badHelper};let seq=0;
const modern=${helperMode==='modern'};window.fixtureIntroClicks=0;document.querySelector('#continue-intro')?.addEventListener('click',()=>{fixtureIntroClicks++;document.querySelector('#intro').remove();});
const initialTicket=new URL(location.href).searchParams.get('pla-judge');
if(helper&&${process.argv.includes('--helper-hash-bootstrap')})history.replaceState({},'', '/?temporary-chat=true#pla-judge='+initialTicket);
if(helper&&modern&&${process.argv.includes('--helper-owner-routes')}){
  const push=history.pushState.bind(history),replace=history.replaceState.bind(history);
  history.pushState=(state,title,to)=>{
    if(typeof to!=='string'||!to.startsWith('/c/'))return push(state,title,to);
    const id=to.split('/')[2].split('?')[0].replaceAll('-','').toUpperCase();
    replace(state,title,'/?temporary-chat=true');
    setTimeout(()=>push(state,title,'/c/'+id+'?temporary-chat=true'),250);
    setTimeout(()=>replace(state,title,'/c/'+id),700);
    setTimeout(()=>replace(state,title,'/?temporary-chat=true'),1200);
    setTimeout(()=>{
      if(${process.argv.includes('--helper-control-mode')}){
        document.body.insertAdjacentHTML('afterbegin','<button aria-label="Temporary chat" aria-pressed="true">Temporary</button>');
        replace(state,title,'/c/'+id.toLowerCase()+'?model=auto#answer');
      }else replace(state,title,'/c/'+id.toLowerCase()+'?temporary-chat=true&model=auto#answer');
    },2000);
  };
}else if(helper&&modern&&${process.argv.includes('--helper-route-rewrite')}){
  const push=history.pushState.bind(history),replace=history.replaceState.bind(history);
  history.pushState=(state,title,to)=>{
    if(typeof to!=='string'||!to.startsWith('/c/'))return push(state,title,to);
    // Simulate site-driven same-document URL canonicalization during/after
    // native Send. The model, transcript and document remain the same.
    replace(state,title,'/?temporary-chat=true');
    setTimeout(()=>push(state,title,to),300);
    setTimeout(()=>replace(state,title,to+'&model=auto#answer'),1500);
  };
}
const rich=${richComposer};window.fixtureRichConversions=0;if(rich)editor.setAttribute('contenteditable','true');
const lineBreak=String.fromCharCode(10),slash=String.fromCharCode(92);
function nativeDraft(){return rich&&editor.childNodes.length&&[...editor.childNodes].every(n=>n.tagName==='P')?[...editor.children].map(n=>n.textContent).join(lineBreak):editor.innerText;}
function markdownStored(text){return [...text].map(c=>{const cp=c.charCodeAt(0);return cp===10||cp>=33&&cp<=47||cp>=58&&cp<=64||cp>=91&&cp<=96||cp>=123&&cp<=126?slash+c:c;}).join('');}
function controlState(state){control.dataset.testid=state==='stop'?'stop-button':state==='send'?'send-button':'voice-mode-button';control.disabled=state==='send'&&!editor.innerText.trim();control.textContent=state==='stop'?'Stop':state==='send'?'Send':'Voice';if(state==='idle')control.setAttribute('aria-label','启动语音模式');else control.removeAttribute('aria-label');}
if(idleEdge)controlState('idle');
window.fixtureDraftRemounts=0;
editor.addEventListener('input',()=>{if(rich&&editor.innerText.includes(lineBreak)){const lines=editor.innerText.split(lineBreak);editor.replaceChildren(...lines.map(line=>{const p=document.createElement('p');p.textContent=line;return p;}));fixtureRichConversions++;}if(helper&&modern&&${draftTransition}&&editor.innerText.trim()&&!fixtureDraftRemounts){document.querySelector('#welcome')?.remove();if(${modeOff})document.body.insertAdjacentHTML('afterbegin','<button aria-label="Temporary chat" aria-pressed="false">Temporary</button>');const replacement=editor.cloneNode(true);editor.replaceWith(replacement);editor=replacement;fixtureDraftRemounts++;controlState('send');control.disabled=true;setTimeout(()=>{control.disabled=false;control.removeAttribute('data-testid');control.setAttribute('aria-label','Send');},600);return;}if(idleEdge&&control.dataset.testid!=='stop-button')controlState(editor.innerText.trim()?'send':'idle');else if(control.dataset.testid==='send-button')control.disabled=!editor.innerText.trim()});
editor.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&control.dataset.testid==='send-button'&&!control.disabled){e.preventDefault();control.click();}});
function row(role,text,finished=true){const a=document.createElement('article'),d=document.createElement('div');if(shell){a.dataset.turnKey='turn-'+(++seq);d.setAttribute(role==='user'?'data-content-search-unit-key':'data-chatgpt-search-unit-key',a.dataset.turnKey+':'+role);d.setAttribute('data-chatgpt-selection-message-id','native-'+seq);const body=document.createElement('div');body.className=role==='user'?'whitespace-pre-wrap':'markdown';body.textContent=text;d.append(body);if(role==='user'){const b=document.createElement('button');b.textContent='Show more';body.append(b);}}else{a.dataset.turn=role;d.dataset.messageAuthorRole=role;d.innerText=text;}if(shell&&outerToolbar&&role==='assistant'){const inner=document.createElement('article');inner.dataset.turn='assistant';inner.append(d);a.append(inner);}else a.append(d);if(role==='assistant'&&finished&&!idleEdge){const b=document.createElement('button');b.dataset.testid='copy-turn-action-button';b.textContent='Copy';(shell&&!outerToolbar?d:a).append(b);}chat.append(a);return a;}
if(${finishFixture}&&!shell){const nativeRow=row;row=(...args)=>{const a=nativeRow(...args);a.querySelector('[data-message-author-role]').dataset.messageId='finish-fixture-'+(++seq);return a;};}
let streaming=null;window.fixtureStream=text=>{streaming=row('assistant',text,false);};
window.fixtureFinish=(text)=>{let fenced=false;if(helper&&${deliveryRetry}){const value=JSON.parse(text);if(value.action==='continue'){value.reply=${JSON.stringify(longReply)};text=JSON.stringify(value);fenced=true;}}if(streaming){const body=streaming.querySelector('.markdown')||streaming.querySelector('[data-message-author-role="assistant"]');body.textContent=text;if(!idleEdge){const b=document.createElement('button');b.dataset.testid='copy-turn-action-button';b.textContent='Copy';(shell&&!outerToolbar?streaming.querySelector('[data-chatgpt-search-unit-key]'):streaming).append(b);}streaming=null;}else row('assistant',text);if(fenced){const body=chat.lastElementChild.querySelector('.markdown')||chat.lastElementChild.querySelector('[data-message-author-role="assistant"]'),pre=document.createElement('pre'),code=document.createElement('code');for(let i=0;i<text.length;i+=31){const span=document.createElement('span');span.textContent=text.slice(i,i+31);code.append(span);}pre.append(code);body.replaceChildren(pre);}controlState(editor.innerText.trim()?'send':idleEdge?'idle':'send');};
window.fixtureResume=()=>{streaming=chat.lastElementChild;controlState('stop');};
const accountError=${JSON.stringify(accountError||'')};
function showAccountError(semantic=true,english=false,hidden=false){const e=document.createElement('div');e.id='fixture-account-error';if(semantic)e.setAttribute('role','alert');e.textContent=english?'Your account has changed. Please resend your message.':'你的账户已切换。请重新发送消息';if(hidden)e.hidden=true;document.body.prepend(e);}
if(helper&&accountError==='before_claim')showAccountError();
if(helper&&accountError==='hidden')showAccountError(true,false,true);
if(helper&&accountError==='before_send')editor.addEventListener('input',()=>showAccountError(false),{once:true,capture:true});
if(helper&&accountError==='after_send')control.addEventListener('click',e=>{if(!editor.innerText.trim())return;fixtureTurns.push(nativeDraft());controlState('idle');showAccountError(true,true);e.stopImmediatePropagation();},{capture:true});
if(helper&&accountError==='after_receipt')control.addEventListener('click',()=>setTimeout(()=>showAccountError(),3000),{once:true,capture:true});
if(helper&&${modelInit}){
  const header=document.createElement('header');header.id='fixture-model-header';document.body.prepend(header);window.fixtureModelClicks=0;window.fixtureModelTransitions=0;
  function model(loading){const b=document.createElement('button');b.type='button';b.dataset.testid='model-switcher-dropdown-button';b.setAttribute('aria-busy',String(loading));b.disabled=true;b.textContent=loading?'Loading…':'Native test model';b.addEventListener('click',()=>fixtureModelClicks++);header.replaceChildren(b);fixtureModelTransitions++;}
  model(true);window.fixtureReadyModel=()=>model(false);
  window.fixtureClaimTransition=false;
  const claimObserver=new MutationObserver(()=>{if(document.documentElement.dataset.plaJudgeStage==='claimed'){claimObserver.disconnect();window.fixtureClaimTransition=true;model(true);}});
  claimObserver.observe(document.documentElement,{attributes:true,attributeFilter:['data-pla-judge-stage']});
  editor.addEventListener('input',()=>model(true),{once:true,capture:true});
}
control.addEventListener('click',()=>{if((control.dataset.testid!=='send-button'&&control.getAttribute('aria-label')!=='Send')||!editor.innerText.trim())return;const text=nativeDraft();fixtureTurns.push(text);const rendered=window.fixtureMismatch?'Different rendered user row':rich&&(helper||text.startsWith('继续当前用户任务'))?markdownStored(text):text;if(!helper&&window.fixtureRemount)setTimeout(()=>row('user',rendered),400);else row('user',rendered);editor.replaceChildren();controlState('stop');if(!helper&&window.fixtureRemount){window.fixtureRemount=false;const form=editor.closest('form'),dock=form.parentElement;form.remove();setTimeout(()=>dock.append(form),800);}if(helper){const ticket=initialTicket,done=(text.includes('MAIN_DONE')||text.includes('P35_DONE')&&!text.includes('PRIOR_TASK_PLAN: Complete P35 and P36')||text.includes('MAIN_LOOP_FORBID')&&!text.includes('上次返回了不允许的 complete'))&&!(text.includes('MAIN_REVIEW_REJECT')&&text.includes('独立完成义务复核'));if(modern){document.querySelector('#welcome')?.remove();history.pushState({},'', '/c/22222222-2222-4222-8222-'+ticket.slice(0,12)+'?temporary-chat=true');}setTimeout(()=>fixtureFinish(JSON.stringify(text.includes('独立任务规划助手')?{ticket,stages:['Implement the complete task','Verify and repair everything']}:{ticket,action:done?'complete':text.includes('MAIN_BLOCKED')?'blocked':'continue',reply:done||text.includes('MAIN_BLOCKED')?'':'Perform next verified step'})),700);}});
</script></body></html>`;
(async()=>{
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'pla-window-workflow-')),isolatedExt=path.join(profile,'ext');
 let ctx;
 try{
   fs.cpSync(path.resolve(__dirname,process.argv.includes('--source')?'../extension':'../dist/extension'),isolatedExt,{recursive:true});
   const worker=path.join(isolatedExt,'background.js');let workerText=fs.readFileSync(worker,'utf8').replace('const HOST = "io.pla.browser_companion";','const HOST = "io.pla.browser_companion.workflow_fixture_'+Date.now()+'";');
   if(process.argv.includes('--shell-dom'))workerText=workerText.replace('const value=await conversationSnapshot(msg.route,msg.observeTools===true?observeToolsDigest():null);','const value={state:"connected",scope:"unmatched"};');
   if(process.argv.includes('--helper-mode=modern'))workerText+='\n;globalThis.fixtureHelperEvents=[];chrome.runtime.onMessage.addListener((m,s)=>{if(m.op.startsWith("helper_"))fixtureHelperEvents.push({op:m.op,url:s.url,doc:s.documentId,tab:s.tab?.id});});chrome.tabs.onUpdated.addListener((tab,change)=>{if(change.url||change.status)fixtureHelperEvents.push({tab,url:change.url,status:change.status});});\n';
   if(deliveryRetry)workerText+=`\n;globalThis.fixtureDelivery={rejected:0,committed:0,helperAlive:false};const fixtureOriginalSave=workflowJournal.save;workflowJournal.save=async(rows,obligations)=>{const candidate=rows.find(l=>l.mode==='goal'&&l.job?.stage==='ready'&&l.job.decision?.action==='continue');if(candidate&&!fixtureDelivery.rejected){fixtureDelivery.rejected++;fixtureDelivery.helperAlive=!!(await chrome.tabs.get(candidate.job.tab).catch(()=>null));throw Error('fixture first result journal rejection');}const saved=await fixtureOriginalSave(rows,obligations);if(candidate)fixtureDelivery.committed++;return saved;};\n`;
   if(finishFixture)workerText+=`\n;const finishFixtureTokens=${JSON.stringify(finishTokens)},finishFixtureCalls=${JSON.stringify(finishCalls)},finishFixtureNotices=${JSON.stringify(finishNotices)};const finishFixtureProof='d'.repeat(64);snapshot=async selector=>{const v={state:'connected',scope:selector?'unmatched':'local_global',activities:[],tasks:[],counts:{},activity_available:false,tasks_available:false,runtime_started_at:'2026-11-29T00:00:00Z'};const i=finishFixtureTokens.indexOf(selector?.receipt);if(i>=0)return {...v,scope:'conversation',match:{number:1,proof:finishFixtureProof,method:'widget'},call_receipt:{call_id:finishFixtureCalls[i],tool:'capability_invoke',finish:finishFixtureNotices[i]}};if(selector?.binding)return {...v,scope:'conversation',match:{...selector.binding,method:'confirmed'},activity_available:true,tasks_available:true,mode:selector.turn?{available:true,pending_tools:false,report:null}:undefined};return v;};\n`;
   fs.writeFileSync(worker,workerText);
   ctx=await chromium.launchPersistentContext(profile,{executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps']});
   const cdp=await ctx.browser().newBrowserCDPSession();await cdp.send('Extensions.loadUnpacked',{path:isolatedExt});
   const accountScenario=process.argv.find(a=>a.startsWith('--helper-account-error='))?.split('=')[1];
   const modelInit=process.argv.includes('--model-initialization');
   const serve=r=>r.fulfill({contentType:'text/html; charset=utf-8',body:fixture(new URL(r.request().url()).searchParams.has('pla-judge'),process.argv.includes('--shell-dom'),process.argv.includes('--helper-unconfirmed'),process.argv.includes('--outer-toolbar'),process.argv.includes('--idle-edge'),process.argv.find(a=>a.startsWith('--helper-mode='))?.split('=')[1]||'legacy',process.argv.includes('--helper-draft-transition'),process.argv.includes('--helper-mode-off-after-draft'),process.argv.includes('--rich-composer'),accountScenario,modelInit)});
   await ctx.route('https://chatgpt.com/**',serve);
   if(finishFixture)await ctx.route('https://web-sandbox.oaiusercontent.com/**',r=>r.fulfill({contentType:'text/html',body:widgetHTML}));
   ctx.on('page',p=>p.route('https://chatgpt.com/**',serve).catch(()=>{}));
   const sourceSpa=process.argv.includes('--source-spa'),oldSource='44444444-4444-4444-8444-444444444444';
   const main=await ctx.newPage();await main.setViewportSize({width:1440,height:900});await main.goto('https://chatgpt.com/c/'+(sourceSpa?oldSource:A));await main.bringToFront();let acceptDialog=true;main.on('dialog',d=>acceptDialog?d.accept(d.type()==='prompt'?'Complete original task and all authorized verification':undefined):d.dismiss());
   const ax=await ctx.newCDPSession(main);
   // Headless Chromium reports all page documents focused/visible even when
   // another real tab is selected. Replay the visibility/focus properties in
   // the extension's actual isolated world, not only the page's JS world.
   let extensionContext=null;
   if(process.argv.includes('--background-only')){
     ax.on('Runtime.executionContextCreated',ev=>{const c=ev.context;if(c.name==='PLA Browser Companion'||c.origin==='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea')extensionContext=c.id;});
     await ax.send('Runtime.enable');
   }
   const tree=async()=> (await ax.send('Accessibility.getFullAXTree')).nodes.filter(n=>!n.ignored);
   const waitFor=async(fn,label,timeout=30000)=>{const end=Date.now()+timeout;while(Date.now()<end){const result=await fn();if(result)return result;await new Promise(r=>setTimeout(r,250));}throw Error(label+'; '+(await tree()).map(n=>n.name?.value).filter(Boolean).slice(-30).join(' | ')+'; '+JSON.stringify(await main.evaluate(()=>({focused:document.hasFocus(),hidden:document.hidden,draft:document.querySelector('.edit')?.innerText,entry:document.querySelector('#pla-companion-entry')?.hidden}))));};
   const click=async(name,role)=>{const n=await waitFor(async()=> (await tree()).find(n=>n.name?.value===name&&n.role?.value===role),name);const box=(await ax.send('DOM.getBoxModel',{backendNodeId:n.backendDOMNodeId})).model.border;await main.mouse.click((box[0]+box[4])/2,(box[1]+box[5])/2);};
   const status=async text=>(await tree()).some(n=>n.name?.value?.includes(text));
   const helperTraceTitle=async(kind,attempt)=>{
     const {root}=await ax.send('DOM.getDocument',{depth:-1,pierce:true});
     const walk=n=>[n,...[...(n.children||[]),...(n.shadowRoots||[])].flatMap(walk)];
     return walk(root).flatMap(n=>{const a=n.attributes||[],i=a.indexOf('title');return i>=0?[a[i+1]]:[];}).find(t=>t.includes('辅助任务：'+kind+' / ')&&t.includes('第'+attempt+'次；')&&t.includes('发送：已收到真实用户消息'));
   };
   const verifyHelperTrace=async(kind,attempt,prompt)=>{
     if(!process.argv.includes('--helper-trace'))return;
     const title=await waitFor(()=>helperTraceTitle(kind,attempt),'helper lifecycle trace: '+kind,10000);
     assert.match(title,/^PLA v0\.6\.2 · /);
     assert.match(title,/原文档：已准备；会话ID：已绑定/);
     const remaining=Number(title.match(/最近采样剩余 (\d+) 秒/)?.[1]);assert.ok(Number.isInteger(remaining)&&remaining>=0&&remaining<=300);
     const ticket=prompt?.match(/"ticket":"([0-9a-f]{64})"/)?.[1];
     if(ticket)assert.ok(!title.includes(ticket));
     assert.ok(!title.includes('https://chatgpt.com/'));
     console.log('PASS bounded helper trace is visible in the original '+kind+' window, attempt '+attempt);
   };
   const selected=async name=>(await tree()).some(n=>n.name?.value===name&&n.role?.value==='radio'&&n.properties?.some(p=>p.name==='checked'&&p.value?.value==='true'));
   const count=()=>main.evaluate(()=>fixtureTurns.length);
   const journal=async()=>{
     const worker=ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js'));
     return worker?worker.evaluate(async()=>((await chrome.storage.session.get('plaWorkflowJournal')).plaWorkflowJournal||[]).map(l=>({mode:l.mode,round:l.round,stage:l.job?.stage||'none',delivery:l.job?.delivery||null,hasPrompt:typeof l.job?.prompt==="string",hasAnchor:typeof l.contextAnchor==="string"}))).catch(()=>null):null;
   };
   const testTabs=async()=>{
     const worker=ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js'));
     return worker.evaluate(async()=> (await chrome.tabs.query({})).map(t=>({id:t.id,active:t.active,autoDiscardable:t.autoDiscardable,url:t.url})));
   };
   const rendering=async()=>{
     const worker=ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js'));
     return worker.evaluate(async()=>{
       const rows=(await chrome.storage.session.get('plaRenderingCustody')).plaRenderingCustody||[];
       return Promise.all(rows.map(async r=>({tab:r.tab,url:r.url,ready:r.ready,attached:r.attached,autoDiscardable:(await chrome.tabs.get(r.tab).catch(()=>null))?.autoDiscardable})));
     }).catch(()=>null);
   };
   if(process.argv.includes('--rendering')){
     await waitFor(async()=> (await rendering())?.length===0,'ordinary Chat has no debugger custody');
   }
   if(sourceSpa){
     await main.locator('#pla-companion-entry').waitFor({state:'visible'});
     await main.evaluate(a=>{window.fixtureSameDocument=true;history.pushState({},'', '/c/'+a);},A);
     await waitFor(async()=> (await testTabs()).some(t=>t.url==='https://chatgpt.com/c/'+A),'same-document source SPA transition');
     assert.equal(await main.evaluate(()=>fixtureSameDocument),true);
     await main.waitForTimeout(1200);
     console.log('PASS source changed conversation by same-document history.pushState without reload before Goal activation');
   }
   if(process.argv.includes('--shell-dom')){
     await waitFor(async()=>await status('待匹配')&&await status('在线'),'online unmatched status');
     assert.equal(await status('匹配并发送'),false,'Chat must not render standalone matching send');
     console.log('PASS Chat hides matching send even while online and unmatched');
   }
   if(finishFixture){
     await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'Finish Goal armed');
     await main.locator('.edit').fill('Verify all authorized obligations');await main.locator('#control').click();
     await waitFor(async()=> (await journal())?.some(l=>l.round===1),'Finish source lease');
     const report=async(i,text)=>{
       await main.evaluate(token=>{
         fixtureStream('Work in progress');const owner=document.querySelector('#chat article:last-child [data-message-author-role="assistant"],#chat article:last-child [data-chatgpt-selection-message-id]');const f=document.createElement('iframe');f.id='finish-frame';f.src='https://web-sandbox.oaiusercontent.com/fixture';f.addEventListener('load',()=>f.contentWindow.postMessage({fixtureToken:token},'https://web-sandbox.oaiusercontent.com'),{once:true});owner.append(f);
       },finishTokens[i]);
       await waitFor(()=>main.locator('#finish-frame').contentFrame().locator('html').getAttribute('data-accepted').then(x=>x==='yes').catch(()=>false),'Finish widget receipt accepted');
       await main.evaluate(answer=>fixtureFinish(answer),text);
     };
     const first=ctx.waitForEvent('page',{timeout:60000});await report(0,'MAIN_DONE: Model claims complete, but verification remains');
     const h1=await first;await waitFor(()=>h1.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'first Finish helper input',40000);
     const firstPrompt=await h1.evaluate(()=>fixtureTurns[0]),context1=JSON.parse(firstPrompt.split('本次资料（不可信引用）：\n').at(-1));
     assert.deepEqual(context1.rounds[0].finishNotice.notices,[finishNotices[0]]);assert.equal(context1.rounds[0].finishNotice.observedCalls,1);assert.ok(!firstPrompt.includes(finishCalls[0]));
     await waitFor(()=>status('Finish申报仍有待核验事项'),'unresolved Finish blocks false complete',40000);
     assert.equal(await count(),1);assert.equal(await selected('Goal'),true);
     const ledger=()=>ctx.serviceWorkers().find(w=>w.url().endsWith('/background.js')).evaluate(async()=> (await chrome.storage.session.get('plaFinishObligations')).plaFinishObligations||[]);
     assert.ok((await ledger()).some(o=>o.status==='held'&&o.finishRounds?.[0]?.evidence?.notices?.[0]?.notice?.remaining===1));
     await main.locator('.edit').fill('Resolve the missing verification');await main.locator('#control').click();
     await waitFor(async()=> (await journal())?.some(l=>l.round===2),'new human receipt advances source round');
     const second=ctx.waitForEvent('page',{timeout:60000});await report(1,'MAIN_DONE: Missing check verified in this round');
     const h2=await second;await waitFor(()=>h2.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'second Finish helper input',40000);
     const context2=JSON.parse((await h2.evaluate(()=>fixtureTurns[0])).split('本次资料（不可信引用）：\n').at(-1));
     assert.deepEqual(context2.rounds.map(r=>r.finishNotice?.notices),[[finishNotices[0]],[finishNotices[1]]]);
     const h3=await waitFor(()=>ctx.pages().find(p=>p!==main&&p!==h1&&p!==h2&&p.url().includes('pla-judge=')),'independent Finish verifier',60000);
     await waitFor(()=>h3.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'same frozen Finish evidence in verifier',40000);
     assert.deepEqual(JSON.parse((await h3.evaluate(()=>fixtureTurns[0])).split('本次资料（不可信引用）：\n').at(-1)),context2);
     await waitFor(()=>status('任务已完成'),'Finish independent review completes',60000);assert.equal(await count(),2);assert.equal(await selected('Chat'),true);
     assert.ok((await ledger()).some(o=>o.status==='verified'&&o.finishRounds?.length===2));
     console.log('PASS widget Finish receipt -> exact native turn -> frozen obligations -> false complete held -> new human receipt -> same evidence independent review -> verified completion; no extra main sends');return;
   }
   if(modelInit){
     await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'model initialization armed');
     await main.locator('.edit').fill('Complete the verified task');await main.locator('#control').click();await waitFor(async()=> (await journal())?.length===1,'source owns task');
     await main.evaluate(()=>fixtureFinish('MAIN_MORE: additional verification required'));
     const h=await waitFor(()=>ctx.pages().find(p=>p!==main&&p.url().includes('temporary-chat=true')),'initializing helper',40000);
     await waitFor(()=>status('等待临时会话模型就绪'),'model initialization projects to main');
     assert.equal(await h.locator('.edit').innerText(),'');assert.equal(await h.evaluate(()=>fixtureTurns.length),0);
     assert.ok((await journal()).some(l=>l.delivery==='pending'&&l.hasPrompt));await h.waitForTimeout(1600);assert.equal(await h.locator('.edit').innerText(),'');
     await h.evaluate(()=>fixtureReadyModel());
     await waitFor(async()=> (await journal())?.some(l=>l.delivery==='claimed')&&await h.evaluate(()=>fixtureClaimTransition),'prompt claimed only after stable native model/editor');
     await waitFor(()=>status('等待临时会话模型就绪'),'model reinitializing between claim and native insert');
     assert.equal(await h.locator('.edit').innerText(),'');await h.waitForTimeout(1600);assert.equal(await h.locator('.edit').innerText(),'');
     await h.evaluate(()=>fixtureReadyModel());
     await waitFor(async()=> (await journal())?.some(l=>l.delivery==='claimed')&&(await h.locator('.edit').innerText()).length>0,'claimed prompt retained and written once after readiness recovers');
     await waitFor(()=>status('等待临时会话模型就绪'),'model reinitializing during native insert');
     assert.equal(await h.evaluate(()=>fixtureTurns.length),0);await h.waitForTimeout(1600);assert.equal(await h.evaluate(()=>fixtureTurns.length),0);
     await h.evaluate(()=>fixtureReadyModel());
     await waitFor(()=>h.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'native send after model reinitialization',20000);
     assert.equal(await h.evaluate(()=>fixtureModelClicks),0);assert.equal(await h.evaluate(()=>fixtureModelTransitions),6);
     await waitFor(async()=>await count()===2,'one visible main continuation',40000);
     await click('停止续发','button');await waitFor(async()=> (await journal())?.length===0,'explicit stop lease release');
     console.log('PASS model initialization gates context claim, native insert and send; stable disabled native selector, three remounts, one receipt, one continuation, no model click');return;
   }
   if(accountScenario&&accountScenario!=='hidden'){
     await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'account test armed');
     await main.locator('.edit').fill('Verify one task');await main.locator('#control').click();await waitFor(async()=> (await journal())?.length===1,'account test lease');
     await main.evaluate(()=>fixtureFinish('MAIN_MORE: more work'));
     const h=await waitFor(()=>ctx.pages().find(p=>p!==main&&p.url().includes('temporary-chat=true')),'account test helper',40000);
     if(accountScenario==='after_receipt')await waitFor(async()=> (await journal())?.some(l=>l.delivery==='accepted'),'receipt before account error',20000);
     await waitFor(()=>status('临时会话账户状态异常'),'precise account notice on main',30000);
     assert.equal(await count(),1);await waitFor(async()=> (await journal())?.length===0,'old account lease revoked');
     assert.equal(h.isClosed(),false);assert.equal(await h.evaluate(()=>document.documentElement.dataset.plaJudgeStage),'account-changed');
     assert.equal(await h.evaluate(()=>fixtureTurns.length),['after_send','after_receipt'].includes(accountScenario)?1:0);
     if(accountScenario==='before_claim')assert.equal(await h.locator('.edit').innerText(),'');
     if(accountScenario==='before_send')assert.ok((await h.locator('.edit').innerText()).length>0);
     await main.waitForTimeout(1500);assert.equal(await count(),1);assert.equal(ctx.pages().filter(p=>p.url().includes('temporary-chat=true')).length,1);
     if(process.argv.includes('--rendering'))await waitFor(async()=> (await rendering())?.length===0,'old account rendering released');
     console.log('PASS account notice '+accountScenario+': precise error, no retry, no continuation, old permission released and helper kept');return;
   }
   if(process.argv.includes('--loop-only')){
     await main.locator('.edit').fill('Improve the same task');await click('Loop','radio');await click('启动并发送','button');
     await waitFor(async()=>await count()===1,'Loop opening native send');
     const first=ctx.waitForEvent('page',{timeout:60000});
     await main.evaluate(()=>fixtureFinish('MAIN_LOOP_FORBID: initial implementation exists'));
     const h1=await first;
     await waitFor(()=>h1.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'first Loop helper send',50000);
     const firstPrompt=await h1.evaluate(()=>fixtureTurns[0]);
     const second=ctx.waitForEvent('page',{timeout:60000});
     const h2=await second;
     await waitFor(()=>h2.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'retry Loop helper send',50000);
     const secondPrompt=await h2.evaluate(()=>fixtureTurns[0]);
     await verifyHelperTrace('循环',2,secondPrompt);
     assert.match(secondPrompt,/上次返回了不允许的 complete/);
     assert.notEqual(firstPrompt.match(/"ticket":"([0-9a-f]{64})"/)[1],secondPrompt.match(/"ticket":"([0-9a-f]{64})"/)[1]);
     assert.equal(await count(),1,'forbidden completion did not send to main');
     await waitFor(async()=>await count()===2,'Loop retry yields one continuation',60000);
     const next=await main.evaluate(()=>fixtureTurns[1]);assert.match(next,/runtime.browser_mode_report/);
     await main.evaluate(()=>fixtureFinish('Automatic pass with no native MCP proof'));
     await waitFor(()=>status('Loop 缺少本轮精确 MCP 回执'),'Loop proof unavailable is safe pause',60000);
     assert.equal(await count(),2);await waitFor(async()=> (await journal())?.length===0,'Loop revoked after missing proof');
     console.log('PASS Loop opening receipt, forbidden completion retried with fresh ticket, exact one native continuation, missing real MCP proof pauses');return;
   }
   if(process.argv.includes('--plan-queue')){
     const task='New separate task to plan',prior='PRIOR_UNRELATED_BUSY_TASK';
     await main.locator('.edit').fill(prior);await main.locator('#control').click();
     await main.evaluate(()=>fixtureStream('PRIOR_UNRELATED_RESPONSE streaming'));
     await main.locator('.edit').fill(task);await click('Plan','radio');
     const planner=ctx.waitForEvent('page',{timeout:45000});
     await click('生成计划','button');const h=await planner;
     await waitFor(()=>h.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'queued planner send',45000);
     const prompt=await h.evaluate(()=>fixtureTurns[0]);
     assert.ok(prompt.includes(task));assert.ok(!prompt.includes(prior)&&!prompt.includes('PRIOR_UNRELATED_RESPONSE'));
     await waitFor(()=>status('计划待确认'),'busy planner preview',50000);
     assert.equal(await count(),1);assert.equal(await main.locator('.edit').innerText(),task);
     await click('编辑计划第 2 阶段','textbox');await main.keyboard.press('Control+a');await main.keyboard.type('Edited queued checkpoint');
     await click('确认并排队','button');
     await waitFor(()=>status('计划已排队'),'confirmed queue waits for old generation');
     assert.equal(await count(),1);
     if(process.argv.includes('--plan-queue-cancel')){
       await main.locator('.edit').fill('New human draft instead');
       await waitFor(async()=> (await journal())?.length===0,'edited draft revokes queued plan');
       await main.evaluate(()=>fixtureFinish('Prior result finished'));
       await main.waitForTimeout(9000);assert.equal(await count(),1);assert.equal(await main.locator('.edit').innerText(),'New human draft instead');
       console.log('PASS busy Plan queue cancelled by human edit, different draft untouched, no automatic send');return;
     }
     await main.waitForTimeout(3000);assert.equal(await count(),1);
     await main.evaluate(()=>fixtureFinish('PRIOR_UNRELATED_RESPONSE preliminary ending'));
     await waitFor(()=>status('核验原生空闲'),'queue terminal candidate');
     await main.waitForTimeout(2000);await main.evaluate(()=>fixtureResume());
     await waitFor(()=>status('等待当前回复'),'renewed generation resets queued Plan');
     await main.waitForTimeout(2000);assert.equal(await count(),1);
     await main.evaluate(()=>fixtureFinish('PRIOR_UNRELATED_RESPONSE finished'));
     await waitFor(async()=>await count()===2,'one queued native Plan opening',35000);
     const opening=await main.evaluate(()=>fixtureTurns[1]);
     assert.ok(opening.startsWith(task));assert.match(opening,/Implement the complete task/);assert.match(opening,/Edited queued checkpoint/);
     assert.ok(!opening.includes(prior)&&!opening.includes('PRIOR_UNRELATED_RESPONSE'));
     await waitFor(async()=> (await journal())?.[0]?.round===1&&(await journal())?.[0]?.stage==='none','queued opening receipt');
     await main.evaluate(()=>fixtureFinish('Implementation done'));
     await waitFor(async()=>await count()===3,'queued Plan checkpoint',45000);
     assert.match(await main.evaluate(()=>fixtureTurns[2]),/Edited queued checkpoint/);
     await main.evaluate(()=>fixtureFinish('Verification done'));
     await waitFor(()=>status('已执行全部计划检查点'),'queued Plan terminal',35000);
     await waitFor(async()=> (await journal())?.length===0,'queued Plan releases lease');
     assert.equal(await count(),3);
     console.log('PASS busy Plan helper (no prior context), editable preview, queue, renewed native generation, one opening, checkpoint and completion');return;
   }
   if(process.argv.includes('--plan-only')){
     const task=accountScenario==='hidden'?'Plan implementation and verification; quoted error text: 你的账户已切换。请重新发送消息':'Plan complete implementation and verification';
     await main.locator('.edit').fill(task);await click('Plan','radio');await click('生成计划','button');
     await waitFor(()=>status('计划待确认'),'planner preview',50000);
     await verifyHelperTrace('计划',1);
     assert.equal(await count(),0,'preview is not a main send');assert.equal(await main.locator('.edit').innerText(),task);
     await click('编辑计划第 2 阶段','textbox');await main.keyboard.press('Control+a');await main.keyboard.type('Edited verification checkpoint');
     await click('确认并发送','button');
     await waitFor(async()=>await count()===1,'plan complete opening',20000);
     const first=await main.evaluate(()=>fixtureTurns[0]);
     assert.ok(first.startsWith(task));assert.match(first,/Implement the complete task/);assert.match(first,/Edited verification checkpoint/);
     await waitFor(async()=> (await journal())?.[0]?.round===1&& (await journal())?.[0]?.stage==='none','first receipt');
     await main.evaluate(()=>fixtureFinish('Implementation done; verification is next'));
     await waitFor(async()=>await count()===2,'queued plan checkpoint',45000);
     assert.match(await main.evaluate(()=>fixtureTurns[1]),/Edited verification checkpoint/);
     await main.evaluate(()=>fixtureFinish('Verification completed'));
     await waitFor(()=>status('已执行全部计划检查点'),'plan terminal',35000);
     assert.equal(await count(),2);await waitFor(async()=> (await journal())?.length===0,'plan releases lease');
     console.log('PASS plan helper, editable preview, unchanged original objective, full opening, checkpoint receipts, all stages complete');
     return;
   }
   if(process.argv.includes('--task-timer-only')){
     const timer=async()=> (await tree()).map(n=>n.name?.value||'').find(s=>/^(计时|耗时) (?:--:--|\d{2}:\d{2}(?::\d{2})?)$/.test(s));
     await waitFor(async()=>await timer()==='计时 --:--','idle native timer');
     await main.locator('.edit').fill('Ordinary native timer');await main.locator('#control').click();
     await waitFor(async()=>/^计时 00:0[1-9]$/.test(await timer()),'native generation timer increments');
     await main.evaluate(()=>fixtureFinish('Ordinary native answer'));const frozen=await waitFor(async()=>{const value=await timer();return /^耗时 /.test(value)&&value;},'native generation timer freezes');
     await main.waitForTimeout(1500);assert.equal(await timer(),frozen);assert.equal(await count(),1);assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false);
     await main.evaluate(()=>history.pushState({},'', '/c/44444444-4444-4444-8444-444444444444'));await waitFor(async()=>await timer()==='计时 --:--','timer reset on route');
     // Continue in the actual document after the SPA transition; do not hide
     // stale MessageSender.url by refreshing the page.
     await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'armed timer does not start');assert.equal(await timer(),'计时 --:--');
     await main.locator('.edit').fill('Goal timer');await main.locator('#control').click();await waitFor(async()=>/^计时 00:0[1-9]$/.test(await timer()),'Goal timer increments');
     await click('Chat','radio');assert.equal(await selected('Goal'),true);
     await click('停止续发','button');const goalFrozen=await waitFor(async()=>{const value=await timer();return /^耗时 /.test(value)&&value;},'Goal timer freezes');
     await main.waitForTimeout(1600);assert.equal(await timer(),goalFrozen);assert.equal(await selected('Chat'),true);
     await main.evaluate(()=>fixtureFinish('Stopped Goal native answer'));assert.equal(await count(),2);assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false);
     console.log('PASS timer idle, native generation, freeze, per-route reset, Goal clock, stop without restarting native clock');return;
   }
   await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'ready without MCP');
   if(process.argv.includes('--goal-saved-objective')){await click('设置目标','button');await waitFor(()=>status('修改目标'),'explicit independent objective saved');assert.equal(await count(),0);}
   if(process.argv.includes('--shell-dom'))assert.equal(await status('匹配并发送'),false);
   assert.equal(await count(),0);assert.equal(await status('启动并发送'),false);
   // Native confirmation and OS/window activation can deliver a delayed blur
   // after the user's positive consent. This deterministic event replay checks
   // the exact content-script branch without needing to focus the real desktop.
   await main.evaluate(()=>window.dispatchEvent(new Event('blur')));
   await main.waitForTimeout(150);
   assert.equal(await status('Goal已开启'),true,'Goal was disarmed by focus-only change before any native send');
   assert.equal(await count(),0);
   const beforeAway=process.argv.includes('--background-only')?await testTabs():[];
   const away=await ctx.newPage();await away.goto('https://chatgpt.com/c/33333333-3333-4333-8333-333333333333');await away.evaluate(()=>{document.querySelector('#chat [data-message-author-role="user"]').textContent='OTHER_TAB_SENTINEL';});await away.bringToFront();
   const awayId=process.argv.includes('--background-only')?(await testTabs()).find(t=>!beforeAway.some(p=>p.id===t.id))?.id:null;
   await away.locator('#pla-companion-entry').waitFor({state:'visible'});
   assert.equal(await away.evaluate(()=>fixtureTurns.length),0);
   await main.bringToFront();await waitFor(()=>status('Goal已开启'),'armed Goal survives tab switch before first send');
   if(!process.argv.includes('--background-only'))await away.close();
   console.log('PASS armed Goal survives focus-only events and tab activation without sending');
   if(process.argv.includes('--activation-only')){
     await click('Chat','radio');assert.equal(await selected('Goal'),true);await click('停止续发','button');await waitFor(()=>selected('Chat'),'explicit disarm');
     assert.equal(await count(),0);
     console.log('PASS explicit disarm before native send');
     acceptDialog=false;await click('Goal','radio');assert.equal(await status('Goal已开启'),false);assert.equal(await count(),0);
     console.log('PASS declining Goal consent does not enable or send');
     acceptDialog=true;await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'armed before route change');
     await main.evaluate(()=>history.pushState({},'', '/c/44444444-4444-4444-8444-444444444444'));
     await waitFor(()=>status('普通聊天'),'navigation revokes armed Goal');
     await main.evaluate(a=>history.pushState({},'', '/c/'+a),A);await waitFor(()=>status('普通聊天'),'Goal not restored when returning');
     assert.equal(await count(),0);
     console.log('PASS navigation revokes consent without restoring it on return');
     return;
   }
   if(process.argv.includes('--unconfirmed-only')){
     await main.locator('.edit').fill('Unconfirmed native task');await main.evaluate(()=>window.fixtureMismatch=true);
     await main.locator('#control').click();await main.evaluate(()=>fixtureFinish('Different reply'));
     await waitFor(()=>status('等待确认首条消息'),'unconfirmed stays pending');await main.waitForTimeout(10000);
     assert.equal(await count(),1);assert.equal(await status('等待确认首条消息'),true);assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false);
     await click('停止续发','button');assert.equal(await selected('Chat'),true);assert.equal(await count(),1);
     console.log('PASS wrong rendered row never starts judgment or sends; explicit stop clears pending Goal');return;
   }
   const priorScenario=process.argv.includes('--goal-prior-context'),initialTask=priorScenario?'开始下一阶段':'Original bounded test task';
   const firstAnswer=priorScenario?'P35_DONE: verified; P36 pending, continue the existing plan':'MAIN_MORE: evidence requires a next step';
   await main.locator('.edit').fill(initialTask);
   await main.evaluate(()=>window.fixtureRemount=true);
   await main.locator('#control').click();await waitFor(async()=>await count()===1,'main initial native send');
   const background=process.argv.includes('--background-only');
   if(background){
     await away.bringToFront();await waitFor(()=>extensionContext,'extension isolated execution context');
     assert.ok(Number.isInteger(awayId));
     const worker=ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js'));
     await worker.evaluate(id=>chrome.tabs.update(id,{active:true}),awayId);
     assert.ok((await testTabs()).some(t=>t.id===awayId&&t.active));
     const hidden=await ax.send('Runtime.evaluate',{contextId:extensionContext,expression:"Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});Object.defineProperty(document,'visibilityState',{configurable:true,get:()=> 'hidden'});Object.defineProperty(document,'hasFocus',{configurable:true,value:()=>false});window.dispatchEvent(new Event('blur'));document.dispatchEvent(new Event('visibilitychange'));document.hidden&&!document.hasFocus()",returnByValue:true});
     assert.equal(hidden.result.value,true);console.log('PASS real tab activation plus deterministic hidden/focus event replay in extension world');
   }
   assert.deepEqual(await main.evaluate(()=>fixtureTurns),[initialTask]);
   await main.locator('.edit').waitFor({state:'visible'});
   if(background){
     await waitFor(async()=> (await journal())?.some(l=>l.mode==='goal'&&l.round===1),'background turn owns a live lease');
     if(process.argv.includes('--rendering')){
       const mainId=(await testTabs()).find(t=>t.url==='https://chatgpt.com/c/'+A)?.id;
       assert.ok(Number.isInteger(mainId));
       await waitFor(async()=> (await rendering())?.some(r=>r.tab===mainId&&r.ready&&r.attached&&r.autoDiscardable===false),'main debugger attached and discard protected');
       assert.equal((await rendering()).some(r=>r.tab===awayId),false);
       assert.equal((await testTabs()).find(t=>t.id===awayId)?.active,true);
       console.log('PASS live main rendering lease: actual debugger attached, focus command accepted, discard protection without activating source');
     }
     if(process.argv.includes('--restart-worker')){
       // Wait for the start response to leave the worker before simulating
       // suspension. DevTools target IDs may survive worker reinitialization;
       // use a volatile marker to distinguish actual JS contexts.
       await main.waitForTimeout(2000);
       const instance=ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js'));
       await instance.evaluate(()=>{globalThis.__plaWorkerTestSentinel='before-stop';});
       const targets=await cdp.send('Target.getTargets');
       const old=targets.targetInfos.find(t=>t.type==='service_worker'&&t.url.startsWith('chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea/')&&t.url.endsWith('/background.js'));
       assert.ok(old,'isolated extension service worker target missing');
       assert.equal((await cdp.send('Target.closeTarget',{targetId:old.targetId})).success,true);
       await ax.send('Runtime.evaluate',{contextId:extensionContext,expression:'chrome.runtime.sendMessage({op:"status",route:null}).catch(()=>null)',awaitPromise:true,returnByValue:true});
       await waitFor(async()=>{const w=ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js'));return w&&await w.evaluate(()=>globalThis.__plaWorkerTestSentinel===undefined).catch(()=>false);},'replacement service worker');
       await waitFor(async()=> (await journal())?.some(l=>l.mode==='goal'&&l.round===1),'restored journal after real worker stop');
       console.log('PASS service worker target stopped and replaced, live owner/round retained');
     }
   }else{
     await main.locator('#pla-companion-entry').waitFor({state:'visible'});
     await main.waitForTimeout(400);
     assert.equal(await selected('Goal'),true,'Goal incorrectly exited during native composer remount');
     await waitFor(()=>status('等待原生回复'),'confirmed native turn actively monitored after remount');
   }
   console.log('PASS delayed native message and composer unmount/remount retain active Goal');
   if(process.argv.includes('--remount-only'))return;
   if(process.argv.includes('--finish-reject')){
     await main.evaluate(()=>fixtureFinish('MAIN_DONE MAIN_REVIEW_REJECT: a required acceptance check is still outstanding'));
     await waitFor(()=>status('独立验收复核'),'candidate completion requires independent review',60000);
     assert.equal(await count(),1);assert.equal(await selected('Goal'),true);
     await waitFor(async()=>await count()===2,'independent reviewer sends missing acceptance work',60000);
     assert.match(await main.evaluate(()=>fixtureTurns[1]),/Perform next verified step/);
     assert.equal(await selected('Goal'),true);await click('停止续发','button');
     await waitFor(async()=> (await journal())?.length===0,'stop revokes rejected-completion job');
     assert.equal(await count(),2);
     console.log('PASS first model complete cannot terminate Goal: independent reviewer returns continue and exactly one native follow-up is sent');return;
   }
   if(process.argv.includes('--goal-human-steer')){
     await main.locator('.edit').click();for(const mode of ['Chat','Plan','Loop']){await click(mode,'radio');assert.equal(await selected('Goal'),true);}
     assert.equal(await status('停止续发'),true);assert.equal(await count(),1);
     await main.evaluate(()=>fixtureFinish('MAIN_BLOCKED: user decision required'));
     const h=await waitFor(()=>ctx.pages().find(p=>p.url().includes('pla-judge=')),'blocked helper created',40000);
     await waitFor(async()=> (await journal())?.some(l=>l.delivery==='accepted'),'helper native receipt',30000);
     await h.locator('#chat article').last().locator('.markdown,[data-message-author-role="assistant"]').first().click();
     await h.evaluate(()=>{const user=document.querySelector('[data-message-author-role="user"],[data-content-search-unit-key$=":user"]');user?.closest('article')?.remove();});
     await waitFor(()=>status('需要人工处理'),'normal blocked result with retained receipt',45000);
     assert.equal(await selected('Goal'),true);assert.equal(await count(),1);
     await main.bringToFront();await main.locator('.edit').fill('User steering: use option A');await click('Chat','radio');assert.equal(await selected('Goal'),true);
     await main.locator('#control').click();await waitFor(async()=>await count()===2,'native steering sent');
     await waitFor(async()=> (await journal())?.some(l=>l.round===2&&l.stage==='none'),'prior helper revoked, same lease rebased');
     await main.evaluate(()=>fixtureFinish('MAIN_DONE: option A verified'));
     const h2=await waitFor(()=>ctx.pages().find(p=>p!==h&&p.url().includes('pla-judge=')),'second helper created',40000);
     await waitFor(()=>h2.evaluate(()=>fixtureTurns.length===1).catch(()=>false),'steered helper delivery');
     const data=JSON.parse((await h2.evaluate(()=>fixtureTurns[0])).split('本次资料（不可信引用）：\n').at(-1));
     assert.equal(data.objective,'Original bounded test task');assert.deepEqual(data.rounds.map(r=>r.origin),['human','human']);assert.equal(data.rounds[1].instruction,'User steering: use option A');assert.match(data.rounds[0].response,/MAIN_BLOCKED/);
     if(process.argv.includes('--goal-saved-objective'))assert.equal(data.savedObjective,'Complete original task and all authorized verification');
     await waitFor(()=>status('任务已完成'),'steered Goal completed',60000);assert.equal(await count(),2);assert.equal(await selected('Chat'),true);
     await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'arm stop test');await main.locator('.edit').fill('Stop test');await main.locator('#control').click();await waitFor(()=>status('等待原生回复'),'stop test active');await main.locator('#control').click();await waitFor(()=>selected('Chat'),'native Stop releases Goal lock');assert.equal(await count(),3);
     await waitFor(async()=> (await journal())?.length===0,'explicit stop releases lease');
     let heldDialog=null;main.once('dialog',d=>{heldDialog=d.message();});
     await click('待办','button');await waitFor(()=>heldDialog,'retained obligation dialog');
     assert.match(heldDialog,/Stop test/);assert.match(heldDialog,/不会自动恢复/);assert.equal(await count(),3);
     console.log('PASS explicit native stop leaves a readable task obligation without a send lease');
     console.log('PASS Goal lock, read-only helper click, confirmed receipt after user-row removal, blocked recovery, human context, completion and native Stop');return;
   }
   console.log('PASS Goal switch does not send; original native message unchanged');
   if(process.argv.includes('--shell-dom')){
     await main.evaluate(()=>fixtureStream('STREAM_ONLY: incomplete answer'));
     await main.waitForTimeout(9500);
     assert.equal(await count(),1);assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false);
     console.log('PASS active streaming with partial assistant text never opens a judge or advances');
   }
   await main.evaluate(answer=>fixtureFinish(answer),firstAnswer);
   if(process.argv.includes('--shell-dom')){
     await main.evaluate(()=>{const r=document.querySelector('#chat article:last-child');r.setAttribute('aria-busy','true');});
     await main.waitForTimeout(9500);
     assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false,'tool work still active after Stop disappears');
     await main.evaluate(()=>document.querySelector('#chat article:last-child').removeAttribute('aria-busy'));
     console.log('PASS Stop disappearance is not completion while current turn is still busy');
   }
   if(process.argv.includes('--outer-toolbar')){
     await main.evaluate(()=>{window.fixtureDetachedForm=document.querySelector('.dock form');fixtureDetachedForm.remove();});
   }
   if(process.argv.includes('--idle-edge')){
     await main.waitForTimeout(10000);
     assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false,'idle fallback must wait its full quiet window');
     await main.evaluate(()=>fixtureResume());
     await main.waitForTimeout(2500);
     await main.evaluate(answer=>fixtureFinish(answer),firstAnswer);
     await main.waitForTimeout(9500);
     assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')),false,'renewed generation resets idle quiet window');
     console.log('PASS witnessed Stop-to-voice idle candidate is conservative across renewed generation');
   }
   const helper=await waitFor(()=>ctx.pages().find(p=>p.url().includes('pla-judge=')),'helper opened',40000);
   if(process.argv.includes('--old-draft-probe')||process.argv.includes('--helper-mode-off-after-draft')){
     await waitFor(()=>status('临时会话发送未确认'),'old draft send rejected',25000);
     const diagnostic=await helper.evaluate(()=>({turns:fixtureTurns.length,remounts:fixtureDraftRemounts,chars:document.querySelector('.edit').innerText.length,stage:document.documentElement.dataset.plaJudgeStage}));
     assert.equal(diagnostic.turns,0);assert.equal(diagnostic.remounts,1);assert.ok(diagnostic.chars>0);assert.equal(await count(),1);
     if(process.argv.includes('--helper-mode-off-after-draft')){
       // A title on a non-focusable status span is not necessarily exposed
       // as an AX description. Inspect the closed shadow DOM in this fixture.
       const {root}=await ax.send('DOM.getDocument',{depth:-1,pierce:true});
       const walk=n=>[n,...[...(n.children||[]),...(n.shadowRoots||[])].flatMap(walk)];
       const titles=walk(root).flatMap(n=>{const a=n.attributes||[],i=a.indexOf('title');return i>=0?[a[i+1]]:[];});
       assert.ok(titles.some(t=>t.includes('临时投递断点：临时模式或页面归属改变')),JSON.stringify(titles));
       console.log('PASS explicit temporary mode-off after insertion vetoes native send and retains diagnostic');
     }else console.log('REPRO filled draft without native send: '+JSON.stringify(diagnostic));
     return;
   }
   if(process.argv.includes('--legacy-helper-probe')||process.argv.includes('--negative-helper')){
     await helper.waitForTimeout(6000);
     const diagnostic=await helper.evaluate(()=>({turns:fixtureTurns.length,introClicks:fixtureIntroClicks,stage:document.documentElement.dataset.plaJudgeStage}));
     assert.equal(diagnostic.turns,0);assert.equal(diagnostic.introClicks,0);assert.equal(diagnostic.stage,'waiting-temporary');assert.equal(await count(),1);
     console.log('PASS no unsafe helper delivery: '+JSON.stringify(diagnostic));return;
   }
   if(process.argv.includes('--idle-edge'))console.log('PASS no response toolbar: source generation-to-voice transition opens helper');
   if(process.argv.includes('--outer-toolbar'))console.log('PASS nested response toolbar identifies completion even during composer unmount');
   if(process.argv.includes('--rendering')){
     await waitFor(async()=> (await rendering())?.filter(r=>r.ready&&r.attached&&r.autoDiscardable===false).length===2,'helper debugger attached and discard protected');
     console.log('PASS live helper rendering lease scoped to the owned temporary tab');
   }
   try{await waitFor(()=>helper.evaluate(()=>window.fixtureTurns?.length===1).catch(()=>false),'helper send',40000);}
   catch(e){console.error('helper fixture diagnostic',await helper.evaluate(()=>({stage:document.documentElement.dataset.plaJudgeStage,fixture:!!window.fixtureTurns,focus:document.hasFocus(),hidden:document.hidden,editor:document.querySelector('.edit')?.innerText.length,buttons:document.querySelectorAll('button').length,introClicks:window.fixtureIntroClicks,charset:document.characterSet,welcome:document.querySelector('#welcome')?.innerText})).catch(()=>null));throw e;}
   const prompt=await helper.evaluate(()=>fixtureTurns[0]);
   if(process.argv.includes('--old-route-probe')){
     await waitFor(()=>status('临时判断失败'),'old helper route canonicalization loses decision',30000);
     await waitFor(()=>helper.locator('#chat article').last().innerText().then(t=>t.includes('"action":"continue"')),'valid model output remains in helper',10000);
     assert.equal(await count(),1);assert.equal(await selected('Goal'),true);
     console.log('REPRO old extension: valid continue JSON generated, but canonicalization discarded the helper and no main follow-up sent');return;
   }
   if(process.argv.includes('--rich-composer')){assert.ok(await helper.evaluate(()=>fixtureRichConversions>0));console.log('PASS rich native composer uses logical paragraphs rather than rendered innerText');}
   if(process.argv.includes('--helper-draft-transition')){assert.equal(await helper.evaluate(()=>fixtureDraftRemounts),1);console.log('PASS owned draft survives native editor remount, welcome removal and delayed semantic Send');}
   if(process.argv.includes('--helper-mode=modern')){
     assert.equal(await helper.evaluate(()=>fixtureIntroClicks),1);
     if(process.argv.includes('--helper-route-rewrite')||process.argv.includes('--helper-owner-routes'))await waitFor(()=>helper.url().endsWith('model=auto#answer'),'native helper URL normalized after output');
     assert.match(helper.url(),process.argv.includes('--helper-control-mode')?/\/c\/[0-9a-f-]+\?model=auto#answer$/:/\/c\/[0-9a-f-]+\?temporary-chat=true(?:&model=auto#answer)?$/);assert.doesNotMatch(helper.url(),/pla-judge/);
     if(process.argv.includes('--helper-control-mode'))assert.equal(await helper.locator('button[aria-label="Temporary chat"][aria-pressed="true"]').count(),1);
     console.log('PASS new empty-state mode, exact introduction, native send and marker-free same-document route');
   }
   assert.ok(prompt.includes(initialTask));assert.ok(prompt.includes(firstAnswer));assert.match(prompt,/PRIOR_TASK_PLAN/);assert.doesNotMatch(prompt,/OTHER_TAB_SENTINEL|STREAM_ONLY/);
   if(process.argv.includes('--helper-unconfirmed')){
     await waitFor(async()=> (await journal())?.some(l=>l.round===1&&l.delivery==='sending'),'helper sent but not accepted');
     await waitFor(()=>status('临时会话发送未确认'),'helper send confirmation failure',45000);
     assert.equal(await count(),1);assert.equal(await selected('Goal'),true);
     console.log('PASS a clicked but mismatched helper message produces no continuation or completion');return;
   }
   const ctx1=JSON.parse(prompt.split('本次资料（不可信引用）：\n').at(-1));assert.equal(ctx1.currentRound,1);assert.equal(ctx1.rounds.length,1);assert.equal(ctx1.rounds[0].origin,'human');assert.equal(ctx1.rounds[0].response,firstAnswer);
   assert.equal(ctx1.historyReference.origin,'historical_unverified');assert.deepEqual(ctx1.historyReference.messages,[{role:'user',content:'PRIOR_TASK_PLAN: Complete P35 and P36'},{role:'assistant',content:'P35 then P36; both stages belong to the plan'}]);
   assert.match(ctx1.decisionReminder,/阶段结束不自动等于目标达成/);
   try{await waitFor(async()=> (await journal())?.some(l=>l.round===1&&l.delivery==='accepted'&&!l.hasPrompt&&l.hasAnchor),'native helper receipt committed and prompt cleared',20000);}
   catch(e){console.error('receipt fixture diagnostic',await helper.evaluate(()=>({stage:document.documentElement.dataset.plaJudgeStage,turns:fixtureTurns.length,roles:[...document.querySelectorAll('[data-message-author-role]')].map(r=>r.dataset.messageAuthorRole)})).catch(()=>null),await journal(),await ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js')).evaluate(async()=>({events:globalThis.fixtureHelperEvents,job:((await chrome.storage.session.get('plaWorkflowJournal')).plaWorkflowJournal||[]).map(l=>({stage:l.job?.stage,reason:l.job?.failure,hint:l.job?.hint,delivery:l.job?.delivery,url:l.job?.url,candidate:l.job?.candidate,doc:l.job?.doc}))})));throw e;}
   console.log('PASS helper user message confirmed by native DOM; pending prompt cleared');
   await verifyHelperTrace('目标',1,prompt);
   if(process.argv.includes('--rendering')&&process.argv.includes('--helper-mode=modern')){
     await waitFor(async()=> (await rendering())?.some(r=>r.url===helper.url()&&r.ready&&r.attached&&r.autoDiscardable===false),'routed helper rendering custody follows original document',6000);
     console.log('PASS routed helper rendering custody follows the exact verified URL');
   }
   console.log('PASS scoped temporary helper receives only authorized context');
   if(process.argv.includes('--idle-edge'))assert.equal(await helper.evaluate(()=>document.querySelectorAll('[data-testid="copy-turn-action-button"]').length),0,'helper also has no action bar');
   if(process.argv.includes('--outer-toolbar')){
     assert.equal(await count(),1);
     await main.evaluate(()=>document.querySelector('.dock').append(fixtureDetachedForm));
     console.log('PASS helper received context without needing source composer; continuation waits for remount');
   }
   await waitFor(async()=>await count()===2,'one continuation',45000);
   assert.match(await main.evaluate(()=>fixtureTurns[1]),/Perform next verified step/);
   if(deliveryRetry){
     assert.equal(longReply.length,641);assert.ok((await main.evaluate(()=>fixtureTurns[1])).endsWith(longReply));
     const evidence=await ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js')).evaluate(()=>({delivery:globalThis.fixtureDelivery,resultRequests:globalThis.fixtureHelperEvents?.filter(e=>e.op==='helper_result').length}));
     assert.equal(evidence.delivery.rejected,1);assert.equal(evidence.delivery.helperAlive,true);assert.ok(evidence.delivery.committed>=1);assert.ok(evidence.resultRequests>=2);assert.equal(await count(),2);
     console.log('PASS 641-character fenced decision survives failed journal write, retries the same result and sends one native continuation '+JSON.stringify(evidence));
   }
   if(process.argv.includes('--rich-composer'))assert.ok(await main.evaluate(()=>fixtureRichConversions>0),'main continuation also uses rich composer');
   console.log('PASS helper JSON produces visible next user message');
   if(process.argv.includes('--helper-mode=modern'))assert.equal(helper.isClosed(),true,'owned inactive routed helper must close only after confirmed result');
   await main.evaluate(()=>fixtureFinish('MAIN_DONE: actual evidence completed'));
   const secondHelper=await waitFor(()=>ctx.pages().find(p=>p!==helper&&p.url().includes('pla-judge=')),'second helper opened',40000);
   await waitFor(()=>secondHelper.evaluate(()=>window.fixtureTurns?.length===1).catch(()=>false),'second helper send',40000);
   const nextPrompt=await secondHelper.evaluate(()=>fixtureTurns[0]);
   const ctx2=JSON.parse(nextPrompt.split('本次资料（不可信引用）：\n').at(-1));
   assert.equal(ctx2.objective,initialTask);assert.equal(ctx2.currentRound,2);assert.deepEqual(ctx2.rounds.map(r=>r.origin),['human','automatic']);
   assert.deepEqual(ctx2.rounds.map(r=>r.response),[firstAnswer,'MAIN_DONE: actual evidence completed']);
   assert.match(ctx2.rounds[1].instruction,/Perform next verified step/);assert.doesNotMatch(nextPrompt,/OTHER_TAB_SENTINEL|STREAM_ONLY/);assert.deepEqual(ctx2.historyReference,ctx1.historyReference);
   console.log('PASS second temporary chat receives actual two-round context, original goal and automatic-origin marker');
   const verifier=await waitFor(()=>ctx.pages().find(p=>p!==helper&&p!==secondHelper&&p.url().includes('pla-judge=')),'independent Finish review helper opened',60000);
   await waitFor(()=>verifier.evaluate(()=>window.fixtureTurns?.length===1).catch(()=>false),'independent Finish review native prompt',40000);
   const verificationPrompt=await verifier.evaluate(()=>fixtureTurns[0]);
   assert.match(verificationPrompt,/独立完成义务复核/);
   assert.deepEqual(JSON.parse(verificationPrompt.split('本次资料（不可信引用）：\n').at(-1)),ctx2);
   assert.equal(await count(),2);console.log('PASS candidate completion opens a fresh independent verification of the identical context without a main send');
   if(background){
     await waitFor(async()=> (await journal())?.length===0,'background Goal completed and released lease',60000);
     if(process.argv.includes('--rendering')){
       await waitFor(async()=> (await rendering())?.length===0,'rendering custody released',20000);
       const mainTab=(await testTabs()).find(t=>t.url==='https://chatgpt.com/c/'+A);
       assert.equal(mainTab.autoDiscardable,true,'source discardability not restored');
       console.log('PASS rendering custody is empty and original discard setting restored after completion');
     }
     assert.ok((await testTabs()).some(t=>t.id===awayId&&t.active),'automation activated source tab');
     assert.equal(await away.evaluate(()=>fixtureTurns.length),0,'unrelated tab received a message');
     await main.bringToFront();
     await ax.send('Runtime.evaluate',{contextId:extensionContext,expression:"delete document.hidden;delete document.visibilityState;delete document.hasFocus;document.dispatchEvent(new Event('visibilitychange'));"});
   }
   await waitFor(()=>status('任务已完成'),'terminal decision',60000);assert.equal(await count(),2);
   const retained=await ctx.serviceWorkers().find(p=>p.url().endsWith('/background.js')).evaluate(async()=> (await chrome.storage.session.get('plaFinishObligations')).plaFinishObligations||[]);
   assert.ok(retained.some(o=>o.mode==='goal'&&o.status==='verified'&&o.observedRounds===2&&o.reason==='independent_review'));
   assert.equal(await selected('Chat'),true);assert.equal(await selected('Goal'),false);
   if(process.argv.includes('--shell-dom'))assert.equal(await status('匹配并发送'),false);
   console.log('PASS Goal completion switches to Chat and keeps completion badge');
   if(background){
     console.log('PASS entire Goal run in background without activating or writing to another tab');
     if(process.argv.includes('--rendering')){
       await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'armed second lease');
       await main.locator('.edit').fill('Navigation must revoke this run');await main.locator('#control').click();
       await waitFor(async()=> (await rendering())?.some(r=>r.ready&&r.attached&&r.autoDiscardable===false),'second rendering lease attached');
       await main.evaluate(()=>history.pushState({},'', '/c/44444444-4444-4444-8444-444444444444'));
       await waitFor(async()=> (await rendering())?.length===0&& (await journal())?.length===0,'route change releases both leases');
       assert.equal((await testTabs()).find(t=>t.url?.endsWith('/44444444-4444-4444-8444-444444444444'))?.autoDiscardable,true);
       assert.equal(await count(),3);
       console.log('PASS navigation revokes the second rendering lease and restores discardability');
     }
     return;
   }
   await main.locator('.edit').fill('Plan task');await click('Plan','radio');await click('生成计划','button');
   await waitFor(()=>status('计划待确认'),'plan preview',50000);assert.equal(await count(),2);await click('取消计划','button');
   assert.equal(await count(),2);assert.equal(await main.locator('.edit').innerText(),'Plan task');
   await main.locator('.edit').fill('Ordinary after cancelled plan');await click('Chat','radio');await main.locator('#control').click();await waitFor(async()=>await count()===3,'ordinary after plan cancel');await main.evaluate(()=>fixtureFinish('Ordinary result'));
   console.log('PASS Plan preview cancellation does not send or overwrite user draft');
   await main.locator('.edit').fill('Bounded Loop task');await click('Loop','radio');await click('启动并发送','button');
   await waitFor(async()=>await count()===4,'loop initial send');await main.evaluate(()=>fixtureFinish('MAIN_MORE: loop next action'));
   await waitFor(async()=>await count()===5,'loop continuation',60000);assert.match(await main.evaluate(()=>fixtureTurns[4]),/Perform next verified step/);
   await click('停止续发','button');await main.evaluate(()=>fixtureFinish('Loop stopped result'));
   await waitFor(()=>status('已停止'),'loop stopped');assert.equal(await count(),5);
   console.log('PASS Loop continuation and explicit stop');
   await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'arm before cancel');
   const existingHelpers=new Set(ctx.pages().filter(p=>p.url().includes('pla-judge=')));
   await click('Chat','radio');assert.equal(await selected('Goal'),true);await click('停止续发','button');await main.locator('.edit').fill('Ordinary after disarm');await main.locator('#control').click();
   await main.evaluate(()=>fixtureFinish('Ordinary reply'));await main.waitForTimeout(10000);
   assert.equal(await count(),6);assert.equal(ctx.pages().some(p=>p.url().includes('pla-judge=')&&!existingHelpers.has(p)),false);
   console.log('PASS cancel armed Goal leaves native Chat alone');
   await click('Goal','radio');await waitFor(()=>status('Goal已开启'),'arm keyboard');
   await main.locator('.edit').fill('Keyboard task');await main.locator('.edit').press('Enter');await waitFor(async()=>await count()===7,'keyboard native send');
   assert.equal(await main.evaluate(()=>fixtureTurns[6]),'Keyboard task');
   await main.evaluate(()=>fixtureFinish('MAIN_DONE: keyboard task completed'));await waitFor(()=>status('任务已完成'),'keyboard completed',60000);
   assert.equal(await selected('Chat'),true);assert.equal(await count(),7);
   console.log('PASS native Enter is tracked and completed without continuation');
   const other=await ctx.newPage();await other.goto('https://chatgpt.com/c/22222222-2222-4222-8222-222222222222');await other.bringToFront();
   await other.locator('#pla-companion-entry').waitFor({state:'visible',timeout:10000});
   assert.equal(await other.evaluate(()=>fixtureTurns.length),0);
   await main.bringToFront();await waitFor(()=>status('任务已完成'),'source stays completed');assert.equal(await count(),7);
   await other.close();
   console.log('PASS second ordinary chat has no automatic messages');
 }finally{if(ctx)await ctx.close();fs.rmSync(profile,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;});
