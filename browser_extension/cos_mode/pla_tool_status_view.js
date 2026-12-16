  // Keep the original runtime/side-panel button. A sibling button owns the
  // right-hand tool summary, without nested interactive controls.
  const monitorRow=document.createElement("div");monitorRow.className="monitor-row";
  const activityToggle=document.createElement("button");activityToggle.type="button";activityToggle.className="activity-toggle";
  activityToggle.setAttribute("aria-label","查看工具调用");
  activityToggle.setAttribute("aria-expanded","false");
  activityToggle.setAttribute("aria-controls","pla-status-activity");
  const activitySummary=span("activity-summary"),activityName=span("activity-name"),activityState=span("activity-state"),activityCounts=span("activity-counts");
  activitySummary.append(activityName,activityState,activityCounts);activitySummary.hidden=true;
  const activityFallback=span("activity-fallback");metrics.textContent="等待工具调用";activityFallback.append(latest,metrics);
  const activityArrow=span("arrow","›");activityToggle.append(activitySummary,activityFallback,activityArrow);
  monitorRow.append(button,activityToggle);
  const activityDetails=document.createElement("div");activityDetails.className="activity-details";activityDetails.id="pla-status-activity";activityDetails.hidden=true;
  activityDetails.setAttribute("role","region");activityDetails.setAttribute("aria-label","当前会话工具调用");
  const activityBody=document.createElement("div");activityBody.className="clf-stream pla-status-activity-body";activityDetails.append(activityBody);
  let activityRoute=null,activitySignature="";
  function setActivityExpanded(expanded){
    activityDetails.hidden=!expanded;activityToggle.setAttribute("aria-expanded",String(expanded));
    activityArrow.textContent=expanded?"⌄":"›";
  }
  function resetToolStatus(){
    activityRoute=null;activitySignature="";
    if(activitySummary.hidden&&activityDetails.hidden&&!activityBody.childElementCount)return;
    setActivityExpanded(false);activitySummary.hidden=true;activityFallback.hidden=false;
    activityName.textContent=activityState.textContent=activityCounts.textContent="";activityState.removeAttribute("data-returned");
    activityBody.replaceChildren();activityToggle.title="打开 PLA 详情";activityToggle.setAttribute("aria-label",activityToggle.title);
  }
  function toolStatusSnapshot(){
    const port=globalThis.PLA_COS_TOOL_STATUS,here=active?routeId(location.pathname):null;
    try{return {port,here,data:here?port?.read(here):null};}catch{return {port,here,data:null};}
  }
  function renderToolStatus(){
    const {port,here,data}=toolStatusSnapshot();
    if(activityRoute!==here){resetToolStatus();activityRoute=here;}
    if(!data?.count||!data.latest){resetToolStatus();return;}
    const call=data.latest;
    const signature=JSON.stringify([data,metrics.dataset.active==="true"?metrics.textContent:""]);
    if(activitySignature!==signature){
      activitySignature=signature;activitySummary.hidden=false;activityFallback.hidden=true;
      activityName.textContent=(call.source==="pla"?"PLA":"CoS")+" · "+call.tool;
      activityState.textContent=call.answered?"已回传":"未确认回传";activityState.dataset.returned=String(call.answered);
      activityCounts.textContent=["共 "+data.count+" 次",metrics.dataset.active==="true"?metrics.textContent:""].filter(Boolean).join(" · ");
      activityToggle.title=activityName.textContent+" · "+activityState.textContent+" · PLA "+data.counts.pla+" / CoS "+data.counts.cos+"；点击查看当前会话工具记录";
      activityToggle.setAttribute("aria-label",activityToggle.title);
    }
    if(!activityDetails.hidden&&!port.render(here,activityBody))setActivityExpanded(false);
  }
  activityToggle.addEventListener("click",async event=>{
    if(!event.isTrusted)return;
    const {here,data,port}=toolStatusSnapshot();
    if(!data?.count){await openPlaPanel(event);return;}
    if(activityRoute!==here){resetToolStatus();activityRoute=here;}
    if(activityDetails.hidden){
      if(port.render(here,activityBody))setActivityExpanded(true);
    }else setActivityExpanded(false);
    scheduleLayout();
  });
