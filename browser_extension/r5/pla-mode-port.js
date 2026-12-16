/* PLA presentation adapter for the pinned CoS mode engine. No task driver,
 * helper ownership, input queue or mode state is maintained here. */
(function (root) {
  'use strict';
  function createPlaCosModePort(api) {
    function snapshot() {
      const where = api.composerChat();
      const configuration = api.configuration();
      const connected = api.connected() === true;
      const scoped = where?.state === 'chat' && !!where.id;
      const config = scoped ? configuration : null;
      const eligible = api.eligible() === true;
      const scope = connected && scoped && eligible && config && config.blocked !== 'worker' && config.blocked !== 'blocked';
      const enabled = config?.enabled === true || (config?.own !== true && !!config?.objective);
      const mode = !enabled ? 'chat' : config?.mode === 'loop' ? 'loop' : 'goal';
      return Object.freeze({
        conversationId: scoped ? where.id : null,
        connected, available: !!scope, eligible, scopeState: where?.state || 'unknown', mode,
        objective: typeof config?.objective === 'string' ? config.objective : '',
        usable: !!scope && api.usable() === true,
        phase: scoped ? String(api.phase() || '') : '',
        reason: scoped ? String(api.reason() || '') : '',
        planAvailable: !!scope && mode === 'chat' && typeof api.planRequest === 'function'
      });
    }

    // The caller forwards the real, trusted click from the PLA controls. This
    // port invokes CoS's own UI actions; CoS decides any subsequent delivery.
    async function performMode(conversationId, next) {
      const before = snapshot();
      if (!['chat', 'goal', 'loop'].includes(next)) return { ok: false, reason: 'unsupported_mode' };
      if (!before.available || before.conversationId !== conversationId) return { ok: false, reason: 'scope_unavailable' };
      if (api.modeSettled && !api.modeSettled()) return { ok: false, reason: 'busy' };
      const map = mode => mode === 'chat' ? 'off' : mode;
      await api.setMode(map(next), map(before.mode));
      // Upstream setMode deliberately launches setSetting without awaiting it.
      // Wait for its existing menuBusy latch, never issue a second write.
      if (api.modeSettled) {
        const deadline = Date.now() + 15000;
        while (!api.modeSettled() && Date.now() < deadline) {
          if (snapshot().conversationId !== conversationId) return { ok: false, reason: 'scope_changed' };
          await new Promise(resolve => setTimeout(resolve, 50));
        }
        if (!api.modeSettled()) return { ok: false, reason: 'not_confirmed' };
      }
      const after = snapshot();
      if (after.conversationId !== conversationId) return { ok: false, reason: 'scope_changed' };
      return { ok: after.mode === next, reason: after.mode === next ? null : 'not_confirmed', snapshot: after };
    }

    // CoS saveObjective deliberately starts a run for an idle chat. A caller
    // must therefore label this action as Save and start, not as passive edit.
    async function performObjective(conversationId, objective, mode) {
      const before = snapshot();
      if (!before.available || before.conversationId !== conversationId) return { ok: false, reason: 'scope_unavailable' };
      if (api.modeSettled && !api.modeSettled() || api.objectiveSettled && !api.objectiveSettled()) return { ok: false, reason: 'busy' };
      if (!['goal', 'loop'].includes(mode) || typeof objective !== 'string' || !objective.trim() || objective.trim().length > 16000)
        return { ok: false, reason: 'invalid_objective' };
      await api.saveObjective(objective, mode);
      const after = snapshot();
      if (after.conversationId !== conversationId) return { ok: false, reason: 'scope_changed' };
      const ok = after.mode === mode && after.objective === objective.trim();
      return { ok, reason: ok ? null : 'not_confirmed', snapshot: after };
    }

    const denied = reason => ({ ok: false, reason });
    async function requestMode(event, conversationId, next) {
      return event?.isTrusted ? performMode(conversationId, next) : denied('user_gesture_required');
    }
    async function saveAndStart(event, conversationId, objective, mode) {
      return event?.isTrusted ? performObjective(conversationId, objective, mode) : denied('user_gesture_required');
    }
    // Cross-extension requests have a separately authenticated, opt-in
    // transport. Do not invent a trusted DOM event to invoke the engine.
    async function requestFromPeer(authority, request) {
      if (!api.peerAuthority || authority !== api.peerAuthority) return denied('peer_denied');
      if (snapshot().conversationId !== request.conversationId) return denied('scope_unavailable');
      if (request.op === 'snapshot') return { ok: true, snapshot: snapshot() };
      if (request.op === 'mode') return performMode(request.conversationId, request.mode);
      if (request.op === 'objective') return performObjective(request.conversationId, request.objective, request.mode);
      return denied('unsupported_operation');
    }
    async function requestPlan(event, conversationId, action, body) {
      const before = snapshot();
      if (!event?.isTrusted || !before.available || before.mode !== 'chat' || before.conversationId !== conversationId || !api.planRequest) return denied('scope_unavailable');
      return api.planRequest(conversationId, action, body);
    }
    return Object.freeze({ snapshot, requestMode, saveAndStart, requestFromPeer, requestPlan });
  }
  if (typeof module === 'object' && module.exports) module.exports = { createPlaCosModePort };
  else if (!root.createPlaCosModePort) Object.defineProperty(root, 'createPlaCosModePort', { value: createPlaCosModePort, configurable: false });
})(globalThis);
