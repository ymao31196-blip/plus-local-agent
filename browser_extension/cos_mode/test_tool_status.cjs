// Offline fixture: exercise the exact staged projection, native monitor
// markup + styles, and original CoS stream renderer. No live account/network.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const stage=process.argv[2];if(!stage)throw Error('Pass staged resource directory');
const load=name=>fs.readFileSync(path.join(stage,'extension',name),'utf8');
const content=load('content.js'),view=load('pla-view.js');
const source=name=>fs.readFileSync(path.join(__dirname,name),'utf8').trim();
const activity=source('pla_tool_status.js'),viewModule=source('pla_tool_status_view.js');
assert.ok(content.includes(activity));assert.ok(view.includes(viewModule));
assert.ok(!content.includes('record.root.className = "clf-stream pla-tool-activity"'));
assert.ok(!load('overlay.css').includes('.pla-tool-activity'));
assert.ok(view.includes('shell.append(monitorRow,activityDetails,modeRow)'));
assert.ok(view.includes('const tool=null; // Tool display is exclusively current-page Fiber evidence.'));
const section=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,'Missing '+a+' / '+b);return s.slice(i,j);};
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const icons=section(content,'  const TOOL_ICON_PATHS = {','  // ----------------------------------------------------------- fiber evidence');
const details=section(content,'  function streamToolDetails(entry) {','  const detailKey =');
const renderer=section(content,'  function streamRow(entry, expandedTools) {',"  /** The app's own reload/reopen notices");
const update=section(view,'  function update(data) {','  function valid()');
const markup=section(view,'  const button = document.createElement("button");','  const modes');
const style=section(view,'  style.textContent =','  const button = document.createElement("button");');
const harness='(()=>{'+
  'const location={origin:"https://chatgpt.com",pathname:"/c/a",search:"",hash:""};'+
  'let alive=true,conversationId='+JSON.stringify(A)+',route=conversationId,fiberPresent=true,fiberAsking=false,generating=false,epoch=1,turns=[],scans=0,panelOpens=0,active=true,modeMatched=false;'+
  'const FIBER_MAX_CALLS=200,TOOL_NAME=/^[a-z0-9_.-]{1,64}$/i,CLF_DOM={conversationId:()=>route,presentationTurns:()=>turns},fiberTurnFor=t=>t.evidence;'+
  'const presentationScrollActive=()=>false,desktopDecisionChat=()=>false,t=(k,f,...x)=>f.replace("$1",x[0]),tn=(k,n,s,p)=>(n===1?s:p).replace("$1",n);'+
  'const SHOW_TIMES=false,clockText=()=>"",browserRepairRow=()=>false,detailCacheGet=()=>null,detailKey=()=>"",renderRecordedDetail=()=>{},requestRecordedDetail=()=>{},setAttr=(n,k,v)=>n.setAttribute(k,v);'+
  'const refreshFiber=async(a,b)=>{if(a!==null||b!==true)throw Error("not presentation only");scans++;paintPlaToolActivity();};'+
  icons+details+renderer+activity+
  'const host=document.getElementById("status"),root=host.attachShadow({mode:"open"}),style=document.createElement("style"),shell=document.createElement("div");shell.className="shell";'+
  'const routeId=()=>route,scheduleLayout=()=>{},openPlaPanel=async()=>{panelOpens++;};'+
  style+markup+
  'const labels={connected:"在线",runtime_unavailable:"Runtime离线",incompatible:"版本不兼容",bridge_unavailable:"桥未连接",checking:"检查中"},outcomes={success:"成功",failed:"失败",unknown:"终态未确认"},callTime=()=>"";'+
  update+
  'root.append(style,shell);shell.append(monitorRow,activityDetails);button.addEventListener("click",openPlaPanel);'+
  'window.fixture={paint:paintPlaToolActivity,render:renderToolStatus,update,setRoute:x=>route=x,adopt:x=>{conversationId=x;clearPlaToolActivity();},setTurns:x=>turns=x.map(t=>({role:"assistant",node:document.getElementById(t.node),evidence:{conversationId:t.conversationId,conversationConflict:t.conflict,displayCalls:readPlaDisplayCalls(t.calls)}})),stats:()=>({panelOpens,scans,modeMatched}),read:readPlaToolStatus};})();';
const calls=[{source:'pla',tool:'capability_invoke',messageId:'p',answered:true,createTime:1},{source:'cos',tool:'exec_command',messageId:'c',answered:false,createTime:2}];
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking']});
 try{
  const page=await browser.newPage({viewport:{width:900,height:720}});
  await page.route('**/*',route=>route.abort());
  await page.setContent('<main style="max-width:740px;margin:auto"><section id="answer">Original answer</section><section id="second">Second answer</section><form><div id="status" data-placement="integrated"></div><textarea id="draft">Preserved native draft</textarea><button>Send</button></form></main><script>window.nativeSends=0;document.querySelector("form").addEventListener("submit",e=>{e.preventDefault();window.nativeSends++});</script>');
  await page.addScriptTag({content:harness});
  const status=page.locator('#status'),toggle=status.locator('.activity-toggle'),details=status.locator('.activity-details');
  const paint=async(entries,route=A)=>page.evaluate(({entries,route})=>{fixture.setRoute(route);fixture.setTurns(entries);fixture.paint();fixture.render();},{entries,route});
  const turn=(node,calls,conversationId=A,conflict=false)=>({node,calls,conversationId,conflict});
  await page.evaluate(()=>fixture.update({state:'connected',scope:'unmatched',binding_state:'pending'}));
  assert.match(await toggle.innerText(),/等待工具调用/);
  assert.ok((await page.evaluate(()=>fixture.stats())).scans>=1,'automatic presentation-only scan did not run');
  await page.locator('#draft').focus();
  await paint([turn('answer',calls)]);
  assert.match(await status.locator('.scope').textContent(),/当前聊天/);
  assert.match(await toggle.innerText(),/CoS.*exec_command.*未确认回传/s);
  assert.equal(await page.evaluate(()=>fixture.stats().modeMatched),false);
  assert.equal(await page.evaluate(()=>document.activeElement.id),'draft');
  assert.equal(await page.locator('.pla-tool-activity').count(),0);
  await toggle.click();assert.equal(await details.isVisible(),true);
  await details.locator('.clf-stream-group-head').click();
  const pRow=details.locator('.clf-stream-tool-disclosure').first();
  await pRow.locator('summary').click();
  assert.match(await pRow.innerText(),/capability_invoke/);
  assert.match(await details.innerText(),/exec_command/);
  await paint([turn('answer',[calls[0],{...calls[1],answered:true}])]);
  assert.match(await toggle.innerText(),/已回传/);
  assert.equal(await pRow.evaluate(n=>n.open),true);
  assert.equal(await details.locator('.clf-stream-tool-group').evaluate(n=>n.open),true);
  await page.evaluate(()=>fixture.update({state:'runtime_unavailable'}));
  assert.match(await toggle.innerText(),/CoS.*exec_command/);
  await status.locator('.monitor').click();
  assert.equal(await page.evaluate(()=>fixture.stats().panelOpens),1);
  const capture=process.env.PLA_TOOL_STATUS_CAPTURE_DIR;
  if(capture){
    fs.mkdirSync(capture,{recursive:true});
    await page.evaluate(()=>fixture.update({state:'connected',scope:'unmatched'}));
    await status.evaluate(n=>{n.style.padding='6px 12px';n.style.border='1px solid #e5e7eb';n.style.borderRadius='15px';n.style.background='#fff';n.style.color='#1f2937';});
    await status.screenshot({path:path.join(capture,'r4-strip-light.png')});
  }
  for(const theme of ['light','dark']){
    await status.evaluate((n,t)=>n.dataset.theme=t,theme);
    for(const width of [900,390,320]){
      await page.setViewportSize({width,height:720});
      assert.equal(await status.locator('.monitor-row').evaluate(n=>{const r=n.getBoundingClientRect(),b=n.querySelector('.activity-toggle').getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&b.right<=r.right+1&&n.scrollWidth<=n.clientWidth+1;}),true);
      assert.equal(await details.evaluate(n=>n.scrollWidth<=n.clientWidth+1),true);
      if(capture&&theme==='dark'&&width===390){
        await status.evaluate(n=>{n.style.background='#1f2937';n.style.color='#f3f4f6';n.style.borderColor='#374151';});
        await status.screenshot({path:path.join(capture,'r4-strip-dark-390.png')});
      }
    }
  }
  await paint([turn('answer',calls),turn('second',calls)]);
  assert.equal(await details.isVisible(),false);
  assert.equal(await status.locator('.activity-summary').isVisible(),false);
  await paint([turn('answer',calls,B),turn('second',calls,A,true)]);
  assert.equal(await status.locator('.activity-summary').isVisible(),false);
  await paint([turn('answer',calls)]);await toggle.click();
  assert.equal(await details.isVisible(),true);
  await paint([turn('answer',calls)],B);
  assert.equal(await details.isVisible(),false);
  assert.equal(await details.locator('.clf-stream-tool-disclosure').count(),0);
  await page.evaluate(b=>fixture.adopt(b),B);await paint([turn('second',[{...calls[0],messageId:'new'}],B)],B);
  assert.match(await toggle.innerText(),/PLA.*capability_invoke/);
  // A separate browser window starts with neither Runtime pairing nor shared
  // projection state. Its own read-only scan must render its own calls.
  const second=await browser.newPage({viewport:{width:900,height:720}});
  await second.route('**/*',route=>route.abort());
  await second.setContent('<section id="answer">Different chat</section><div id="status" data-placement="integrated"></div>');
  await second.addScriptTag({content:harness});
  await second.evaluate(({a,calls})=>{fixture.setRoute(a);fixture.setTurns([{node:'answer',conversationId:a,calls:[calls[1]]}]);fixture.update({state:'bridge_unavailable'});fixture.render();},{a:A,calls});
  assert.match(await second.locator('#status .activity-toggle').innerText(),/CoS.*exec_command/);
  assert.match(await toggle.innerText(),/PLA.*capability_invoke/);
  assert.equal((await second.evaluate(()=>fixture.stats())).modeMatched,false);
  await second.close();
  assert.equal(await page.locator('#answer').textContent(),'Original answer');
  assert.equal(await page.locator('#draft').inputValue(),'Preserved native draft');
  assert.equal(await page.evaluate(()=>nativeSends),0);
  console.log('PASS unpaired/offline per-page PLA/CoS status, original folding, exact route/duplicate isolation, no history insertion, 320/390px bounds, draft, no submit, sidebar preserved');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
