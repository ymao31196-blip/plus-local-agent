const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const listeners = {};
const sandbox = {chrome:{runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p,
  onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(fn){listeners.message=fn;}}},
  sidePanel:{setPanelBehavior:async()=>{}}},setTimeout,clearTimeout};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/background.js'),'utf8')+'\nthis.project=inlineSummary;',sandbox);
const plain = v => JSON.parse(JSON.stringify(v));
const instant = '2026-11-27T12:00:00Z';
const before = s => new Date(Date.parse(instant)-s*1000).toISOString();
const base = {state:'connected',scope:'local_global',observed_at:instant,tasks_available:true,activity_available:true,counts:{running:2,queued:1},activities:[]};
const row = (tool,outcome,age,duration=2) => ({tool,outcome,started_at:before(age+duration),finished_at:outcome==='unknown'?null:before(age),conversation_number:52,task_id:'secret-id',error:'secret error',request:'secret args'});
const expected = (name,age,outcome) => ({name,started_minute:Math.floor(Date.parse(before(age))/60000),age_seconds:age,outcome});

test('projection contains only global counts and latest safe tool timing and outcome',()=>{
  const result=plain(sandbox.project({...base,device_id:'secret-node',tasks:[{task_id:'secret'}],activities:[row('runtime.read_text','success',2),row('runtime.search_text','success',3),row('runtime.run_process','failed',100,8)]}));
  assert.deepEqual(result,{state:'connected',scope:'local_global',running:2,queued:1,latest_tool:expected('read_text',4,'success')});
  assert.equal(JSON.stringify(result).includes('secret'),false);
});
test('failed or unconfirmed tool status never changes actual background task counts',()=>{
  const result=plain(sandbox.project({...base,counts:{},activities:[row('runtime.run_process','unknown',20),row('runtime.read_text','success',61),row('runtime.read_text','failed',301)]}));
  assert.deepEqual(result.latest_tool,expected('run_process',22,'unknown'));
  assert.equal(result.running,0);assert.equal(result.queued,0);
  const failed=plain(sandbox.project({...base,counts:{},activities:[row('runtime.read_text','failed',2)]}));
  assert.deepEqual(failed,{state:'connected',scope:'local_global',running:0,queued:0,latest_tool:expected('read_text',4,'failed')});
});
test('latest means latest start, not completion; older history keeps its real time',()=>{
  const outOfOrder=plain(sandbox.project({...base,activities:[row('runtime.run_process','success',1,300),row('runtime.read_text','success',63)]}));
  assert.deepEqual(outOfOrder.latest_tool,expected('read_text',65,'success'));
  const old=plain(sandbox.project({...base,activities:[row('runtime.read_text','failed',7200)]}));assert.deepEqual(old.latest_tool,expected('read_text',7202,'failed'));
  const future=sandbox.project({...base,activities:[row('runtime.read_text','success',-20)]});assert.equal(future.latest_tool,null);
});
test('unavailable, malformed and wrong-scope snapshots are fail closed',()=>{
  const down=plain(sandbox.project({...base,state:'runtime_unavailable',activities:[row('runtime.read_text','success',1)]}));
  assert.deepEqual(down,{state:'runtime_unavailable',scope:'local_global',running:null,queued:null,latest_tool:null});
  assert.equal(sandbox.project({...base,scope:'chat_specific'}).state,'incompatible');
  const unavailable=sandbox.project({...base,tasks_available:false,activity_available:false});assert.equal(unavailable.running,null);assert.equal(unavailable.queued,null);assert.equal(unavailable.latest_tool,null);
  const bad=sandbox.project({...base,counts:{running:-1,queued:'3'},activities:[row('path/to/private','success',2),{tool:'x',outcome:'pending',started_at:before(1)}]});
  assert.equal(bad.running,null);assert.equal(bad.queued,null);assert.equal(bad.latest_tool,null);
});
test('only top-level ChatGPT content scripts can request bounded status',async()=>{
  const full={...base,device_id:'private',activities:[row('runtime.read_text','success',2)]};
  sandbox.testSnapshot=full;
  vm.runInContext('cached=testSnapshot; cachedAt=Date.now();',sandbox);
  const request=(op,sender)=>new Promise(resolve=>{const kept=listeners.message({op},sender,v=>resolve(v));if(!kept)resolve(null);});
  const sender={id:'test',tab:{id:1},frameId:0,url:'https://chatgpt.com/fixture'};
  const status=await request('status',sender);assert.equal(status.scope,'unmatched');assert.equal(status.running,null);assert.equal(status.latest_tool,null);assert.equal(status.device_id,undefined);
  assert.equal(await request('snapshot',sender),null);
  assert.equal(await request('status',{...sender,frameId:1}),null);
  assert.equal(await request('status',{...sender,url:'https://example.com/'}),null);
  assert.equal(await request('status',{...sender,id:'other'}),null);
  const panel=await request('snapshot',{id:'test',url:'chrome-extension://test/panel.html'});assert.equal(panel.device_id,'private');assert.equal(panel.activities[0].tool,'runtime.read_text');assert.equal(status.activities,undefined);
});

test('scoped native requests serialize by route and refuse legacy global responses',async()=>{
  const requests=[], handlers={};
  const port={onMessage:{addListener(fn){handlers.message=fn;}},onDisconnect:{addListener(fn){handlers.disconnect=fn;}},
    postMessage(req){requests.push(req);},disconnect(){}};
  const env={chrome:{runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p, connectNative:()=>port,
    onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(){}}},
    sidePanel:{setPanelBehavior:async()=>{}}},setTimeout,clearTimeout};
  vm.createContext(env);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/background.js'),'utf8')+'\nthis.query=snapshot;this.stop=()=>{if(port)disconnect(port);clearIdle();};',env);
  const a='a'.repeat(64),b='b'.repeat(64);
  try {
    const pa=env.query({route:a}),pb=env.query({route:b});
    assert.equal(requests.length,1);assert.equal(requests[0].conversation.route,a);
    handlers.message({protocol:1,...base,scope:'conversation',tasks:[],match:{number:1,proof:a,method:'exact'},activities:[{...row('tool_a','success',1),conversation_number:1}]});
    const ra=await pa;assert.equal(ra.activities[0].tool,'tool_a');
    await Promise.resolve();
    assert.equal(requests.length,2);assert.equal(requests[1].conversation.route,b);
    handlers.message({protocol:1,...base,scope:'conversation',tasks:[],match:{number:2,proof:b,method:'exact'},activities:[{...row('tool_b','success',1),conversation_number:2}]});
    assert.equal((await pb).activities[0].tool,'tool_b');
    const old=env.query({route:'c'.repeat(64)});
    handlers.message({protocol:1,...base,tasks:[]});
    assert.equal((await old).state,'incompatible');
  }finally{env.stop();}
});

test('mode lease is bound to one tab/document, runtime identity and one spent turn',async()=>{
  const env={chrome:{runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p,onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(){}}},sidePanel:{setPanelBehavior:async()=>{}}},setTimeout,clearTimeout};
  vm.createContext(env);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/background.js'),'utf8')+'\nconversationSnapshot=async()=>fixture;this.requestMode=modeRequest;',env);
  const route='a'.repeat(64),run='b'.repeat(64),turn='c'.repeat(64),next='d'.repeat(64);
  const owner={tab:{id:1},documentId:'doc1'},other={tab:{id:2},documentId:'doc2'};
  const baseMode={...base,scope:'conversation',counts:{},match:{number:1,proof:'f'.repeat(64),method:'exact'},runtime_started_at:instant,mode:{available:true,report:null,pending_tools:false}};
  env.fixture=baseMode;
  const request=(op,patch={},sender=owner)=>env.requestMode({op,route,run,turn,mode:'goal',...patch},sender);
  assert.equal((await request('mode_start')).ok,true);
  assert.equal((await request('mode_start',{run:'e'.repeat(64)},other)).reason,'occupied');
  assert.equal((await request('mode_poll',{},other)).reason,'lease_lost');
  assert.equal((await request('mode_advance',{next})).ok,false);
  env.fixture={...baseMode,mode:{...baseMode.mode,report:{mode:'goal',decision:'continue',steps:[]},pending_tools:true}};
  assert.equal((await request('mode_advance',{next})).ok,false);
  env.fixture.mode.pending_tools=false;
  assert.equal((await request('mode_advance',{next})).round,2);
  assert.equal((await request('mode_advance',{next})).reason,'lease_lost');
  env.fixture={...baseMode,runtime_started_at:before(1)};
  assert.equal((await request('mode_poll',{turn:next})).reason,'unavailable');
  assert.equal((await request('mode_poll',{turn:next})).reason,'lease_lost');
});

test('active pairing lease is document-bound, exact, one-time and conflict-safe',async()=>{
  const id='11111111-1111-4111-8111-111111111111',url='https://chatgpt.com/c/'+id,route=require('node:crypto').createHash('sha256').update('openai-session-v1:'+id).digest('hex'),turn='c'.repeat(64),proof='f'.repeat(64);
  let saved={},current=true;
  const queried=[];
  const env={crypto:require('node:crypto').webcrypto,TextEncoder,URL,chrome:{
    runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p,onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(){}}},
    tabs:{get:async()=>({url,active:false}),sendMessage:async(tab,m,options)=>{assert.equal(tab,1);assert.equal(m.url,url);assert.equal(options.documentId,'doc1');return {ok:current};}},
    storage:{local:{get:async()=>({conversationBindings:saved}),set:async data=>{saved=data.conversationBindings;}}},
    sidePanel:{setPanelBehavior:async()=>{}}},setTimeout,clearTimeout,queried};
  vm.createContext(env);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/session_identity.js'),'utf8'),env);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/background.js'),'utf8')+'\nconversationSnapshot=async()=>fixture;snapshot=async selector=>{queried.push(selector);return probe;};this.pair=pairingRequest;',env);
  env.fixture={state:'connected',scope:'unmatched',runtime_started_at:instant};
  env.probe={...env.fixture,challenge_supported:true};
  const sender={tab:{id:1},documentId:'doc1',frameId:0,url:'https://chatgpt.com/'},other={...sender,documentId:'doc2'};
  const request=(op,s=sender,r=route,t=turn)=>env.pair({op,route:r,turn:t},s);
  assert.equal((await request('pairing_start')).ok,true);
  assert.equal(queried[0].challenge,require('node:crypto').createHash('sha256').update(turn).digest('hex'));
  assert.equal((await request('pairing_poll',other)).ok,false);
  assert.equal((await request('pairing_poll')).pending,true);
  env.probe={...env.probe,scope:'conversation',match:{number:7,proof,method:'challenge'}};
  current=false;assert.equal((await request('pairing_poll')).ok,false);
  assert.equal(Object.keys(saved).length,0);
  current=true;saved={['b'.repeat(64)]:{number:7,proof}};
  assert.equal((await request('pairing_poll')).reason,'conflict');
  saved={};assert.equal((await request('pairing_poll')).pending,false);
  assert.equal(saved[route].method,'challenge');
  assert.equal((await request('pairing_poll')).ok,false);
});
test('matched projection reports only bounded exact pending tool evidence, never a report or identity',()=>{
  const row={...base,scope:'conversation',match:{number:7,proof:'f'.repeat(64),method:'widget'},mode:{available:true,pending_tools:true,report:null}};
  const value=plain(sandbox.project(row));assert.equal(value.pending_tools,true);assert.equal(value.match_method,'widget');assert.equal(value.match,undefined);assert.equal(value.mode,undefined);
  assert.equal(sandbox.project({...row,mode:{...row.mode,report:{decision:'continue'}}}).pending_tools,undefined);
  assert.equal(sandbox.project({...row,scope:'unmatched',binding_state:'conflict'}).binding_state,'conflict');
  assert.equal(sandbox.project({...row,scope:'unmatched'}).pending_tools,undefined);
});
test('scoped native results are retired if binding changed during read or another route claims its proof',async()=>{
  const a='a'.repeat(64),b='b'.repeat(64),proof='f'.repeat(64),bound={number:7,proof,method:'widget'};
  let stored={[a]:bound},onRead=()=>{};
  const env={chrome:{runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p,onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(){}}},storage:{local:{get:async()=>({conversationBindings:structuredClone(stored)})}},sidePanel:{setPanelBehavior:async()=>{}}},setTimeout,clearTimeout,onNative:()=>{onRead();return {...base,scope:'conversation',match:{number:7,proof,method:'confirmed'},activities:[row('secret_tool','success',1)],tasks:[],mode:{available:true,pending_tools:true,report:null}}}};
  vm.createContext(env);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/background.js'),'utf8')+'\nsnapshot=async()=>onNative();this.scoped=conversationSnapshot;',env);
  assert.equal((await env.scoped(a)).match.method,'widget');
  onRead=()=>{stored={};};let result=plain(await env.scoped(a));assert.equal(result.scope,'unmatched');assert.equal(result.binding_state,'changed');assert.deepEqual(result.activities,[]);assert.equal(result.mode,undefined);
  stored={[a]:bound};onRead=()=>{stored[b]=bound;};result=plain(await env.scoped(a));assert.equal(result.binding_state,'conflict');assert.deepEqual(result.activities,[]);
});
test('Loop evidence queries the exact route and digest, rejects unrelated reports and unknown activity',async()=>{
  const queries=[];
  const env={chrome:{runtime:{id:'test',getURL:p=>'chrome-extension://test/'+p,onInstalled:{addListener(){}},onStartup:{addListener(){}},onMessage:{addListener(){}}},sidePanel:{setPanelBehavior:async()=>{}}},setTimeout,clearTimeout,queries};
  vm.createContext(env);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../extension/background.js'),'utf8')+'\nconversationSnapshot=async(route,digest)=>{queries.push([route,digest]);return fixture};this.probe=loopEvidence;',env);
  const route='a'.repeat(64),digest='c'.repeat(64),proof='f'.repeat(64);
  const valid={...base,scope:'conversation',counts:{},match:{number:1,proof,method:'exact'},runtime_started_at:instant,mode:{available:true,report:null,pending_tools:false}};
  env.fixture=valid;assert.deepEqual(plain(await env.probe(route,digest)),{proof,runtime:instant,report:false,idle:true});
  assert.deepEqual(plain(queries),[[route,digest]]);
  env.fixture={...valid,mode:{...valid.mode,report:{mode:'loop',decision:'continue',steps:[]}}};
  assert.deepEqual(plain(await env.probe(route,digest)),{proof,runtime:instant,report:true,idle:true});
  env.fixture.mode.pending_tools=true;assert.equal((await env.probe(route,digest)).idle,false);
  env.fixture={...valid,tasks_available:false};assert.equal((await env.probe(route,digest)).idle,false);
  env.fixture={...valid,scope:'unmatched'};assert.equal(await env.probe(route,digest),null);
  env.fixture={...valid,mode:{...valid.mode,report:{mode:'goal',decision:'continue',steps:[]}}};assert.equal(await env.probe(route,digest),null);
  env.fixture={...valid,mode:{...valid.mode,report:{mode:'loop',decision:'blocked',steps:[]}}};assert.equal(await env.probe(route,digest),null);
});
