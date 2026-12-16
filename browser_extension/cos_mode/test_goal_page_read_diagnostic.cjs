// Pure synthetic tests; no browser or network.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const read=(p,n)=>fs.readFileSync(path.join(p,n),'utf8');
const [base,dest]=process.argv.slice(2);
const panel=read(dest,'panel.js');
const code=panel.slice(panel.indexOf('function pageReadDiagnosticReport('),panel.indexOf('el("goal-read-diagnostic").addEventListener'));
const report=vm.runInNewContext(code+'\npageReadDiagnosticReport');
const copy=o=>JSON.parse(JSON.stringify(o));
let n=0;
const check=(label,fn)=>{fn();console.log('PASS '+label);n++};
check('not attached is explicit',()=>assert.deepEqual(copy(report(null,1000)),{panelBuild:'V8-D1',contentBuild:null,state:'not_attached'}));
check('old content cannot impersonate D1',()=>assert.equal(report({page:{ok:true,pageRead:{helperBuild:801}}},1000).state,'wrong_build'));
check('only anonymous allowlisted values survive',()=>{
  const value=copy(report({conversationId:'PRIVATE',url:'PRIVATE',page:{ok:true,pageReadVersion:'V8-D1',pageReadState:'empty',pageReadAt:900,
    rawMessage:'PRIVATE',pageRead:{sections:3,missingFiber:3,accepted:0,helperBuild:801,rawTurns:0,
      account:'PRIVATE',toolArgs:'PRIVATE',invalidTurns:-1,coreErrors:NaN,displayErrors:1e10}}},1000));
  assert.deepEqual(value,{panelBuild:'V8-D1',contentBuild:'V8-D1',state:'empty',ageMs:100,helperBuild:801,sections:3,missingFiber:3,rawTurns:0,accepted:0});
  assert.ok(!JSON.stringify(value).includes('PRIVATE'));
});
check('no reply is not falsely reported as empty',()=>{
  const v=report({page:{ok:true,pageReadVersion:'V8-D1',pageReadState:'no_reply',pageReadAt:900,pageRead:null}},1000);
  assert.equal(v.state,'no_reply');assert.equal(v.accepted,undefined);
});
check('current, foreign, conflict and exact owner filter parity',()=>{
  const a=read(base,'content.js'),b=read(dest,'content.js');
  const get=s=>s.slice(s.indexOf('turns: answer.turns.filter((turn) => {'),s.indexOf('        rows: new Map(',s.indexOf('turns: answer.turns.filter((turn) => {'))).replace('turns: answer.turns.filter','answer.turns.filter').replace(/,\s*$/,'');
  const run=(s,turns,ownedPageTurn)=>{
    const ctx={answer:{turns},ownedPageTurn,askedConversation:'current',concreteConversation:x=>x||null,diagnosticConflicts:0,diagnosticForeign:0};
    const list=vm.runInNewContext(get(s),ctx);
    return {list:copy(list),conflict:ctx.diagnosticConflicts,foreign:ctx.diagnosticForeign};
  };
  const own={conversationId:'provisional',conversationConflict:true};
  const turns=[{conversationId:'current'},{conversationId:'foreign'},{conversationConflict:true},own,{}];
  const old=run(a,turns,own),next=run(b,turns,own);
  assert.deepEqual(next.list,old.list);assert.equal(next.conflict,1);assert.equal(next.foreign,1);
});
check('helper change is only a build marker',()=>assert.equal(read(dest,'fiber.js').replace('helperBuild:801,',''),read(base,'fiber.js').replace(/\r\n/g,'\n')));
console.log('PASS '+n+' diagnostic unit test groups');

