"""Formal R5 human-pause delivery overlay on the immutable validated v1 pair.

Keep the reviewed v1 source transform and return-status assets intact. The changes
here are a narrow provenance, persistence and display hardening; no runtime edits.
"""
from pathlib import Path
import argparse
import json
import shutil
import subprocess
import tempfile
from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha

PARENT = BUILD / 'cos-mode-r5-human-pause-v1'
PIN = '3d24356a3b8f188c8573ecb1db5f82a0a443af8d8e7b017769cf2a487215ed2a'
SOURCES = ('stage_goal_human_pause_r5.py', 'stage_goal_human_pause_delivery_r5.py',
           'test_goal_human_pause_r5.py')


def patch_engine(s):
    # Completed history is bounded, but an active human hold is not historical.
    s = edit(s, '  for (const raw of snapshot4.outcomes.slice(-MAX_GOAL_OUTCOMES)) {',
        '''  const activeHolds = snapshot4.outcomes.filter(row => row?.humanPause);
  const historical = snapshot4.outcomes.filter(row => !row?.humanPause).slice(-MAX_GOAL_OUTCOMES);
  for (const raw of [...historical, ...activeHolds]) {''')
    s = edit(s, '  while (goalOutcomes.size > MAX_GOAL_OUTCOMES) goalOutcomes.delete(goalOutcomes.keys().next().value);',
        '''  const history = [...goalOutcomes].filter(([, row]) => !row.humanPause);
  for (const [id] of history.slice(0, Math.max(0, history.length - MAX_GOAL_OUTCOMES))) goalOutcomes.delete(id);''')
    # Require exact recorder binding. An unbound historical/automatic user row
    # cannot constitute consent, even if seen after the held source sequence.
    s = edit(s, '  return !questionId || questionId === question.messageId;',
                '  return !!questionId && questionId === question.messageId;')
    # Editing the goal text does not resume a human hold. A deliberate mode
    # switch may cancel it; a newly admitted manual turn may release it.
    s = edit(s, 'function forgetGoalOutcome(conversationId2) {\n  if (goalOutcomes.delete(conversationId2))',
                'function forgetGoalOutcome(conversationId2, cancelHold = false) {\n  if (!cancelHold && goalHumanPauseFor(conversationId2)) return;\n  if (goalOutcomes.delete(conversationId2))')
    s = edit(s, '          if (changed6) forgetGoalOutcome(targetConversationId);',
                '          if (changed6) forgetGoalOutcome(targetConversationId, true);')
    # A speculative draft is not a resume. Recheck exact turn provenance only
    # after bridge admission, then durably release. Fail closed on a write error.
    s = edit(s, 'async function run2(draft) {\n  if (await astraFinishOnly(draft.sessionId, draft.conversationId)) return settle2(draft, "no-reply");',
        '''async function run2(draft) {
  if (await astraFinishOnly(draft.sessionId, draft.conversationId)) return settle2(draft, "no-reply");
  const hold = goalOutcomes.get(draft.conversationId);
  if (hold?.humanPause) {
    const current = () => !draft.acknowledged && drafts.get(draft.conversationId) === draft &&
      goalArmedFor(draft.conversationId) && draft.mode === "goal" && draft.objective === goalObjectiveFor(draft.conversationId);
    const resume = await humanPauseAllows(draft.conversationId, draft.sessionId, draft.turnId);
    if (!current()) return;
    if (!resume || goalOutcomes.get(draft.conversationId) !== hold) return settle2(draft, "failed", "goal_waiting_human");
    goalOutcomes.delete(draft.conversationId);
    try {
      await writeDurableNow(GOAL_OUTCOMES_STATE, snapshotGoalOutcomes());
    } catch {
      if (current() && !goalOutcomes.has(draft.conversationId)) {
        goalOutcomes.set(draft.conversationId, hold);
        writeDurableSoon(GOAL_OUTCOMES_STATE, snapshotGoalOutcomes());
      }
      return settle2(draft, "failed", "goal_human_pause_not_durable");
    }
    if (!current()) return;
    notifyGoalChange({conversationId: draft.conversationId});
  }''')
    s = edit(s, 'goal_human_pause_not_durable|invalid_goal_pause_reason)(?:$|:)/;',
                'goal_human_pause_not_durable|goal_waiting_human|invalid_goal_pause_reason)(?:$|:)/;')
    return s


def patch_content(s):
    old = "detail:String(goal.humanPause.reason || ''),body:'手动发送下一条消息后恢复 Goal'"
    new = ("detail:String(goal.humanPause.reason || '')+' · 在原会话手动发送下一条消息后重新判断'"
           "+(goal.roundBudget?.blocked?' · 另有续发预算或回执保护限制':'')"
           ",body:''")
    return edit(s, old, new)


def converge(parent, output):
    from stage_mode_delivery_r5 import inventory, delta
    from verify_mode_ui_delivery import verify
    parent, output = parent.resolve(), output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or output == parent:
        raise ValueError('Use a new independent candidate directory')
    if sha(parent / MANIFEST) != PIN:
        raise ValueError('Unexpected human-pause v1 parent')
    meta = json.loads((parent / MANIFEST).read_text(encoding='utf-8'))
    here = Path(__file__).resolve().parent
    if sha(here / SOURCES[0]) != meta['r5_human_pause_overlay_sha256']:
        raise ValueError('Reviewed v1 source changed')
    changes = {'app/engine.cjs': patch_engine, 'extension/content.js': patch_content}
    with tempfile.TemporaryDirectory(prefix='pla-r5-human-pause-delivery-', dir=BUILD) as tmp:
        resource = Path(tmp) / 'resource'
        shutil.copytree(parent, resource)
        for name, transform in changes.items():
            file = resource / name
            if sha(file) != meta['packaged_files_sha256'][name]:
                raise ValueError('Unexpected source asset '+name)
            file.write_text(transform(file.read_text(encoding='utf-8')), encoding='utf-8', newline='\n')
            subprocess.run(['node', '--check', str(file)], check=True)
        hashes = inventory(resource)
        del hashes[MANIFEST]
        if delta(hashes, meta['packaged_files_sha256']) != set(changes):
            raise ValueError('Unexpected human-pause delivery delta')
        meta.update(status='portable_r5_human_pause_delivery_not_installed',
            r5_human_pause=2, r5_human_pause_delivery_parent_manifest_sha256=PIN,
            r5_human_pause_delivery_sources_sha256={name:sha(here/name) for name in SOURCES},
            app_sha256={name:sha(resource/'app'/name) for name in meta['app_sha256']},
            extension_sha256=inventory(resource/'extension'), packaged_files_sha256=hashes)
        (resource/MANIFEST).write_text(json.dumps(meta, indent=2)+'\n',encoding='utf-8',newline='\n')
        verify(resource, resource, check_shared_source=True)
        if sha(parent/MANIFEST) != PIN:
            raise ValueError('Parent manifest drift')
        resource.rename(output)
    print(json.dumps({'candidate':str(output),'manifest_sha256':sha(output/MANIFEST),
                      'changed':sorted(changes)}))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent',type=Path,default=PARENT)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    converge(a.parent,a.output)

