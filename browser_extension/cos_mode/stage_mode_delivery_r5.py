"""Converge R5 into a paired portable *development resource*, not an installer.

Never changes the shared extension, Runtime, Manager, generated Desktop target,
or any installed data. All inputs must be the original verified stage lineage.
"""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from restyle_mode_engine import HERE, ROOT, read, write, replace, sha, verify

MANIFEST = 'PLA_COS_BACKEND_STAGE.json'
DEV = 'PLA_R5_SETTINGS_DEV_STAGE.json'
EXT_CHANGES = {'background.js','content.js','mode_view.js','panel.css','panel.html',
               'pla-mode-settings.js','pla-view.js','usage.js'}


def inventory(root):
    return {p.relative_to(root).as_posix():sha(p) for p in root.rglob('*') if p.is_file()}


def require_inventory(root, expected):
    if inventory(root) != expected:
        raise ValueError(f'Exact inventory mismatch: {root}')


def delta(a,b):
    return {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}


def apply_delivery(source, ext):
    main=source/'src/main'
    p=main/'pla-plan-adapter.ts'; s=read(p)
    s="import { getConfig } from './config.js';\n"+s
    anchor='export async function plaPlanRequest(action: string, body: unknown, browser: string): Promise<unknown> {'
    s=replace(s,anchor,"""// Read-only projection from the same durable queue that owns admission.
export async function plaPlanActivity(conversationId: string, sessionId: string) {
  const rows = (await listInputs()).filter(row => row.sessionId === sessionId && row.conversationId === conversationId && active(row) &&
    !row.finishOwner && !row.recovery && row.purpose !== 'decision' &&
    (row.authoredSource === 'objective' && row.stages !== undefined || row.authoredSource === 'none' && row.mode === 'finish'));
  if (!rows.length) return null;
  const first = rows.find(row => row.authoredSource === 'objective');
  return {kind:'plan', pending:rows.length, awaiting:!!first, delivering:rows.some(row=>row.state==='browser')};
}

"""+anchor)
    s=replace(s,'    const session = await idle(target.conversationId, target.sessionId);','    const session = await idle(target.conversationId, target.sessionId);\n    if (stages.length > (getConfig().goal.planMaxStages ?? 12)) throw new Error(\'plan_stage_limit_changed\');')
    write(p,s)
    p=main/'bridge.ts'; s=read(p)
    s="import { plaPlanActivity } from './pla-plan-adapter.js';\n"+s
    s=replace(s,'      roundBudget:plaRoundContext(id).status,','      roundBudget:plaRoundContext(id).status,\n      plaPlan: !superseded && astraSession && !goalFencedChat(id) ? await plaPlanActivity(id, astraSession.id) : null,\n      plaFinishOnly: !superseded && finishOnly,')
    write(p,s)
    p=ext/'content.js'; s=read(p)
    s=replace(s,'    const stage = view && !(key && dismissedGoalStage === key) ? {','    let stage = view && !(key && dismissedGoalStage === key) ? {')
    s=replace(s,'    return { native, stage };', '''    // A queue survives a document/engine restart. Do not infer completion from
    // its disappearance, or treat a Plan checkpoint as a separate Finish mode.
    const plan=goalConfig?.plaPlan;
    if ((!stage || stage.kind==='wait') && plan?.kind==='plan' && Number.isInteger(plan.pending) && plan.pending>0) {
      stage={kind:'plan-queue',mode:'Plan',stage:plan.delivering?'正在投递计划':'等待计划检查点',detail:'待处理队列项 '+plan.pending+' · 入队不代表执行完成',body:'',steps:[],at:null,done:false};
    } else if ((!stage || stage.kind==='wait') && goalConfig?.plaFinishOnly===true) {
      stage={kind:'finish-only',mode:'Finish',stage:'等待 Finish 交付',detail:'引擎已确认 Finish-only 状态，不代表验收完成',body:'',steps:[],at:null,done:false};
    }
    return { native, stage, claimKind: view?.kind || null };''')
    write(p,s)
    p=ext/'pla-view.js'; s=read(p)
    s=replace(s,'stagePort?.claim(here,host,status?.stage?.kind||null);','stagePort?.claim(here,host,status?.stage ? status.claimKind : null);')
    write(p,s)
    p=ext/'background.js'; s=read(p)
    # A normal extension tab has sender.tab; its exact own panel URL is just as
    # trustworthy as the side panel. A ChatGPT content script is still denied.
    s=replace(s,"sender?.id!==chrome.runtime.id || sender.tab || sender.url!==chrome.runtime.getURL('panel.html')", "sender?.id!==chrome.runtime.id || sender.url!==chrome.runtime.getURL('panel.html')")
    write(p,s)


def converge(dev, r4, baseline, output):
    dev,r4,baseline,output=map(Path.resolve,(dev,r4,baseline,output))
    if output.exists() or any(output==p or p in output.parents or output in p.parents for p in (dev,r4,baseline)):
        raise ValueError('Expected an independent new output')
    if output.parent != (HERE.parent/'build').resolve():
        raise ValueError('Output must be a new child of browser_extension/build')
    verify(r4)
    old=json.loads(read(r4/MANIFEST)); candidate=json.loads(read(dev/DEV)); base=json.loads(read(baseline/MANIFEST))
    if old.get('ui_revision')!='pla-ui-4' or not candidate.get('dev_only') or old['upstream_commit']!=base['upstream_commit']:
        raise ValueError('Unexpected stage lineage')
    for folder,key in [('source','source_sha256'),('extension','extension_sha256')]: require_inventory(dev/folder,candidate[key])
    if sha(dev/'app/engine.cjs')!=candidate['engine_sha256'] or delta(old['extension_sha256'],candidate['extension_sha256'])!=EXT_CHANGES:
        raise ValueError('Unexpected R5 development delta')
    # Verify original backend files against the candidate, allowing only the
    # exact R5 settings/round changes; preserve humanReply and original input store.
    allowed={'src/main/bridge.ts','src/main/config.ts','src/main/goal.ts','src/main/pla-goal-rounds.ts','src/main/pla-mode-settings.ts','src/main/pla-mode-sidecar.ts','src/shared/pla-mode-settings.ts','src/shared/types.ts'}
    if delta(inventory(baseline/'source'),candidate['source_sha256'])!=allowed:
        raise ValueError('Unexpected R5 source delta')
    goal='src/main/goal.ts'; anchor='export function humanReply(reply: string): string {'
    if read(dev/'source'/goal).split(anchor,1)[1]!=read(baseline/'source'/goal).split(anchor,1)[1]:
        raise ValueError('humanReply changed')
    view=json.loads(read(HERE.parent/'build/cos-mode-view-stage-2-final/PLA_COS_VIEW_STAGE.json'))
    drift=[name for name,h in view['source_sha256'].items() if sha(HERE.parent/'extension'/name)!=h]
    if drift: raise ValueError('Shared extension changed; review before integration: '+str(drift))
    esbuild=Path(base['locked_dependencies'])/'esbuild/lib/main.js'
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-r5-delivery-') as tmp:
        tmp=Path(tmp); resource=tmp/'resource'; source=tmp/'source'
        shutil.copytree(r4,resource); shutil.copytree(dev/'source',source)
        ext=resource/'extension'
        # Every prior extension file is retained; the only addition is the settings page script.
        if not set(old['extension_sha256'])<=set(candidate['extension_sha256']): raise ValueError('Unexpected removed extension file')
        for name in EXT_CHANGES: shutil.copy2(dev/'extension'/name,ext/name)
        apply_delivery(source,ext)
        opts={'entryPoints':[str(source/'src/main/pla-mode-sidecar.ts')],'outfile':str(resource/'app/engine.cjs'),'bundle':True,'platform':'node','format':'cjs','target':'node22','packages':'external','logLevel':'warning'}
        subprocess.run(['node','-e',"require(process.argv[1]).buildSync(JSON.parse(process.argv[2]))",str(esbuild),json.dumps(opts)],check=True,cwd=source)
        for f in [resource/'app/engine.cjs',*(ext/name for name in EXT_CHANGES if name.endswith('.js'))]: subprocess.run(['node','--check',str(f)],check=True)
        hashes=inventory(resource);del hashes[MANIFEST]
        expected={'app/engine.cjs'}|{'extension/'+name for name in EXT_CHANGES}
        if delta(old['packaged_files_sha256'],hashes)!=expected: raise ValueError('Unexpected portable resource changes')
        ext_hashes=inventory(ext)
        source_hashes=inventory(source)
        metadata={**old,'status':'portable_r5_development_candidate_not_installed','ui_revision':'pla-ui-5',
                  'app_sha256':{name:sha(resource/'app'/name) for name in old['app_sha256']},
                  'extension_sha256':ext_hashes,'packaged_files_sha256':hashes,
                  'r5_development_sha256':sha(dev/DEV),'r5_base_sha256':sha(r4/MANIFEST),
                  'r5_source_sha256':source_hashes,'r5_shared_view_source_sha256':view['source_sha256'],
                  'bridge_boundary_sha256':source_hashes['src/main/bridge.ts'],
                  'boundary_sha256':{name:source_hashes[name] for name in old['boundary_sha256']},
                  'r5_changed_files':sorted(expected),'live_acceptance':False,
                  'r5_finish_boundary':'CoS Finish-only projection; legacy PLA Finish review is a separate driver, not merged'}
        write(resource/MANIFEST,json.dumps(metadata,indent=2)+'\n')
        verify(resource)
        if any(sha(HERE.parent/'extension'/name)!=h for name,h in view['source_sha256'].items()):
            raise ValueError('Shared extension changed during convergence')
        resource.rename(output)
    return {'resource':str(output),'files':len(hashes),'changes':sorted(expected),'shared_extension_drift':drift,'manifest_sha256':sha(output/MANIFEST)}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('dev','r4','baseline','output'): p.add_argument('--'+key,required=True,type=Path)
    a=p.parse_args(); print(json.dumps(converge(a.dev,a.r4,a.baseline,a.output),indent=2))
