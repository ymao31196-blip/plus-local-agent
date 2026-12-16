"""Derive a local-only R5 retry-guard candidate from the exact V5 pair.

No new page-model access, relaxed terminal proof, sender or production action.
The retry reservation is persisted for the exact source turn before dispatch.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha
from stage_mode_delivery_r5 import inventory, delta
from verify_mode_ui_delivery import verify
from stage_page_isolation_r5 import verify_isolation

HERE = Path(__file__).resolve().parent
PARENT = BUILD / 'cos-mode-r5-page-isolation-v5'
PIN = '77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42'
SOURCES = ('stage_goal_retry_guard_r5.py', 'test_goal_retry_guard_r5.cjs')

ADMISSION = '''// The automatic browser helper is a potentially expensive, ambiguous send.
// Reserve at most three draft attempts for the same durable source turn, even
// across document/engine restart. An uncertain reservation spends a slot but
// never grants send authority. The existing terminal/ownership gates still win.
const PLA_GOAL_HELPER_ATTEMPT_LIMIT = 3;
function plaGoalHelperAttempts(row) {
  return Number.isSafeInteger(row?.plaHelperAttempts) && row.plaHelperAttempts >= 0
    ? Math.min(PLA_GOAL_HELPER_ATTEMPT_LIMIT, row.plaHelperAttempts) : 0;
}
async function beginPlaGoalDraft(conversationId2, token, expected) {
  const draft = drafts.get(conversationId2);
  if (!draft || draft.token !== token) return "goal_reply_not_pending";
  if (draft.work || draft.stage !== "sending") return null;
  if (draft.acknowledged) return "goal_reply_not_pending";
  if (draft.mode !== "goal" || draft.backend !== "chatgpt") {
    beginGoalDraft(conversationId2, token);
    return null;
  }
  if (draft.plaHelperAdmission) return await draft.plaHelperAdmission;
  const work = (async () => {
    const same = () => {
      const pending = goalPendingReplyFor(conversationId2);
      return drafts.get(conversationId2) === draft && !draft.acknowledged &&
        goalActiveFor(conversationId2) && goalDrivingMode(conversationId2) === "goal" &&
        goalBackendFor("goal") === "chatgpt" && pending?.turnId === draft.turnId &&
        pending?.replyId === expected?.replyId && pending?.acceptedAt === expected?.acceptedAt;
    };
    const row = goalReplies.get(conversationId2);
    if (!row || row.sessionId !== draft.sessionId || !same()) return "goal_reply_not_pending";
    const count = plaGoalHelperAttempts(row);
    if (count >= PLA_GOAL_HELPER_ATTEMPT_LIMIT) {
      noticeRefusal(`pla-goal-helper-budget:${conversationId2}:${draft.turnId}`, `goal: helper retry limit reached for ${conversationId2} turn ${draft.turnId}; pending turn retained`);
      return "goal_helper_retry_limit";
    }
    row.plaHelperAttempts = count + 1;
    try {
      await writeDurableNow(GOAL_REPLIES_STATE, snapshotGoalReplies());
    } catch {
      // Do not roll back or dispatch an ambiguous reservation. Preserve the
      // conservative in-memory count; the next actual human turn gets a new row.
      persistGoalRepliesSoon();
      logWarn(`goal: helper reservation not durable for ${conversationId2} turn ${draft.turnId}`);
      return "goal_reply_not_durable";
    }
    if (!same()) return "goal_reply_not_pending";
    if (await goalInputPriority(conversationId2, draft.sessionId, draft.turnId)) return "user_input_pending";
    if (!same()) return "goal_reply_not_pending";
    if (await chatStillWorking(conversationId2, draft.turnId, draft.sessionId)) return "chat_still_working";
    if (!same()) return "goal_reply_not_pending";
    logInfo(`goal: helper admitted ${count + 1}/${PLA_GOAL_HELPER_ATTEMPT_LIMIT} for ${conversationId2} turn ${draft.turnId}`);
    return beginGoalDraft(conversationId2, token) ? null : "goal_reply_not_pending";
  })();
  draft.plaHelperAdmission = work;
  return await work;
}

'''


def patch_engine(s: str) -> str:
    # Keep the existing state format backward compatible: optional bounded field.
    s = edit(s, 'function retryableGoalFailure(error) {', ADMISSION + 'function retryableGoalFailure(error) {')
    s = edit(s, '      ...raw.explicitActivation === true ? { explicitActivation: true } : {},',
        '      ...raw.explicitActivation === true ? { explicitActivation: true } : {},\n      ...(plaGoalHelperAttempts(raw) > 0 ? { plaHelperAttempts: plaGoalHelperAttempts(raw) } : {}),')
    s = edit(s, '    ...provisionalUpgrade && current2?.pickupStoppedAt ? { pickupStoppedAt: current2.pickupStoppedAt } : {},',
        '    ...provisionalUpgrade && current2?.pickupStoppedAt ? { pickupStoppedAt: current2.pickupStoppedAt } : {},\n    ...(provisionalUpgrade && plaGoalHelperAttempts(current2) > 0 ? { plaHelperAttempts: plaGoalHelperAttempts(current2) } : {}),')
    s = edit(s, '    ...reply2.pickupStoppedAt ? { pickupStoppedAt: reply2.pickupStoppedAt } : {}\n  } : null;',
        '    ...reply2.pickupStoppedAt ? { pickupStoppedAt: reply2.pickupStoppedAt } : {},\n    ...(plaGoalHelperAttempts(reply2) > 0 ? { plaHelperAttempts: plaGoalHelperAttempts(reply2) } : {})\n  } : null;')
    s = edit(s, '  return draft?.stage === "failed" && draft.turnId === goalReplies.get(conversationId2)?.turnId && !retryableGoalFailure(draft.error ?? "");',
        '''  const row = goalReplies.get(conversationId2);
  return (draft?.stage === "failed" && draft.turnId === row?.turnId && !retryableGoalFailure(draft.error ?? "")) ||
    Boolean(row?.state === "pending" && goalDrivingMode(conversationId2) === "goal" &&
      goalBackendFor("goal") === "chatgpt" && plaGoalHelperAttempts(row) >= PLA_GOAL_HELPER_ATTEMPT_LIMIT &&
      (!draft || draft.turnId !== row.turnId || draft.acknowledged || draft.stage === "failed"));''')
    s = edit(s, '    beginGoalDraft(id2, draft.token);\n    return goalJson(res, 200, { goal: draft, sessionId }, origin);',
        '''    const admission = await beginPlaGoalDraft(id2, draft.token, pendingAfterAuthority);
    if (admission) {
      discardPreparedGoalDraft(id2, draft.token);
      const retryable = admission === "user_input_pending" || admission === "chat_still_working";
      return goalJson(res, admission === "goal_reply_not_durable" ? 503 : 409,
        { error: admission, message: goalErrorMessage(admission), retryable }, origin);
    }
    return goalJson(res, 200, { goal: draft, sessionId }, origin);''')
    s = edit(s, '    if (!turnId) return goalJson(res, 400, { error: "bad_turn_id" }, origin);\n    const astraSession',
        '    if (!turnId) return goalJson(res, 400, { error: "bad_turn_id" }, origin);\n    noticeRefusal(`pla-goal-draft-request:${id2}:${turnId}`, `goal: draft request for ${id2} turn ${turnId}; terminalRequired=${terminalRequired}`);\n    const astraSession')
    s = edit(s, '    if (terminalRequired && goalPendingReplyFor(id2)?.turnId !== turnId && goalViewFor(id2, clientId)?.turnId !== turnId) {\n      return goalJson',
        '    if (terminalRequired && goalPendingReplyFor(id2)?.turnId !== turnId && goalViewFor(id2, clientId)?.turnId !== turnId) {\n      noticeRefusal(`pla-goal-terminal-hold:${id2}:${turnId}`, `goal: no matching durable terminal for ${id2} turn ${turnId}; no helper dispatched`);\n      return goalJson')
    s = edit(s, 'function settle2(draft, stage, error = null) {\n  if (drafts.get(draft.conversationId) !== draft) return;\n  draft.stage = stage;',
        '''function settle2(draft, stage, error = null) {
  if (drafts.get(draft.conversationId) !== draft) return;
  const row = goalReplies.get(draft.conversationId);
  if (stage === "failed" && draft.mode === "goal" && draft.backend === "chatgpt" &&
      row?.state === "pending" && row.turnId === draft.turnId && row.sessionId === draft.sessionId &&
      plaGoalHelperAttempts(row) >= PLA_GOAL_HELPER_ATTEMPT_LIMIT && retryableGoalFailure(error ?? "")) {
    logWarn(`goal: helper retry limit reached for ${draft.conversationId} turn ${draft.turnId}; pending turn retained`);
    error = "goal_helper_retry_limit";
  }
  draft.stage = stage;''')
    s = edit(s, '      goal_browser_busy: "A helper request is already pending. Let it finish or cancel that request before starting another.",',
        '      goal_browser_busy: "A helper request is already pending. Let it finish or cancel that request before starting another.",\n      goal_helper_retry_limit: "The same Goal turn has used three browser helper attempts. No more automatic retries will be sent. Check the helper and continue with a new deliberate human turn if needed.",')
    s = edit(s, '|goal_waiting_human|invalid_goal_pause_reason)(?:$|:)/;',
        '|goal_waiting_human|invalid_goal_pause_reason|goal_helper_retry_limit)(?:$|:)/;')
    return s


def verify_candidate(resource: Path) -> None:
    verify_isolation(PARENT)
    verify(resource, resource, check_shared_source=True)
    parent = json.loads((PARENT/MANIFEST).read_text(encoding='utf-8'))
    child = json.loads((resource/MANIFEST).read_text(encoding='utf-8'))
    if (sha(PARENT/MANIFEST) != PIN or child.get('r5_goal_retry_guard') != 1 or
            child.get('r5_goal_retry_guard_parent_manifest_sha256') != PIN or
            delta(child['packaged_files_sha256'], parent['packaged_files_sha256']) != {'app/engine.cjs'} or
            child.get('r5_goal_retry_guard_sources_sha256') != {name: sha(HERE/name) for name in SOURCES}):
        raise ValueError('Goal retry guard lineage or source mismatch')
    print('R5_GOAL_RETRY_GUARD_SOURCE_AND_RESOURCE_PASS')


def converge(output: Path) -> None:
    output = output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or sha(PARENT/MANIFEST) != PIN:
        raise ValueError('Require the exact V5 parent and a fresh build directory')
    verify_isolation(PARENT)
    meta = json.loads((PARENT/MANIFEST).read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='pla-r5-goal-guard-', dir=BUILD) as temp:
        child = Path(temp)/'resource'
        shutil.copytree(PARENT, child)
        engine = child/'app/engine.cjs'
        if sha(engine) != meta['packaged_files_sha256']['app/engine.cjs']:
            raise ValueError('Parent bundle mismatch')
        engine.write_text(patch_engine(engine.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
        subprocess.run(['node', '--check', str(engine)], check=True)
        hashes = inventory(child)
        del hashes[MANIFEST]
        if delta(hashes, meta['packaged_files_sha256']) != {'app/engine.cjs'}:
            raise ValueError('Unexpected resource delta')
        meta['app_sha256']['engine.cjs'] = sha(engine)
        meta.update(status='portable_r5_goal_retry_guard_not_installed', r5_goal_retry_guard=1,
            r5_goal_retry_guard_parent_manifest_sha256=PIN,
            r5_goal_retry_guard_sources_sha256={n:sha(HERE/n) for n in SOURCES},
            packaged_files_sha256=hashes)
        (child/MANIFEST).write_text(json.dumps(meta, indent=2)+'\n', encoding='utf-8', newline='\n')
        verify_candidate(child)
        subprocess.run(['node', str(HERE/'test_goal_retry_guard_r5.cjs'), str(child)], check=True)
        if sha(PARENT/MANIFEST) != PIN:
            raise ValueError('Parent drift during staging')
        child.rename(output)
    print(json.dumps({'candidate': str(output), 'manifest_sha256': sha(output/MANIFEST),
        'status': 'PORTABLE_RESOURCE_VERIFIED_NOT_INSTALLED'}, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--output', type=Path)
    group.add_argument('--verify-resource', type=Path)
    args = p.parse_args()
    if args.verify_resource:
        verify_candidate(args.verify_resource)
    else:
        converge(args.output)
