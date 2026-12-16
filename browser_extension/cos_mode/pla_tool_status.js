  // Display-only projection of verified CoS Fiber evidence into the PLA
  // composer status strip. Never inserts into native chat history.
  let plaToolSnapshot = {here:null,calls:[]},plaToolScannedAt=0,plaToolAttemptAt=0,plaToolRefreshing=false;
  const plaToolRenderRecords = new WeakMap();
  function clearPlaToolActivity() {
    plaToolSnapshot = {here:null,calls:[]};
  }

  function readPlaDisplayCalls(raw) {
    const valid = [], seen = new Set(), duplicates = new Set();
    for (const call of (Array.isArray(raw) ? raw : []).slice(0, FIBER_MAX_CALLS)) {
      if (!call || !['pla', 'cos'].includes(call.source) || typeof call.tool !== 'string' ||
          !TOOL_NAME.test(call.tool) || typeof call.messageId !== 'string' || !call.messageId || call.messageId.length > 200) continue;
      if (seen.has(call.messageId)) { duplicates.add(call.messageId); continue; }
      seen.add(call.messageId);
      valid.push({source:call.source,tool:call.tool,messageId:call.messageId,
        answered:call.answered===true,createTime:Number.isFinite(call.createTime)?call.createTime:null});
    }
    return valid.filter(call => !duplicates.has(call.messageId));
  }
  function plaToolPage(here) {
    return alive && !!here && here===conversationId && here===CLF_DOM.conversationId() &&
      location.origin==='https://chatgpt.com' && !location.search && !location.hash && !desktopDecisionChat();
  }
  function plaToolRoute(here) {
    return plaToolPage(here)&&fiberPresent;
  }
  function refreshPlaToolStatus(here){
    // Existing live-generation scans take priority. When the backend is
    // disconnected/unpaired, an idle tab still gets the pinned presentation-only
    // reader; no new recorder, transport, or request-ownership path is created.
    if(!plaToolPage(here)||document.hidden||generating||fiberAsking||plaToolRefreshing||
        Date.now()-Math.max(plaToolAttemptAt,plaToolScannedAt)<3000)return;
    plaToolAttemptAt=Date.now();plaToolRefreshing=true;
    void refreshFiber(null,true).catch(()=>{}).finally(()=>{plaToolRefreshing=false;});
  }
  function paintPlaToolActivity() {
    try {
      const here=CLF_DOM.conversationId();
      if(!plaToolRoute(here)){clearPlaToolActivity();return;}
      if(presentationScrollActive()||fiberAsking)return;
      plaToolScannedAt=Date.now();
      const calls=[],owners=new Map();
      for(const turn of CLF_DOM.presentationTurns()){
        if(turn.role!=='assistant')continue;
        const evidence=fiberTurnFor(turn);
        if(!evidence||evidence.conversationConflict||evidence.conversationId!==here||!evidence.displayCalls?.length)continue;
        if(!(turn.nodes||[turn.node]).some(n=>n?.isConnected&&n.parentElement))continue;
        for(const call of evidence.displayCalls){
          owners.set(call.messageId,(owners.get(call.messageId)||0)+1);
          calls.push(call);
        }
      }
      plaToolSnapshot={here,calls:calls.filter(c=>owners.get(c.messageId)===1).slice(-FIBER_MAX_CALLS)};
    }catch{clearPlaToolActivity();}
  }
  function readPlaToolStatus(here){
    refreshPlaToolStatus(here);
    if(!plaToolRoute(here)||plaToolSnapshot.here!==here)return null;
    const calls=plaToolSnapshot.calls;
    if(!calls.length)return null;
    const {source,tool,answered,createTime}=calls[calls.length-1];
    return {count:calls.length,counts:{pla:calls.filter(c=>c.source==='pla').length,cos:calls.filter(c=>c.source==='cos').length},
      latest:{source,tool,answered,createTime}};
  }
  function renderPlaToolStatus(here,body){
    try{
      if(!readPlaToolStatus(here)){body.replaceChildren();plaToolRenderRecords.delete(body);return false;}
      let record=plaToolRenderRecords.get(body);
      if(!record||record.here!==here||!body.childElementCount){
        body.replaceChildren();record={here,body,rows:new Map(),toolGroups:new Map(),signature:null};
        plaToolRenderRecords.set(body,record);
      }
      const entries=plaToolSnapshot.calls.map((call,i)=>({
        kind:'tool_call',seq:i+1,callId:'pla-display:'+call.messageId,tool:call.tool,
        summary:{kind:'other',title:(call.source==='pla'?'PLA':'CoS')+' · '+call.tool,metric:call.answered?'已回传':'未确认回传'},
        displayOutcome:{label:call.answered?'已回传（执行结果以工具实际返回为准）':'尚无已确认的返回'},
        time:call.createTime===null?0:call.createTime*(call.createTime<1e12?1000:1)
      }));
      const signature=JSON.stringify(entries);
      if(record.signature!==signature){
        const rows=new Set(),groups=new Set();
        renderStreamChunk(body,entries,record,rows,groups);
        for(const k of record.rows.keys())if(!rows.has(k))record.rows.delete(k);
        for(const k of record.toolGroups.keys())if(!groups.has(k))record.toolGroups.delete(k);
        record.signature=signature;
      }
      return true;
    }catch{body.replaceChildren();plaToolRenderRecords.delete(body);return false;}
  }
  // Both scripts run in the extension's isolated world. This port exposes only
  // bounded display metadata; no execution authority or payloads.
  globalThis.PLA_COS_TOOL_STATUS=Object.freeze({read:readPlaToolStatus,render:renderPlaToolStatus});
