// Runs only in a dedicated, service-worker-owned helper tab. No private API,
// account data, general chat history or persistent transcript.
(() => {
  const url=new URL(location.href),ticket=PlaJudgeProtocol.helperTicket(url.href);
  if(PlaJudgeProtocol.helperRoute(url.href,ticket)!=="root")return;
  globalThis.__plaJudgePage=true;
  const D=PlaDom,request=(op,fields={})=>chrome.runtime.sendMessage({op,ticket,pageUrl:location.href,...fields});
  const started=Date.now(),deadline=started+5*60*1000;
  let cancelled=false,prepared=false,preparedSnapshot=null,claimed=false,writing=false,finished=false,resultReady=false,sendStarted=false,confirmedReceipt=false,responseObserved=false,baseline=null,expected=null,source=null,sourceRaw=null,receiptProof=null;
  const stage=value=>{document.documentElement.dataset.plaJudgeStage=value;};
  stage("initializing");
  let conversation=null;
  const routeStatus=()=>{
    const state=PlaJudgeProtocol.helperState(location.href,ticket,conversation,sendStarted);
    if(state.status!=="invalid")conversation=state.conversation;
    return state;
  };
  const current=()=>!cancelled&&Date.now()<deadline&&routeStatus().status!=="invalid";
  const sleep=ms=>new Promise(r=>setTimeout(r,ms));
  const page=PlaHelperPage.create(D);
  const {unexpectedTool,resultText,accountChanged,introduction,temporary,explicitlyOff,emptyPage,emptyMode}=page;
  // No new Send can be authorized without the marked, confirmed empty page.
  // Post-click only, a lost URL flag may be corroborated by the visible
  // native Temporary control plus this exact prompt receipt. Unknown mode
  // remains a readback wait, not authority to use an ordinary conversation.
  const routeReady=()=>{
    const state=routeStatus();
    return state.status==="ready"||state.reason==="mode_unconfirmed"&&sendStarted&&temporary()==="control"&&
      (confirmedReceipt||!!(baseline&&expected&&D.acceptedUser(baseline,expected)));
  };
  const cancel=(detail="mode_changed",routeReason=null)=>{if(cancelled)return;cancelled=true;stage("cancelled");if(!finished)request("helper_abort",{reason:"mode_changed",detail:typeof detail==="string"?detail:"mode_changed",routeReason}).catch(()=>{});};
  // Inspecting/scrolling the result (or focusing the input) is not editing.
  // Actual trusted edits and potentially mutating native controls still veto.
  for(const name of ["beforeinput","paste","drop","change"])document.addEventListener(name,e=>{if(e.isTrusted&&!writing)cancel("helper_user_edit");},true);
  document.addEventListener("click",e=>{if(!e.isTrusted||writing)return;const b=e.target?.closest?.('button,[role=button],[role=switch],a[href]');if(b&&!b.matches('[data-testid="copy-turn-action-button"],[data-testid="copy-response-button"],[aria-label="Copy response" i]'))cancel("helper_user_control");},true);
  document.addEventListener("keydown",e=>{if(e.isTrusted&&!writing&&e.key==="Enter"&&e.target?.closest?.('textarea,[contenteditable],button,[role=button]'))cancel("helper_user_control");},true);
  window.addEventListener("pagehide",()=>cancel("helper_document_changed"));
  window.navigation?.addEventListener("currententrychange",()=>{const state=routeStatus();if(state.status==="invalid")cancel("helper_route_changed",state.reason);});
  chrome.runtime.onMessage.addListener((m,s,reply)=>{
    if(!["helper_close_check","helper_result_check","helper_render_check","helper_prepared_check","helper_timeout_check"].includes(m?.op)||m.ticket!==ticket||s.id!==chrome.runtime.id||s.tab||s.url&&s.url!==chrome.runtime.getURL("background.js"))return false;
    if(m.op==="helper_timeout_check"){
      // The worker owns the deadline. The same original document can still
      // testify after its local wait expired, but no text leaves the page.
      const assistant=D.roleNode("assistant");
      reply({ok:!cancelled&&claimed&&sendStarted&&confirmedReceipt&&!finished&&!responseObserved&&!resultReady&&routeReady()&&m.url===location.href&&!accountChanged()&&!unexpectedTool()&&!explicitlyOff()&&!(assistant&&D.assistantText(assistant).trim())});return false;
    }
    if(m.op==="helper_prepared_check"){reply({ok:current()&&prepared&&!claimed&&location.href===m.url&&page.verifyPrepared(preparedSnapshot)});return false;}
    if(m.op==="helper_render_check"){
      if(!current()||accountChanged()||unexpectedTool()||explicitlyOff()){reply({ok:false});return false;}
      if(location.href!==m.url||!routeReady()||!(prepared||claimed)){reply({ok:false,waiting:true});return false;}
      reply({ok:true,temporary:temporary()==="control"?"control":null});return false;
    }
    const resultProof=()=>{
      if(!current()||!routeReady()||!resultReady||!sendStarted||accountChanged()||unexpectedTool()||explicitlyOff())return {ok:false,url:location.href};
      const observed=baseline&&expected?D.observe(baseline,expected,D.scope,false,null,receiptProof):null;
      return {ok:observed?.state==="settled"&&D.sameMessage(observed.assistant,source)&&resultText(observed.assistant)===sourceRaw,url:location.href};
    };
    if(m.op==="helper_result_check"){
      const raw=sourceRaw;
      if(!resultProof().ok||m.url!==location.href||typeof raw!=="string"){reply({ok:false});return false;}
      PlaJudgeProtocol.fingerprint(raw).then(anchor=>{const proof=resultProof();reply({ok:proof.ok&&proof.url===m.url&&sourceRaw===raw&&anchor===m.anchor,url:proof.url});},()=>reply({ok:false}));return true;
    }
    reply(resultProof());return false;
  });
  async function run(){
    let reason="timeout",detail=null,hint=null,sentAt=0,accepted=false,introUsed=false,receiptMismatch=false,maxResult=5000;
    const rejectAccount=()=>{if(!accountChanged())return false;reason="account_changed";detail="account_changed";stage("account-changed");return true;};
    async function report(next){
      if(hint===next)return;
      const result=await request("helper_status",{hint:next}).catch(()=>null);
      if(result?.ok)hint=next;
    }
    try{
      // A sign-in wall, modal, unconfirmed temporary mode, pre-existing
      // messages or user draft cannot receive the reference transcript.
      while(current()&&!claimed){
        if(rejectAccount())return;
        // Bind a non-sensitive task descriptor to the actual document before
        // any introduction, model/editor readiness or transcript claim.
        if(!prepared){
          stage("preparing-document");
          if(document.readyState==="complete"){
            const init=await request("helper_prepare").catch(()=>null);
            if(init?.ok&&init.modelPolicy==="native"){prepared=true;continue;}
          }
          await sleep(500);continue;
        }
        const intro=introduction();
        if(intro&&!introUsed){
          stage("temporary-intro");await report("waiting_intro");
          if((await request("helper_intro").catch(()=>null))?.ok&&current()&&!accountChanged()&&introduction()===intro&&!D.roleNode("user")&&!D.roleNode("assistant")){
            introUsed=true;intro.click();
          }
          await sleep(1000);continue;
        }
        const readiness=page.prepare(),nextHint=readiness.hint==="prepared"?"waiting_native_ready":readiness.hint;
        stage(nextHint.replace(/_/g,"-"));
        await report(nextHint);
        if(rejectAccount())return;
        if(readiness.snapshot&&page.verifyPrepared(readiness.snapshot)){
          preparedSnapshot=readiness.snapshot;
          const ready=preparedSnapshot.baseline;
          if(ready){
            const claim=await request("helper_claim",{temporary:true});
            if(claim?.ok&&typeof claim.prompt==="string"){
              claimed=true;baseline=ready;expected=claim.prompt;maxResult=claim.kind==="plan"?13000:5000;stage("claimed");
              if(rejectAccount())return;
              // As in the descriptor/claim/prepare delivery sequence, a
              // native editor can remount after claim but before any write.
              // Retain the single claimed prompt, never claim or insert twice.
              let settled=null;
              const prepareUntil=Math.min(deadline,Date.now()+15000);
              while(current()&&Date.now()<prepareUntil){
                if(rejectAccount())return;
                if(explicitlyOff()||unexpectedTool()||D.roleNode("user")||D.roleNode("assistant")){reason="mode_changed";return;}
                const nowReady=page.prepare();
                if(nowReady.snapshot&&page.verifyPrepared(nowReady.snapshot)){
                  if(!(await request("helper_check"))?.ok||!current()){reason="mode_changed";detail="source_changed";return;}
                  if(rejectAccount())return;
                  if(page.verifyPrepared(nowReady.snapshot)){settled=nowReady.snapshot;break;}
                }
                const pending=nowReady.hint==="waiting_model"?"claimed_waiting_model":"claimed_waiting_native";
                stage(pending.replace(/_/g,"-"));await report(pending);await sleep(500);
              }
              if(!settled){reason="send_unconfirmed";detail="native_initializing";return;}
              preparedSnapshot=settled;baseline=settled.baseline;
              // The empty welcome may disappear as a direct consequence of
              // the owned native insertion. Retain ONLY that pre-insertion
              // proof in this unchanged root document; an explicit off
              // control, navigation, modal, tool or trusted input vetoes it.
              const proof=temporary();
              if(!proof||!emptyPage()){reason="mode_changed";return;}
              let insertionStarted=false;
              const draftCurrent=()=>current()&&routeReady()&&!accountChanged()&&emptyPage()&&!explicitlyOff()&&(!!temporary()||insertionStarted&&proof==="welcome");
              stage("submitting");
              const sent=await D.submit(expected,baseline,draftCurrent,D.scope,v=>writing=v,{
                inserting:()=>{insertionStarted=true;},
                stage:async value=>{stage(value);await report(value);},
                ready:page.deliveryReady,
                authorize:async()=>{await report("draft_inserted");return !accountChanged()&&(await request("helper_send"))?.ok===true;},
                failure:value=>{detail=value;},
                clicking:()=>{sendStarted=true;}
              });
              if(rejectAccount())return;
              if(!sent){stage("send-unconfirmed");reason="send_unconfirmed";return;}
              sentAt=Date.now();
              stage("waiting-receipt");await report("waiting_receipt");
              break;
            }else stage("claim-refused");
          }
        }
        await sleep(500);
      }
      if(!claimed)return;
      let stable=0,previous=null,previousEvidence=null;
      while(current()){
        if(rejectAccount())return;
        // The positive pre-send mode proof carries across the only allowed
        // native same-document route transition. The empty-state heading
        // can disappear as soon as the first user message is rendered.
        if(!sendStarted||unexpectedTool()||explicitlyOff()){stage("unexpected-tool-or-mode");reason="mode_changed";detail=unexpectedTool()?"helper_tool":explicitlyOff()?"helper_mode_off":"helper_send_lost";return;}
        if(!routeReady()){
          stage("route-wait");reason="timeout";detail="helper_route_wait";stable=0;previous=null;previousEvidence=null;resultReady=false;
          await report("helper_route_wait");await sleep(1000);continue;
        }
        const result=D.observe(baseline,expected,D.scope,false,null,receiptProof);
        if(result.state==="unsafe"){reason="mode_changed";detail=result.reason==="interrupted"?"helper_interrupted":"helper_native_state";return;}
        if(!accepted){
          if(result.accepted){
            // A DOM-confirmed native user message, not merely the click.
            const receipt=await request("helper_receipt").catch(()=>null);
            if(rejectAccount())return;
            if(receipt?.ok){accepted=true;confirmedReceipt=true;receiptProof={user:result.user,assistant:result.assistant||null};stage("context-accepted");}
          }
          if(!accepted){
            const evidence={};D.acceptedUser(baseline,expected,evidence);
            if(evidence.reason==="text_mismatch")receiptMismatch=true;
            if(Date.now()-sentAt>=30000){reason="send_unconfirmed";detail=receiptMismatch?"receipt_text_mismatch":"receipt_missing";stage("send-unconfirmed");return;}
            await sleep(1000);continue;
          }
        }
        if(receiptProof&&!receiptProof.assistant&&result.assistant)receiptProof.assistant=result.assistant;
        if(result.assistant&&D.assistantText(result.assistant).trim()){
          responseObserved=true;
          if(!resultReady)await report(result.state==="settled"?"response_settling":"response_streaming");
        }
        if(result.state==="settled"){
          const raw=resultText(result.assistant);
          if(typeof raw!=="string"||raw.length>maxResult){reason="invalid_result";detail="result_format";return;}
          if(!raw.trim()){stable=0;previous=null;previousEvidence=null;await sleep(1000);continue;}
          if(!stable||previous!==raw||!D.sameMessage(previousEvidence?.user,result.user)||!D.sameMessage(previousEvidence?.assistant,result.assistant)||previousEvidence?.activity!==result.activity||previousEvidence?.terminal!==result.terminal){stable=Date.now();previous=raw;previousEvidence=result;resultReady=false;}
          else if(Date.now()-stable>=(result.terminal==="idle_edge"?20000:8000)){
            // helper_result itself validates the source and commits the
            // decision. An extra preflight after a lost ACK would reject an
            // already committed ticket and turn a valid receipt into failure.
            if(!current()){reason="mode_changed";detail="helper_route_changed";return;}
            if(rejectAccount())return;
            const confirm=D.observe(baseline,expected,D.scope,false,null,receiptProof);
            if(confirm.state!=="settled"||!D.sameMessage(confirm.user,result.user)||!D.sameMessage(confirm.assistant,result.assistant)||confirm.activity!==result.activity||confirm.terminal!==result.terminal||resultText(confirm.assistant)!==raw||unexpectedTool()){stable=0;previous=null;previousEvidence=null;await sleep(1000);continue;}
            source=result.assistant;sourceRaw=raw;resultReady=true;stage("result-ready");
            await report("response_delivery");
            if(!current()||rejectAccount()||unexpectedTool()||explicitlyOff())return;
            if(!routeReady()){stage("route-wait");await sleep(1000);continue;}
            const delivered=await request("helper_result",{response:raw}).catch(()=>null);
            finished=delivered?.ok===true;
            // Only a result ACK may be retried. It is bound to the same
            // ticket, original document, validated response and source; no
            // claim, prompt insertion, native click or main permit is retried.
            if(!finished&&(!delivered||["unavailable","helper_loading","source_wait"].includes(delivered.reason))){
              reason="timeout";detail=delivered?.reason==="source_wait"?"source_changed":"result_delivery";
              stage(delivered?.reason==="source_wait"?"result-source-wait":"result-delivery-wait");
              await sleep(1000);continue;
            }
            if(!finished){reason=delivered?.reason==="helper_timeout"?"timeout":"invalid_result";detail=delivered?.reason==="helper_route"?"helper_route_changed":delivered?.reason==="helper_document"?"helper_document_changed":delivered?.reason==="source_changed"?"source_changed":delivered?.reason==="result"?"result_format":"result_delivery";}
            return;
          }
        }else{stable=0;previous=null;previousEvidence=null;resultReady=false;}
        await sleep(1000);
      }
    }catch{stage("error");reason="error";}finally{
      if((prepared||claimed||reason==="account_changed")&&!finished&&!cancelled){
        // A route can change even when a navigation event is not delivered.
        // Preserve the same bounded explanation on this final observation.
        const route=routeStatus();
        let routeReason=null;
        if(reason!=="account_changed"&&route.status==="invalid"){reason="mode_changed";detail="helper_route_changed";routeReason=route.reason;}
        else if(reason!=="account_changed"&&Date.now()>=deadline){reason="timeout";if(detail==="helper_route_changed")detail=null;}
        request("helper_abort",{reason,detail,routeReason}).catch(()=>{});
      }
      expected=null;baseline=null;source=null;sourceRaw=null;receiptProof=null;preparedSnapshot=null;
    }
  }
  void run();
})();
