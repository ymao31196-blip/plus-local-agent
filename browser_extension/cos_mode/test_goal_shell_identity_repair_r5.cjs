// Exact shell identity tests on synthetic data only (no live browser).
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const [base,dest]=process.argv.slice(2);
const read=(p,n)=>fs.readFileSync(path.join(p,n),'utf8');
const js=read(dest,'fiber.js'),oldJs=read(base,'fiber.js');
const extract=(s,start,end)=>s.slice(s.indexOf(start),s.indexOf(end,s.indexOf(start)));
const context={str:v=>typeof v==='string'&&v?v:null,shellQuestionPlace:()=>null,
 MAX_TURN_ITEMS:5000,MAX_TRACE_TEXT:1000,MAX_TRACE_SAY:100,MAX_ROWS:200,MAX_CALLS:10,
 ownServerName:s=>s==='fixture',toolName:s=>s,shellItemText:i=>i.content,
 turnEndMessageId:ms=>ms.find(m=>m.end_turn)?.id||null,budgetedText:s=>s,
 ONLY_CONTENT_REFERENCES:/^never$/};
const idFn=vm.runInNewContext(extract(js,'  function shellIdentity(','  function shellTurnSource(')+'\nshellIdentity',context);
const shell=vm.runInNewContext(extract(js,'  function shellIdentity(','  /**\n   * Whether a node belongs')+'\nshellTurnSource',context);
const old=vm.runInNewContext(extract(oldJs,'  function shellTurnSource(','  /**\n   * Whether a node belongs')+'\nshellTurnSource',context);
const U='11111111-1111-4111-8111-111111111111',T='22222222-2222-4222-8222-222222222222',
 F='33333333-3333-4333-8333-333333333333',A='44444444-4444-4444-8444-444444444444',P='fallback-turn-0';
const user=(id=U,server=id)=>({type:'user-message',messageId:id,serverMessageId:server,message:'Synthetic prompt'});
const final={type:'assistant-message',messageId:A,content:'Synthetic final',phase:'final_answer',completed:true};
const entry=(id=T,items=[user(),final],ids=[U,A],status='complete')=>({id,turn:{status,items,messageIds:ids}});
const fiber=e=>({memoizedProps:{entry:e}});
const section={querySelectorAll:()=>[]};
const keys=['shellNoEntry','shellNoTurnId','shellIdMismatch','shellItemLimit','shellDuplicateMessage',
 'shellUserIdMismatch','shellWorkLimit','shellDuplicateSpare','shellDuplicateExec','shellDuplicateCall','shellMediaCollision',
 'shellOuterIdentity','shellUserIdentity','shellSearchPositional','shellOuterNotUnique','shellNoStableOuter','shellAlternateUnproven'];
const blank=()=>Object.fromEntries(keys.map(k=>[k,0]));
let n=0;
const test=(name,fn)=>{fn();console.log('PASS '+name);n++};
test('historical exact search key preserves all core model evidence',()=>{
 const a=old(fiber(entry()),section,T,blank()),b=shell(fiber(entry()),section,T,blank(),U,true);
 assert.equal(b.pageTurnId,T);const {pageTurnId,...rest}=b;
 assert.equal(JSON.stringify(rest),JSON.stringify(a));
});
test('positional key with unique direct model identity formerly rejected',()=>{
 const e=entry(),s=blank();
 assert.equal(old(fiber(e),section,P,blank()),null);
 const b=shell(fiber(e),section,P,s,T,true);
 assert.equal(b.pageTurnId,T);assert.equal(b.endMessageId,A);assert.equal(s.shellOuterIdentity,1);
});
test('positional key with unique first-user membership recovers exact evidence',()=>{
 const e=entry(),s=blank();
 assert.equal(old(fiber(e),section,P,blank()),null);
 const b=shell(fiber(e),section,P,s,U,true);
 assert.equal(b.pageTurnId,U);assert.equal(b.endMessageId,A);assert.equal(s.shellUserIdentity,1);
});
test('direct stable outer identity also handles a non-positional presentation key',()=>{
 const s=blank();assert.equal(idFn(entry(),F,T,true,s),T);assert.equal(s.shellOuterIdentity,1);
});
test('duplicate outer anchor refuses recovery',()=>{
 const s=blank();assert.equal(shell(fiber(entry()),section,P,s,T,false),null);
 assert.equal(s.shellOuterNotUnique,1);assert.equal(s.shellIdMismatch,1);
});
test('positional outer key is never accepted as alternate',()=>{
 const s=blank();assert.equal(shell(fiber(entry()),section,P,s,P,true),null);assert.equal(s.shellNoStableOuter,1);
});
test('foreign outer UUID refuses recovery',()=>{
 const s=blank();assert.equal(shell(fiber(entry()),section,P,s,F,true),null);
 assert.equal(s.shellAlternateUnproven,1);assert.equal(s.shellIdMismatch,1);
});
test('user alias is not allowed for a contradictory non-positional search key',()=>{
 assert.equal(shell(fiber(entry()),section,F,blank(),U,true),null);
});
test('mismatched server/client user ID rejects alias',()=>{
 assert.equal(shell(fiber(entry(T,[user(U,F),final])),section,P,blank(),U,true),null);
});
test('absence of exact user membership rejects alias',()=>{
 assert.equal(shell(fiber(entry(T,[user(),final],[A])),section,P,blank(),U,true),null);
});
test('duplicate or non-first user anchor refuses alias',()=>{
 assert.equal(shell(fiber(entry(T,[user(),user(),final])),section,P,blank(),U,true),null);
 assert.equal(shell(fiber(entry(T,[user(F),user(),final],[F,U,A])),section,P,blank(),U,true),null);
});
test('no terminal is fabricated for live response',()=>{
 const b=shell(fiber(entry(T,[user(),{...final,completed:false}],[U,A],'in_progress')),section,P,blank(),U,true);
 assert.equal(b.endMessageId,null);assert.equal(b.messages.find(m=>m.id===A).end_turn,false);
});
test('duplicate authored IDs continue to reject after direct recovery',()=>{
 const s=blank();assert.equal(shell(fiber(entry(T,[user(),user(),final])),section,P,s,T,true),null);
 assert.equal(s.shellDuplicateMessage,1);
});
test('raw gate and diagnostic output preserve bounded values',()=>{
 const panel=read(dest,'panel.js');
 const render=vm.runInNewContext(extract(panel,'function pageReadDiagnosticReport(','el("goal-read-diagnostic").addEventListener')+'\npageReadDiagnosticReport');
 const value=render({page:{ok:true,pageReadVersion:'V8-F1',pageReadState:'ok',pageReadAt:900,pageRead:{helperBuild:811,shellUserIdentity:2,shellOuterIdentity:0,accepted:2,private:'PRIVATE'}}},1000);
 assert.equal(value.contentBuild,'V8-F1');assert.equal(value.shellUserIdentity,2);assert.equal(value.accepted,2);
 assert.ok(!JSON.stringify(value).includes('PRIVATE'));
});
console.log('PASS '+n+' identity repair unit test groups');

