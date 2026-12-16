// Exact packaged adapter/content/worker code with controlled async boundaries.
// No real browser/account/Native Host, no installed resource or network.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const {webcrypto}=require('node:crypto');
const root=path.join(process.argv[2],'extension'),read=n=>fs.readFileSync(path.join(root,n),'utf8');
const between=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,[a,b]);return s.slice(i,j);};
function deferred(){let resolve;const promise=new Promise(r=>resolve=r);return {promise,resolve};}
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const location={href:'https://chatgpt.com/c/'+A};
const user={},assistant={},turn={user,assistant,userId:'source-user',assistantId:'source-assistant'};
let currentUser=user,currentTurn=turn,reply=deferred(),nonce,posts=[];
const listeners={},source={length:0,postMessage(m){posts.push(m);if(m.nonce)nonce=m.nonce;}},frame={isConnected:true,contentWindow:source};
const PlaDom={messageId:u=>u===user?'source-user':'other-user',roleNode:()=>currentUser,frameTurn:()=>currentTurn,nativeTurn:()=>currentTurn};
const chrome={storage:{local:{get:async()=>({showEntry:true})},onChanged:{addListener(){}}},
 runtime:{id:'fixture',getURL:f=>'chrome-extension://fixture/'+f,onMessage:{addListener(){}},sendMessage:()=>reply.promise}};
const doc={querySelectorAll:()=>[frame],documentElement:{}},win={addEventListener:(k,f)=>listeners[k]=f};
class Observer{observe(){}disconnect(){}}
const ctx=vm.createContext({console,URL,TextEncoder,crypto:webcrypto,location,document:doc,window:win,
 MutationObserver:Observer,chrome,PlaDom});
for(const name of ['session_identity.js','pla-finish-evidence.js','pairing_adapter.js'])
 vm.runInContext(read(name),ctx,{filename:name});
const event=(type,extra={})=>listeners.message({data:{type,protocol:1,...extra},origin:'https://web-sandbox.oaiusercontent.com',source});
const notice={status:'blocked',checks:{passed:1,failed:1,unverified:0},remaining:1};
const blocked={ok:true,call_receipt:{call_id:'d'.repeat(32),tool:'capability_invoke',finish:notice}};
const content=read('content.js'),background=read('background.js');
const confirm=between(content,'  function plaFinishConfirmation(', '  async function requestGoalDraft(');
const awaitBranch=between(content,"      if (!onDocument() || !plaFinishConfirmation(draft)) return;","      return;")+ '      return;';
const handler=between(background,'  async goal_ack(', '  /**\n   * This chat');
const callSource=between(background,'async function call(path,', '\n/**\n * Gets this browser');
const current={conversationId:A,token:'finish-token',turnId:'turn-a',finishReview:'awaiting'};
const contentCtx=vm.createContext({alive:true,goalDraft:current,goalConfig:{},conversationId:A,goalBusy:false,
 goalUsable:()=>true,goalSourceGenerating:()=>false,pendingTools:0,nativeBusy:false,job:{},
 CLF_DOM:{conversationId:()=>A,generating:()=>false,composerText:()=>''},PlaDom,
 __plaTurnFinishPending:ctx.__plaTurnFinishPending,plaFinishEvidenceFor:()=>ctx.__plaTurnFinishEvidence(user)});
vm.runInContext(confirm,contentCtx);
(async()=>{
 await Promise.resolve();
 await event('pla-browser-receipt-ready');
 assert.match(nonce,/^[0-9a-f]{64}$/);
 assert.equal(ctx.__plaTurnFinishPending(user),true);
 assert.equal(contentCtx.plaFinishConfirmation(current),null);
 const pending=event('pla-browser-receipt-proof',{nonce,receipt:'e'.repeat(64)});
 assert.equal(ctx.__plaTurnFinishPending(user),true);
 currentUser={};assert.equal(ctx.__plaTurnFinishPending(currentUser),false);currentUser=user;
 // Worker must ask the original document AFTER asynchronous discovery, not
 // trust a pre-discovery snapshot carried in the incoming acknowledgement.
 let discovery=deferred(),owns=true,requests=[],checks=[],httpStatus=200,provisioned=0;
 const worker=vm.createContext({load:async()=>{},discover:()=>discovery.promise,token:'fixture-token',
  REQUEST_TIMEOUT_MS:1000,TIMED_OUT:'timeout',disconnected:false,provision:async()=>{worker.token='new-token';provisioned++;return {ok:true};},
  persist:async()=>{},connectWakeSocket(){},forgetPort(){},versionHeaders:()=>({'x-fixture':'1'}),
  ownsDocument:()=>owns,cleanConversationId:x=>x===A?x:null,PlaJudgeProtocol:ctx.PlaJudgeProtocol,
  tabReply:async(tab,msg,options)=>{checks.push({tab,msg,options});return contentCtx.plaFinishConfirmation(current)||{ok:false};},
  fetchBounded:async(url,init)=>{requests.push({url,init});return {ok:httpStatus===200,status:httpStatus,json:async()=>({acknowledged:true})};}});
 vm.runInContext(callSource+'\n globalThis.ack=({'+handler+'}).goal_ack;',worker);
 const owner={tab:7,documentId:'doc-a'},ack={conversationId:A,token:current.token,turnId:current.turnId,finishReviewConfirm:true,finishEvidence:null};
 const whilePending=worker.ack(ack,{},owner);
 discovery.resolve({port:55001});
 const rejected=await whilePending;assert.equal(rejected.error,'finish_source_not_current');assert.equal(requests.length,0);
 discovery=deferred();
 const late=worker.ack(ack,{},owner);
 await Promise.resolve();await Promise.resolve();
 reply.resolve(blocked);await pending;
 assert.equal(ctx.__plaTurnFinishPending(user),false);
 assert.equal(ctx.__plaTurnFinishEvidence(user).notices[0].notice.status,'blocked');
 discovery.resolve({port:55001});
 assert.equal((await late).ok,true);
 const sent=requests[0];assert.equal(sent.url,'http://127.0.0.1:55001/goal/ack');
 assert.equal(sent.init.headers['content-type'],'application/json');
 const body=JSON.parse(sent.init.body);assert.equal(body.finishEvidence.notices[0].notice.status,'blocked');assert.equal(body.clientId,'7');
 assert.equal(checks.at(-1).options.documentId,'doc-a');
 // A changed source during the original-document callback must never send.
 worker.tabReply=async()=>{owns=false;return {ok:true,finishEvidence:null};};
 assert.equal((await worker.ack(ack,{},owner)).error,'stale_document');assert.equal(requests.length,1);owns=true;
 // An auth retry must recheck instead of replaying stale proof.
 let retries=0;httpStatus=401;worker.tabReply=async()=>++retries===1?{ok:true,finishEvidence:null}:{ok:false};
 assert.equal((await worker.ack(ack,{},owner)).error,'finish_source_not_current');
 assert.equal(provisioned,1);assert.equal(retries,2);assert.equal(requests.length,2);
 // A normal confirmed continuation remains unchanged, not a Finish request.
 httpStatus=200;
 assert.equal((await worker.ack({conversationId:A,token:'send',confirmedSent:true},{},owner)).ok,true);
 assert.equal(JSON.parse(requests.at(-1).init.body).confirmedSent,true);
 // Exact late source-side finally cannot clear a newly navigated page.
 let oldDocument=true,idles=0;const ackReply=deferred();
 Object.assign(contentCtx,{draft:current,target:A,onDocument:()=>oldDocument,ask:()=>ackReply.promise,
  setGoalPhase:()=>{throw Error('stale completion');},goalIdled:()=>{idles++;}});
 const finishing=vm.runInContext('(async()=>{'+awaitBranch+'})()',contentCtx);
 assert.equal(contentCtx.goalBusy,true);
 oldDocument=false;contentCtx.goalDraft={token:'new-token',conversationId:B};ackReply.resolve({ok:true,data:{acknowledged:true}});
 await finishing;assert.equal(contentCtx.goalBusy,true);assert.equal(idles,0);assert.equal(contentCtx.goalDraft.token,'new-token');
 // Optional actual isolated Electron transport: exercise the SAME worker
 // function and adapter evidence against the awaiting real Engine draft.
 if(process.argv[3]==='--engine'){
  const fixture=JSON.parse(fs.readFileSync(0,'utf8'));
  assert.ok(Number.isInteger(fixture.port)&&fixture.port>=49152&&fixture.port<=65535);
  assert.equal(fixture.conversationId,A);
  current.token=fixture.draftToken;current.turnId=fixture.turnId;contentCtx.goalDraft=current;
  worker.discover=async()=>({port:fixture.port});worker.token=fixture.bridgeToken;
  worker.tabReply=async(tab,msg,options)=>{
   assert.equal(options.documentId,'doc-a');assert.equal(msg.token,fixture.draftToken);
   return contentCtx.plaFinishConfirmation(current)||{ok:false};
  };
  worker.versionHeaders=()=>({'X-Extension-Protocol':'16','X-Extension-Version':'2.1.56','X-Extension-Host':'browser',
    'X-Extension-Browser':fixture.browser,'X-Pla-Round-Protocol':'1','Origin':fixture.origin});
  worker.fetchBounded=async(url,init)=>{
   assert.equal(url,'http://127.0.0.1:'+fixture.port+'/goal/ack');
   return fetch(url,{...init,signal:AbortSignal.timeout(12000)});
  };
  const result=await worker.ack({...ack,token:current.token,turnId:current.turnId},{},owner);
  assert.equal(result.status,409,JSON.stringify(result));assert.equal(result.ok,false);
  console.log('PASS exact worker -> real isolated Electron with late blocked Finish receipt');
 }
 location.href='https://chatgpt.com/c/'+B;
 assert.equal(ctx.__plaTurnFinishEvidence(user),null);
 assert.equal(ctx.__plaTurnFinishPending(user),false);
 console.log('PASS pending exact-turn widget gate, late native evidence after discovery, document recheck, auth retry, ordinary send acknowledgement, stale-page busy isolation');
})().catch(e=>{console.error(e);process.exitCode=1;});
