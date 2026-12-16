// Only this extension's service worker talks to the local native host.
if(typeof importScripts==="function")importScripts("session_identity.js","judge_protocol.js","rendering_leases.js","workflow_hub.js");
const workflowJournal=chrome.storage?.session?{
  load:async()=> (await chrome.storage.session.get("plaWorkflowJournal")).plaWorkflowJournal||[],
  loadObligations:async()=> (await chrome.storage.session.get("plaFinishObligations")).plaFinishObligations||[],
  save:(rows,obligations)=>chrome.storage.session.set({plaWorkflowJournal:rows,plaFinishObligations:obligations})
}:null;
const renderJournal=chrome.storage?.session?{
  load:async()=> (await chrome.storage.session.get("plaRenderingCustody")).plaRenderingCustody||[],
  save:rows=>chrome.storage.session.set({plaRenderingCustody:rows})
}:null;
const SWEEP_ALARM="pla-workflow-sweep";
let alarmWrite=Promise.resolve();
function refreshSweep(){
  if(!chrome.alarms||!renderingLeases)return;
  alarmWrite=alarmWrite.catch(()=>{}).then(async()=>{
    if(renderingLeases.hasWork()){
      if(!await chrome.alarms.get(SWEEP_ALARM))await chrome.alarms.create(SWEEP_ALARM,{periodInMinutes:0.5});
    }else await chrome.alarms.clear(SWEEP_ALARM);
  }).catch(()=>{});
}
const renderingLeases=typeof PlaRenderingLeases==="function"&&chrome.debugger&&renderJournal?new PlaRenderingLeases(chrome,renderJournal,{
  onActivity:refreshSweep,onCancel:(tab,key)=>workflowHub?.renderingCancelled(tab,key).catch(()=>{})
}):null;
// Persist only a learned numerical prompt limit and its expiry, never context,
// ticket, account or model identity. No extra native/Runtime capability.
const helperBudget=typeof PlaJudgeProtocol!=="undefined"&&chrome.storage?.local?{
  read:async()=>PlaJudgeProtocol.budgetLimit((await chrome.storage.local.get("plaHelperBudget")).plaHelperBudget),
  learn:async length=>{const record=(await chrome.storage.local.get("plaHelperBudget")).plaHelperBudget,next=PlaJudgeProtocol.budgetAfterTimeout(record,length);if(next)await chrome.storage.local.set({plaHelperBudget:next});return !!next;}
}:null;
const workflowHub=typeof PlaWorkflowHub==="function"?new PlaWorkflowHub(chrome.tabs,()=>Date.now(),chrome.runtime.getURL("helper_boot.html"),workflowJournal,renderingLeases,loopEvidence,helperBudget):null;
chrome.tabs?.onRemoved?.addListener(tab=>workflowHub?.closed(tab).catch(()=>{}));
chrome.tabs?.onUpdated?.addListener((tab,change)=>{
  if(workflowHub?.tracks(tab)&&(change.status==="loading"||change.status==="complete"||typeof change.url==="string"||change.discarded===true))workflowHub.navigation(tab,change).catch(()=>{});
});
chrome.debugger?.onDetach?.addListener((source,reason)=>{if(Number.isInteger(source.tabId))renderingLeases?.detached(source.tabId,reason);});
chrome.alarms?.onAlarm?.addListener(alarm=>{if(alarm.name===SWEEP_ALARM)workflowHub?.maintain().catch(()=>{});});
if(workflowHub&&renderingLeases)void workflowHub.maintain().catch(()=>{});
const HOST = "io.pla.browser_companion";
const PROTOCOL = 1;
let port = null, inFlight = null, cached = null, cachedAt = 0;
let timeout = null, idleTimer = null;
const scopedCache = new Map();
const hex = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const validMatch = match => Number.isSafeInteger(match?.number) && match.number > 0 && hex(match.proof) && ["exact","confirmed","widget","challenge"].includes(match.method);
const CACHE_MS = 1500, IDLE_MS = 15000;

function clearIdle() {
  if (idleTimer) clearTimeout(idleTimer);
  idleTimer = null;
}
function releaseWhenIdle() {
  clearIdle();
  idleTimer = setTimeout(() => {
    if (inFlight || !port) return;
    const old = port;
    port = null;
    cached = null;
    cachedAt = 0;
    scopedCache.clear();
    try { old.disconnect(); } catch {}
  }, IDLE_MS);
}

function resolvePending(value) {
  if (timeout) clearTimeout(timeout);
  timeout = null;
  const pending = inFlight;
  inFlight = null;
  if (!pending?.key) {cached = value;cachedAt = Date.now();}
  else if (value.state === "connected" && pending.cacheable) {
    scopedCache.set(pending.key,{value,at:Date.now()});
    if(scopedCache.size>32)scopedCache.delete(scopedCache.keys().next().value);
  }
  pending?.resolve(value);
  if (port) releaseWhenIdle();
}
function disconnect(expected) {
  if (port !== expected) return;
  clearIdle();
  port = null;
  scopedCache.clear();cached=null;cachedAt=0;
  try { expected.disconnect(); } catch {}
  resolvePending({protocol: PROTOCOL, state: "bridge_unavailable"});
}
function snapshot(selector = null) {
  const key=selector ? JSON.stringify(selector) : "";
  const entry=key?scopedCache.get(key):{value:cached,at:cachedAt};
  if (entry?.value && Date.now() - entry.at < CACHE_MS && !selector?.code && !selector?.receipt && !selector?.turn && !selector?.challenge) {
    if (port) releaseWhenIdle();
    return Promise.resolve(entry.value);
  }
  if (inFlight) return inFlight.key===key ? inFlight.promise : inFlight.promise.then(()=>snapshot(selector));
  clearIdle();
  let resolve;
  const promise = new Promise(r => { resolve = r; });
  inFlight = {promise, resolve, key, cacheable:!selector?.code&&!selector?.receipt&&!selector?.turn&&!selector?.challenge};
  try {
    if (!port) {
      const current = chrome.runtime.connectNative(HOST);
      port = current;
      current.onDisconnect.addListener(() => {
        void chrome.runtime.lastError;
        disconnect(current);
      });
      current.onMessage.addListener(message => {
        if (port !== current || !inFlight) return;
        const scoped=!!inFlight.key;
        if (message?.protocol !== PROTOCOL ||
            !["connected", "runtime_unavailable"].includes(message.state) ||
            (message.state === "connected" && (scoped ? !["conversation","unmatched"].includes(message.scope) : message.scope !== "local_global")) ||
            (message.state === "connected" && (!Array.isArray(message.activities) ||
              !Array.isArray(message.tasks) || !message.counts || typeof message.counts !== "object")) ||
            (message.state === "connected" && message.scope === "conversation" && (!validMatch(message.match) ||
              [...message.activities,...message.tasks].some(row=>row?.conversation_number!==message.match.number))) ||
            (message.state === "connected" && message.scope === "unmatched" && (message.activities.length || message.tasks.length))) {
          port = null;
          scopedCache.clear();cached=null;cachedAt=0;
          current.disconnect();
          resolvePending({protocol: PROTOCOL, state: "incompatible"});
        } else resolvePending(message);
      });
    }
    const current = port;
    timeout = setTimeout(() => disconnect(current), 4000);
    current.postMessage({protocol: PROTOCOL, op: "snapshot", ...(selector?{conversation:selector}:{})});
  } catch {
    if (port) disconnect(port);
    else resolvePending({protocol: PROTOCOL, state: "bridge_unavailable"});
  }
  return promise;
}

// Explicit, bounded projection for the in-page monitor. Never return a task ID,
// conversation number, arguments, raw error, device metadata or the full ledger.
function inlineSummary(data) {
  const states = ["connected", "runtime_unavailable", "bridge_unavailable", "incompatible"];
  let state = states.includes(data?.state) ? data.state : "bridge_unavailable";
  if (state === "connected" && !["local_global","conversation","unmatched"].includes(data.scope)) state = "incompatible";
  const scope=state==="connected"?data.scope:"local_global";
  const summary = {state, scope, running:null, queued:null, latest_tool:null};
  if (state !== "connected") return summary;
  if (scope === "unmatched"){
    if(["conflict","changed"].includes(data.binding_state))summary.binding_state=data.binding_state;
    return summary;
  }
  if(scope==="conversation"&&validMatch(data.match))summary.match_method=data.match.method;
  // Existing Native Host mode projection can observe outstanding MCP calls
  // in the exact matched session, even when no asynchronous task exists.
  if(scope==="conversation"&&data.mode?.available===true&&data.mode.report===null&&typeof data.mode.pending_tools==="boolean")summary.pending_tools=data.mode.pending_tools;
  if (data.tasks_available === true && data.counts && typeof data.counts === "object") {
    for (const key of ["running", "queued"]) {
      const count = Object.hasOwn(data.counts,key) ? data.counts[key] : 0;
      if (Number.isSafeInteger(count) && count >= 0) summary[key] = count;
    }
  }
  // Project only the latest invocation's safe name, start time (minute
  // precision plus relative age) and observed outcome. No error details.
  if(data.activity_available===true && Array.isArray(data.activities)){
    const observed=typeof data.observed_at==="string"?Date.parse(data.observed_at):NaN;
    const now=Number.isFinite(observed)?observed:Date.now();
    let newest=-Infinity;
    for(const row of data.activities.slice(0,30)){
      if(!row || !["success","failed","unknown"].includes(row.outcome) || typeof row.tool!=="string" || !/^[A-Za-z][A-Za-z0-9_.-]{0,95}$/.test(row.tool))continue;
      const started=typeof row.started_at==="string"?Date.parse(row.started_at):NaN;
      if(!Number.isFinite(started)||started<0||started>now+5000||started<=newest)continue;
      const name=row.tool.replace(/^runtime\./,"").slice(0,48);
      if(!/^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(name))continue;
      newest=started;
      summary.latest_tool={name,started_minute:Math.floor(started/60000),age_seconds:Math.max(0,Math.floor((now-started)/1000)),outcome:row.outcome};
    }
  }
  return summary;
}

async function bindings() {
  const data=await chrome.storage.local.get({conversationBindings:{}});
  return data.conversationBindings && typeof data.conversationBindings==="object" ? data.conversationBindings : {};
}
async function conversationSnapshot(route,turn=null) {
  const unmatched=(data,binding_state)=>({...data,scope:"unmatched",match:undefined,mode:undefined,activity_available:false,tasks_available:false,activities:[],tasks:[],counts:{},conversations:{},...(binding_state?{binding_state}:{})});
  if (!hex(route)) {
    const global=await snapshot();
    return global.state==="connected" ? unmatched(global) : global;
  }
  const map=await bindings(), binding=map[route];
  const selector={route};
  if(hex(turn))selector.turn=turn;
  if(Number.isSafeInteger(binding?.number)&&binding.number>0&&hex(binding.proof))selector.binding={number:binding.number,proof:binding.proof};
  const data=await snapshot(selector);
  const fresh=await bindings();
  // A concurrent unlink/rebind must not publish the old bound activity.
  if(data.scope==="conversation"&&JSON.stringify(fresh[route])!==JSON.stringify(binding))return unmatched(data,"changed");
  // The same verified identity cannot be assigned to two distinct web routes.
  // Fail closed even if the automatic exact match conflicts with an old manual binding.
  if(data.scope==="conversation" && Object.entries(fresh).some(([key,value])=>key!==route&&value?.proof===data.match?.proof))
    return unmatched(data,"conflict");
  return data.scope==="conversation" && ["widget","challenge"].includes(binding?.method) && data.match.proof===binding.proof
    ? {...data,match:{...data.match,method:binding.method}} : data;
}

// One explicit run per route, per browser profile. This is deliberately not
// persisted: a worker loss, refresh, navigation or expiry can only pause a run.
const modeLeases=new Map();
const MODE_ROUNDS=8, MODE_DURATION=30*60*1000, MODE_LEASE=30000;
const modeIds=["plan","goal","loop"];
const modeOwner=sender=>`${sender.tab.id}:${sender.documentId||"top"}`;
function modeData(data,lease){
  if(data?.state!=="connected"||data.scope!=="conversation"||!validMatch(data.match)||data.mode?.available!==true||typeof data.mode.pending_tools!=="boolean"||typeof data.runtime_started_at!=="string")return null;
  if(lease.proof&&(lease.proof!==data.match.proof||lease.runtime!==data.runtime_started_at))return null;
  const report=data.mode.report;
  let clean=null;
  if(report!==null){
    if(report?.mode!==lease.mode||!["progress","continue","complete","blocked"].includes(report.decision)||!Array.isArray(report.steps)||report.steps.length>12)return null;
    if(report.steps.some(s=>!s||typeof s.title!=="string"||s.title.length<1||s.title.length>100||!["pending","in_progress","completed"].includes(s.status)))return null;
    if((lease.mode==="plan"&&((!report.steps.length&&report.decision!=="blocked")||report.decision==="continue"))||(lease.mode==="loop"&&report.decision==="complete")||report.steps.filter(s=>s.status==="in_progress").length>1||(report.decision==="complete"&&report.steps.some(s=>s.status!=="completed")))return null;
    clean={decision:report.decision,steps:report.steps.map(s=>({title:s.title,status:s.status}))};
  }
  const summary=inlineSummary(data);
  return {report:clean,idle:data.mode.pending_tools===false&&summary.running===0&&summary.queued===0};
}
async function loopEvidence(route,digest){
  if(!hex(route)||!hex(digest))return null;
  const data=await conversationSnapshot(route,digest),value=modeData(data,{mode:"loop"});
  if(!value||value.report!==null&&(value.report.decision!=="continue"||value.report.steps.length!==0))return null;
  return {proof:data.match.proof,runtime:data.runtime_started_at,report:value.report!==null,idle:value.idle};
}
async function modeRequest(msg,sender){
  if(!hex(msg.route)||!hex(msg.run))return {ok:false,reason:"invalid"};
  const route=msg.route,owner=modeOwner(sender),now=Date.now();
  for(const [key,value] of modeLeases)if(now-value.touched>MODE_LEASE||now-value.started>MODE_DURATION)modeLeases.delete(key);
  let lease=modeLeases.get(route);
  if(msg.op==="mode_stop"){
    if(lease?.owner===owner&&lease.run===msg.run)modeLeases.delete(route);
    return {ok:true};
  }
  if(msg.op==="mode_start"){
    if(lease||modeLeases.size>=16||(pairingLeases.get(route)?.expires||0)>now)return {ok:false,reason:"occupied"};
    if(!modeIds.includes(msg.mode)||!hex(msg.turn))return {ok:false,reason:"invalid"};
    lease={owner,run:msg.run,mode:msg.mode,turn:msg.turn,started:now,touched:now,round:1,checking:true};
    modeLeases.set(route,lease);
    try{
      const data=await conversationSnapshot(route,lease.turn),projected=modeData(data,lease);
      if(modeLeases.get(route)!==lease||Date.now()-lease.started>=MODE_DURATION||!projected||!projected.idle||projected.report!==null){
        if(modeLeases.get(route)===lease)modeLeases.delete(route);
        return {ok:false,reason:"not_ready"};
      }
      lease.proof=data.match.proof;lease.runtime=data.runtime_started_at;lease.touched=Date.now();
      return {ok:true,round:1};
    }finally{lease.checking=false;}
  }
  if(!lease||lease.owner!==owner||lease.run!==msg.run||lease.checking||lease.turn!==msg.turn)return {ok:false,reason:"lease_lost"};
  lease.checking=true;
  try{
    const data=await conversationSnapshot(route,lease.turn),projected=modeData(data,lease);
    if(modeLeases.get(route)!==lease||Date.now()-lease.started>=MODE_DURATION||!projected){
      if(modeLeases.get(route)===lease)modeLeases.delete(route);
      return {ok:false,reason:"unavailable"};
    }
    lease.touched=Date.now();
    if(msg.op==="mode_poll")return {ok:true,round:lease.round,...projected};
    if(msg.op==="mode_advance"){
      if(lease.mode==="plan"||lease.round>=MODE_ROUNDS||!hex(msg.next)||msg.next===lease.turn||!projected.idle||projected.report?.decision!=="continue")return {ok:false,reason:"not_ready"};
      // Spend the old turn before replying. A lost response cannot resend it.
      lease.turn=msg.next;lease.round++;
      return {ok:true,round:lease.round};
    }
    return {ok:false,reason:"invalid"};
  }finally{lease.checking=false;}
}
let bindingWrite=Promise.resolve();
// Separate, non-persistent pairing leases. A report only establishes identity;
// it never starts a workflow. The nonce is generated in the isolated content
// script after an explicit click and only its digest reaches the Native Host.
const pairingLeases=new Map(), PAIR_TTL=180000;
async function pairingRequest(msg,sender){
  if(!hex(msg.route)||!hex(msg.turn)||typeof sender.documentId!=="string")return {ok:false,reason:"invalid"};
  const route=msg.route,owner=modeOwner(sender),now=Date.now();
  for(const [key,value] of pairingLeases)if(now>=value.expires)pairingLeases.delete(key);
  let lease=pairingLeases.get(route);
  const alive=()=>pairingLeases.get(route)===lease&&Date.now()<lease.expires;
  const current=async()=>{
    if(!alive())return false;
    return await PlaSessionIdentity.verifyDocument(chrome.tabs,sender,route,"active_pairing_check",{turn:msg.turn})&&alive();
  };
  if(msg.op==="pairing_cancel"){
    if(lease?.owner===owner&&lease.turn===msg.turn)pairingLeases.delete(route);
    return {ok:true};
  }
  if(msg.op==="pairing_start"){
    if(lease||pairingLeases.size>=16||modeLeases.has(route))return {ok:false,reason:"occupied"};
    lease={owner,turn:msg.turn,expires:now+PAIR_TTL,checking:true};
    pairingLeases.set(route,lease);
    try{
      // Fresh nonces must not already have a report; never rebind an existing
      // route silently. Do not treat the nearest activity as identity.
      if(!await current())return {ok:false,reason:"navigation"};
      const old=await conversationSnapshot(route);
      if(old.state!=="connected"||old.scope!=="unmatched")return {ok:false,reason:"not_ready"};
      const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(msg.turn));
      lease.digest=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");
      const probe=await snapshot({route,challenge:lease.digest});
      if(!await current()||probe.state!=="connected"||probe.challenge_supported!==true||probe.scope!=="unmatched"||typeof probe.runtime_started_at!=="string"||probe.runtime_started_at!==old.runtime_started_at)return {ok:false,reason:"unavailable"};
      lease.runtime=probe.runtime_started_at;
      return {ok:true};
    }finally{
      lease.checking=false;
      if(!lease.runtime&&pairingLeases.get(route)===lease)pairingLeases.delete(route);
    }
  }
  if(msg.op!=="pairing_poll"||!lease||lease.owner!==owner||lease.turn!==msg.turn||lease.checking||!lease.runtime)return {ok:false,reason:"lease_lost"};
  lease.checking=true;
  try{
    if(!await current())return {ok:false,reason:"navigation"};
    const result=await snapshot({route,challenge:lease.digest});
    if(!alive()||result.state!=="connected"||result.challenge_supported!==true||result.runtime_started_at!==lease.runtime)return {ok:false,reason:"unavailable"};
    if(result.scope==="unmatched")return {ok:true,pending:true};
    if(result.scope!=="conversation"||!validMatch(result.match)||result.match.method!=="challenge")return {ok:false,reason:"unverified"};
    const match=result.match;
    const operation=bindingWrite.then(async()=>{
      const map=await bindings();
      if((map[route]&&map[route].proof!==match.proof)||Object.entries(map).some(([key,value])=>key!==route&&value?.proof===match.proof))return {ok:false,reason:"conflict"};
      if(!await current())return {ok:false,reason:"navigation"};
      // Spend the lease before storage; no second poll may replay this proof.
      pairingLeases.delete(route);
      map[route]={number:match.number,proof:match.proof,method:"challenge"};
      await chrome.storage.local.set({conversationBindings:map});scopedCache.clear();
      return {ok:true,pending:false};
    });
    bindingWrite=operation.catch(()=>{});
    return await operation;
  }finally{lease.checking=false;}
}
function changeBinding(route,code,remove=false,widget=null){
  const operation=bindingWrite.then(async()=>{
    if(!hex(route))return {ok:false,reason:"no_chat"};
    const map=await bindings();
    if(remove){delete map[route];await chrome.storage.local.set({conversationBindings:map});scopedCache.clear();return {ok:true};}
    if(widget){
      if(!hex(widget.receipt)||!hex(widget.nonce))return {ok:false,reason:"invalid_receipt"};
      if(!await widget.current()) return {ok:false,reason:"navigation"};
    }else if(typeof code!=="string"||!/^[0-9a-f]{10}$/.test(code))return {ok:false,reason:"invalid_code"};
    const result=await snapshot(widget?{route,receipt:widget.receipt}:{route,code});
    if(result.state!=="connected")return {ok:false,reason:"unavailable"};
    if(result.scope!=="conversation"||!validMatch(result.match))return {ok:false,reason:"unverified"};
    const match=result.match;
    if(widget && (match.method!=="widget" || (map[route] && map[route].proof!==match.proof)))return {ok:false,reason:"conflict"};
    if(Object.entries(map).some(([key,value])=>key!==route&&value?.proof===match.proof))return {ok:false,reason:"conflict"};
    if(widget&&!await widget.current())return {ok:false,reason:"navigation"};
    map[route]={number:match.number,proof:match.proof,...(widget?{method:"widget"}:{})};
    await chrome.storage.local.set({conversationBindings:map});scopedCache.clear();
    const call=result.call_receipt;
    const finish=call?.tool==="capability_invoke"?PlaJudgeProtocol.finishNotice(call.finish):null;
    // Only an accepted widget receipt may carry this bounded evidence.
    // Never include it in the ordinary conversation/status projection.
    return {ok:true,...(widget&&typeof call?.call_id==="string"&&/^[0-9a-f]{32}$/.test(call.call_id)&&
      ["capability_invoke","diagnose_client"].includes(call.tool)?{call_receipt:{call_id:call.call_id,tool:call.tool,...(finish?{finish}:{})}}:{})};
  });
  bindingWrite=operation.catch(()=>{});
  return operation;
}

async function init() {
  try { await chrome.sidePanel.setPanelBehavior({openPanelOnActionClick: true}); } catch {}
}
let statusProbe=null;
function observeToolsDigest(){
  // This opaque query key is never sent to the model or used as a report.
  // It only requests the Native Host's already supported pending-tools view.
  if(!statusProbe)statusProbe=Array.from(crypto.getRandomValues(new Uint8Array(32)),b=>b.toString(16).padStart(2,"0")).join("");
  return statusProbe;
}
chrome.runtime.onInstalled.addListener(init);
chrome.runtime.onStartup.addListener(init);
init();

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id) return false;
  // Content scripts get only the bounded conversation summary.
  // Chrome may assign a tab to a side panel; exact URL is sufficient to identify extension context.
  const panelPage = sender.url === chrome.runtime.getURL("panel.html");
  const chatPage = !!sender.tab && sender.frameId === 0 &&
    typeof sender.url === "string" && sender.url.startsWith("https://chatgpt.com/");
  if (msg?.op === "snapshot" && panelPage) {
    (Object.hasOwn(msg,"route")?conversationSnapshot(msg.route):snapshot()).then(reply,()=>reply({state:"bridge_unavailable"})); return true;
  }
  if (panelPage && ["bind_conversation","unbind_conversation"].includes(msg?.op)) {
    changeBinding(msg.route,msg.code,msg.op==="unbind_conversation").then(reply,()=>reply({ok:false,reason:"unavailable"}));return true;
  }
  if (msg?.op === "status" && chatPage) {
    (async()=>{
      if(!hex(msg.route))return inlineSummary(await conversationSnapshot(null));
      const identity=PlaSessionIdentity;
      if(!await identity.verifyDocument(chrome.tabs,sender,msg.route))return inlineSummary(await conversationSnapshot(null));
      const value=await conversationSnapshot(msg.route,msg.observeTools===true?observeToolsDigest():null);
      return inlineSummary(await identity.verifyDocument(chrome.tabs,sender,msg.route)?value:await conversationSnapshot(null));
    })().then(reply,()=>reply(inlineSummary({state:"bridge_unavailable"}))); return true;
  }
  if(chatPage&&workflowHub&&["workflow_start","workflow_poll","workflow_plan","workflow_plan_commit","workflow_checkpoint","workflow_loop_open","workflow_judge","workflow_retry","workflow_verify","workflow_complete","workflow_obligation","workflow_advance","workflow_send","workflow_receipt","workflow_human","workflow_stop","helper_prepare","helper_status","helper_intro","helper_claim","helper_check","helper_send","helper_receipt","helper_result","helper_abort"].includes(msg?.op)){
    workflowHub.request(msg,sender).then(reply,()=>reply({ok:false,reason:"unavailable"}));return true;
  }
  if(chatPage&&["mode_start","mode_poll","mode_advance","mode_stop"].includes(msg?.op)){
    modeRequest(msg,sender).then(reply,()=>reply({ok:false,reason:"unavailable"}));return true;
  }
  if(chatPage&&["pairing_start","pairing_poll","pairing_cancel"].includes(msg?.op)){
    pairingRequest(msg,sender).then(reply,()=>reply({ok:false,reason:"unavailable"}));return true;
  }
  if(msg?.op==="widget_receipt" && chatPage && hex(msg.route) && hex(msg.receipt) && hex(msg.nonce)){
    const current=()=>PlaSessionIdentity.verifyDocument(chrome.tabs,sender,msg.route,"pairing_check",{nonce:msg.nonce});
    changeBinding(msg.route,null,false,{receipt:msg.receipt,nonce:msg.nonce,current}).then(reply,()=>reply({ok:false,reason:"unavailable"}));
    return true;
  }
  if (msg?.op === "open" && chatPage) {
    try {
      chrome.sidePanel.open({tabId: sender.tab.id}).then(
        () => reply({ok: true}), () => reply({ok: false}));
    } catch { reply({ok:false}); return false; }
    return true;
  }
  return false;
});
