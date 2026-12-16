const assert=require('node:assert/strict'),test=require('node:test');
const {ModeEngine,modePrompt}=require('../extension/mode_engine.js');
const route='a'.repeat(64);
function fixture(mode='goal'){
  let now=100000, native='settled', current=true, safe=true, idle=true, report=null, response=true, submit=true, round=1, advanceDelay=0;
  const sent=[],requests=[];
  const engine=new ModeEngine({now:()=>now,route:async()=>route,current:()=>current,capture:()=>safe?{}:null,observe:()=>native,
    submit:async(prompt,_,first)=>{if(!submit)return false;sent.push({prompt,first});native='generating';return true;},render:()=>{},
    request:async m=>{requests.push(m);if(!response)return {ok:false};if(m.op==='mode_advance'){round++;now+=advanceDelay;}return {ok:true,round,report,idle};}});
  const tick=async(ms=2000)=>{now+=ms;await engine.tick();};
  const finish=async(decision='continue',steps=[])=>{report={decision,steps};native='settled';await tick();await tick(8100);};
  return {engine,sent,requests,tick,finish,start:()=>engine.start(mode,'/c/fixture'),native:v=>native=v,current:v=>current=v,safe:v=>safe=v,idle:v=>idle=v,report:v=>report=v,response:v=>response=v,submit:v=>submit=v,advanceDelay:v=>advanceDelay=v};
}
test('Goal advances exactly once on current terminal report + observed settled generation, then completes',async()=>{
  const f=fixture();await f.start();assert.equal(f.sent.length,1);
  await f.tick();assert.equal(f.sent.length,1);
  await f.finish();assert.equal(f.sent.length,2);assert.equal(f.engine.state.round,2);
  assert.notEqual(f.sent[0].prompt.match(/[0-9a-f]{64}/)[0],f.sent[1].prompt.match(/[0-9a-f]{64}/)[0]);
  await f.finish('complete');assert.equal(f.engine.state.status,'complete');assert.equal(f.sent.length,2);await f.tick(100000);assert.equal(f.sent.length,2);
});
test('Plan receives progress and completes without auto-send',async()=>{
  const f=fixture('plan');await f.start();f.report({decision:'progress',steps:[{title:'Inspect',status:'in_progress'}]});await f.tick();assert.equal(f.engine.state.steps[0].title,'Inspect');
  await f.finish('complete',[{title:'Inspect',status:'completed'}]);assert.equal(f.engine.state.status,'complete');assert.equal(f.sent.length,1);
});
test('Loop respects fixed round cap',async()=>{
  const f=fixture('loop');await f.start();for(let i=0;i<8;i++)await f.finish();assert.equal(f.sent.length,8);assert.equal(f.engine.state.status,'limit');
});
test('No terminal report, no generation, busy tasks and blocked decision cannot send',async()=>{
  const f=fixture();await f.start();f.native('settled');f.report(null);await f.tick();await f.tick(31000);assert.equal(f.engine.state.status,'missing_report');assert.equal(f.sent.length,1);
  const b=fixture();await b.start();b.idle(false);await b.finish();assert.equal(b.sent.length,1);b.idle(true);await b.finish('blocked');assert.equal(b.engine.state.status,'blocked');
  const c=fixture();await c.start();c.engine.run.seen=false;c.native('settled');c.report({decision:'continue',steps:[]});await c.tick(31000);assert.equal(c.engine.state.status,'send_uncertain');assert.equal(c.sent.length,1);
});
test('Draft, navigation, stop and connection loss are fail closed',async()=>{
  for(const [change,status] of [[f=>f.safe(false),'draft_present'],[f=>f.current(false),'navigation'],[f=>f.response(false),'unavailable'],[f=>f.engine.stop(),'stopped']]){
    const f=fixture();await f.start();change(f);await f.finish();assert.equal(f.sent.length,1);assert.equal(f.engine.state.status,status);
  }
});
test('Uncertain native submit is not retried and spent advance remains spent',async()=>{
  const f=fixture();await f.start();f.submit(false);await f.finish();assert.equal(f.engine.state.status,'send_uncertain');assert.equal(f.requests.filter(m=>m.op==='mode_advance').length,1);await f.tick(30000);assert.equal(f.requests.filter(m=>m.op==='mode_advance').length,1);
});
test('Initial not-ready never inserts/send and prompt contains no dynamic chat text',async()=>{
  const f=fixture();f.response(false);await f.start();assert.equal(f.sent.length,0);assert.equal(f.engine.state.status,'not_ready');assert.match(modePrompt('goal','c'.repeat(64),true),/capability_describe/);assert.doesNotMatch(modePrompt('goal','c'.repeat(64),false),/capability_describe/);
});
test('A delayed continuation approval arriving after deadline cannot send',async()=>{
  const f=fixture();await f.start();f.advanceDelay(10*60*1000);await f.finish();assert.equal(f.sent.length,1);assert.equal(f.engine.state.status,'limit');
});
test('Stopping while an advance receipt is in flight prevents a late native send', async()=>{
  const f=fixture();await f.start();f.native('settled');f.report({decision:'continue',steps:[]});await f.tick();
  const original=f.engine.a.request;let entered,release;
  const waiting=new Promise(r=>entered=r),gate=new Promise(r=>release=r);
  f.engine.a.request=async msg=>{if(msg.op==='mode_advance'){entered();await gate;}return original(msg);};
  const pending=f.tick(8100);await waiting;f.engine.stop();release();await pending;assert.equal(f.sent.length,1);assert.equal(f.engine.state.status,'stopped');
});
