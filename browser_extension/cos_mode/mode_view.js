/* PLA's existing mode row, driven only by the isolated CoS presentation port.
 * No mode state, native send, timer-driven automation, or fallback engine. */
(() => {
  const states = {requesting:'正在请求判断', drafting:'正在生成续发指令', settling:'等待本轮结束', retrying:'CoS 正在重试', typing:'CoS 正在投递', sending:'CoS 正在投递'};
  function createPlaCosModeView({modes, options, preview, modeAction, objectiveButton, span, getPort}) {
    const controls = [];
    let busy = false, notice = '', name = null;
    const unavailable = () => ({available:false,connected:false,eligible:true,scopeState:'unknown',mode:null,objective:'',phase:'',reason:'',planAvailable:false,conversationId:null});
    function snapshot() {
      try { return getPort()?.snapshot() || unavailable(); } catch { return unavailable(); }
    }
    function render() {
      const s = snapshot();
      if (s.conversationId !== name) { name = s.conversationId; notice = ''; }
      for (const [i,c] of controls.entries()) {
        const mode = modes[i].id;
        c.disabled = busy || !s.available || mode === 'plan' && s.planAvailable !== true;
        const selected = s.available && s.mode === mode;
        c.setAttribute('aria-checked', String(selected));
        c.tabIndex = selected || !s.available && i === 0 ? 0 : -1;
      }
      const running = s.available && ['goal','loop'].includes(s.mode);
      modeAction.hidden = !running;
      modeAction.disabled = busy;
      modeAction.dataset.running = String(running);
      objectiveButton.hidden = !running;
      objectiveButton.disabled = busy;
      objectiveButton.textContent = s.objective ? '修改目标并启动' : '设置目标并启动';
      objectiveButton.title = '由 CoS 保存目标，空闲会话可能立即启动；不修改原生草稿。';
      const label = busy ? '等待 CoS 确认' : !s.available ? (s.connected ? '等待 CoS 会话' : 'CoS 未连接') : s.reason ? 'CoS：需检查' : s.mode === 'chat' ? '普通聊天' : states[s.phase] || (s.phase ? `CoS：${s.phase}` : `${s.mode === 'loop' ? 'Loop' : 'Goal'}已开启`);
      preview.textContent = notice || label;
      preview.title = s.reason ? String(s.reason).slice(0,400) : '状态由 CoS 引擎返回。Plan 尚未接入；PLA 不独立续发。';
      return s;
    }
    async function request(event, next) {
      if (!event.isTrusted || busy) return;
      const s = snapshot(), port = getPort();
      if (!s.available || !port || !s.conversationId || next === 'plan' && !s.planAvailable) return;
      if (next === s.mode) return;
      if (next !== 'chat' && !window.confirm(`启用 CoS ${next === 'goal' ? 'Goal' : 'Loop'}？CoS 会依据当前会话和其配置判断并可能自动发送后续指令。`)) return;
      if (snapshot().conversationId !== s.conversationId || snapshot().mode !== s.mode || getPort() !== port) return;
      busy = true; notice = ''; render();
      try {
        const result = await port.requestMode(event, s.conversationId, next);
        if (snapshot().conversationId === s.conversationId && !result?.ok) notice = 'CoS 未确认模式变更';
      } catch { if(snapshot().conversationId === s.conversationId) notice = 'CoS 控制暂不可用'; }
      finally { busy = false; render(); }
    }
    for (const [i,mode] of modes.entries()) {
      const c = document.createElement('button'); c.type='button'; c.className='mode-option'; c.setAttribute('role','radio'); c.setAttribute('aria-label',mode.name);
      c.title = mode.id === 'plan' ? '等待接入 CoS 原生 Plan' : mode.description;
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
    modeAction.title='关闭当前会话的 CoS 模式，不直接操作原生发送或停止按钮。';
    modeAction.addEventListener('click',event=>{event.preventDefault();event.stopPropagation();void request(event,'chat');});
    objectiveButton.addEventListener('click',async event=>{
      event.preventDefault();event.stopPropagation();if(!event.isTrusted||busy)return;
      const s=snapshot(),port=getPort();if(!s.available||!port||!['goal','loop'].includes(s.mode))return;
      const text=window.prompt('设置整体目标（CoS 保存后可能立即启动）',s.objective||'');
      if(text===null||!text.trim()||text.trim().length>16000)return;
      if(!window.confirm('保存并由 CoS 启动此目标？'))return;
      if(snapshot().conversationId!==s.conversationId||snapshot().mode!==s.mode||getPort()!==port)return;
      busy=true;notice='';render();
      try{const r=await port.saveAndStart(event,s.conversationId,text,s.mode);if(snapshot().conversationId===s.conversationId&&!r?.ok)notice='CoS 未确认目标';}
      catch{if(snapshot().conversationId===s.conversationId)notice='CoS 控制暂不可用';}
      finally{busy=false;render();}
    });
    return Object.freeze({render,snapshot});
  }
  globalThis.createPlaCosModeView=createPlaCosModeView;
})();
