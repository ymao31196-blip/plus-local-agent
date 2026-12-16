  // Read-only projection of the original CoS stage. The PLA strip may acknowledge
  // a visible projection, never an execution decision or a native Send.
  let plaStageOwner = null;
  function readPlaModeStage(here) {
    if (!plaToolPage(here)) return null;
    const native = Boolean(generating || CLF_DOM.generating());
    const view = stageView({
      job, progress: operationProgress, changedAt: lastChangeAt,
      summary: compactionSummaryProgress(), generating: native,
      goal: goalConfig
        ? { ...goalConfig, phase: goalPhase, error: goalError, retryMs: goalRetryWaitMs, draft: goalDraft, opening: false }
        : null
    });
    const key = view && goalStageDismissKey(view);
    const stage = view && !(key && dismissedGoalStage === key) ? {
      kind: view.kind, stage: String(view.stage || ''), detail: String(view.detail || ''),
      body: String(view.body || '').slice(0, 20000),
      steps: Array.isArray(view.steps) ? view.steps.slice(0, 12).map(String) : [],
      at: Number.isInteger(view.at) ? view.at : null, done: view.done === true,
      mode: goalConfig?.mode === 'loop' ? 'Loop' : 'Goal'
    } : null;
    return { native, stage };
  }
  function claimPlaModeStage(here, host, kind) {
    if (!plaToolPage(here) || !host || host.id !== 'pla-companion-entry' ||
        !host.isConnected || host.hidden || !kind) {
      plaStageOwner = null; return;
    }
    plaStageOwner = { here, host, kind, until: Date.now() + 2000 };
  }
  function plaModeStageClaimed(view) {
    const owner = plaStageOwner;
    if (!owner || owner.until < Date.now() || !plaToolPage(owner.here) ||
        owner.kind !== view.kind || !owner.host.isConnected || owner.host.hidden) return false;
    const rect = owner.host.getBoundingClientRect();
    const css = getComputedStyle(owner.host);
    return rect.width > 0 && rect.height > 0 && css.visibility === 'visible' && css.display !== 'none';
  }
  globalThis.PLA_COS_STAGE_STATUS = Object.freeze({ read: readPlaModeStage, claim: claimPlaModeStage });
