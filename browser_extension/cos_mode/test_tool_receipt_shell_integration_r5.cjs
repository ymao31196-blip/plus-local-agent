// Offline, synthetic shell-turn fixtures only. No browser, network, or production state.
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'), crypto=require('node:crypto'),path=require('node:path');
const digest=s=>crypto.createHash('sha256').update(s).digest('hex');
const p1=fs.readFileSync(process.argv[2]||path.join(__dirname,'../build/cos-mode-r5-human-pause-delivery-v2/extension/fiber.js'),'utf8');
const p2=fs.readFileSync(process.argv[3]||path.join(__dirname,'../build/cos-mode-r5-human-pause-receipt-repair-v2/extension/fiber.js'),'utf8');
assert.equal(digest(p1),'f4c6602217d30ddb08ed5c7e6a778340c65ec213dfc06259622ff28ec847be9a');
assert.equal(digest(p2),'aac198eed1dffd17bfb732eee21b5585145986368d23c0da36ba87bb3106d2ba');
const slice=(s,a,b)=>{
 const i=s.indexOf(a),j=s.indexOf(b,i+a.length);
 assert.ok(i>=0&&j>i,'Missing source anchor: '+a+' / '+b);
 return s.slice(i,j);
};
function compile(s){
 const src=[
   slice(s,'  const PLAIN_APPS =','  let OUR_APPS ='),
   slice(s,'  const APP_ID =','  const SURFACES ='),
   slice(s,'  function appIdOf(','  /** Which surface'),
   slice(s,'  const PATH_HEAD =','  // Captured before'),
   slice(s,'  function str(','  /** A model slug'),
   slice(s,'  function num(','  function int('),
   slice(s,'  function requestOf(','  /**\n   * Every request id'),
   slice(s,'  function toolName(','  /**'),
   slice(s,'  function sightingsOf(','  /** Native results'),
   slice(s,'  function viewCallsOf(','  /** Exact local/server pair'),
   slice(s,'  function shellCurrentPath(','  /** #318 identified'),
   slice(s,'  // Presentation-only receipt from an exact already-mounted tool source relation.','  /** Public shell titles/preambles')
 ].join('\n');
 const env={
   MAX_TEXT:200,MAX_ROWS:400,MAX_CALLS:200,MAX_TURN_TEXT:10000,MAX_RENDERED_TEXT:1000,
   own:Object.prototype.hasOwnProperty,
   shellLiveMapping:fiber=>fiber.live, // controlled stub for the already-validated live snapshot
   ownServerName:()=>null,
   hiddenMessage:()=>false,thoughtMessage:()=>false,channelOf:m=>m.channel,
   authoredText:()=>null,budgetedText:()=>null
 };
 return vm.runInNewContext(src+'\n({shellRequestMetadata,shellCurrentPath,viewCallsOf})',env);
}
const old=compile(p1), fixed=compile(p2);
const APP='asdk_app_6ac9118036f4819196b7908f6809c9fc';
const RID='synthetic-request', WID='synthetic-working-turn';
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
function caseOf(api,opts={}){
 const tool=opts.tool||'capability_describe', cid=opts.cid||A, q='q', m='m', z='z', a='a', u='u';
 const scope={request_id:RID,working_turn_id:WID};
 const path='/'+APP+'/link_fixture/'+tool;
 const mk=(id,parent,fields)=>({id,parent,message:{id,metadata:{parent_id:parent,...scope},status:'finished_successfully',recipient:'all',...fields}});
 const mapping={
   u:mk(u,null,{author:{role:'user'}}),
   q:mk(q,u,{author:{role:'assistant'},recipient:'api_tool.call_tool',content:{text:JSON.stringify({path})},create_time:1700000000}),
   m:mk(m,q,{author:{role:'assistant'},end_turn:false}),
   z:mk(z,m,{author:{role:'tool',name:'api_tool.call_tool'},create_time:1700000003,metadata:{parent_id:m,...scope,invoked_resource:{app_name:'PLA-TEST',resource_uri:path}}}),
   a:mk(a,z,{author:{role:'assistant'},end_turn:true})
 };
 if(opts.resultPatch) Object.assign(mapping.z.message,opts.resultPatch(mapping.z.message));
 if(opts.intermediatePatch) Object.assign(mapping.m.message,opts.intermediatePatch(mapping.m.message));
 if(opts.modify) opts.modify(mapping);
 const turn={messageIds:opts.ids||[u,q,a],items:[{type:'user-message',messageId:u},{type:'mcp-tool-call',callId:q,completed:true,invocation:{server:'PLA-TEST',tool},...(opts.widget?{widgetStateSource:{messageId:z}}:{})}],status:'complete'};
 if(opts.duplicateCall) turn.items.push(turn.items[1]);
 const entry={turn};
 const renderedConversation={mapping,current_node:a};
 const live=opts.cacheOnly?null:{renderedTurns:[{turn}],renderedConversation};
 const cache=opts.cacheOnly||opts.cacheConflict?[{queryKey:['chatgpt-conversation',cid],state:{data:{conversation_id:opts.cacheConflict?B:cid,mapping}}}]:[];
 const refs=new Map(),calls=api.viewCallsOf(null,true,turn,refs);
 const metadata=api.shellRequestMetadata({live},cache,{entry,callSources:new Map(),executionIds:[],calls:[]},{conversationId:cid,conflict:!!opts.routeConflict},[],calls,refs);
 return {confirmed:calls[0]?.answered??false,returnedTime:calls[0]?.returnedTime??null,metadataCount:metadata.length,calls:calls.length};
}
let passed=0;
function check(name,fn){fn();passed++;console.log('PASS '+name);}
for(const tool of ['capability_invoke','capability_describe','task_result','capability_search']){
 check('parent V1 false negative / V2 integrated current-path success '+tool,()=>{
  assert.equal(caseOf(old,{tool}).confirmed,false);
  const v=caseOf(fixed,{tool});assert.equal(v.confirmed,true);assert.equal(v.returnedTime,1700000003);
 });
}
check('typed widget exact relation',()=>assert.equal(caseOf(fixed,{tool:'capability_invoke',widget:true}).confirmed,true));
check('late result absent then available in a new scan',()=>{
 assert.equal(caseOf(fixed,{resultPatch:r=>({status:'in_progress'})}).confirmed,false);
 assert.equal(caseOf(fixed).confirmed,true);
});
check('explicit error terminal is not falsely confirmed',()=>assert.equal(caseOf(fixed,{resultPatch:r=>({status:'finished_error'})}).confirmed,false));
check('timeout returned as a terminal tool error is acknowledged as returned, not as action success',()=>{
 const v=caseOf(fixed,{resultPatch:r=>({status:'finished_successfully',content:{content_type:'text',parts:['{\"is_error\":true,\"error\":\"execution timed out\"}']}})});
 assert.equal(v.confirmed,true);assert.equal(v.returnedTime,1700000003);
});
check('timeout without a terminal page result remains unconfirmed',()=>assert.equal(caseOf(fixed,{resultPatch:r=>({status:'in_progress',content:{content_type:'text',parts:['execution timed out']}})}).confirmed,false));
check('invalid current branch / wrong user path fail closed',()=>assert.equal(caseOf(fixed,{modify:m=>{m.a.parent='q';}}).confirmed,false));
check('cross-route and cache conversation mismatch fail closed',()=>{
 assert.equal(caseOf(fixed,{routeConflict:true}).confirmed,false);
 assert.equal(caseOf(fixed,{cacheConflict:true}).confirmed,false);
});
check('wrong tool or app cannot confirm',()=>{
 assert.equal(caseOf(fixed,{resultPatch:r=>({metadata:{...r.metadata,invoked_resource:{app_name:'PLA-TEST',resource_uri:'/pla/diagnose_client'}}})}).confirmed,false);
 assert.equal(caseOf(fixed,{resultPatch:r=>({metadata:{...r.metadata,invoked_resource:{app_name:'Chat On Steroids Core',resource_uri:'/cos/capability_describe'}}})}).confirmed,false);
});
check('explicit conflicting request/turn scopes denied',()=>{
 assert.equal(caseOf(fixed,{resultPatch:r=>({metadata:{...r.metadata,request_id:'other'}})}).confirmed,false);
 assert.equal(caseOf(fixed,{intermediatePatch:r=>({metadata:{...r.metadata,working_turn_id:'other'}})}).confirmed,false);
});
check('duplicate typed calls rejected',()=>assert.equal(caseOf(fixed,{duplicateCall:true}).calls,0));
check('separate synthetic windows do not inherit confirmation',()=>{
 assert.equal(caseOf(fixed,{cid:A}).confirmed,true);
 assert.equal(caseOf(fixed,{cid:B,resultPatch:r=>({status:'in_progress'})}).confirmed,false);
});
check('refresh cache only with complete selected ids can recover',()=>assert.equal(caseOf(fixed,{cacheOnly:true,ids:['u','q','m','z','a']}).confirmed,true));
check('refresh cache only with omitted path stays unconfirmed (known limit)',()=>assert.equal(caseOf(fixed,{cacheOnly:true}).confirmed,false));
console.log('PASS '+passed+' integrated offline cases; NOT real page, Native Messaging, or authenticated browser handshake.');

