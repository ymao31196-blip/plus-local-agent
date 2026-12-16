// Synthetic localhost-only exact-source regression; never opens an account/site.
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm'), assert=require('node:assert/strict');
const {chromium}=require(path.resolve(process.argv[3],'../../../.provider_envs/browser/node_modules/playwright'));
const read=(root,f)=>fs.readFileSync(path.join(root,'extension',f),'utf8');
const next=read(process.argv[2],'fiber.js'),old=read(process.argv[3],'fiber.js');
const nextContent=read(process.argv[2],'content.js'),oldContent=read(process.argv[3],'content.js');
const THREAD='aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',USER='11111111-1111-4111-8111-111111111111',TURN='22222222-2222-4222-8222-222222222222',CALL='33333333-3333-4333-8333-333333333333',ANSWER='44444444-4444-4444-8444-444444444444',RESULT='55555555-5555-4555-8555-555555555555';
const url='http://127.0.0.1:8765/c/'+THREAD;
const html='<div id="root"><aside id="app-shell-sidebar"></aside><main data-app-shell-main-surface><div data-thread-find-target="conversation"><div data-turn-key="'+USER+'"><div data-content-search-turn-key="'+TURN+'"><div data-content-search-unit-key="'+TURN+':0:user"><div data-user-message-bubble><div class="whitespace-pre-wrap">hello</div></div></div><div><span hidden data-chatgpt-agent-turn-start></span><button aria-expanded="true">Worked for 1s</button><div data-markdown-text-style="assistant-message">Commentary fixture</div></div><div data-content-search-unit-key="'+TURN+':2:assistant"><div data-markdown-text-style="assistant-message">Answer</div></div></div></div></div></main></div>';
let passed=0;
const pass=n=>{passed++;console.log('PASS '+n)};
function inject(source,fault) {
 if(!fault)return source;
 const anchors={
  receipt:[/function plaDisplayReceiptEvidence\([^)]*\) \{/,' throw Error("SYNTHETIC_RECEIPT");'],
  projection:[/function viewCallsOf\([^)]*\) \{/,' if(display) throw Error("SYNTHETIC_DISPLAY");'],
  core:[/function shellTurnSource\([^)]*\) \{/,' throw Error("SYNTHETIC_CORE");'],
 };
 const [pattern,body]=anchors[fault];
 assert.ok(pattern.test(source));
 return source.replace(pattern,'$&'+body);
}
function core(turn){
 const {displayCalls,...rest}=turn;
 return rest;
}
async function main(){
 const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking','--no-first-run']});
 try{
 const ctx=await browser.newContext({serviceWorkers:'block'});
 await ctx.route('**/*',r=>r.request().url()===url?r.fulfill({contentType:'text/html',body:html}):r.abort());
 const page=await ctx.newPage();
 async function scan(source,{kind='cos',fault=null,final=true,receipt=true,wrong=false,missing=false,foreign=false}={}){
  await page.goto(url);
  await page.evaluate(({THREAD,USER,TURN,CALL,ANSWER,RESULT,kind,final,receipt,wrong,missing,foreign})=>{
   Object.defineProperty(HTMLElement.prototype,'getClientRects',{value(){return this.hidden?[]:[{}];},configurable:true});
   window.postMessage=data=>queueMicrotask(()=>window.dispatchEvent(new MessageEvent('message',{data,source:window,origin:location.origin})));
   const chain=(props,parent=null)=>({memoizedProps:props,return:parent});
   const server=kind==='pla'?'PLA-TEST':'Chat On Steroids Core',tool=kind==='pla'?'capability_invoke':'link_x/read';
   const resource=kind==='pla'?'/asdk_app_6ac9118036f4819196b7908f6809c9fc/link_fixture/capability_invoke':'/Chat On Steroids Core/link_x/read';
   const request={id:CALL,author:{role:'assistant'},recipient:'api_tool.call_tool',metadata:{request_id:'fixture-request'},create_time:1700000000,content:{content_type:'code',text:JSON.stringify({path:resource,args:{}})}};
   const result={id:RESULT,author:{role:'tool',name:'api_tool.call_tool'},recipient:'all',status:'finished_successfully',metadata:{request_id:wrong?'wrong-request':'fixture-request',parent_id:CALL,invoked_resource:{app_name:server,resource_uri:resource}},create_time:1700000001,content:{content_type:'text',parts:['synthetic result']}};
   const mapping={[CALL]:{id:CALL,message:request}};
   if(receipt)mapping[RESULT]={id:RESULT,message:result};
   const queries=[{queryKey:['chatgpt-conversation',THREAD],state:{data:{conversation_id:THREAD,mapping}}}];
   const top=chain({client:{getQueryCache:()=>({getAll:()=>queries})}});
   const group=[{type:'reasoning',presentation:'preamble',content:'Commentary fixture'}];
   if(kind!=='plain')group.push({type:'mcp-tool-call',callId:CALL,completed:final,invocation:{server,tool},result:null});
   const ids=kind==='plain'?[USER,ANSWER]:receipt?[USER,CALL,RESULT,ANSWER]:[USER,CALL,ANSWER];
   const entry={id:TURN,conversationId:foreign?'99999999-9999-4999-8999-999999999999':THREAD,turn:{status:final?'complete':'in_progress',messageIds:ids,items:[{type:'user-message',messageId:USER,serverMessageId:USER,message:'hello'},{type:'chatgpt-reasoning-group',items:group},{type:'assistant-message',messageId:ANSWER,content:'Answer',phase:'final_answer',completed:final}]}};
   const row=chain({entry},top);
   if(!missing){document.querySelector('[data-turn-key]').__reactFiber$fixture=row;document.querySelector('[data-content-search-unit-key$=":assistant"] [data-markdown-text-style]').__reactFiber$fixture=chain({item:entry.turn.items[2],conversationId:entry.conversationId},row);}
  },{THREAD,USER,TURN,CALL,ANSWER,RESULT,kind,final,receipt,wrong,missing,foreign});
  const ask=source.match(/const ASK = '([^']+)'/)[1];
  await page.evaluate(inject(source,fault));
  const out=await page.evaluate(({ask})=>new Promise((resolve,reject)=>{
   const nonce='fixture-scan';
   const timer=setTimeout(()=>reject(Error('Missing reply')),2500);
   window.addEventListener('message',function f(e){if(e.data?.source!==ask.replace('-ask','-reply')||e.data.nonce!==nonce)return;clearTimeout(timer);window.removeEventListener('message',f);resolve(e.data);});
   window.postMessage({source:ask,nonce},location.origin);
  }),{ask});
  assert.equal(out.scanOk,true);
  return out;
 }
 const pristine=await scan(old),patched=await scan(next);
 assert.equal(pristine.turns.length,1);assert.equal(patched.turns.length,1);
 assert.deepEqual(patched.turns,pristine.turns);assert.equal(patched.turns[0].endMessageId,ANSWER);
 assert.equal(patched.turns[0].displayCalls[0].answered,true);assert.equal(patched.turns[0].displayCalls[0].returnedTime,1700000001);
 pass('unmodified complete CoS evidence identical including exact receipt');
 for(const opt of [{kind:'pla'},{kind:'pla',receipt:false},{kind:'pla',wrong:true},{kind:'cos',final:false,receipt:false},{kind:'plain'},{foreign:true}]){
  const a=await scan(old,opt),b=await scan(next,opt);assert.deepEqual(b.turns,a.turns);
  if(opt.kind==='pla'){assert.equal(b.turns[0].displayCalls[0].answered,!!(!opt.wrong&&opt.receipt!==false));}
  if(opt.final===false)assert.equal(b.turns[0].endMessageId,null);
  pass('healthy/negative parity '+JSON.stringify(opt));
 }
 for(const fault of ['receipt','projection']){
  const failed=await scan(old,{fault}),recovered=await scan(next,{fault});
  assert.equal(failed.turns.length,0);
  assert.equal(recovered.turns.length,1);
  assert.deepEqual(core(recovered.turns[0]),core(pristine.turns[0]));
  assert.ok(recovered.turns[0].displayCalls.every(c=>!c.answered));
  assert.ok(recovered.readStats.displayErrors>=1);
  pass('V7 reproduces zero turns; V8 preserves exact core and does not invent receipt: '+fault);
  const pending=await scan(next,{fault,final:false,receipt:false});
  assert.equal(pending.turns[0].endMessageId,null);assert.equal(pending.turns[0].calls[0].answered,false);
  pass('pending remains pending during '+fault);
 }
 const fail=await scan(next,{fault:'core'});assert.equal(fail.turns.length,0);assert.equal(fail.readStats.coreErrors,1);
 const missing=await scan(next,{missing:true});assert.equal(missing.turns.length,0);assert.equal(missing.readStats.missingFiber,1);
 pass('core errors and missing owner fail closed; reason counters distinguish them');
 await ctx.close();
 } finally {await browser.close();}
 const decoder=src=>vm.runInNewContext(src.slice(src.indexOf('  function readPlaDisplayCalls(raw)'),src.indexOf('  function plaToolPage(here)'))+'\nreadPlaDisplayCalls',{TOOL_NAME:/^[a-z_]+$/,FIBER_MAX_CALLS:200});
 const a=decoder(oldContent),b=decoder(nextContent);
 const call={source:'pla',tool:'capability_invoke',messageId:'call',answered:true,createTime:10,returnedTime:11};
 assert.equal(JSON.stringify(a([call])),JSON.stringify(b([call])));
 const bad={get source(){throw Error('synthetic decoder error')}};
 assert.throws(()=>a([bad]));assert.equal(b([bad]).length,0);
 assert.equal(b([call,call]).conflict,true);
 pass('display decode fault contained; valid and duplicate checks unchanged');
 console.log('PASS '+passed+' isolated receipt/Goal regression groups (synthetic only)');
}
main().catch(e=>{console.error(e);process.exitCode=1;});

