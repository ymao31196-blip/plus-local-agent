(() => {
  // Isolated content-script world. Only an owned UI frame's opaque proof is
  // observed; no chat text, private network request, or account data.
  if(globalThis.__plaBrowserPairing)return;
  globalThis.__plaBrowserPairing=true;
  const identity=PlaSessionIdentity,hex=identity.hex,routeId=identity.mainId;
  const toHex=bytes=>Array.from(bytes,x=>x.toString(16).padStart(2,"0")).join("");
  const digest=identity.routeOf;
  function allowedOrigin(value){
    try{
      const url=new URL(value);
      return url.protocol==="https:"&&url.port===""&&(url.hostname==="web-sandbox.oaiusercontent.com"||url.hostname.endsWith(".web-sandbox.oaiusercontent.com"));
    }catch{return false;}
  }
  let enabled=false,path=location.href,epoch=0,pageLive=true;
  // Fixed protocol classifications only; no raw origins, route, tokens,
  // unrelated messages or iframe attributes leave this isolated world.
  let diagnostic={stage:"waiting",ready:0,proof:0,originRejected:0,frameRejected:0};
  globalThis.__plaPairingDiagnostic=()=>({routeRecognized:!!routeId(location.href),enabled,hidden:document.hidden,...diagnostic});
  const frames=new WeakMap(),pending=new Map(),attempts=new WeakMap();
  const calls=new Map();
  const sameTurn=(a,b)=>!!a&&!!b&&a.user===b.user&&a.assistant===b.assistant&&a.userId===b.userId&&a.assistantId===b.assistantId;
  function verifyTurn(p){
    if(!sameTurn(p.turn,PlaDom.frameTurn(p.frame)))p.turn=null;
    return p.turn;
  }
  function recordCall(p,call){
    if(typeof call?.call_id!=="string"||!/^[0-9a-f]{32}$/.test(call.call_id)||!["capability_invoke","diagnose_client"].includes(call.tool))return;
    const turn=verifyTurn(p),finish=call.tool==="capability_invoke"?globalThis.PlaJudgeProtocol?.finishNotice(call.finish)||null:null;
    if(calls.has(call.call_id)){
      const previous=calls.get(call.call_id);
      if(!sameTurn(previous?.turn,turn)||previous?.tool!==call.tool||JSON.stringify(previous?.finish)!==JSON.stringify(finish))calls.set(call.call_id,null);
    }else if(turn&&calls.size<128)calls.set(call.call_id,{turn,tool:call.tool,finish});
  }
  // Positive observed subset only. Zero is not a proof that no tools ran.
  function turnCalls(user){
    syncRoute();
    const id=PlaDom.messageId(user);
    if(!enabled||!pageLive||!id||user!==PlaDom.roleNode("user"))return [];
    const checked=new Map();
    return [...calls.entries()].filter(([,x])=>{
      if(x?.turn.user!==user||x.turn.userId!==id)return false;
      const assistant=x.turn.assistant;
      if(!checked.has(assistant))checked.set(assistant,PlaDom.nativeTurn(assistant));
      return sameTurn(x.turn,checked.get(assistant));
    });
  }
  globalThis.__plaTurnToolEvidence=()=>turnCalls(PlaDom.roleNode("user")).length;
  globalThis.__plaTurnFinishPending=user=>{
    syncRoute();
    const id=PlaDom.messageId(user);
    if(!enabled||!pageLive||!id||user!==PlaDom.roleNode("user"))return false;
    return [...pending.values()].some(p=>{
      if(!alive(p))return false;
      const turn=verifyTurn(p);
      return turn?.user===user&&turn.userId===id;
    });
  };
  // Only the exact accepted native source turn supplies evidence. The report
  // is from a verified Native Host call receipt, never from assistant prose.
  globalThis.__plaTurnFinishEvidence=user=>{
    const rows=turnCalls(user);
    if(!rows.length)return null;
    const notices=rows.filter(([,x])=>x.finish).map(([call_id,x])=>({call_id,notice:x.finish}));
    return {calls:rows.map(([id])=>id),noticeCount:notices.length,notices:notices.slice(0,8)};
  };
  // WindowProxy frame indexes and length are cross-origin-safe. This also
  // handles a documented sandbox wrapper without reading its document.
  function windows(frame){
    const values=[],queue=[frame.contentWindow];
    while(queue.length&&values.length<32){
      const w=queue.shift();if(!w||values.includes(w))continue;values.push(w);
      try{for(let i=0;i<Math.min(w.length,32-values.length-queue.length);i++)queue.push(w.frames[i]);}catch{}
    }
    return values;
  }
  function remember(frame){for(const w of windows(frame))if(!frames.has(w))frames.set(w,{path,epoch,turn:PlaDom.frameTurn(frame)});}
  for(const frame of document.querySelectorAll("iframe"))remember(frame);
  function syncRoute(){
    if(path===location.href)return;
    // Frames still present when navigation occurs may belong to the previous
    // conversation. Never reassign an existing browsing context to a new route.
    for(const frame of document.querySelectorAll("iframe"))remember(frame);
    path=location.href;epoch++;pending.clear();calls.clear();
    diagnostic={stage:"waiting",ready:0,proof:0,originRejected:0,frameRejected:0};
  }
  const observer=new MutationObserver(records=>{
    syncRoute();
    for(const record of records)for(const node of record.addedNodes){
      if(node.nodeType!==1)continue;
      if(node.tagName==="IFRAME")remember(node);
      for(const frame of node.querySelectorAll("iframe"))remember(frame);
    }
  });
  observer.observe(document.documentElement,{childList:true,subtree:true});
  window.navigation?.addEventListener("currententrychange",syncRoute);
  window.addEventListener("popstate",syncRoute);
  window.addEventListener("pagehide",()=>{pageLive=false;pending.clear();calls.clear();observer.disconnect();});
  window.addEventListener("pageshow",()=>{pageLive=true;syncRoute();observer.observe(document.documentElement,{childList:true,subtree:true});});
  chrome.storage.local.get({showEntry:true}).then(x=>{enabled=x.showEntry===true;}).catch(()=>{});
  chrome.storage.onChanged.addListener((changes,area)=>{
    if(area==="local"&&changes.showEntry){enabled=changes.showEntry.newValue===true;if(!enabled){pending.clear();calls.clear();}}
    if(area==="local"&&changes.conversationBindings){
      // Clearing/replacing any existing binding is rare; conservatively drop
      // local evidence rather than carrying it across a manual rebind.
      const {oldValue,newValue}=changes.conversationBindings;
      if(Object.entries(oldValue||{}).some(([key,value])=>value?.proof!==newValue?.[key]?.proof)){calls.clear();for(const p of pending.values())p.turn=null;}
    }
  });
  const alive=p=>!!p&&enabled&&pageLive&&p.path===location.href&&!!routeId(p.path)&&p.epoch===epoch&&p.frame.isConnected&&windows(p.frame).includes(p.source)&&Date.now()<p.expires;
  function findFrame(source){
    for(const frame of document.querySelectorAll("iframe")){
      if(!windows(frame).includes(source))continue;
      remember(frame);
      const seen=frames.get(source);
      return seen.path===path&&seen.epoch===epoch?frame:null;
    }
    return null;
  }
  window.addEventListener("message",async event=>{
    syncRoute();
    const data=event.data;
    if(!data||data.protocol!==1||!["pla-browser-receipt-ready","pla-browser-receipt-proof"].includes(data.type))return;
    if(!enabled||!pageLive||!routeId(path)){diagnostic.stage="inactive";return;}
    if(!allowedOrigin(event.origin)){diagnostic.originRejected=Math.min(1000,diagnostic.originRejected+1);diagnostic.stage="origin_rejected";return;}
    const frame=findFrame(event.source);
    if(!frame){diagnostic.frameRejected=Math.min(1000,diagnostic.frameRejected+1);diagnostic.stage="frame_rejected";return;}
    if(data.type==="pla-browser-receipt-ready"){
      diagnostic.ready=Math.min(1000,diagnostic.ready+1);
      for(const [key,value] of pending)if(!alive(value))pending.delete(key);
      if(pending.size>=8||[...pending.values()].some(x=>x.frame===frame)||Date.now()<(attempts.get(frame)||0))return;
      const nonce=toHex(crypto.getRandomValues(new Uint8Array(32)));
      const mounted=frames.get(event.source)?.turn,now=PlaDom.frameTurn(frame);
      const captured={source:event.source,origin:event.origin,frame,path,epoch,expires:Date.now()+15000,route:null,submitted:false,turn:sameTurn(mounted,now)?mounted:null};
      pending.set(nonce,captured);attempts.set(frame,Date.now()+10000);
      try{
        captured.route=await digest(path);
        if(!alive(captured)||!hex(captured.route)){pending.delete(nonce);return;}
        captured.source.postMessage({type:"pla-browser-receipt-challenge",protocol:1,nonce},captured.origin);
        diagnostic.stage="challenge_sent";
      }catch{pending.delete(nonce);}
      return;
    }
    if(!hex(data.nonce)||!hex(data.receipt))return;
    const p=pending.get(data.nonce);
    if(!alive(p)||p.source!==event.source||p.origin!==event.origin||p.frame!==frame||!hex(p.route)||p.submitted)return;
    p.submitted=true;
    verifyTurn(p);
    diagnostic.proof=Math.min(1000,diagnostic.proof+1);diagnostic.stage="proof_received";
    try{
      const result=await chrome.runtime.sendMessage({op:"widget_receipt",route:p.route,nonce:data.nonce,receipt:data.receipt});
      if(result?.ok===true&&alive(p)){
        diagnostic.stage="accepted";
        recordCall(p,result.call_receipt);
        p.source.postMessage({type:"pla-browser-receipt-accepted",protocol:1},p.origin);
      }else{
        diagnostic.stage=["conflict","unverified","unavailable","navigation","invalid_receipt"].includes(result?.reason)?result.reason:"not_accepted";
      }
    }catch{diagnostic.stage="bridge_error";}finally{pending.delete(data.nonce);}
  });
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if(!["pairing_check","session_route_check"].includes(msg?.op)||sender.id!==chrome.runtime.id||sender.tab||!hex(msg.route))return false;
    if(sender.url&&sender.url!==chrome.runtime.getURL("background.js"))return false;
    syncRoute();
    if(msg.op==="session_route_check"){
      const current=location.href,started=epoch;
      digest(current).then(route=>reply({ok:enabled&&pageLive&&started===epoch&&current===location.href&&msg.url===current&&route===msg.route}),()=>reply({ok:false}));
      return true;
    }
    if(!hex(msg.nonce)||msg.url!==location.href){reply({ok:false});return false;}
    const p=pending.get(msg.nonce);
    if(p)verifyTurn(p);
    reply({ok:alive(p)&&p.route===msg.route&&p.submitted===true});
    return false;
  });
})();
