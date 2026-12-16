const el = id => document.getElementById(id);
const labels = {success:"成功",failed:"失败",unknown:"未观察到终态",queued:"排队",running:"运行中",completed:"已完成",cancelled:"已取消"};
const date = t => {
  if (!t) return "—";
  const value = new Date(t);
  return Number.isNaN(value.valueOf()) ? "—" : value.toLocaleString();
};
const conversation = number => Number.isInteger(number) && number > 0 ? "匿名会话 C" + String(number).padStart(2,"0") : "来源未确认";
function node(tag, cls, text) {
  const n = document.createElement(tag); n.className = cls; n.textContent = text; return n;
}
function list(id, rows, available, isTask) {
  const target = el(id);
  const scrollPosition = target.scrollTop;
  target.replaceChildren();
  if (!available || !rows?.length) {
    target.append(node("div","empty",available ? "本地账本暂无记录" : "状态不可用")); return;
  }
  for (const row of rows) {
    const box = node("article","item","");
    const line = node("div","item-line","");
    const status = isTask ? row.status : row.outcome;
    line.append(node("span","item-name",isTask ? "任务 " + row.task_id.slice(0,10) : row.tool),
      node("span","status "+status,labels[status] || "未知"));
    box.append(line,node("div","muted",conversation(row.conversation_number)+" · "+date(isTask ? row.created_at : row.started_at)));
    if (row.finished_at) box.append(node("div","muted","结束："+date(row.finished_at)));
    if (row.cancel_requested) box.append(node("div","muted","已请求取消（账本记录）"));
    if (row.failure_kind === "interrupted_by_restart") box.append(node("div","muted","Runtime 重启中断，未自动重放"));
    if (row.failure_class) box.append(node("div","muted",[row.failure_class,row.failure_detail,row.policy_reason].filter(Boolean).join(" / ")));
    target.append(box);
  }
  target.scrollTop = scrollPosition;
}
function render(data) {
  const state = data?.state || "bridge_unavailable";
  const connected = state === "connected";
  const global=el("scope-select").value==="global";
  const matched=connected && data.scope==="conversation";
  el("scope-label").textContent=global?"全局监控":matched?"当前会话 · C"+String(data.match.number).padStart(2,"0"):"当前会话 · 待匹配";
  el("scope-description").textContent=global?"本机全部活动，包括来源未确认的记录；不代表当前聊天。":matched?(data.match.method==="exact"?"已精确匹配会话标识。":data.match.method==="widget"?"已通过工具组件回执自动匹配。":data.match.method==="challenge"?"已通过一次性身份挑战匹配。":"已通过用户确认的回执绑定。")+" 仅显示此会话的活动。":"等待当前聊天的PLA工具回执；未确认时不展示其他会话的活动。";
  el("pairing").hidden=global || !current?.route;
  el("connection").dataset.state = state;
  el("connection").textContent = connected ? "Runtime 已连接" : state === "checking" ? "连接检查中" : state === "runtime_unavailable" ? "Runtime 未连接" : state === "incompatible" ? "版本不兼容" : "本地桥未连接";
  el("device").textContent = data?.device ? data.device+" · "+String(data.device_id || "").slice(0,8) : "节点未确认";
  el("notice").textContent = !connected ? (state === "checking" ? "正在读取最新状态…" : "未取得实时Runtime状态，请启动PLA并检查本地桥注册。自动重试中。") :
    data.scope==="unmatched" ? (data.binding_state==="conflict"?"检测到会话绑定冲突，请核对或解除原绑定。":"正常使用PLA工具时等待自动匹配；必要时在下方确认回执，Plan/Loop也可显式发起一次只读匹配。Chat/Goal不额外发送。") : (!data.activity_available || !data.tasks_available) ? "部分账本暂不可读；缺失值不代表没有活动。" : "";
  for (const key of ["queued","running","completed"]) el(key).textContent = connected && data.tasks_available ? (data.counts[key] ?? 0) : "—";
  const summary = data?.conversations;
  el("observations").textContent = connected && summary?.available ? "最近60秒观察到 "+summary.identified_count+" 个匿名会话、"+summary.observed_calls+" 次调用；"+summary.unattributed_calls+" 次来源未确认。" : "";
  list("tasks",data?.tasks,connected && data.tasks_available,true);
  list("activities",data?.activities,connected && data.activity_available,false);
  el("updated").textContent = connected ? " 最后读取："+date(data.observed_at) : "";
}
let busy = false, generation = 0, current=null;
async function activeRoute(){
  try{
    const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
    if(!Number.isInteger(tab?.id))return null;
    const data=await chrome.tabs.sendMessage(tab.id,{op:"conversation_route"},{frameId:0});
    return {tab:tab.id,route:typeof data?.route==="string" && /^[0-9a-f]{64}$/.test(data.route)?data.route:null};
  }catch{return null;}
}
const same=(a,b)=>a?.tab===b?.tab && a?.route===b?.route;
function resetPair(){
  el("pair-code").value="";el("pair-confirm").checked=false;el("pair-message").textContent="";
}
function invalidate(){
  generation++;busy=false;current=null;resetPair();render({state:"checking"});refresh();
}
async function refresh() {
  if (busy || document.hidden) return;
  const epoch=generation;
  busy = true;
  try {
    const global=el("scope-select").value==="global";
    const context=global?null:await activeRoute();
    if(epoch!==generation)return;
    if(!same(current,context)){current=context;resetPair();render({state:"checking"});}
    const data=await chrome.runtime.sendMessage(global?{op:"snapshot"}:{op:"snapshot",route:context?.route||null});
    if(epoch!==generation || document.hidden)return;
    if(!global && !same(context,await activeRoute())){invalidate();return;}
    if(epoch===generation)render(data);
  }
  catch { if(epoch===generation && !document.hidden)render({state:"bridge_unavailable"}); }
  finally { if(epoch===generation)busy=false; }
}
el("scope-select").addEventListener("change",invalidate);
chrome.tabs.onActivated.addListener(()=>{if(el("scope-select").value!=="global")invalidate();});
chrome.tabs.onRemoved.addListener(tabId=>{if(current?.tab===tabId)invalidate();});
chrome.tabs.onUpdated.addListener((tabId,change)=>{if(current?.tab===tabId && change.status==="loading")invalidate();});
chrome.runtime.onMessage.addListener((msg,sender)=>{
  if(msg?.op==="conversation_changed" && sender.id===chrome.runtime.id && sender.frameId===0 &&
     sender.url?.startsWith("https://chatgpt.com/") && sender.tab?.id===current?.tab && el("scope-select").value!=="global")invalidate();
});
async function pair(remove){
  const context=current, epoch=generation;
  const code=el("pair-code").value.trim().toLowerCase();
  if(!context?.route || (!remove && (!/^[0-9a-f]{10}$/.test(code)||!el("pair-confirm").checked))){
    el("pair-message").textContent="请填写有效回执并确认来源。";return;
  }
  const buttons=[el("pair-bind"),el("pair-remove")];buttons.forEach(b=>b.disabled=true);
  try{
    if(!same(context,await activeRoute())||epoch!==generation){invalidate();return;}
    const result=await chrome.runtime.sendMessage({op:remove?"unbind_conversation":"bind_conversation",route:context.route,...(remove?{}:{code})});
    if(epoch!==generation||!same(context,await activeRoute()))return;
    generation++;busy=false;resetPair();
    el("pair-message").textContent=result?.ok?(remove?"手动绑定已清除。":"已保存当前会话绑定。"):"未绑定：回执不存在、冲突或本地桥不可用。";
    render({state:"checking"});refresh();
  }catch{if(epoch===generation)el("pair-message").textContent="配对请求失败。";}
  finally{buttons.forEach(b=>b.disabled=false);}
}
el("pair-bind").addEventListener("click",()=>pair(false));
el("pair-remove").addEventListener("click",()=>pair(true));
let panelThemeChanged=false;
const applyPanelTheme=theme=>{theme=['system','light','dark'].includes(theme)?theme:'system';el("theme").value=theme;document.documentElement.dataset.theme=theme;};
chrome.storage.onChanged.addListener((changes,area)=>{if(area==='local'&&changes.theme){panelThemeChanged=true;applyPanelTheme(changes.theme.newValue);}});
chrome.storage.local.get({showEntry:true,theme:"system"}).then(value => {
  el("show-entry").checked=value.showEntry;
  if(!panelThemeChanged)applyPanelTheme(value.theme);
});
el("theme").addEventListener("change",()=>{
  const theme=el("theme").value;
  panelThemeChanged=true;applyPanelTheme(theme);
  chrome.storage.local.set({theme});
});
el("show-entry").addEventListener("change",()=>chrome.storage.local.set({showEntry:el("show-entry").checked}));
el("layout-diagnostic").addEventListener("click",async()=>{
  const run=el("layout-diagnostic"),report=el("layout-report"),copy=el("copy-layout"),status=el("layout-message");
  run.disabled=true;report.hidden=true;copy.hidden=true;report.value="";status.textContent="正在检查当前标签页…";
  try {
    const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
    if(!Number.isInteger(tab?.id))throw Error("no_tab");
    // No tabs permission and no access to tab URLs/titles. The exact extension
    // panel requests the top-frame content script's local layout report only.
    const data=await chrome.tabs.sendMessage(tab.id,{op:"layout_diagnostic"},{frameId:0});
    if(!data||!Array.isArray(data.attempts))throw Error("no_report");
    report.value=JSON.stringify(data,null,2);report.hidden=false;copy.hidden=false;
    status.textContent=data.entryVisible?"入口已挂载。可复制诊断。":"入口未显示。请复制诊断用于排查。";
  } catch {
    status.textContent="未收到当前标签页的布局诊断。请保持ChatGPT为当前标签页并刷新一次。";
  } finally {run.disabled=false;}
});
el("copy-layout").addEventListener("click",async()=>{
  const report=el("layout-report"),status=el("layout-message");
  try {await navigator.clipboard.writeText(report.value);status.textContent="诊断已复制，可直接粘贴。";}
  catch {report.focus();report.select();status.textContent="已选中诊断，请按Ctrl+C复制。";}
});
document.addEventListener("visibilitychange",()=>{
  generation++; busy=false;
  if (!document.hidden) {
    invalidate();
  }
});
setInterval(refresh,2500);
refresh();
