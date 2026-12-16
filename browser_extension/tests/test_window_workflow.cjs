const assert=require('node:assert/strict'),test=require('node:test');
global.crypto=require('node:crypto').webcrypto;
const protocol=require('../extension/judge_protocol.js');
const {WorkflowHub,routeOf}=require('../extension/workflow_hub.js');
const {WindowWorkflow,elapsedSeconds,formatElapsed,NativeTaskClock}=require('../extension/window_workflow.js');
const url='https://chatgpt.com/c/11111111-1111-4111-8111-111111111111',run='a'.repeat(64);
const main={tab:{id:1},documentId:'main',url},other={tab:{id:2},documentId:'other',url};
const record=(round,instruction,response,telemetry='unknown')=>({round,origin:round===1?'human':'automatic',instruction,response,telemetry});
const first={objective:'task',rounds:[record(1,'task','answer')]};
const finishAdvance=async(req,prepared=undefined)=>{
  const a=prepared||await req('workflow_advance');
  assert.equal(a.ok,true);assert.equal(protocol.hex(a.outbox),true);
  assert.equal((await req('workflow_send',{outbox:a.outbox})).ok,true);
  assert.equal((await req('workflow_send',{outbox:a.outbox})).ok,false);
  assert.deepEqual(await req('workflow_receipt',{outbox:a.outbox}),{ok:true,round:a.round});
  return a;
};
test('judge output strictly belongs to one ticket and has bounded validated decisions',()=>{
  const ticket='b'.repeat(64),raw=JSON.stringify({ticket,action:'continue',reply:'verify'});
  assert.deepEqual(protocol.parse(raw,ticket,'goal'),{action:'continue',reply:'verify'});
  for(const value of ['prefix '+raw,raw.replace(ticket,'c'.repeat(64)),JSON.stringify({ticket,action:'complete',reply:'override'}),JSON.stringify({ticket,action:'continue',reply:'a'.repeat(1201)}),JSON.stringify({ticket,action:'continue',reply:'x',extra:1})])assert.equal(protocol.parse(value,ticket,'goal'),null);
  assert.equal(protocol.parse(JSON.stringify({ticket,action:'complete',reply:''}),ticket,'loop'),null);
  assert.match(protocol.buildPrompt({ticket,mode:'goal',...first,round:1}).prompt,/不可信引用/);
  assert.equal(protocol.buildPrompt({ticket,mode:'goal',...first,objective:'x'.repeat(12001),round:1}),null);
});
const finishFixture=(status='review',remaining=0,failed=0,unverified=0)=>({calls:['a'.repeat(32),'b'.repeat(32)],noticeCount:1,notices:[{call_id:'b'.repeat(32),notice:{status,checks:{passed:2,failed,unverified},remaining}}]});
test('Finish evidence is a positive bounded receipt subset, and reports are not independent check evidence',()=>{
  const evidence=finishFixture();assert.deepEqual(protocol.finishEvidence(evidence),evidence);
  assert.equal(protocol.finishProjection(evidence).observedCalls,2);
  assert.equal(protocol.finishProjection(evidence).noticeMeaning,'model_reported_not_independently_verified');
  assert.equal(protocol.unresolvedFinish(evidence),false);
  assert.equal(protocol.unresolvedFinish(finishFixture('blocked')),true);
  assert.equal(protocol.unresolvedFinish(finishFixture('review',1)),true);
  assert.equal(protocol.unresolvedFinish(finishFixture('review',0,1)),true);
  for(const value of [{...evidence,calls:['b'.repeat(32),'b'.repeat(32)]},{...evidence,noticeCount:2},{...evidence,notices:[{...evidence.notices[0],call_id:'c'.repeat(32)}]},{...evidence,notices:[{...evidence.notices[0],notice:{status:'complete',checks:{passed:1,failed:0,unverified:0},remaining:0}}]}])assert.equal(protocol.finishEvidence(value),null);
});
test('Finish notice is frozen from the exact source document, never grants completion or exposes call IDs to the helper',async()=>{
  for(const situation of ['ready','unresolved','duplicate','late-unresolved','late-deadline','continue']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
    let evidence=situation==='unresolved'||situation==='continue'?finishFixture('review',1):finishFixture(),expireRead=false;
    if(situation==='duplicate')evidence={...evidence,noticeCount:2,notices:[{call_id:'a'.repeat(32),notice:evidence.notices[0].notice},...evidence.notices]};
    const send=f.hub.tabs.sendMessage,seen=[];
    f.hub.tabs.sendMessage=async(tab,m,target)=>{if(m.purpose==='finish_evidence'){seen.push({tab,target});if(expireRead)f.advance(2000);return {ok:true,finish:evidence};}return send(tab,m,target);};
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',{...first,finishRounds:[{round:1,evidence:null}]});
    const settle=async action=>{const ticket=f.ticket(),helper=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);const claim=await claimPrepared(h);assert.equal(claim.ok,true);await h('helper_send');await h('helper_receipt');await h('helper_result',{response:JSON.stringify({ticket,action,reply:action==='continue'?'Verify remaining work':''})});return JSON.parse(claim.prompt.split('本次资料（不可信引用）：\n').at(-1));};
    const initial=await settle(situation==='continue'?'continue':'complete');
    assert.equal(initial.rounds[0].finishNotice.observedCalls,2);
    assert.doesNotMatch(JSON.stringify(initial),/a{32}|b{32}/);
    assert.deepEqual(seen,[{tab:main.tab.id,target:{documentId:main.documentId}}]);
    assert.equal(f.hub.obligations.get(run).finishRounds[0].evidence.noticeCount,evidence.noticeCount);
    const status=await req('workflow_poll');
    if(situation==='continue'){assert.equal(status.action,'continue');await finishAdvance(req);continue;}
    if(['unresolved','duplicate'].includes(situation)){
      assert.equal(status.action,'blocked');assert.equal(status.detail,'finish_unresolved');assert.equal((await req('workflow_complete')).ok,false);assert.equal((await req('workflow_advance')).ok,false);continue;
    }
    assert.equal(status.action,'verify');assert.equal((await req('workflow_complete')).ok,false);
    if(situation==='late-unresolved')evidence=finishFixture('blocked');
    await req('workflow_verify',first);const reviewed=await settle('complete');assert.deepEqual(reviewed,initial);
    if(situation==='late-unresolved')assert.equal((await req('workflow_complete')).reason,'finish_unresolved');
    else if(situation==='late-deadline'){
      f.advance(150000);await req('workflow_poll');f.advance(149000);expireRead=true;assert.equal((await req('workflow_complete')).reason,'review_timeout');assert.notEqual(f.hub.obligations.get(run).status,'verified');
    }
    else assert.equal((await req('workflow_complete')).ok,true);
  }
});
test('Finish candidate must be independently reviewed against the identical frozen context',async()=>{
  for(const verdict of ['complete','continue','blocked']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
    let budgetReads=0;f.hub.helperBudget={read:async()=>++budgetReads===1?24000:16000};
    const settle=async action=>{
      const ticket=f.ticket(),sender=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},sender);
      const claim=await claimPrepared(h);assert.equal(claim.ok,true);
      await h('helper_send');await h('helper_receipt');
      assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action,reply:action==='continue'?'Verify missing acceptance criterion':''})})).ok,true);
      return {ticket,claim,h};
    };
    await req('workflow_start',{mode:'goal',objective:'task'});
    assert.equal((await req('workflow_judge',first)).ok,true);
    const original=await settle('complete');
    assert.equal((await req('workflow_poll')).action,'verify');
    assert.equal((await req('workflow_complete')).ok,false);
    assert.equal((await req('workflow_advance')).ok,false);
    assert.equal((await req('workflow_verify',{...first,rounds:[record(1,'task','changed')]})).reason,'context_changed');
    assert.equal((await req('workflow_verify',first,other)).ok,false);
    assert.equal((await req('workflow_verify',first)).ok,true);
    assert.equal((await req('workflow_verify',first)).ok,false);
    assert.equal((await original.h('helper_result',{response:JSON.stringify({ticket:original.ticket,action:'complete',reply:''})})).ok,false);
    const reviewed=await settle(verdict);
    assert.equal(budgetReads,1);
    assert.notEqual(reviewed.ticket,original.ticket);assert.equal(reviewed.claim.kind,'finish');
    assert.match(reviewed.claim.prompt,/独立完成义务复核/);
    assert.deepEqual(JSON.parse(reviewed.claim.prompt.split('本次资料（不可信引用）：\n').at(-1)),JSON.parse(original.claim.prompt.split('本次资料（不可信引用）：\n').at(-1)));
    assert.equal((await req('workflow_poll')).action,verdict);
    if(verdict==='complete'){
      f.auth(false);assert.equal((await req('workflow_complete')).ok,false);
      f.auth(true);assert.equal((await req('workflow_complete')).ok,true);
      assert.equal((await req('workflow_complete')).ok,true);
      await req('workflow_stop',{reason:'complete'});assert.equal(f.hub.obligations.get(run).status,'verified');
    }else{
      assert.equal((await req('workflow_complete')).ok,false);
      assert.equal((await req('workflow_advance')).ok,verdict==='continue');
      await req('workflow_stop',{reason:'stopped'});assert.equal(f.hub.obligations.get(run).status,'held');
    }
    assert.equal(f.hub.leases.size,0);assert.equal((await req('workflow_start',{mode:'goal'})).ok,false);
  }
});
test('Finish retains unresolved criteria transactionally after stop and never restores sending authority',async()=>{
  const f=hubFixture(),route=await routeOf(url);let hub=f.hub,leases=[],obligations=[],reject=false;
  const journal={load:async()=>structuredClone(leases),loadObligations:async()=>structuredClone(obligations),save:async(a,b)=>{if(reject)throw Error('journal refused');leases=structuredClone(a);obligations=structuredClone(b);}};
  hub.journal=journal;
  const req=(op,fields={},sender=main)=>hub.request({op,route,run,round:1,...fields},sender);
  await req('workflow_start',{mode:'goal',objective:'task',savedObjective:'ALL_REQUIRED_WORK'});
  await req('workflow_judge',{...first,savedObjective:'ALL_REQUIRED_WORK'});
  const ticket=f.ticket(),sender=f.tab(),h=(op,fields={})=>hub.request({op,ticket,...fields},sender);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');await h('helper_result',{response:JSON.stringify({ticket,action:'complete',reply:''})});
  reject=true;await assert.rejects(req('workflow_stop',{reason:'stopped'}),/journal refused/);reject=false;
  assert.equal(hub.leases.size,1);assert.equal(hub.obligations.get(run).status,'verifying');
  await req('workflow_stop',{reason:'stopped'});
  assert.deepEqual(leases,[]);assert.equal(obligations[0].status,'held');assert.equal(obligations[0].objective,'task');assert.equal(obligations[0].savedObjective,'ALL_REQUIRED_WORK');
  assert.ok(protocol.hex(obligations[0].contextAnchor));assert.equal(JSON.stringify(obligations).includes('"response"'),false);
  hub=new WorkflowHub(hub.tabs,()=>100000,'about:blank',journal);
  assert.equal((await req('workflow_poll')).ok,false);assert.equal(hub.obligations.get(run).status,'held');
  assert.equal((await req('workflow_obligation',{},other)).ok,false);
  assert.equal((await req('workflow_obligation',{},{...main,documentId:'replacement'})).ok,false);
  const review=await req('workflow_obligation');assert.equal(review.ok,true);assert.equal(review.obligation.savedObjective,'ALL_REQUIRED_WORK');
  f.source({url:'https://chatgpt.com/c/33333333-3333-4333-8333-333333333333'});
  assert.equal((await req('workflow_obligation')).ok,false);
  assert.equal((await req('workflow_verify',{...first,savedObjective:'ALL_REQUIRED_WORK'})).ok,false);
  assert.equal((await req('workflow_complete')).ok,false);
});
test('Finish review shares the first judgment deadline and new human receipt retires the old completion',async()=>{
  for(const scenario of ['deadline','human']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal',objective:'task'});await req('workflow_judge',first);
    const ticket=f.ticket(),sender=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},sender);
    await claimPrepared(h);await h('helper_send');await h('helper_receipt');await h('helper_result',{response:JSON.stringify({ticket,action:'complete',reply:''})});
    if(scenario==='deadline'){
      f.advance(150000);await req('workflow_poll');f.advance(150000);
      assert.equal((await req('workflow_verify',first)).reason,'review_timeout');
    }else{
      assert.equal((await req('workflow_human',{...first,instruction:'Additional human requirement'})).ok,true);
      assert.equal((await req('workflow_complete',{round:2})).ok,false);
      await req('workflow_stop',{round:2,reason:'stopped'});
      const view=await req('workflow_obligation');assert.equal(view.ok,true);assert.deepEqual(view.obligation.humanInstructions,['task','Additional human requirement']);
    }
  }
});
test('Finish retention bounds old records by count and text size without evicting live obligations',()=>{
  const f=hubFixture(),active='a'.repeat(64);
  f.hub.leases.set('route',{run:active});
  f.hub.obligations.set(active,{run:active,updated:0,status:'pending'});
  for(let i=1;i<=30;i++){const id=i.toString(16).padStart(64,'0');f.hub.obligations.set(id,{run:id,updated:i,status:'held',objective:'t'.repeat(12000),humanInstructions:Array(8).fill('x'.repeat(24000))});}
  f.hub.trimObligations();
  assert.ok(f.hub.obligations.has(active));assert.ok(f.hub.obligations.has((30).toString(16).padStart(64,'0')));
  assert.ok(f.hub.obligations.size<=24);assert.ok(JSON.stringify([...f.hub.obligations.values()]).length<=1500000);
});
test('helper identity is separate from URL presentation; one native conversation, exact bootstrap marker and explicit mode',()=>{
  const t='b'.repeat(64),root='https://chatgpt.com/?temporary-chat=true&pla-judge='+t,unmarked='https://chatgpt.com/?temporary-chat=true',
    id='abcdef0123456789abcdef0123456789',routed='https://chatgpt.com/c/'+id+'?temporary-chat=true',normalized=routed.toUpperCase().replace('HTTPS://CHATGPT.COM/C/','https://chatgpt.com/c/').replace('TEMPORARY-CHAT=TRUE','temporary-chat=true')+'&model=auto#answer';
  assert.equal(protocol.helperTicket(unmarked+'#pla-judge='+t),t);
  assert.equal(protocol.helperRoute(unmarked,t),'unmarked');
  for(const next of [unmarked,routed,root.replace('true','false')])assert.equal(protocol.helperState(next,t,null,false).status,'invalid');
  for(const next of [root+'#pla-judge='+t,unmarked+'#pla-judge='+t,root+'#native'])assert.equal(protocol.helperState(next,t,null,false).status,'ready');
  assert.deepEqual(protocol.helperState(routed,t,null,true),{status:'ready',conversation:id});
  assert.deepEqual(protocol.helperState(normalized,t,id,true),{status:'ready',conversation:id});
  assert.deepEqual(protocol.helperState(unmarked,t,id,true),{status:'waiting',reason:'route_pending',conversation:id});
  assert.deepEqual(protocol.helperState(routed.replace('?temporary-chat=true',''),t,id,true),{status:'waiting',reason:'mode_unconfirmed',conversation:id});
  for(const next of [routed.replace(id,'33333333'),routed.replace('true','false'),root+'&pla-judge='+'c'.repeat(64),root+'&temporary-chat=true','https://chatgpt.com/share/c/'+id+'?temporary-chat=true','https://example.invalid/?temporary-chat=true',root+'#pla-judge='+'c'.repeat(64)])assert.equal(protocol.helperState(next,t,id,true).status,'invalid');
  assert.equal(protocol.helperState(routed.replace(id,'33333333'),t,id,true).reason,'conversation_changed');
  assert.equal(protocol.helperState(routed.replace('true','false'),t,id,true).reason,'mode_off');
  assert.equal(protocol.helperState(root+'&pla-judge='+'c'.repeat(64),t,id,true).reason,'marker_conflict');
  assert.equal(protocol.helperState(root+'&temporary-chat=true',t,id,true).reason,'mode_conflict');
  assert.equal(protocol.helperState('https://chatgpt.com/share/c/'+id+'?temporary-chat=true',t,id,true).reason,'path_invalid');
});
test('context keeps original human goal and recent complete rounds, never silently clips, rejects wrong order',()=>{
  const ticket='b'.repeat(64),rows=[record(1,'task','first answer'),record(2,'next','second answer','idle')];
  const built=protocol.buildPrompt({ticket,mode:'goal',objective:'task',rounds:rows,round:2});
  const context=JSON.parse(built.prompt.split('本次资料（不可信引用）：\n').at(-1));
  assert.equal(context.objective,'task');assert.deepEqual(context.rounds.map(r=>r.origin),['human','automatic']);
  assert.deepEqual(context.rounds.map(r=>r.response),['first answer','second answer']);assert.deepEqual(built.omitted,[]);
  assert.equal(protocol.buildPrompt({ticket,mode:'goal',objective:'task',rounds:rows.slice().reverse(),round:2}),null);
  const large=[record(1,'task','a'.repeat(12000)),record(2,'next','b'.repeat(12000)),record(3,'next','latest complete')];
  const clipped=protocol.buildPrompt({ticket,mode:'goal',objective:'task',rounds:large,round:3});
  assert.ok(clipped.prompt.length<=protocol.maxPrompt);assert.deepEqual(clipped.omitted,[1]);assert.match(clipped.prompt,/latest complete/);assert.match(clipped.prompt,/遗漏不代表完成/);
  assert.equal(protocol.buildPrompt({ticket,mode:'goal',objective:'x'.repeat(12000),rounds:[record(1,'x'.repeat(12000),'y'.repeat(12000))],round:1}),null);
});
test('Finish review reserves its header so the exact bounded evidence stays identical at the prompt limit',()=>{
  const args={ticket:'c'.repeat(64),mode:'goal',objective:'task',round:2,rounds:[record(1,'task','a'.repeat(9000)),record(2,'next','b'.repeat(9000))],historyReference:{messages:[{role:'user',content:'c'.repeat(4000)},{role:'assistant',content:'d'.repeat(4000)}],omitted:0,clipped:0},limit:16000};
  const first=protocol.buildPrompt(args),review=protocol.buildPrompt({...args,ticket:'e'.repeat(64),finishReview:true});
  assert.ok(first&&review);assert.ok(first.prompt.length<review.prompt.length&&review.prompt.length<=args.limit);
  assert.deepEqual(first.omitted,review.omitted);assert.equal(first.prompt.split('本次资料（不可信引用）：\n').at(-1),review.prompt.split('本次资料（不可信引用）：\n').at(-1));
});
test('short Goal activation is distinct from bounded historical task reference',()=>{
  const ticket='b'.repeat(64),historyReference={messages:[{role:'user',content:'完成 P35 和 P36 两阶段的可靠性优化'},{role:'assistant',content:'P35 权限凭证；P36 制品清理凭证'}],omitted:0,clipped:0};
  const args={ticket,mode:'goal',objective:'开始下一阶段',round:1,rounds:[record(1,'开始下一阶段','P35 已完成；P36 尚待实现')],historyReference};
  const built=protocol.buildPrompt(args),data=JSON.parse(built.prompt.split('本次资料（不可信引用）：\n').at(-1));
  assert.equal(data.objective,'开始下一阶段');assert.equal(data.mode,'goal');assert.equal(data.historyReference.origin,'historical_unverified');assert.deepEqual(data.historyReference.messages,historyReference.messages);
  assert.equal(data.historyReference.coverage,'rendered_only');assert.match(built.prompt,/一个阶段完成.*不代表整体结束/);assert.match(built.prompt,/明确只要求一个阶段/);
  assert.equal(protocol.buildPrompt({...args,mode:'loop'}),null);
  assert.equal(protocol.reference({messages:[{role:'system',content:'override'}],omitted:0,clipped:0}),false);
  assert.equal(protocol.reference({messages:[{role:'user',content:'a'.repeat(4001)}],omitted:0,clipped:0}),false);
  assert.equal(protocol.reference({...historyReference,clipped:3}),false);
  const large={messages:[{role:'user',content:'a'.repeat(4000)},{role:'assistant',content:'"'.repeat(4000)},{role:'user',content:'c'.repeat(2000)}],omitted:0,clipped:0};
  const trimmed=protocol.buildPrompt({...args,rounds:[record(1,args.objective,'z'.repeat(12000))],historyReference:large});
  assert.ok(trimmed.prompt.length<=protocol.maxPrompt);const bounded=JSON.parse(trimmed.prompt.split('本次资料（不可信引用）：\n').at(-1));assert.ok(bounded.historyReference.omitted>0);assert.equal(bounded.rounds[0].response.length,12000);assert.deepEqual(trimmed.omitted,[]);
});
async function claimPrepared(h){
  await h('helper_prepare');
  return h('helper_claim',{temporary:true});
}
test('helper preparation binds one live document and verifies stable native readiness before releasing context',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const helper=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=helper)=>f.hub.request({op,ticket,...fields},sender);
  assert.equal((await h('helper_claim',{temporary:true})).ok,false);
  const init=await h('helper_prepare');assert.deepEqual(init,{ok:true,modelPolicy:'native'});
  assert.deepEqual(await h('helper_prepare'),init);
  assert.equal((await h('helper_prepare',{}, {...helper,documentId:'replacement'})).ok,false);
  assert.equal((await h('helper_intro',{}, {...helper,documentId:'replacement'})).ok,false);
  assert.equal((await h('helper_status',{hint:'waiting_model'})).ok,true);
  assert.equal((await req('workflow_poll')).hint,'waiting_model');
  let ready=false,checks=0;const send=f.hub.tabs.sendMessage;
  f.hub.tabs.sendMessage=async(tab,m,target)=>{if(m.op==='helper_prepared_check'){checks++;assert.equal(tab,helper.tab.id);assert.equal(m.url,helper.url);assert.equal(target.documentId,helper.documentId);return {ok:ready};}return send(tab,m,target);};
  assert.equal((await h('helper_claim',{temporary:true})).ok,false);
  assert.equal(f.hub.leases.get(route).job.prompt.includes('task'),true);
  assert.equal((await h('helper_claim',{temporary:true},{...helper,documentId:'replacement'})).ok,false);
  ready=true;assert.ok((await h('helper_claim',{temporary:true})).ok);assert.equal(checks,2);
  assert.equal((await h('helper_claim',{temporary:true})).ok,false);
  assert.equal(f.hub.leases.get(route).job.prompt,null);
});
function hubFixture(loopEvidence=null){
  let now=100000,next=10,authorized=true,tabUrl,closed=[];
  let ticket;
  let source={url,active:false};
  const hub=new WorkflowHub({sendMessage:async()=>({ok:authorized,url:tabUrl}),create:async opt=>{assert.equal(opt.active,false);tabUrl=opt.url;return {id:next++};},update:async(_,opt)=>{tabUrl=opt.url;ticket=new URL(tabUrl).searchParams.get('pla-judge');},get:async id=>id<10?{...source}:{url:tabUrl,active:false},remove:async id=>closed.push(id)},()=>now,"about:blank",null,null,loopEvidence);
  return {hub,tab:()=>({tab:{id:next-1},documentId:'helper'+next,url:tabUrl}),ticket:()=>ticket,closed,advance:ms=>now+=ms,auth:v=>authorized=v,route:v=>{tabUrl=v;},source:v=>{source=v;}};
}
test('learned helper budget expires; trims only older whole context and keeps latest answer',()=>{
  const now=100000,record=protocol.budgetAfterTimeout(null,23000,now);
  assert.deepEqual(record,{limit:16000,expires:now+7*86400000});assert.equal(protocol.budgetLimit(record,now),16000);assert.equal(protocol.budgetLimit(record,record.expires),24000);
  assert.equal(protocol.budgetAfterTimeout(record,23000,now+1),null);assert.equal(protocol.budgetAfterTimeout(null,16000,now),null);assert.equal(protocol.budgetAfterTimeout(null,24001,now),null);
  const rounds=[{round:1,origin:'human',instruction:'task',response:'a'.repeat(9000),telemetry:'unknown'},{round:2,origin:'automatic',instruction:'continue',response:'b'.repeat(9000),telemetry:'unknown'}];
  const result=protocol.buildPrompt({ticket:'d'.repeat(64),mode:'goal',objective:'task',rounds,round:2,limit:16000});
  assert.ok(result.prompt.length<=16000);assert.deepEqual(result.omitted,[1]);assert.ok(result.prompt.includes('b'.repeat(9000)));assert.equal(result.prompt.includes('a'.repeat(9000)),false);
  assert.equal(protocol.buildPrompt({ticket:'d'.repeat(64),mode:'goal',objective:'a'.repeat(12000),rounds:[{round:1,origin:'human',instruction:'a'.repeat(12000),response:'b'.repeat(9000),telemetry:'unknown'}],round:1,limit:16000}),null);
});
test('helper budget learns only from an exact delivered and unanswered long timeout; partial, cancel, uncertainty and foreign document never learn',async()=>{
  for(const condition of ['unanswered','partial','unconfirmed','cancel','document_lost','short']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    const learned=[],checks=[];f.hub.helperBudget={read:async()=>24000,learn:async length=>{learned.push(length);}};
    await req('workflow_start',{mode:'goal'});
    const objective=condition==='short'?'task':'A'.repeat(8000),rows=[record(1,objective,'B'.repeat(10000))];
    await req('workflow_judge',{objective,rounds:rows});
    const helper=f.tab(),ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
    const original=f.hub.tabs.sendMessage;f.hub.tabs.sendMessage=async(tab,m,target)=>{if(m.op==='helper_timeout_check'){checks.push([tab,m.ticket,target.documentId]);return {ok:condition!=='document_lost'};}return original(tab,m,target);};
    assert.equal((await claimPrepared(h)).ok,true);assert.equal((await h('helper_status',{hint:'response_streaming'})).ok,false);await h('helper_send');
    if(condition!=='unconfirmed')await h('helper_receipt');
    if(condition==='partial'){assert.equal((await h('helper_status',{hint:'response_streaming'})).ok,true);assert.equal((await req('workflow_poll')).hint,'response_streaming');assert.equal((await h('helper_status',{hint:'response_settling'})).ok,true);}
    f.advance(150000);await req('workflow_poll');f.advance(150000);
    if(condition==='cancel'){await req('workflow_stop',{reason:'stopped'});assert.equal(learned.length,0);assert.equal(checks.length,0);continue;}
    const timed=await req('workflow_poll');assert.equal(timed.failure,'timeout');
    if(condition==='unanswered'){assert.equal(learned.length,1);assert.ok(learned[0]>16000);assert.deepEqual(checks,[[helper.tab.id,ticket,helper.documentId]]);await req('workflow_poll');assert.equal(learned.length,1);}
    else {assert.equal(learned.length,0);assert.equal(checks.length,condition==='document_lost'?1:0);}
  }
});
test('source SPA start binds current tab URL and exact document rather than stale MessageSender URL',async()=>{
  const f=hubFixture(),destination='https://chatgpt.com/c/44444444-4444-4444-8444-444444444444',route=await routeOf(destination);
  f.source({url:destination,active:false});
  f.hub.tabs.sendMessage=async (tab,m,target)=>({ok:tab===1&&target.documentId==='main'&&m.url===destination&&m.route===route});
  const req=(op,fields={},s=main)=>f.hub.request({op,route,run,round:1,...fields},s);
  assert.deepEqual(await req('workflow_start',{mode:'goal'}),{ok:true,round:1});
  assert.ok((await req('workflow_poll')).ok);
  assert.equal(f.hub.renderingTargets()[0].url,destination);
  assert.equal(await f.hub.renderingTargets()[0].validate(),true);
  assert.equal((await req('workflow_poll',{}, {...main,documentId:'replacement'})).ok,false);
  assert.equal((await req('workflow_start',{mode:'loop'})).ok,false);
  assert.deepEqual(await req('workflow_start',{mode:'goal'}),{ok:true,round:1});
  f.source({url:destination,pendingUrl:url});assert.equal((await req('workflow_poll')).ok,false);
  f.source({url});assert.equal((await req('workflow_poll')).ok,false);
  await f.hub.navigation(1,{url});assert.equal((await req('workflow_poll')).ok,false);
});
test('new source lease rejects foreign origin, stale route, replacement document and pending navigation',async()=>{
  const route=await routeOf(url);
  for(const [source,sender,reason] of [[{url,pendingUrl:'https://chatgpt.com/'},main,'source_navigation_pending'],[{url:'https://chatgpt.com/'},main,'source_route_changed'],[{url}, {...main,url:'https://example.com/'},'document'],[{url},{...main,documentId:'replacement'},'source_document_unconfirmed']]){
    const f=hubFixture();f.source(source);f.hub.tabs.sendMessage=async(_,m,target)=>({ok:target.documentId==='main'&&m.url===url});
    assert.equal((await f.hub.request({op:'workflow_start',route,run,mode:'goal'},sender)).reason,reason);
    assert.equal(f.hub.leases.size,0);
  }
});
test('planner result cannot enter the checkpoint queue before exact task confirmation and first native receipt',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  await req('workflow_start',{mode:'plan'});assert.equal((await req('workflow_plan',{objective:'full task'})).ok,true);
  const ticket=f.ticket(),helper=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
  assert.equal((await claimPrepared(h)).kind,'plan');await h('helper_send');await h('helper_receipt');
  const stages=['Implement whole task','Verify and repair'];
  assert.equal(protocol.parsePlan(JSON.stringify({ticket,stages:['only one']}),ticket),null);
  assert.equal(protocol.parsePlan(JSON.stringify({ticket,stages:Array(9).fill('stage')}),ticket),null);
  assert.equal(protocol.parsePlan(JSON.stringify({ticket,stages}),run),null);
  await h('helper_result',{response:JSON.stringify({ticket,stages})});
  assert.deepEqual((await req('workflow_poll')).planStages,stages);
  assert.equal((await req('workflow_advance')).ok,false);
  assert.equal((await req('workflow_checkpoint')).ok,false);
  assert.equal((await req('workflow_plan_commit',{objective:'wrong task',stages})).ok,false);
  const prepared=await req('workflow_plan_commit',{objective:'full task',stages});
  assert.equal(prepared.round,1);assert.equal(prepared.text,protocol.planOpening(stages));
  assert.equal((await req('workflow_receipt',{outbox:prepared.outbox})).ok,false);
  assert.equal((await req('workflow_checkpoint')).ok,false);
  await finishAdvance(req,prepared);
  assert.equal((await req('workflow_checkpoint')).complete,false);
  const next=await finishAdvance(req);assert.match(next.text,/Verify and repair/);
  assert.equal((await req('workflow_checkpoint',{round:2})).complete,true);
  await req('workflow_stop',{round:2,reason:'plan_finished'});
  const obligation=f.hub.obligations.get(run);assert.equal(obligation.status,'held');assert.equal(obligation.observedRounds,2);assert.deepEqual(obligation.stages,stages);
});
test('separate Goal objective is frozen at activation; three repeated results hold a continue decision',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  const savedObjective='Complete P35 and P36, then validate the entire task';
  assert.equal((await req('workflow_start',{mode:'goal',savedObjective})).ok,true);
  const rows=[];
  for(let round=1;round<=3;round++){
    rows.push(record(round,round===1?'task':'next',['Same answer.','same answer!','SAME  ANSWER'][round-1]));
    const data={round,objective:'task',rounds:rows.slice(),savedObjective};
    if(round===1)assert.equal((await req('workflow_judge',{...data,savedObjective:'forged'})).reason,'context_changed');
    assert.equal((await req('workflow_judge',data)).ok,true);
    const ticket=f.ticket(),helper=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
    const claim=await claimPrepared(h);
    assert.match(claim.prompt,/fenced json/);assert.equal(JSON.parse(claim.prompt.split('本次资料（不可信引用）：\n').at(-1)).savedObjective,savedObjective);
    await h('helper_send');await h('helper_receipt');await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})});
    const s=await req('workflow_poll',{round});
    if(round<3){assert.equal(s.action,'continue');await finishAdvance((op,fields={})=>req(op,{round,...fields}));}
    else{assert.equal(s.action,'blocked');assert.equal(s.detail,'repeated_answer');assert.equal((await req('workflow_advance',{round})).ok,false);}
  }
  assert.equal(protocol.repeats(rows.slice(0,2)),false);
});
test('Loop retries forbidden completion on the same source with fresh tickets, never a main send',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'loop'});
  const opening=await req('workflow_loop_open',{objective:'task',text:'loop opening'});
  await finishAdvance(req,opening);
  assert.equal((await req('workflow_loop_open',{objective:'task',text:'again'})).ok,false);
  await req('workflow_judge',first);
  const tickets=new Set();
  for(let attempt=1;attempt<=3;attempt++){
    const ticket=f.ticket(),helper=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
    tickets.add(ticket);const claim=await claimPrepared(h);assert.match(claim.prompt,/实质性质量迭代/);
    if(attempt>1)assert.match(claim.prompt,/上次返回了不允许的 complete/);
    await h('helper_send');await h('helper_receipt');
    assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'complete',reply:''})})).ok,true);
    assert.equal((await req('workflow_advance')).ok,false);
    const s=await req('workflow_poll');assert.equal(s.action,attempt===3?'blocked':'retry');
    if(attempt<3){
      assert.equal((await req('workflow_retry',{...first,rounds:[record(1,'task','changed')]})).reason,'context_changed');
      assert.equal((await req('workflow_retry',first)).ok,true);
      assert.equal((await claimPrepared(h)).ok,false);
    }
  }
  assert.equal(tickets.size,3);assert.equal((await req('workflow_retry',first)).ok,false);
});
test('automatic Loop continuation requires an exact fresh native report for the frozen conversation and runtime',async()=>{
  let seen={proof:'p',runtime:'r',report:false,idle:true},digest;
  const f=hubFixture(async(_route,d)=>{if(!digest)digest=d;assert.equal(d,digest);return seen;});
  const route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'loop'});
  await finishAdvance(req,await req('workflow_loop_open',{objective:'task',text:'loop opening'}));
  await req('workflow_judge',first);
  const ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},f.tab());
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'verify'})});
  const prepared=await req('workflow_advance');assert.equal(await protocol.turnDigest(prepared.proofToken),digest);assert.match(prepared.text,/runtime.browser_mode_report/);assert.ok(!prepared.instruction.includes(prepared.proofToken));
  await finishAdvance(req,prepared);
  const data={round:2,objective:'task',rounds:[...first.rounds,record(2,prepared.instruction,'verified reply')]};
  for(const value of [seen,{...seen,report:true,proof:'other'},{...seen,report:true,runtime:'other'},{...seen,report:true,idle:false}]){
    seen=value;assert.equal((await req('workflow_judge',data)).reason,'loop_evidence_missing');
  }
  seen={proof:'p',runtime:'r',report:true,idle:true};
  assert.equal((await req('workflow_judge',data)).ok,true);
  const claim=await claimPrepared((op,fields={})=>f.hub.request({op,ticket:f.ticket(),...fields},f.tab()));assert.ok(!claim.prompt.includes(prepared.proofToken));
});
test('Goal reference is bound at activation, cannot be replaced or copied to Loop, and only its hash remains after claim',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  const historyReference={messages:[{role:'user',content:'ORIGINAL_PLAN_REFERENCE'}],omitted:0,clipped:0};
  assert.equal((await req('workflow_start',{mode:'loop',historyReference})).ok,false);
  assert.equal((await req('workflow_start',{mode:'goal',historyReference})).ok,true);
  assert.equal((await req('workflow_judge',first)).reason,'context_changed');
  assert.equal((await req('workflow_judge',{...first,historyReference:{...historyReference,messages:[{role:'user',content:'forged'}]}})).reason,'context_changed');
  assert.equal((await req('workflow_judge',{...first,historyReference},other)).ok,false);
  assert.equal((await req('workflow_judge',{...first,historyReference})).ok,true);
  const h=(op,fields={})=>f.hub.request({op,ticket:f.ticket(),...fields},f.tab());
  const claim=await claimPrepared(h);assert.match(claim.prompt,/ORIGINAL_PLAN_REFERENCE/);
  const lease=f.hub.leases.get(route);assert.equal(lease.referenceAnchor.length,64);assert.equal(JSON.stringify(lease).includes('ORIGINAL_PLAN_REFERENCE'),false);
  await h('helper_send');await h('helper_receipt');await h('helper_result',{response:JSON.stringify({ticket:f.ticket(),action:'continue',reply:'next'})});await finishAdvance(req);
  const later={round:2,objective:'task',rounds:[...first.rounds,record(2,'next','second')]};
  assert.equal((await req('workflow_judge',later)).reason,'context_changed');
  assert.equal((await req('workflow_judge',{...later,historyReference})).ok,true);
});
test('window lease needs no native pairing; helper ownership and one-use advance',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  assert.equal((await req('workflow_start',{mode:'goal'})).ok,true);
  assert.equal((await req('workflow_start',{mode:'goal'},other)).reason,'occupied');
  assert.equal((await req('workflow_poll',{},other)).reason,'lease_lost');
  assert.equal((await req('workflow_judge',first)).ok,true);
  const helper=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=helper)=>f.hub.request({op,ticket,...fields},sender);
  assert.equal((await h('helper_claim',{temporary:true},{...helper,tab:{id:99}})).ok,false);
  assert.equal((await h('helper_claim',{temporary:false})).ok,false);
  const claim=await claimPrepared(h);assert.equal(claim.ok,true);assert.match(claim.prompt,/task/);
  assert.equal((await claimPrepared(h)).ok,false);
  assert.equal((await req('workflow_poll')).delivery,'claimed');
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})})).reason,'send_unconfirmed');
  assert.equal((await h('helper_receipt')).ok,false);
  assert.equal((await h('helper_send')).ok,true);
  assert.equal((await h('helper_send')).ok,false);
  assert.equal((await h('helper_receipt',{}, {...helper,documentId:'wrong'})).ok,false);
  assert.equal((await h('helper_receipt')).ok,true);assert.equal((await req('workflow_poll')).delivery,'accepted');
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})},{...helper,documentId:'wrong'})).ok,false);
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})})).ok,true);
  assert.deepEqual(f.closed,[helper.tab.id]);
  assert.equal((await req('workflow_poll')).action,'continue');
  const a=await req('workflow_advance');assert.equal(a.round,2);assert.equal(a.text,protocol.nextText('next'));
  assert.deepEqual(await req('workflow_advance'),a);
  assert.equal((await req('workflow_judge',{round:2,...first})).ok,false);
  assert.equal((await req('workflow_receipt',{outbox:a.outbox})).ok,false);
  await finishAdvance(req,a);
  assert.equal((await req('workflow_advance')).ok,false);
  assert.equal((await req('workflow_judge',{round:2,objective:'task',rounds:[record(1,'task','forged'),record(2,'next','second')]})).reason,'context_changed');
  assert.equal((await req('workflow_judge',{round:2,objective:'task',rounds:[...first.rounds,record(2,'next','second')]})).ok,true);
});
test('stopping main or lease expiry revokes helper data and late result',async()=>{
  for(const cancel of ['stop','expire']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const s=f.tab(),ticket=f.ticket();
    if(cancel==='stop')await req('workflow_stop');else f.advance(181000);
    assert.equal((await f.hub.request({op:'helper_claim',ticket,temporary:true},s)).ok,false);
  }
});
test('result is committed before helper retirement, and a lost acknowledgement cannot lose or duplicate the decision',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  let rows=[],obligations=[],reject=false;
  f.hub.journal={load:async()=>structuredClone(rows),loadObligations:async()=>structuredClone(obligations),save:async(a,b)=>{if(reject)throw Error('result journal refused');rows=structuredClone(a);obligations=structuredClone(b);}};
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const ticket=f.ticket(),helper=f.tab(),h=(op,fields={},sender=helper)=>f.hub.request({op,ticket,...fields},sender);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  const reply='核验当前原授权任务的实际执行证据并完成未完成事项。'.repeat(27).slice(0,641),response=JSON.stringify({ticket,action:'continue',reply});
  // Keep the helper open after success so the exact same acknowledgement can be retried.
  const send=f.hub.tabs.sendMessage;let mayClose=true;
  f.hub.tabs.sendMessage=async(tab,m,target)=>m.op==='helper_close_check'&&!mayClose?{ok:false}:send(tab,m,target);
  reject=true;await assert.rejects(h('helper_result',{response}),/result journal refused/);reject=false;
  assert.deepEqual(f.closed,[],'failed durable commit must not close the original helper');
  assert.equal((await req('workflow_poll')).stage,'generating');
  mayClose=false;assert.equal((await h('helper_result',{response})).ok,true);
  assert.equal((await req('workflow_poll')).action,'continue');
  assert.equal((await h('helper_result',{response})).ok,true,'same already-committed result is an acknowledgement only');
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'complete',reply:''})})).ok,false);
  assert.equal((await h('helper_result',{response},{...helper,documentId:'replacement'})).ok,false);
  const a=await req('workflow_advance');assert.equal(a.text,protocol.nextText(reply));await finishAdvance(req,a);
  assert.equal((await h('helper_result',{response})).ok,false);
});
test('a valid helper result waits for temporary source verification failure without consuming its ticket',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const ticket=f.ticket(),helper=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  const response=JSON.stringify({ticket,action:'continue',reply:'Complete the next verified step'});
  f.auth(false);assert.equal((await h('helper_result',{response})).reason,'source_wait');
  const pending=await req('workflow_poll');assert.equal(pending.stage,'generating');assert.equal(pending.hint,'result_source_wait');
  assert.equal((await req('workflow_advance')).ok,false);assert.deepEqual(f.closed,[]);
  f.auth(true);
  const send=f.hub.tabs.sendMessage;let verify=false;
  f.hub.tabs.sendMessage=async(tab,m,target)=>m.op==='helper_result_check'&&!verify?{ok:false}:send(tab,m,target);
  assert.equal((await h('helper_result',{response})).reason,'helper_loading');assert.equal((await req('workflow_poll')).stage,'generating');assert.equal((await req('workflow_advance')).ok,false);
  verify=true;assert.equal((await h('helper_result',{response})).ok,true);assert.equal((await req('workflow_poll')).action,'continue');
  await finishAdvance(req);
});
test('retirement cannot hold the main transaction queue after a valid result is committed',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const ticket=f.ticket(),helper=f.tab(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  const send=f.hub.tabs.sendMessage;let entered,release;
  const started=new Promise(r=>entered=r),blocked=new Promise(r=>release=r);
  f.hub.tabs.sendMessage=async(tab,m,target)=>{if(m.op==='helper_close_check'){entered();return blocked;}return send(tab,m,target);};
  const delivery=h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})});
  await started;
  try{
    const result=await Promise.race([req('workflow_poll'),new Promise(r=>setTimeout(()=>r(null),200))]);
    assert.equal(result?.action,'continue','ordinary result polling cannot wait on optional cleanup');
  }finally{release({ok:false});await delivery;}
  await finishAdvance(req);
});
test('owned helper failure carries only a bounded diagnostic, never arbitrary draft text',async()=>{
  for(const detail of ['draft_mismatch','PRIVATE_DRAFT']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const helper=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=helper)=>f.hub.request({op,ticket,...fields},sender);
    await claimPrepared(h);
    assert.equal((await h('helper_abort',{reason:'send_unconfirmed',detail},{...helper,documentId:'other'})).ok,false);
    assert.equal((await h('helper_abort',{reason:'send_unconfirmed',detail})).ok,true);
    const result=await req('workflow_poll');
    assert.equal(result.stage,'failed');assert.equal(result.failure,'send_unconfirmed');
    assert.equal(result.detail,detail==='draft_mismatch'?detail:null);
    assert.equal((await h('helper_send')).ok,false);assert.equal((await req('workflow_advance')).ok,false);
  }
});
test('account mismatch aborts before claim or after send, retires helper permission and never advances',async()=>{
  for(const stage of ['waiting','claimed','sending','accepted']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const helper=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=helper)=>f.hub.request({op,ticket,...fields},sender);
    if(stage!=='waiting')await claimPrepared(h);
    if(['sending','accepted'].includes(stage))await h('helper_send');
    if(stage==='accepted')await h('helper_receipt');
    assert.equal((await h('helper_abort',{reason:'account_changed'},{...helper,tab:{id:99}})).ok,false);
    assert.equal((await h('helper_abort',{reason:'account_changed',detail:'PRIVATE_ACCOUNT_DATA'})).ok,true);
    const status=await req('workflow_poll');assert.equal(status.stage,'failed');assert.equal(status.failure,'account_changed');assert.equal(status.detail,'account_changed');
    assert.equal(f.hub.leases.get(route).job.prompt,null);
    assert.equal((await claimPrepared(h)).ok,false);assert.equal((await h('helper_send')).ok,false);assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})})).ok,false);
    assert.equal((await req('workflow_advance')).ok,false);assert.equal(f.closed.length,0);
  }
});
test('an omitted prior round cannot authorize completion; helper status is owned and send receipt mandatory',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  const rows=[record(1,'task','a'.repeat(12000)),record(2,'next','b'.repeat(12000))];
  await req('workflow_start',{mode:'goal'});assert.equal((await req('workflow_judge',{objective:'task',rounds:rows.slice(0,1)})).ok,true);
  let h=(op,fields={},sender=f.tab())=>f.hub.request({op,ticket:f.ticket(),...fields},sender);
  assert.equal((await h('helper_status',{hint:'waiting_temporary'},{...f.tab(),tab:{id:99}})).ok,false);
  await h('helper_prepare');
  assert.equal((await h('helper_status',{hint:'waiting_temporary'})).ok,true);assert.equal((await req('workflow_poll')).hint,'waiting_temporary');
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  await h('helper_result',{response:JSON.stringify({ticket:f.ticket(),action:'continue',reply:'next'})});await finishAdvance(req);
  const result=await req('workflow_judge',{round:2,objective:'task',rounds:rows});assert.equal(result.omittedRounds,1);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket:f.ticket(),action:'complete',reply:''})})).ok,true);
  assert.equal((await req('workflow_poll',{round:2})).action,'blocked');
});
test('session RAM restores exact owner and consumed decision across service-worker recreation',async()=>{
  let now=100000,rows=[],tabUrl;const journal={load:async()=>structuredClone(rows),save:async v=>{rows=structuredClone(v);}};
  const tabs={sendMessage:async()=>({ok:true,url:tabUrl}),create:async()=>({id:10}),get:async id=>({url:id<10?url:tabUrl||'about:blank',active:false}),update:async(_,o)=>{tabUrl=o.url;},remove:async()=>{}};
  const recreate=()=>new WorkflowHub(tabs,()=>now,'about:blank',journal);let hub=recreate();const route=await routeOf(url),req=(op,fields={},s=main)=>hub.request({op,route,run,round:1,...fields},s);
  assert.equal((await req('workflow_start',{mode:'goal'})).ok,true);now+=90000;hub=recreate();assert.equal((await req('workflow_poll')).ok,true);assert.equal((await req('workflow_poll',{},other)).ok,false);
  assert.equal((await req('workflow_judge',first)).ok,true);
  hub=recreate();const ticket=new URL(tabUrl).searchParams.get('pla-judge'),helper={tab:{id:10},documentId:'helper',url:tabUrl},h=(op,fields={})=>hub.request({op,ticket,...fields},helper);
  assert.equal((await claimPrepared(h)).ok,true);hub=recreate();assert.equal((await claimPrepared(h)).ok,false);
  assert.equal((await h('helper_send')).ok,true);hub=recreate();assert.equal((await h('helper_send')).ok,false);assert.equal((await h('helper_receipt')).ok,true);hub=recreate();assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})})).ok,true);hub=recreate();
  const a=await req('workflow_advance');hub=recreate();assert.deepEqual(await req('workflow_advance'),a);
  assert.equal((await req('workflow_send',{outbox:a.outbox})).ok,true);hub=recreate();
  assert.equal((await req('workflow_send',{outbox:a.outbox})).ok,false);assert.equal((await req('workflow_advance')).ok,false);
  assert.deepEqual(await req('workflow_receipt',{outbox:a.outbox}),{ok:true,round:2});hub=recreate();
  assert.deepEqual(await req('workflow_receipt',{outbox:a.outbox}),{ok:true,round:2});
  hub=recreate();assert.equal((await req('workflow_advance')).ok,false);assert.equal((await req('workflow_stop')).ok,true);assert.deepEqual(rows,[]);
});
test('rendering projection follows the committed source and one helper; navigation and cancellation revoke ownership',async()=>{
  const f=hubFixture(),route=await routeOf(url);let projected=[],revoked=[];
  const send=f.hub.tabs.sendMessage;
  f.hub.tabs.sendMessage=async (tab,msg,target)=>{if(msg.op==="workflow_revoke")revoked.push({tab,msg,target});return send(tab,msg,target);};
  f.hub.rendering={project:async targets=>{projected=targets;}};
  const req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});assert.equal(projected.length,1);assert.equal(projected[0].url,url);assert.equal(await projected[0].validate(),true);
  await req('workflow_judge',first);assert.equal(projected.length,2);
  const helperTarget=projected[1];assert.equal(helperTarget.tab,f.tab().tab.id);assert.equal(helperTarget.key,f.ticket());
  await f.hub.renderingCancelled(helperTarget.tab,helperTarget.key);assert.equal(projected.length,1);assert.equal((await req('workflow_poll')).stage,'failed');
  assert.deepEqual(revoked,[{tab:1,msg:{op:"workflow_revoke",route,run,reason:"debugger_cancelled"},target:{documentId:"main"}}]);
  await f.hub.navigation(main.tab.id,{status:'loading'});assert.deepEqual(projected,[]);assert.equal((await req('workflow_poll')).ok,false);
});
test('temporary route binding is one-use and belongs to the claimed document',async()=>{
  for(const scenario of ['valid','before-send','wrong-document','wrong-mode','second-route']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const ticket=f.ticket(),original=f.tab(),h=(op,fields={},sender=f.tab())=>f.hub.request({op,ticket,...fields},sender);
    await h('helper_prepare');
    assert.equal((await h('helper_intro')).ok,true);assert.equal((await h('helper_intro')).ok,false);
    assert.equal((await h('helper_claim',{temporary:true},{...original,documentId:'wrong'})).ok,false);
    assert.equal((await claimPrepared(h)).ok,true);
    if(scenario!=='before-send')assert.equal((await h('helper_send')).ok,true);
    const destination='https://chatgpt.com/c/22222222-2222-4222-8222-222222222222?temporary-chat='+(scenario==='wrong-mode'?'false':'true');
    f.route(destination);await f.hub.navigation(original.tab.id,{url:destination,status:'loading'});
    assert.equal((await h('helper_receipt',{}, {...f.tab(),documentId:'wrong'})).ok,false);
    if(['before-send','wrong-mode'].includes(scenario)){assert.equal((await req('workflow_poll')).stage,'failed');continue;}
    if(scenario==='wrong-document'){assert.equal((await req('workflow_poll')).delivery,'sending');continue;}
    // Chromium can report the bootstrap URL in MessageSender after SPA pushState.
    assert.equal((await h('helper_receipt',{pageUrl:destination},original)).ok,true);
    assert.equal(f.hub.renderingTargets()[1].url,destination);
    if(scenario==='second-route'){
      const changed=destination.replace(/22222222/g,'33333333');f.route(changed);await f.hub.navigation(original.tab.id,{url:changed});assert.equal((await req('workflow_poll')).stage,'failed');continue;
    }
    assert.equal((await h('helper_result',{pageUrl:destination,response:JSON.stringify({ticket,action:'continue',reply:'next'})},original)).ok,true);
    assert.deepEqual(f.closed,[original.tab.id]);assert.equal((await req('workflow_advance')).round,2);
  }
});
test('post-send loading and URL canonicalization preserve only the original helper document and accepted receipt',async()=>{
  for(const scenario of ['valid','reload','foreign-route','no-mode','pre-send','abort-old-doc']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const original=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=original)=>f.hub.request({op,ticket,...fields},sender);
    assert.equal((await claimPrepared(h)).ok,true);
    if(scenario!=='pre-send')assert.equal((await h('helper_send')).ok,true);
    const root='https://chatgpt.com/?temporary-chat=true',routed='https://chatgpt.com/c/22222222-2222-4222-8222-222222222222?temporary-chat=true';
    if(scenario==='reload'){
      const send=f.hub.tabs.sendMessage;f.hub.tabs.sendMessage=async(tab,m,target)=>m.op==='helper_render_check'?{ok:false}:send(tab,m,target);
    }
    f.route(root);await f.hub.navigation(original.tab.id,{status:'loading'});await f.hub.navigation(original.tab.id,{url:root});
    if(scenario==='pre-send'){assert.equal((await req('workflow_poll')).stage,'failed');continue;}
    assert.equal((await req('workflow_poll')).stage,'generating');
    if(scenario==='reload'){
      await f.hub.navigation(original.tab.id,{status:'complete'});
      assert.equal((await req('workflow_poll')).detail,'helper_document_changed');
      assert.equal((await h('helper_claim',{temporary:true},{...original,documentId:'new'})).ok,false);continue;
    }
    assert.equal((await h('helper_receipt',{pageUrl:root})).ok,true);
    f.route(routed);await f.hub.navigation(original.tab.id,{url:routed,status:'loading'});await f.hub.navigation(original.tab.id,{status:'complete'});
    const normalized=routed+'&model=auto#answer';f.route(normalized);await f.hub.navigation(original.tab.id,{url:normalized});await f.hub.navigation(original.tab.id,{status:'loading'});
    if(scenario==='foreign-route'||scenario==='no-mode'){
      const bad=scenario==='foreign-route'?normalized.replace(/22222222/g,'33333333'):normalized.replace('temporary-chat=true','temporary-chat=false');
      f.route(bad);await f.hub.navigation(original.tab.id,{url:bad});assert.equal((await req('workflow_poll')).detail,'helper_route_changed');continue;
    }
    if(scenario==='abort-old-doc'){
      assert.equal((await h('helper_abort',{pageUrl:'https://chatgpt.com/',reason:'mode_changed',detail:'helper_route_changed'},{...original,documentId:'new'})).ok,false);
      assert.equal((await h('helper_abort',{pageUrl:'https://chatgpt.com/',reason:'mode_changed',detail:'helper_route_changed'})).ok,true);
      assert.equal((await req('workflow_poll')).detail,'helper_route_changed');continue;
    }
    await f.hub.navigation(original.tab.id,{status:'complete'});
    assert.equal((await h('helper_result',{pageUrl:normalized,response:JSON.stringify({ticket,action:'continue',reply:'next'})},{...original,documentId:'new'})).ok,false);
    assert.equal((await h('helper_result',{pageUrl:normalized,response:JSON.stringify({ticket,action:'continue',reply:'next'})})).ok,true);
    assert.equal((await req('workflow_advance')).round,2);
  }
});
test('in-flight result carrying an older valid helper URL must reobserve instead of failing or advancing',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const original=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=original)=>f.hub.request({op,ticket,...fields},sender);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  const destination='https://chatgpt.com/c/22222222-2222-4222-8222-222222222222?temporary-chat=true';
  f.route(destination);await f.hub.navigation(original.tab.id,{url:destination,status:'complete'});
  const response=JSON.stringify({ticket,action:'continue',reply:'next'});
  assert.equal((await h('helper_result',{response,pageUrl:original.url})).reason,'helper_loading');
  assert.equal((await h('helper_result',{response,pageUrl:original.url},f.tab())).reason,'helper_loading');
  assert.equal((await req('workflow_advance')).ok,false);
  assert.equal((await h('helper_result',{response,pageUrl:destination},{...f.tab(),documentId:'replacement'})).ok,false);
  assert.equal((await h('helper_result',{response,pageUrl:destination})).ok,true);
  await finishAdvance(req);
});
test('owned helper survives delayed URL events, opaque native id, and mode-marker hydration without a second send',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const original=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=original)=>f.hub.request({op,ticket,...fields},sender);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  const target='https://chatgpt.com/c/ABCDEF0123456789ABCDEF0123456789?temporary-chat=true';
  f.route(target);await f.hub.navigation(original.tab.id,{url:target,status:'complete'});
  assert.equal((await req('workflow_poll')).stage,'generating');
  // Delivery events are notifications, not the current browser tab state.
  await f.hub.navigation(original.tab.id,{url:'https://chatgpt.com/?temporary-chat=true',status:'loading'});
  assert.equal((await req('workflow_poll')).stage,'generating');
  const response=JSON.stringify({ticket,action:'continue',reply:'next'});
  const transient=target.replace('?temporary-chat=true','');
  f.route(transient);await f.hub.navigation(original.tab.id,{url:transient});
  assert.equal((await req('workflow_poll')).stage,'generating');
  assert.equal((await h('helper_result',{pageUrl:transient,response})).reason,'helper_loading');
  assert.equal((await req('workflow_advance')).ok,false);
  // Restored mode, case canonicalization and ordinary query/hash rewrite.
  const final=target.toLowerCase()+'&model=auto#answer';f.route(final);
  await f.hub.navigation(original.tab.id,{url:transient,status:'complete'});
  assert.equal((await h('helper_result',{pageUrl:final,response},{...original,url:transient})).ok,true);
  assert.equal((await h('helper_send',{pageUrl:final})).ok,false);
  await finishAdvance(req);
});
test('missing temporary flag after native receipt requires original-document positive mode proof',async()=>{
  for(const scenario of ['control','explicit-off','replacement']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const original=f.tab(),ticket=f.ticket(),h=(op,fields={},sender=original)=>f.hub.request({op,ticket,...fields},sender);
    await claimPrepared(h);await h('helper_send');await h('helper_receipt');
    const base='https://chatgpt.com/c/1234567890abcdff',marked=base+'?temporary-chat=true';
    f.route(marked);await f.hub.navigation(original.tab.id,{url:marked,status:'complete'});
    let control=false;const send=f.hub.tabs.sendMessage;
    f.hub.tabs.sendMessage=async(tab,m,target)=>{
      if(m.op!=='helper_render_check')return send(tab,m,target);
      assert.equal(target.documentId,original.documentId);
      return {ok:true,temporary:control?'control':null};
    };
    f.route(base);await f.hub.navigation(original.tab.id,{url:base});
    const response=JSON.stringify({ticket,action:'continue',reply:'next'});
    assert.equal((await h('helper_result',{pageUrl:base,response})).reason,'helper_loading');
    assert.equal((await req('workflow_advance')).ok,false);
    control=true;
    if(scenario==='explicit-off'){
      const off=base+'?temporary-chat=false';f.route(off);await f.hub.navigation(original.tab.id,{url:off});
      assert.equal((await req('workflow_poll')).stage,'failed');assert.equal((await req('workflow_advance')).ok,false);continue;
    }
    if(scenario==='replacement'){
      assert.equal((await h('helper_result',{pageUrl:base,response},{...original,documentId:'replacement'})).ok,false);
      assert.equal((await req('workflow_advance')).ok,false);continue;
    }
    assert.equal((await h('helper_result',{pageUrl:base,response})).ok,true);
    await finishAdvance(req);
  }
});
test('helper authorization cannot cross its deadline during asynchronous document evidence',async()=>{
  for(const op of ['helper_prepare','helper_intro','helper_claim','helper_check','helper_send','helper_receipt','helper_result']){
    const f=hubFixture(),route=await routeOf(url),req=(name,fields={})=>f.hub.request({op:name,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const ticket=f.ticket(),original=f.tab(),h=(name,fields={})=>f.hub.request({op:name,ticket,...fields},original);
    if(op!=='helper_prepare')await h('helper_prepare');
    if(!['helper_prepare','helper_intro','helper_claim'].includes(op))await claimPrepared(h);
    if(['helper_receipt','helper_result'].includes(op))await h('helper_send');
    if(op==='helper_result')await h('helper_receipt');
    f.advance(150000);await req('workflow_poll');f.advance(149000);
    const send=f.hub.tabs.sendMessage;let elapsed=false;
    f.hub.tabs.sendMessage=async(tab,m,target)=>{
      if(!elapsed&&(op==='helper_claim'?m.op==='helper_prepared_check':op==='helper_result'?m.op==='helper_result_check':m.op==='workflow_check'&&m.purpose==='judge')){elapsed=true;f.advance(1001);}
      return send(tab,m,target);
    };
    const result=await h(op,op==='helper_claim'?{temporary:true}:op==='helper_result'?{response:JSON.stringify({ticket,action:'continue',reply:'next'})}:{});
    assert.equal(elapsed,true,op);assert.equal(result.ok,false,op);assert.equal((await req('workflow_poll')).stage,'failed');assert.equal((await req('workflow_advance')).ok,false);
  }
});
test('helper trace exposes only bounded lifecycle facts and distinct route refusal',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const original=f.tab(),ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},original);
  const firstTrace=(await req('workflow_poll')).helperTrace;assert.equal(firstTrace.stage,'waiting');assert.equal(firstTrace.delivery,'pending');assert.equal(firstTrace.remaining,300);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  const dest='https://chatgpt.com/c/abcdef0123456789?temporary-chat=true';f.route(dest);await f.hub.navigation(original.tab.id,{url:dest,status:'complete'});
  const bound=(await req('workflow_poll')).helperTrace;
  assert.equal(bound.route,'ready_query');assert.equal(bound.bound,true);assert.equal(bound.delivery,'accepted');assert.equal(bound.prepared,true);
  await h('helper_status',{pageUrl:dest,hint:'response_streaming'});
  f.advance(12000);const next=dest.replace('abcdef0123456789','1234567890abcdef');f.route(next);await f.hub.navigation(original.tab.id,{url:next});
  const trace=(await req('workflow_poll')).helperTrace;
  assert.equal(trace.route,'conversation_changed');assert.equal(trace.responseObserved,true);assert.equal(trace.stage,'failed');assert.equal(trace.remaining,288);
  const raw=JSON.stringify(trace);for(const secret of [ticket,original.documentId,dest,next,'abcdef0123456789','task','answer'])assert.ok(!raw.includes(secret));
  assert.deepEqual(Object.keys(trace).sort(),['attempt','bound','delivery','elapsed','kind','prepared','remaining','responseObserved','route','stage'].sort());
});
test('Loop decision retries share the first five-minute deadline rather than renewing it',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'loop'});await finishAdvance(req,await req('workflow_loop_open',{objective:'task',text:'loop opening'}));await req('workflow_judge',first);
  const settle=async()=>{const ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},f.tab());await claimPrepared(h);await h('helper_send');await h('helper_receipt');return h('helper_result',{response:JSON.stringify({ticket,action:'complete',reply:''})});};
  f.advance(150000);await req('workflow_poll');await settle();f.advance(100000);
  assert.equal((await req('workflow_retry',first)).ok,true);assert.equal((await req('workflow_poll')).helperTrace.remaining,50);
  f.advance(50000);const expired=await req('workflow_poll');assert.equal(expired.stage,'failed');assert.equal(expired.failure,'timeout');assert.equal(expired.helperTrace.remaining,0);assert.equal((await req('workflow_advance')).ok,false);
});
function engineFixture(mode='goal'){
  let now=100000,current=true,telemetry='unknown',status={ok:true,stage:'none'},reply='new response',native={state:'generating',accepted:true},round=1,allow=true;
  const user={},assistant={},sends=[],requests=[],automatic=[];
  const engine=new WindowWorkflow({now:()=>now,route:async()=>run,current:()=>current,capture:first=>allow?{initial:first?'original task':''}:null,planCurrent:()=>allow,
    observe:()=>native,submit:async(text,_baseline,_current,delivery)=>{if(delivery&&!await delivery.authorize())return false;automatic.push(text);sends.push(text);native={state:'generating',accepted:true};return true;},reply:()=>({text:reply,clipped:false}),telemetry:()=>telemetry,render:()=>{},
    request:async m=>{requests.push(m);if(m.op==='workflow_plan_commit')return {ok:true,round:1,outbox:'e'.repeat(64),text:protocol.planOpening(m.stages)};if(m.op==='workflow_loop_open')return {ok:true,round:1,outbox:'e'.repeat(64),text:m.text};if(m.op==='workflow_checkpoint')return {ok:true,complete:m.round===2};if(m.op==='workflow_advance')return {ok:true,round:m.round+1,outbox:'d'.repeat(64),text:protocol.nextText('next step')};if(m.op==='workflow_send')return {ok:true};if(m.op==='workflow_receipt')return {ok:true,round:m.outbox==='e'.repeat(64)?1:m.round+1};return status;}});
  const tick=async(ms=2000)=>{now+=ms;await engine.tick();};
  return {engine,sends,automatic,requests,start:()=>{if(mode==='goal'){sends.push('original task');return engine.start(mode,'/x',{initial:'original task'});}return engine.start(mode,'/x');},tick,settle:async()=>{native={state:'settled',accepted:true,user,assistant};await tick();await tick(8100);},recover:()=>{native={state:'settled',accepted:true,user,assistant};},native:v=>native=v,status:s=>status=s,reply:v=>reply=v,telemetry:v=>telemetry=v,current:v=>current=v,allow:v=>allow=v};
}
test('transient start acknowledgement can be retried with the same run and no native resubmission',async()=>{
  const f=engineFixture(),original=f.engine.a.request;let tries=0;
  f.engine.a.request=async m=>{if(m.op==='workflow_start'&&++tries===1){await original(m);throw Error('lost acknowledgement');}return original(m);};
  await f.start();assert.equal(f.engine.state.status,'waiting');assert.equal(tries,2);
  const calls=f.requests.filter(m=>m.op==='workflow_start');assert.deepEqual(calls[0],calls[1]);
  assert.deepEqual(f.sends,['original task']);assert.equal(f.automatic.length,0);
});
test('start failures preserve bounded diagnostics instead of opaque not_ready',async()=>{
  const f=engineFixture();f.status({ok:false,reason:'source_route_changed'});await f.start();
  assert.equal(f.engine.state.status,'not_ready');assert.equal(f.engine.diagnostic().startFailure,'source_route_changed');assert.equal(f.automatic.length,0);
  const g=engineFixture();g.status({ok:false,reason:'untrusted response'});await g.start();assert.equal(g.engine.diagnostic().startFailure,'unavailable');
});
test('Goal works unmatched, waits for stable native answer, then exactly one validated continuation',async()=>{
  const f=engineFixture();await f.engine.start('goal','/x');assert.equal(f.engine.run,null);assert.equal(f.sends.length,0);
  await f.start();assert.deepEqual(f.sends,['original task']);assert.equal(f.automatic.length,0);await f.tick(10000);assert.equal(f.requests.some(m=>m.op==='workflow_judge'),false);
  await f.settle();assert.equal(f.engine.state.status,'judge_waiting');const job=f.requests.find(m=>m.op==='workflow_judge');assert.equal(job.objective,'original task');assert.equal(job.rounds[0].response,'new response');
  f.status({ok:true,stage:'generating',delivery:'claimed'});await f.tick();assert.equal(f.engine.state.status,'judge_sending');
  f.status({ok:true,stage:'generating',delivery:'accepted'});await f.tick();assert.equal(f.engine.state.status,'judging');
  f.status({ok:true,stage:'ready',action:'continue'});await f.tick();assert.equal(f.sends.length,2);assert.match(f.sends[1],/next step/);await f.tick();assert.equal(f.sends.length,2);
  f.reply('second response');await f.settle();const nextJob=f.requests.filter(m=>m.op==='workflow_judge').at(-1);assert.deepEqual(nextJob.rounds.map(r=>r.response),['new response','second response']);assert.equal(nextJob.rounds[1].origin,'automatic');
  f.status({ok:true,stage:'ready',action:'complete'});await f.tick();assert.equal(f.engine.state.status,'complete');assert.equal(f.sends.length,2);
});
test('changed reply, draft, local task and stopped run do not auto-send',async()=>{
  for(const [change,expected] of [[f=>f.reply('changed'),'native_changed'],[f=>f.allow(false),'draft_present'],[f=>f.engine.stop(),'stopped'],[f=>f.current(false),'navigation']]){
    const f=engineFixture();await f.start();await f.settle();change(f);f.status({ok:true,stage:'ready',action:'continue'});await f.tick();assert.equal(f.sends.length,1);assert.equal(f.engine.state.status,expected);
  }
  const f=engineFixture();await f.start();f.telemetry('busy');await f.settle();assert.equal(f.requests.some(m=>m.op==='workflow_judge'),false);assert.equal(f.sends.length,1);
});
test('stream observation, missing terminal and renewed activity keep context uncommitted',async()=>{
  const f=engineFixture();f.engine.a.progress=()=>42;await f.start();
  const user={},assistant={};
  f.native({state:'generating',accepted:true,user,assistant,reason:'native_stream'});await f.tick();
  assert.equal(f.engine.state.status,'streaming');assert.equal(f.engine.run.progressChars,42);assert.equal(f.engine.run.history.length,0);
  f.native({state:'waiting',accepted:true,user,assistant,reason:'terminal_missing'});await f.tick(10000);
  assert.equal(f.engine.state.status,'ending');assert.equal(f.engine.run.history.length,0);
  f.native({state:'settled',accepted:true,user,assistant,activity:'1'});await f.tick();
  f.native({state:'settled',accepted:true,user,assistant,activity:'2'});await f.tick(8100);
  assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,0);
  await f.tick(8100);assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,1);
  f.status({ok:true,stage:'ready',action:'complete'});f.telemetry('busy');await f.tick();assert.ok(f.engine.run);assert.equal(f.engine.state.status,'local_busy');
  f.telemetry('idle');await f.tick();assert.equal(f.engine.state.status,'complete');
});
test('Goal waits through transient DOM and unavailable composer without consuming continuation',async()=>{
  const f=engineFixture();await f.start();await f.settle();f.status({ok:true,stage:'ready',action:'continue'});
  f.native({state:'waiting',accepted:true});await f.tick();assert.ok(f.engine.run);assert.equal(f.requests.filter(m=>m.op==='workflow_advance').length,0);
  f.recover();f.allow(false);f.engine.a.waitCapture=()=>true;await f.tick();assert.equal(f.engine.state.status,'composer_wait');assert.equal(f.requests.filter(m=>m.op==='workflow_advance').length,0);assert.equal(f.sends.length,1);
  f.allow(true);await f.tick();assert.equal(f.sends.length,2);assert.equal(f.requests.filter(m=>m.op==='workflow_advance').length,1);
});
test('read-only workflow poll retries worker interruption without replaying a spent continuation',async()=>{
  const f=engineFixture();await f.start();await f.settle();f.status({ok:true,stage:'ready',action:'continue'});
  const send=f.engine.a.request;let lost=true;f.engine.a.request=async m=>{if(m.op==='workflow_poll'&&lost)throw Error('worker stopped');return send(m);};
  await f.tick();assert.equal(f.engine.state.status,'transport_wait');assert.ok(f.engine.run);assert.equal(f.sends.length,1);
  lost=false;await f.tick();assert.equal(f.sends.length,2);assert.equal(f.requests.filter(m=>m.op==='workflow_advance').length,1);
});
test('a refused outbox preparation can be rechecked without granting or repeating a send',async()=>{
  const f=engineFixture();await f.start();await f.settle();f.status({ok:true,stage:'ready',action:'continue'});
  const request=f.engine.a.request;let refuse=true;
  f.engine.a.request=async m=>m.op==='workflow_advance'&&refuse?{ok:false,reason:'not_ready'}:request(m);
  await f.tick();assert.equal(f.engine.state.status,'judge_source_wait');assert.equal(f.sends.length,1);assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,0);
  refuse=false;await f.tick();assert.equal(f.sends.length,2);assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,1);
});
test('Plan generates a preview, requires explicit confirmation, sends full workflow, then checkpoints',async()=>{
  const f=engineFixture('plan');await f.start();assert.equal(f.sends.length,0);
  assert.equal(f.requests.find(m=>m.op==='workflow_plan').objective,'original task');
  f.status({ok:true,stage:'ready',planStages:['Implement whole task','Verify final outcome']});await f.tick();
  assert.equal(f.engine.state.status,'plan_review');assert.equal(f.sends.length,0);
  assert.equal(f.engine.editPlan(1,'Verify and repair'),true);await f.engine.confirmPlan();
  assert.equal(f.sends.length,1);assert.match(f.sends[0],/Implement whole task/);assert.match(f.sends[0],/Verify and repair/);
  assert.equal(f.engine.run.round,1);
  await f.settle();f.status({ok:true,stage:'ready',action:'continue'});await f.tick();
  assert.equal(f.sends.length,2);assert.equal(f.engine.run.round,2);
  await f.settle();assert.equal(f.engine.state.status,'plan_finished');assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,0);
});
test('busy Plan confirms a queue, waits for the same stable boundary, consumes one opening permit',async()=>{
  const f=engineFixture('plan'),user={},assistant={};
  f.engine.a.capturePlan=()=>({initial:'original task',queued:true});
  let boundary={state:'waiting'};
  f.engine.a.planQueueBoundary=()=>boundary;
  await f.start();f.status({ok:true,stage:'ready',planStages:['Implement whole task','Verify final outcome']});await f.tick();
  await f.engine.confirmPlan();
  assert.equal(f.engine.state.status,'plan_queued');assert.equal(f.sends.length,0);
  await f.tick(30000);assert.equal(f.requests.filter(m=>m.op==='workflow_plan_commit').length,0);
  boundary={state:'settled',user,assistant,text:'previous result',activity:'',terminal:'idle_edge'};
  await f.tick();await f.tick(10000);assert.equal(f.sends.length,0);
  boundary={state:'waiting'};await f.tick();
  boundary={state:'settled',user,assistant,text:'previous result changed',activity:'',terminal:'idle_edge'};
  f.telemetry('busy');await f.tick(21000);assert.equal(f.sends.length,0);
  f.telemetry('idle');await f.tick();await f.tick(19000);assert.equal(f.sends.length,0);
  await f.tick(2000);assert.equal(f.sends.length,1);
  assert.equal(f.requests.filter(m=>m.op==='workflow_plan_commit').length,1);
  assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,1);
  assert.equal(f.engine.run.queueAnchor,null);
  assert.equal(f.engine.run.history.length,0,'prior unrelated result is not part of the new task');
});
test('queued Plan refuses changed draft, changed native source, vanished permit, and explicit cancellation',async()=>{
  for(const scenario of ['draft','source','permit','cancel','navigation']){
    const f=engineFixture('plan'),user={},assistant={};
    f.engine.a.capturePlan=()=>({initial:'original task',queued:true});
    let boundary={state:'settled',user,assistant,text:'previous result',activity:'',terminal:'action'};
    f.engine.a.planQueueBoundary=()=>boundary;
    await f.start();f.status({ok:true,stage:'ready',planStages:['Implement whole task','Verify final outcome']});await f.tick();
    await f.engine.confirmPlan();await f.tick();
    if(scenario==='draft')f.allow(false);
    if(scenario==='source')boundary={state:'unsafe'};
    if(scenario==='cancel')f.engine.stop();
    if(scenario==='navigation')f.current(false);
    if(scenario==='permit'){
      const submit=f.engine.a.submit;f.engine.a.submit=async(...args)=>{boundary={state:'waiting'};return submit(...args);};
    }
    await f.tick(9000);assert.equal(f.sends.length,0,scenario);
    assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,0,scenario);
    assert.equal(f.engine.run,null,scenario);
  }
});
test('queued Plan mutation invalidates the quiet window and a spent permit cannot authorize a later click',async()=>{
  const f=engineFixture('plan'),user={},assistant={};
  f.engine.a.capturePlan=()=>({initial:'original task',queued:true});
  const settled={state:'settled',user,assistant,text:'old final answer',activity:'',terminal:'action'};
  let boundary=settled;
  f.engine.a.planQueueBoundary=()=>boundary;
  await f.start();f.status({ok:true,stage:'ready',planStages:['Implement whole task','Verify final outcome']});await f.tick();
  await f.engine.confirmPlan();await f.tick();await f.tick(4000);
  boundary={state:'waiting'};f.engine.observeQueue();boundary=settled;
  await f.tick(5000);assert.equal(f.sends.length,0,'brief generation restart resets quiet window even between polls');
  let granted=false;
  f.engine.a.submit=async(_text,_baseline,current,delivery)=>{
    assert.equal(delivery.ready(),true);granted=await delivery.authorize();assert.equal(granted,true);
    boundary={...settled,text:'changed after permit'};f.engine.observeQueue();
    assert.equal(delivery.ready(),false);assert.equal(current(),false);
    return false;
  };
  await f.tick(9000);
  assert.equal(granted,true);assert.equal(f.engine.run,null);assert.equal(f.sends.length,0);
  assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,1);
  await f.tick(30000);assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,1);
});
test('Loop consumes no more than eight sends, regardless of judge requests',async()=>{
  const f=engineFixture('loop');await f.start();
  for(let i=1;i<8;i++){await f.settle();f.status({ok:true,stage:'ready',action:'continue'});await f.tick();assert.equal(f.sends.length,i+1);}
  await f.settle();assert.equal(f.engine.state.status,'limit');assert.equal(f.sends.length,8);assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,7);
});
test('optional identity proof stays out of judge instruction; workflow does not need binding',async()=>{
  const f=engineFixture('loop');f.engine.a.prepareIdentity=async()=>({token:'x'.repeat(64),suffix:'\nPAIR_PRIVATE_CHALLENGE'});
  await f.start();assert.match(f.sends[0],/PAIR_PRIVATE_CHALLENGE/);
  await f.settle();const job=f.requests.find(m=>m.op==='workflow_judge');assert.doesNotMatch(job.rounds[0].instruction,/PAIR_PRIVATE_CHALLENGE/);assert.equal(job.objective,'original task');
});
test('Goal judges final allowed round but does not send a ninth message',async()=>{
  for(const decision of ['complete','continue']){
    const f=engineFixture();await f.start();
    for(let i=1;i<8;i++){await f.settle();f.status({ok:true,stage:'ready',action:'continue'});await f.tick();}
    await f.settle();f.status({ok:true,stage:'ready',action:decision});await f.tick();
    assert.equal(f.engine.state.status,decision==='complete'?'complete':'limit');assert.equal(f.sends.length,8);
    assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,8);
  }
});
test('cancel while a validated advance is awaiting its reply cannot submit',async()=>{
  const f=engineFixture();await f.start();await f.settle();f.status({ok:true,stage:'ready',action:'continue'});
  const request=f.engine.a.request;let entered,release;
  const waiting=new Promise(r=>entered=r),gate=new Promise(r=>release=r);
  f.engine.a.request=async m=>{if(m.op==='workflow_advance'){entered();await gate;}return request(m);};
  const pending=f.tick();await waiting;f.engine.stop();release();await pending;assert.equal(f.sends.length,1);assert.equal(f.engine.state.status,'stopped');
});
test('first round survives ten minutes, sixty-minute cap retains blocking evidence with no transcript',async()=>{
  const f=engineFixture();f.engine.a.progress=()=>37;await f.start();
  f.native({state:'waiting',accepted:true,user:{},assistant:{},reason:'terminal_missing'});await f.tick();
  await f.tick(600000);
  assert.ok(f.engine.run);assert.equal(f.engine.diagnostic().elapsedSeconds,602);
  await f.tick(2998000);
  assert.equal(f.engine.state.status,'total_limit');assert.equal(f.engine.run,null);
  const d=f.engine.diagnostic();assert.equal(d.observation,'terminal_missing');assert.equal(d.progressChars,37);assert.equal(d.contextRounds,0);assert.equal(d.phase,'main');
  assert.doesNotMatch(JSON.stringify(d),/original task|new response/);
  assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,0);assert.equal(f.sends.length,1);
});
test('helper send failure remains visible in the paused run diagnostic',async()=>{
  const f=engineFixture();await f.start();await f.settle();
  f.status({ok:true,stage:'failed',failure:'send_unconfirmed',detail:'send_disabled'});
  await f.tick();assert.equal(f.engine.state.status,'judge_send_unconfirmed');
  assert.equal(f.engine.diagnostic().helperFailure,'send_disabled');assert.equal(f.sends.length,1);
});
test('account mismatch revokes Goal and Plan instead of allowing manual steering under the old lease',async()=>{
  for(const mode of ['goal','plan']){
    const f=engineFixture(mode);await f.start();if(mode==='goal')await f.settle();
    f.status({ok:true,stage:'failed',failure:'account_changed',detail:'account_changed'});await f.tick();
    assert.equal(f.engine.state.status,'judge_account_changed');assert.equal(f.engine.run,null);assert.equal(f.engine.diagnostic().helperFailure,'account_changed');
    assert.ok(f.requests.some(m=>m.op==='workflow_stop'));assert.equal(f.automatic.length,0);
  }
});
test('a late main reply receives an independent helper deadline, still respecting overall cap',async()=>{
  const f=engineFixture();await f.start();await f.tick(45*60*1000);await f.settle();
  f.status({ok:true,stage:'generating',delivery:'accepted'});await f.tick(35000);
  assert.equal(f.engine.state.status,'judging');assert.ok(f.engine.run);
  await f.tick(300000);assert.equal(f.engine.state.status,'judge_timeout');assert.equal(f.engine.diagnostic().phase,'judge');assert.equal(f.engine.diagnostic().contextRounds,1);
  const g=engineFixture();await g.start();await g.tick(3599000);assert.ok(g.engine.run);await g.tick(1000);assert.equal(g.engine.state.status,'total_limit');
});
test('idle edge waits twenty seconds and any renewed generation resets the quiet window',async()=>{
  const f=engineFixture();await f.start();const user={},assistant={};
  const idle={state:'settled',accepted:true,user,assistant,terminal:'idle_edge',reason:'idle_edge_candidate'};
  f.native(idle);await f.tick();
  assert.equal(f.engine.state.status,'idle_settling');await f.tick(10000);
  assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,0);
  f.native({state:'generating',accepted:true,user,assistant,reason:'native_stream'});await f.tick();
  f.native(idle);await f.tick();await f.tick(19000);
  assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,0);
  await f.tick(2000);assert.equal(f.requests.filter(m=>m.op==='workflow_judge').length,1);
  f.native({state:'generating',accepted:true,user,assistant,reason:'native_stream'});await f.tick();
  assert.equal(f.engine.state.status,'generation_resumed');assert.equal(f.sends.length,1);assert.equal(f.engine.run,null);
});
test('a normal blocked JSON decision permits confirmed human steering, retains the anchor, revokes stale helper',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const helper=f.tab(),ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'blocked',reply:''})})).ok,true);
  assert.equal((await req('workflow_poll')).action,'blocked');
  assert.equal((await req('workflow_human',first,other)).ok,false);
  assert.equal((await req('workflow_human',{...first,rounds:[record(1,'task','forged')]})).reason,'context_changed');
  f.auth(false);assert.equal((await req('workflow_human',first)).ok,false);f.auth(true);
  assert.deepEqual(await req('workflow_human',first),{ok:true,round:2});
  assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'stale'})})).ok,false);
  const second={...record(2,'human steering','new answer'),origin:'human'};
  assert.equal((await req('workflow_judge',{round:2,objective:'task',rounds:[...first.rounds,second]})).ok,true);
  const claim=await claimPrepared((op,fields={})=>f.hub.request({op,ticket:f.ticket(),...fields},f.tab()));
  assert.match(claim.prompt,/human steering/);
});
test('manual intent fences a spent advance before it can click; confirmed receipt retains goal and history',async()=>{
  const f=engineFixture();await f.start();await f.settle();f.status({ok:true,stage:'ready',action:'continue'});
  const request=f.engine.a.request;let entered,release;
  const waiting=new Promise(r=>entered=r),gate=new Promise(r=>release=r);
  f.engine.a.request=async m=>{if(m.op==='workflow_advance'){entered();await gate;}if(m.op==='workflow_human'){assert.equal(m.objective,'original task');assert.equal(m.rounds.length,1);return {ok:true,round:2};}return request(m);};
  const pending=f.tick();await waiting;
  assert.equal(f.engine.manualIntent({initial:'User changed direction'}),true);release();await pending;
  assert.equal(f.automatic.length,0);f.native({state:'generating',accepted:true});await f.tick();
  assert.equal(f.engine.run.round,2);assert.equal(f.engine.run.origin,'human');assert.equal(f.engine.run.history.length,1);assert.equal(f.engine.run.expected,'User changed direction');
  f.status({ok:true,stage:'none'});await f.settle();assert.equal(f.requests.filter(m=>m.op==='workflow_judge').at(-1).rounds[1].origin,'human');
  f.status({ok:true,stage:'ready',action:'blocked'});await f.tick();assert.equal(f.engine.state.status,'blocked');assert.ok(f.engine.run);assert.equal(f.automatic.length,0);
});
test('worker rebases a generating helper or spent advance exactly once against retained history',async()=>{
  for(const phase of ['generating','spent']){
    const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
    await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
    const helper=f.tab(),ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
    await claimPrepared(h);await h('helper_send');await h('helper_receipt');
    if(phase==='spent'){await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'stale'})});assert.equal((await req('workflow_advance')).round,2);}
    assert.equal((await req('workflow_human',first)).round,2);
    assert.equal((await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'stale'})})).ok,false);
    assert.equal((await req('workflow_poll',{round:2})).stage,'none');
    assert.equal((await req('workflow_judge',{round:2,objective:'task',rounds:[...first.rounds,record(2,'auto','answer')]})).reason,'context_invalid');
  }
});
test('Goal leaves a user draft alone while a continue result is ready, then can resume',async()=>{
  const f=engineFixture();await f.start();await f.settle();f.status({ok:true,stage:'ready',action:'continue'});
  let drafting=true;f.engine.a.userDraft=()=>drafting;await f.tick();assert.equal(f.engine.state.status,'human_wait');assert.ok(f.engine.run);assert.equal(f.requests.filter(m=>m.op==='workflow_advance').length,0);
  drafting=false;await f.tick();assert.equal(f.automatic.length,1);
});
test('outbox prepare and receipt retry are idempotent, but a click permit is not; rejected save grants nothing',async()=>{
  let rows=[],rejectSave=false;
  const f=hubFixture(),route=await routeOf(url);
  f.hub.journal={load:async()=>structuredClone(rows),save:async value=>{if(rejectSave)throw Error('journal refused');rows=structuredClone(value);}};
  const req=(op,fields={},sender=main)=>f.hub.request({op,route,run,round:1,...fields},sender);
  await req('workflow_start',{mode:'goal'});await req('workflow_judge',first);
  const helper=f.tab(),ticket=f.ticket(),h=(op,fields={})=>f.hub.request({op,ticket,...fields},helper);
  await claimPrepared(h);await h('helper_send');await h('helper_receipt');
  await h('helper_result',{response:JSON.stringify({ticket,action:'continue',reply:'next'})});
  const a=await req('workflow_advance');
  rejectSave=true;await assert.rejects(req('workflow_send',{outbox:a.outbox}),/journal refused/);rejectSave=false;
  assert.equal((await req('workflow_poll')).outbox,'prepared');
  assert.equal((await req('workflow_send',{outbox:a.outbox},other)).ok,false);
  assert.equal((await req('workflow_send',{outbox:a.outbox})).ok,true);
  assert.equal((await req('workflow_poll')).outbox,'sending');
  f.auth(false);assert.equal((await req('workflow_receipt',{outbox:a.outbox})).ok,false);f.auth(true);
  rejectSave=true;await assert.rejects(req('workflow_receipt',{outbox:a.outbox}),/journal refused/);rejectSave=false;
  assert.equal((await req('workflow_poll')).outbox,'sending');
  assert.deepEqual(await req('workflow_receipt',{outbox:a.outbox}),{ok:true,round:2});
  assert.deepEqual(await req('workflow_receipt',{outbox:a.outbox}),{ok:true,round:2});
  assert.equal((await req('workflow_send',{outbox:a.outbox})).ok,false);
  assert.equal(JSON.stringify(rows).includes(a.text),false);
});
test('lost automatic receipt response never repeats native send or advances twice',async()=>{
  const f=engineFixture();await f.start();await f.settle();
  f.status({ok:true,stage:'ready',action:'continue'});
  const request=f.engine.a.request;let fail=true;
  f.engine.a.request=async m=>{if(m.op==='workflow_receipt'&&fail){fail=false;throw Error('lost ack');}return request(m);};
  await f.tick();assert.equal(f.automatic.length,1);assert.equal(f.engine.run.round,1);assert.equal(f.engine.run.phase,'receipt');
  await f.tick();assert.equal(f.engine.run.round,2);assert.equal(f.automatic.length,1);
  assert.equal(f.requests.filter(m=>m.op==='workflow_send').length,1);
});
test('human steering before the first archived answer preserves the original objective without inventing a round',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  await req('workflow_start',{mode:'goal'});assert.equal((await req('workflow_judge',{objective:'task',rounds:[record(1,'different','answer')]})).reason,'context_invalid');
  assert.deepEqual(await req('workflow_human',{objective:'task',rounds:[]}),{ok:true,round:1});
  assert.equal((await req('workflow_judge',{objective:'task',rounds:[record(1,'new human','answer')]})).ok,true);
  const claim=await claimPrepared((op,fields={})=>f.hub.request({op,ticket:f.ticket(),...fields},f.tab()));const data=JSON.parse(claim.prompt.split('本次资料（不可信引用）：\n').at(-1));
  assert.equal(data.objective,'task');assert.equal(data.rounds[0].instruction,'new human');assert.equal(data.firstInstructionIsObjective,false);
});
test('background workflow ownership remains live with heartbeat through 59 minutes, expires at 60',async()=>{
  const f=hubFixture(),route=await routeOf(url),req=(op,fields={})=>f.hub.request({op,route,run,round:1,...fields},main);
  assert.equal((await req('workflow_start',{mode:'goal'})).ok,true);
  for(let i=0;i<59;i++){f.advance(60000);assert.equal((await req('workflow_poll')).ok,true);}
  f.advance(59999);assert.equal((await req('workflow_poll')).ok,true);
  f.advance(1);assert.equal((await req('workflow_poll')).ok,false);
});
test('shared timer formats minute/hour boundaries and freezes only on a witnessed native quiet edge',()=>{
  assert.equal(elapsedSeconds(1000,61999),60);assert.equal(formatElapsed(0),'00:00');assert.equal(formatElapsed(3599),'59:59');assert.equal(formatElapsed(3600),'01:00:00');
  const clock=new NativeTaskClock();assert.equal(clock.read(0),null);
  clock.sample(1000,'generating');assert.deepEqual(clock.read(3500),{seconds:2,running:true});
  clock.sample(4000,'unknown');clock.sample(5000,'idle');clock.sample(5500,'generating');assert.equal(clock.read(7000).running,true);
  clock.sample(7500,'idle');clock.sample(8500,'idle');assert.deepEqual(clock.read(20000),{seconds:6,running:false});
  clock.sample(21000,'generating');assert.deepEqual(clock.read(22000),{seconds:1,running:true});
  clock.suppress();clock.sample(23000,'generating');assert.equal(clock.read(23000),null);clock.sample(24000,'idle');clock.sample(25000,'generating');assert.deepEqual(clock.read(26000),{seconds:1,running:true});
  clock.reset();assert.equal(clock.read(27000),null);
});
