"""Pin-checked R5 human-pause overlay, applied only to an independent delivery copy.

The previous delivery contains the pinned bundled engine, not its integrated TS tree.
Keep the exact bundle anchors and the transform as reviewed source; never edit an
installed file or an existing candidate. The return-status overlay is preserved.
"""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / 'build'
PARENT = BUILD / 'cos-mode-r5-return-status-v1'
PIN = '0f99abc64f8244196016261f961b7f5b63d62a1057ea41bd90f58e7002ad514f'
MANIFEST = 'PLA_COS_BACKEND_STAGE.json'
POLICY = ('Human intervention rule (higher priority than repeated continuation): '
          'If the task is incomplete, no useful authorized work remains, and progress explicitly requires '
          'the human to provide information, approval, sign in, or perform a manual action, return '
          'action "pause" with a short concrete reason in reply. Do not send reminders or waiting instructions. '
          'Pause is not completion. Continue useful independent work or track already-running tasks when possible. '
          'Only stop when the requested result is complete. A real user message can resume a paused Goal.')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def edit(text, old, new):
    n = text.count(old)
    if n != 1:
        raise ValueError(f'Expected one exact anchor, got {n}: {old[:160]!r}')
    return text.replace(old, new, 1)


def patch_engine(s):
    # Enable pause solely for a completed source turn (including independent Finish review).
    # Plan, opening-message generation, Loop and legacy parsers keep their original contract.
    s = edit(s, '  return request2.shorter ? `${protocol} ${REPLY_SHORTER_RULE}` : protocol;',
        '  const pause = request2.allowHumanPause === true && request2.mode === "goal" ? " " + '+json.dumps(POLICY)+' : "";\n  return (request2.shorter ? `${protocol} ${REPLY_SHORTER_RULE}` : protocol) + pause;')
    s = edit(s, '''    const introduction = 'Return one JSON object in a ```json code block: {"action":"stop" or "continue","reply":"the message"}. ' + referenceContract + " Do not call any tools, apps or connectors; decide from the transcript alone.";''',
        '''    const actions = request2.allowHumanPause === true && request2.mode === "goal" ? '"stop", "continue" or "pause"' : '"stop" or "continue"';
    const introduction = 'Return one JSON object in a ```json code block: {"action":'+actions+',"reply":"the message or pause reason"}. ' + referenceContract + " Do not call any tools, apps or connectors; decide from the transcript alone.";''')
    s = edit(s, '    }), false);\n    request2.signal.throwIfAborted();\n    return decision;',
        '    }), false, request2.allowHumanPause === true && request2.mode === "goal");\n    request2.signal.throwIfAborted();\n    return decision;')
    s = edit(s, '  const schema = request2.mode === "loop" ? LOOP_RESPONSE_FORMAT : GOAL_RESPONSE_FORMAT;',
        '''  const schema = request2.mode === "loop" ? LOOP_RESPONSE_FORMAT : request2.allowHumanPause === true ? structuredClone(GOAL_RESPONSE_FORMAT) : GOAL_RESPONSE_FORMAT;
  if (request2.mode === "goal" && request2.allowHumanPause === true) {
    schema.json_schema.schema.properties.action.enum = ["stop", "continue", "pause"];
    schema.json_schema.schema.properties.action.description = "stop only for completed goals; continue useful work; pause only for required human intervention";
    schema.json_schema.schema.properties.reply.description = "empty for stop; next user message for continue; short human intervention reason for pause";
  }''')
    s = edit(s, '{ role: "system", content: jsonInWords(request2.mode) }',
        '{ role: "system", content: request2.allowHumanPause === true && request2.mode === "goal" ? \'Return exactly one JSON object: {"action":"continue" or "pause" or "stop","reply":"next message or pause reason"}.\' : jsonInWords(request2.mode) }')
    s = edit(s, 'return normalizeGoalDecision(completion.text, completion.legacy);',
        'return normalizeGoalDecision(completion.text, completion.legacy, request2.allowHumanPause === true && request2.mode === "goal");')
    s = edit(s, 'function normalizeGoalDecision(raw, legacy) {', 'function normalizeGoalDecision(raw, legacy, allowHumanPause = false) {')
    s = edit(s, 'if (object3.action !== "stop" && object3.action !== "continue" || typeof object3.reply !== "string") {',
        'if (object3.action !== "stop" && object3.action !== "continue" && !(allowHumanPause && object3.action === "pause") || typeof object3.reply !== "string") {')
    s = edit(s, '  if (object3.action === "stop") return { action: "stop" };',
        '''  if (object3.action === "pause") {
    const reason = object3.reply.trim();
    if (!reason || reason.length > 500 || /[\\u0000-\\u001f\\u007f]/.test(reason) || reason.includes("<|") || reason.includes("|>") || UNSAFE_REASONING_TAG.test(reason)) return { action: "invalid", error: "invalid_goal_pause_reason" };
    return { action: "pause", reply: reason };
  }
  if (object3.action === "stop") return { action: "stop" };''')
    s = edit(s, '      mode: draft.mode,\n      helper: draft.helper,', '      mode: draft.mode,\n      allowHumanPause: draft.mode === "goal",\n      helper: draft.helper,')
    s = edit(s, '        mode: "goal",\n        helper: draft.helper,', '        mode: "goal",\n        allowHumanPause: true,\n        helper: draft.helper,')
    s = edit(s, '    if (decision.action === "stop" && draft.mode === "goal") {',
        '    if (decision.action === "pause" && draft.mode === "goal") return await pauseGoalForHuman(draft, decision.reply);\n    if (decision.action === "stop" && draft.mode === "goal") {')
    s = edit(s, '      if (review.action === "stop") {',
        '      if (review.action === "pause") return await pauseGoalForHuman(draft, review.reply);\n      if (review.action === "stop") {')
    s = edit(s, 'Independently verify the requirements and evidence; return the existing Goal decision protocol. Do not stop on an unresolved requirement.',
        'Independently verify the requirements and evidence; return the Goal decision protocol. Pause for required human intervention; do not stop on an unresolved requirement.')
    # Persist only bounded reason and exact source evidence, using existing durable outcome storage.
    s = edit(s, '    goalOutcomes.set(raw.conversationId, { turnId: raw.turnId, model: raw.model, backend: raw.backend, at: Number.isSafeInteger(raw.at) ? raw.at : Date.now() });',
        '''    const pause = raw.humanPause;
    if (pause !== void 0 && (!pause || typeof pause.reason !== "string" || !pause.reason.trim() || pause.reason.length > 500 || !Number.isSafeInteger(pause.sourceSeq) || pause.sourceSeq < 0 || typeof pause.questionId !== "string" || pause.questionId.length > 200)) continue;
    goalOutcomes.set(raw.conversationId, { turnId: raw.turnId, model: raw.model, backend: raw.backend, at: Number.isSafeInteger(raw.at) ? raw.at : Date.now(), ...(pause ? {humanPause: {reason: pause.reason, sourceSeq: pause.sourceSeq, questionId: pause.questionId}} : {}) });''')
    s = edit(s, 'function noteGoalMet(draft) {', '''function goalHumanPauseFor(conversationId2) {
  const row = goalOutcomes.get(conversationId2);
  return row?.humanPause ? {...row.humanPause, turnId: row.turnId} : null;
}
async function humanPauseAllows(conversationId2, sessionId, turnId) {
  const held = goalHumanPauseFor(conversationId2);
  if (!held) return true;
  if (!turnId || turnId === held.turnId || turnId.startsWith("g-silence-")) return false;
  // Read the exact completed new turn and its latest authored question from the existing recorder.
  // A refresh, repeated final, automated draft, recovery message or queue input is not consent.
  const final = await readCompletedFinal(sessionId, conversationId2, turnId);
  const question = await readLatestUserMessage(sessionId, turnId);
  const summary = await getSession(sessionId);
  if (goalHumanPauseFor(conversationId2)?.turnId !== held.turnId || summary?.conversationId !== conversationId2 ||
      !final || !question || !question.messageId || question.messageId === held.questionId || question.automatic === true || question.inputId ||
      positionOf(question) <= held.sourceSeq || positionOf(question) >= final.contentSeq) return false;
  const questionId = final.turnId && summary.timelineTurns?.[responseTurnId(summary.timelineTurns, final.turnId)]?.questionId;
  return !questionId || questionId === question.messageId;
}
async function pauseGoalForHuman(draft, reason) {
  const current = () => !draft.acknowledged && drafts.get(draft.conversationId) === draft && goalArmedFor(draft.conversationId) && goalDrivingMode(draft.conversationId) === "goal" && draft.objective === goalObjectiveFor(draft.conversationId);
  const final = await readCompletedFinal(draft.sessionId, draft.conversationId, draft.turnId);
  const question = await readLatestUserMessage(draft.sessionId, draft.turnId);
  if (!current()) return;
  if (!final || !question?.messageId) return settle2(draft, "failed", "goal_human_pause_source_unconfirmed");
  const row = {turnId: draft.turnId, model: draft.model, backend: draft.backend, at: Date.now(), humanPause: {reason, sourceSeq: final.contentSeq, questionId: question.messageId}};
  // Publish the held state before awaiting disk: no other pickup should send meanwhile.
  goalOutcomes.set(draft.conversationId, row);
  draft.reply = ""; draft.text = ""; draft.finishReview = void 0;
  handleGoalReply(draft.conversationId, draft.turnId);
  try {
    await writeDurableNow(GOAL_OUTCOMES_STATE, snapshotGoalOutcomes());
    await writeDurableNow(GOAL_REPLIES_STATE, snapshotGoalReplies());
  } catch {
    return settle2(draft, "failed", "goal_human_pause_not_durable");
  }
  if (!current()) return;
  draft.acknowledged = true;
  settle2(draft, "paused");
}
function noteGoalMet(draft) {''')
    # A paused outcome is never surfaced as a completion; the activity projection is independent of draft ACK.
    s = edit(s, '  const kept = goalOutcomes.get(conversationId2);\n  return kept ? {',
        '  const kept = goalOutcomes.get(conversationId2);\n  return kept && !kept.humanPause ? {')
    s = edit(s, '  if (draft) return draft.acknowledged && draft.stage === "no-reply" ? view2(draft) : null;',
        '  if (draft) return draft.acknowledged && draft.stage === "no-reply" ? view2(draft) : null;')
    s = edit(s, '        roundBudget: plaRoundContext(id2).status,',
        '        roundBudget: plaRoundContext(id2).status,\n        humanPause: !superseded && !finishOnly && goalActiveFor(id2) && goalModeFor(id2) === "goal" ? goalHumanPauseFor(id2) : null,')
    # No automated recovery or reactivation of an already settled held turn.
    s = edit(s, '  return (goalActiveFor(id2) || getConfig().ui.autoContinue !== false) && !goalFencedChat(id2)',
        '  return !goalHumanPauseFor(id2) && (goalActiveFor(id2) || getConfig().ui.autoContinue !== false) && !goalFencedChat(id2)')
    s = edit(s, 'async function silenceContinuationAllowed(conversationId2, sessionId) {',
        'async function silenceContinuationAllowed(conversationId2, sessionId) {\n  if (goalHumanPauseFor(conversationId2)) return false;')
    s = edit(s, 'async function acceptGoalReplyNow(input) {',
        'async function acceptGoalReplyNow(input) {\n  if (!input.handledOnly && goalHumanPauseFor(input.conversationId) && !await humanPauseAllows(input.conversationId, input.sessionId, input.turnId)) return;')
    s = edit(s, '    if (await goalInputPriority(id2, sessionId, turnId))\n      return goalJson(res, 409, { error: "user_input_pending", retryable: true }, origin);',
        '    if (goalHumanPauseFor(id2) && !await humanPauseAllows(id2, sessionId, turnId)) return goalJson(res,409,{error:"goal_waiting_human",retryable:false},origin);\n    if (await goalInputPriority(id2, sessionId, turnId))\n      return goalJson(res, 409, { error: "user_input_pending", retryable: true }, origin);')
    s = edit(s, '  const reply2 = goalReplies.get(conversationId2);\n  if (reply2 && Date.now() - reply2.acceptedAt >= GOAL_REPLY_TTL_MS) return null;',
        '  const reply2 = goalReplies.get(conversationId2);\n  if (reply2 && goalHumanPauseFor(conversationId2)?.turnId === reply2.turnId) return null;\n  if (reply2 && Date.now() - reply2.acceptedAt >= GOAL_REPLY_TTL_MS) return null;')
    s = edit(s, 'goal_browser_send_failed|goal_helper_stop_unverified)(?:$|:)/;',
        'goal_browser_send_failed|goal_helper_stop_unverified|goal_human_pause_source_unconfirmed|goal_human_pause_not_durable|invalid_goal_pause_reason)(?:$|:)/;')
    return s


def patch_content(s):
    s = edit(s, '  function goalStageView(goal) {\n    if (!goal) return null;',
        '''  function goalStageView(goal) {
    if (!goal) return null;
    if (goal.humanPause && (goal.enabled === true || (!goal.own && goal.objective))) {
      return {kind:'goal-human-pause',stage:'\u7b49\u5f85\u4eba\u5de5\u4ecb\u5165',detail:String(goal.humanPause.reason || ''),body:'\u624b\u52a8\u53d1\u9001\u4e0b\u4e00\u6761\u6d88\u606f\u540e\u6062\u590d Goal',steps:[],at:null,done:false};
    }''')
    # Do not treat a deliberate pause response as a network failure/retry.
    s = edit(s, "      if (failure.error === 'user_input_pending') {", "      if (failure.error === 'goal_waiting_human') { setGoalPhase(''); return; }\n      if (failure.error === 'user_input_pending') {")
    return s


def converge(parent, output):
    from stage_mode_delivery_r5 import inventory, delta
    from verify_mode_ui_delivery import verify
    parent, output = parent.resolve(), output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or output == parent:
        raise ValueError('Use a new independent candidate directory')
    if sha(parent / MANIFEST) != PIN:
        raise ValueError('Unexpected return-status parent')
    verify(parent, parent)
    meta = json.loads((parent / MANIFEST).read_text(encoding='utf-8'))
    if meta.get('r5_pair_protocol') != 16 or meta.get('r5_tool_receipt_display') != 1 or meta.get('r5_finish_receipt_gate') != 1:
        raise ValueError('Invalid parent features')
    changes = {'app/engine.cjs': patch_engine, 'extension/content.js': patch_content}
    transformed = {name: fn((parent / name).read_text(encoding='utf-8')) for name, fn in changes.items()}
    with tempfile.TemporaryDirectory(prefix='pla-r5-human-pause-', dir=BUILD) as tmp:
        resource = Path(tmp) / 'resource'
        shutil.copytree(parent, resource)
        for name, text in transformed.items():
            p = resource / name
            p.write_text(text, encoding='utf-8', newline='\n')
            subprocess.run(['node', '--check', str(p)], check=True)
        hashes = inventory(resource); del hashes[MANIFEST]
        if delta(hashes, meta['packaged_files_sha256']) != set(changes):
            raise ValueError('Unexpected human-pause resource delta')
        meta.update(status='portable_r5_human_pause_candidate_not_installed',
            r5_human_pause=1, r5_human_pause_parent_manifest_sha256=PIN,
            r5_human_pause_overlay_sha256=sha(Path(__file__)),
            r5_human_pause_engine_parent_sha256=sha(parent/'app/engine.cjs'),
            r5_changed_files=sorted(set(meta['r5_changed_files'])|set(changes)),
            app_sha256={name:sha(resource/'app'/name) for name in meta['app_sha256']},
            extension_sha256=inventory(resource/'extension'), packaged_files_sha256=hashes)
        (resource/MANIFEST).write_text(json.dumps(meta, indent=2)+'\n',encoding='utf-8',newline='\n')
        verify(resource, resource)
        if sha(parent / MANIFEST) != PIN:
            raise ValueError('Parent manifest drift')
        resource.rename(output)
    print(json.dumps({'candidate':str(output),'manifest_sha256':sha(output/MANIFEST),'changed':sorted(changes)}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent', type=Path, default=PARENT)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    converge(a.parent, a.output)
