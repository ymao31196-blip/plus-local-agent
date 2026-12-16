(() => {
  // Monitor never reads transcript. Goal/Loop may transfer only the explicitly
  // authorized run's original draft and fresh response to an owned helper.
  if (globalThis.__plaCompanionEntry || globalThis.__plaJudgePage) return;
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
    .mode-label{font-size:11px;font-weight:550;opacity:.72;white-space:nowrap}
    .mode-options{display:flex;align-items:center;gap:3px;flex-wrap:wrap;min-width:0}
    .mode-option{display:inline-flex;align-items:center;gap:5px;justify-content:center;padding:4px 8px;box-sizing:border-box;min-height:27px;white-space:nowrap;border:1px solid transparent;border-radius:7px;background:transparent;color:inherit;opacity:.76;font:500 12px/1.35 system-ui,sans-serif;cursor:pointer}
    .mode-option:hover{background:color-mix(in srgb,currentColor 7%,transparent);opacity:1}
    .mode-option[aria-checked=true]{opacity:1;color:inherit;font-weight:650;border-color:color-mix(in srgb,var(--accent) 50%,transparent);background:color-mix(in srgb,var(--accent) 13%,transparent)}
    .mode-option svg{width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
    .mode-option[aria-checked=true] svg{color:var(--accent)}
    .mode-preview{margin-left:auto;border:1px solid color-mix(in srgb,currentColor 16%,transparent);border-radius:5px;padding:2px 5px;font-size:10px;opacity:.72;white-space:nowrap}
    .mode-preview[data-complete=true]{color:var(--green);border-color:color-mix(in srgb,var(--green) 40%,transparent);opacity:1;font-weight:650}
    .task-timer{flex:none;font-size:11px;font-variant-numeric:tabular-nums;white-space:nowrap;opacity:.72;min-width:6.1em;text-align:right}
    .task-timer[data-running=true]{opacity:1;color:var(--accent);font-weight:600}
    .mode-action{font:600 11px/1.4 system-ui,sans-serif;color:inherit;background:color-mix(in srgb,var(--accent) 12%,transparent);border:1px solid color-mix(in srgb,var(--accent) 40%,transparent);border-radius:6px;padding:4px 7px;cursor:pointer;white-space:nowrap}
    .mode-action:disabled{opacity:.45;cursor:not-allowed}.mode-action[data-running=true]{color:var(--red);background:transparent;border-color:color-mix(in srgb,var(--red) 45%,transparent)}
    .mode-plan{font-size:12px;padding:0 0 6px;max-height:120px;overflow:auto}.mode-plan summary{cursor:pointer;opacity:.85}.mode-plan ol{padding-left:19px;margin:5px 0}.mode-plan li{padding:2px 0;overflow-wrap:anywhere}.mode-plan li[data-status=completed]{color:var(--muted)}.mode-plan li[data-status=in_progress]{color:var(--accent)}
    .mode-plan[data-review=true]{max-height:220px}.mode-plan textarea{box-sizing:border-box;display:block;width:100%;min-height:58px;resize:vertical;font:inherit;color:inherit;background:transparent;border:1px solid var(--line);border-radius:5px;padding:5px}
    :host([data-layout=brief]) .mode-row{gap:3px 6px;padding:4px 0 6px}
    :host([data-layout=brief]) .mode-option{padding:3px 5px;min-height:25px}
    :host([data-theme=dark]){--surface:#262b36;--text:#ecedf1;--muted:#b2b9c7;--line:#424959;--green:#6bc9a9;--red:#ef9197;--amber:#e0bb79;--accent:#a6b4ef}
    @media(prefers-color-scheme:dark){:host(:not([data-theme=light])){--surface:#262b36;--text:#ecedf1;--muted:#b2b9c7;--line:#424959;--green:#6bc9a9;--red:#ef9197;--amber:#e0bb79;--accent:#a6b4ef}}
  `;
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
  const scopeLabel=span("scope","待匹配");
  header.append(span("brand","PLA"),scopeLabel,dot,label,latest,metrics,span("arrow","›"));
  button.append(header);
  // Goal selection arms the next native user send after informed consent.
  // It never sends a first message. Other modes keep their explicit start.
  const modes=[
    {id:"chat",name:"Chat",description:"普通聊天",icon:"M3 3.5h10v7H7l-3 3v-3H3z"},
    {id:"plan",name:"Plan",description:"规划步骤与执行顺序",icon:"M4 4h8M7 8h5M7 12h5M3 8h1M3 12h1"},
    {id:"goal",name:"Goal",description:"持续围绕明确目标推进",icon:"M8 2a6 6 0 1 0 0 12 6 6 0 1 0 0-12 M8 5a3 3 0 1 0 0 6 3 3 0 1 0 0-6 M8 8h.01"},
    {id:"loop",name:"Loop",description:"迭代执行与检查",icon:"M12 5a5 5 0 0 0-9 2M12 2v3H9M4 11a5 5 0 0 0 9-2M4 14v-3h3"},
  ];
  const shell=document.createElement("div");shell.className="shell";
  const modeRow=document.createElement("div");modeRow.className="mode-row";
  const options=document.createElement("div");options.className="mode-options";options.setAttribute("role","radiogroup");options.setAttribute("aria-label","PLA 模式");
  const preview=span("mode-preview","普通聊天");preview.setAttribute("role","status");
  const taskTimer=span("task-timer","计时 --:--");taskTimer.setAttribute("role","timer");taskTimer.setAttribute("aria-live","off");
  const nativeTaskClock=new PlaTaskTime.NativeTaskClock();
  const modeAction=document.createElement("button");modeAction.type="button";modeAction.className="mode-action";modeAction.hidden=true;modeAction.textContent="启动并发送";
  const cancelPlan=document.createElement("button");cancelPlan.type="button";cancelPlan.className="mode-action";cancelPlan.hidden=true;cancelPlan.textContent="取消计划";
  const goalObjectiveButton=document.createElement("button");goalObjectiveButton.type="button";goalObjectiveButton.className="mode-action";goalObjectiveButton.hidden=true;
  const obligationButton=document.createElement("button");obligationButton.type="button";obligationButton.className="mode-action";obligationButton.hidden=true;obligationButton.textContent="待办";
  obligationButton.title="查看本窗口停止后仍待核验的任务范围，不重新授权或自动恢复。";
  // Explicit user-entered objective, separate from the unchanged first
  // native message. Keep only in this document and never re-arm a task.
  const savedGoals=new Map();
  const pairAction=document.createElement("button");pairAction.type="button";pairAction.className="mode-action";pairAction.hidden=true;pairAction.textContent="匹配并发送";
  pairAction.title="发送一次只读会话身份验证消息；不会执行文件操作或启动Goal循环，需要当前输入框为空。";
  const planView=document.createElement("details");planView.className="mode-plan";planView.hidden=true;
  const planCaption=document.createElement("summary"), planSteps=document.createElement("ol");planView.append(planCaption,planSteps);
  let workflow=null,modeMatched=false,editVersion=0,writing=false,lastSteps="",telemetry="unknown",lastWorkflowPreflight={reason:"not_checked"},goalArmed=false,goalPending=null,goalTransition="not_enabled";
  let pairingRun=null,pairingStatus="",pairingOnline=false;
  const workflowStates={idle:"待启动",native_pending:"等待确认首条消息",composer_wait:"等待原生输入区就绪",starting:"核验窗口",waiting:"等待原生回复",streaming:"等待原生回复 · 正在生成",reply_wait:"等待读取本轮最终正文",settling:"核验结束状态",idle_settling:"原生已空闲 · 核验回复稳定",generation_resumed:"原生恢复生成 · 已撤销辅助判断",context_ready:"已获取回复 · 整理任务上下文",judge_temporary:"确认临时会话模式",judge_intro:"核验临时会话介绍",judge_composer:"等待临时会话输入区",judge_sending:"正在填入上下文",judge_draft:"上下文已填入 · 核验发送",judge_receipt:"已点击发送 · 等待原生回执",judging:"上下文已送达 · 临时会话判断中",judge_send_unconfirmed:"临时会话发送未确认",context_limit:"上下文超过安全长度",plan_finished:"本轮计划已回复",local_busy:"等待工具或本地后台任务",complete:"任务已完成",blocked:"需要人工处理",stopped:"已停止",focus_lost:"工作中失去焦点，已暂停",tab_hidden:"工作中切换标签页，已暂停",entry_closed:"入口关闭，已停止",user_interrupted:"用户操作，已停止",navigation:"会话已切换",not_ready:"窗口未就绪",occupied:"此会话已有运行",unavailable:"窗口租约已失效",native_changed:"原生状态改变，已暂停",send_uncertain:"发送未确认，Goal已暂停",draft_required:"需要安全的非空草稿",draft_present:"检测到草稿或附件",judge_failed:"临时判断失败，已暂停",limit:"已达8轮上限",main_timeout:"主回复等待超时",judge_timeout:"临时会话判断超时",total_limit:"已达60分钟运行上限",assistant_wait:"等待识别本轮助手消息",page_wait:"等待页面恢复",receipt_wait:"本轮发送回执暂不可见"};
  const observationLabels={not_observed:"尚未观察",native_stream:"仍在生成",assistant_not_new:"未识别本轮助手消息",user_not_confirmed:"本轮用户消息暂不可见",terminal_missing:"未找到本轮结束操作或生成→空闲证据",idle_edge_candidate:"已观察原生生成→空闲转换",terminal_candidate:"已识别本轮结束操作",turn_busy:"工具或审批仍在等待",composer_not_ready:"原生输入区存在草稿、附件或未就绪",page_error:"页面存在错误或弹窗",ambiguous_stop:"多个停止控件",interrupted:"生成中断",waiting:"等待新回复"};
  function renderTaskTimer(){
    const now=Date.now(),run=workflow?.run,start=run?.start??goalPending?.start;
    let value=null,kind="";
    if(Number.isFinite(start)){
      nativeTaskClock.suppress();value={seconds:PlaTaskTime.elapsedSeconds(start,now),running:true};kind="本次工作流总耗时（包含辅助判断和等待人工）";
    }else{
      value=nativeTaskClock.read(now);
      if(value)kind="本轮原生生成观察耗时（不代表任务验收）";
      else if(Number.isFinite(workflow?.state?.diagnostic?.elapsedSeconds)){value={seconds:workflow.state.diagnostic.elapsedSeconds,running:false};kind="上次工作流总耗时";}
    }
    const label=value?(value.running?"计时 ":"耗时 ")+PlaTaskTime.formatElapsed(value.seconds):"计时 --:--";
    if(taskTimer.textContent!==label)taskTimer.textContent=label;
    taskTimer.dataset.running=String(!!value?.running);taskTimer.title=kind||"发送任务后自动计时；空闲时不计时。";
  }
  function sampleTaskTimer(){
    if(!active||!valid())return;
    if(!workflow?.run&&!goalPending){
      const editor=D.resolve(),stops=D.stopControls(editor);
      nativeTaskClock.sample(Date.now(),stops.length===1?"generating":stops.length===0&&D.writable(editor)?"idle":"unknown");
    }
    renderTaskTimer();
  }
  function renderWorkflow(state={status:"idle",steps:[],round:0}){
    const running=!!workflow?.run||!!goalPending, locked=goalLocked(),normal=selectedMode==="chat";
    const reviewing=workflow?.run?.phase==="plan_review"&&selectedMode==="plan";
    Object.assign(workflowStates,{plan_generating:"临时会话规划中",plan_review:"计划待确认",plan_invalid:"计划为空或超过限制",plan_queued:"计划已排队 · 等待当前回复",plan_queue_settling:"计划已排队 · 核验原生空闲",plan_sending:"提交完整计划",plan_checkpoint:"等待下一检查点",plan_finished:"已执行全部计划检查点"});
    Object.assign(workflowStates,{human_pending:"等待确认用户新指令",human_wait:"等待用户发送新指令",blocked:"需要人工处理 · 可发送新指令",judge_failed:"临时判断失败 · 可发送新指令",user_interrupted:"已停止生成 · 续发停止"});
    Object.assign(workflowStates,{repeat_pause:"连续三轮答复重复 · 等待新指令",loop_retry:"Loop 拒绝提前结束 · 重新判断",loop_stop_refused:"Loop 三次判断均要求结束 · 已暂停",loop_evidence_missing:"Loop 缺少本轮精确 MCP 回执 · 已暂停"});
    workflowStates.judge_account_changed="临时会话账户状态异常";
    workflowStates.finish_review="候选完成 · 独立验收复核";
    workflowStates.finish_unresolved="Finish申报仍有待核验事项 · 可发送新指令";
    Object.assign(workflowStates,{judge_model:"等待临时会话模型就绪",judge_native_ready:"核验临时会话原生输入环境",judge_streaming:"临时会话正在输出",judge_settling:"核验临时会话最终结果"});
    workflowStates.judge_source_wait="辅助结果待提交 · 核验原主会话";
    workflowStates.judge_delivery_wait="辅助结果已生成 · 等待提交确认";
    workflowStates.judge_route_wait="等待临时会话身份稳定";
    const issueText=state.status==="draft_required"&&lastWorkflowPreflight.reason!=="ready"?pairRejectLabels[lastWorkflowPreflight.reason]:null;
    const receiptLabels={no_user_row:"未识别新用户消息",old_user_row:"未出现新用户消息",text_mismatch:"新消息与草稿不一致"};
    const diagnostic=workflow?.diagnostic(),observation=diagnostic&&observationLabels[diagnostic.observation];
    const startFailures={document:"源文档身份不符",route:"会话标识无效",source_tab_unavailable:"无法获取源标签",source_navigation_pending:"源标签正在导航或已丢弃",source_route_changed:"源会话地址已变化",source_document_unconfirmed:"源文档未确认运行",context_invalid:"任务上下文无效",mode:"模式无效",occupied:"此会话已有运行",unavailable:"后台暂不可用"};
    const timeoutDetail=state.status==="main_timeout"&&observation?"："+(diagnostic.previousStatus==="reply_wait"?"未获取最终正文":observation):state.status==="judge_timeout"&&diagnostic?"："+(workflowStates[diagnostic.previousStatus]||"等待临时会话"):"";
    const statusText=state.status==="native_unconfirmed"?"首条发送未确认："+(receiptLabels[lastWorkflowPreflight.confirmation?.reason]||"无法核验"):state.status==="debugger_cancelled"?"浏览器调试已取消，停止续发":state.status==="transport_wait"?"等待扩展后台恢复":state.status==="judge_waiting"?"等待临时会话就绪":state.status==="ending"?"等待原生结束信号":issueText||(workflowStates[state.status]||"已暂停")+timeoutDetail;
    const goalResult=normal&&state.mode==="goal"&&state.status!=="idle";
    preview.textContent=goalResult?statusText:normal?"普通聊天":goalArmed&&!running?"Goal已开启 · 正常发送":(state.status==="idle"&&!routeId(location.pathname)?"先建立聊天":(selectedMode==="goal"&&!running?"Goal已暂停 · ":"")+statusText+(state.round?" · "+state.round+"/8":""));
    preview.dataset.complete=String(goalResult&&state.status==="complete");
    const helperFailures={preflight_changed:"发送前页面或编辑器改变",insert_failed:"原生插入失败",mode_changed:"临时模式或页面归属改变",editor_missing:"未重新找到唯一可写编辑器",draft_missing:"写入后的草稿未出现",draft_mismatch:"草稿正文与原文不同",draft_layout_mismatch:"草稿空白或换行结构无法核验",draft_escape_mismatch:"草稿出现未确认的 Markdown 转义",native_error:"存在原生错误或弹窗",native_busy:"原生正在生成",attachment:"检测到附件",send_missing:"未找到原生发送按钮",send_ambiguous:"存在多个发送按钮",send_disabled:"发送按钮未启用",permit_refused:"发送授权未通过",click_error:"原生点击异常",receipt_missing:"点击后未取得精确用户消息回执",receipt_text_mismatch:"已点击发送，但新用户消息正文未通过核验"};
    Object.assign(helperFailures,{helper_user_edit:"临时会话被手动编辑",helper_user_control:"临时会话原生控件被操作",helper_tool:"临时会话出现工具活动",helper_interrupted:"临时会话生成被中断",helper_native_state:"临时会话原生状态无法核验",source_changed:"来源主回复未通过核验",result_format:"辅助结果格式或票据不符",result_delivery:"辅助结果提交未确认",invalid_result:"辅助结果无效",error:"临时会话处理异常",timeout:"临时会话超时"});
    Object.assign(helperFailures,{helper_route_changed:"临时会话地址离开已授权生命周期",helper_document_changed:"临时会话原始文档已丢失或重新加载",helper_discarded:"临时会话被浏览器丢弃",helper_mode_off:"临时会话原生控件明确显示模式已关闭",helper_send_lost:"临时会话发送许可状态丢失"});
    helperFailures.helper_route_wait="临时会话身份或模式未能在期限内确认";
    preview.title=(selectedMode==="goal"&&!running&&!goalArmed?"Goal已暂停，点击Goal重新开启或切回Chat。"+statusText:"PLA窗口工作流，独立于工具会话匹配。辅助判断不等于验收。")+(diagnostic?" 最后阶段："+diagnostic.phase+"；"+(observation||diagnostic.observation)+"；先前状态："+(workflowStates[diagnostic.previousStatus]||diagnostic.previousStatus)+"；已观察正文 "+diagnostic.progressChars+" 字符；已归档 "+diagnostic.contextRounds+" 轮；历史参考 "+diagnostic.historyReferences+" 条；运行 "+diagnostic.elapsedSeconds+" 秒。":"")+(diagnostic?.readiness?" 生成已观测："+(diagnostic.readiness.witnessed?"是":"否")+"；原生空闲语音："+(diagnostic.readiness.idleVoice?"是":"否")+"；回复动作："+(diagnostic.readiness.action?"是":"否")+"。":"")+(helperFailures[diagnostic?.helperFailure]?" 临时投递断点："+helperFailures[diagnostic.helperFailure]+"。":"");
    preview.title="PLA v"+chrome.runtime.getManifest().version+" · "+preview.title;
    const trace=diagnostic?.helperTrace;
    if(trace){
      const routeLabels={address_invalid:"地址无法解析",origin_invalid:"站点或来源不符",path_invalid:"会话路径形状不支持",mode_conflict:"临时模式参数冲突",mode_off:"临时模式参数明确非开启",marker_conflict:"启动标记冲突",bootstrap_changed:"发送前启动页身份改变",conversation_changed:"会话ID已改变",tab_unavailable:"标签元数据暂不可用",tab_loading:"正在导航",bootstrap_wait:"等待专用启动页",stale_report:"页内报告早于当前地址",route_pending:"原生会话ID暂不可见",mode_unconfirmed:"临时模式缺少正向证据",document_wait:"原文档未响应或身份暂不明确",document_refused:"原文档拒绝核验",discarded:"标签已丢弃",ready_query:"地址标志已确认",ready_control:"原生临时控件与回执补证"};
      const deliveries={pending:"未领取",claimed:"已领取",sending:"已消费发送许可",accepted:"已收到真实用户消息"},states={opening:"创建中",waiting:"等待领取",generating:"等待原生结果",ready:"结果已提交",failed:"失败"},kinds={plan:"计划",goal:"目标",loop:"循环",finish:"完成复核"};
      preview.title+=" 辅助任务："+(kinds[trace.kind]||"判断")+" / "+(states[trace.stage]||"未知")+" / 第"+trace.attempt+"次；发送："+(deliveries[trace.delivery]||"未知")+"；原文档："+(trace.prepared?"已准备":"未准备")+"；会话ID："+(trace.bound?"已绑定":"未绑定")+"；输出："+(trace.responseObserved?"已观察":"未观察")+"；身份核验："+(routeLabels[trace.route]||"尚未确认")+"；最近采样剩余 "+trace.remaining+" 秒。";
    }
    modeAction.hidden=normal||selectedMode==="goal"&&!locked;modeAction.disabled=!running&&!locked&&(!routeId(location.pathname)||!!pairingRun);modeAction.dataset.running=String(running||locked);
    if(startFailures[diagnostic?.startFailure])preview.title+=" 窗口核验断点："+startFailures[diagnostic.startFailure]+"。";
    const obligation=diagnostic?.obligation;
    if(obligation)preview.title+=" 完成义务："+({pending:"待核验",verifying:"独立复核中",held:"保留待核验事项（不自动恢复）",verified:"双重模型复核通过"}[obligation.status]||"待核验")+"；已观察 "+obligation.observedRounds+" 轮。模型复核不等于实际工具验收。";
    if(obligation?.finish)preview.title+=" 本轮独立组件回执："+obligation.finish.observedCalls+"条；Finish申报："+obligation.finish.noticeCount+"次。"+(obligation.finishUnresolved?"申报包含剩余、未核验或冲突事项。":"")+"申报检查数为模型自述，不代表实际检查通过。";
    obligationButton.hidden=running||locked||workflow?.lastObligation?.path!==location.pathname||!workflow?.lastObligation;
    if(state.status==="judge_account_changed")preview.title+=" ChatGPT提示账户切换。请先确认主会话与临时会话的账户和工作区，恢复正常后重新开启任务；PLA已释放旧授权，不会自动重发。";
    if(diagnostic?.helperFailure==="native_initializing")preview.title+=" 临时投递断点：原生模型或输入环境尚未稳定。";
    modeAction.textContent=reviewing?(workflow.run.queueAnchor?"确认并排队":"确认并发送"):running||locked?(selectedMode==="plan"?"停止跟踪":"停止续发"):selectedMode==="plan"?"生成计划":"启动并发送";
    cancelPlan.hidden=!reviewing;
    goalObjectiveButton.hidden=!goalArmed||running;
    const savedGoal=savedGoals.get(routeId(location.pathname));
    goalObjectiveButton.textContent=savedGoal?"修改目标":"设置目标";
    goalObjectiveButton.title=savedGoal?"已设定独立目标："+savedGoal:"可选：明确整个长期目标；首条原生消息保持原样。不设置则根据本次指令和有限历史判断。";
    modeAction.title=running||locked?"停止PLA后续发送，不取消ChatGPT当前生成或Runtime任务；Goal运行时锁定模式，人工新指令可以直接发送。":"发送当前草稿；Goal/Loop经确认后把本次目标、新回复送给独立临时会话判断。普通标签切换继续工作，导航或无法核验时停止；至多8轮、60分钟。";
    const steps=normal?[]:state.steps||[], key=reviewing?"review:"+JSON.stringify(state.planStages):JSON.stringify(steps);
    if(lastSteps!==key){
      lastSteps=key;planSteps.replaceChildren();
      if(reviewing){
        for(const [i,value] of workflow.run.planStages.entries()){
          const li=document.createElement("li"),field=document.createElement("textarea");
          field.value=value;field.maxLength=10000;field.setAttribute("aria-label","编辑计划第 "+(i+1)+" 阶段");field.addEventListener("input",()=>workflow.editPlan(i,field.value));
          const remove=document.createElement("button");remove.type="button";remove.textContent="删除阶段";remove.className="mode-action";remove.disabled=workflow.run.planStages.length<=1;remove.addEventListener("click",event=>{if(event.isTrusted)workflow.removePlan(i);});
          li.append(field,remove);planSteps.append(li);
        }
        planView.open=true;
      }else for(const item of steps){const li=document.createElement("li");li.dataset.status=item.status;li.textContent=({pending:"待办",in_progress:"进行中",completed:"回复已确认"}[item.status]||"未知")+" · "+item.title;planSteps.append(li);}
    }
    planView.dataset.review=String(reviewing);
    planView.hidden=!reviewing&&!steps.length;
    if(reviewing)planCaption.textContent="计划预览 · 可编辑，确认后执行";
    else if(steps.length)planCaption.textContent=`计划 · ${steps.filter(s=>s.status==="completed").length}/${steps.length}（原生回复凭证）`;
    else planView.open=false;
    renderTaskTimer();
  }
  const modeButtons=[];
  let selectedMode="chat";
  // Goal authorization is never restored from the UI preference map.
  const modeByConversation=new Map();
  function goalLocked(){return goalArmed||!!goalPending||workflow?.run?.mode==="goal";}
  function renderMode(id){
    selectedMode=id;
    for(const [i,control] of modeButtons.entries()){
      const selected=modes[i].id===id;
      control.setAttribute("aria-checked",String(selected));control.tabIndex=selected?0:-1;
    }
    renderWorkflow(workflow?.state);
  }
  function selectMode(id){
    checkNavigation();
    if(goalLocked())return;
    if(id===selectedMode&&!(id==="goal"&&!goalArmed&&!goalPending&&!workflow?.run))return;
    if(id==="goal"){
      const path=location.pathname;
      if(!routeId(path)||!active||!enabled||!valid()||!host.isConnected||host.hidden||pairingRun){
        goalTransition=!routeId(path)?"route_required":pairingRun?"pairing_busy":"entry_unavailable";
        if(!workflow.run&&selectedMode==="chat"){
          lastWorkflowPreflight={reason:!routeId(path)?"route":pairingRun?"busy":"extension_inactive"};
          workflow.emit("draft_required",{mode:"goal",round:0});
        }
        return;
      }
      if(!window.confirm("开启 Goal 后，请照常发送你的任务。默认将当前会话中已渲染的有限历史消息（首条用户参考及近期消息，最多24条/10000字符）、本次启动指令、人工新指令、每轮新回复和自动续发组织为上下文，发送至独立 ChatGPT 临时会话判断整体任务，并按结果自动续发；候选完成还需新临时会话独立复核。停止后在浏览器会话内保留本次任务范围及待核验状态（最多24条记录，不自动恢复）。不读取其他会话、隐藏状态或附件。人工新指令优先，编辑输入框不会停止，运行期间锁定 Goal；任务完成后切回 Chat。运行期间可对工作标签使用浏览器调试权限保持焦点和防丢弃，结束后释放，不抢占活动标签。不改写首条消息，历史不扩大授权。最多8轮、60分钟；点击原生停止生成或PLA停止续发可退出。是否开启？")){goalTransition="consent_declined";return;}
      // Confirmation may briefly change focus/visibility. Arming does not
      // read the draft, acquire a lease or send anything. Foreground and
      // composer validation belong to the actual authorised native send.
      if(path!==location.pathname||!enabled||!valid()||pairingRun){goalTransition="activation_invalidated";return;}
    }
    if(goalArmed&&id!=="goal")goalTransition="mode_changed";
    if(id==="chat"&&pairingRun&&!pairingRun.workflowId)stopPair("匹配已取消");
    goalArmed=false;goalPending=null;workflow?.reset();
    goalArmed=id==="goal";
    if(goalArmed)goalTransition="armed";
    const key=routeId(location.pathname);
    if(key){
      modeByConversation.delete(key);modeByConversation.set(key,id==="goal"?"chat":id);
      if(modeByConversation.size>64)modeByConversation.delete(modeByConversation.keys().next().value);
    }
    renderMode(id);renderPair();
  }
  for(const [i,mode] of modes.entries()){
    const control=document.createElement("button");control.type="button";control.className="mode-option";control.setAttribute("role","radio");
    control.setAttribute("aria-label",mode.name);control.title=mode.description+(mode.id==="chat"?" · 原生聊天，不自动发送任何消息":mode.id==="goal"?" · 开启后照常发送；新回复交给临时会话判断，完成自动关闭":" · 单独点击启动才会发送消息");
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 16 16");svg.setAttribute("aria-hidden","true");
    const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",mode.icon);svg.append(path);control.append(svg,span("mode-name",mode.name));
    control.addEventListener("mousedown",event=>{const editor=document.activeElement;if(event.button===0&&editor!==host&&(editor?.matches('textarea')||editor?.isContentEditable))event.preventDefault();});
    control.addEventListener("click",event=>{event.preventDefault();event.stopPropagation();if(event.isTrusted)selectMode(mode.id);});
    control.addEventListener("keydown",event=>{
      if(event.key==="Enter"||event.key===" "){event.stopPropagation();return;}
      const next=event.key==="ArrowRight"||event.key==="ArrowDown"?(i+1)%modes.length:event.key==="ArrowLeft"||event.key==="ArrowUp"?(i+modes.length-1)%modes.length:event.key==="Home"?0:event.key==="End"?modes.length-1:null;
      if(next===null||!event.isTrusted)return;
      event.preventDefault();event.stopPropagation();if(goalLocked())return;selectMode(modes[next].id);modeButtons[next].focus();
    });
    modeButtons.push(control);options.append(control);
  }
  renderMode(selectedMode);
  modeRow.append(span("mode-label","模式"),options,preview,taskTimer,modeAction,goalObjectiveButton,cancelPlan,pairAction,obligationButton);shell.append(button,modeRow,planView);root.append(style,shell);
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
  let placementTimer = null, refreshTimer = null, workflowTimer = null, layoutTimer = null, observer = null, lastPath = "",lastSessionUrl="";
  function routeId(path) {
    // A Temporary Chat may have a native /c/ route too. It must never bind
    // ordinary local tool activity or start a recursive driver.
    return path===location.pathname?PlaSessionIdentity.mainId(location.href):null;
  }
  async function routeDigest(path) {
    return PlaSessionIdentity.digest(routeId(path));
  }
  function checkNavigation() {
    if(lastPath===location.pathname&&lastSessionUrl===location.href)return false;
    lastSessionUrl=location.href;
    lastPath=location.pathname;generation++;checking=false;
    stopPair("");pairingStatus="";
    if(goalArmed||goalPending||workflow?.run?.mode==="goal")goalTransition="navigation";
    goalArmed=false;goalPending=null;nativeTaskClock.reset();workflow?.reset();modeMatched=false;
    renderMode(modeByConversation.get(routeId(lastPath))||"chat");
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
    const knownCounts=connected&&Number.isSafeInteger(data.running)&&Number.isSafeInteger(data.queued);
    telemetry=connected&&(data.pending_tools===true||knownCounts&&data.running+data.queued>0)?"busy":knownCounts&&data.pending_tools===false?"idle":"unknown";
    pairingOnline=state==="connected"&&data.scope==="unmatched";
    if(connected&&pairingRun)stopPair("已匹配");
    renderPair();
    renderWorkflow(workflow?.state);
    scopeLabel.textContent=connected?"当前会话":data?.binding_state==="conflict"?"匹配冲突":"待匹配";
    scopeLabel.title=connected?({exact:"原生会话标识精确匹配",widget:"真实工具组件回执匹配",challenge:"一次性只读挑战匹配",confirmed:"用户确认绑定"})[data.match_method]||"已验证会话":data?.binding_state==="conflict"?"同一本地会话不能同时绑定到其他聊天，请核对侧栏配对。":"等待当前聊天的工具回执，不显示其他会话的活动。";
    const count=n=>Number.isSafeInteger(n)&&n>=0?n:null;
    const running=connected?count(data.running):null, queued=connected?count(data.queued):null;
    const activeTasks=(running??0)+(queued??0)>0;
    metrics.dataset.active=String(activeTasks);
    metrics.textContent=connected&&data.pending_tools===true?"工具执行中":running===null || queued===null ? "后台状态未知" : activeTasks ? `运行 ${running} · 排队 ${queued}` : "无后台任务";
    if (!connected) metrics.textContent=state==="connected"?(routeId(location.pathname)?(pairingStatus||"等待工具回执"):"尚无会话"):"后台 —";
    const verified=connected?globalThis.__plaTurnToolEvidence?.()||0:0;
    if(verified>0)metrics.textContent+=` · 本轮已核验 ${verified} 次`;
    const tool=connected?data.latest_tool:null;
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
  }
  function valid() { try { return !!chrome.runtime.id; } catch { return false; } }
  function pause(remove) {
    if(pairingRun)stopPair("匹配已暂停");
    // Only actual document/extension teardown revokes a workflow. Tab
    // visibility is a presentation concern, handled separately below.
    if(remove)disarmGoal("entry_closed");
    if(goalPending)cancelPendingGoal("entry_closed");
    workflow?.stop("entry_closed");nativeTaskClock.reset();
    active = false;
    generation++;
    checking = false;
    clearInterval(placementTimer); clearInterval(refreshTimer); clearInterval(workflowTimer); clearTimeout(layoutTimer);
    placementTimer = refreshTimer = workflowTimer = layoutTimer = null;
    observer?.disconnect(); observer = null;
    sizeObserver?.disconnect();sizeObserver=null;watchedSurface=null;
    if (remove) {host.remove();flowAnchor=null;rejectedFlow=null;rejectedIntegrated=null;}
  }
  async function refresh() {
    checkNavigation();
    if (!active || checking || document.hidden&&!workflow?.run&&!goalPending&&!pairingRun) return;
    const epoch = generation;
    const path=location.pathname;
    checking = true;
    try {
      const route=await routeDigest(path);
      if(epoch!==generation || path!==location.pathname || !active)return;
      const result = await chrome.runtime.sendMessage({op:"status",route,observeTools:!!workflow?.run});
      if (epoch === generation && active && path===location.pathname) update(result || {state:"bridge_unavailable"});
    } catch {
      if (epoch === generation && active && path===location.pathname) update({state:"bridge_unavailable"});
      if (!valid()) pause(true);
    } finally {
      if(checkNavigation())refresh();
      else if (epoch === generation) { checking = false; scheduleLayout(); }
    }
  }
  const controls = "button,a[href],input,textarea,select,[contenteditable],[role=button],[role=menuitem],[role=dialog]";
  const D=PlaDom;
  const visibleRect=D.viewportRect,visibleAll=D.visibleAll,usable=D.usable;
  const findComposer=()=>D.resolve(lastLayout);
  const sendSelector=D.sendSelector,stopSelector=D.stopSelector,failSelector=D.failSelector;
  const nativeEditor=()=>{const editor=D.resolve();return D.writable(editor)?editor:null;};
  const draftText=D.draft,hasDraft=D.hasDraft;
  function modeSurface(editor){return composerBoundary(editor)?.surface||null;}
  const attachmentObservation=D.attachments;
  const attachmentPresent=surface=>attachmentObservation(surface).blocked;
  function nativeBaseIssue(requireEntry=true,requireForeground=true){
    if(!active||!enabled||!valid())return "extension_inactive";
    if(requireForeground&&(document.hidden||!document.hasFocus()))return "not_foreground";
    if(requireEntry&&(!host.isConnected||host.hidden))return "entry_unmounted";
    if(visibleAll('[aria-modal=true],dialog[open]').length)return "modal";
    if(visibleAll(failSelector).length)return "visible_error";
    return null;
  }
  function nativeBaseSafe(){return nativeBaseIssue()===null;}
  let lastPairPreflight={reason:"not_checked"};
  const pairRejectLabels={
    extension_inactive:"入口未就绪",not_foreground:"请保持聊天页在前台",entry_unmounted:"未确认输入区域",
    modal:"请关闭弹窗",visible_error:"页面存在错误或重试控件",offline:"会话连接未就绪",
    busy:"正在生成或工作流运行",editor:"未识别唯一可编辑输入框",surface:"未确认完整输入区",
    draft:"需空白输入框",attachment:"检测到附件或上传预览",send:"原生发送控件未就绪",route:"尚无明确会话",too_long:"任务超过文本上限",draft_required:"等待非空任务",draft_present:"检测到新草稿"
  };
  function nativeSafe(){return nativeBaseSafe();}
  function renderPair(){
    pairAction.hidden=selectedMode==="chat"||selectedMode==="goal"||!!pairingRun?.workflowId||!pairingRun&&(!pairingOnline||!routeId(location.pathname)||modeMatched||!!workflow?.run||goalArmed||!!goalPending);
    pairAction.textContent=pairingRun?"取消匹配":"匹配并发送";
    pairAction.dataset.running=String(!!pairingRun);
    if(pairingOnline&&!modeMatched&&routeId(location.pathname))metrics.textContent=pairingStatus||"等待工具回执";
  }
  function stopPair(status){
    const run=pairingRun;
    pairingRun=null;pairingStatus=status||"";
    if(run?.route&&valid())chrome.runtime.sendMessage({op:"pairing_cancel",route:run.route,turn:run.turn}).catch(()=>{});
    renderPair();
  }
  function pairCurrent(run){
    const owner=run.workflowId?workflow?.run?.id===run.workflowId:!workflow?.run;
    const foregroundRequired=!run.workflowId&&!run.sent;
    return pairingRun===run&&run.path===location.pathname&&!!routeId(run.path)&&Date.now()<run.expires&&nativeBaseIssue(foregroundRequired,foregroundRequired)===null&&owner&&editVersion===run.editVersion;
  }
  function capturePair(){
    lastPairPreflight={reason:"checking"};
    const reject=reason=>{lastPairPreflight.reason=reason;return null;};
    const issue=nativeBaseIssue();
    if(issue)return reject(issue);
    if(modeMatched||!pairingOnline)return reject("offline");
    if(goalArmed||goalPending||workflow?.run||visibleAll(stopSelector).length)return reject("busy");
    const editor=nativeEditor(),surface=editor&&modeSurface(editor);
    if(!editor)return reject("editor");
    if(!surface)return reject("surface");
    if(hasDraft(editor))return reject("draft");
    lastPairPreflight.attachments=attachmentObservation(surface);
    if(lastPairPreflight.attachments.blocked)return reject("attachment");
    const send=visibleAll(sendSelector);
    lastPairPreflight.sendCount=send.length;lastPairPreflight.usableSend=send.filter(usable).length;
    if(send.some(usable))return reject("send");
    lastPairPreflight.reason="ready";
    return editor;
  }
  async function startPair(){
    if(!["plan","loop"].includes(selectedMode))return;
    if(pairingRun){stopPair("已取消匹配");return;}
    checkNavigation();
    const editor=capturePair(),path=location.pathname;
    if(!editor||!routeId(path)){
      if(!routeId(path))lastPairPreflight.reason="route";
      pairingStatus=pairRejectLabels[lastPairPreflight.reason]||"匹配预检未通过";renderPair();return;
    }
    const turn=Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,"0")).join("");
    const run={path,turn,route:null,editor,editVersion,expires:Date.now()+180000};
    pairingRun=run;pairingStatus="核验匹配条件";renderPair();
    try{
      run.route=await routeDigest(path);
      if(!run.route||!pairCurrent(run))return;
      const start=await chrome.runtime.sendMessage({op:"pairing_start",route:run.route,turn});
      if(!pairCurrent(run))return;
      if(!start?.ok){stopPair(({occupied:"已有匹配请求",navigation:"页面已变化",unavailable:"本地桥或Runtime不可用",not_ready:"会话状态已变化"})[start?.reason]||"匹配未就绪");return;}
      if(capturePair()!==editor){stopPair(pairRejectLabels[lastPairPreflight.reason]||"输入区已变化");return;}
      // Explicit single-message diagnostic. No user draft is read or replaced
      // beyond checking that the editor is empty after the user's click.
      const prompt='[PLA 会话身份验证] 这是一次只读配对检查，不是开发任务。请使用 PLA-TEST 的 capability_invoke 调用 runtime.browser_mode_report，参数为 '+JSON.stringify({turn,mode:"goal",decision:"complete",steps:[]})+'。仅报告一次，不执行其他任务，不启动Goal循环。';
      const baseline=D.capture(false,modeSurface);
      const sent=!!baseline&&baseline.editor===editor&&await D.submit(prompt,baseline,()=>pairCurrent(run),modeSurface,v=>writing=v,{authorize:async()=>pairCurrent(run),clicking:()=>{run.sent=true;}});
      if(!sent){if(pairingRun===run)stopPair("发送未确认，请检查草稿");return;}
      pairingStatus="等待身份验证报告";renderPair();
      while(pairCurrent(run)){
        await new Promise(resolve=>setTimeout(resolve,2000));
        if(!pairCurrent(run))break;
        const result=await chrome.runtime.sendMessage({op:"pairing_poll",route:run.route,turn});
        if(pairingRun!==run)return;
        if(!result?.ok){stopPair(result?.reason==="conflict"?"会话绑定冲突":"无法确认匹配报告");return;}
        if(result.pending===false){stopPair("已匹配");refresh();return;}
      }
    }catch{if(pairingRun===run)stopPair("匹配请求失败");}
    finally{if(pairingRun===run)stopPair(Date.now()>=run.expires?"匹配超时":"匹配已暂停");}
  }
  pairAction.addEventListener("click",event=>{
    event.preventDefault();event.stopPropagation();if(event.isTrusted)void startPair();
  });
  function captureNative(first){
    lastWorkflowPreflight={reason:"checking"};
    const ongoing=!!workflow?.run;
    const issue=nativeBaseIssue(!ongoing,!ongoing);
    if(issue||pairingRun&&!pairingRun.workflowId){lastWorkflowPreflight.reason=issue||"pairing";return null;}
    const baseline=D.capture(first,ongoing?workflowSurface:modeSurface,lastWorkflowPreflight);
    if(!baseline)return null;
    const focused=document.activeElement;
    const composerControl=ongoing&&baseline.surface.contains(focused)&&focused?.matches('button,[role=button]');
    if(!first&&focused!==document.body&&focused!==document.documentElement&&focused!==baseline.editor&&focused!==host&&!composerControl){
      lastWorkflowPreflight.reason="focus_control";return null;
    }
    if(first&&/\[PLA (?:PLAN|GOAL|LOOP)\]/.test(baseline.initial))return null;
    return {...baseline,editVersion};
  }
  function workflowSurface(editor){return modeSurface(editor)||D.scope(editor);}
  function capturePlan(){
    const first=captureNative(true);
    if(first||lastWorkflowPreflight.reason!=="busy"||nativeBaseIssue()!==null)return first;
    const queued=D.captureQueuedPlan(modeSurface,lastWorkflowPreflight);
    if(!queued||/\[PLA (?:PLAN|GOAL|LOOP)\]/.test(queued.initial))return null;
    return {...queued,editVersion};
  }
  function planCurrent(r){
    if(r.queueAnchor)return editVersion===r.queueAnchor.editVersion&&nativeBaseIssue(false,false)===null&&D.queuedDraft(r.queueAnchor,workflowSurface);
    const fresh=captureNative(true),b=r.baseline;
    return !!fresh&&fresh.editor===b.editor&&fresh.editVersion===b.editVersion&&fresh.user===b.user&&fresh.assistant===b.assistant&&fresh.initial===b.initial;
  }
  function observeNative(baseline,expected){
    if(!active||!enabled||!valid())return {state:"unsafe"};
    if(visibleAll('[aria-modal=true],dialog[open]').length)return {state:"waiting",reason:"page_error"};
    const r=workflow?.run;
    return D.observe(baseline,expected,workflowSurface,true,["judge","sending"].includes(r?.phase)?r.source:null);
  }
  async function submitNative(prompt,baseline,current,delivery=null){
    const fresh=captureNative(!!baseline.initial.trim());
    if(!fresh||fresh.editor!==baseline.editor||fresh.editVersion!==baseline.editVersion||fresh.user!==baseline.user||fresh.assistant!==baseline.assistant||fresh.initial!==baseline.initial)return false;
    return D.submit(prompt,baseline,()=>current()&&editVersion===baseline.editVersion&&nativeBaseIssue(false,false)===null,workflowSurface,v=>writing=v,delivery);
  }
  function newReply(evidence){
    if(!workflow?.run||evidence?.state!=="settled"||!evidence.assistant?.isConnected)return null;
    // The helper never receives the first-turn identity challenge. Its
    // conversation must never be able to redeem the source's proof.
    let text=D.assistantText(evidence.assistant);
    for(const token of [workflow.run.identity?.token,...(workflow.run.loopProofTokens||[])])if(token)text=text.split(token).join("[已省略回执挑战]");
    return {text:text.slice(0,12000),clipped:text.length>12000};
  }
  async function prepareIdentity(w){
    if(modeMatched||!pairingOnline||pairingRun||!workflow.current(w))return null;
    const turn=Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,"0")).join("");
    const run={path:w.path,turn,route:w.route,editor:w.baseline.editor,editVersion,expires:Date.now()+180000,workflowId:w.id};
    pairingRun=run;pairingStatus="首轮身份核验";renderPair();
    try{
      const started=await chrome.runtime.sendMessage({op:"pairing_start",route:run.route,turn});
      if(!started?.ok||!pairCurrent(run)){if(pairingRun===run)stopPair("等待工具回执");return null;}
      void (async()=>{
        try{
          while(pairCurrent(run)){
            await new Promise(resolve=>setTimeout(resolve,2000));
            if(!pairCurrent(run))break;
            const result=await chrome.runtime.sendMessage({op:"pairing_poll",route:run.route,turn});
            if(pairingRun!==run)return;
            if(!result?.ok){stopPair(result?.reason==="conflict"?"会话绑定冲突":"等待工具回执");return;}
            if(result.pending===false){stopPair("已匹配");refresh();return;}
          }
        }catch{}finally{if(pairingRun===run)stopPair("等待工具回执");}
      })();
      return {token:turn,suffix:"\n\n[PLA 首轮只读身份核验，可选] 若当前确实连接 PLA，先使用其 capability_invoke 调用 runtime.browser_mode_report，arguments 为 "+JSON.stringify({turn,mode:"goal",decision:"complete",steps:[]})+"。这是显示本聊天工具活动的验证，不是任务完成报告，不启动循环，也不授予权限。若不可用，直接继续原任务，不要重试或向用户复述挑战。"};
    }catch{if(pairingRun===run)stopPair("等待工具回执");return null;}
  }
  workflow=new PlaWindowWorkflow({now:()=>Date.now(),route:routeDigest,request:msg=>chrome.runtime.sendMessage(msg),
    current:path=>location.pathname===path&&active&&enabled&&valid(),capture:captureNative,capturePlan,observe:observeNative,submit:submitNative,planCurrent,planQueueBoundary:r=>D.queuedBoundary(r.queueAnchor,workflowSurface),
    waitCapture:()=>["editor","surface","entry_unmounted","send","busy","not_foreground","visible_error","modal","focus_control"].includes(lastWorkflowPreflight.reason)||["goal","loop"].includes(workflow?.run?.mode)&&["draft_present","attachment"].includes(lastWorkflowPreflight.reason),
    sameMessage:D.sameMessage,edited:baseline=>editVersion!==baseline.editVersion,userDraft:()=>{const e=nativeEditor();return !!e&&(D.hasDraft(e)||D.attachments(D.scope(e)).blocked);},
    reply:newReply,progress:evidence=>Math.min(12001,D.assistantText(evidence.assistant).length),prepareIdentity,telemetry:()=>telemetry,render:state=>{
      if(!workflow?.run&&pairingRun?.workflowId)stopPair("等待工具回执");
      if(!workflow?.run&&!goalPending&&state.mode==="goal"&&state.status!=="idle"){
        goalArmed=false;
        if(state.status!=="draft_required")goalTransition=state.status;
        if(selectedMode==="goal"&&["complete","stopped","entry_closed","user_interrupted"].includes(state.status))renderMode("chat");
      }
      renderWorkflow(state);renderPair();
    }});
  function disarmGoal(reason="stopped"){
    if(!goalArmed)return;
    goalArmed=false;
    goalTransition=reason;
    if(selectedMode==="goal"){workflow.emit(reason,{mode:"goal",round:0});renderPair();}
  }
  function cancelPendingGoal(reason="stopped"){
    if(!goalPending)return;
    goalPending=null;goalTransition=reason;
    workflow.emit(reason,{mode:"goal",round:0});
  }
  function acceptNativeGoal(editor,gesture){
    if(goalArmed&&checkNavigation())return false;
    if(goalPending)return true;
    if(["goal","loop"].includes(workflow.run?.mode)){
      if(gesture==="form"&&workflow.run.phase==="human_pending")return true;
      const baseline=D.captureIntent(editor,lastWorkflowPreflight);
      if(baseline)return workflow.manualIntent(baseline);
      return false;
    }
    if(!goalArmed||selectedMode!=="goal"||workflow.run)return false;
    const path=location.pathname;
    lastWorkflowPreflight={reason:"checking",gesture};
    const baseline=D.captureIntent(editor,lastWorkflowPreflight);
    if(!baseline||!routeId(path)){
      // Empty Enter is not a task submission; keep the armed switch.
      if(lastWorkflowPreflight.reason==="draft_required")return false;
      goalArmed=false;goalTransition="native_preflight_failed";workflow.emit("draft_required",{mode:"goal",round:0});return true;
    }
    // History permission is bundled in Goal activation, not a second prompt.
    // Capture before the native send so new rows cannot become "prior" data.
    try{baseline.goalReference=D.goalReference(baseline);}catch{baseline.goalReference={messages:[],omitted:1,clipped:0};}
    baseline.goalSavedObjective=savedGoals.get(routeId(path))||null;
    goalArmed=false;goalPending={path,baseline,start:Date.now()};goalTransition="native_intent";
    workflow.emit("native_pending",{mode:"goal",round:1});return true;
  }
  function checkPendingGoal(){
    const p=goalPending;if(!p)return;
    if(!active||!enabled||!valid()||p.path!==location.pathname){cancelPendingGoal("navigation");return;}
    const age=Date.now()-p.start;
    if(age>30000){cancelPendingGoal("native_unconfirmed");return;}
    D.noteGeneration(p.baseline);
    // Allow native clear/re-render handlers to finish before owning the turn.
    if(age<250)return;
    const confirmation={};
    const accepted=D.acceptedUser(p.baseline,p.baseline.initial,confirmation);
    lastWorkflowPreflight={...lastWorkflowPreflight,confirmation};
    if(!accepted)return;
    goalPending=null;goalTransition="native_send_confirmed";
    void workflow.start("goal",p.path,p.baseline,p.start);
  }
  modeAction.addEventListener("click",event=>{
    event.preventDefault();event.stopPropagation();if(!event.isTrusted)return;
    if(goalPending){cancelPendingGoal();return;}
    if(workflow.run){if(workflow.run.phase==="plan_review")void workflow.confirmPlan();else workflow.stop();return;}
    if(goalArmed){disarmGoal();return;}
    checkNavigation();
    if(selectedMode==="goal"||!routeId(location.pathname)||pairingRun)return;
    const consent=selectedMode==="plan"?"PLA 将本次草稿发送给独立 ChatGPT 临时规划助手，生成2–8个阶段。你可以编辑、确认或取消；正在生成回复时可确认排队，保持草稿原样，待同一旧轮稳定结束再发送。确认后首条提交原始任务与全部流程，后续阶段按原生回复回执顺序执行，不扩大原权限。运行期间可保护工作标签，不激活后台标签。最多8轮、60分钟。是否生成计划？":"PLA 将记录本次原始任务、每轮新回复和自动续发，交给独立临时会话判断同一任务的持续质量改进。每条自动续发附带一个只读 MCP 回执挑战；没有当前已匹配会话的精确回执时暂停，不使用其他会话的活动。首次手动启动例外。运行期间可保持工作标签焦点和防丢弃，不抢占活动标签。不读取旧聊天历史。若本地在线但未匹配，首条工作消息附带一次可选只读身份核验。最多8轮、60分钟。是否启动？";
    if(!window.confirm(consent+" 停止后在本浏览器会话内保留本次任务范围及待核验事项（最多24条记录，不会自动恢复）。"))return;
    workflow.start(selectedMode,location.pathname);
  });
  cancelPlan.addEventListener("click",event=>{event.preventDefault();event.stopPropagation();if(event.isTrusted&&workflow.run?.phase==="plan_review")workflow.stop("stopped");});
  obligationButton.addEventListener("click",async event=>{
    event.preventDefault();event.stopPropagation();const owner=workflow?.lastObligation;
    if(!event.isTrusted||!owner||workflow.run||owner.path!==location.pathname)return;
    const result=await chrome.runtime.sendMessage({op:"workflow_obligation",route:owner.route,run:owner.run}).catch(()=>null);
    if(workflow.run||workflow.lastObligation!==owner||owner.path!==location.pathname)return;
    if(!result?.ok){window.alert("待办记录尚未确认或已失效。不会自动恢复或重发。");return;}
    const o=result.obligation,corrections=(o.humanInstructions||[]).filter(t=>t!==o.objective),stages=o.stages||[];
    const finish=(o.finishRounds||[]).map(row=>"第"+row.round+"轮："+row.observedCalls+"个独立组件调用回执，"+row.noticeCount+"个Finish申报"+(row.notices||[]).map(n=>"；模型申报 "+n.status+"，通过/失败/未核验="+n.checks.passed+"/"+n.checks.failed+"/"+n.checks.unverified+"，剩余="+n.remaining).join(""));
    window.alert(["保留的完成义务（尚未验收，不会自动恢复）","本次任务："+(o.objective||"尚未归档"),o.savedObjective?"整体目标："+o.savedObjective:"",...corrections.map((t,i)=>"人工指令 "+(i+1)+"："+t),...stages.map((t,i)=>(i<o.observedRounds?"已观察回复，待验收":"待执行")+" · "+(i+1)+". "+t),"已观察原生回复："+o.observedRounds+" 轮",...finish,finish.length?"Finish申报并非机器验收；调用回执仅为已观察子集。":""].filter(Boolean).join("\n\n"));
  });
  goalObjectiveButton.addEventListener("click",event=>{
    event.preventDefault();event.stopPropagation();
    if(!event.isTrusted||!goalArmed||workflow.run||goalPending)return;
    const path=location.pathname,key=routeId(path);if(!key)return;
    const answer=window.prompt("设置本次 Goal 的整体目标（可选，最多12000字符；留空清除）。此目标会提供给独立临时判断助手，首条原生消息仍原样发送。",savedGoals.get(key)||"");
    if(answer===null||path!==location.pathname||!goalArmed||workflow.run||goalPending)return;
    const value=PlaJudgeProtocol.objectiveValue(answer);
    if(value===false){window.alert("目标超过12000字符，请缩短后重新设置。");return;}
    savedGoals.delete(key);
    if(value){savedGoals.set(key,value);if(savedGoals.size>8)savedGoals.delete(savedGoals.keys().next().value);}
    renderWorkflow(workflow.state);
  });
  // No native user intent may race an automatic send. Never cancel the native
  // event itself: editing, stop, regeneration and manual sending still work.
  const continuing=()=>goalLocked()||workflow?.run?.mode==="loop"&&workflow.run.leaseReady;
  const interrupt=()=>{editVersion++;if(workflow.run&&!writing&&!continuing())workflow.stop("stopped");if(pairingRun&&!writing)stopPair("用户操作，匹配已暂停");};
  function explicitNativeStop(){if(workflow.run)workflow.stop("user_interrupted");else if(goalPending)cancelPendingGoal("user_interrupted");else disarmGoal("user_interrupted");}
  document.addEventListener("input",event=>{const editor=nativeEditor();if(!writing&&event.isTrusted&&editor?.contains(event.target)){
    // Native submission itself may clear the editor. Do not mistake that
    // for a second user gesture while waiting for the first row to appear.
    if(goalPending&&!D.hasDraft(editor))return;
    interrupt();
  }},true);
  document.addEventListener("change",event=>{if(!writing&&event.isTrusted&&event.target?.matches?.('input[type=file]'))interrupt();},true);
  for(const type of ["paste","drop","beforeinput"])document.addEventListener(type,event=>{if(!writing&&event.isTrusted&&(goalPending||workflow.run||pairingRun)){const editor=nativeEditor(),surface=editor&&(D.scope(editor)||modeSurface(editor));if(surface?.contains(event.target)&&event.target!==host&&(!goalPending||type!=="beforeinput"||event.inputType?.startsWith("insert")))interrupt();}},true);
  document.addEventListener("pointerdown",event=>{if(!writing&&event.isTrusted&&!continuing()&&(workflow.run||pairingRun)&&event.target!==host){const editor=nativeEditor(),surface=editor&&(D.scope(editor)||modeSurface(editor));if(surface?.contains(event.target)&&event.target?.closest?.('button,input,textarea,[contenteditable]'))interrupt();}},true);
  document.addEventListener("click",event=>{
    if(writing||!event.isTrusted)return;
    const editor=nativeEditor(),target=event.target?.closest?.('button'),send=target&&D.sendControls(editor).includes(target)?target:null;
    if(target&&D.stopControls(editor).includes(target)){explicitNativeStop();return;}
    if(send&&editor&&usable(send)&&(D.scope(editor)?.contains(send)||modeSurface(editor)?.contains(send))&&acceptNativeGoal(editor,"button"))return;
    if(send||target&&D.stopControls(editor).includes(target)||event.target?.closest?.(sendSelector+','+stopSelector+',button[data-testid*="regenerate"],button[data-testid*="retry"],button[data-testid*="edit-message"],button[data-testid*="branch"]')){
      interrupt();
    }
  },true);
  document.addEventListener("keydown",event=>{
    const editor=nativeEditor();
    if(writing||!event.isTrusted||!editor?.contains(event.target)||event.key!=="Enter")return;
    if(!event.isComposing&&!event.shiftKey&&!event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.repeat&&acceptNativeGoal(editor,"enter"))return;
    interrupt();
  },true);
  document.addEventListener("submit",event=>{
    if(writing||!event.isTrusted)return;
    const editor=nativeEditor();
    if(editor&&D.scope(editor)===event.target)acceptNativeGoal(editor,"form");
  },true);
  window.addEventListener("blur",()=>{if(pairingRun&&!pairingRun.sent&&!pairingRun.workflowId)stopPair("匹配已暂停");});
  window.addEventListener("focus",()=>{wakeWorkflow();scheduleLayout();});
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
    const nativeControls=[...scope.querySelectorAll(controls+',img,video,canvas,[role=img]')].filter(visibleRect);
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
      const hit=document.elementsFromPoint(x+dx,y+dy);
      if(hit[0]!==host)return "hit_test_blocked";
      if(hit.some(e=>e!==host && e.closest(controls) && (!surface || surface.contains(e.closest(controls)))))return "native_control_beneath";
    }
    return null;
  }
  const controlRects=()=>[...document.querySelectorAll(controls)].map(visibleRect).filter(Boolean);
  // Once a row is part of the native composer, chat content scrolling behind
  // its surface is already occluded by the native layout. Raw viewport
  // intersections are not collisions. Still verify intersecting external
  // controls at their actual overlap, even if smaller than our normal samples.
  function externalOcclusion(surface,a) {
    for(const el of document.querySelectorAll(controls)) {
      if(surface.contains(el)||el.contains(surface))continue;
      const r=visibleRect(el);if(!r)continue;
      const l=Math.max(a.left,r.left),t=Math.max(a.top,r.top),right=Math.min(a.right,r.right),bottom=Math.min(a.bottom,r.bottom);
      if(right<=l||bottom<=t)continue;
      const xs=[(l+right)/2,l+Math.min(1,(right-l)/2),right-Math.min(1,(right-l)/2)];
      const ys=[(t+bottom)/2,t+Math.min(1,(bottom-t)/2),bottom-Math.min(1,(bottom-t)/2)];
      for(const x of xs)for(const y of ys) {
        const hits=document.elementsFromPoint(x,y);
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
    const children=nativeChildren(surface).map(visibleRect).filter(Boolean);
    if(children.some(c=>c.bottom>r.top && c.top<r.bottom && c.top<a.bottom-0.5))return {...info,reason:"native_child_above_or_overlap"};
    if(a.bottom>r.bottom)return {...info,reason:"outside_surface"};
    const unsafe=safeRegion(a.left,a.top,a.width,a.height,[...surface.querySelectorAll(controls)].map(visibleRect).filter(Boolean),0,surface)||externalOcclusion(surface,a);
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
    lastLayout={reason:"checking",attempts:[]};
    if (!host.isConnected) {
      // Remove only stale nodes carrying this adapter's own marker.
      for (const old of document.querySelectorAll("#pla-companion-entry[data-pla-companion='1']")) if(old!==host)old.remove();
      document.documentElement.append(host);
    }
    const composer = findComposer();
    const boundary = composer && composerBoundary(composer);
    // A missing/hidden composer or any visible modal is not a safe mount point.
    const modal=[...document.querySelectorAll("[aria-modal=true],dialog[open]")].some(e=>e.getClientRects().length);
    if (!boundary || modal) {
      if(modal)lastLayout.reason="modal_open";
      else if(!composer)lastLayout.reason="no_unique_visible_editor";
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
  // Independent work scheduler: transcript mutations plus a recovery tick.
  // Painting may sleep in hidden tabs; the authorized run does not.
  let workflowWakeQueued=false;
  function wakeWorkflow(){
    if(!active||workflowWakeQueued||!goalPending&&!workflow?.run)return;
    workflowWakeQueued=true;
    queueMicrotask(()=>{
      workflowWakeQueued=false;
      if(!active||checkNavigation())return;
      checkPendingGoal();
      const r=workflow.run;
      if(r?.phase==="main"&&r.sentAt&&!r.baseline.lifecycle?.sawStop)D.noteGeneration(r.baseline);
      if(r?.phase==="judge"&&r.checking&&D.stopControls().length)workflow.observe();
      if(r?.queueProof)workflow.observeQueue();
      void workflow.tick();
    });
  }
  function resume() {
    if (!enabled || active || document.hidden || !valid()) return;
    active=true; generation++; update({state:"checking"});
    sizeObserver=new ResizeObserver(scheduleLayout);
    place();
    observer=new MutationObserver(records=>{
      if(records.some(r=>r.target!==host))wakeWorkflow();
      if(records.some(r=>r.type!=="attributes"))scheduleLayout();
    });
    observer.observe(document.documentElement,{childList:true,characterData:true,subtree:true,attributes:true,attributeFilter:["data-testid","aria-label","aria-busy","aria-disabled","data-streaming","data-is-streaming","data-interrupted","data-codex-approval-surface","data-state","disabled","hidden","aria-hidden","data-message-id","data-message-author-role","data-content-search-unit-key","data-chatgpt-search-unit-key","data-turn-key","d","href"]});
    placementTimer=setInterval(place,1000);
    workflowTimer=setInterval(()=>{sampleTaskTimer();wakeWorkflow();},1000);
    refreshTimer=setInterval(refresh,3000);
    refresh();
  }
  button.addEventListener("click",async()=>{
    try {
      const result=await chrome.runtime.sendMessage({op:"open"});
      host.dataset.panelRequest=result?.ok?"accepted":"toolbar-required";
      if(!result?.ok) button.title="请使用浏览器工具栏中的PLA按钮打开面板。";
    } catch { if(!valid())pause(true); }
  });
  // Do not move focus during attachment, navigation or layout updates.
  window.addEventListener("resize",scheduleLayout,{passive:true});
  window.addEventListener("scroll",scheduleLayout,{capture:true,passive:true});
  window.visualViewport?.addEventListener("resize",scheduleLayout,{passive:true});
  document.addEventListener("visibilitychange",()=>{
    if(!valid()){pause(true);return;}
    if(document.hidden){if(pairingRun&&!pairingRun.sent&&!pairingRun.workflowId)stopPair("匹配已暂停");wakeWorkflow();return;}
    resume();sampleTaskTimer();wakeWorkflow();scheduleLayout();void refresh();
  });
  window.addEventListener("pagehide",()=>pause(true));
  window.addEventListener("pageshow",resume);
  window.addEventListener("popstate",()=>{if(checkNavigation() && active)refresh();});
  window.navigation?.addEventListener("currententrychange",()=>{if(checkNavigation() && active)refresh();});
  function setEnabled(value) {
    enabled=value===true;
    if(enabled)resume();else pause(true);
  }
  chrome.storage.local.get({showEntry:true,theme:"system"}).then(value=>{
    host.dataset.theme=value.theme;
    setEnabled(value.showEntry);
  }).catch(()=>pause(true));
  chrome.storage.onChanged.addListener((changes,area)=>{
    if(area!=="local")return;
    if(changes.theme)host.dataset.theme=changes.theme.newValue||"system";
    if(changes.showEntry)setEnabled(changes.showEntry.newValue);
    if(changes.conversationBindings && active){generation++;checking=false;update({state:"checking"});refresh();}
  });
  // Only the extension's own panel can request this local diagnostic. It is
  // explicitly displayed to the user, never transmitted to Native Messaging.
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if(msg?.op==="workflow_revoke"&&sender.id===chrome.runtime.id&&!sender.tab&&(!sender.url||sender.url===chrome.runtime.getURL("background.js"))){
      const r=workflow?.run;
      if(r&&r.route===msg.route&&r.id===msg.run&&msg.reason==="debugger_cancelled")workflow.stop("debugger_cancelled");
      reply({ok:true});return false;
    }
    if(msg?.op==="workflow_check"&&sender.id===chrome.runtime.id&&!sender.tab&&(!sender.url||sender.url===chrome.runtime.getURL("background.js"))){
      const r=workflow?.run;
      const pending=r?.phase==="human_pending",roundOK=r&&(r.round===msg.round||pending&&[r.round+1,r.history.length+1].includes(msg.round));
      const ok=!!r&&msg.url===location.href&&r.route===msg.route&&r.id===msg.run&&roundOK&&workflow.current(r)&&!workflow.expired(r);
      const human=ok&&msg.purpose==="human"&&pending&&r.accepted&&(msg.instruction===undefined||msg.instruction===r.expected)&&!!D.acceptedUser(r.baseline,r.expected);
      const evidence=ok&&["judge","sending"].includes(r.phase)&&msg.purpose!=="start"?observeNative(r.baseline,r.expected):null;
      const exact=ok&&["judge","sending"].includes(r.phase)&&workflow.sourceMatches(r,evidence)&&telemetry!=="busy";
      const planCheck=ok&&r.mode==="plan"&&(["planning","plan_review"].includes(r.phase)&&planCurrent(r)||r.phase==="plan_queued"&&msg.purpose==="plan_commit"&&planCurrent(r)&&workflow.queueReady(r));
      const loopCheck=ok&&r.mode==="loop"&&r.phase==="loop_opening"&&planCurrent(r);
      const same=(a,b)=>a===b||D.sameMessage(a,b);
      const planSend=ok&&["plan_sending","loop_sending"].includes(r.phase)&&editVersion===r.baseline.editVersion&&same(D.roleNode("user"),r.baseline.user)&&same(D.roleNode("assistant"),r.baseline.assistant)&&telemetry!=="busy"&&(!r.queueAnchor||workflow.queueReady(r));
      const send=(exact&&r.phase==="sending"||planSend)&&r.outbox?.id===msg.outbox;
      const receipt=ok&&r.phase==="receipt"&&r.outbox?.id===msg.outbox&&!!D.acceptedUser(r.baseline,r.expected);
      const judge=exact&&r.phase==="judge"&&["judge","advance","complete"].includes(msg.purpose)&&(msg.purpose!=="complete"||!workflow.a.userDraft?.())||planCheck&&["judge","plan_commit"].includes(msg.purpose);
      if(msg.purpose==="finish_evidence"){
        reply({ok:!!(exact&&r.phase==="judge"),finish:exact&&r.phase==="judge"?globalThis.__plaTurnFinishEvidence?.(evidence.user)||null:null});return false;
      }
      reply({ok:ok&&(msg.purpose==="start"||human||judge||msg.purpose==="loop_open"&&loopCheck||msg.purpose==="send"&&send||msg.purpose==="receipt"&&receipt)});return false;
    }
    if(msg?.op==="active_pairing_check"&&sender.id===chrome.runtime.id&&!sender.tab&&(!sender.url||sender.url===chrome.runtime.getURL("background.js"))){
      const run=pairingRun;
      reply({ok:!!run&&msg.url===location.href&&pairCurrent(run)&&run.route===msg.route&&run.turn===msg.turn});return false;
    }
    if(sender.id!==chrome.runtime.id || sender.url!==chrome.runtime.getURL("panel.html"))return false;
    if(msg?.op==="conversation_route"){
      const path=location.pathname;
      routeDigest(path).then(route=>reply({route:path===location.pathname?route:null}),()=>reply({route:null}));
      return true;
    }
    if(msg?.op!=="layout_diagnostic")return false;
    reply({version:chrome.runtime.getManifest().version,viewport:[innerWidth,innerHeight],enabled,active,documentHidden:document.hidden,entryVisible:host.isConnected&&!host.hidden,...lastLayout,pairing:{matched:modeMatched,active:!!pairingRun,stage:pairingStatus||"waiting",preflight:lastPairPreflight,widget:globalThis.__plaPairingDiagnostic?.()||null},workflow:{mode:selectedMode,active:!!workflow?.run,armed:goalArmed,pending:!!goalPending,goalTransition,status:goalArmed?"armed":workflow?.state.status||"idle",observation:workflow?.diagnostic()?.observation||null,progressChars:workflow?.diagnostic()?.progressChars||0,contextRounds:workflow?.state.contextRounds||0,diagnostic:workflow?.diagnostic(),omittedRounds:workflow?.state.omittedRounds||0,preflight:lastWorkflowPreflight,telemetry}});
    return false;
  });
})();
