// Exact-source presentation regression with synthetic records and an offline DOM.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const [candidate,parent]=process.argv.slice(2);
const read=(root,name)=>fs.readFileSync(path.join(root,'extension',name),'utf8');
const between=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,a);return s.slice(i,j)};
const content=read(candidate,'content.js'),old=read(parent,'content.js'),view=read(candidate,'pla-view.js');
const base=Date.now()-10*60_000, now=base+120_000, here='fixture-thread';
class FixedDate extends Date { static now(){return now;} }
const fmt=ms=>new Date(ms).toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'});
let passed=0;const pass=(label)=>{passed++;console.log('PASS '+label)};
const plain=x=>JSON.parse(JSON.stringify(x));

function statusWorld(source){
  const frames=[];
  const ctx=vm.createContext({Date:FixedDate,plaToolSnapshot:{here,calls:[]},plaToolPage:h=>h===here,
    refreshPlaToolStatus:()=>{},plaToolRenderRecords:new WeakMap(),renderStreamChunk:(_body,entries)=>frames.push(plain(entries))});
  vm.runInContext(between(source,'  const PLA_RETURN_WAIT_MS=','  function readPlaDisplayCalls(raw)')+
    between(source,'  function readPlaToolStatus(here){','  // Both scripts run'),ctx);
  return {ctx,frames,set(calls){ctx.plaToolSnapshot={here,calls}},read(h=here){return plain(ctx.readPlaToolStatus(h))}};
}

const previous=statusWorld(old),next=statusWorld(content);
const raw={messageId:'call-a',source:'pla',tool:'capability_search',answered:false,createTime:base/1000,returnedTime:null};
const first=next.ctx.plaMergeReceipt(null,raw,base+1000);
const returned=next.ctx.plaMergeReceipt(first,{...raw,answered:true,returnedTime:(base+90_000)/1000},base+90_001);
previous.set([returned]);assert.equal(previous.read().latest.timeLabel,fmt(base));pass('active parent already preserves invocation time when a result arrives');
next.set([first]);const pending=next.read();next.set([returned]);const settled=next.read();
assert.deepEqual(pending,settled);assert.deepEqual(settled.latest,{source:'pla',tool:'capability_search',timeLabel:fmt(base),timeKind:'调用时间'});
assert.equal(settled.nextDeadline,undefined);assert.equal(settled.latest.answered,undefined);pass('call timestamp and presentation unchanged when result arrives');
const unknown=next.ctx.plaMergeReceipt(null,{...raw,createTime:null,answered:true,returnedTime:(base+90_000)/1000},base+1000);
next.set([unknown]);assert.equal(next.read().latest.timeLabel,'≈ '+fmt(base+1000));assert.match(next.read().latest.timeKind,/首次观察/);
next.set([next.ctx.plaAdoptReceiptClock(unknown,base-1000,now)]);assert.equal(next.read().latest.timeLabel,'≈ '+fmt(base-1000));
next.set([{...unknown,firstSeenAt:null}]);assert.equal(next.read().latest.timeLabel,'--:--:--');pass('unknown time is a labelled observation, never a result timestamp');
const newer={...returned,messageId:'call-b',source:'cos',tool:'read',createTime:base+3000};
next.set([first,newer]);const newest=next.read();assert.equal(newest.latest.tool,'read');assert.equal(newest.latest.source,'cos');assert.equal(newest.latest.timeLabel,fmt(base+3000));assert.equal(next.read('other-thread'),null);pass('latest exact call and conversation confinement');
const body={childElementCount:1,replaceChildren(){},querySelectorAll(){return [{dataset:{plaReturnState:'returned'}}]}};
assert.equal(next.ctx.renderPlaToolStatus(here,body),true);
const entries=next.frames.at(-1);assert.deepEqual(entries.map(e=>e.summary.metric),[fmt(base),fmt(base+3000)]);
assert.ok(entries.every(e=>!/[回传成功等待确认]|✓|◷/.test(e.displayOutcome.label.replace('调用时间',''))));pass('expanded tool history carries name/time only');
assert.equal(between(content,'  function plaMergeReceipt(','  function plaCallPresentation('),between(old,'  function plaMergeReceipt(','  function plaCallPresentation('));
assert.match(content,/const FIBER_MAX_CALLS = 200;/);assert.match(content,/const FIBER_MAX_DISPLAY_CALLS = 1000;/);
assert.match(content,/const PLA_RECEIPT_CLOCK_BATCH=200;/);assert.ok(content.includes('unresolved.slice(0,PLA_RECEIPT_CLOCK_BATCH)'));
assert.equal(content.includes('未确认回传'),false);assert.equal(content.includes('等待回传'),false);assert.equal(content.includes('✓ 回传成功'),false);pass('core call evidence and selection unchanged, obsolete status labels removed');

async function main(){
  const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND','--disable-background-networking','--no-first-run']});
  try{
    const page=await browser.newPage({viewport:{width:1000,height:700}});
    await page.setContent('<!doctype html><meta charset=utf-8><div id=fixture></div>');
    await page.addScriptTag({content:read(candidate,'mode_view.js')});
    const end=view.indexOf('  let modeMatched=false;');assert.ok(end>0);
    await page.addScriptTag({content:view.slice(0,end)+`
      host.hidden=false;host.dataset.placement='integrated';modeRow.hidden=false;document.getElementById('fixture').append(host);
      let active=true, current='fixture-thread', held=null, stage=null;
      const routeId=()=>current;
      globalThis.PLA_COS_TOOL_STATUS={read:()=>held,render:()=>true};
      globalThis.PLA_COS_STAGE_STATUS={read:()=>stage,claim:()=>{}};
      globalThis.sample=(data,mode,width,route='fixture-thread')=>{
        current=route;held=data;stage=mode;document.getElementById('fixture').style.width=width+'px';
        metrics.dataset.active='true';metrics.textContent='其他活动';
        renderToolStatus();
        return {name:activityName.textContent,time:activityState.textContent,title:activityState.title,
          count:activityCounts.textContent,returnState:activityState.getAttribute('data-return-state'),returned:activityState.getAttribute('data-returned'),
          tooltip:activityToggle.title,countDisplay:getComputedStyle(activityCounts).display};
      };
    })();`});
    for(const width of [950,620,420,280]){
      const s=await page.evaluate(({data,width})=>sample(data,null,width),{data:newest,width});
      assert.equal(s.name,'CoS · read');assert.equal(s.time,fmt(base+3000));assert.equal(s.count,'');assert.equal(s.countDisplay,'none');
      assert.equal(s.returnState,null);assert.equal(s.returned,null);assert.doesNotMatch(s.tooltip,/回传|共 .*次|其他活动/);
    }pass('compact tool bar shows only latest name and time at four widths');
    const stage={stage:{kind:'goal',mode:'Goal',stage:'正在判断',detail:'',body:'',steps:[],at:0},native:false,claimKind:'goal'};
    const goal=await page.evaluate(({data,stage})=>sample(data,stage,620),{data:newest,stage});assert.equal(goal.name,'Goal · 正在判断');assert.equal(goal.count,'');pass('Goal stage display preserved');
    const empty=await page.evaluate(()=>sample(null,null,620,'other-thread'));assert.equal(empty.time,'');assert.equal(empty.returnState,null);pass('route change clears prior call time');
  }finally{await browser.close()}
  console.log(`PASS ${passed} invocation-time and compact display regression groups`);
}
main().catch(e=>{console.error(e);process.exitCode=1});
