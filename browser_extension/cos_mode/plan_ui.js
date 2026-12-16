/* Presentation only: the backend owns plan generation, admission and queue. */
async function runPlaPlanPreview({event, port, snapshot, render, control}) {
  const conversationId = snapshot().conversationId;
  const current = () => snapshot().available && snapshot().mode === 'chat' && snapshot().conversationId === conversationId;
  const call = async (action, body = {}) => {
    const reply = await port.requestPlan(event, conversationId, action, body);
    if (!reply?.ok) throw new Error(reply?.data?.error || reply?.error || 'plan_request_failed');
    return reply.data;
  };
  let requestId = null, committed = false;
  try {
    const queue = await call('queue');
    if (!current() || control.cancelled) return;
    if (queue.entries.length) {
      const summary = queue.entries.map((r,i)=>`${i+1}. [${r.state}] ${r.text}`).join('\n\n');
      if (window.confirm('当前会话尚有 CoS 计划检查点：\n\n'+summary+'\n\n取消这些尚未完成的队列项？已经发送的消息不能撤回。') && current() && !control.cancelled) {
        await call('cancel_queue',{ids:queue.entries.map(r=>r.id)});
        return 'CoS 计划取消请求已处理';
      }
      return 'CoS 计划已有待处理检查点';
    }
    const text = window.prompt('输入完整任务目标（CoS 将生成计划，确认后才加入执行队列）','');
    if (!text?.trim() || text.trim().length > 16000 || !current() || control.cancelled) return;
    requestId = crypto.randomUUID();
    let draft = await call('draft',{requestId,text:text.trim()});
    while (draft.state === 'generating' && current() && !control.cancelled) {
      control.phase = draft.phase || 'generating'; render();
      await new Promise(resolve=>setTimeout(resolve,1000));
      if (!current() || control.cancelled) break;
      draft = await call('status',{requestId});
    }
    if (!current() || control.cancelled) return 'CoS 计划预览已取消';
    if (draft.state !== 'ready' || !Array.isArray(draft.stages)) throw new Error(draft.error || 'plan_not_ready');
    const plan = draft.stages.map((s,i)=>`${i+1}. ${s}`).join('\n\n');
    if (!window.confirm('CoS 生成的完整计划：\n\n'+plan+'\n\n确认加入当前会话执行队列？首条消息包含完整目标和计划，后续检查点将在完成一轮后投递。')) return 'CoS 计划未执行';
    if (!current() || control.cancelled) return 'CoS 计划未执行';
    // Once admission started, don't report cancellation or resubmit on a lost
    // reply. The durable queue is authoritative; a later click inspects it.
    control.committing = true; render();
    const receipt = await call('commit',{requestId});
    committed = receipt.state === 'admitted';
    return committed ? 'CoS 计划已加入执行队列' : '请检查 CoS 计划队列';
  } catch (error) {
    return control.committing ? 'CoS 入队状态未确认，请重新打开 Plan 检查队列' : `CoS Plan: ${String(error.message || error).slice(0,160)}`;
  } finally {
    if (requestId && !committed && !control.committing) {
      // Scope changes prevent a stale page from writing. A stranded preview
      // expires on the backend and never enqueues an input by itself.
      try { if (current()) await call('cancel',{requestId}); } catch {}
    }
  }
}
