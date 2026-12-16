// Display ownership delivery: retain all historical receipt/clock/stage projection assertions; replace only the obsolete fallback-renderer assertion.
// Offline browser fixture for R5. No signed-in Chrome profile, network or engine.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const stage=process.argv[2];if(!stage)throw Error('Pass R5 dev stage');
const load=name=>fs.readFileSync(path.join(stage,'extension',name),'utf8');
const content=load('content.js'),view=load('pla-view.js');
const section=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,'Missing '+a+' / '+b);return s.slice(i,j);};

const vm=require('node:vm');
const fiber=load('fiber.js');
assert.ok(fiber.includes('const VERSION = 24;'));
assert.ok(content.includes('const FIBER_VERSION = 24;'));
const state=section(content,'  const PLA_RETURN_WAIT_MS=','  function readPlaDisplayCalls(raw)');
const receipt=vm.runInNewContext(state+'\n({plaMergeReceipt,plaReceiptPresentation,plaReceiptTime,plaAdoptReceiptClock})');
const baseTime=1_800_000_000_000;
const raw={source:'pla',tool:'capability_search',messageId:'call-a',answered:false,createTime:baseTime/1000,returnedTime:null};
const first=receipt.plaMergeReceipt(null,raw,baseTime);
assert.equal(first.deadline,baseTime+60_000);
assert.equal(receipt.plaReceiptPresentation(first,baseTime+59_999).state,'waiting');
assert.equal(receipt.plaReceiptPresentation(first,baseTime+60_000).state,'expired');
assert.equal(receipt.plaReceiptPresentation(first,baseTime).timeKind,'调用时间');
const repoll=receipt.plaMergeReceipt(first,{...raw,createTime:null},baseTime+70_000);
assert.equal(repoll.deadline,first.deadline);
assert.equal(receipt.plaReceiptPresentation(repoll,baseTime+70_000).state,'expired');
const late=receipt.plaMergeReceipt(repoll,{...raw,answered:true,returnedTime:(baseTime+80_000)/1000},baseTime+80_001);
assert.equal(receipt.plaReceiptPresentation(late,baseTime+80_001).state,'returned');
assert.equal(receipt.plaReceiptPresentation(late,baseTime+80_001).timeKind,'回传时间');
assert.match(receipt.plaReceiptPresentation(late,baseTime+80_001).timeLabel,/^\d{2}:\d{2}:\d{2}$/);
const missing=receipt.plaMergeReceipt(null,{...raw,createTime:null},baseTime);
assert.equal(receipt.plaReceiptPresentation(missing,baseTime).state,'expired','unrestored clock must not falsely restart yellow');
const restored=receipt.plaAdoptReceiptClock(missing,baseTime-65000,baseTime);
assert.equal(receipt.plaReceiptPresentation(restored,baseTime).state,'expired');
assert.equal(receipt.plaReceiptPresentation(restored,baseTime).timeKind,'首次观察');
assert.equal(restored.deadline,baseTime-5000);
const fresh=receipt.plaAdoptReceiptClock(missing,baseTime,baseTime);
assert.equal(receipt.plaReceiptPresentation(fresh,baseTime+59999).state,'waiting');
assert.equal(receipt.plaReceiptPresentation(fresh,baseTime+60000).state,'expired');
assert.equal(receipt.plaReceiptPresentation(receipt.plaAdoptReceiptClock(missing,null,baseTime),baseTime).state,'expired');
assert.equal(receipt.plaMergeReceipt(missing,raw,baseTime+10_000).deadline,missing.deadline);
const confirmed=receipt.plaMergeReceipt(missing,{...raw,createTime:null,answered:true},baseTime+30_000);
assert.equal(receipt.plaReceiptPresentation(confirmed,baseTime+30_000).timeKind,'确认时间');
assert.equal(receipt.plaMergeReceipt(confirmed,{...raw,answered:false},baseTime+90_000).answered,true);
assert.equal(receipt.plaReceiptTime(2,baseTime),null);
assert.equal(receipt.plaReceiptTime(baseTime+100_000,baseTime),null);
const evidence=section(fiber,'  // Presentation-only receipt from an exact already-mounted tool source relation.','  function shellRequestMetadata(');
const typed=section(fiber,'  function viewCallsOf(','  function shellConversation(');
const helpers={
  str:v=>typeof v==='string'&&v?v:null,num:v=>Number.isFinite(v)?v:null,
  requestOf:m=>m?.request||null,resultOf:m=>m?.result||null,
  plaDisplayPathSource:p=>p?.split('/')[1]||null,
  plaDisplayResultSource:r=>r?.app||null,
  plaDisplaySource:s=>['pla','cos'].includes(s)?s:null,
  toolName:p=>p?.split('/').at(-1)||null,
  conflictingRequestScope:(a,b)=>!!a.scope&&!!b.scope&&a.scope!==b.scope,
  ownServerName:s=>s==='cos',MAX_CALLS:200
};
const extract=vm.runInNewContext(evidence+'\n'+typed+'\n({plaDisplayReceiptEvidence,viewCallsOf})',helpers);
const invocation={type:'mcp-tool-call',callId:'call-a',completed:false,invocation:{server:'pla',tool:'capability_search'},widgetStateSource:{messageId:'result-a'}};
const sources=new Map();
const display=extract.viewCallsOf(null,true,{items:[{type:'chatgpt-reasoning-group',items:[invocation]}],status:'complete'},sources);
assert.equal(display.length,1);
assert.equal(display[0].answered,false,'complete turn never confirms individual call');
assert.equal(extract.viewCallsOf(null,true,{items:[{...invocation,completed:true}],status:'complete'})[0].answered,false,'completed invocation is not return evidence');
assert.equal(display[0].createTime,null);
const asked={request:{path:'/pla/capability_search',messageId:'call-a',requestId:'req-a',createTime:baseTime/1000},scope:'req-a'};
const response={author:{role:'tool',name:'api_tool.call_tool'},recipient:'all',status:'finished_successfully',scope:'req-a',result:{app:'pla',resource:'/pla/capability_search'},create_time:(baseTime+5000)/1000};
const get=(resp=response,src=sources,selected=new Set(['result-a']),req=asked)=>extract.plaDisplayReceiptEvidence(display,src,selected,id=>id==='call-a'?req:id==='result-a'?resp:null).get('call-a');
assert.equal(get().answered,true);
assert.equal(get().createTime,baseTime/1000);
assert.equal(get().returnedTime,(baseTime+5000)/1000);
assert.equal(get({...response,scope:'other'}).answered,false);
assert.equal(get({...response,result:{app:'cos',resource:'/cos/capability_search'}}).answered,false);
assert.equal(get({...response,result:{app:'pla',resource:'/pla/diagnose_client'}}).answered,false);
assert.equal(get({...response,status:'in_progress'}).answered,false);
assert.equal(get({...response,author:{role:'assistant',name:'api_tool.call_tool'}}).answered,false);
assert.equal(get(response,sources,new Set()).answered,false);
assert.equal(get(response,new Map([['call-a',{id:'result-a',source:'pla',tool:'capability_search'}],['call-b',{id:'result-a',source:'pla',tool:'capability_search'}]])).answered,false);
assert.equal(get(response,sources,new Set(['result-a']),{...asked,request:{...asked.request,path:'/pla/diagnose_client'}}),undefined);
const duplicates=new Map();
assert.equal(extract.viewCallsOf(null,true,{items:[invocation,invocation]},duplicates).length,0);
assert.equal(duplicates.size,0);
assert.equal(get(null).answered,false);
const textOnly=new Map();
const textDisplay=extract.viewCallsOf(null,true,{items:[{...invocation,widgetStateSource:undefined}]},textOnly);
const directRsp={...response,metadata:{parent_id:'call-a',request_id:'req-a'}};
const direct=(resp=directRsp,extra=null,req=asked)=>{
  const map=new Map([['call-a',req],['result-a',resp]]);
  if(extra)map.set('duplicate',extra);
  return extract.plaDisplayReceiptEvidence(textDisplay,textOnly,new Set(map.keys()),id=>map.get(id)||null).get('call-a');
};
assert.equal(direct().answered,true,'ordinary tool with no widget and exact unique response');
assert.equal(direct({...directRsp,metadata:{...directRsp.metadata,parent_id:'other-call'}}).answered,false);
assert.equal(direct({...directRsp,metadata:{...directRsp.metadata,request_id:'other-request'}}).answered,false);
assert.equal(direct(directRsp,{...asked,request:{...asked.request,messageId:'duplicate'}}).answered,false,'same tool and request scope is ambiguous');
assert.equal(direct(directRsp,{...directRsp}).answered,false,'duplicate response is ambiguous');
const worker=load('background.js');
const clockCode=section(worker,'// Extension-only durable timing anchors.','chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {');
const clock=vm.runInNewContext(clockCode+'\n({plaClockMerge,plaClockInputs})',{cleanConversationId:x=>typeof x==='string'&&/^[a-f0-9-]{8,64}$/i.test(x)?x:null});
const key1='a'.repeat(64),key2='b'.repeat(64);
const entry={key:key1,call:{messageId:'call-a',source:'pla',tool:'capability_search',firstSeenAt:baseTime}};
const firstClock=clock.plaClockMerge(undefined,[entry],baseTime);
assert.equal(firstClock.records[key1],baseTime);
const reloadClock=clock.plaClockMerge(firstClock.records,[{...entry,call:{...entry.call,firstSeenAt:baseTime+65000}}],baseTime+65000);
assert.equal(reloadClock.anchors[0].firstSeenAt,baseTime);
assert.equal(reloadClock.changed,false);
const otherClock=clock.plaClockMerge(reloadClock.records,[{key:key2,call:{...entry.call,firstSeenAt:baseTime+65000}}],baseTime+65000);
assert.equal(otherClock.anchors[0].firstSeenAt,baseTime+65000);
assert.equal(clock.plaClockMerge({'bad':0},[entry],baseTime),null);
assert.equal(clock.plaClockInputs({conversationId:'11111111-1111-4111-8111-111111111111',calls:[entry.call,entry.call]},baseTime),null);
assert.equal(Object.keys(otherClock.records).length,2);
assert.ok(Object.values(otherClock.records).every(Number.isSafeInteger),'storage contains timing only');
const legacy=section(fiber,'  function resultParentsOf(','  /** Exact number of this app');
const legacyCalls=section(fiber,'  function callsOf(','  /**\n   * The per-turn call evidence');
const rawLegacy=vm.runInNewContext(evidence+'\n'+legacy+'\n'+legacyCalls+'\n({callsOf})',{
  ...helpers,identify:(q,r)=>q.path?.split('/').at(-1)===r?.resource?.split('/').at(-1)?q.path.split('/').at(-1):null,
  ownResult:r=>r?.app==='cos',ownRequestPath:p=>p?.startsWith('/cos/')
});
const rawAsked={...asked,id:'call-a',author:{role:'assistant'},recipient:'api_tool.call_tool',metadata:{request_id:'req-a'}};
const rawResult={...directRsp,id:'result-a',metadata:{parent_id:'call-a',request_id:'req-a'}};
assert.equal(rawLegacy.callsOf([rawAsked,rawResult],new Map(),true)[0].answered,true);
assert.equal(rawLegacy.callsOf([rawAsked,{...rawResult,status:'in_progress'}],new Map(),true)[0].answered,false);
assert.equal(rawLegacy.callsOf([rawAsked,rawResult,{...rawResult,id:'result-b'}],new Map(),true)[0].answered,false);
assert.equal(rawLegacy.callsOf([rawAsked,rawResult],new Map([['call-a',false]]),true)[0].answered,false);
assert.equal(rawLegacy.callsOf([rawAsked,rawResult],new Map([['call-a',true]]),true)[0].answered,true);
console.log('PASS exact receipt / role / source / tool / scope / duplicate / no nearest or whole-turn inference; time and 60s boundary, late arrival, monotonic confirmation');

const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const activity=section(content,'  // Display-only projection of verified CoS Fiber evidence','  globalThis.PLA_COS_TOOL_STATUS=Object.freeze')+
  '  globalThis.PLA_COS_TOOL_STATUS=Object.freeze({read:readPlaToolStatus,render:renderPlaToolStatus,onClockChange:fn=>{plaReceiptClockNotify=fn;}});';
const modePort=section(content,'  // Read-only projection of the original CoS stage.','  let stagePanel = null;');
assert.ok(modePort.includes('globalThis.PLA_COS_STAGE_STATUS = Object.freeze'));
assert.match(section(content,'  function injectStage() {','  async function retireUnsentCompaction'), /^  function injectStage\(\) \{\s*removeStagePanel\(\);\s*\}\s*$/);
if(content.includes('function currentPlaAutomaticMention()')){
  assert.ok(content.includes('sendSubmittedText(sendingTarget, true, null, null, matchesSubmittedUser, null, null, currentPlaAutomaticMention())'));
  assert.ok(content.includes('}, null, matchesSubmittedUser, null, null, currentPlaAutomaticMention());\n      if (!onDocument() || !sendAttempted) return;')||content.includes('currentPlaAutomaticMention(), since=>sentRequestSince(since,forEpoch), false, onDocument);'));
}else{
  assert.ok(content.includes('sendSubmittedText(sendingTarget, true, null, null, matchesSubmittedUser, null, null, null)'));
  assert.ok(content.includes('}, null, matchesSubmittedUser, null, null, null);\n      if (!onDocument() || !sendAttempted) return;'));
}
const icons=section(content,'  const TOOL_ICON_PATHS = {','  // ----------------------------------------------------------- fiber evidence');
const details=section(content,'  function streamToolDetails(entry) {','  const detailKey =');
const renderer=section(content,'  function streamRow(entry, expandedTools) {',"  /** The app's own reload/reopen notices");
const update=section(view,'  function update(data) {','  function valid()');
const markup=section(view,'  const button = document.createElement("button");','  const modes');
const style=section(view,'  style.textContent =','  const button = document.createElement("button");');
const stages=section(content,'  function stageView(input) {','  // Read-only projection of the original CoS stage.');
const harness='(()=>{'+
  'const location={origin:"https://chatgpt.com",pathname:"/c/a",search:"",hash:""};'+
  'const chrome={runtime:{sendMessage:m=>window.__receiptClock(m)}};'+
  'let alive=true,conversationId='+JSON.stringify(A)+',route=conversationId,fiberPresent=true,fiberAsking=false,generating=false,epoch=1,turns=[],scans=0,panelOpens=0,active=true,modeMatched=false;'+
  'let job=null,operationProgress=null,lastChangeAt=Date.now(),nativePhase="",goalConfig=null,goalPhase="",goalError="",goalRetryWaitMs=0,goalDraft=null,dismissedGoalStage="";'+
  'const compactionSummaryProgress=()=>null,goalStageDismissKey=v=>v.kind==="goal-done"?"done":"";'+
  'const FIBER_MAX_CALLS=200,TOOL_NAME=/^[a-z0-9_.-]{1,64}$/i,CLF_DOM={conversationId:()=>route,presentationTurns:()=>turns,generating:()=>generating},fiberTurnFor=t=>t.evidence;'+
  'const presentationScrollActive=()=>false,desktopDecisionChat=()=>false,t=(k,f,...x)=>f.replace("$1",x[0]),tn=(k,n,s,p)=>(n===1?s:p).replace("$1",n);'+
  'const SHOW_TIMES=false,clockText=()=>"",browserRepairRow=()=>false,detailCacheGet=()=>null,detailKey=()=>"",renderRecordedDetail=()=>{},requestRecordedDetail=()=>{},setAttr=(n,k,v)=>n.setAttribute(k,v);'+
  'const refreshFiber=async(a,b)=>{if(a!==null||b!==true)throw Error("not presentation only");scans++;paintPlaToolActivity();};'+
  icons+details+renderer+activity+stages+modePort+
  'const host=document.getElementById("pla-companion-entry"),root=host.attachShadow({mode:"open"}),style=document.createElement("style"),shell=document.createElement("div");shell.className="shell";'+
  'const routeId=()=>route,scheduleLayout=()=>{},openPlaPanel=async()=>{panelOpens++;};'+style+markup+
  'const labels={connected:"在线",runtime_unavailable:"Runtime离线",incompatible:"版本不兼容",bridge_unavailable:"桥未连接",checking:"检查中"},outcomes={success:"成功",failed:"失败",unknown:"终态未确认"},callTime=()=>"";'+update+
  'root.append(style,shell);shell.append(monitorRow,activityDetails);button.addEventListener("click",openPlaPanel);'+
  'window.fixture={paint:paintPlaToolActivity,render:renderToolStatus,update,setRoute:x=>route=x,adopt:x=>{conversationId=x;clearPlaToolActivity();},setFiber:v=>fiberPresent=v,setNative:v=>generating=v,setGoal:(c,p,d)=>{goalConfig=c;goalPhase=p;goalDraft=d;},setTurns:x=>turns=x.map(t=>({role:"assistant",node:document.getElementById(t.node),evidence:{conversationId:t.conversationId,conversationConflict:t.conflict,displayCalls:readPlaDisplayCalls(t.calls)}})),stats:()=>({panelOpens,scans,modeMatched}),read:readPlaToolStatus,claimed:()=>{const s=readPlaModeStage(route)?.stage;return !!s&&plaModeStageClaimed(s);},waitClaimed:()=>plaModeStageClaimed({kind:"wait"}),age:()=>{lastChangeAt=Date.now()-4000;}};})();';
const calls=[{source:'pla',tool:'capability_invoke',messageId:'p',answered:true,createTime:Date.now()-65000,returnedTime:Date.now()-64000},{source:'cos',tool:'exec_command',messageId:'c',answered:false,createTime:Date.now()-62000}];
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking']});
 try{
  const page=await browser.newPage({viewport:{width:900,height:720}});
  await page.route('**/*',route=>route.abort());
  await page.setContent('<main style="max-width:740px;margin:auto"><section id="answer">Original answer</section><section id="second">Second answer</section><form><div id="pla-companion-entry" data-placement="integrated"></div><textarea id="draft">Preserved native draft</textarea><button>Send</button></form></main><script>window.nativeSends=0;document.querySelector("form").addEventListener("submit",e=>{e.preventDefault();window.nativeSends++});</script>');
  page.on('pageerror',error=>console.error(error));
  const clockStore=new Map();
  const clockKey=(here,call)=>JSON.stringify([here,call.messageId,call.source,call.tool]);
  await page.exposeFunction('__receiptClock',message=>{
    const anchors=message.calls.map(call=>{
      const key=clockKey(message.conversationId,call),firstSeenAt=Math.min(clockStore.get(key)??call.firstSeenAt,call.firstSeenAt);
      clockStore.set(key,firstSeenAt);return {...call,firstSeenAt};
    });
    return {ok:true,conversationId:message.conversationId,anchors};
  });
  await page.addScriptTag({content:harness});
  const status=page.locator('#pla-companion-entry'),toggle=status.locator('.activity-toggle'),details=status.locator('.activity-details');
  const paint=async(entries,route=A)=>page.evaluate(({entries,route})=>{fixture.setRoute(route);fixture.setTurns(entries);fixture.paint();fixture.render();},{entries,route});
  const turn=(node,calls,conversationId=A,conflict=false)=>({node,calls,conversationId,conflict});
  await page.evaluate(()=>fixture.update({state:'connected',scope:'unmatched',binding_state:'pending'}));
  assert.match(await toggle.innerText(),/等待工具调用/);
  await toggle.click();assert.equal(await details.isVisible(),true);assert.match(await details.innerText(),/尚未观察到/);assert.equal((await page.evaluate(()=>fixture.stats())).panelOpens,0);
  await status.locator('.monitor').click();assert.equal((await page.evaluate(()=>fixture.stats())).panelOpens,1);
  const nearDeadline={...calls[0],messageId:'wait',answered:false,createTime:Date.now()-58_500,returnedTime:null};
  await paint([turn('answer',[nearDeadline])]);
  const stateNode=status.locator('.activity-state');
  assert.match(await toggle.innerText(),/等待回传.*\d{2}:\d{2}:\d{2}/);
  assert.equal(await stateNode.getAttribute('data-return-state'),'waiting');
  const colorMatches=async variable=>stateNode.evaluate((n,v)=>{const ref=document.createElement('span');ref.style.color='var('+v+')';n.parentNode.append(ref);const actual=getComputedStyle(n).color,expected=getComputedStyle(ref).color;ref.remove();return actual===expected;},variable);
  assert.equal(await colorMatches('--amber'),true);
  // The fixture sends no new scan/update: the deadline's own timer must repaint.
  await page.waitForFunction(()=>document.getElementById('pla-companion-entry').shadowRoot.querySelector('.activity-state').dataset.returnState==='expired',{},{timeout:5000});
  assert.match(await toggle.innerText(),/未确认回传/);
  assert.equal(await colorMatches('--muted'),true);
  await paint([turn('answer',[{...nearDeadline,answered:true,returnedTime:Date.now()}])]);
  assert.match(await toggle.innerText(),/回传成功.*\d{2}:\d{2}:\d{2}/);
  assert.equal(await colorMatches('--green'),true);
  assert.match(await stateNode.getAttribute('title'),/回传时间/);
  assert.equal(await stateNode.getAttribute('data-return-state'),'returned');
  assert.match(await details.innerText(),/回传成功/);
  const noTime={...nearDeadline,messageId:'old-no-timestamp',createTime:null,returnedTime:null};
  clockStore.set(clockKey(A,noTime),Date.now()-65000);
  await page.evaluate(a=>fixture.adopt(a),A);
  await paint([turn('answer',[noTime])]);
  await page.waitForFunction(()=>document.getElementById('pla-companion-entry').shadowRoot.querySelector('.activity-state').title.startsWith('首次观察 ') );
  assert.equal(await stateNode.getAttribute('data-return-state'),'expired');
  // Recreate the route's display snapshot: a refresh/restoration must not restart yellow.
  await page.evaluate(a=>fixture.adopt(a),A);
  await paint([turn('answer',[noTime])]);
  await page.waitForFunction(()=>document.getElementById('pla-companion-entry').shadowRoot.querySelector('.activity-state').title.startsWith('首次观察 '));
  assert.equal(await stateNode.getAttribute('data-return-state'),'expired');
  // Same message id on a different exact conversation does not inherit its timestamp.
  await page.evaluate(b=>fixture.adopt(b),B);
  await paint([turn('second',[noTime],B)],B);
  await page.waitForFunction(()=>document.getElementById('pla-companion-entry').shadowRoot.querySelector('.activity-state').dataset.returnState==='waiting');
  await page.evaluate(a=>fixture.adopt(a),A);
  await paint([turn('answer',calls)]);assert.match(await toggle.innerText(),/CoS.*exec_command.*未确认回传/s);
  // Empty evidence and brief Fiber loss keep the current verified call.
  await paint([]);assert.match(await toggle.innerText(),/exec_command/);
  await page.evaluate(()=>{fixture.setFiber(false);fixture.paint();fixture.render();});assert.match(await toggle.innerText(),/exec_command/);
  await page.evaluate(()=>fixture.setFiber(true));
  await paint([turn('answer',[calls[0],{...calls[1],answered:true}])]);assert.match(await toggle.innerText(),/回传成功/);
  // The exact engine stage is projected, including the pre-send text.
  await page.evaluate(()=>{fixture.setGoal({mode:'goal',model:'gpt-test',backend:'chatgpt'},'requesting',null);fixture.render();});
  assert.match(await toggle.innerText(),/Goal.*Sending the answer/s);assert.equal(await page.evaluate(()=>fixture.claimed()),true);
  await page.evaluate(()=>{fixture.setGoal({mode:'goal',model:'gpt-test',backend:'chatgpt'},'drafting',{stage:'ready',reply:'next message'});fixture.render();});
  assert.match(await details.innerText(),/next message/);assert.match(await details.innerText(),/不代表已发送/);
  await page.evaluate(()=>{fixture.setNative(true);fixture.render();});assert.match(await toggle.innerText(),/exec_command/);
  await page.evaluate(()=>{fixture.setNative(false);fixture.setGoal({mode:'goal'},'done',null);fixture.render();});
  assert.match(await toggle.innerText(),/Goal reached/);assert.match(await details.innerText(),/nothing was sent/);
  if(content.includes("const budget=goal.roundBudget")){
    await page.evaluate(()=>{fixture.setGoal({mode:'loop',enabled:true,roundBudget:{confirmed:2,limit:2,blocked:'limit'}},'',null);fixture.render();});
    assert.match(await toggle.innerText(),/Loop.*上限.*暂停/);
    assert.match(await details.innerText(),/已确认续发 2 \/ 2/);
  }
  if(content.includes("const plan=goalConfig?.plaPlan")){
    await page.evaluate(()=>{fixture.setGoal({enabled:false,own:true,plaPlan:{kind:'plan',pending:2,delivering:false}},'',null);fixture.render();});
    assert.match(await toggle.innerText(),/Plan.*等待计划检查点/);assert.match(await details.innerText(),/待处理队列项 2/);
    await page.evaluate(()=>{fixture.age();fixture.setNative(true);fixture.render();});
    assert.match(await toggle.innerText(),/exec_command/);assert.equal(await page.evaluate(()=>fixture.waitClaimed()),true,'merged plan must still suppress genuine native wait card');
    await page.evaluate(()=>{fixture.setNative(false);fixture.setGoal({enabled:false,own:true,plaFinishOnly:true},'',null);fixture.render();});
    assert.match(await toggle.innerText(),/Finish.*等待 Finish/);assert.match(await details.innerText(),/不代表验收完成/);
    await page.evaluate(()=>{fixture.setGoal({mode:'goal'},'done',null);fixture.render();});
  }
  if(content.includes("draft?.finishReview === 'reviewing'")){
    await page.evaluate(()=>{fixture.setGoal({mode:'goal',model:'gpt-test'},'drafting',{stage:'answering',finishReview:'reviewing'});fixture.render();});
    assert.match(await toggle.innerText(),/Finish.*独立复核中/);
    await page.evaluate(()=>{fixture.setNative(true);fixture.render();});
    assert.match(await toggle.innerText(),/exec_command/);
    await page.evaluate(()=>{fixture.setNative(false);fixture.setGoal({mode:'goal'},'drafting',{stage:'answering',finishReview:'awaiting'});fixture.render();});
    assert.match(await toggle.innerText(),/Finish.*等待原会话确认/);
    await page.evaluate(()=>{fixture.setGoal({mode:'goal'},'drafting',{stage:'failed',finishReview:'held',error:'goal_helper_stop_unverified'});fixture.render();});
    assert.match(await toggle.innerText(),/Finish.*复核暂停/);
    assert.match(await details.innerText(),/尚未确认完成/);
  }
  await status.evaluate(n=>n.hidden=true);assert.equal(await page.evaluate(()=>fixture.claimed()),false);await status.evaluate(n=>n.hidden=false);
  for(const theme of ['light','dark']){await status.evaluate((n,t)=>n.dataset.theme=t,theme);for(const width of [900,390,320]){
    await page.setViewportSize({width,height:720});
    assert.equal(await status.locator('.monitor-row').evaluate(n=>{const r=n.getBoundingClientRect(),b=n.querySelector('.activity-toggle').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&b.right<=r.right+1&&n.scrollWidth<=n.clientWidth+1;}),true);
    assert.equal(await details.evaluate(n=>n.scrollWidth<=n.clientWidth+1),true);
  }}
  await page.evaluate(()=>{fixture.setGoal(null,'',null);fixture.render();});
  await paint([turn('answer',calls),turn('second',calls)]); assert.match(await toggle.innerText(),/等待工具调用/);
  await paint([turn('answer',calls)]);await paint([turn('answer',calls,A,true)]);assert.match(await toggle.innerText(),/等待工具调用/);
  await paint([turn('answer',calls)]);await paint([turn('answer',calls)],B);assert.equal(await details.isVisible(),false);assert.match(await toggle.innerText(),/等待工具调用/);
  await page.evaluate(b=>fixture.adopt(b),B);await paint([turn('second',[{...calls[0],messageId:'new'}],B)],B);assert.match(await toggle.innerText(),/PLA.*capability_invoke/);
  assert.equal(await page.locator('#draft').inputValue(),'Preserved native draft');assert.equal(await page.evaluate(()=>nativeSends),0);
  console.log('PASS wait yellow -> timer grey -> late exact return green + time; no timestamp after reset, cross-route clock isolation; empty local disclosure, persistent tool projection, original Goal stage + draft, native transition, fallback and route/duplicate isolation, 320/390px bounds, no submit, side panel preserved');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
