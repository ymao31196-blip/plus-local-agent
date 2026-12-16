// PLA browser workflow controller. No chat transcript, private API, or tool
// execution. The model reports bounded state through the existing MCP broker.
(() => {
  const maxRounds=8, maxDuration=30*60*1000, turnTimeout=10*60*1000;
  const settleMs=8000, startTimeout=30000;
  const random=()=>Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,"0")).join("");
  const hash=async token=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(token))),n=>n.toString(16).padStart(2,"0")).join("");
  function modePrompt(mode,token,first){
    const action=mode==="plan"?"先制定简明可验证的计划，尽可能在本轮依序执行；在工作期间更新步骤。不得自动续轮。":mode==="goal"?"围绕用户最初的明确目标推进，执行并验证；只有确认目标已实际达成才报告 complete，尚有明确可执行的剩余工作则报告 continue。": "执行原目标的下一批有意义的工作，验证结果并继续迭代；每轮仅在仍有安全、明确的下一步时报告 continue。";
    return `${first?"\n\n":"继续当前用户任务，不改变原目标、授权或验收标准。\n\n"}[PLA ${mode.toUpperCase()} 工作流，本轮用户已启用]\n${action}\n${first?"先用 PLA capability_describe 查询 runtime.browser_mode_report 的参数；":"复用已确认的 runtime.browser_mode_report 参数；"}使用 capability_invoke 调用该能力，arguments 中 turn 必须为 ${token}，mode 为 ${mode}。steps 是最多12条简明、非敏感的 {title,status}，状态 pending/in_progress/completed，最多一项 in_progress。可按工作进度报告 decision=progress。最后在完成实际工作和验证之后报告一次 decision=${mode==="plan"?"complete":mode==="goal"?"complete 或 continue":"continue"}；若需用户输入、权限确认、无法安全推进或结果不确定，则报告 blocked 并说明原因。仅报告状态，不把报告当作执行成功、权限或验收证据。不要虚构证据，不要绕过任何权限，不要要求浏览器续发任意文本。报告后正常结束本轮，不再执行其他任务。`;
  }

  class ModeEngine {
    constructor(adapter){this.a=adapter;this.run=null;this.state={status:"idle",round:0,steps:[]};}
    emit(status,extra={}){this.state={...this.state,status,...extra};this.a.render(this.state);}
    current(r){return this.run===r&&this.a.current(r.path);}
    expired(r){return this.a.now()-r.start>=maxDuration||!!r.sentAt&&this.a.now()-r.sentAt>=turnTimeout;}
    reset(){this.stop("stopped");this.state={status:"idle",round:0,steps:[]};this.a.render(this.state);}
    stop(reason="stopped"){
      const r=this.run;if(!r)return;
      this.run=null;this.emit(reason);
      if(r.route)this.a.request({op:"mode_stop",route:r.route,run:r.id}).catch(()=>{});
    }
    async start(mode,path){
      if(this.run||!['plan','goal','loop'].includes(mode))return;
      const baseline=this.a.capture(true);
      if(!baseline){this.emit("draft_required",{round:0,steps:[]});return;}
      const r={mode,path,id:random(),token:random(),start:this.a.now(),round:1,checking:true,baseline,seen:false,stable:0,noReportSince:0,sentAt:0,lastPoll:0};
      this.run=r;this.emit("starting",{round:1,steps:[]});
      try{
        r.route=await this.a.route(path);r.turn=await hash(r.token);
        if(!this.current(r)||!r.route){if(this.run===r)this.stop("navigation");return;}
        const result=await this.a.request({op:"mode_start",route:r.route,run:r.id,turn:r.turn,mode});
        // A stop/navigation may have happened while the lease was reserved.
        if(!this.current(r)){this.a.request({op:"mode_stop",route:r.route,run:r.id}).catch(()=>{});if(this.run===r)this.stop("navigation");return;}
        if(this.expired(r)){this.stop("limit");return;}
        if(!result?.ok){this.stop(result?.reason==="occupied"?"occupied":"not_ready");return;}
        const submitted=await this.a.submit(modePrompt(mode,r.token,true),baseline,true);
        if(!this.current(r))return;
        if(!submitted){this.stop("send_uncertain");return;}
        r.sentAt=this.a.now();r.checking=false;this.emit("waiting");this.observe();
      }catch{if(this.run===r)this.stop("unavailable");}
    }
    observe(){
      const r=this.run;if(!r||!r.sentAt)return;
      if(!this.current(r)){this.stop("navigation");return;}
      const native=this.a.observe(r.baseline);
      if(native==="generating"){r.seen=true;r.stable=0;r.noReportSince=0;if(this.state.status==="settling")this.emit("waiting");}
      else if(native==="unsafe"){this.stop("native_changed");}
      else if(native!=="settled"){r.stable=0;r.noReportSince=0;}
    }
    async tick(){
      const r=this.run;if(!r)return;
      const now=this.a.now();
      if(!this.current(r)){this.stop("navigation");return;}
      if(this.expired(r)){this.stop("limit");return;}
      if(r.checking||!r.sentAt)return;
      this.observe();if(!this.current(r))return;
      if(!r.seen&&now-r.sentAt>=startTimeout){this.stop("send_uncertain");return;}
      if(now-r.lastPoll<1500)return;
      r.lastPoll=now;r.checking=true;
      try{
        const data=await this.a.request({op:"mode_poll",route:r.route,run:r.id,turn:r.turn});
        if(!this.current(r))return;
        if(this.expired(r)){this.stop("limit");return;}
        if(!data?.ok||data.round!==r.round){this.stop("unavailable");return;}
        if(data.report)this.emit(this.state.status,{steps:data.report.steps});
        const native=this.a.observe(r.baseline);
        if(native==="unsafe"){this.stop("native_changed");return;}
        if(native==="generating"){r.seen=true;r.stable=0;r.noReportSince=0;return;}
        if(r.seen&&native==="settled"&&data.idle&&(!data.report||data.report.decision==="progress")){
          if(!r.noReportSince)r.noReportSince=this.a.now();
          if(this.a.now()-r.noReportSince>=30000){this.stop("missing_report");return;}
        }else r.noReportSince=0;
        if(!r.seen||native!=="settled"||!data.report||data.report.decision==="progress"||!data.idle){r.stable=0;return;}
        if(!r.stable){r.stable=this.a.now();this.emit("settling");return;}
        if(this.a.now()-r.stable<settleMs)return;
        if(data.report.decision==="complete"){this.stop("complete");return;}
        if(data.report.decision==="blocked"){this.stop("blocked");return;}
        if(data.report.decision!=="continue"||r.mode==="plan"){this.stop("unavailable");return;}
        if(r.round>=maxRounds){this.stop("limit");return;}
        const baseline=this.a.capture(false);
        if(!baseline){this.stop("draft_present");return;}
        const token=random(), next=await hash(token);
        if(!this.current(r))return;
        // Re-read the real Native Host report and spend the preceding token
        // before attempting a single native submit. No retry on uncertain ack.
        const advanced=await this.a.request({op:"mode_advance",route:r.route,run:r.id,turn:r.turn,next});
        if(!this.current(r))return;
        if(this.expired(r)){this.stop("limit");return;}
        if(!advanced?.ok||advanced.round!==r.round+1){this.stop("unavailable");return;}
        if(this.a.observe(r.baseline)!=="settled"){this.stop("send_uncertain");return;}
        const submitted=await this.a.submit(modePrompt(r.mode,token,false),baseline,false);
        if(!this.current(r))return;
        if(!submitted){this.stop("send_uncertain");return;}
        r.token=token;r.turn=next;r.round++;r.baseline=baseline;r.seen=false;r.stable=0;r.noReportSince=0;r.sentAt=this.a.now();r.lastPoll=0;
        this.emit("waiting",{round:r.round});this.observe();
      }catch{if(this.run===r)this.stop("unavailable");}
      finally{r.checking=false;}
    }
  }
  globalThis.PlaModeEngine=ModeEngine;
  if(typeof module!=="undefined")module.exports={ModeEngine,modePrompt};
})();
