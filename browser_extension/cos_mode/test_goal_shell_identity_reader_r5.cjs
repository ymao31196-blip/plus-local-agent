// Synthetic local fixture only. No account, live site or provider calls.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const [fixed,old,dependencyRoot]=process.argv.slice(2);
const {chromium}=require(path.resolve(dependencyRoot,'../../../.provider_envs/browser/node_modules/playwright'));
const read=p=>fs.readFileSync(path.join(p,'extension','fiber.js'),'utf8');
const U='11111111-1111-4111-8111-111111111111',T='22222222-2222-4222-8222-222222222222',
 F='33333333-3333-4333-8333-333333333333',A='44444444-4444-4444-8444-444444444444',
 CALL='55555555-5555-4555-8555-555555555555',RESULT='66666666-6666-4666-8666-666666666666',
 THREAD='aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',P='fallback-turn-0';
const url='http://127.0.0.1:8766/c/'+THREAD;
let passed=0;
const pass=s=>{passed++;console.log('PASS '+s)};
async function main(){
 const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,
  args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking','--no-first-run']});
 try{
 const ctx=await browser.newContext({serviceWorkers:'block'});
 let body='';
 await ctx.route('**/*',r=>r.request().url()===url?r.fulfill({contentType:'text/html',body}):r.abort());
 const page=await ctx.newPage();
 async function scan(source,{search=T,outer=U,tool=true,final=true,duplicate=false,foreign=false}={}){
  body='<div id="root"><aside id="app-shell-sidebar"></aside><main data-app-shell-main-surface><div data-thread-find-target="conversation"><div data-turn-key="'+outer+'"><div data-content-search-turn-key="'+search+'"><div data-content-search-unit-key="'+search+':0:user"><div data-user-message-bubble><div class="whitespace-pre-wrap">hello</div></div></div><div><span hidden data-chatgpt-agent-turn-start></span><button aria-expanded="true">Worked for 1s</button><div data-markdown-text-style="assistant-message">Commentary fixture</div></div><div data-content-search-unit-key="'+search+':2:assistant"><div data-markdown-text-style="assistant-message">Answer</div></div></div></div></div></main></div>';
  await page.goto(url);
  await page.evaluate(({U,T,F,A,CALL,RESULT,THREAD,tool,final,duplicate,foreign})=>{
    Object.defineProperty(HTMLElement.prototype,'getClientRects',{value(){return this.hidden?[]:[{}]},configurable:true});
    window.postMessage=data=>queueMicrotask(()=>window.dispatchEvent(new MessageEvent('message',{data,source:window,origin:location.origin})));
    const chain=(props,parent=null)=>({memoizedProps:props,return:parent});
    const server='PLA-TEST',name='capability_invoke',resource='/asdk_app_6ac9118036f4819196b7908f6809c9fc/link_fixture/capability_invoke';
    const request={id:CALL,author:{role:'assistant'},recipient:'api_tool.call_tool',metadata:{request_id:'fixture-request'},create_time:1700000000,content:{content_type:'code',text:JSON.stringify({path:resource,args:{}})}};
    const result={id:RESULT,author:{role:'tool',name:'api_tool.call_tool'},recipient:'all',status:'finished_successfully',metadata:{request_id:'fixture-request',parent_id:CALL,invoked_resource:{app_name:server,resource_uri:resource}},create_time:1700000001,content:{content_type:'text',parts:['synthetic result']}};
    const mapping=tool?{[CALL]:{id:CALL,message:request},...(final?{[RESULT]:{id:RESULT,message:result}}:{})}:{};
    const top=chain({client:{getQueryCache:()=>({getAll:()=>[{queryKey:['chatgpt-conversation',THREAD],state:{data:{conversation_id:THREAD,mapping}}}]})}});
    const work=[{type:'reasoning',presentation:'preamble',content:'Commentary fixture'}];
    if(tool)work.push({type:'mcp-tool-call',callId:CALL,completed:final,invocation:{server,tool:name},result:null});
    const ids=[U,...(tool?(final?[CALL,RESULT]:[CALL]):[]),A];
    const entry={id:T,conversationId:foreign?F:THREAD,turn:{status:final?'complete':'in_progress',messageIds:ids,
      items:[{type:'user-message',messageId:U,serverMessageId:U,message:'hello'},
       {type:'chatgpt-reasoning-group',items:work},{type:'assistant-message',messageId:A,content:'Answer',phase:'final_answer',completed:final}]}};
    const row=chain({entry},top),section=document.querySelector('[data-turn-key]');
    section.__reactFiber$fixture=row;
    section.querySelector('[data-content-search-unit-key$=":assistant"] [data-markdown-text-style]').__reactFiber$fixture=chain({item:entry.turn.items[2],conversationId:entry.conversationId},row);
    if(duplicate){const clone=section.cloneNode(true);section.parentNode.appendChild(clone);clone.__reactFiber$fixture=row;}
  },{U,T,F,A,CALL,RESULT,THREAD,tool,final,duplicate,foreign});
  const ask=source.match(/const ASK = '([^']+)'/)[1];
  await page.evaluate(source);
  const data=await page.evaluate(ask=>new Promise((resolve,reject)=>{
    const nonce='synthetic-shell-f1';const timer=setTimeout(()=>reject(Error('No reply')),3000);
    window.addEventListener('message',function listener(e){if(e.data?.source!==ask.replace('-ask','-reply')||e.data.nonce!==nonce)return;clearTimeout(timer);window.removeEventListener('message',listener);resolve(e.data)});
    window.postMessage({source:ask,nonce},location.origin);
  }),ask);
  assert.equal(data.scanOk,true);
  const stamp=await page.locator('[data-turn-key]').first().getAttribute('data-pla-clf-fiber-turn');
  return {data,stamp};
 }
 const before=read(old),after=read(fixed),legacy=(await scan(after)).data.turns[0];
 for(const [label,outer,counter] of [['direct model',T,'shellOuterIdentity'],['typed user',U,'shellUserIdentity']]){
  const previous=await scan(before,{search:P,outer});
  assert.equal(previous.data.turns.length,0);assert.equal(previous.data.readStats.shellIdMismatch,1);
  const next=await scan(after,{search:P,outer});
  assert.equal(next.data.turns.length,1);assert.equal(next.data.readStats[counter],1);assert.equal(next.data.readStats.shellIdMismatch,0);
  const turn=next.data.turns[0];assert.equal(turn.turnId,outer);assert.equal(turn.endMessageId,A);
  assert.equal(turn.conversationId,legacy.conversationId);assert.deepEqual(turn.calls,legacy.calls);
  assert.deepEqual(turn.displayCalls,legacy.displayCalls);assert.equal(turn.displayCalls[0].answered,true);
  assert.ok(next.stamp);pass(label+': exact final, receipt and scan stamp preserved');
 }
 const noTool=await scan(after,{search:P,outer:U,tool:false});
 assert.equal(noTool.data.turns[0].endMessageId,A);pass('plain Goal turn recovered');
 const unfinished=await scan(after,{search:P,outer:U,final:false});
 assert.equal(unfinished.data.turns[0].endMessageId,null);assert.ok(!unfinished.data.turns[0].displayCalls[0].answered);
 pass('unfinished reply and receipt remain pending');
 const wrong=await scan(after,{search:P,outer:F});assert.equal(wrong.data.turns.length,0);
 assert.equal(wrong.stamp,null);pass('foreign anchor is rejected without a DOM stamp');
 const dup=await scan(after,{search:P,outer:U,duplicate:true});assert.equal(dup.data.turns.length,0);
 assert.equal(dup.stamp,null);assert.equal(dup.data.readStats.shellOuterNotUnique,1);
 pass('duplicate anchor is rejected without a DOM stamp');
 const foreign=await scan(after,{search:P,outer:U,foreign:true});
 assert.notEqual(foreign.data.turns[0].conversationId,THREAD);
 pass('foreign conversation is not relabelled as the current conversation');
 await ctx.close();
 }finally{await browser.close()}
 console.log('PASS '+passed+' synthetic full-reader regression groups');
}
main().catch(e=>{console.error(e);process.exitCode=1});

