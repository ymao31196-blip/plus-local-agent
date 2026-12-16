// Exercises exact packaged receipt parser, session check and Native Host
// projection with a synthetic native port. No installed host or account access.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const {webcrypto}=require('node:crypto');
const root=path.join(process.argv[2],'extension');
const read=n=>fs.readFileSync(path.join(root,n),'utf8');
const timers=new Set(),set=(f,ms)=>{const t=setTimeout(()=>{timers.delete(t);f();},ms);timers.add(t);return t;};
const clear=t=>{clearTimeout(t);timers.delete(t);};
const A='https://chatgpt.com/c/11111111-1111-4111-8111-111111111111',B='https://chatgpt.com/c/22222222-2222-4222-8222-222222222222';
let url=A,listener,onNative,hostCalls=0,store={},receipt;
const chrome={runtime:{id:'fixture',getURL:f=>'chrome-extension://fixture/'+f,
  onMessage:{addListener:f=>listener=f},onInstalled:{addListener(){}},onStartup:{addListener(){}},
  connectNative(){return {onDisconnect:{addListener(){}},onMessage:{addListener:f=>onNative=f},
    postMessage(m){hostCalls++;queueMicrotask(()=>onNative({protocol:1,state:'connected',scope:'conversation',
      match:{number:1,proof:'a'.repeat(64),method:m.conversation.receipt?'widget':'exact'},
      activities:[],tasks:[],counts:{},call_receipt:receipt}));},disconnect(){}};}},
  storage:{local:{get:async()=>({conversationBindings:store}),set:async v=>store=v.conversationBindings}},
  sidePanel:{setPanelBehavior:async()=>{},open:async()=>{}},
  tabs:{get:async()=>({url}),sendMessage:async()=>({ok:true})}};
const context=vm.createContext({chrome,crypto:webcrypto,URL,TextEncoder,setTimeout:set,clearTimeout:clear,console});
for(const name of ['session_identity.js','pla-finish-evidence.js','pla-monitor.js']){
  vm.runInContext(read(name).replace(/^import ".\/session_identity\.js";\s*/,''),context,{filename:name});
}
const sender={id:'fixture',url:A,tab:{id:1},documentId:'fixture-doc',frameId:0};
const request=(msg,s=sender)=>new Promise(resolve=>{if(!listener(msg,s,resolve))resolve(null);});
(async()=>{
  const route=await context.PlaSessionIdentity.routeOf(A),msg={op:'widget_receipt',route,receipt:'b'.repeat(64),nonce:'c'.repeat(64)};
  const finish={status:'blocked',checks:{passed:1,failed:1,unverified:0},remaining:1};
  receipt={call_id:'d'.repeat(32),tool:'capability_invoke',finish};
  const accepted=await request(msg);
  assert.equal(accepted.ok,true);assert.equal(accepted.call_receipt.finish.status,'blocked');
  const evidence={calls:[receipt.call_id],noticeCount:1,notices:[{call_id:receipt.call_id,notice:accepted.call_receipt.finish}]};
  assert.equal(context.PlaJudgeProtocol.unresolvedFinish(evidence),true);
  receipt={...receipt,finish:{...finish,remaining:65}};
  assert.equal((await request(msg)).call_receipt.finish,undefined);
  receipt={...receipt,tool:'diagnose_client',finish};
  assert.equal((await request(msg)).call_receipt.finish,undefined);
  const summary=await request({op:'status',route});
  assert.equal(summary.call_receipt,undefined);assert.equal(summary.finish,undefined);
  const before=hostCalls;url=B;
  assert.equal((await request(msg)).ok,false);assert.equal(hostCalls,before);
  console.log('PASS exact widget-only Finish receipt projection; malformed and wrong-tool evidence omitted; wrong-document proof denied');
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{for(const t of timers)clearTimeout(t);});
