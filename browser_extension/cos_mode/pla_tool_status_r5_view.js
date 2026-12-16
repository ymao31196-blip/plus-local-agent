  // The two buttons have independent actions; the right one always unfolds locally.
  const monitorRow=document.createElement("div");monitorRow.className="monitor-row";
  const activityToggle=document.createElement("button");activityToggle.type="button";activityToggle.className="activity-toggle";
  activityToggle.setAttribute("aria-expanded","false");activityToggle.setAttribute("aria-controls","pla-status-activity");
  const activitySummary=span("activity-summary"),activityName=span("activity-name"),activityState=span("activity-state"),activityCounts=span("activity-counts");
  activitySummary.append(activityName,activityState,activityCounts);
  const activityArrow=span("arrow","›");activityToggle.append(activitySummary,activityArrow);monitorRow.append(button,activityToggle);
  const activityDetails=document.createElement("div");activityDetails.className="activity-details";activityDetails.id="pla-status-activity";activityDetails.hidden=true;
  activityDetails.setAttribute("role","region");activityDetails.setAttribute("aria-label","当前聊天工具与模式状态");
  const modeDetails=document.createElement("details"),modeHead=document.createElement("summary");modeHead.textContent="模式状态";
  const modeBody=document.createElement("div");modeBody.className="pla-mode-stage-body";modeDetails.append(modeHead,modeBody);
  const toolDetails=document.createElement("details"),toolHead=document.createElement("summary");toolHead.textContent="工具调用记录";
  const activityBody=document.createElement("div");activityBody.className="clf-stream pla-status-activity-body";toolDetails.append(toolHead,activityBody);
  activityDetails.append(modeDetails,toolDetails);
  let activityRoute=null,activitySignature="",modeSignature="",activityKind=null,modeHistory=[],lastModeKey="";
  function setActivityExpanded(expanded){
    activityDetails.hidden=!expanded;activityToggle.setAttribute("aria-expanded",String(expanded));
    activityArrow.textContent=expanded?"⌄":"›";
  }
  function resetToolStatus(){
    activityRoute=null;activitySignature=modeSignature=lastModeKey="";activityKind=null;modeHistory=[];
    globalThis.PLA_COS_STAGE_STATUS?.claim(null,null,null);
    setActivityExpanded(false);modeDetails.open=false;toolDetails.open=false;
    activityBody.replaceChildren();modeBody.replaceChildren();
    activityName.textContent="等待工具调用";activityState.textContent=activityCounts.textContent="";
    activityState.removeAttribute("data-returned");
    activityToggle.title="查看当前聊天状态";activityToggle.setAttribute("aria-label",activityToggle.title);
  }
  function toolStatusSnapshot(){
    const port=globalThis.PLA_COS_TOOL_STATUS,stagePort=globalThis.PLA_COS_STAGE_STATUS,here=active?routeId(location.pathname):null;
    try{return {port,stagePort,here,data:here?port?.read(here):null,status:here?stagePort?.read(here):null};}
    catch{return {port,stagePort,here,data:null,status:null};}
  }
  function modeLabel(stage){
    return stage.kind==="compact"?"Compact":stage.kind==="wait"?"原生等待":stage.mode;
  }
  function renderModeDetails(stage){
    const signature=JSON.stringify([stage,modeHistory]);
    if(modeSignature===signature)return;
    modeSignature=signature;
    const nodes=[];
    if(stage){
      nodes.push(span("pla-stage-title",stage.stage));
      if(stage.detail)nodes.push(span("pla-stage-detail",stage.detail));
      if(stage.steps.length){
        const steps=document.createElement("ol");steps.className="pla-stage-steps";
        stage.steps.forEach((name,i)=>{const li=document.createElement("li");li.textContent=name;li.dataset.state=i<stage.at||i===stage.at&&stage.done?"past":i===stage.at?"current":"future";steps.append(li);});
        nodes.push(steps);
      }
      if(stage.body){const text=document.createElement("pre");text.className="pla-stage-draft";text.textContent=stage.body;nodes.push(span("pla-stage-detail","辅助会话输出 / 待发送内容（不代表已发送）"),text);}
    }else nodes.push(span("pla-stage-detail","当前没有可确认的模式阶段。"));
    if(modeHistory.length){const history=document.createElement("ol");history.className="pla-stage-history";for(const item of modeHistory.slice().reverse()){const li=document.createElement("li");li.textContent=item;history.append(li);}nodes.push(span("pla-stage-detail","本页已观察到的阶段（非发送回执）"),history);}
    modeBody.replaceChildren(...nodes);
  }
  function renderToolStatus(){
    const {port,stagePort,here,data,status}=toolStatusSnapshot();
    if(activityRoute!==here){resetToolStatus();activityRoute=here;}
    const stage=status?.stage||null;
    const kind=stage&&!status.native?"mode":"tools";
    if(stage){const key=JSON.stringify([stage.kind,stage.stage,stage.at]);if(key!==lastModeKey){modeHistory.push(modeLabel(stage)+" · "+stage.stage);modeHistory=modeHistory.slice(-20);lastModeKey=key;}}
    else lastModeKey="";
    if(activityKind!==kind){activityKind=kind;modeDetails.open=kind==="mode";toolDetails.open=kind==="tools";}
    const call=data?.latest;
    const signature=JSON.stringify([kind,stage?.stage,data,metrics.dataset.active==="true"?metrics.textContent:""]);
    if(activitySignature!==signature){
      activitySignature=signature;activityState.removeAttribute("data-returned");
      if(kind==="mode"){
        activityName.textContent=modeLabel(stage)+" · "+stage.stage;activityState.textContent=stage.kind==="goal-error"?"已暂停":stage.kind==="goal-done"?"目标已达成":"";
        activityCounts.textContent=data?.count?"工具 "+data.count+" 次":"";
      }else if(call){
        activityName.textContent=(call.source==="pla"?"PLA":"CoS")+" · "+call.tool;
        activityState.textContent=call.answered?"已回传":"未确认回传";activityState.dataset.returned=String(call.answered);
        activityCounts.textContent=["共 "+data.count+" 次",metrics.dataset.active==="true"?metrics.textContent:""].filter(Boolean).join(" · ");
      }else{
        activityName.textContent=metrics.dataset.active==="true"?metrics.textContent:(here?"等待工具调用":"尚无会话");
        activityState.textContent=activityCounts.textContent="";
      }
      activityToggle.title=[activityName.textContent,activityState.textContent,activityCounts.textContent,"点击查看工具与模式详情"].filter(Boolean).join(" · ");
      activityToggle.setAttribute("aria-label",activityToggle.title);
    }
    // Project the actual stage even during native generation, where the compact
    // summary continues to prioritise recent tool calls.
    renderModeDetails(stage);
    modeHead.textContent=stage?"模式状态 · "+modeLabel(stage):"模式状态";
    toolHead.textContent="工具调用记录"+(data?.count?" · "+data.count+" 次":"");
    if(!activityDetails.hidden){
      if(!data?.count||!port?.render(here,activityBody)){
        if(activityBody.dataset.empty!=="1"||!activityBody.childElementCount){activityBody.replaceChildren(span("pla-stage-detail",here?"尚未观察到已核验的工具调用。":"当前没有可识别的聊天。"));activityBody.dataset.empty="1";}
      }else delete activityBody.dataset.empty;
    }
    stagePort?.claim(here,host,stage?.kind||null);
  }
  activityToggle.addEventListener("click",event=>{
    if(!event.isTrusted)return;
    renderToolStatus();setActivityExpanded(activityDetails.hidden);renderToolStatus();scheduleLayout();
  });
