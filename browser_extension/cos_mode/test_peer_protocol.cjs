const assert=require('node:assert/strict');
const {test}=require('node:test');
const P=require('./peer_protocol.js');
const {createPlaCosModePort}=require('./mode_port.js');
const id='11111111-1111-4111-8111-111111111111';
const req={protocol:P.VERSION,op:'mode',conversationId:id,mode:'goal'};
test('wire schema accepts only mode, goal and snapshot on a known chat',()=>{
  assert.deepEqual(P.request(req),req);
  for(const bad of [{...req,token:'secret'},{...req,mode:'plan'},{...req,op:'native_send'},{...req,conversationId:'x'},{...req,op:'objective',objective:'x'.repeat(16001)}])assert.equal(P.request(bad),null);
  assert.equal(P.mainId('https://chatgpt.com/c/'+id),id);
  assert.equal(P.mainId('https://chatgpt.com/g/g-p-test/c/'+id),id);
  for(const url of ['https://chatgpt.com/c/'+id+'?temporary-chat=true','https://chatgpt.com/c/'+id+'#helper','https://example.com/c/'+id,'https://chatgpt.com/','https://chatgpt.com/share/'+id])assert.equal(P.mainId(url),null);
});
test('projection hides raw errors and unavailable objectives',()=>{
  const s={conversationId:id,mode:'goal',objective:'goal',eligible:true,available:true,connected:true,scopeState:'chat',phase:'sending',reason:'secret path'};
  assert.equal(P.projection(s,id).reason,'engine_attention');
  assert.equal(P.projection({...s,available:false},id).objective,'');
  assert.equal(P.projection(s,'22222222'),null);
});
test('peer action requires private capability, not a fabricated gesture',async()=>{
  const authority=Object.freeze({});let calls=0, mode='chat';
  const port=createPlaCosModePort({peerAuthority:authority,composerChat:()=>({state:'chat',id}),configuration:()=>({enabled:mode!=='chat',own:true,mode}),connected:()=>true,eligible:()=>true,usable:()=>true,phase:()=>'',reason:()=>'',setMode:async next=>{calls++;mode=next;},saveObjective:async()=>{throw Error('unexpected');}});
  assert.equal((await port.requestFromPeer({},req)).ok,false);
  assert.equal((await port.requestFromPeer(authority,{...req,conversationId:'22222222'})).ok,false);
  assert.equal(calls,0);
  assert.equal((await port.requestFromPeer(authority,req)).ok,true);
  assert.equal(calls,1);
});
