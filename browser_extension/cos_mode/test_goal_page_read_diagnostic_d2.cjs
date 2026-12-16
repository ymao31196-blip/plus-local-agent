// Synthetic exact branch tests, no real page, browser, or network.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const [base,dest]=process.argv.slice(2);
const read=(p,n)=>fs.readFileSync(path.join(p,n),'utf8');
const code=p=>{const s=read(p,'fiber.js');return s.slice(s.indexOf('  function shellTurnSource('),s.indexOf('  /**',s.indexOf('    return { entry, place, messages, calls, slots, callSources, executionIds, images,')))+'\nshellTurnSource'};
const context={shellQuestionPlace:()=>null,str:v=>typeof v==='string'&&v?v:null,
  MAX_TURN_ITEMS:6,MAX_TRACE_TEXT:100,MAX_TRACE_SAY:100,MAX_ROWS:2,MAX_CALLS:10,
  ownServerName:s=>s==='fixture',toolName:s=>s,shellItemText:i=>i.content,
  turnEndMessageId:ms=>ms.find(m=>m.end_turn)?.id||null,budgetedText:s=>s,
  ONLY_CONTENT_REFERENCES:/^never$/};
const old=vm.runInNewContext(code(base),context),next=vm.runInNewContext(code(dest),context);
const section={querySelectorAll:()=>[]};
const user=(id='u',server=id)=>({type:'user-message',messageId:id,serverMessageId:server,message:'Synthetic user'});
const final={type:'assistant-message',messageId:'a',content:'Synthetic final',phase:'final_answer',completed:true};
const exec=id=>({type:'dynamic-tool-call',tool:'exec',callId:id});
const mcp=id=>({type:'mcp-tool-call',callId:id,invocation:{server:'fixture',tool:'test'},completed:true});
const group=(...items)=>({type:'chatgpt-reasoning-group',items,completed:true});
const node=(items,id='turn',ids=['u','a'])=>({memoizedProps:{entry:{id,turn:{items,status:'complete',messageIds:ids}}}});
const cases=[
 ['shellNoEntry',{},'turn'],
 ['shellNoTurnId',node([user(),final]),null],
 ['shellIdMismatch',node([user(),final],'other'),'turn'],
 ['shellItemLimit',node(Array(7).fill({})),'turn'],
 ['shellDuplicateMessage',node([user(),user()]),'turn'],
 ['shellUserIdMismatch',node([user('client','server'),final]),'turn'],
 ['shellWorkLimit',node([group(...Array(7).fill({}))]),'turn'],
 ['shellDuplicateSpare',node([group(exec('x'),{},exec('x'))]),'turn'],
 ['shellDuplicateExec',node([group(exec('x'),exec('x'))]),'turn'],
 ['shellDuplicateCall',node([group(mcp('x'),mcp('x'))]),'turn'],
 ['shellMediaCollision',node([user(),{type:'generated-image',chatGptMessageId:'u',src:'sediment://file_12345678',status:'completed'}]),'turn']
];
const keys=cases.map(c=>c[0]);
const empty=()=>Object.fromEntries(keys.map(k=>[k,0]));
for(const [reason,fiber,turnId] of cases){
  const stats=empty();assert.equal(old(fiber,section,turnId),null);assert.equal(next(fiber,section,turnId,stats),null);
  assert.equal(stats[reason],1);assert.equal(Object.values(stats).reduce((a,b)=>a+b,0),1);
  console.log('PASS exact reason '+reason);
}
const fixture=node([user(),final]);const stats=empty();
assert.equal(JSON.stringify(next(fixture,section,'turn',stats)),JSON.stringify(old(fixture,section,'turn')));
assert.equal(Object.values(stats).reduce((a,b)=>a+b,0),0);
console.log('PASS healthy final unchanged');
const ps=read(dest,'panel.js'),pc=ps.slice(ps.indexOf('function pageReadDiagnosticReport('),ps.indexOf('el("goal-read-diagnostic").addEventListener'));
const report=vm.runInNewContext(pc+'\npageReadDiagnosticReport');
const result=report({page:{ok:true,pageReadVersion:'V8-D2',pageReadState:'empty',pageReadAt:900,
  pageRead:{...Object.fromEntries(keys.map(k=>[k,1])),helperBuild:802,accepted:0,private:'PRIVATE'}}},1000);
assert.equal(result.contentBuild,'V8-D2');assert.equal(result.helperBuild,802);
for(const k of keys)assert.equal(result[k],1);
assert.ok(!JSON.stringify(result).includes('PRIVATE'));
assert.equal(report({page:{ok:true,pageReadVersion:'V8-D1'}},1000).state,'wrong_build');
console.log('PASS all rejection counters reach user-facing anonymous report');
console.log('PASS '+(cases.length+2)+' diagnostic test groups');

