/* Installed only in the CoS isolated world, with a private port capability. */
(() => {
  'use strict';
  const P = globalThis.PlaCosPeerProtocol;
  function installPlaCosPeerPage({port,authority,isAlive=()=>true}) {
    let busy = false, disposed = false;
    const listener = (message,sender,reply) => {
      if (disposed || !isAlive() || message?.type !== 'pla-mode-peer-v1') return;
      const req = P.request(message.request);
      if (!req || sender.id !== chrome.runtime.id || sender.tab ||
          sender.url !== chrome.runtime.getURL('background.js') ||
          window !== window.top || P.mainId(location.href) !== req.conversationId) {
        reply({ok:false,reason:'peer_denied'}); return;
      }
      const mutate = req.op !== 'snapshot';
      if (mutate && busy) { reply({ok:false,reason:'busy'}); return; }
      if (mutate) busy = true;
      (async () => {
        try {
          // Recheck consent and document after dispatch, before any engine call.
          const {plaModePeerEnabled} = await chrome.storage.local.get('plaModePeerEnabled');
          if (disposed || !isAlive() || plaModePeerEnabled !== true || P.mainId(location.href) !== req.conversationId ||
              (mutate && port.snapshot().eligible !== true)) return {ok:false,reason:'scope_unavailable'};
          const res = await port.requestFromPeer(authority,req);
          return !disposed && isAlive() && P.mainId(location.href) === req.conversationId ? P.response(res,req.conversationId) : {ok:false,reason:'scope_changed'};
        } catch { return {ok:false,reason:'engine_unavailable'}; }
        finally { if (mutate) busy = false; }
      })().then(reply);
      return true;
    };
    chrome.runtime.onMessage.addListener(listener);
    return () => { disposed=true; chrome.runtime.onMessage.removeListener(listener); };
  }
  if (!globalThis.installPlaCosPeerPage) Object.defineProperty(globalThis,'installPlaCosPeerPage',{value:installPlaCosPeerPage,configurable:false});
})();
