// Independent browser-window workflow. MCP pairing is separate telemetry.
(() => {
  const maxRounds=8,maxDuration=60*60*1000,turnTimeout=60*60*1000,judgeTimeout=5*60*1000,settleMs=8000,idleSettleMs=20000;
  const elapsedSeconds=(start,now)=>Math.max(0,Math.floor((now-start)/1000));
  const formatElapsed=seconds=>{const n=Math.max(0,Math.floor(seconds)),pad=v=>String(v).padStart(2,"0");return (n>=3600?pad(Math.floor(n/3600))+":":"")+pad(Math.floor(n/60)%60)+":"+pad(n%60);};
  // Passive native Chat clock. It never reads a message or treats the
  // disappearance of Stop as proof that a task was successfully completed.
  class NativeTaskClock{
    constructor(){this.reset();}
    reset(){this.start=null;this.end=null;this.quietAt=null;this.suppressed=false;}
    suppress(){this.reset();this.suppressed=true;}
    sample(now,state){
      if(state==="generating"){
        if(this.suppressed)return;
        if(this.start===null||this.end!==null){this.start=now;this.end=null;}
        this.quietAt=null;return;
      }
      if(state!=="idle"){this.quietAt=null;return;}
      if(this.suppressed){this.suppressed=false;return;}
      if(this.start!==null&&this.end===null){if(this.quietAt===null)this.quietAt=now;else if(now-this.quietAt>=1000)this.end=this.quietAt;}
    }
    read(now){return this.start===null?null:{seconds:elapsedSeconds(this.start,this.end??now),running:this.end===null};}
  }
  const random=()=>Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,"0")).join("");
  const startRetry=new Set(["source_tab_unavailable","source_navigation_pending","source_document_unconfirmed","unavailable"]);
  const startFailure=reason=>startRetry.has(reason)||["document","route","source_route_changed","context_invalid","mode","occupied"].includes(reason)?reason:"unavailable";
  const opening=mode=>"\n\n[PLA "+mode.toUpperCase()+"] 围绕原目标推进并核验；在回复中明确已完成、未完成、后台任务及需人工处理事项。不扩大授权；需人工或不确定时停止并说明。";
  const helperPhase=(s,otherwise="judge_waiting")=>s.hint==="helper_route_wait"?"judge_route_wait":s.delivery==="accepted"?(s.hint==="result_source_wait"?"judge_source_wait":s.hint==="response_delivery"?"judge_delivery_wait":s.hint==="response_streaming"?"judge_streaming":s.hint==="response_settling"?"judge_settling":"judging"):s.hint==="waiting_receipt"?"judge_receipt":["waiting_model","claimed_waiting_model","draft_waiting_model"].includes(s.hint)?"judge_model":["waiting_page","waiting_native_ready","claimed_waiting_native"].includes(s.hint)?"judge_native_ready":s.hint==="draft_inserted"?"judge_draft":s.stage==="generating"?"judge_sending":s.hint==="waiting_intro"?"judge_intro":s.hint==="waiting_temporary"?"judge_temporary":s.hint==="waiting_composer"?"judge_composer":otherwise;
  class WindowWorkflow{
    constructor(a){this.a=a;this.run=null;this.state={status:"idle",round:0,steps:[]};}
    emit(status,extra={}){this.state={...this.state,status,...extra};this.a.render(this.state);}
    current(r){return this.run===r&&this.a.current(r.path);}
    timeoutReason(r){
      const now=this.a.now();
      if(now-r.start>=maxDuration)return "total_limit";
      if(r.phase==="planning"||r.phase==="judge"&&r.mode!=="plan")return now-r.judgeAt>=judgeTimeout?"judge_timeout":null;
      return r.sentAt&&now-r.sentAt>=turnTimeout?"main_timeout":null;
    }
    expired(r){return !!this.timeoutReason(r);}
    diagnostic(r=this.run){
      if(!r)return this.state.diagnostic||null;
      return {phase:r.phase==="paused"?r.pausedFrom||r.phase:r.phase,observation:r.observation||"not_observed",previousStatus:this.state.status,progressChars:r.progressChars||0,terminal:r.lastTerminal||false,readiness:r.readiness||null,accepted:!!r.accepted,contextRounds:r.history.length,historyReferences:r.reference?.messages.length||0,elapsedSeconds:elapsedSeconds(r.start,this.a.now()),helperFailure:r.helperFailure||null,helperTrace:r.helperTrace||null,startFailure:r.startFailure||null,obligation:r.obligation||null};
    }
    reset(){this.stop("stopped");this.state={status:"idle",round:0,steps:[]};this.a.render(this.state);}
    stop(reason="stopped"){
      const r=this.run;if(!r)return;
      const diagnostic=this.diagnostic(r);
      if(r.leaseReady||r.obligation)diagnostic.obligation={...(r.obligation||{criteria:r.planStages?.length||1,observedRounds:r.history.length}),status:reason==="complete"?"verified":"held"};
      if(r.route&&diagnostic.obligation?.status==="held")this.lastObligation={route:r.route,run:r.id,path:r.path};
      this.run=null;r.history.length=0;r.reference=null;r.savedObjective=null;r.source=null;r.queueAnchor=null;r.queueProof=null;this.emit(reason,{diagnostic,planStages:null});
      if(r.route)this.a.request({op:"workflow_stop",route:r.route,run:r.id,reason}).catch(()=>{});
    }
    async start(mode,path,nativeBaseline=null,nativeStartedAt=null){
      if(this.run||!["plan","goal","loop"].includes(mode)||((mode==="goal")!==!!nativeBaseline))return;
      const baseline=nativeBaseline||(mode==="plan"&&this.a.capturePlan?this.a.capturePlan():this.a.capture(true));
      if(!baseline||!baseline.initial.trim()||baseline.initial.length>12000){this.emit("draft_required",{round:0,steps:[]});return;}
      const now=this.a.now(),start=mode==="goal"&&Number.isFinite(nativeStartedAt)&&nativeStartedAt<=now&&now-nativeStartedAt<=30000?nativeStartedAt:now;
      const reference=mode==="goal"?PlaJudgeProtocol.reference(baseline.goalReference):null;
      const savedObjective=mode==="goal"?PlaJudgeProtocol.objectiveValue(baseline.goalSavedObjective):null;
      if(reference===false||savedObjective===false){this.emit("context_limit",{mode,round:0});return;}
      delete baseline.goalReference;delete baseline.goalSavedObjective;
      const r={mode,path,id:random(),start,round:1,turns:mode==="goal"?1:0,origin:"human",baseline,queueAnchor:baseline.queued?baseline:null,objective:baseline.initial,reference,savedObjective,history:[],checking:true,sentAt:0,stable:0,accepted:false,lastPoll:0,phase:"main",source:null};
      // Goal observes the user's normal send, it does not write or click the
      // first message. Capture happened synchronously before the native event.
      if(mode==="goal"){
        r.expected=baseline.initial;r.judgeInstruction=baseline.initial;r.sentAt=start;
      }
      this.run=r;this.emit("starting",{mode,round:1,steps:[],contextRounds:0,omittedRounds:0,diagnostic:null});
      try{
        r.route=await this.a.route(path);
        if(!this.current(r)||!r.route){if(this.run===r)this.stop("navigation");return;}
        const request={op:"workflow_start",route:r.route,run:r.id,mode,objective:r.objective,historyReference:r.reference,savedObjective:r.savedObjective};
        let result;
        for(let attempt=0;attempt<3;attempt++){
          if(attempt)await new Promise(resolve=>setTimeout(resolve,attempt*600));
          if(!this.current(r)||this.expired(r)){if(this.run===r)this.stop(this.timeoutReason(r)||"navigation");return;}
          try{result=await this.a.request(request);}catch{result={ok:false,reason:"unavailable"};}
          if(!this.current(r)){this.a.request({op:"workflow_stop",route:r.route,run:r.id}).catch(()=>{});return;}
          if(result?.ok||!startRetry.has(result?.reason||"unavailable"))break;
        }
        if(!result?.ok){r.startFailure=startFailure(result?.reason);this.stop(r.startFailure==="occupied"?"occupied":"not_ready");return;}
        r.obligation={status:"pending",criteria:1,observedRounds:0,reviewRound:null};
        if(mode==="goal"){
          r.leaseReady=true;r.checking=false;this.emit("waiting");if(r.nextManual)this.manualIntent(r.nextManual);return;
        }
        if(mode==="plan"){
          r.phase="planning";r.judgeAt=this.a.now();this.emit("plan_generating");
          const plan=await this.a.request({op:"workflow_plan",route:r.route,run:r.id,round:r.round,objective:r.objective});
          if(!this.current(r))return;
          if(!plan?.ok){this.stop(plan?.reason==="context_limit"?"context_limit":"judge_failed");return;}
          if(Number.isFinite(plan.helperStarted)&&plan.helperStarted>=r.judgeAt&&plan.helperStarted<=this.a.now())r.judgeAt=plan.helperStarted;
          r.checking=false;return;
        }
        // Optional telemetry registration is a separate, best-effort path.
        // It piggybacks the first expressly authorized work message rather
        // than forcing the user to send a standalone matching message.
        const identity=await this.a.prepareIdentity?.(r);
        if(!this.current(r)||this.expired(r)){if(this.run===r)this.stop(this.timeoutReason(r)||"navigation");return;}
        r.identity=identity||null;
        const suffix=opening(mode)+(identity?.suffix||"");
        r.judgeInstruction=baseline.initial+opening(mode);
        r.expected=baseline.initial+suffix;
        const base={route:r.route,run:r.id,round:1};
        r.phase="loop_opening";
        const prepared=await this.a.request({op:"workflow_loop_open",...base,objective:r.objective,text:suffix});
        if(!this.current(r))return;
        if(!prepared?.ok||prepared.round!==1||!PlaJudgeProtocol.hex(prepared.outbox)||prepared.text!==suffix){this.stop("send_uncertain");return;}
        r.phase="loop_sending";r.outbox={id:prepared.outbox,round:1};let authorized=false;
        const sent=await this.a.submit(suffix,baseline,()=>this.current(r)&&!this.expired(r),{allowNonempty:true,authorize:async()=>{
          const permit=await this.a.request({op:"workflow_send",...base,outbox:r.outbox.id}).catch(()=>null);
          authorized=permit?.ok===true;return authorized&&this.current(r)&&!this.expired(r);
        }});
        if(!this.current(r))return;
        if(!sent||!authorized){this.stop("send_uncertain");return;}
        r.phase="receipt";r.sentAt=this.a.now();this.emit("receipt_wait");
        await this.confirmAutomatic(r);r.checking=false;
      }catch{if(this.run===r)this.stop("unavailable");}
    }
    // A native human send fences every in-flight old tick immediately. Keep
    // the same lease, deadline, objective and archived context; only a fresh
    // native receipt permits the worker to revoke/rebase the previous round.
    manualIntent(baseline){
      const old=this.run;if(!old||!["goal","loop"].includes(old.mode)||!baseline?.initial?.trim())return false;
      if(old.mode==="loop"&&!old.leaseReady)return false;
      if(!old.leaseReady){old.nextManual=baseline;return true;}
      if(old.phase==="human_pending")return true;
      const r={...old,baseline,expected:baseline.initial,judgeInstruction:baseline.initial,origin:"human",phase:"human_pending",source:null,outbox:null,accepted:false,checking:false,sentAt:this.a.now(),stable:0,stableText:null,stableEvidence:null,judgeAt:0,lastPoll:0,progressAt:0,progressChars:0,observation:"waiting",lastTerminal:false,readiness:null,helperFailure:null,helperTrace:null};
      this.run=r;this.emit("human_pending");return true;
    }
    hold(r,status){
      if(!this.current(r))return;
      r.pausedFrom=r.phase;r.phase="paused";r.sentAt=0;r.source=null;this.emit(status);
    }
    async confirmHuman(r){
      const evidence=this.a.observe(r.baseline,r.expected);
      if(!evidence.accepted){if(this.a.now()-r.sentAt>=30000)this.stop("send_uncertain");return;}
      if(r.turns>=maxRounds){this.stop("limit");return;}
      r.accepted=true;r.checking=true;
      try{
        const next=await this.a.request({op:"workflow_human",route:r.route,run:r.id,round:r.round,objective:r.objective,rounds:r.history.slice(),instruction:r.expected});
        if(!this.current(r))return;
        if(!next?.ok||next.round!==r.history.length+1){this.stop("unavailable");return;}
        r.round=next.round;r.turns++;r.phase="main";r.lastPoll=0;this.emit("waiting",{round:r.round,contextRounds:r.history.length});
      }catch{if(this.current(r))this.stop("unavailable");}finally{r.checking=false;}
    }
    async confirmAutomatic(r){
      // Receipt confirmation is repeatable; native insertion/click is not.
      // Keep the exact source round until the journal acknowledges delivery.
      const evidence=this.a.observe(r.baseline,r.expected);
      if(evidence.state==="unsafe"){this.stop("native_changed");return;}
      if(!evidence.accepted){if(this.a.now()-r.sentAt>=30000)this.stop("send_uncertain");return;}
      r.accepted=true;r.checking=true;
      try{
        const ack=await this.a.request({op:"workflow_receipt",route:r.route,run:r.id,round:r.round,outbox:r.outbox.id});
        if(!this.current(r))return;
        if(!ack||ack.reason==="unavailable"){this.emit("receipt_wait");return;}
        if(!ack.ok||ack.round!==r.outbox.round){this.stop("send_uncertain");return;}
        r.round=ack.round;r.turns++;r.outbox=null;r.phase="main";r.lastPoll=0;r.leaseReady=true;r.queueAnchor=null;r.queueProof=null;r.queueStableAt=null;r.helperTrace=null;r.helperFailure=null;
        this.emit("waiting",{round:r.round,...(r.mode==="plan"?{steps:this.planProgress(r)}:{})});
      }catch{if(this.current(r))this.emit("receipt_wait");}finally{r.checking=false;}
    }
    planProgress(r,finished=false){return (r.planStages||[]).map((title,i)=>({title,status:finished||i<r.round-1?"completed":i===r.round-1?"in_progress":"pending"}));}
    editPlan(index,value){const r=this.run;if(r?.phase!=="plan_review"||!Number.isInteger(index)||index<0||index>=r.planStages.length||typeof value!=="string"||value.length>10000)return false;r.planStages[index]=value;return true;}
    removePlan(index){const r=this.run;if(r?.phase!=="plan_review"||r.checking||r.planStages.length<=1||!Number.isInteger(index)||index<0||index>=r.planStages.length)return false;r.planStages.splice(index,1);this.emit("plan_review",{planStages:r.planStages.slice()});return true;}
    async reviewPlan(r){
      if(!this.a.planCurrent?.(r)){this.stop("draft_present");return;}
      if(this.a.now()-r.lastPoll<1500)return;r.lastPoll=this.a.now();r.checking=true;
      try{
        const s=await this.a.request({op:"workflow_poll",route:r.route,run:r.id,round:r.round});
        if(!this.current(r))return;
        if(!s||s.reason==="unavailable")return;
        if(!s.ok){this.stop("unavailable");return;}
        r.helperTrace=s.helperTrace||null;
        if(s.stage==="failed"){r.helperFailure=s.detail||s.failure;this.stop(s.failure==="account_changed"?"judge_account_changed":"judge_failed");return;}
        if(r.phase==="planning"&&s.stage==="ready"){
          const stages=PlaJudgeProtocol.planStages(s.planStages);
          if(!stages){this.stop("judge_failed");return;}
          r.planStages=stages;r.phase="plan_review";r.judgeAt=0;this.emit("plan_review",{planStages:stages.slice(),steps:[]});
        }else if(r.phase==="planning"){const phase=helperPhase(s,"plan_generating");if(this.state.status!==phase)this.emit(phase);}
      }catch{}finally{r.checking=false;}
    }
    async confirmPlan(){
      const r=this.run;if(!r||r.phase!=="plan_review"||r.checking)return;
      const stages=PlaJudgeProtocol.planStages(r.planStages,1);
      if(!stages){this.emit("plan_invalid");return;}
      if(!this.a.planCurrent?.(r)){this.stop("draft_present");return;}
      if(r.queueAnchor){
        r.planStages=stages;r.phase="plan_queued";r.queueProof=null;r.queueStableAt=null;r.lastPoll=0;
        this.emit("plan_queued",{planStages:null,steps:this.planProgress(r).map(s=>({...s,status:"pending"}))});return;
      }
      await this.deliverPlan(r,stages);
    }
    queueMatches(r,evidence){
      const p=r.queueProof,same=this.a.sameMessage||((a,b)=>a===b);
      return !!p&&evidence?.state==="settled"&&same(p.user,evidence.user)&&same(p.assistant,evidence.assistant)&&p.activity===evidence.activity&&p.text===evidence.text&&p.terminal===evidence.terminal;
    }
    queueReady(r){
      return this.current(r)&&!this.expired(r)&&Number.isFinite(r.queueStableAt)&&this.a.now()-r.queueStableAt>=(r.queueProof?.terminal==="idle_edge"?idleSettleMs:settleMs)&&this.a.telemetry()!=="busy"&&this.queueMatches(r,this.a.planQueueBoundary?.(r));
    }
    observeQueue(){
      const r=this.run;
      if(r?.queueProof&&["plan_queued","plan_sending"].includes(r.phase)&&
        (!this.queueMatches(r,this.a.planQueueBoundary?.(r))||this.a.telemetry()==="busy")){
        r.queueProof=null;r.queueStableAt=null;
      }
    }
    async tickQueuedPlan(r){
      if(!this.a.planCurrent?.(r)){this.stop("draft_present");return;}
      const now=this.a.now();
      if(now-r.lastPoll<1500)return;
      r.lastPoll=now;r.checking=true;
      try{
        const s=await this.a.request({op:"workflow_poll",route:r.route,run:r.id,round:r.round});
        if(!this.current(r))return;
        if(!s||s.reason==="unavailable")return;
        if(!s.ok||s.stage!=="ready"){this.stop("unavailable");return;}
        const e=this.a.planQueueBoundary?.(r);
        if(e?.state==="unsafe"){this.stop("native_changed");return;}
        if(e?.state!=="settled"||this.a.telemetry()==="busy"){
          r.queueProof=null;r.queueStableAt=null;
          if(this.state.status!=="plan_queued")this.emit("plan_queued");return;
        }
        if(!this.queueMatches(r,e)){
          r.queueProof=e;r.queueStableAt=now;this.emit("plan_queue_settling");return;
        }
        if(now-r.queueStableAt<(e.terminal==="idle_edge"?idleSettleMs:settleMs))return;
        const baseline=this.a.capture(true);
        if(!baseline||baseline.initial!==r.objective||!this.a.planCurrent?.(r)||!this.queueReady(r))return;
        r.baseline=baseline;
        await this.deliverPlan(r,r.planStages);
      }catch{if(this.current(r))this.emit("transport_wait");}finally{r.checking=false;}
    }
    async deliverPlan(r,stages){
      r.checking=true;
      try{
        const base={route:r.route,run:r.id,round:r.round};
        const prepared=await this.a.request({op:"workflow_plan_commit",...base,objective:r.objective,stages});
        if(!this.current(r))return;
        if(!prepared?.ok||prepared.round!==1||!PlaJudgeProtocol.hex(prepared.outbox)||prepared.text!==PlaJudgeProtocol.planOpening(stages)){this.stop("send_uncertain");return;}
        if(!this.a.planCurrent?.(r)||r.queueAnchor&&!this.queueReady(r)){this.stop("draft_present");return;}
        r.planStages=stages;r.phase="plan_sending";r.outbox={id:prepared.outbox,round:1};let authorized=false;
        this.emit("plan_sending",{planStages:null,steps:this.planProgress(r)});
        const sent=await this.a.submit(prepared.text,r.baseline,()=>this.current(r)&&!this.expired(r)&&(!r.queueAnchor||!!r.queueProof),{allowNonempty:true,...(r.queueAnchor?{ready:()=>this.queueReady(r)}:{}),authorize:async()=>{
          if(r.queueAnchor&&!this.queueReady(r))return false;
          const permit=await this.a.request({op:"workflow_send",...base,outbox:r.outbox.id}).catch(()=>null);
          authorized=permit?.ok===true;return authorized&&this.current(r)&&!this.expired(r)&&(!r.queueAnchor||this.queueReady(r));
        }});
        if(!this.current(r))return;
        if(!sent||!authorized){this.stop("send_uncertain");return;}
        r.expected=r.objective+prepared.text;r.judgeInstruction=r.expected;r.phase="receipt";r.sentAt=this.a.now();this.emit("receipt_wait");
        await this.confirmAutomatic(r);
      }catch{if(this.current(r))this.stop("unavailable");}finally{r.checking=false;}
    }
    // Stale DOM, navigation and any unknown native state are never
    // treated as permission to send again.
    observe(){
      const r=this.run;if(!r||!r.sentAt||r.phase==="human_pending")return null;
      if(!this.current(r)){this.stop("navigation");return null;}
      const evidence=this.a.observe(r.baseline,r.expected);
      r.observation=evidence.reason||evidence.state;
      r.lastTerminal=evidence.state==="settled";
      r.readiness=evidence.readiness||{witnessed:!!(evidence.witnessed||r.baseline.lifecycle?.sawStop),idleVoice:false,action:false};
      if(evidence.state==="unsafe"){this.stop("native_changed");return null;}
      // A resumed native generation or tool approval invalidates an already
      // archived source. Never let a helper's stale answer authorize a send.
      if(r.phase==="judge"&&["generating","tool_busy"].includes(evidence.state)){this.stop("generation_resumed");return null;}
      if(evidence.accepted)r.accepted=true;
      if(r.mode!=="plan"&&evidence.assistant&&this.a.progress&&this.a.now()-(r.progressAt||0)>=750){
        r.progressAt=this.a.now();r.progressChars=this.a.progress(evidence);
      }
      if(evidence.state!=="settled"){
        r.stable=0;
        r.stableText=null;
        r.stableEvidence=null;
        if(r.phase==="main"){
          const next=evidence.state==="generating"&&evidence.accepted?"streaming":evidence.state==="tool_busy"?"local_busy":evidence.reason==="terminal_missing"?"ending":evidence.reason==="composer_not_ready"?"composer_wait":evidence.reason==="assistant_not_new"?"assistant_wait":evidence.reason==="page_error"?"page_wait":evidence.reason==="user_not_confirmed"&&r.accepted?"receipt_wait":"waiting";
          if(["waiting","streaming","settling","idle_settling","reply_wait","local_busy","ending","composer_wait","assistant_wait","page_wait","receipt_wait"].includes(this.state.status)&&this.state.status!==next)this.emit(next);
        }
      }
      return evidence;
    }
    sourceMatches(r,evidence){
      const same=this.a.sameMessage||((a,b)=>a===b);
      if(!r.source||evidence?.state!=="settled"||!same(evidence.user,r.source.user)||!same(evidence.assistant,r.source.assistant)||(evidence.activity||"")!==r.source.activity)return false;
      if(r.source.terminal!=="idle_edge"&&evidence.terminal==="idle_edge")return false;
      const output=this.a.reply(evidence);return !!output&&!output.clipped&&output.text===r.source.text;
    }
    async tick(){
      const r=this.run;if(!r)return;
      if(!this.current(r)){this.stop("navigation");return;}
      if(this.expired(r)){this.stop(this.timeoutReason(r));return;}
      if(r.checking)return;
      if(["planning","plan_review"].includes(r.phase)){await this.reviewPlan(r);return;}
      if(r.phase==="plan_queued"){await this.tickQueuedPlan(r);return;}
      if(r.phase==="human_pending"){await this.confirmHuman(r);return;}
      if(r.phase==="receipt"){await this.confirmAutomatic(r);return;}
      if(r.phase==="paused"){
        if(this.a.now()-r.lastPoll<1500)return;r.lastPoll=this.a.now();r.checking=true;
        try{const s=await this.a.request({op:"workflow_poll",route:r.route,run:r.id,round:r.round});if(this.current(r)&&s&&!s.ok&&s.reason!=="unavailable")this.stop("unavailable");}catch{}finally{r.checking=false;}return;
      }
      if(!r.sentAt)return;
      const evidence=this.observe();if(!evidence||!this.current(r))return;
      const now=this.a.now();
      if(!r.accepted&&now-r.sentAt>30000){this.stop("send_uncertain");return;}
      if(now-r.lastPoll<1500)return;
      r.lastPoll=now;r.checking=true;
      try{
        const base={route:r.route,run:r.id,round:r.round};
        let status;
        // Polling is read-only. A sleeping/replaced worker may interrupt its
        // response, which is not evidence that the user's run was revoked.
        // Never apply this retry rule to a spent advance or native send.
        try{status=await this.a.request({op:"workflow_poll",...base});}catch{
          if(this.current(r)&&this.state.status!=="transport_wait")this.emit("transport_wait");return;
        }
        if(!this.current(r))return;
        if(!status||status.reason==="unavailable"){
          if(this.state.status!=="transport_wait")this.emit("transport_wait");return;
        }
        if(!status?.ok){this.stop("unavailable");return;}
        r.helperTrace=status.helperTrace||null;
        if(status.obligation)r.obligation=status.obligation;
        if(status.stage==="failed")r.helperFailure=status.detail||status.failure||null;
        if(this.state.status==="transport_wait")this.emit(r.phase==="judge"?"judge_waiting":"waiting");
        if(this.expired(r)){this.stop(this.timeoutReason(r));return;}
        // Report an actual helper failure even if the original DOM is
        // temporarily remounting. Never conceal it behind the main timeout.
        if(r.phase==="judge"&&status.stage==="failed"){r.helperFailure=status.detail||status.failure||null;if(status.failure==="account_changed"){this.stop("judge_account_changed");return;}const reason=status.failure==="send_unconfirmed"?"judge_send_unconfirmed":status.failure==="timeout"?"judge_timeout":"judge_failed";if(r.mode==="goal")this.hold(r,reason);else this.stop(reason);return;}
        const native=this.observe();if(!native||!this.current(r))return;
        if(native.state!=="settled")return;
        if(r.phase==="main"){
          const output=this.a.reply(native);
          if(!output||!output.text.trim()){r.stable=0;if(this.state.status!=="reply_wait")this.emit("reply_wait");return;}
          const stableText=output?.text||"";
          const prior=r.stableEvidence;
          if(!r.stable||r.stableText!==stableText||prior?.user!==native.user||prior?.assistant!==native.assistant||prior?.activity!==native.activity||prior?.terminal!==native.terminal){r.stable=this.a.now();r.stableText=stableText;r.stableEvidence=native;this.emit(native.terminal==="idle_edge"?"idle_settling":"settling");return;}
          if(this.a.now()-r.stable<(native.terminal==="idle_edge"?idleSettleMs:settleMs))return;
          const telemetry=this.a.telemetry();
          if(telemetry==="busy"){r.stable=0;this.emit("local_busy");return;}
          if(r.round>=maxRounds&&r.mode==="loop"){this.stop("limit");return;}
          if(output.clipped){this.stop("context_limit");return;}
          // Only accepted new task rounds. The prior Goal reference is a
          // separate immutable snapshot, never a new verified round.
          r.source={user:native.user,assistant:native.assistant,text:output.text,activity:native.activity||"",terminal:native.terminal||"action"};
          const entry={round:r.round,origin:r.origin,instruction:r.judgeInstruction,response:output.text,telemetry:telemetry==="idle"?"idle":"unknown"};
          if(r.history.length!==r.round-1){this.stop("native_changed");return;}
          r.history.push(entry);
          r.phase="judge";r.judgeAt=this.a.now();
          this.emit("context_ready",{contextRounds:r.history.length});
          if(r.mode==="plan"){
            const checkpoint=await this.a.request({op:"workflow_checkpoint",...base});
            if(!this.current(r))return;
            if(!checkpoint?.ok){this.stop("unavailable");return;}
            if(checkpoint.complete){this.emit("plan_finished",{steps:this.planProgress(r,true)});this.stop("plan_finished");return;}
            this.emit("plan_checkpoint",{steps:this.planProgress(r)});return;
          }
          const result=await this.a.request({op:"workflow_judge",...base,objective:r.objective,historyReference:r.reference,savedObjective:r.savedObjective,rounds:r.history.slice()});
          if(!this.current(r))return;
          if(result?.reason==="loop_evidence_missing"){this.stop("loop_evidence_missing");return;}
          if(!result?.ok){if(r.mode==="goal"&&result?.reason!=="context_limit")this.hold(r,"judge_failed");else this.stop(result?.reason==="context_limit"?"context_limit":"judge_failed");return;}
          if(Number.isFinite(result.helperStarted)&&result.helperStarted>=r.judgeAt&&result.helperStarted<=this.a.now())r.judgeAt=result.helperStarted;
          this.emit("judge_waiting",{omittedRounds:result.omittedRounds||0});return;
        }
        if(!this.sourceMatches(r,native)){this.stop("native_changed");return;}
        if(status.stage!=="ready"){
          const phase=r.obligation?.status==="verifying"?"finish_review":helperPhase(status);
          if(this.state.status!==phase)this.emit(phase);
          return;
        }
        if(this.a.telemetry()==="busy"){if(this.state.status!=="local_busy")this.emit("local_busy");return;}
        if(["goal","loop"].includes(r.mode)&&this.a.userDraft?.()){if(this.state.status!=="human_wait")this.emit("human_wait");return;}
        if(r.mode==="loop"&&status.action==="retry"){
          const retried=await this.a.request({op:"workflow_retry",...base,objective:r.objective,historyReference:r.reference,savedObjective:r.savedObjective,rounds:r.history.slice()});
          if(!this.current(r))return;
          if(!retried?.ok){this.stop("judge_failed");return;}
          this.emit("loop_retry");return;
        }
        if(status.action==="verify"){
          this.emit("finish_review");
          let verified;
          try{verified=await this.a.request({op:"workflow_verify",...base,objective:r.objective,historyReference:r.reference,savedObjective:r.savedObjective,rounds:r.history.slice()});}catch{return;}
          if(!this.current(r))return;
          if(!verified?.ok){if(verified?.reason==="not_ready"||verified?.reason==="unavailable")return;this.hold(r,verified?.reason==="context_limit"?"context_limit":"judge_failed");}
          return;
        }
        if(status.action==="complete"){
          let done;
          try{done=await this.a.request({op:"workflow_complete",...base});}catch{return;}
          if(!this.current(r))return;
          if(done?.ok&&!this.expired(r)&&this.sourceMatches(r,this.observe())&&this.a.telemetry()!=="busy"&&!this.a.userDraft?.())this.stop("complete");
          else if(done&&!done.ok&&done.reason!=="not_ready"&&done.reason!=="unavailable"){if(done.reason==="finish_unresolved"){r.helperFailure="finish_unresolved";this.hold(r,"finish_unresolved");}else this.hold(r,"judge_failed");}
          return;
        }
        if(status.action==="blocked"){r.helperFailure=status.detail||null;if(status.detail==="repeated_answer"&&r.mode==="goal")this.hold(r,"repeat_pause");else if(r.mode==="goal")this.hold(r,status.detail==="finish_unresolved"?"finish_unresolved":"blocked");else this.stop(status.detail==="loop_stop_refused"?"loop_stop_refused":"blocked");return;}
        if(status.action==="continue"&&(r.round>=maxRounds||r.turns>=maxRounds)){this.stop("limit");return;}
        if(status.action!=="continue"||this.a.telemetry()==="busy"){if(status.action!=="continue")this.stop("judge_failed");return;}
        const baseline=this.a.capture(false);
        if(!baseline){
          if(this.a.waitCapture?.()){if(this.state.status!=="composer_wait")this.emit("composer_wait");return;}
          this.stop("draft_present");return;
        }
        // A lost prepare response can safely be fetched again: no click
        // authority was returned. A granted send permit can never be replayed.
        let advanced;
        try{advanced=await this.a.request({op:"workflow_advance",...base});}catch{if(this.current(r))this.emit("transport_wait");return;}
        if(!this.current(r))return;
        if(this.expired(r)){this.stop(this.timeoutReason(r));return;}
        if(!advanced||advanced.reason==="unavailable"){this.emit("transport_wait");return;}
        // A refused preparation has not delivered click authority. The exact
        // live source, native draft and prepared outbox must pass again on a
        // later poll. Never retry workflow_send or an uncertain native click.
        if(!advanced.ok&&advanced.reason==="not_ready"&&status.outbox!=="sending"){this.emit(this.a.userDraft?.()?"human_wait":"judge_source_wait");return;}
        if(!advanced.ok||advanced.round!==r.round+1||!PlaJudgeProtocol.hex(advanced.outbox)||typeof advanced.text!=="string"||!advanced.text.trim()){if(r.mode==="goal"&&advanced?.reason==="not_ready"&&this.a.userDraft?.()){this.emit("human_wait");return;}this.stop("unavailable");return;}
        const again=this.observe();
        if(!this.sourceMatches(r,again)||this.a.telemetry()==="busy"||r.mode==="goal"&&this.a.userDraft?.()){if(r.mode==="goal"&&(again?.reason==="composer_not_ready"||this.a.userDraft?.()))this.emit("human_wait");else if(this.a.telemetry()==="busy")this.emit("local_busy");else this.stop("native_changed");return;}
        const text=advanced.text;
        // DOM mutations while inserting/sending the next turn are not a
        // change to the already accepted previous reply.
        r.phase="sending";r.outbox={id:advanced.outbox,round:advanced.round};let authorized=false;
        const sent=await this.a.submit(text,baseline,()=>this.current(r)&&!this.expired(r),{authorize:async()=>{
          if(!this.current(r)||this.expired(r))return false;
          try{const permit=await this.a.request({op:"workflow_send",...base,outbox:r.outbox.id});authorized=permit?.ok===true;return authorized&&this.current(r)&&!this.expired(r);}catch{return false;}
        }});
        if(!this.current(r))return;
        if(!sent||!authorized){if(r.mode==="goal"&&this.a.edited?.(baseline))this.hold(r,"human_wait");else this.stop("send_uncertain");return;}
        r.origin="automatic";r.baseline=baseline;r.expected=text;r.judgeInstruction=advanced.instruction||text;
        if(r.mode==="loop"&&PlaJudgeProtocol.hex(advanced.proofToken))r.loopProofTokens=[...(r.loopProofTokens||[]),advanced.proofToken].slice(-8);
        r.phase="receipt";r.judgeAt=0;r.source=null;r.stable=0;r.stableText=null;r.stableEvidence=null;r.accepted=false;r.sentAt=this.a.now();r.lastPoll=0;r.progressAt=0;r.progressChars=0;r.observation="waiting";r.lastTerminal=false;r.readiness=null;
        this.emit("receipt_wait");
        await this.confirmAutomatic(r);
      }catch{if(this.run===r)this.stop("unavailable");}
      finally{r.checking=false;}
    }
  }
  globalThis.PlaWindowWorkflow=WindowWorkflow;
  globalThis.PlaTaskTime={elapsedSeconds,formatElapsed,NativeTaskClock};
  if(typeof module!=="undefined")module.exports={WindowWorkflow,opening,elapsedSeconds,formatElapsed,NativeTaskClock};
})();
