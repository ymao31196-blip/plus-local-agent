"""Phase 7 integration boundaries for the original CoS task planner/outbox."""
import shutil
from stage_cos_single import change, update
from stage_cos_peer import PLA_ID
from stage_cos_engine import HERE


def backend(source, entry):
    shutil.copy2(HERE/'plan_adapter.ts', source/'src/main/pla-plan-adapter.ts')
    bridge=source/'src/main/bridge.ts'
    text=bridge.read_text(encoding='utf-8')
    anchor="  if (route === '/browser/presence' && req.method === 'POST') {"
    text="import { plaPlanRequest } from './pla-plan-adapter.js';\n"+change(text,anchor,f"""  if (route.startsWith('/pla/plan/') && req.method === 'POST') {{
    const action = route.slice('/pla/plan/'.length);
    const browser = browserOf(req);
    if (origin !== 'chrome-extension://{PLA_ID}' || !browser || staleCompanion(req) || notChosenBrowser(req))
      return json(res, 403, {{ error: 'plan_browser_required' }}, origin);
    if (!['draft','status','cancel','commit','queue','cancel_queue'].includes(action)) return json(res, 404, {{error:'invalid_plan_action'}}, origin);
    try {{ return json(res, 200, await plaPlanRequest(action, await readBody(req), browser), origin); }}
    catch (error) {{ return json(res, 409, {{error: error instanceof Error ? error.message.slice(0,300) : 'plan_failed'}}, origin); }}
  }}
\n"""+anchor)
    bridge.write_text(text,encoding='utf-8',newline='\n')
    # The original CoS queue's selectable after-turn delivery is the only
    # available finish path in PLA (which does not host CoS session_finish).
    update(source/'src/main/session/input.ts', "model: null, reasoningEffort: null, state: 'queued', owner: null, createdAt: entry.createdAt + index, conversationId: entry.conversationId,", "model: null, reasoningEffort: null, state: 'queued', owner: null, createdAt: entry.createdAt + index, conversationId: entry.conversationId,\n    ...(entry.afterTurn === true ? { afterTurn: true } : {}),")
    # An explicit PLA plan admission is browser-only: a new native turn or
    # queued input between preview and commit may not turn it into tool input.
    update(source/'src/main/session/input.ts', '    assertSessionNotRemoving(localId, \'enqueue input\');\n    await commit(next, options);', '''    if (input.stages !== undefined && input.afterTurn === true && input.authoredSource === 'objective') {
      const latest = input.sessionId ? await getSession(input.sessionId) : null;
      if (!latest?.conversationId || latest.conversationId !== entry.conversationId || !requestedSession ||
          latest.conversationId !== requestedSession.conversationId || entry.transportIntent !== 'browser' ||
          !(await sessionInputPolicy(latest.id)).browserAllowed ||
          current.some(row => row.sessionId === latest.id && !terminal(row)))
        throw new Error('Plan admission requires the same idle conversation and empty queue');
    }
    assertSessionNotRemoving(localId, 'enqueue input');
    await commit(next, options);''')
    text=entry.read_text(encoding='utf-8')
    text="""import { stopPlaPlanPreviews } from './pla-plan-adapter.js';
import { configureInputDelivery } from './session/input.js';
import { recordDeliveredInput } from './session/input-history.js';
import { sessionInputActivity, recoveryInputAllowed, recoveryHeldByCalls, browserPickupContext } from './bridge.js';
"""+change(text,'  const port=await startBridge();', '''  configureInputDelivery({
    activity: sessionInputActivity, recoveryAllowed: recoveryInputAllowed, callsHoldRecovery: recoveryHeldByCalls,
    pickupContext: browserPickupContext, changed: () => {},
    recordDelivered: (entry, anchorCommitted) => recordDeliveredInput(entry, anchorCommitted),
    // Do not inject CoS Core tool setup or ask for its uninstalled finish tool.
    prepareText: entry => entry.text.replace('before asking for the next one with session_finish; never call it repeatedly just to collect the queue.', 'when it arrives after the completed turn.'),
    applyAutomation: async () => { throw new Error('Desktop-origin automation is not available in PLA'); }
  });
  const port=await startBridge();''')
    text=change(text,'    await shutdownBridge();','    stopPlaPlanPreviews();\n    await shutdownBridge();')
    entry.write_text(text,encoding='utf-8',newline='\n')


def extension(ext):
    update(ext/'panel.html','桌面后端迁移尚未完成。','模式引擎由 PLA 桌面端启动和管理。此为候选构建，真实会话验收尚未完成。')
    bg=ext/'background.js'
    update(bg,'  async goal_open(message, _sender, source) {', '''  async pla_plan(message, _sender, source) {
    await load();
    const conversationId = cleanConversationId(message.conversationId);
    const action = message.action;
    if (!ownsDocument(source) || !conversationId || !['draft','status','cancel','commit','queue','cancel_queue'].includes(action)) return {ok:false,error:'plan_scope_unavailable'};
    await noteTabConversation(source, conversationId);
    if (!ownsDocument(source)) return {ok:false,error:'stale_document'};
    const body = {conversationId};
    if (['draft','status','cancel','commit'].includes(action)) body.requestId = message.requestId;
    if (action === 'draft') body.text = message.text;
    if (action === 'cancel_queue') body.ids = message.ids;
    const result = await call('/pla/plan/'+action,{method:'POST',body:JSON.stringify(body),isCurrent:()=>ownsDocument(source)});
    return ownsDocument(source) ? result : {ok:false,error:'stale_document'};
  },
  async goal_open(message, _sender, source) {''')
    update(bg,"    'goal_open',\n    'settings_set',", "    'goal_open',\n    'pla_plan',\n    'settings_set',")
    update(ext/'content.js','      modeSettled: () => !menuBusy, objectiveSettled: () => !objectiveBusy','''      modeSettled: () => !menuBusy, objectiveSettled: () => !objectiveBusy,
      planRequest: (conversationId, action, body) => ask({ ...body, type:'pla_plan', conversationId, action })''')
    port=ext/'pla-mode-port.js'
    update(port,'        planAvailable: false',"        planAvailable: !!scope && mode === 'chat' && typeof api.planRequest === 'function'")
    update(port,'    return Object.freeze({ snapshot, requestMode, saveAndStart, requestFromPeer });', '''    async function requestPlan(event, conversationId, action, body) {
      const before = snapshot();
      if (!event?.isTrusted || !before.available || before.mode !== 'chat' || before.conversationId !== conversationId || !api.planRequest) return denied('scope_unavailable');
      return api.planRequest(conversationId, action, body);
    }
    return Object.freeze({ snapshot, requestMode, saveAndStart, requestFromPeer, requestPlan });''')
    view=ext/'mode_view.js'
    text=view.read_text(encoding='utf-8')
    text=change(text,"    let busy = false, notice = '', name = null;", "    let busy = false, notice = '', name = null, planControl = null;")
    text=change(text,'      modeAction.hidden = !running;\n      modeAction.disabled = busy;', '''      const planningHere = planControl && planControl.conversationId === s.conversationId;
      modeAction.hidden = !running && !planningHere;
      modeAction.disabled = planningHere ? !!planControl.committing || planControl.cancelled : busy;
      modeAction.textContent = planningHere ? '取消计划预览' : '停止续发';''')
    text=change(text,'      if (next === s.mode) return;', '''      if (next === 'plan') {
        busy = true; notice = ''; const control = {conversationId:s.conversationId,cancelled:false,committing:false};
        planControl = control; render();
        try { const message = await runPlaPlanPreview({event,port,snapshot,render,control});
          if (snapshot().conversationId === s.conversationId) notice = message || ''; }
        finally { planControl = null; busy = false; render(); }
        return;
      }
      if (next === s.mode) return;''')
    text=change(text,"void request(event,'chat');});", "if (planControl && event.isTrusted && !planControl.committing) { planControl.cancelled=true; render(); return; } void request(event,'chat');});")
    text=change(text,"c.title = mode.id === 'plan' ? '等待接入 CoS 原生 Plan' : mode.description;", "c.title = mode.id === 'plan' ? 'CoS 原生 Plan：生成、确认、查看或取消队列' : mode.description;")
    text=text.replace('Plan 尚未接入；PLA 不独立续发。','Plan 使用 CoS 原始规划与队列；PLA 不独立续发。')
    view.write_text((HERE/'plan_ui.js').read_text(encoding='utf-8')+'\n'+text,encoding='utf-8',newline='\n')
