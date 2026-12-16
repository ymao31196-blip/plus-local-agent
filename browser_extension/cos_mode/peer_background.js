/* CoS service worker: authenticate exactly one extension and one live document.
 * This adapter cannot access CoS's pairing token or any backend endpoints. */
(() => {
  'use strict';
  const P = globalThis.PlaCosPeerProtocol;
  const pending = new Set();
  const fail = reason => ({ok:false,reason});
  const consent = async () => (await chrome.storage.local.get('plaModePeerEnabled')).plaModePeerEnabled === true;
  async function live(sender,id) {
    if (sender.id !== P.PLA_ID || sender.frameId !== 0 ||
        sender.documentLifecycle !== 'active' || !sender.documentId ||
        !Number.isInteger(sender.tab?.id) || P.mainId(sender.url) !== id) return false;
    const tab = await chrome.tabs.get(sender.tab.id);
    return P.mainId(tab.url) === id && !tab.discarded;
  }
  chrome.runtime.onMessageExternal.addListener((message,sender,reply) => {
    if (message?.protocol !== P.VERSION) return;
    const req = P.request(message);
    if (!req || sender.id !== P.PLA_ID) { reply(fail('peer_denied')); return; }
    const key = sender.tab?.id;
    const mutate = req.op !== 'snapshot';
    if (mutate && pending.has(key)) { reply(fail('busy')); return; }
    if (mutate) pending.add(key);
    (async () => {
      try {
        if (!await consent() || !await live(sender,req.conversationId)) return fail('peer_denied');
        const result = await chrome.tabs.sendMessage(key,{type:'pla-mode-peer-v1',request:req},{documentId:sender.documentId});
        if (!await consent() || !await live(sender,req.conversationId)) return fail('scope_changed');
        return P.response(result,req.conversationId);
      } catch { return fail('transport_unavailable'); }
      finally { if (mutate) pending.delete(key); }
    })().then(reply);
    return true;
  });
})();
