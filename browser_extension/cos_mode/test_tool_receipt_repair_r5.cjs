// Pure, offline regressions against the exact packaged display-only helper.
// No browser connection, session data, network or production resources.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const input=process.argv[2];
if(!input)throw Error('Pass candidate directory or helper file');
let js=fs.statSync(input).isDirectory()?fs.readFileSync(path.join(input,'extension','fiber.js'),'utf8'):fs.readFileSync(input,'utf8');
if(js.includes('  function shellRequestMetadata(')){
  const a=js.indexOf('  // Presentation-only receipt from an exact already-mounted tool source relation.');
  const b=js.indexOf('  function shellRequestMetadata(',a);
  assert.ok(a>=0&&b>a);js=js.slice(a,b);
}
const MAX_CALLS=200;
const context={
  MAX_CALLS,str:v=>typeof v==='string'&&v?v:null,num:v=>Number.isFinite(v)?v:null,
  requestOf:m=>m?.request||null,resultOf:m=>m?.result||null,
  plaDisplayPathSource:p=>p?.split('/')[1]||null,plaDisplayResultSource:r=>r?.app||null,
  toolName:p=>p?.split('/').at(-1)||null,
  conflictingRequestScope:(a,b)=>['request_id','working_turn_id','turn_exchange_id'].some(k=>
    a.metadata?.[k]&&b.metadata?.[k]&&a.metadata[k]!==b.metadata[k])
};
const evaluate=vm.runInNewContext(js+'\nplaDisplayReceiptEvidence',context);
const call={messageId:'q',source:'pla',tool:'capability_invoke'};
const req={request:{messageId:'q',path:'/pla/capability_invoke',requestId:'r',createTime:100},metadata:{request_id:'r',working_turn_id:'a'}};
const mid={author:{role:'assistant'},recipient:'all',status:'finished_successfully',metadata:{parent_id:'q',request_id:'r',working_turn_id:'a'}};
const response={author:{role:'tool',name:'api_tool.call_tool'},recipient:'all',status:'finished_successfully',
  metadata:{parent_id:'m',request_id:'r',working_turn_id:'a'},result:{app:'pla',resource:'/pla/capability_invoke'},create_time:105};
function result({rsp=response,middle=mid,extra=[],include=['q','m','z'],ref=null}={}){
  const map=new Map([['q',req],['m',middle],['z',rsp],...extra]);
  return evaluate([call],new Map([['q',{id:ref,source:'pla',tool:'capability_invoke'}]]),
    new Set(include),id=>map.get(id)||null).get('q');
}
assert.equal(result().answered,true,'exact unambiguous intermediate parent chain must confirm');
assert.equal(result().returnedTime,105);
assert.equal(result({rsp:{...response,metadata:{...response.metadata,parent_id:'q'}}}).answered,true);
assert.equal(result({include:['q','z']}).answered,false,'never follow an intermediate node outside admitted turn');
assert.equal(result({middle:{...mid,metadata:{...mid.metadata,parent_id:'m'}}}).answered,false,'cycle denied');
assert.equal(result({middle:{...mid,metadata:{...mid.metadata,working_turn_id:'b'}}}).answered,false,'cross-turn denied');
assert.equal(result({middle:{...mid,end_turn:true}}).answered,false,'end-turn boundary denied');
assert.equal(result({middle:{...mid,recipient:'api_tool.call_tool'}}).answered,false,'other tool boundary denied');
assert.equal(result({rsp:{...response,status:'in_progress'}}).answered,false);
assert.equal(result({rsp:{...response,status:'finished_error'}}).answered,false,'unrecognized terminal outcome stays unconfirmed');
assert.equal(result({rsp:{...response,result:{app:'cos',resource:'/cos/capability_invoke'}}}).answered,false);
assert.equal(result({rsp:{...response,result:{app:'pla',resource:'/pla/diagnose_client'}}}).answered,false);
assert.equal(result({rsp:{...response,metadata:{...response.metadata,request_id:'other'}}}).answered,false);
assert.equal(result({extra:[['z2',response]],include:['q','m','z','z2']}).answered,false,'duplicate result denied');
assert.equal(result({extra:[['q2',{...req,request:{...req.request,messageId:'q2'}}]],include:['q','m','z','q2']}).answered,false,'ambiguous same-scope request denied');
assert.equal(result({ref:'z'}).answered,true,'existing exact widget source retained');
assert.equal(result({ref:'z',include:['q','m']}).answered,false,'unadmitted referenced result denied');
assert.equal(result({ref:'z',rsp:{...response,metadata:{...response.metadata,parent_id:'q2'}},
  extra:[['q2',{...req,request:{...req.request,messageId:'q2'}}]],include:['q','m','z','q2']}).answered,false,'contradictory explicit widget parent denied');
console.log('PASS exact chain, membership, duplicate/conflict, wrong source/tool, pending/failure and widget regressions');
