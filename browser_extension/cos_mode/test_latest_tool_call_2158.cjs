// Exercise the actual scan/merge/read path, not a preselected latest snapshot.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const [candidate,parent]=process.argv.slice(2);
const read=(root,name)=>fs.readFileSync(path.join(root,'extension',name),'utf8');
const between=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,a);return s.slice(i,j)};
const old=read(parent,'content.js'),next=read(candidate,'content.js'),view=read(candidate,'pla-view.js');
const base=Date.now()-600000,here='fixture-thread';
let passed=0;const pass=s=>{passed++;console.log('PASS '+s)};
const plain=x=>JSON.parse(JSON.stringify(x));
const call=(messageId,tool,createTime=null,extra={})=>({messageId,source:'pla',tool,createTime,answered:false,returnedTime:null,...extra});
const a=call('a','capability_search'),b=call('b','capability_describe'),c=call('c','capability_invoke');
const fmt=ms=>new Date(ms).toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'});

function world(source){
  let now=base,route=here,turns=[],scroll=false;
  class Clock extends Date{static now(){return now}}
  const ctx=vm.createContext({Date:Clock,alive:true,conversationId:here,location:{origin:'https://chatgpt.com',search:'',hash:''},
    document:{hidden:false},generating:false,fiberPresent:true,fiberAsking:null,FIBER_MAX_CALLS:200,
    FIBER_MAX_DISPLAY_CALLS:1000,FIBER_MAX_DISPLAY_SCAN_CALLS:5000,TOOL_NAME:/^[a-z_]+$/,
    CLF_DOM:{conversationId:()=>route,presentationTurns:()=>turns},desktopDecisionChat:()=>false,
    presentationScrollActive:()=>scroll,fiberTurnFor:t=>t.evidence,refreshFiber:async()=>{}});
  vm.runInContext(between(source,'  let plaToolSnapshot =','  // Both scripts run')+'\nrestorePlaReceiptClocks=()=>{};\nrefreshPlaToolStatus=()=>{};',ctx);
  const snapshot=()=>plain(vm.runInContext('plaToolSnapshot',ctx));
  const status=()=>plain(ctx.readPlaToolStatus(route));
  const frame=(groups,ms=now+1000)=>{
    now=ms;
    turns=groups.map(({id='turn-one',calls=[],thread=route,conflict=false,mounted=true})=>({id,role:'assistant',node:{isConnected:mounted,parentElement:{}},evidence:{conversationId:thread,conversationConflict:conflict,displayCalls:ctx.readPlaDisplayCalls(calls)}}));
    ctx.paintPlaToolActivity();return status();
  };
  return {ctx,frame,status,snapshot,scroll:v=>{scroll=v},navigate:r=>{route=r;ctx.conversationId=r},clock:()=>now};
}
const f=(w,calls)=>w.frame([{calls}]);
const tool=s=>s?.latest?.tool;
{
  const w=world(old);assert.deepEqual([tool(f(w,[a])),tool(f(w,[b])),tool(f(w,[c]))],[a.tool,b.tool,c.tool]);
  pass('active parent baseline already promotes successive timestamp-less invocations');
}
const frames=[];
{
  const w=world(next);
  frames.push(f(w,[a]),f(w,[b]),f(w,[c]));
  assert.deepEqual(frames.map(tool),[a.tool,b.tool,c.tool]);
  assert.ok(frames.every(s=>s.latest.timeLabel.startsWith('≈ ')));
  assert.deepEqual(w.snapshot().calls.map(x=>x.messageId),['a','b','c']);
  pass('successive disjoint scans promote each new call without timestamp or receipt');
  const latest=w.status();
  for(const list of [[a],[b],[a,b],[c,b,a],[a,b,c],[],[ {...a,answered:true,returnedTime:w.clock()/1000} ]])assert.deepEqual(f(w,list),latest);
  pass('known historical ids and late receipts cannot hide newest call, including reordered scans');
}
{
  const w=world(next);f(w,[a]);assert.equal(tool(f(w,[b,a])),b.tool);assert.equal(tool(f(w,[c,a,b])),c.tool);
  pass('new invocation before first in provider array still advances the compact strip');
}
{
  const w=world(next);const t1={...a,createTime:base/1000},t2={...b,createTime:base+2000},t3={...c,createTime:(base+3000)/1000};
  assert.equal(tool(w.frame([{calls:[t3,t2,t1]}],base+5000)),c.tool);
  assert.equal(tool(w.frame([{calls:[t1,t2]}],base+6000)),c.tool);
  assert.equal(w.status().latest.timeLabel,fmt(base+3000));
  const d=call('d','read',(base+4000)/1000,{source:'cos'});assert.equal(tool(w.frame([{calls:[d]}],base+7000)),'read');
  assert.equal(w.status().latest.timeLabel,fmt(base+4000));
  assert.equal(tool(f(w,[{...a,messageId:'earlier-unseen',createTime:base-5000}])),d.tool);
  pass('exact invocation times win regardless of array order, timestamp units, or first observation');
}
{
  const w=world(next);w.frame([{id:'older',calls:[a]},{id:'newer',calls:[c]}]);
  assert.equal(tool(w.frame([{id:'older',calls:[a,b]},{id:'newer',calls:[]}])),c.tool);
  assert.equal(tool(w.frame([{id:'older',calls:[a,b]}])),c.tool);
  const d=call('d','read');assert.equal(tool(w.frame([{id:'newer',calls:[d]}])),d.tool);
  pass('earlier mounted turn cannot steal latest; later distinct unseen call advances');
}
{
  const w=world(next);f(w,[a]);w.scroll(true);assert.equal(tool(f(w,[b])),a.tool);w.scroll(false);assert.equal(tool(f(w,[b])),b.tool);
  assert.equal(tool(w.frame([{calls:[c],mounted:false}])),b.tool);
  assert.equal(w.frame([{calls:[c],thread:'foreign'}]),null);
  f(w,[a]);assert.equal(w.frame([{calls:[b,b]}]),null);
  f(w,[a]);assert.equal(w.frame([{id:'one',calls:[b]},{id:'two',calls:[b]}]),null);
  f(w,[a]);assert.equal(f(w,[{...a,tool:'read'}]),null);
  f(w,[a]);w.navigate('new-thread');assert.equal(w.status(),null);assert.equal(tool(f(w,[c])),c.tool);
  pass('scroll, detached, foreign, duplicate, conflicting identity and route fences remain intact');
}
{
  const w=world(next);f(w,[a,b]);const t=w.snapshot().calls.at(-1).firstSeenAt;
  const result=f(w,[{...b,answered:true,returnedTime:(t+3000)/1000}]);assert.equal(result.latest.timeLabel,'≈ '+fmt(t));
  assert.equal(result.latest.answered,undefined);assert.equal(result.nextDeadline,undefined);
  pass('receipt remains internal; initial invocation observation time is stable');
}
assert.equal(between(next,'  function readPlaToolStatus(here)','  // Both scripts run'),between(old,'  function readPlaToolStatus(here)','  // Both scripts run'));
assert.equal(between(next,'  function plaMergeReceipt(','  function plaCallPresentation('),between(old,'  function plaMergeReceipt(','  function plaCallPresentation('));
assert.notEqual(view,read(parent,'pla-view.js'));
assert.match(view,/const HOVER_OVERLAY_SELECTOR=/);
assert.match(view,/const hitStackAt=/);
assert.equal(read(candidate,'background.js'),read(parent,'background.js'));
assert.match(read(candidate,'fiber.js'),/const MAX_CALLS = 200;/);
assert.match(read(candidate,'fiber.js'),/const MAX_DISPLAY_CALLS = 1000;/);
pass('invocation-time labels, receipt merge and background contract preserved; display path has separate cap and hover fusion guard is isolated');

async function main(){
  const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND','--disable-background-networking','--no-first-run']});
  try{
    const page=await browser.newPage({viewport:{width:1000,height:700}});
    await page.setContent('<!doctype html><meta charset=utf-8><div id=fixture></div>');
    await page.addScriptTag({content:read(candidate,'mode_view.js')});
    const end=view.indexOf('  let modeMatched=false;');assert.ok(end>0);
    await page.addScriptTag({content:view.slice(0,end)+`
      host.hidden=false;host.dataset.placement='integrated';modeRow.hidden=false;document.getElementById('fixture').append(host);
      let active=true, held=null;const routeId=()=> 'fixture-thread';
      globalThis.PLA_COS_TOOL_STATUS={read:()=>held,render:()=>true};
      globalThis.PLA_COS_STAGE_STATUS={read:()=>null,claim:()=>{}};
      globalThis.sample=data=>{held=data;renderToolStatus();return [activityName.textContent,activityState.textContent,activityCounts.textContent]};
    })();`});
    for(const data of frames){const shown=await page.evaluate(data=>sample(data),data);assert.deepEqual(shown,['PLA · '+data.latest.tool,data.latest.timeLabel,'']);}
    pass('one mounted compact DOM strip changes A → B → C using real scan output, not reset/remount');
  }finally{await browser.close()}
  console.log(`PASS ${passed} latest-call regression groups`);
}
main().catch(e=>{console.error(e);process.exitCode=1});
