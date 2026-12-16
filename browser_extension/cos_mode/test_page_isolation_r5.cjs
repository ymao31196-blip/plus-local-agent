// Offline exact-source regression; synthetic windows only. Never contacts Chrome or a host.
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm'),
  assert=require('node:assert/strict'), {webcrypto}=require('node:crypto');
const stage=path.resolve(process.argv[2]);
const upstream=path.resolve(process.argv[3]);
const parent=path.resolve(process.argv[4]);
const read=(base,n)=>fs.readFileSync(path.join(base,'extension',n),'utf8');
const actual=n=>read(stage,n), legacy=n=>read(upstream,n);
const origin='https://chatgpt.com';
const section=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,[a,b]);return s.slice(i,j);};
function world() {
  const listeners=new Map(),posts=[];
  const window={crypto:webcrypto,fetch:()=>Promise.resolve({url:origin+'/fixture',headers:{get:()=>null}}),WebSocket:class {},
    addEventListener(k,f){if(!listeners.has(k))listeners.set(k,new Set());listeners.get(k).add(f);},
    removeEventListener(k,f){listeners.get(k)?.delete(f);},
    dispatchEvent(e){for(const f of [...(listeners.get(e.type)||[])])f(e);},
    postMessage(data,target){assert.equal(target,origin);posts.push(data);queueMicrotask(()=>window.dispatchEvent({type:'message',source:window,origin,data}));}};
  const ctx=vm.createContext({window,document:{readyState:'complete'},location:{origin,href:origin+'/',pathname:'/'},
    console,URL,crypto:webcrypto,TextEncoder,TextDecoder,setTimeout,clearTimeout,
    MessageEvent:class {constructor(type,options){this.type=type;Object.assign(this,options);}}});
  const run=(js,n)=>vm.runInContext(js,ctx,{filename:n});
  const message=(data,from=window,domain=origin)=>window.dispatchEvent({type:'message',source:from,origin:domain,data});
  return {window,ctx,posts,listeners,run,message};
}
const content=actual('content.js'),worker=actual('background.js');
const driver=section(content,'  // This probe is only a negative coexistence fence','  async function sendSubmittedText(');
const send=section(content,'  async function sendSubmittedText(','  const GOAL_MARKER_INSTRUCTION');
const draft=section(content,'  async function requestGoalDraft(', '  /**\n   * Types a ready draft');
const open=section(worker,'  async goal_open(', '  /**\n   * The same two settings');
const plan=section(worker,'  async pla_plan(', '  async goal_open(');
(async()=>{
  // Reproduce original collision using the two original shipped listeners.
  const old=world();
  old.run(read(parent,'fiber.js'),'parent'); assert.equal(old.window.__clfFiberHelper.version,24);
  old.run(legacy('fiber.js'),'upstream'); assert.equal(old.window.__clfFiberHelper.version,22);
  assert.equal(old.listeners.get('message').size,1);
  old.run(read(parent,'fiber.js'),'parent again'); assert.equal(old.window.__clfFiberHelper.version,24);
  assert.equal(old.listeners.get('message').size,1);
  // Both orders: independent observers, never remove the other owner's listener.
  for(const order of [0,1]){
    const w=world();
    if(order){w.run(actual('fiber.js'),'PLA');w.run(legacy('fiber.js'),'COS');}
    else{w.run(legacy('fiber.js'),'COS');w.run(actual('fiber.js'),'PLA');}
    const foreign=w.window.__clfFiberHelper.listener,own=w.window.__plaFiberHelper.listener;
    assert.equal(w.window.__clfFiberHelper.version,22);assert.equal(w.window.__plaFiberHelper.version,24);
    assert.notEqual(foreign,own);assert.equal(w.listeners.get('message').size,2);
    w.run(actual('fiber.js'),'PLA refresh');
    assert.equal(w.window.__clfFiberHelper.listener,foreign);
    assert.notEqual(w.window.__plaFiberHelper.listener,own);assert.equal(w.listeners.get('message').size,2);
    w.run(driver,'actual content driver');
    assert.equal(await w.ctx.plaCheckModeDriver(),false);
    assert.ok(w.posts.some(p=>p.source==='pla-mode-driver-reply'&&p.foreign===true));
    w.message({source:'pla-mode-driver-ask',nonce:'bad-origin'},w.window,'https://example.invalid');
    assert.ok(!w.posts.some(p=>p.nonce==='bad-origin'));
  }
  // Usage observer: if upstream is present, don't attach or replace its wrappers.
  const u=world();u.run(legacy('usage.js'),'COS usage');const foreignFetch=u.window.fetch, foreignSocket=u.window.WebSocket;
  u.run(actual('usage.js'),'PLA usage hold');assert.equal(u.window.fetch,foreignFetch);assert.equal(u.window.WebSocket,foreignSocket);
  assert.equal(u.window.__plaUsageObserver,undefined);
  // PLA first, then CoS, then PLA refresh: don't form an ever growing wrapper chain.
  const v=world();v.run(actual('usage.js'),'PLA usage');assert.ok(v.window.__plaUsageObserver);
  v.run(legacy('usage.js'),'COS usage');const topFetch=v.window.fetch,topSocket=v.window.WebSocket;
  v.run(actual('usage.js'),'PLA usage refresh');v.window.__plaUsageObserver.refresh();
  assert.equal(v.window.fetch,topFetch);assert.equal(v.window.WebSocket,topSocket);
  // Isolated PLA on its own page: valid proof, exact nonce, origin, and scope.
  const w=world();w.run(actual('fiber.js'),'PLA');w.run(driver,'content driver');
  assert.equal(await w.ctx.plaCheckModeDriver(),true);
  const m=world();m.run(driver,'content driver');
  const absent=m.ctx.plaCheckModeDriver();const nonce=m.posts.at(-1).nonce;
  m.message({source:'pla-mode-driver-reply',nonce:'wrong',foreign:false});
  m.message({source:'pla-mode-driver-reply',nonce,foreign:false},m.window,'https://example.invalid');
  m.message({source:'pla-mode-driver-reply',nonce,foreign:false},{});
  m.message({source:'pla-mode-driver-reply',nonce,foreign:0});
  assert.equal(await absent,false,'missing valid proof must hold');
  assert.equal(m.listeners.get('message').size,0,'timeout releases listener');
  // Actual native-send adapter never dispatches or authorizes on conflict.
  let sent=0,authorized=0,clicks=0,injectForeign=false;
  Object.assign(w.ctx,{matchesSubmittedUser:()=>true,currentCoreMention:()=>null,pageViewChecks:new Set(),
    CLF_DOM:{send:async options=>{sent++;if(injectForeign)w.run(legacy('fiber.js'),'late foreign');
      if(await options.beforeSend(options.stillCurrent)===true){clicks++;return true;}return false;}}});
  w.run(send,'actual send adapter');
  const go=()=>w.ctx.sendSubmittedText(()=>true,true,async()=>{authorized++;return true;});
  assert.equal(await go(),true);assert.equal(clicks,1);assert.equal(authorized,1);
  injectForeign=true;assert.equal(await go(),false);assert.equal(clicks,1);assert.equal(authorized,1);
  assert.equal(await go(),false);assert.equal(sent,2);assert.equal(authorized,1);
  // Actual Goal request don't spend helper request; preserve exact owed claim and retry cadence.
  let asks=0,retry=0,phase=null,allowed=false;
  const gc=vm.createContext({plaCheckModeDriver:async()=>allowed,PLA_DRIVER_HOLD:'held',goalTypingSince:10,
    conversationId:'chat-a',goalDraft:null,setGoalPhase:(...p)=>phase=p, retryGoalDraft:(t,wait)=>{assert.equal(t,'turn-a');assert.equal(wait,true);retry++;},
    ask:async()=>{asks++;return {ok:false,data:{error:'pla_mode_driver_conflict',retryable:true}};},plaFinishEvidenceFor:()=>null});
  vm.runInContext(draft,gc);
  await gc.requestGoalDraft('turn-a',()=>true);assert.equal(asks,0);assert.equal(retry,1);assert.equal(phase[0],'settling');
  allowed=true;await gc.requestGoalDraft('turn-a',()=>true);assert.equal(asks,1);assert.equal(retry,2);
  await gc.requestGoalDraft('turn-a',()=>false);assert.equal(asks,1);
  // Worker admission is tied to exact source document and repeated ownership check.
  let own=true,probe=true,retire=false,calls=0,probes=[];
  const wc=vm.createContext({load:async()=>{},ownsDocument:()=>own,tabReply:async(t,m,o)=>{probes.push({t,m,o});if(retire)own=false;return {ok:probe};},
    call:async()=>{calls++;return {ok:true};},goalMode:()=>({}),MODEL_REQUEST_TIMEOUT_MS:1000,
    cleanConversationId:x=>x, noteTabConversation:async()=>{}});
  vm.runInContext('globalThis.open=({'+open+'}).goal_open;globalThis.plan=({'+plan+'}).pla_plan;',wc);
  const source={tab:7,documentId:'doc-a'};
  assert.equal((await wc.open({text:'goal'},null,source)).ok,true);assert.equal(calls,1);
  assert.equal(probes[0].t,7);assert.equal(probes[0].o.documentId,'doc-a');
  probe=false;assert.equal((await wc.open({text:'goal'},null,source)).error,'pla_mode_driver_conflict');assert.equal(calls,1);
  for(const action of ['draft','commit','queue']){
    assert.equal((await wc.plan({conversationId:'chat-a',action},null,source)).error,'pla_mode_driver_conflict');
  }
  assert.equal(calls,1);
  assert.equal((await wc.plan({conversationId:'chat-a',action:'status'},null,source)).ok,true);
  assert.equal((await wc.plan({conversationId:'chat-a',action:'cancel'},null,source)).ok,true);
  probe=true;retire=true;assert.equal((await wc.open({text:'goal'},null,source)).error,'pla_mode_driver_conflict');assert.equal(calls,3);
  // New names are ours: old UI selector and storage keys are not adopted.
  const css=actual('overlay.css');
  assert.ok(css.includes('[data-pla-clf-stage]'));assert.ok(!css.includes('[data-clf-stage]'));
  assert.ok(content.includes('pla-clf-goal-spent-v1'));assert.ok(!content.includes("'clf-goal-spent-v1'"));
  const headers=s=>[...s.matchAll(/'x-extension-[\w-]+'/g)].map(m=>m[0]);
  assert.ok(headers(worker).length>0);assert.deepEqual(headers(worker),headers(read(parent,'background.js')));
  assert.ok(worker.includes("target && reason === 'goal'"));
  console.log('PASS original 24/22 listener collision, both orders, owner-only refresh, usage wrapper non-stacking, exact proof/timeout, native send and late conflict veto, durable retry, exact-document Goal/Plan guard, namespace and unchanged headers');
})().catch(e=>{console.error(e);process.exitCode=1;});
