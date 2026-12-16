"""Isolated R5 extension development stage; never modifies an installed resource.

Apply exact anchored changes to the verified R4 extension only. Output is
intentionally NOT a portable installer or a replacement for a running engine.
"""
from __future__ import annotations
import argparse
import json
import shutil
from pathlib import Path
import tempfile
from restyle_mode_engine import HERE, read, write, replace, sha, verify


def integrate(extension):
    p = extension / 'content.js'
    text = read(p)
    old = read(HERE / 'pla_tool_status.js').strip()
    activity = old
    # A temporary empty scan or missing Fiber is not a negative observation.
    # A route mismatch, duplicate identity or explicit conflict is.
    activity = replace(activity, 'return valid.filter(call => !duplicates.has(call.messageId));',
        'const result=valid.filter(call => !duplicates.has(call.messageId));\n    result.conflict=duplicates.size>0;\n    return result;')
    activity = replace(activity, 'if(!plaToolRoute(here)){clearPlaToolActivity();return;}',
        'if(!plaToolPage(here)){clearPlaToolActivity();return;}\n      if(plaToolSnapshot.here!==here)clearPlaToolActivity();\n      if(!fiberPresent)return;')
    activity = replace(activity,
        'if(!evidence||evidence.conversationConflict||evidence.conversationId!==here||!evidence.displayCalls?.length)continue;',
        'if(!evidence)continue;\n        if(evidence.conversationConflict||(evidence.conversationId&&evidence.conversationId!==here)||evidence.displayCalls?.conflict){clearPlaToolActivity();return;}\n        if(evidence.conversationId!==here||!evidence.displayCalls?.length)continue;')
    activity = replace(activity,
        'plaToolSnapshot={here,calls:calls.filter(c=>owners.get(c.messageId)===1).slice(-FIBER_MAX_CALLS)};',
        '''if([...owners.values()].some(n=>n!==1)){clearPlaToolActivity();return;}
      if(!calls.length)return;
      const prior=plaToolSnapshot.here===here?plaToolSnapshot.calls:[];
      const merged=new Map(prior.map(c=>[c.messageId,c]));
      for(const call of calls){
        const old=merged.get(call.messageId);
        if(old&&(old.tool!==call.tool||old.source!==call.source)){clearPlaToolActivity();return;}
        merged.set(call.messageId,old?{...call,answered:old.answered||call.answered,createTime:call.createTime??old.createTime}:call);
      }
      const history=[...merged.values()];
      const previous=prior.at(-1),latest=calls.at(-1);
      // A partial scan may contain only an older visible turn. Do not let it
      // displace the last verified call unless chronology or current order proves it.
      const currentIds=new Set(calls.map(c=>c.messageId));
      const latestIsNewer=!previous||currentIds.has(previous.messageId)||
        (latest.createTime!==null&&previous.createTime!==null&&latest.createTime>=previous.createTime);
      const chosen=latestIsNewer?latest.messageId:previous.messageId;
      const selected=merged.get(chosen);
      plaToolSnapshot={here,calls:[...history.filter(c=>c.messageId!==chosen),selected].slice(-FIBER_MAX_CALLS)};''')
    activity = replace(activity, '}catch{clearPlaToolActivity();}', '}catch{/* No negative evidence: keep the latest verified same-route snapshot. */}')
    activity = replace(activity, 'if(!plaToolRoute(here)||plaToolSnapshot.here!==here)return null;',
                        'if(!plaToolPage(here)||plaToolSnapshot.here!==here)return null;')
    text = replace(text, old, activity)
    text = replace(text, '  let stagePanel = null;', read(HERE/'pla_mode_stage_status_r5.js').rstrip()+'\n\n  let stagePanel = null;')
    text = replace(text, '    const spot = CLF_DOM.composerStack();\n    if (!spot || !spot.host) return;\n    if (!stagePanel) stagePanel = buildStage();',
        '    if (!opening && plaModeStageClaimed(view)) { removeStagePanel(); return; }\n    const spot = CLF_DOM.composerStack();\n    if (!spot || !spot.host) return;\n    if (!stagePanel) stagePanel = buildStage();')
    # Only the two Goal/Loop automatic sends change. Recovery, worker, ordinary
    # prompts and decision helpers retain their original app-mention policy.
    text = replace(text, 'const sent = await sendSubmittedText(sendingTarget);',
        'const sent = await sendSubmittedText(sendingTarget, true, null, null, matchesSubmittedUser, null, null, null);')
    text = replace(text, '        sendAttempted = true;\n        return true;\n      });\n      if (!onDocument() || !sendAttempted) return;',
        '        sendAttempted = true;\n        return true;\n      }, null, matchesSubmittedUser, null, null, null);\n      if (!onDocument() || !sendAttempted) return;')
    write(p, text)
    p = extension/'pla-view.js'
    text = replace(read(p), read(HERE/'pla_tool_status_view.js').strip(), read(HERE/'pla_tool_status_r5_view.js').strip())
    text = replace(text, '  const button = document.createElement("button");', '  style.textContent += '+json.dumps(read(HERE/'pla_mode_status_r5.css'), ensure_ascii=False)+';\n  const button = document.createElement("button");')
    write(p, text)


def package(source, output):
    source,output=source.resolve(),output.resolve()
    if output.exists() or source==output or source in output.parents or output in source.parents:
        raise ValueError('Use independent new output')
    verify(source)
    metadata=json.loads(read(source/'PLA_COS_BACKEND_STAGE.json'))
    if metadata.get('ui_revision')!='pla-ui-4':
        raise ValueError('Expected verified PLA UI R4')
    old=metadata['extension_sha256']
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-r5-stage-') as temp:
        stage=Path(temp)/'dev';stage.mkdir()
        shutil.copytree(source/'extension',stage/'extension')
        integrate(stage/'extension')
        extension=stage/'extension'
        actual={p.relative_to(extension).as_posix():sha(p) for p in extension.rglob('*') if p.is_file()}
        changed={n for n in old.keys()|actual.keys() if old.get(n)!=actual.get(n)}
        if changed!={'content.js','pla-view.js'}:
            raise ValueError('Unexpected extension changes: '+str(changed))
        result=dict(revision='pla-ui-5-dev',parent_manifest_sha256=sha(source/'PLA_COS_BACKEND_STAGE.json'),
                    extension_sha256=actual,changed=sorted(changed),backend_unchanged=True,dev_only=True,
                    automatic_goal_loop_mention='none')
        write(stage/'PLA_R5_DEV_STAGE.json',json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        stage.rename(output)
    return dict(output=str(output),changed=sorted(changed),backend_unchanged=True,dev_only=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();print(json.dumps(package(a.source,a.output)))
