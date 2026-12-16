/* Shared narrow wire schema. No cookies, tokens, transcript or native I/O. */
(() => {
  'use strict';
  const VERSION = 'pla-cos-mode-v1';
  const PLA_ID = 'idkmjhpfmbbhkopfhijahbigpdbfacea';
  const validId = id => typeof id === 'string' && /^[a-p]{32}$/.test(id);
  const conversation = id => typeof id === 'string' && /^[a-zA-Z0-9-]{8,128}$/.test(id);
  const modes = ['chat','goal','loop'];
  function mainId(url) {
    try {
      const u = new URL(url);
      // Deliberately exclude temporary/worker/ambiguous routes and flags.
      if (u.origin !== 'https://chatgpt.com' || u.search || u.hash) return null;
      const m = u.pathname.match(/^\/(?:g\/[a-zA-Z0-9_-]+\/)?c\/([a-zA-Z0-9-]{8,128})\/?$/);
      return m ? m[1] : null;
    } catch { return null; }
  }
  function request(r) {
    if (!r || typeof r !== 'object' || Array.isArray(r) || r.protocol !== VERSION || !conversation(r.conversationId)) return null;
    let keys = ['protocol','op','conversationId'];
    if (r.op === 'mode') {
      if (!modes.includes(r.mode)) return null;
      keys.push('mode');
    } else if (r.op === 'objective') {
      if (!['goal','loop'].includes(r.mode) || typeof r.objective !== 'string' || !r.objective.trim() || r.objective.length > 16000) return null;
      keys.push('mode','objective');
    } else if (r.op !== 'snapshot') return null;
    if (Object.keys(r).length !== keys.length || keys.some(k => !Object.hasOwn(r,k))) return null;
    return Object.fromEntries(keys.map(k => [k,r[k]]));
  }
  function projection(s,id) {
    if (!s || s.conversationId !== id || !conversation(id) || !modes.includes(s.mode) ||
        typeof s.objective !== 'string' || s.objective.length > 16000) return null;
    const eligible = s.eligible === true;
    const connected = s.connected === true;
    const available = connected && eligible && s.available === true && s.scopeState === 'chat';
    // Never forward arbitrary error strings (they can contain app paths etc.).
    const phases = ['requesting','drafting','settling','retrying','typing','sending','running','idle','paused','done','stopped','error'];
    return {conversationId:id, connected, eligible, available, scopeState:'chat',
      mode: available ? s.mode : 'chat', objective: available ? s.objective : '',
      usable: available && s.usable === true, phase: available && phases.includes(s.phase) ? s.phase : '',
      reason: available && s.reason ? 'engine_attention' : '', planAvailable:false};
  }
  function response(result,id) {
    const s = projection(result?.snapshot,id);
    return {ok: result?.ok === true && !!s, reason: result?.ok === true && s ? null : 'not_confirmed', ...(s ? {snapshot:s} : {})};
  }
  const api = Object.freeze({VERSION,PLA_ID,validId,mainId,request,projection,response});
  if (typeof module === 'object' && module.exports) module.exports = api;
  else if (!globalThis.PlaCosPeerProtocol) Object.defineProperty(globalThis,'PlaCosPeerProtocol',{value:api,configurable:false});
})();
