// Exact-source regression: synthetic messages, mock transport, no browser/site access.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const read=root=>fs.readFileSync(path.join(root,'extension/content.js'),'utf8');
const next=read(process.argv[2]),old=read(process.argv[3]);
const slice=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,`${a} / ${b}`);return s.slice(i,j);};
let passed=0;
const pass=name=>{passed++;console.log('PASS '+name);};
const tick=()=>new Promise(r=>setImmediate(r));
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';

function askWorld(src){
  let route=A,fail=false;
  const listeners=new Set(),posts=[];
  const window={addEventListener:(_n,f)=>listeners.add(f),removeEventListener:(_n,f)=>listeners.delete(f),
    postMessage(data){if(fail)throw Error('transport');posts.push(data);}};
  const ctx=vm.createContext({window,location:{origin:'https://example.invalid'},alive:true,epoch:1,conversationId:A,
    fiberAsking:null,fiberAskingScope:null,FIBER_REPLY:'fixture-reply',FIBER_ASK:'fixture-ask',FIBER_VERSION:24,FIBER_TIMEOUT_MS:100,
    FIBER_MAX_TURNS:200,FIBER_MAX_ROWS:200,readTurnCalls:r=>r,readDescriptor:r=>r,
    CLF_DOM:{conversationId:()=>route,connectorNames:()=>[],connectorApps:()=>[]},setTimeout,clearTimeout});
  vm.runInContext(slice(src,'  function askFiber() {','  /**\n   * Refreshes the cache.'),ctx);
  const answer=(post,turns=[],origin='https://example.invalid')=>{
    for(const f of [...listeners])f({source:window,origin,data:{source:'fixture-reply',nonce:post.nonce,scanToken:post.nonce,v:24,scanOk:true,turns,rows:[]}});
  };
  return {ctx,posts,listeners,answer,navigate(id){route=id;ctx.conversationId=id;ctx.epoch++;},fail(v){fail=v;}};
}

function refreshWorld(src){
  let frames=[],recovered=0,paint=0,repairs=0;
  const ctx=vm.createContext({alive:true,epoch:1,conversationId:A,generating:false,turnId:null,
    fiberPresent:null,fiberTurns:new Map(),fiberRows:new Map(),fiberScanToken:null,plaToolScannedAt:0,
    CLF_DOM:{conversationId:()=>A,messages:()=>[],turns:()=>[]},currentGenerationOwner:()=>null,
    askFiber:async()=>frames.shift(),repairFiberReader:async()=>{repairs++;return null;},
    stampedFiberTurn:()=>null,markedAs:()=>null,observed:{},paintPlaToolActivity:()=>paint++,
    retryAfterHelperReturned:()=>recovered++,plaToolPage:()=>true,renderStreams:()=>{}});
  vm.runInContext(slice(src,'  async function refreshFiber(','  /** What the page says about this block'),ctx);
  const frame=(turns=[],rows=new Map())=>frames.push({turns,rows,scanToken:'fixture-'+Math.random()});
  return {ctx,frame,recovered:()=>recovered,paint:()=>paint,repairs:()=>repairs};
}

function receiptWorld(src){
  let now=10000,scans=0,turns=[];
  const ctx=vm.createContext({Date:{now:()=>now},plaToolPage:()=>true,clearPlaToolActivity:()=>{},
    plaToolSnapshot:{here:A,calls:[]},plaToolScannedAt:0,plaToolAttemptAt:0,plaToolRefreshing:false,
    document:{hidden:false},generating:false,fiberAsking:null,fiberPresent:true,
    CLF_DOM:{conversationId:()=>A,presentationTurns:()=>turns},presentationScrollActive:()=>false,
    fiberTurnFor:t=>t.evidence,FIBER_MAX_CALLS:200,restorePlaReceiptClocks:()=>{},
    plaMergeReceipt:(prev,c)=>({...c,answered:!!prev?.answered||c.answered}),refreshFiber:async()=>{scans++;}});
  vm.runInContext(slice(src,'  function refreshPlaToolStatus(here)','  function readPlaToolStatus(here)'),ctx);
  return {ctx,scans:()=>scans,setTime:t=>now=t,setTurns:t=>turns=t};
}

function decisionWorld(src){
  let route=null,now=10000,rows=[],turns=[],requests=[],replies=[],nativeBusy=false;
  const ctx=vm.createContext({alive:true,epoch:1,desktopDecision:null,pendingTools:0,stopRequestedAt:0,fiberAsking:null,
    fiberTurns:new Map(),fiberScanToken:'scan',Date:{now:()=>now},retiredMessages:new Set(),isStale:()=>false,
    CLF_DOM:{conversationId:()=>route,messages:()=>rows,turns:()=>turns,generating:()=>nativeBusy},
    stampedFiberTurn:p=>p?.evidence||null,acceptedTemporaryDecisionUser:()=>false,
    ask:async(msg,current)=>{assert.ok(!current||current());requests.push({...msg});const reply=replies.shift();if(reply instanceof Error)throw reply;return reply;}});
  const start=src.includes('  function plaDecisionCurrent(')?'  function plaDecisionCurrent(':'  function publishDesktopDecision(decision) {';
  vm.runInContext(slice(src,start,'  function publishDesktopDecisionPartial()'),ctx);
  const decision={id:'decision-1',owner:'owner-1',messageId:'user-1',temporary:true,conversationId:null,epoch:1,
    text:'fixture prompt',response:'',publishing:false,scanUntil:100000,onTarget:()=>ctx.alive&&ctx.epoch===1&&route===decision.conversationId};
  ctx.desktopDecision=decision;
  function setPage({thread='thread-one',user=true,end=true,conflict=false,userId='user-1',calls=[]}={}){
    const u={id:userId,role:'user',node:{isConnected:true},text:'fixture prompt'};
    const a={id:'assistant-1',role:'assistant',node:{isConnected:true},text:'fixture answer'};
    const un={role:'user',nodes:[{contains:n=>n===u.node}],evidence:{conversationId:thread,messages:[{role:'user',messageId:userId}]}};
    const an={role:'assistant',nodes:[{contains:n=>n===a.node}],evidence:{conversationId:thread,conversationConflict:conflict,
      endMessageId:end?a.id:null,calls,messages:[{role:'assistant',messageId:a.id,rawText:'fixture answer'}]}};
    rows=user?[u,a]:[a];turns=user?[un,an]:[an];
  }
  return {ctx,decision,requests,replies,setPage,setTime:t=>now=t,changeRoute:r=>route=r,setBusy:b=>nativeBusy=b};
}

(async()=>{
  {const p=askWorld(old);p.fail(true);await p.ctx.askFiber();p.fail(false);assert.equal(await p.ctx.askFiber(),null);assert.equal(p.posts.length,0);pass('V6 reproduction: synchronous send failure leaves settled flight cached');}
  {const p=askWorld(next);p.fail(true);await p.ctx.askFiber();p.fail(false);const f=p.ctx.askFiber();assert.equal(p.posts.length,1);p.answer(p.posts[0],[{index:3}]);assert.equal((await f).turns[0].index,3);assert.equal(p.listeners.size,0);pass('V7 synchronous failure releases exact flight; fresh scan works');}
  {const p=askWorld(old);const first=p.ctx.askFiber();p.navigate(B);const second=p.ctx.askFiber();assert.equal(first,second);p.answer(p.posts[0],[{index:1}]);assert.equal((await second).turns[0].index,1);pass('V6 reproduction: cross-navigation reuse');}
  {const p=askWorld(next);const f=p.ctx.askFiber();assert.equal(p.ctx.askFiber(),f);p.navigate(B);const g=p.ctx.askFiber();assert.notEqual(f,g);assert.equal(p.posts.length,1);p.answer(p.posts[0],[{index:1}]);assert.equal(await f,null);await tick();assert.equal(p.posts.length,2);p.answer(p.posts[1],[{index:2}],'https://wrong.invalid');assert.equal(p.listeners.size,1);p.answer(p.posts[1],[{index:2}]);assert.equal((await g).turns[0].index,2);assert.equal(p.listeners.size,0);pass('same-scope single flight, navigation fences, foreign origin rejection and fresh scan');}
  {const w=refreshWorld(old);w.frame();assert.equal(await w.ctx.refreshFiber(null,true),true);assert.equal(w.recovered(),1);pass('V6 reproduction: empty frame reports usable and recovery');}
  {const w=refreshWorld(next);w.frame();assert.equal(await w.ctx.refreshFiber(null,true),false);assert.equal(w.ctx.fiberPresent,true);assert.equal(w.ctx.fiberTurns.size,0);assert.equal(w.recovered(),0);assert.equal(w.repairs(),0);w.frame([{index:1,conversationId:A}]);assert.equal(await w.ctx.refreshFiber(null,true),true);assert.equal(w.recovered(),1);assert.ok(w.ctx.plaToolScannedAt>0);w.frame([{index:2,conversationId:B}]);assert.equal(await w.ctx.refreshFiber(null,true),false);assert.equal(w.ctx.fiberTurns.size,0);w.frame([{index:3,conversationId:A},{index:3,conversationId:A}]);assert.equal(await w.ctx.refreshFiber(null,true),false);w.frame([{index:4,conversationId:A}]);assert.equal(await w.ctx.refreshFiber(null,true),true);assert.equal(w.recovered(),2);pass('empty/foreign/duplicate frames remain evidence-free; readable recovery resumes exactly once');}
  {const p=receiptWorld(old);p.ctx.paintPlaToolActivity();p.ctx.refreshPlaToolStatus(A);assert.equal(p.scans(),0);pass('V6 reproduction: cached paint postpones scan');}
  {const p=receiptWorld(next);p.ctx.paintPlaToolActivity();p.ctx.refreshPlaToolStatus(A);assert.equal(p.scans(),1);await tick();p.setTime(11000);p.ctx.paintPlaToolActivity();p.ctx.refreshPlaToolStatus(A);assert.equal(p.scans(),1);p.setTime(14000);p.ctx.paintPlaToolActivity();p.ctx.refreshPlaToolStatus(A);assert.equal(p.scans(),2);const n={isConnected:true,parentElement:{}};const call={source:'pla',tool:'fixture',messageId:'call-a',answered:false};p.setTurns([{role:'assistant',node:n,evidence:{conversationId:A,displayCalls:[call]}}]);p.ctx.paintPlaToolActivity();assert.equal(p.ctx.plaToolSnapshot.calls[0].answered,false);p.setTurns([{role:'assistant',node:n,evidence:{conversationId:A,displayCalls:[{...call,answered:true}]}}]);p.ctx.paintPlaToolActivity();assert.equal(p.ctx.plaToolSnapshot.calls[0].answered,true);pass('repaint cannot starve real refresh; attempt throttle retained; exact late receipt updates');}
  {const p=decisionWorld(old);p.setPage({end:false});p.ctx.completeDesktopDecision();p.setPage({user:false});p.ctx.completeDesktopDecision();assert.equal(p.decision.response,'');pass('V6 reproduction: collapsed temporary exact user lost');}
  {const p=decisionWorld(next);p.setPage({end:false});p.ctx.completeDesktopDecision();assert.equal(p.decision.providerThread,'thread-one');assert.equal(p.requests.length,0);p.setPage({user:false,thread:'wrong'});p.ctx.completeDesktopDecision();assert.equal(p.decision.response,'');p.setPage({user:false});p.replies.push({data:{ok:true}});p.ctx.completeDesktopDecision();await tick();assert.equal(p.decision.response,'fixture answer');assert.equal(p.decision.accepted,true);assert.equal(p.requests.length,1);pass('collapsed helper joins only previously exact thread; wrong thread rejected');}
  {const p=decisionWorld(next);p.setPage({user:false});p.ctx.completeDesktopDecision();assert.equal(p.decision.response,'');p.setPage({user:false,thread:null});p.ctx.completeDesktopDecision();assert.equal(p.decision.response,'');p.setPage({userId:'other-user'});p.ctx.completeDesktopDecision();assert.equal(p.decision.response,'');p.setPage({conflict:true});p.ctx.completeDesktopDecision();assert.equal(p.decision.response,'');pass('no pin/null route/wrong accepted user/conflicting turn remain blocked');}
  {const p=decisionWorld(next);p.setPage({end:true});p.replies.push(null,{data:{ok:true}});p.ctx.completeDesktopDecision();await tick();assert.equal(p.requests.length,1);p.ctx.maintainPlaDesktopDecision();assert.equal(p.requests.length,1);p.setTime(11000);p.ctx.maintainPlaDesktopDecision();await tick();assert.equal(p.requests.length,2);assert.deepEqual(p.requests[0],p.requests[1]);assert.equal(p.decision.accepted,true);p.setTime(15000);p.ctx.maintainPlaDesktopDecision();await tick();assert.equal(p.requests.length,2);pass('lost local transport reply retries only same exact payload; no duplicate after ACK');}
  {const p=decisionWorld(next);p.setPage();p.replies.push(new Error('fixture'),null,null);p.ctx.completeDesktopDecision();await tick();for(const t of [11000,13000,16000,19000]){p.setTime(t);p.ctx.maintainPlaDesktopDecision();await tick();}assert.equal(p.requests.length,3);assert.ok(p.requests.every(r=>r.response==='fixture answer'));pass('transport retries capped at three despite repeated observation');}
  {const p=decisionWorld(next);p.setPage();p.replies.push({ok:false,status:409,data:{ok:false}});p.ctx.completeDesktopDecision();await tick();p.setTime(15000);p.ctx.maintainPlaDesktopDecision();await tick();assert.equal(p.requests.length,1);assert.equal(p.decision.publishStopped,true);pass('explicit refusal is not retried');}
  {const p=decisionWorld(next);p.setPage();p.replies.push(null);p.ctx.completeDesktopDecision();await tick();p.ctx.epoch++;p.setTime(15000);p.ctx.maintainPlaDesktopDecision();await tick();assert.equal(p.requests.length,1);pass('navigated helper cannot republish old response');}
  {const p=decisionWorld(next);assert.equal(p.ctx.maintainPlaDesktopDecision(),true);assert.equal(p.ctx.maintainPlaDesktopDecision(),false);p.setTime(12000);assert.equal(p.ctx.maintainPlaDesktopDecision(),true);p.setTime(100000);assert.equal(p.ctx.maintainPlaDesktopDecision(),false);assert.ok(next.includes('|| pendingSendEvidence || pendingDecisionEvidence)'));pass('idle helper scan reuses original observe tick, throttled and deadline bounded');}
  assert.ok(next.includes('if (presentationOnly) return readableScan;'));
  assert.ok(next.includes('if (!await plaCheckModeDriver() || !stillCurrent())'));
  console.log(`${passed} source-level regression groups PASS`);
})().catch(e=>{console.error(e);process.exitCode=1;});
