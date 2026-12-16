import "./session_identity.js";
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

let bindingWrite=Promise.resolve();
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
    // Only an accepted widget receipt may carry this bounded evidence.
    // Never include it in the ordinary conversation/status projection.
    return {ok:true,...(widget&&typeof call?.call_id==="string"&&/^[0-9a-f]{32}$/.test(call.call_id)&&
      ["capability_invoke","diagnose_client"].includes(call.tool)?{call_receipt:{call_id:call.call_id,tool:call.tool,...(call.tool==="capability_invoke"&&PlaJudgeProtocol.finishNotice(call.finish)?{finish:PlaJudgeProtocol.finishNotice(call.finish)}:{})}}:{})};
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
  if (sender.id !== chrome.runtime.id || (msg && Object.hasOwn(msg,"type"))) return false;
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
