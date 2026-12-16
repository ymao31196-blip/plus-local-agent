(() => {
  // Presentation and matched PLA monitoring only. CoS owns mode execution.
  if (globalThis.__plaCompanionEntry) return;
  globalThis.__plaCompanionEntry = true;
  const host = document.createElement("div");
  host.id = "pla-companion-entry";
  host.dataset.plaCompanion = "1";
  host.hidden = true;
  const root = host.attachShadow({mode:"closed"});
  const style = document.createElement("style");
  style.textContent = `
    :host{all:initial;display:block;box-sizing:border-box;min-width:0;flex:none;--surface:#fafafb;--text:#303342;--muted:#666d7a;--line:#dce0e7;--green:#247a60;--red:#b54b53;--amber:#a77432;--accent:#5265a2}
    /* Page-wide resets can override normal :host rules across the shadow
       boundary. Protect our own layout margin; keep native geometry checks. */
    :host([data-placement=flow]){position:relative;margin:0 auto 6px!important;align-self:center;justify-self:center}
    :host([data-placement=integrated]){display:block!important;position:relative!important;box-sizing:border-box!important;margin:8px auto 0!important;width:calc(100% - 32px)!important;align-self:center!important;flex:none!important;order:-2147483647!important}
    :host([hidden]),[hidden]{display:none!important}
    .shell{box-sizing:border-box;min-width:0;display:flex;flex-direction:column;font:500 13px/1.35 system-ui,sans-serif;background:var(--native-surface,var(--surface));color:var(--native-text,var(--text));border:1px solid var(--line);border-radius:12px;padding:0 12px}
    :host([data-placement=integrated]) .shell{background:transparent;border:0;border-radius:0;padding:0}
    .monitor{display:flex;flex-direction:column;align-items:stretch;gap:8px;font:inherit;white-space:nowrap;background:transparent;color:inherit;border:0;border-bottom:1px solid color-mix(in srgb,currentColor 12%,transparent);border-radius:0;padding:8px 0;cursor:pointer;text-align:left;width:100%;min-width:0;box-sizing:border-box}
    :host([data-placement=integrated]) .monitor{padding:4px 0 8px}
    :host([data-placement=integrated]) .scope,:host([data-placement=integrated]) .connection,:host([data-placement=integrated]) .metrics:not([data-active=true]),:host([data-placement=integrated]) .arrow{color:color-mix(in srgb,currentColor 72%,transparent)}
    button:focus-visible{outline:2px solid #647adc;outline-offset:3px}
    .header{display:flex;align-items:center;gap:7px;white-space:nowrap;flex-wrap:wrap;container-type:inline-size}
    .brand{font-weight:750;letter-spacing:.15px}.scope{font-size:10px;color:var(--muted)}
    .dot{width:7px;height:7px;border-radius:50%;background:#9298a4;flex:none}
    button[data-state=connected] .dot{background:var(--green)}
    button[data-state=runtime_unavailable] .dot,button[data-state=bridge_unavailable] .dot{background:var(--amber)}
    .connection{font-size:12px;color:var(--muted)}.metrics{margin-left:auto;color:var(--muted);font-variant-numeric:tabular-nums}
    .latest{display:flex;align-items:center;justify-content:center;gap:6px;flex:1 1 0;min-width:0;font-size:12px;color:inherit}
    .tool-prefix,.tool-time{opacity:.72;flex:none}
    .tool-name{font-weight:550;min-width:0;overflow:hidden;text-overflow:ellipsis}
    .tool-time{font-variant-numeric:tabular-nums}
    .tool-outcome{flex:none;font-weight:550;color:var(--muted)}
    .tool-outcome[data-outcome=success]{color:var(--green)}
    .tool-outcome[data-outcome=failed]{color:var(--red)}
    .tool-outcome[data-outcome=unknown]{color:var(--amber)}
    @container(max-width:680px){.tool-prefix{display:none}}
    @container(max-width:560px){.latest{order:2;flex-basis:100%;justify-content:flex-start}.tool-prefix{display:inline}}
    .metrics[data-active=true]{color:var(--accent);font-weight:650}.arrow{color:var(--muted);font-size:16px;line-height:1}
    :host([data-layout=brief]) .shell{padding:0 9px}
    :host([data-layout=brief]) .monitor{padding:6px 0;gap:4px}
    :host([data-layout=brief]) .header{gap:5px}
    .mode-row{display:flex;align-items:center;flex-wrap:wrap;gap:5px 8px;padding:6px 0 8px;min-width:0;color:inherit}
    .mode-row[hidden]{display:none!important}
    .mode-label{font-size:11px;font-weight:550;opacity:.72;white-space:nowrap}
    .mode-options{display:flex;align-items:center;gap:3px;flex-wrap:wrap;min-width:0}
    .mode-option{display:inline-flex;align-items:center;gap:5px;justify-content:center;padding:4px 8px;box-sizing:border-box;min-height:27px;white-space:nowrap;border:1px solid transparent;border-radius:7px;background:transparent;color:inherit;opacity:.76;font:500 12px/1.35 system-ui,sans-serif;cursor:pointer}
    .mode-option:hover{background:color-mix(in srgb,currentColor 7%,transparent);opacity:1}
    .mode-option[aria-checked=true]{opacity:1;color:inherit;font-weight:650;border-color:color-mix(in srgb,var(--accent) 50%,transparent);background:color-mix(in srgb,var(--accent) 13%,transparent)}
    .mode-option svg{width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
    .mode-option[aria-checked=true] svg{color:var(--accent)}
    .mode-preview{margin-left:0;border:1px solid color-mix(in srgb,currentColor 16%,transparent);border-radius:5px;padding:2px 5px;font-size:10px;opacity:.72;white-space:nowrap}
    .mode-preview[data-complete=true]{color:var(--green);border-color:color-mix(in srgb,var(--green) 40%,transparent);opacity:1;font-weight:650}
    /* Mode selector belongs to the left; all status and action controls live
       in this right region. Its layout is independent of which children exist,
       are visible, or change text. Future controls must be children here. */
    .mode-controls{display:flex;align-items:center;justify-content:flex-end;gap:5px 8px;flex:0 0 auto;min-width:0;max-width:100%;margin-inline-start:auto;flex-wrap:wrap;box-sizing:border-box}
    .mode-controls>*{box-sizing:border-box;min-inline-size:0;max-inline-size:100%;flex:0 1 auto;overflow-wrap:anywhere}
    .mode-controls>button{white-space:normal}
    .task-timer{flex:none;font-size:11px;font-variant-numeric:tabular-nums;white-space:nowrap;opacity:.72;min-width:6.1em;text-align:right}
    .task-timer[data-running=true]{opacity:1;color:var(--accent);font-weight:600}
    .mode-action{font:600 11px/1.4 system-ui,sans-serif;color:inherit;background:color-mix(in srgb,var(--accent) 12%,transparent);border:1px solid color-mix(in srgb,var(--accent) 40%,transparent);border-radius:6px;padding:4px 7px;cursor:pointer;white-space:nowrap}
    .mode-action:disabled{opacity:.45;cursor:not-allowed}.mode-action[data-running=true]{color:var(--red);background:transparent;border-color:color-mix(in srgb,var(--red) 45%,transparent)}
    .mode-plan{font-size:12px;padding:0 0 6px;max-height:120px;overflow:auto}.mode-plan summary{cursor:pointer;opacity:.85}.mode-plan ol{padding-left:19px;margin:5px 0}.mode-plan li{padding:2px 0;overflow-wrap:anywhere}.mode-plan li[data-status=completed]{color:var(--muted)}.mode-plan li[data-status=in_progress]{color:var(--accent)}
    .mode-plan[data-review=true]{max-height:220px}.mode-plan textarea{box-sizing:border-box;display:block;width:100%;min-height:58px;resize:vertical;font:inherit;color:inherit;background:transparent;border:1px solid var(--line);border-radius:5px;padding:5px}
    :host([data-layout=brief]) .mode-row{gap:3px 6px;padding:4px 0 6px}
    :host([data-layout=brief]) .mode-controls{gap:3px 6px}
    :host([data-layout=brief]) .mode-option{padding:3px 5px;min-height:25px}
    :host([data-theme=dark]){--surface:#262b36;--text:#ecedf1;--muted:#b2b9c7;--line:#424959;--green:#6bc9a9;--red:#ef9197;--amber:#e0bb79;--accent:#a6b4ef}
    @media(prefers-color-scheme:dark){:host(:not([data-theme=light])){--surface:#262b36;--text:#ecedf1;--muted:#b2b9c7;--line:#424959;--green:#6bc9a9;--red:#ef9197;--amber:#e0bb79;--accent:#a6b4ef}}
/* PLA desktop palette and scoped browser presentation. */
:host{--surface:#ffffff;--text:#1f2937;--muted:#6b7280;--line:#e5e7eb;--green:#047857;--red:#b91c1c;--amber:#92400e;--accent:#047857;--pla-wash:#d1fae5;--pla-hover:#f1f3f5;--pla-on-accent:#ffffff;--pla-font:"Segoe UI","Microsoft YaHei",system-ui,sans-serif;color-scheme:light}
:host([data-theme=dark]){--surface:#1f2937;--text:#f3f4f6;--muted:#aeb8c8;--line:#374151;--green:#6ee7b7;--red:#fca5a5;--amber:#fcd34d;--accent:#6ee7b7;--pla-wash:#143b31;--pla-hover:#303d4f;--pla-on-accent:#10231c;color-scheme:dark}
@media(prefers-color-scheme:dark){:host(:not([data-theme=light])){--surface:#1f2937;--text:#f3f4f6;--muted:#aeb8c8;--line:#374151;--green:#6ee7b7;--red:#fca5a5;--amber:#fcd34d;--accent:#6ee7b7;--pla-wash:#143b31;--pla-hover:#303d4f;--pla-on-accent:#10231c;color-scheme:dark}}
.shell{font-family:var(--pla-font)}
.brand{color:var(--accent);font-weight:700}
button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.mode-options{gap:3px;padding:2px;border:1px solid var(--line);border-radius:8px;background:color-mix(in srgb,var(--surface) 65%,transparent)}
.mode-option{font-family:var(--pla-font);border-radius:6px;opacity:1;color:inherit}
.mode-option:hover:not(:disabled){background:var(--pla-hover)}
.mode-option[aria-checked=true]{color:var(--accent);background:var(--pla-wash);border-color:transparent;font-weight:650}
.mode-option:disabled{opacity:.44;cursor:not-allowed}
.mode-preview{border:0;border-radius:999px;padding:3px 8px;background:var(--pla-hover);opacity:1;color:var(--muted)}
.mode-preview[data-state=running]{background:var(--pla-wash);color:var(--accent)}
.mode-preview[data-state=warning]{color:var(--amber)}
.mode-action{font-family:var(--pla-font);border-radius:8px;background:var(--pla-wash);color:var(--accent);border:1px solid transparent;padding:5px 9px}
.mode-action[data-running=true]{background:transparent;color:var(--red);border-color:color-mix(in srgb,var(--red) 45%,transparent)}
.pla-mode-dialog{box-sizing:border-box;width:min(520px,calc(100vw - 32px));max-height:calc(100dvh - 40px);margin:auto;padding:0;border:1px solid var(--line);border-radius:12px;background:var(--surface);color:var(--text);font:400 14px/1.6 var(--pla-font);box-shadow:0 12px 40px #0003;overflow:hidden}
.pla-mode-dialog[open]{display:flex;flex-direction:column}
.pla-mode-dialog::backdrop{background:rgba(17,24,39,.48)}
.pla-dialog-head{padding:18px 20px 13px;border-bottom:1px solid var(--line)}
.pla-dialog-eyebrow{font-size:11px;font-weight:700;color:var(--accent);letter-spacing:.06em}
.pla-dialog-head h2{margin:4px 0 0;font-size:19px;font-weight:650;line-height:1.3}
.pla-dialog-body{padding:16px 20px;min-height:0;overflow:auto;overscroll-behavior:contain}
.pla-dialog-description{white-space:pre-wrap;overflow-wrap:anywhere}
.pla-dialog-body textarea{box-sizing:border-box;width:100%;min-height:150px;max-height:44dvh;padding:12px;resize:vertical;background:var(--surface);color:var(--text);border:1px solid var(--line);border-radius:8px;font:inherit;outline:none}
.pla-dialog-body textarea:focus{border-color:var(--accent);box-shadow:0 0 0 2px var(--pla-wash)}
.pla-dialog-actions{display:flex;justify-content:flex-end;gap:8px;border-top:1px solid var(--line);padding:12px 20px}
.pla-dialog-actions button{border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--text);font:600 13px/1.4 var(--pla-font);padding:8px 16px;cursor:pointer}
.pla-dialog-actions .pla-dialog-primary{background:var(--accent);border-color:var(--accent);color:var(--pla-on-accent)}
.pla-dialog-actions button:disabled{opacity:.45;cursor:not-allowed}
/* Desktop spacing, responsive composer and explicit-theme contrast. */
.shell{container-type:inline-size;line-height:1.5}
:host([data-theme-preference=light]) .shell,:host([data-theme-preference=dark]) .shell{color:var(--text);background:var(--surface)}
:host([data-placement=integrated][data-theme-preference=light]) .shell,:host([data-placement=integrated][data-theme-preference=dark]) .shell{border:1px solid var(--line);border-radius:8px;padding:0 8px}
.mode-row{gap:6px 8px}
.mode-options{max-width:100%}
.mode-preview{display:inline-flex;align-items:center;gap:5px;box-sizing:border-box;min-width:0;max-width:100%;white-space:normal;overflow-wrap:anywhere;line-height:1.4;font-weight:600}
.mode-preview::before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}
.mode-preview[data-state=success]{color:var(--green);background:var(--pla-wash)}
.mode-preview[data-state=warning]{background:color-mix(in srgb,var(--amber) 12%,var(--surface))}
.mode-preview[data-state=error]{color:var(--red);background:color-mix(in srgb,var(--red) 12%,var(--surface))}
.mode-action:hover:not(:disabled){border-color:var(--accent)}
.mode-action[data-running=true]:hover:not(:disabled){background:color-mix(in srgb,var(--red) 8%,var(--surface));border-color:var(--red)}
.pla-dialog-head,.pla-dialog-actions{flex:none}
.pla-dialog-actions button:hover:not(:disabled){background:var(--pla-hover)}
.pla-dialog-actions .pla-dialog-primary:hover:not(:disabled){filter:brightness(.92);background:var(--accent)}
.pla-dialog-body textarea{display:block;min-height:min(150px,30dvh)}
@container(max-width:460px){.mode-label{display:none}.mode-options{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));flex:1 1 100%;width:100%;gap:2px}.mode-option{padding:4px 3px;min-width:0}.mode-preview{flex:0 1 auto}.mode-action{min-height:28px}.monitor{white-space:normal}.scope,.connection{white-space:normal}}
@container(max-width:270px){.mode-option{gap:2px;font-size:11px}.mode-option svg{display:none}.task-timer{min-width:0}}
@media(max-width:360px){.pla-mode-dialog{width:calc(100vw - 16px);max-height:calc(100dvh - 16px)}.pla-dialog-head,.pla-dialog-body,.pla-dialog-actions{padding-left:12px;padding-right:12px}.pla-dialog-head h2{font-size:16px}}


  `;
  style.textContent += "    /* PLA status strip: connection on the left, calls/activity on the right. */\n    .monitor-row{display:flex;align-items:center;justify-content:space-between;gap:8px;min-width:0;padding:8px 0;border-bottom:1px solid color-mix(in srgb,currentColor 12%,transparent);container-type:inline-size}\n    :host([data-placement=integrated]) .monitor-row{padding:4px 0 8px}\n    :host([data-layout=brief]) .monitor-row{padding:6px 0}\n    .monitor-row .monitor,:host([data-placement=integrated]) .monitor-row .monitor,:host([data-layout=brief]) .monitor-row .monitor{flex:0 0 auto;width:auto;border:0;padding:0;max-width:100%}\n    .monitor-row .header{container-type:normal;gap:6px}\n    .activity-toggle{display:flex;align-items:center;justify-content:flex-end;gap:6px;flex:1 1 auto;min-width:0;padding:2px 0;border:0;background:transparent;color:inherit;cursor:pointer;font:inherit;text-align:right}\n    .activity-summary,.activity-fallback{display:flex;align-items:center;justify-content:flex-end;flex:1 1 auto;gap:6px;min-width:0}\n    .activity-name{min-width:0;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;font-weight:600}\n    .activity-state{white-space:nowrap;color:var(--muted);font-size:11px;flex:none}\n    .activity-counts{white-space:nowrap;color:var(--muted);font-size:11px;flex:none}.activity-counts:empty{display:none}\n    .activity-fallback .latest{order:0;flex:0 1 auto;min-width:0;font-size:11px;justify-content:flex-end}\n    .activity-fallback .metrics{font-size:12px;white-space:nowrap;margin:0}\n    .activity-toggle .arrow{flex:none}\n    .activity-details{min-width:0;max-height:min(180px,28dvh);overflow:auto;overscroll-behavior:contain;border-bottom:1px solid var(--line);padding:6px 0;font-size:12px;color:inherit;scrollbar-width:thin}\n    .activity-details .pla-clf-stream-row,.activity-details .pla-clf-stream-group-head,.activity-details .pla-clf-stream-tool-head{display:flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap}\n    .activity-details .pla-clf-stream-icon{width:15px;height:15px;flex:none;display:inline-flex;align-items:center;justify-content:center}\n    .activity-details .pla-clf-stream-icon svg{width:14px;height:14px}\n    .activity-details .pla-clf-stream-text,.activity-details .pla-clf-metric,.activity-details .pla-clf-stream-tool-panel{overflow-wrap:anywhere;min-width:0}\n    .activity-details .pla-clf-metric{color:var(--muted);font-size:11px}\n    .activity-details details{margin:3px 0;padding:3px 5px;border-radius:6px;background:color-mix(in srgb,currentColor 4%,transparent)}\n    .activity-details summary{cursor:pointer;color:inherit;overflow-wrap:anywhere}\n    .activity-details summary:focus-visible{outline:2px solid var(--accent);outline-offset:1px}\n    .activity-details .pla-clf-stream-tool-panel{padding:5px 0 3px 12px;color:var(--muted)}\n    @container(max-width:560px){.activity-counts,.activity-fallback .tool-time,.activity-fallback .tool-prefix{display:none}}\n    @container(max-width:360px){.activity-toggle{gap:3px}.activity-summary,.activity-fallback{flex-wrap:wrap;column-gap:4px;row-gap:0}.activity-name{flex:1 1 100%}.activity-summary .activity-state{margin-left:auto}.activity-fallback .metrics{white-space:normal;text-align:right}.activity-fallback .latest{flex-basis:100%}}\n";
  style.textContent += "\n    .pla-mode-stage-body{display:grid;gap:6px;padding:6px;min-width:0;overflow-wrap:anywhere}\n    .pla-stage-title{font-weight:600}\n    .pla-stage-detail{color:var(--muted);font-size:11px}\n    .pla-stage-steps,.pla-stage-history{margin:0;padding-inline-start:20px;display:grid;gap:3px}\n    .pla-stage-steps li[data-state=past]{color:var(--green)}\n    .pla-stage-steps li[data-state=current]{font-weight:600;color:var(--accent)}\n    .pla-stage-steps li[data-state=future]{color:var(--muted)}\n    .pla-stage-draft{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;max-height:130px;overflow:auto;font:inherit}\n";
  style.textContent += "\n    .activity-state{font-variant-numeric:tabular-nums}\n    @container(max-width:360px){.activity-summary .activity-state{white-space:normal;max-width:100%;overflow-wrap:anywhere}}\n    ";
  const button = document.createElement("button");
  button.className="monitor";
  button.type = "button";
  button.title = "PLA 本机全局状态；不代表当前聊天正在执行。";
  button.setAttribute("aria-label","Open PLA local runtime monitor");
  const span=(cls,text="")=>{const e=document.createElement("span");e.className=cls;e.textContent=text;return e;};
  const header=span("header"), dot=span("dot"), label=span("connection"), metrics=span("metrics"), latest=span("latest");
  const toolName=span("tool-name"),toolTime=span("tool-time"),toolOutcome=span("tool-outcome");
  latest.append(span("tool-prefix","最近调用"),toolName,toolTime,toolOutcome);
  latest.hidden=true;
  const scopeLabel=span("scope","当前页面");
  header.append(span("brand","PLA"),scopeLabel,dot,label);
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
  const activityBody=document.createElement("div");activityBody.className="pla-clf-stream pla-status-activity-body";toolDetails.append(toolHead,activityBody);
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
    activityState.removeAttribute("data-returned");activityState.removeAttribute("data-return-state");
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
    const stage=status?.stage||(typeof modeView!== "undefined"?modeView.activitySnapshot?.(here):null)||null;
    const kind=stage&&!status?.native?"mode":"tools";
    if(typeof preview!=="undefined")preview.hidden=kind==="mode";
    if(stage){const key=JSON.stringify([stage.kind,stage.stage,stage.at]);if(key!==lastModeKey){modeHistory.push(modeLabel(stage)+" · "+stage.stage);modeHistory=modeHistory.slice(-20);lastModeKey=key;}}
    else lastModeKey="";
    if(activityKind!==kind){activityKind=kind;modeDetails.open=kind==="mode";toolDetails.open=kind==="tools";}
    const call=data?.latest;
    const signature=JSON.stringify([kind,stage?.stage,data,metrics.dataset.active==="true"?metrics.textContent:""]);
    if(activitySignature!==signature){
      activitySignature=signature;activityState.removeAttribute("data-returned");activityState.removeAttribute("data-return-state");activityState.removeAttribute("title");
      if(kind==="mode"){
        activityName.textContent=modeLabel(stage)+" · "+stage.stage;activityState.textContent=stage.kind==="goal-error"?"已暂停":stage.kind==="goal-done"?"目标已达成":"";
        activityCounts.textContent="";
      }else if(call){
        activityName.textContent=(call.source==="pla"?"PLA":"CoS")+" · "+call.tool;
        activityState.textContent=call.timeLabel;
        activityState.title=call.timeKind;
        activityCounts.textContent="";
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
    stagePort?.claim(here,host,status?.stage ? status.claimKind : null);
  }
  globalThis.PLA_COS_TOOL_STATUS?.onClockChange(()=>{if(active)renderToolStatus();});
  activityToggle.addEventListener("click",event=>{
    if(!event.isTrusted)return;
    renderToolStatus();setActivityExpanded(activityDetails.hidden);renderToolStatus();scheduleLayout();
  });
  button.append(header);
  const modes=[
    {id:"chat",name:"Chat",description:"普通聊天",icon:"M3 3.5h10v7H7l-3 3v-3H3z"},
    {id:"plan",name:"Plan",description:"规划步骤与执行顺序",icon:"M4 4h8M7 8h5M7 12h5M3 8h1M3 12h1"},
    {id:"goal",name:"Goal",description:"持续围绕明确目标推进",icon:"M8 2a6 6 0 1 0 0 12 6 6 0 1 0 0-12 M8 5a3 3 0 1 0 0 6 3 3 0 1 0 0-6 M8 8h.01"},
    {id:"loop",name:"Loop",description:"迭代执行与检查",icon:"M12 5a5 5 0 0 0-9 2M12 2v3H9M4 11a5 5 0 0 0 9-2M4 14v-3h3"},
  ];
  const shell=document.createElement("div");shell.className="shell";
  const modeRow=document.createElement("div");modeRow.className="mode-row";modeRow.hidden=true;
  const options=document.createElement("div");options.className="mode-options";options.setAttribute("role","radiogroup");options.setAttribute("aria-label","PLA 模式");
  const preview=span("mode-preview","普通聊天");preview.setAttribute("role","status");
  const taskTimer=span("task-timer","计时 --:--");taskTimer.setAttribute("role","timer");taskTimer.setAttribute("aria-live","off");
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

  const nativeTaskClock = new NativeTaskClock();
  const modeAction=document.createElement("button");modeAction.type="button";modeAction.className="mode-action";modeAction.hidden=true;
  const goalObjectiveButton=document.createElement("button");goalObjectiveButton.type="button";goalObjectiveButton.className="mode-action";goalObjectiveButton.hidden=true;
  const modeView=createPlaCosModeView({modes,options,preview,modeAction,objectiveButton:goalObjectiveButton,span,getPort:()=>globalThis.PLA_COS_MODE_PORT});
  const modeControls=document.createElement("div");modeControls.className="mode-controls";
  // Keep the entire right side in one layout region, including the state pill.
  modeControls.append(preview,taskTimer,modeAction,goalObjectiveButton);
  modeRow.append(span("mode-label","模式"),options,modeControls);shell.append(monitorRow,activityDetails,modeRow);root.append(style,shell);
  let modeMatched=false;
  const labels = {connected:"在线",runtime_unavailable:"Runtime离线",
    incompatible:"版本不兼容",bridge_unavailable:"桥未连接",checking:"检查中"};
  const outcomes={success:"成功",failed:"失败",unknown:"终态未确认"};
  function callTime(minute,age) {
    const d=new Date(minute*60000), now=new Date();
    if(!Number.isFinite(d.valueOf()))return null;
    const pad=n=>String(n).padStart(2,"0");
    const clock=pad(d.getHours())+":"+pad(d.getMinutes());
    const date= d.getFullYear()===now.getFullYear() ? pad(d.getMonth()+1)+"-"+pad(d.getDate()) : d.getFullYear()+"-"+pad(d.getMonth()+1)+"-"+pad(d.getDate());
    const sameDay=d.getFullYear()===now.getFullYear()&&d.getMonth()===now.getMonth()&&d.getDate()===now.getDate();
    const absolute=sameDay?clock:date+" "+clock;
    const relative=age<60?"刚刚":age<3600?Math.floor(age/60)+"分钟前":"";
    return relative?relative+" · "+absolute:absolute;
  }
  let enabled = false, active = false, generation = 0, checking = false;
  let placementTimer = null, refreshTimer = null, paintTimer = null, layoutTimer = null, observer = null, lastPath = "",lastSessionUrl="";
  function routeId(path) {
    // A Temporary Chat may have a native /c/ route too. It must never bind
    // ordinary local tool activity or start a recursive driver.
    return path===location.pathname?PlaSessionIdentity.mainId(location.href):null;
  }
  async function routeDigest(path) {
    return PlaSessionIdentity.digest(routeId(path));
  }
  function syncModeVisibility() {
    const hasConversation = !!routeId(location.pathname);
    modeRow.hidden = !hasConversation;
    if (!hasConversation) modeView.cancelDialogs();
    return hasConversation;
  }
  function checkNavigation() {
    if(lastPath===location.pathname&&lastSessionUrl===location.href)return false;
    lastSessionUrl=location.href;
    lastPath=location.pathname;generation++;checking=false;
    resetToolStatus();nativeTaskClock.reset();modeMatched=false;syncModeVisibility();modeView.render();
    update({state:"checking"});
    // Notify the extension panel without exposing the route or any chat data.
    if(valid())chrome.runtime.sendMessage({op:"conversation_changed"}).catch(()=>{});
    return true;
  }
  let flowAnchor = null, watchedSurface = null, sizeObserver = null, rejectedFlow = null, rejectedIntegrated = null;
  // Last layout decision only, in content-script memory. This never contains
  // text, URLs, IDs, class names, attribute values or Runtime records.
  let lastLayout = {reason:"not_started",attempts:[]};
  function update(data) {
    let state=Object.hasOwn(labels,data?.state) ? data.state : "bridge_unavailable";
    if(state==="connected" && !["conversation","unmatched"].includes(data.scope))state="incompatible";
    button.dataset.state = state;
    label.textContent = labels[state];
    const connected=state==="connected" && data.scope==="conversation";
    modeMatched=connected;
    scopeLabel.textContent=routeId(location.pathname)?"当前聊天":"当前页面";
    scopeLabel.title=connected?({exact:"原生会话标识精确匹配",widget:"真实工具组件回执匹配",challenge:"一次性只读挑战匹配",confirmed:"用户确认绑定"})[data.match_method]||"已验证会话":data?.binding_state==="conflict"?"同一本地会话不能同时绑定到其他聊天，请核对侧栏配对。":"等待当前聊天的工具回执，不显示其他会话的活动。";
    const count=n=>Number.isSafeInteger(n)&&n>=0?n:null;
    const running=connected?count(data.running):null, queued=connected?count(data.queued):null;
    const activeTasks=(running??0)+(queued??0)>0;
    metrics.dataset.active=String(activeTasks);
    metrics.textContent=connected&&data.pending_tools===true?"工具执行中":running===null || queued===null ? "后台状态未知" : activeTasks ? `运行 ${running} · 排队 ${queued}` : "无后台任务";
    if (!connected) metrics.textContent=routeId(location.pathname)?"等待工具调用":"尚无会话";
    const verified=connected?globalThis.__plaTurnToolEvidence?.()||0:0;
    if(verified>0)metrics.textContent+=` · 本轮已核验 ${verified} 次`;
    const tool=null; // Tool display is exclusively current-page Fiber evidence.
    const time=tool && Number.isSafeInteger(tool.started_minute) && tool.started_minute>=0 && count(tool.age_seconds)!==null?callTime(tool.started_minute,tool.age_seconds):null;
    const name=time && typeof tool.name==="string" && /^[A-Za-z][A-Za-z0-9_.-]{0,47}$/.test(tool.name) && Object.hasOwn(outcomes,tool.outcome)?tool.name:null;
    latest.hidden=!name;
    toolName.textContent=name||"";
    toolTime.textContent=name?time:"";
    toolOutcome.textContent=name?outcomes[tool.outcome]:"";
    toolOutcome.dataset.outcome=name?tool.outcome:"";
    const caption= ["PLA "+scopeLabel.textContent, labels[state],metrics.textContent,...(name?["最近调用 "+name+"，"+time+"，"+outcomes[tool.outcome]]:[])].join("，");
    button.title=caption+"。仅显示已匹配会话的本地活动；本轮核验仅统计有独立组件回执的调用，不是完整调用数，不代表模型生成状态。点击打开详情。";
    button.setAttribute("aria-label",caption+"；打开PLA详情");
    renderToolStatus();
  }

  function valid(){try{return !!chrome.runtime.id;}catch{return false;}}
  function pause(remove){modeView.cancelDialogs();active=false;resetToolStatus();generation++;checking=false;nativeTaskClock.reset();
    clearInterval(placementTimer);clearInterval(refreshTimer);clearInterval(paintTimer);clearTimeout(layoutTimer);
    placementTimer=refreshTimer=paintTimer=layoutTimer=null;observer?.disconnect();observer=null;sizeObserver?.disconnect();sizeObserver=null;watchedSurface=null;
    if(remove){host.remove();flowAnchor=null;rejectedFlow=null;rejectedIntegrated=null;}
  }
  async function refresh(){checkNavigation();if(!active||checking||document.hidden||modeView.snapshot().eligible===false)return;
    const epoch=generation,path=location.pathname,url=location.href;checking=true;
    try{const route=await routeDigest(path);if(epoch!==generation||url!==location.href||!active)return;
      const data=await chrome.runtime.sendMessage({op:"status",route,observeTools:!!route});
      if(epoch===generation&&active&&url===location.href)update(data||{state:"bridge_unavailable"});
    }catch{if(epoch===generation&&active&&url===location.href)update({state:"bridge_unavailable"});if(!valid())pause(true);}
    finally{if(checkNavigation())refresh();else if(epoch===generation){checking=false;scheduleLayout();}}
  }
  const controls="button,a[href],input,textarea,select,[contenteditable],[role=button],[role=menuitem],[role=dialog]";
  // Tooltips, hover cards and portal-based menus may paint above the native
  // composer without owning its layout. Keep the PLA host anchored underneath:
  // these transient layers may obscure it temporarily, but must not eject it.
  const HOVER_OVERLAY_SELECTOR='[role="tooltip"],[data-testid*="tooltip" i],[data-testid*="hover-card" i],[data-testid*="hovercard" i]';
  const FLOATING_LAYER_SELECTOR='[data-radix-popper-content-wrapper],[data-floating-ui-portal],[data-popper-placement]';
  const INTERACTIVE_OVERLAY_SELECTOR='[role="menu"],[role="listbox"],[role="tree"],[role="dialog"]:not([aria-modal="true"])';
  function transientOverlayRoot(node){
    const element=node?.nodeType===1?node:node?.parentElement;
    if(!element?.closest)return null;
    const explicit=element.closest(HOVER_OVERLAY_SELECTOR);
    if(explicit)return explicit;
    // A portal wrapper is a transient layer even when it contains menu buttons.
    const floating=element.closest(FLOATING_LAYER_SELECTOR);
    if(floating)return floating;
    // Some native menus are positioned directly without a dedicated portal
    // wrapper. Recognize only positioned semantic overlays, not inline controls.
    const semantic=element.closest(INTERACTIVE_OVERLAY_SELECTOR);
    if(!semantic)return null;
    const position=getComputedStyle(semantic).position;
    return position==="fixed"||position==="absolute"?semantic:null;
  }
  const isTransientOverlayControl=node=>Boolean(transientOverlayRoot(node));
  const hitStackAt=(x,y)=>document.elementsFromPoint(x,y).filter(node=>!transientOverlayRoot(node));
  const D=PlaDom,visibleRect=D.viewportRect,findComposer=()=>D.resolve(lastLayout);
  let themePreference='system', themeChanged=false;
  function syncPlaTheme(){
    const html=document.documentElement;
    const declared=html.dataset.theme || (html.classList.contains('dark')?'dark':html.classList.contains('light')?'light':'');
    const pageTheme=['dark','light'].includes(declared)?declared:matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
    const theme=['light','dark'].includes(themePreference)?themePreference:pageTheme;
    host.dataset.theme=theme;host.dataset.themePreference=themePreference;
    if(html.dataset.plaUiTheme!==theme)html.dataset.plaUiTheme=theme;
  }
  function paint(){syncPlaTheme();syncModeVisibility();modeView.render();if(!active||!valid())return;renderToolStatus();
    const editor=D.resolve(),stops=D.stopControls(editor);nativeTaskClock.sample(Date.now(),stops.length===1?"generating":stops.length===0&&D.writable(editor)?"idle":"unknown");
    const value=nativeTaskClock.read(Date.now());taskTimer.textContent=value?(value.running?"计时 ":"耗时 ")+formatElapsed(value.seconds):"计时 --:--";
    taskTimer.dataset.running=String(!!value?.running);taskTimer.title="原生回复观察耗时，不是 PLA 整体任务耗时";
  }
  function bounded(node) {
    const r=visibleRect(node);
    // No editor-relative height cutoff: attachments and multiline drafts can
    // be much taller than the editable text row. Reject full-page wrappers.
    return r && r.width>=120 && r.left>=-1 && r.right<=innerWidth+1 && r.top>=0 && r.bottom<=innerHeight+1 && r.height<innerHeight-32 ? r : null;
  }
  function paintedSurface(node) {
    const s=getComputedStyle(node);
    const rounded=[s.borderTopLeftRadius,s.borderTopRightRadius,s.borderBottomLeftRadius,s.borderBottomRightRadius].every(v=>parseFloat(v)>=8);
    const paint=s.backgroundColor!=="rgba(0, 0, 0, 0)" && s.backgroundColor!=="transparent";
    return rounded && (paint || s.boxShadow!=="none" || parseFloat(s.borderTopWidth)>0);
  }
  function rectSummary(r) {return r?[r.left,r.top,r.width,r.height].map(Math.round):null;}
  function describeLayout(el) {
    if(!el)return null;
    const s=getComputedStyle(el);
    return {kind:el.tagName==="FORM"?"form":el.matches('[data-testid="composer"],[data-type="unified-composer"]')?"composer-marker":"container",
      rect:rectSummary(el.getBoundingClientRect()),bounded:!!bounded(el),painted:paintedSurface(el),display:s.display,position:s.position,
      flex:s.display.includes("flex")?[s.flexDirection,s.flexWrap]:undefined,
      grid:s.display.includes("grid")?{tracks:s.gridTemplateColumns.match(/-?\d+(?:\.\d+)?px/g)?.length||0,hasAreas:s.gridTemplateAreas!=="none",autoFlow:s.gridAutoFlow}:undefined,
      gridAutoPosition:s.gridRowStart==="auto"&&s.gridColumnStart==="auto",overflow:[s.overflowX,s.overflowY]};
  }
  function composerBoundary(composer) {
    // Prefer the complete semantic form, never the closest inner test-id or
    // the editor itself. A rounded surface can also wrap the form and its
    // attachment/toolbar siblings. Read only layout and structural metadata.
    const scope=composer.closest('form') || composer.closest('[data-testid="composer"],[data-type="unified-composer"]');
    if(!scope){lastLayout.reason="no_semantic_scope";return null;}
    const nativeControls=[...scope.querySelectorAll(controls+',img,video,canvas,[role=img]')]
      .filter(node=>!isTransientOverlayControl(node)).filter(visibleRect);
    const chain=[];
    for(let el=composer.parentElement,depth=0,above=0;el && el!==document.body && el!==document.documentElement && depth<24;el=el.parentElement,depth++) {
      if(el.matches('main,article,[role=main]'))break;
      if(el!==scope && el.contains(scope) && ++above>6)break;
      chain.push(el);
    }
    lastLayout.scope=describeLayout(scope);
    lastLayout.controlCount=nativeControls.length;
    lastLayout.ancestors=chain.map(el=>({...describeLayout(el),coversControls:nativeControls.every(c=>el.contains(c))}));
    if(!chain.includes(scope)){lastLayout.reason="scope_outside_chain";return null;}
    const surfaces=chain.filter(el=>bounded(el) && paintedSurface(el) && nativeControls.every(control=>el.contains(control)));
    const surface=surfaces.at(-1) || (bounded(scope)?scope:null);
    if(!surface){lastLayout.reason="no_complete_surface";return null;}
    lastLayout.surface=describeLayout(surface);
    // The insertion point must be outside the complete visual surface and,
    // whenever the semantic form is bounded, outside that form too.
    const base=scope.contains(surface) && bounded(scope)?scope:surface;
    const candidates=[base];
    // A transparent form can include a separate native note above its painted
    // composer. If all input controls/media belong to the painted surface,
    // its own preceding sibling is also a safe in-flow insertion point.
    if(base!==surface && surfaces.includes(surface))candidates.push(surface);
    for(let el=base.parentElement,depth=0;el && el!==document.body && el!==document.documentElement && depth<4;el=el.parentElement,depth++) {
      const a=bounded(el),b=bounded(base);
      if(!a || !b || Math.abs(a.left-b.left)>2 || Math.abs(a.right-b.right)>2 || Math.abs(a.top-b.top)>2 || Math.abs(a.bottom-b.bottom)>2)break;
      candidates.push(el);
    }
    return {surface,candidates};
  }
  function safeRegion(x,y,w,h,rects,clearance=4,surface=null) {
    if (x < 0 || y < 4 || x+w > innerWidth+1 || y+h > innerHeight-4) return "offscreen";
    // Conservative geometric rejection of actual visible native controls. Sampling
    // multiple points also detects topmost menus/popovers in the candidate area.
    const overlap=rects.find(r=>x<r.right+clearance && x+w>r.left-clearance && y<r.bottom+clearance && y+h>r.top-clearance);
    if(overlap)return {reason:"native_overlap",rect:rectSummary(overlap)};
    for (const dx of [1,w/2,w-1]) for (const dy of [1,h/2,h-1]) {
      const hit=hitStackAt(x+dx,y+dy);
      if(hit[0]!==host)return "hit_test_blocked";
      if(hit.some(e=>e!==host && e.closest(controls) && (!surface || surface.contains(e.closest(controls)))))return "native_control_beneath";
    }
    return null;
  }
  const controlRects=()=>[...document.querySelectorAll(controls)]
    .filter(node=>!isTransientOverlayControl(node)).map(visibleRect).filter(Boolean);
  // Once a row is part of the native composer, chat content scrolling behind
  // its surface is already occluded by the native layout. Raw viewport
  // intersections are not collisions. Still verify intersecting external
  // controls at their actual overlap, even if smaller than our normal samples.
  function externalOcclusion(surface,a) {
    for(const el of document.querySelectorAll(controls)) {
      if(isTransientOverlayControl(el))continue;
      if(surface.contains(el)||el.contains(surface))continue;
      const r=visibleRect(el);if(!r)continue;
      const l=Math.max(a.left,r.left),t=Math.max(a.top,r.top),right=Math.min(a.right,r.right),bottom=Math.min(a.bottom,r.bottom);
      if(right<=l||bottom<=t)continue;
      const xs=[(l+right)/2,l+Math.min(1,(right-l)/2),right-Math.min(1,(right-l)/2)];
      const ys=[(t+bottom)/2,t+Math.min(1,(bottom-t)/2),bottom-Math.min(1,(bottom-t)/2)];
      for(const x of xs)for(const y of ys) {
        const hits=hitStackAt(x,y);
        if(hits[0]!==host)return "external_foreground_overlap";
        const external=hits.findIndex(e=>e===el||el.contains(e));
        const nativeSurface=hits.indexOf(surface);
        if(external>=0&&(nativeSurface<0||external<nativeSurface))return "external_foreground_overlap";
      }
    }
    return null;
  }
  function releaseFlow() {
    flowAnchor=null;
    host.hidden=true;
    if(host.parentElement!==document.documentElement)document.documentElement.append(host);
    delete host.dataset.placement;
  }
  function nativeColors(surface) {
    const s=getComputedStyle(surface);
    host.style.setProperty("--native-text",s.color);
    if(s.backgroundColor!=="rgba(0, 0, 0, 0)" && s.backgroundColor!=="transparent")host.style.setProperty("--native-surface",s.backgroundColor);
    else host.style.removeProperty("--native-surface");
  }
  function canIntegrate(surface) {
    if(!paintedSurface(surface) || surface.isContentEditable)return false;
    const s=getComputedStyle(surface);
    if(s.display.includes("flex"))return s.flexDirection==="column" && s.flexWrap==="nowrap";
    return s.display==="block" || s.display==="flow-root";
  }
  // Include native attachment wrappers, not just the textarea and buttons.
  // Flatten display:contents, whose own box is empty.
  function nativeChildren(surface) {
    return [...surface.children].filter(e=>e!==host).flatMap(e=>getComputedStyle(e).display==="contents"?nativeChildren(e):[e]);
  }
  function fitsInside(surface,originalHeight) {
    const r=bounded(surface),a=visibleRect(host),info={host:rectSummary(a),surface:rectSummary(r)};
    if(!r || !a)return {...info,reason:"bounds_after_insert"};
    if(host.parentElement!==surface || surface.firstElementChild!==host)return {...info,reason:"not_first_row"};
    const s=getComputedStyle(surface),n=k=>parseFloat(s[k])||0;
    const left=r.left+n("borderLeftWidth")+n("paddingLeft")+16,right=r.right-n("borderRightWidth")-n("paddingRight")-16;
    const top=r.top+n("borderTopWidth")+n("paddingTop")+8;
    if(Math.abs(a.left-left)>2 || Math.abs(a.right-right)>2 || Math.abs(a.top-top)>2)return {...info,reason:"internal_alignment"};
    if(originalHeight!==null && r.height-originalHeight<a.height-2)return {...info,reason:"no_reserved_height"};
    const children=nativeChildren(surface).filter(node=>!isTransientOverlayControl(node)).map(visibleRect).filter(Boolean);
    if(children.some(c=>c.bottom>r.top && c.top<r.bottom && c.top<a.bottom-0.5))return {...info,reason:"native_child_above_or_overlap"};
    if(a.bottom>r.bottom)return {...info,reason:"outside_surface"};
    const unsafe=safeRegion(a.left,a.top,a.width,a.height,[...surface.querySelectorAll(controls)]
      .filter(node=>!isTransientOverlayControl(node)).map(visibleRect).filter(Boolean),0,surface)||externalOcclusion(surface,a);
    return unsafe?{...info,...(typeof unsafe==="string"?{reason:unsafe}:unsafe)}:{...info,reason:"placed"};
  }
  function tryIntegrated(surface) {
    const before=bounded(surface);
    if(!before || !canIntegrate(surface))return false;
    const attempt={anchor:describeLayout(surface),parent:describeLayout(surface.parentElement),placement:"integrated",results:[]};
    lastLayout.attempts.push(attempt);
    const key=`${innerWidth}:${innerHeight}:${Math.round(before.width)}:${Math.round(before.height)}:${Math.round(before.top)}`;
    if(rejectedIntegrated?.surface===surface && rejectedIntegrated.key===key && performance.now()<rejectedIntegrated.until){
      attempt.reason="retry_wait";attempt.results=rejectedIntegrated.results;return false;
    }
    const already=host.parentElement===surface && surface.firstElementChild===host && host.dataset.placement==="integrated" && !host.hidden;
    host.dataset.placement="integrated";host.dataset.layout="full";host.style.removeProperty("width");
    nativeColors(surface);
    if(!already)surface.prepend(host);
    host.hidden=false;flowAnchor=null;
    const result=fitsInside(surface,already?null:before.height);attempt.results.push(result);
    if(result.reason==="placed"){attempt.reason="placed";rejectedIntegrated=null;return true;}
    attempt.reason="rejected_geometry";
    releaseFlow();
    const after=bounded(surface);
    rejectedIntegrated={surface,key:after?`${innerWidth}:${innerHeight}:${Math.round(after.width)}:${Math.round(after.height)}:${Math.round(after.top)}`:key,until:performance.now()+1500,results:attempt.results};
    return false;
  }
  function canInsert(anchor,composer) {
    if(anchor===composer || !anchor.parentElement || anchor.isContentEditable)return "unsafe_anchor";
    const own=getComputedStyle(anchor);
    if(["absolute","fixed","sticky"].includes(own.position))return "positioned_anchor";
    let parent=anchor.parentElement;
    while(parent && getComputedStyle(parent).display==="contents")parent=parent.parentElement;
    if(!parent)return "no_layout_parent";
    const s=getComputedStyle(parent);
    if(s.display==="block" || s.display==="flow-root")return null;
    if(s.display.includes("flex"))return s.flexDirection==="column" && s.flexWrap==="nowrap"?null:"unsupported_flex_parent";
    // A single-column auto-flow grid can reserve a new row. Explicit grid
    // areas/placements may reorder native controls and are not modified.
    if(s.display.includes("grid"))return /^\d+(?:\.\d+)?px$/.test(s.gridTemplateColumns) && s.gridTemplateAreas==="none" && s.gridAutoFlow==="row" && own.gridRowStart==="auto" && own.gridColumnStart==="auto"?null:"unsupported_grid_parent";
    return "unsupported_layout_parent";
  }
  function fitsAbove(anchor,surface) {
    const r=bounded(surface), a=visibleRect(host), b=bounded(anchor);
    const info={host:rectSummary(a),surface:rectSummary(r),anchor:rectSummary(b)};
    if(!r || !a || !b)return {...info,reason:"bounds_after_insert"};
    if(surface.contains(host) || anchor.contains(host) || host.nextElementSibling!==anchor)return {...info,reason:"not_outside_surface"};
    if(Math.abs(a.left-r.left)>2 || Math.abs(a.right-r.right)>2)return {...info,reason:"horizontal_mismatch"};
    if(r.top-a.bottom<4 || r.top-a.bottom>18)return {...info,reason:"vertical_gap",gap:Math.round(r.top-a.bottom)};
    const unsafe=safeRegion(a.left,a.top,a.width,a.height,[r,b,...controlRects()]);
    return unsafe?{...info,...(typeof unsafe==="string"?{reason:unsafe}:unsafe)}:{...info,reason:"placed"};
  }
  function tryFlow(anchor,surface,composer) {
    const r=bounded(surface);
    const attempt={anchor:describeLayout(anchor),parent:describeLayout(anchor.parentElement),results:[]};
    lastLayout.attempts.push(attempt);
    const reason=canInsert(anchor,composer);
    if(!r || reason){attempt.reason=reason||"surface_not_bounded";return false;}
    const key=`${innerWidth}:${innerHeight}:${Math.round(r.width)}:${Math.round(r.height)}:${Math.round(r.top)}`;
    // Retain the actual previous failure instead of replacing it with a
    // meaningless cooldown result during the next polling tick.
    if(rejectedFlow?.anchor===anchor && rejectedFlow.key===key && performance.now()<rejectedFlow.until){attempt.results=rejectedFlow.results;attempt.reason="retry_wait";return false;}
    host.dataset.placement="flow";
    nativeColors(surface);
    host.style.width=`${r.width}px`;
    if(host.parentElement!==anchor.parentElement || host.nextElementSibling!==anchor)anchor.before(host);
    host.hidden=false;
    flowAnchor=anchor;
    for(const layout of ["full","brief"]) {
      host.dataset.layout=layout;
      const result=fitsAbove(anchor,surface);attempt.results.push({layout,...result});
      if(result.reason==="placed"){rejectedFlow=null;attempt.reason="placed";return true;}
    }
    attempt.reason="rejected_geometry";
    rejectedFlow={anchor,key,until:performance.now()+1500,results:attempt.results};
    releaseFlow();
    return false;
  }
  function place() {
    if (!active || !valid()) { if (!valid()) pause(true); return; }
    if(checkNavigation())refresh();
    if(document.hidden)return;
    if(modeView.dialogOpen()&&host.isConnected&&!host.hidden)return;
    if(modeView.snapshot().eligible===false){releaseFlow();return;}
    lastLayout={reason:"checking",attempts:[]};
    if (!host.isConnected) {
      // Remove only stale nodes carrying this adapter's own marker.
      for (const old of document.querySelectorAll("#pla-companion-entry[data-pla-companion='1']")) if(old!==host)old.remove();
      document.documentElement.append(host);
    }
    const composer = findComposer();
    const boundary = composer && composerBoundary(composer);
    // A modal can cover the composer, but it must not eject an already mounted
    // PLA surface. Freeze its last valid placement until the modal closes.
    const modal=[...document.querySelectorAll("[aria-modal=true],dialog[open]")].some(e=>e.getClientRects().length);
    if(modal){
      const placementStillOwned=host.isConnected&&!host.hidden&&(
        host.dataset.placement==="integrated"&&host.parentElement===watchedSurface&&!!watchedSurface?.isConnected||
        host.dataset.placement==="flow"&&!!flowAnchor?.isConnected&&host.nextElementSibling===flowAnchor
      );
      if(placementStillOwned){lastLayout.reason="modal_open_preserved";return;}
      lastLayout.reason="modal_open";releaseFlow();return;
    }
    if(!boundary){
      if(!composer)lastLayout.reason="no_unique_visible_editor";
      releaseFlow();return;
    }
    if(watchedSurface!==boundary.surface) {
      sizeObserver?.disconnect();watchedSurface=boundary.surface;sizeObserver?.observe(watchedSurface);
    }
    // Prefer a reserved first row of the complete painted native composer.
    // Never insert into its editing/control grid; external normal flow remains
    // a fallback for layouts that cannot reserve an internal row.
    const candidates=boundary.candidates;
    if(flowAnchor && candidates.includes(flowAnchor))candidates.unshift(candidates.splice(candidates.indexOf(flowAnchor),1)[0]);
    if(!tryIntegrated(boundary.surface) && !candidates.some(anchor=>tryFlow(anchor,boundary.surface,composer))){releaseFlow();lastLayout.reason="no_safe_flow";}
    else lastLayout.reason="placed";
  }
  function scheduleLayout() {
    if(active && checkNavigation())refresh();
    if(!active || document.hidden || layoutTimer) return;
    layoutTimer=setTimeout(()=>{layoutTimer=null;place();},40);
  }

  function resume(){if(!enabled||active||document.hidden||!valid())return;active=true;generation++;update({state:"checking"});paint();
    sizeObserver=new ResizeObserver(scheduleLayout);place();observer=new MutationObserver(records=>{if(records.some(r=>r.type!=="attributes"))scheduleLayout();});
    observer.observe(document.documentElement,{subtree:true,childList:true});placementTimer=setInterval(place,1000);paintTimer=setInterval(paint,500);refreshTimer=setInterval(refresh,3000);void refresh();
  }
  async function openPlaPanel(event){if(!event.isTrusted)return;try{const result=await chrome.runtime.sendMessage({op:"open"});host.dataset.panelRequest=result?.ok?"accepted":"toolbar-required";}catch{if(!valid())pause(true);}}
  button.addEventListener("click",openPlaPanel);
  window.addEventListener("resize",scheduleLayout,{passive:true});window.addEventListener("scroll",scheduleLayout,{capture:true,passive:true});window.visualViewport?.addEventListener("resize",scheduleLayout,{passive:true});
  document.addEventListener("visibilitychange",()=>{if(!valid()){pause(true);return;}if(!document.hidden){resume();paint();scheduleLayout();void refresh();}});
  window.addEventListener("pagehide",()=>pause(true));window.addEventListener("pageshow",resume);window.addEventListener("popstate",()=>{if(checkNavigation()&&active)refresh();});window.navigation?.addEventListener("currententrychange",()=>{if(checkNavigation()&&active)refresh();});
  function setEnabled(value){enabled=value===true;if(enabled)resume();else pause(true);}
  chrome.storage.local.get({showEntry:true,theme:"system"}).then(value=>{if(!themeChanged)themePreference=value.theme;syncPlaTheme();setEnabled(value.showEntry);}).catch(()=>pause(true));
  chrome.storage.onChanged.addListener((changes,area)=>{if(area!=="local")return;if(changes.theme){themeChanged=true;themePreference=changes.theme.newValue||"system";syncPlaTheme();scheduleLayout();}if(changes.showEntry)setEnabled(changes.showEntry.newValue);if(changes.conversationBindings&&active){generation++;checking=false;update({state:"checking"});refresh();}});
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if(sender.id!==chrome.runtime.id||sender.url!==chrome.runtime.getURL("panel.html"))return false;
    if(msg?.op==="conversation_route"){const url=location.href;routeDigest(location.pathname).then(route=>reply({route:url===location.href?route:null}),()=>reply({route:null}));return true;}
    if(msg?.op!=="layout_diagnostic")return false;const s=modeView.snapshot();
    reply({version:chrome.runtime.getManifest().version,viewport:[innerWidth,innerHeight],enabled,active,documentHidden:document.hidden,entryVisible:host.isConnected&&!host.hidden,...lastLayout,pairing:{matched:modeMatched,widget:globalThis.__plaPairingDiagnostic?.()||null},mode:{engine:"cos-port",connected:s.connected,available:s.available,mode:s.available?s.mode:null,planAvailable:s.planAvailable}});return false;
  });
})();
