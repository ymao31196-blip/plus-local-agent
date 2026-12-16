  // Display-only projection of the pinned CoS per-turn call reader. Never
  // feed these entries into the mode engine, recorder, request ownership, or
  // pending tool/Goal logic. A returned response is not proof of success.
  const plaActivityRoots = new Map();
  function clearPlaToolActivity() {
    for (const record of plaActivityRoots.values()) record.root.remove();
    plaActivityRoots.clear();
  }

  function readPlaDisplayCalls(raw) {
    const valid = [], seen = new Set(), duplicates = new Set();
    for (const call of (Array.isArray(raw) ? raw : []).slice(0, FIBER_MAX_CALLS)) {
      if (!call || !['pla', 'cos'].includes(call.source) || typeof call.tool !== 'string' ||
          !TOOL_NAME.test(call.tool) || typeof call.messageId !== 'string' || !call.messageId || call.messageId.length > 200) continue;
      if (seen.has(call.messageId)) { duplicates.add(call.messageId); continue; }
      seen.add(call.messageId);
      valid.push({ source: call.source, tool: call.tool, messageId: call.messageId,
        answered: call.answered === true, createTime: Number.isFinite(call.createTime) ? call.createTime : null });
    }
    return valid.filter(call => !duplicates.has(call.messageId));
  }

  function paintPlaToolActivity() {
    // The optional view cannot interrupt any original mode state transition.
    try { paintPlaToolActivityImpl(); } catch { clearPlaToolActivity(); }
  }

  function paintPlaToolActivityImpl() {
    const here = CLF_DOM.conversationId();
    if (!alive || !here || here !== conversationId || !fiberPresent ||
        (location.origin !== 'https://chatgpt.com') || location.search || location.hash || desktopDecisionChat()) {
      clearPlaToolActivity(); return;
    }
    if (presentationScrollActive() || fiberAsking) return;
    const targets = [];
    for (const turn of CLF_DOM.presentationTurns()) {
      if (turn.role !== 'assistant') continue;
      const evidence = fiberTurnFor(turn);
      // No fallback to active tab, nearest message, or a different route.
      if (!evidence || evidence.conversationConflict || evidence.conversationId !== here || !evidence.displayCalls?.length) continue;
      const anchor = (turn.nodes || [turn.node]).find(node => node?.isConnected && node.parentElement);
      if (!anchor) continue;
      const shell = anchor.matches('[data-turn-key]');
      const questions = shell ? [...anchor.querySelectorAll('[data-content-search-unit-key$=":user"]')]
        .filter(node => node.closest('[data-turn-key]') === anchor && node.parentElement) : [];
      // The shell contains both roles. Use its unique user slot as the boundary;
      // when the question is virtualized, keep the activity beside the exchange.
      targets.push({anchor: questions.length === 1 ? questions[0] : anchor,
        after: shell, evidence});
    }
    const owners = new Map();
    for (const {evidence} of targets) for (const call of evidence.displayCalls)
      owners.set(call.messageId, (owners.get(call.messageId) || 0) + 1);
    const retained = new Set();
    for (const {anchor,after,evidence} of targets) {
      const calls = evidence.displayCalls.filter(call => owners.get(call.messageId) === 1);
      if (!calls.length) continue;
      const key = JSON.stringify([here, calls[0].messageId]);
      if (retained.has(key)) continue;
      retained.add(key);
      let record = plaActivityRoots.get(key);
      if (!record) {
        const root = document.createElement('div');
        root.className = 'clf-stream pla-tool-activity';
        root.setAttribute('role','group'); root.setAttribute('aria-label','PLA / CoS tool activity');
        const label = document.createElement('div'); label.className = 'pla-tool-activity-label';
        const body = document.createElement('div'); body.className = 'pla-tool-activity-body';
        root.append(label,body);
        record = {root, label, body, rows:new Map(), toolGroups:new Map(), signature:null};
        plaActivityRoots.set(key,record);
      }
      // Use the upstream CoS stream row and adjacent-call disclosure renderer.
      // A dedicated display feed has no authority to read backend details.
      const entries = calls.map((call,i) => ({
        kind:'tool_call', seq:i+1, callId:'pla-display:'+call.messageId, tool:call.tool,
        summary:{kind:'other',title:(call.source==='pla'?'PLA':'CoS')+' · '+call.tool,
          metric:call.answered?'已回传':'未确认回传'},
        displayOutcome:{label:call.answered?'已回传（执行结果以工具实际返回为准）':'尚无已确认的返回'},
        time:call.createTime === null ? 0 : call.createTime * (call.createTime < 1e12 ? 1000 : 1)
      }));
      const signature = JSON.stringify(entries);
      if (record.signature !== signature) {
        const rows = new Set(), groups = new Set();
        const counts = ['pla','cos'].map(source => [source,calls.filter(call => call.source === source).length]);
        record.label.textContent = '工具活动 · '+counts.filter(([,n])=>n).map(([source,n])=>(source==='pla'?'PLA':'CoS')+' '+n).join(' · ');
        renderStreamChunk(record.body,entries,record,rows,groups);
        for (const k of record.rows.keys()) if (!rows.has(k)) record.rows.delete(k);
        for (const k of record.toolGroups.keys()) if (!groups.has(k)) record.toolGroups.delete(k);
        record.signature=signature;
      }
      // This is an additive sibling; never call replaceActivity/hideActivity or
      // mutate native messages and composer. The disclosure is kept through polls.
      if (record.root.parentElement !== anchor.parentElement || (after ? anchor.nextSibling !== record.root : record.root.nextSibling !== anchor))
        anchor.parentElement.insertBefore(record.root,after ? anchor.nextSibling : anchor);
    }
    for (const [key,record] of plaActivityRoots) if (!retained.has(key)) {
      record.root.remove(); plaActivityRoots.delete(key);
    }
  }
