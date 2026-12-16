const test=require('node:test'),assert=require('node:assert/strict');
const {webcrypto,createHash}=require('node:crypto');
global.crypto=webcrypto;
const identity=require('../extension/session_identity.js');
const id='11111111-1111-4111-8111-111111111111',url='https://chatgpt.com/c/'+id,route=createHash('sha256').update('openai-session-v1:'+id).digest('hex');
test('shared route identity supports project routes but never temporary or foreign documents',async()=>{
  assert.equal(await identity.routeOf(url),route);
  assert.equal(await identity.routeOf('https://chatgpt.com/g/project/c/'+id),route);
  for(const invalid of ['https://example.com/c/'+id,url+'?temporary-chat=true',url+'?pla-judge='+'a'.repeat(64),'https://chatgpt.com/','https://chatgpt.com/c/invalid'])assert.equal(await identity.routeOf(invalid),null);
});
test('live source and exact original document permit background SPA, reject stale, foreign, pending, or replaced document',async()=>{
  let tab={url,active:false},valid=true,change=null,checks=0;
  const sender={tab:{id:1},documentId:'doc',frameId:0,url:'https://chatgpt.com/',documentLifecycle:'active'};
  const tabs={get:async()=>({...tab}),sendMessage:async(id,m,options)=>{checks++;assert.equal(id,1);assert.equal(m.url,url);assert.equal(m.route,route);assert.equal(options.documentId,'doc');if(change)tab={...tab,...change};return {ok:valid};}};
  assert.equal(await identity.verifyDocument(tabs,sender,route),true);
  assert.equal(checks,1);
  for(const bad of [{...sender,frameId:1},{...sender,url:'https://example.com/'},{...sender,documentLifecycle:'cached'},{...sender,documentId:null}])assert.equal(await identity.verifyDocument(tabs,bad,route),false);
  tab.pendingUrl='https://chatgpt.com/';assert.equal(await identity.verifyDocument(tabs,sender,route),false);delete tab.pendingUrl;
  valid=false;assert.equal(await identity.verifyDocument(tabs,sender,route),false);valid=true;
  change={url:url+'?temporary-chat=true'};assert.equal(await identity.verifyDocument(tabs,sender,route),false);
  assert.equal(await identity.verifyDocument(tabs,sender,route),false);
});
