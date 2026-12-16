/* PLA projection of the CoS port. Only read-only polling; no mode engine. */
(() => {
  'use strict';
  const P = globalThis.PlaCosPeerProtocol;
  let peer = null, generation = 0, cached = null, updated = 0, reading = false, pending = false;
  let route = P.mainId(location.href);
  function syncRoute() {
    const next = P.mainId(location.href);
    if (next !== route) { route = next; generation++; cached = null; updated = 0; }
    return next;
  }
  function setPeer(value) {
    const next = P.validId(value) && value !== chrome.runtime.id ? value : null;
    if (next !== peer) { peer = next; generation++; cached = null; updated = 0; }
  }
  // Subscribe before reading to avoid restoring a revoked setting.
  let settingChanged = false;
  chrome.storage.onChanged.addListener((changed,area) => {
    if (area === 'local' && Object.hasOwn(changed,'plaCosPeerId')) {
      settingChanged = true; setPeer(changed.plaCosPeerId.newValue);
    }
  });
  chrome.storage.local.get('plaCosPeerId').then(s => { if (!settingChanged) setPeer(s.plaCosPeerId); }).catch(() => {});
  function snapshot() {
    const id = syncRoute();
    if (cached && id === cached.conversationId && Date.now()-updated < 3500) return cached;
    const temporary = new URL(location.href).searchParams.has('temporary-chat');
    return Object.freeze({conversationId:id,connected:false,available:false,eligible:!temporary,
      scopeState:id?'chat':'unknown',mode:'chat',objective:'',usable:false,phase:'',reason:'',planAvailable:false});
  }
  async function exchange(req) {
    const id = syncRoute(), target = peer, epoch = generation;
    if (!id || !target || id !== req.conversationId || !P.request(req)) return {ok:false,reason:'scope_unavailable'};
    let timer;
    try {
      const result = await Promise.race([
        chrome.runtime.sendMessage(target,req),
        new Promise((_,reject) => { timer=setTimeout(()=>reject(new Error('timeout')),req.op==='snapshot'?3500:req.op==='mode'?20000:215000); })
      ]);
      if (syncRoute() !== id || peer !== target || generation !== epoch) return {ok:false,reason:'scope_changed'};
      const s = P.projection(result?.snapshot,id);
      cached = s ? Object.freeze(s) : null; updated = s ? Date.now() : 0;
      return {ok:result?.ok === true && !!s, snapshot:cached,reason:result?.ok === true && s ? null : 'not_confirmed'};
    } catch {
      if (generation === epoch) { cached = null; updated = 0; }
      return {ok:false,reason:'transport_unavailable'};
    } finally { clearTimeout(timer); }
  }
  async function refresh() {
    const id = syncRoute();
    if (reading || pending || !id || !peer) return;
    reading = true;
    try { await exchange({protocol:P.VERSION,op:'snapshot',conversationId:id}); }
    finally { reading = false; }
  }
  async function mutate(event,req) {
    if (!event?.isTrusted || pending || !snapshot().available || snapshot().conversationId !== req.conversationId)
      return {ok:false,reason:'scope_unavailable'};
    pending = true;
    // Ignore any older read racing this mutation.
    generation++;
    try { return await exchange(req); }
    finally { pending = false; }
  }
  Object.defineProperty(globalThis,'PLA_COS_MODE_PORT',{value:Object.freeze({
    snapshot,
    requestMode:(event,conversationId,mode)=>mutate(event,{protocol:P.VERSION,op:'mode',conversationId,mode}),
    saveAndStart:(event,conversationId,objective,mode)=>mutate(event,{protocol:P.VERSION,op:'objective',conversationId,mode,objective})
  }),configurable:false});
  setInterval(refresh,1000);
  void refresh();
})();
