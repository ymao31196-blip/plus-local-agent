/* PLA presentation-only dialog. No bridge, scheduler, or native send authority. */
function createPlaModeDialogs(getRoot) {
  let active = null;
  function cancel() { if (active) active.finish(null); }
  function open({title, message='', value=null, action='确认'}) {
    if (active) return Promise.resolve(null);
    const root = getRoot();
    if (!(root instanceof ShadowRoot) || !root.host.isConnected) return Promise.resolve(null);
    return new Promise(resolve => {
      const previous=root.activeElement || document.activeElement;
      const dialog=document.createElement('dialog');
      dialog.className='pla-mode-dialog';
      dialog.setAttribute('aria-label',title);
      const head=document.createElement('div'); head.className='pla-dialog-head';
      const eyebrow=document.createElement('span'); eyebrow.className='pla-dialog-eyebrow'; eyebrow.textContent='PLA · 工作流';
      const heading=document.createElement('h2'); heading.textContent=title; head.append(eyebrow,heading);
      const body=document.createElement('div'); body.className='pla-dialog-body';
      if (message) {const desc=document.createElement('div');desc.className='pla-dialog-description';desc.textContent=message;body.append(desc);}
      let editor=null;
      if(value!==null) {
        editor=document.createElement('textarea');editor.value=value;editor.maxLength=16000;
        editor.placeholder='输入完整目标和验收条件…';editor.setAttribute('aria-label','目标内容');
        body.append(editor);
      }
      const foot=document.createElement('div'); foot.className='pla-dialog-actions';
      const cancelButton=document.createElement('button');cancelButton.type='button';cancelButton.textContent='取消';
      const submit=document.createElement('button');submit.type='button';submit.className='pla-dialog-primary';submit.textContent=action;
      if(editor){const validate=()=>submit.disabled=!editor.value.trim();editor.addEventListener('input',validate);validate();}
      foot.append(cancelButton,submit);dialog.append(head,body,foot);root.append(dialog);
      let settled=false;
      function finish(value) {
        if(settled)return;settled=true;active=null;
        try{if(dialog.open)dialog.close();}catch{}
        dialog.remove();window.removeEventListener('pagehide',onHide);
        if(previous?.isConnected)previous.focus({preventScroll:true});
        resolve(value);
      }
      const onHide=()=>finish(null);
      active={finish};window.addEventListener('pagehide',onHide,{once:true});
      // Editing a workflow is not editing or sending the native chat draft.
      for (const type of ['keydown','keyup','beforeinput','input']) dialog.addEventListener(type,event=>event.stopPropagation());
      dialog.addEventListener('cancel',event=>{event.preventDefault();finish(null);});
      dialog.addEventListener('close',()=>finish(null));
      cancelButton.addEventListener('click',event=>{if(event.isTrusted)finish(null);});
      submit.addEventListener('click',event=>{
        if(!event.isTrusted||submit.disabled)return;
        finish(editor?editor.value:true);
      });
      try{dialog.showModal();(editor||cancelButton).focus();}
      catch{finish(null);}
    });
  }
  return Object.freeze({
    cancel,
    isOpen: () => active !== null,
    confirm: async (message,title='确认操作') => (await open({title,message}))===true,
    prompt: (title,value='') => open({title,value,action:'继续'})
  });
}

/* Presentation only: the backend owns plan generation, admission and queue. */
async function runPlaPlanPreview({event, port, snapshot, render, control, dialogs}) {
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
      if (await dialogs.confirm('当前会话尚有 计划检查点：\n\n'+summary+'\n\n取消这些尚未完成的队列项？已经发送的消息不能撤回。') && current() && !control.cancelled) {
        await call('cancel_queue',{ids:queue.entries.map(r=>r.id)});
        return '计划取消请求已处理';
      }
      return '计划已有待处理检查点';
    }
    const text = await dialogs.prompt('输入完整任务目标（PLA 将生成计划，确认后才加入执行队列）','');
    if (!text?.trim() || text.trim().length > 16000 || !current() || control.cancelled) return;
    requestId = crypto.randomUUID();
    let draft = await call('draft',{requestId,text:text.trim()});
    while (draft.state === 'generating' && current() && !control.cancelled) {
      control.phase = draft.phase || 'generating'; render();
      await new Promise(resolve=>setTimeout(resolve,1000));
      if (!current() || control.cancelled) break;
      draft = await call('status',{requestId});
    }
    if (!current() || control.cancelled) return '计划预览已取消';
    if (draft.state !== 'ready' || !Array.isArray(draft.stages)) throw new Error(draft.error || 'plan_not_ready');
    control.phase = ''; render();
    const plan = draft.stages.map((s,i)=>`${i+1}. ${s}`).join('\n\n');
    if (!await dialogs.confirm('完整计划预览：\n\n'+plan+'\n\n确认加入当前会话执行队列？首条消息包含完整目标和计划，后续检查点将在完成一轮后投递。')) return '计划未执行';
    if (!current() || control.cancelled) return '计划未执行';
    // Once admission started, don't report cancellation or resubmit on a lost
    // reply. The durable queue is authoritative; a later click inspects it.
    control.committing = true; render();
    const receipt = await call('commit',{requestId});
    committed = receipt.state === 'admitted';
    return committed ? '计划已加入执行队列' : '请检查 计划队列';
  } catch (error) {
    return control.committing ? '计划入队状态未确认，请重新打开 Plan 检查队列' : `Plan： ${String(error.message || error).slice(0,160)}`;
  } finally {
    if (requestId && !committed && !control.committing) {
      // Scope changes prevent a stale page from writing. A stranded preview
      // expires on the backend and never enqueues an input by itself.
      try { if (current()) await call('cancel',{requestId}); } catch {}
    }
  }
}

/* PLA's existing mode row, driven only by the isolated CoS presentation port.
 * No mode state, native send, timer-driven automation, or fallback engine. */
(() => {
  const states = {done:'目标判断完成',requesting:'正在请求判断', drafting:'正在生成续发指令', settling:'等待本轮结束', retrying:'正在重试', typing:'正在投递', sending:'正在投递'};
  function createPlaCosModeView({modes, options, preview, modeAction, objectiveButton, span, getPort}) {
    const controls = [];
    const dialogs = createPlaModeDialogs(() => options.getRootNode());
    let busy = false, notice = '', name = null, planControl = null, planNotice = '';
    const unavailable = () => ({available:false,connected:false,eligible:true,scopeState:'unknown',mode:null,objective:'',phase:'',reason:'',planAvailable:false,conversationId:null});
    function snapshot() {
      try { return getPort()?.snapshot() || unavailable(); } catch { return unavailable(); }
    }
    function render() {
      const s = snapshot();
      if (s.conversationId !== name) { dialogs.cancel(); name = s.conversationId; notice = ''; planNotice = ''; }
      if(!s.available)dialogs.cancel();
      for (const [i,c] of controls.entries()) {
        const mode = modes[i].id;
        c.disabled = busy || !s.available || mode === 'plan' && s.planAvailable !== true;
        const selected = s.available && s.mode === mode;
        c.setAttribute('aria-checked', String(selected));
        c.tabIndex = selected || !s.available && i === 0 ? 0 : -1;
      }
      const running = s.available && ['goal','loop'].includes(s.mode);
      const planningHere = planControl && planControl.conversationId === s.conversationId;
      modeAction.hidden = !running && !planningHere;
      modeAction.disabled = planningHere ? !!planControl.committing || planControl.cancelled : busy;
      modeAction.textContent = planningHere ? '取消计划预览' : '停止续发';
      modeAction.dataset.running = String(running);
      objectiveButton.hidden = !running;
      objectiveButton.disabled = busy;
      objectiveButton.textContent = s.objective ? '修改目标并启动' : '设置目标并启动';
      objectiveButton.title = '由 PLA 保存目标，空闲会话可能立即启动；不修改原生草稿。';
      const label = planningHere ? (planControl.committing ? '正在加入队列' : planControl.cancelled ? '正在取消' : planControl.phase ? '正在生成计划' : '等待计划确认') : busy ? '等待引擎确认' : !s.available ? (s.connected ? '等待识别会话' : '模式引擎未连接') : s.reason ? '模式异常' : s.mode === 'chat' ? '普通聊天' : states[s.phase] || (s.phase ? '引擎处理中' : `${s.mode === 'loop' ? 'Loop' : 'Goal'}已开启`);
      preview.dataset.state = s.reason ? 'error' : !s.connected ? 'warning' : notice && /已加入|已处理/.test(notice) || s.phase === 'done' ? 'success' : notice && /未确认|异常|不可用/.test(notice) ? 'warning' : running || planningHere || busy ? 'running' : 'idle';
      preview.textContent = notice || label;
      preview.title = s.reason ? String(s.reason).slice(0,400) : '模式状态来自内置引擎。';
      return s;
    }
    async function request(event, next) {
      if (!event.isTrusted || busy) return;
      const s = snapshot(), port = getPort();
      if (!s.available || !port || !s.conversationId || next === 'plan' && !s.planAvailable) return;
      if (next === 'plan') {
        busy = true; notice = ''; planNotice = ''; const control = {conversationId:s.conversationId,cancelled:false,committing:false};
        planControl = control; render();
        try { const message = await runPlaPlanPreview({event,port,snapshot,render,control,dialogs});
          if (snapshot().conversationId === s.conversationId) {notice = message || '';planNotice = notice;} }
        finally { planControl = null; busy = false; render(); }
        return;
      }
      if (next === s.mode) return;
      if (next !== 'chat' && !await dialogs.confirm(`启用 ${next === 'goal' ? 'Goal' : 'Loop'}？PLA 会依据当前会话和其配置判断并可能自动发送后续指令。`)) return;
      if (snapshot().conversationId !== s.conversationId || snapshot().mode !== s.mode || getPort() !== port) return;
      busy = true; notice = ''; render();
      try {
        const result = await port.requestMode(event, s.conversationId, next);
        if (snapshot().conversationId === s.conversationId && !result?.ok) notice = '未确认模式变更';
      } catch { if(snapshot().conversationId === s.conversationId) notice = '模式控制暂不可用'; }
      finally { busy = false; render(); }
    }
    for (const [i,mode] of modes.entries()) {
      const c = document.createElement('button'); c.type='button'; c.className='mode-option'; c.setAttribute('role','radio'); c.setAttribute('aria-label',mode.name);
      c.title = mode.id === 'plan' ? 'Plan：生成、确认、查看或取消队列' : mode.description;
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg'); svg.setAttribute('viewBox','0 0 16 16'); svg.setAttribute('aria-hidden','true');
      const path=document.createElementNS(svg.namespaceURI,'path'); path.setAttribute('d',mode.icon); svg.append(path); c.append(svg,span('mode-name',mode.name));
      c.addEventListener('mousedown',event=>{const editor=document.activeElement;if(event.button===0&&(editor?.matches('textarea')||editor?.isContentEditable))event.preventDefault();});
      c.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();void request(event,mode.id);});
      c.addEventListener('keydown',event=>{
        if(!event.isTrusted)return;
        if(event.key==='Enter'||event.key===' '){event.stopPropagation();return;}
        const direction=['ArrowRight','ArrowDown'].includes(event.key)?1:['ArrowLeft','ArrowUp'].includes(event.key)?-1:0;
        const order=event.key==='Home'?controls.map((_,j)=>j):event.key==='End'?controls.map((_,j)=>controls.length-1-j):direction?controls.map((_,j)=>(i+direction*(j+1)+controls.length)%controls.length):[];
        const next=order.find(j=>!controls[j].disabled);
        if(next===undefined)return;
        event.preventDefault();event.stopPropagation();controls[next].focus();void request(event,modes[next].id);
      });
      controls.push(c);options.append(c);
    }
    modeAction.textContent='停止续发';
    modeAction.title='关闭当前会话的自动模式，不直接操作原生发送或停止按钮。';
    modeAction.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();if (planControl && event.isTrusted && !planControl.committing) { planControl.cancelled=true; render(); return; } void request(event,'chat');});
    objectiveButton.addEventListener('click',async event=>{
      event.preventDefault();event.stopPropagation();if(!event.isTrusted||busy)return;
      const s=snapshot(),port=getPort();if(!s.available||!port||!['goal','loop'].includes(s.mode))return;
      const text=await dialogs.prompt('设置整体目标',s.objective||'');
      if(text===null||!text.trim()||text.trim().length>16000)return;
      if(!await dialogs.confirm('保存并由 PLA 启动此目标？','启动目标'))return;
      if(snapshot().conversationId!==s.conversationId||snapshot().mode!==s.mode||getPort()!==port)return;
      busy=true;notice='';render();
      try{const r=await port.saveAndStart(event,s.conversationId,text,s.mode);if(snapshot().conversationId===s.conversationId&&!r?.ok)notice='未确认目标';}
      catch{if(snapshot().conversationId===s.conversationId)notice='模式控制暂不可用';}
      finally{busy=false;render();}
    });
    function activitySnapshot(here) {
      const s=snapshot();
      if(!here||!s.available||s.conversationId!==here)return null;
      if(planControl?.conversationId===here||planNotice&&s.mode==='chat'){
        return {kind:'plan',mode:'Plan',stage:planControl?.conversationId===here?preview.textContent:'上次 Plan：'+planNotice,detail:'入队不等于执行完成',body:'',steps:[],at:null,done:false};
      }
      if(['goal','loop'].includes(s.mode))return {kind:'mode-setting',mode:s.mode==='loop'?'Loop':'Goal',stage:preview.textContent,detail:s.reason||'',body:'',steps:[],at:null,done:false};
      return null;
    }
    return Object.freeze({render,snapshot,activitySnapshot,dialogOpen:dialogs.isOpen,cancelDialogs:dialogs.cancel});
  }
  globalThis.createPlaCosModeView=createPlaCosModeView;
})();
