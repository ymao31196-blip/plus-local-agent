"""Source-only R5 V7 overlay of the exact, verified V6 content script.

No new page reader, selector, interaction, API or authority. Only lifecycle,
transport and presentation scheduling fixes. Generates an isolated source tree.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha

HERE = Path(__file__).resolve().parent
PARENT = BUILD / 'cos-mode-r5-goal-retry-guard-v6'
PIN = '0b7368f50066f3e1228fef1938fe90341bb483794e1cc3045585166852cfe7c1'
SOURCE_MANIFEST = 'PLA_R5_OBSERVER_SOURCE.json'
TEST = HERE / 'test_goal_observer_lifecycle_r5.cjs'


def patch_content(s: str) -> str:
    # Paint can run many times without sampling. Only an accepted fresh scan
    # advances the receipt scan clock; attempted scans are throttled separately.
    s = edit(s, '      plaToolScannedAt=Date.now();\n      const calls=[],owners=new Map();',
        '      const calls=[],owners=new Map();')
    s = edit(s, '  let fiberAsking = null;', '  let fiberAsking = null;\n  let fiberAskingScope = null;')
    s = edit(s, '''    if (fiberAsking) return fiberAsking;
    const nonce = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    fiberAsking = new Promise((resolve) => {
      let done = false;''', '''    const scope = { epoch, conversationId, route: CLF_DOM.conversationId() };
    const current = () => alive && epoch === scope.epoch && conversationId === scope.conversationId &&
      CLF_DOM.conversationId() === scope.route;
    if (!current()) return Promise.resolve(null);
    if (fiberAsking) {
      const pending = fiberAskingScope;
      if (pending?.epoch === scope.epoch && pending.conversationId === scope.conversationId && pending.route === scope.route) return fiberAsking;
      // Do not attach a new navigation to an older frame, or overlap MAIN scans.
      return fiberAsking.then(() => current() ? askFiber() : null);
    }
    const nonce = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    const flight = new Promise((resolve) => {
      let done = false, timer;''')
    s = edit(s, '''        window.removeEventListener('message', onMessage);
        fiberAsking = null;
        resolve(rows);''', '''        window.removeEventListener('message', onMessage);
        clearTimeout(timer);
        resolve(current() ? rows : null);''')
    s = edit(s, '''        if (event.source !== window) return;
        const data = event.data;
        if (!data || typeof data !== 'object') return;
        if (data.source !== FIBER_REPLY''', '''        if (event.source !== window || event.origin !== location.origin) return;
        const data = event.data;
        if (!data || typeof data !== 'object') return;
        if (data.source !== FIBER_REPLY''')
    s = edit(s, '''      setTimeout(() => finish(null), FIBER_TIMEOUT_MS);
      try {
        window.postMessage({ source: FIBER_ASK, nonce, apps: CLF_DOM.connectorNames(), appIds: CLF_DOM.connectorApps() }, location.origin);
      } catch {
        finish(null);
      }
    });
    return fiberAsking;''', '''      timer = setTimeout(() => finish(null), FIBER_TIMEOUT_MS);
      try {
        window.postMessage({ source: FIBER_ASK, nonce, apps: CLF_DOM.connectorNames(), appIds: CLF_DOM.connectorApps() }, location.origin);
      } catch {
        finish(null);
      }
    });
    fiberAsking = flight;
    fiberAskingScope = scope;
    // Cleanup happens after assignment, including synchronous postMessage failure.
    const release = () => { if (fiberAsking === flight) { fiberAsking = null; fiberAskingScope = null; } };
    void flight.then(release, release);
    return flight;''')
    s = edit(s, '''    let answer = await askFiber();
    if (answer === null) {''', '''    const scanCurrent = () => alive && epoch === askedEpoch && conversationId === askedConversation &&
      CLF_DOM.conversationId() === routeConversation;
    let answer = await askFiber();
    if (!scanCurrent()) return false;
    if (answer === null) {''')
    s = edit(s, '''      const repair = await repairFiberReader();
      if (repair && repair.ok === true) answer = await askFiber();''', '''      const repair = await repairFiberReader();
      if (!scanCurrent()) return false;
      if (repair && repair.ok === true) answer = await askFiber();
      if (!scanCurrent()) return false;''')
    s = edit(s, '''    const helperReturned = fiberPresent !== true;
    fiberPresent = true;
    if (helperReturned) retryAfterHelperReturned();''', '''    const helperReturned = fiberPresent !== true || fiberTurns.size === 0;
    fiberPresent = true;''')
    s = edit(s, '''    for (const [index, value] of fiberTurns) if (value === null) fiberTurns.delete(index);
    paintPlaToolActivity();''', '''    for (const [index, value] of fiberTurns) if (value === null) fiberTurns.delete(index);
    const readableScan = fiberTurns.size > 0;
    if (readableScan) {
      if (helperReturned) retryAfterHelperReturned();
      if (plaToolPage(askedConversation)) plaToolScannedAt = Date.now();
    }
    // An empty frame is transport success only. Invalidate stale turn descriptors
    // but keep the helper-present fence; never grant a final or degraded fallback.
    if (!readableScan && fiberRows.size === 0) return false;
    paintPlaToolActivity();''')
    s = edit(s, '    if (presentationOnly) return true;', '    if (presentationOnly) return readableScan;')
    s = edit(s, '''    void flush();
    return true;
  }

  /** What the page says about this block, or null. */''', '''    void flush();
    return readableScan;
  }

  /** What the page says about this block, or null. */''')
    s = edit(s, '    helperDeferral = fiberPresent === true ? null : { forId, forEpoch: epoch, why };',
        '    helperDeferral = fiberPresent === true && fiberTurns.size > 0 ? null : { forId, forEpoch: epoch, why };')
    # Existing observation tick: no new timer or new model request. Keep collecting
    # a pending exact helper decision when native generation briefly disappears.
    s = edit(s, '    if (continuationJournalPending || generating || pendingSendEvidence) {',
        '    const pendingDecisionEvidence = maintainPlaDesktopDecision();\n    if (continuationJournalPending || generating || pendingSendEvidence || pendingDecisionEvidence) {')
    s = edit(s, '        decision.epoch = epoch;\n        // The newer shell',
        '        decision.epoch = epoch;\n        decision.scanUntil = Date.now() + 20 * 60_000;\n        // The newer shell')
    start = s.index('  function publishDesktopDecision(decision) {')
    end = s.index('  function completeDesktopDecision() {', start)
    s = s[:start] + PUBLISH + s[end:]
    s = edit(s, '''    if (!decision?.messageId || !decision.onTarget() || decision.response || pendingTools > 0 || stopRequestedAt) return;''',
        '''    if (!decision?.messageId || !decision.onTarget() || pendingTools > 0 || stopRequestedAt) return;
    if (decision.response) { publishDesktopDecision(decision); return; }''')
    # Preserve the existing terminal check and exact accepted user relation. Pin
    # the provider thread only when the same scan proves the accepted user.
    s = edit(s, '''    if (!turn?.endMessageId || turn.conversationConflict || turn.endMessageId !== assistant.id ||
        (callsOpen && !(userDropped && !CLF_DOM.generating()))) return;
    if (decision.temporary && !userDropped) {''', '''    if (!turn || turn.conversationConflict) return;
    if (decision.temporary && !userDropped) {''')
    s = edit(s, '''              (message.rawMessageId === decision.messageId || message.messageId === decision.messageId))) return;
      } else if (!acceptedTemporaryDecisionUser(messages[userIndex], decision)) return;
    } else if (turn.conversationId !== decision.conversationId) return;
    const terminal =''', '''              (message.rawMessageId === decision.messageId || message.messageId === decision.messageId))) return;
        if (turn.conversationId) {
          if (decision.providerThread && decision.providerThread !== turn.conversationId) return;
          decision.providerThread = turn.conversationId;
        }
      } else if (!acceptedTemporaryDecisionUser(messages[userIndex], decision)) return;
      if (decision.providerThread && decision.providerThread !== turn.conversationId) return;
    } else if (decision.temporary) {
      // Collapsed temporary exchange: never infer identity from a null route or
      // a lone answer. Require its concrete route or the previously joined user.
      if (!turn.conversationId || (turn.conversationId !== decision.conversationId &&
          turn.conversationId !== decision.providerThread)) return;
    } else if (turn.conversationId !== decision.conversationId) return;
    if (!turn.endMessageId || turn.endMessageId !== assistant.id ||
        (callsOpen && !(userDropped && !CLF_DOM.generating()))) return;
    const terminal =''')
    return s


PUBLISH = '''  function plaDecisionCurrent(decision) {
    return desktopDecision === decision && alive && epoch === decision.epoch &&
      decision.onTarget() && CLF_DOM.conversationId() === decision.conversationId;
  }
  function maintainPlaDesktopDecision(now = Date.now()) {
    const decision = desktopDecision;
    if (!decision?.messageId || decision.accepted || !plaDecisionCurrent(decision)) return false;
    if (decision.response) { publishDesktopDecision(decision); return false; }
    if (!Number.isFinite(decision.scanUntil) || now >= decision.scanUntil || stopRequestedAt ||
        fiberAsking || now - (decision.scanAt || 0) < 2000) return false;
    decision.scanAt = now;
    return true;
  }
  function publishDesktopDecision(decision) {
    if (!decision.response || decision.accepted || decision.publishing || decision.publishStopped ||
        (!decision.conversationId && !decision.temporary) || !plaDecisionCurrent(decision) ||
        stopRequestedAt || pendingTools > 0 || (decision.publishAttempts || 0) >= 3 ||
        Date.now() < (decision.publishRetryAt || 0)) return;
    const captured = decision.response, route = decision.conversationId;
    const current = () => plaDecisionCurrent(decision) && decision.conversationId === route &&
      decision.response === captured && !stopRequestedAt && pendingTools === 0;
    decision.publishing = true;
    decision.publishAttempts = (decision.publishAttempts || 0) + 1;
    const defer = () => { decision.publishRetryAt = Date.now() + 1000 * decision.publishAttempts; };
    // The engine already treats exact id+owner+response repeats as idempotent.
    // Retry transport only, never another helper prompt, and never a refusal.
    void Promise.resolve().then(() => current() ? ask({ type: 'desktop_input', id: decision.id,
      owner: decision.owner, lifetime: decision.temporary ? 'temporary-planner' : undefined,
      response: captured }, current) : null).then(reply => {
      if (!current()) return;
      if (reply?.data?.ok === true) {
        if (decision.temporary) decision.accepted = true;
        else desktopDecision = null;
      } else if (!reply || reply.retryable === true || reply.data?.retryable === true ||
          ['app_not_found','not_paired','disconnected','worker_unreachable'].includes(reply.error) ||
          reply.status === 0 || (reply.status >= 500 && reply.data?.retryable !== false)) defer();
      else decision.publishStopped = true;
    }).catch(() => { if (current()) defer(); }).finally(() => { decision.publishing = false; });
  }
'''


def source_and_manifest():
    if sha(PARENT/MANIFEST) != PIN:
        raise ValueError('V6 parent manifest drift')
    meta = json.loads((PARENT/MANIFEST).read_text(encoding='utf-8'))
    parent = PARENT/'extension/content.js'
    if sha(parent) != meta['packaged_files_sha256']['extension/content.js']:
        raise ValueError('V6 parent content hash mismatch')
    # Source-only child, deliberately not a portable/installer manifest.
    content = patch_content(parent.read_text(encoding='utf-8')).encode('utf-8')
    return content, {'status':'source_only_not_packaged', 'parent_manifest_sha256':PIN,
        'parent_content_sha256':sha(parent), 'content_sha256':hashlib.sha256(content).hexdigest(),
        'overlay_sha256':sha(Path(__file__)), 'regression_sha256':sha(TEST)}


def verify_source(root: Path):
    content, metadata = source_and_manifest()
    if (root/'extension/content.js').read_bytes() != content or json.loads((root/SOURCE_MANIFEST).read_text(encoding='utf-8')) != metadata:
        raise ValueError('Exact V7 source or lineage mismatch')
    subprocess.run(['node','--check',str(root/'extension/content.js')],check=True)
    subprocess.run(['node',str(TEST),str(root),str(PARENT)],check=True)
    print('R5_V7_SOURCE_VERIFIED_NOT_PACKAGED', metadata['content_sha256'])


def stage(output: Path):
    output = output.resolve()
    if output.parent != BUILD.resolve() or output.exists(): raise ValueError('Require fresh source directory in build')
    content, metadata = source_and_manifest()
    with tempfile.TemporaryDirectory(prefix='pla-v7-src-',dir=BUILD) as tmp:
        child = Path(tmp)/'source'; (child/'extension').mkdir(parents=True)
        (child/'extension/content.js').write_bytes(content)
        (child/SOURCE_MANIFEST).write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf-8')
        verify_source(child)
        child.rename(output)
    print('Source output:',output)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--output',type=Path);g.add_argument('--verify-source',type=Path)
    a=p.parse_args()
    verify_source(a.verify_source) if a.verify_source else stage(a.output)
