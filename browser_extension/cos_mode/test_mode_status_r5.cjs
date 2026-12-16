// Offline browser fixture for R5. No signed-in Chrome profile, network or engine.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const stage=process.argv[2];if(!stage)throw Error('Pass R5 dev stage');
const load=name=>fs.readFileSync(path.join(stage,'extension',name),'utf8');
const content=load('content.js'),view=load('pla-view.js');
const packagedManifest=path.join(stage,'PLA_COS_BACKEND_STAGE.json');
if(fs.existsSync(packagedManifest)&&JSON.parse(fs.readFileSync(packagedManifest,'utf8')).r5_tool_receipt_display===1){
  assert.ok(content.includes('const PLA_RETURN_WAIT_MS=60_000;'));
  for(const test of ['test_tool_receipt_r5.cjs','test_tool_receipt_clock_r5.cjs']){
    const result=require('node:child_process').spawnSync(process.execPath,[path.join(__dirname,test),stage],{stdio:'inherit'});
    if(result.error)throw result.error;
    if(result.status!==0)process.exit(result.status||1);
  }
  process.exit(0);
}
const section=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,'Missing '+a+' / '+b);return s.slice(i,j);};
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const activity=section(content,'  // Display-only projection of verified CoS Fiber evidence','  globalThis.PLA_COS_TOOL_STATUS=Object.freeze')+
  '  globalThis.PLA_COS_TOOL_STATUS=Object.freeze({read:readPlaToolStatus,render:renderPlaToolStatus});';
const modePort=section(content,'  // Read-only projection of the original CoS stage.','  let stagePanel = null;');
assert.ok(modePort.includes('globalThis.PLA_COS_STAGE_STATUS = Object.freeze'));
assert.ok(content.includes('if (!opening && plaModeStageClaimed(view)) { removeStagePanel(); return; }'));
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
const calls=[{source:'pla',tool:'capability_invoke',messageId:'p',answered:true,createTime:1},{source:'cos',tool:'exec_command',messageId:'c',answered:false,createTime:2}];
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking']});
 try{
  const page=await browser.newPage({viewport:{width:900,height:720}});
  await page.route('**/*',route=>route.abort());
  await page.setContent('<main style="max-width:740px;margin:auto"><section id="answer">Original answer</section><section id="second">Second answer</section><form><div id="pla-companion-entry" data-placement="integrated"></div><textarea id="draft">Preserved native draft</textarea><button>Send</button></form></main><script>window.nativeSends=0;document.querySelector("form").addEventListener("submit",e=>{e.preventDefault();window.nativeSends++});</script>');
  page.on('pageerror',error=>console.error(error));
  await page.addScriptTag({content:harness});
  const status=page.locator('#pla-companion-entry'),toggle=status.locator('.activity-toggle'),details=status.locator('.activity-details');
  const paint=async(entries,route=A)=>page.evaluate(({entries,route})=>{fixture.setRoute(route);fixture.setTurns(entries);fixture.paint();fixture.render();},{entries,route});
  const turn=(node,calls,conversationId=A,conflict=false)=>({node,calls,conversationId,conflict});
  await page.evaluate(()=>fixture.update({state:'connected',scope:'unmatched',binding_state:'pending'}));
  assert.match(await toggle.innerText(),/等待工具调用/);
  await toggle.click();assert.equal(await details.isVisible(),true);assert.match(await details.innerText(),/尚未观察到/);assert.equal((await page.evaluate(()=>fixture.stats())).panelOpens,0);
  await status.locator('.monitor').click();assert.equal((await page.evaluate(()=>fixture.stats())).panelOpens,1);
  await paint([turn('answer',calls)]);assert.match(await toggle.innerText(),/CoS.*exec_command.*未确认回传/s);
  // Empty evidence and brief Fiber loss keep the current verified call.
  await paint([]);assert.match(await toggle.innerText(),/exec_command/);
  await page.evaluate(()=>{fixture.setFiber(false);fixture.paint();fixture.render();});assert.match(await toggle.innerText(),/exec_command/);
  await page.evaluate(()=>fixture.setFiber(true));
  await paint([turn('answer',[calls[0],{...calls[1],answered:true}])]);assert.match(await toggle.innerText(),/已回传/);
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
  console.log('PASS empty local disclosure, persistent tool projection, original Goal stage + draft, native transition, fallback and route/duplicate isolation, 320/390px bounds, no submit, side panel preserved');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
