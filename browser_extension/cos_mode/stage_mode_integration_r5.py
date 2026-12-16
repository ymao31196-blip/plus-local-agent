"""Build a fresh R5 paired development resource from the verified delivery.
No shared extension or installed files are written. Protocol 16 fences all
mode bridge requests from earlier companions (the PLA Native Host is unchanged).
"""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from stage_mode_delivery_r5 import (HERE, ROOT, MANIFEST, DEV, apply_delivery,
    inventory, require_inventory, delta, read, write, replace, sha, verify)

PAIR_PROTOCOL = 16
EXTRA = {'extension/manifest.json', 'extension/pla-monitor.js', 'extension/pla-finish-evidence.js'}


def edit(path, old, new):
    write(path, replace(read(path), old, new))


def integrate(source, ext, parser):
    main = source/'src/main'
    # Keep exactly the trusted legacy receipt parser; do not load its scheduler.
    names='finishNotice,finishEvidence,finishProjection,unresolvedFinish'
    write(ext/'pla-finish-evidence.js', '(() => {\n'+parser+'\n  globalThis.PlaJudgeProtocol=Object.freeze({'+names+'});\n})();\n')
    write(main/'pla-finish-evidence.js', parser+'\nexport {'+names+'};\n')
    shutil.copy2(HERE/'pla_finish_state_r5.ts',main/'pla-finish-state.ts')
    p=main/'pla-mode-sidecar.ts'
    write(p,"import { restorePlaFinishEvidence } from './pla-finish-state.js';\n"+read(p))
    edit(p,'  await restorePlaGoalRounds();','  await restorePlaGoalRounds();\n  await restorePlaFinishEvidence();')
    edit(p,"ui:{...before.ui,chatBrowser:'chrome',","ui:{...before.ui,finishTool:false,chatBrowser:'chrome',")
    edit(main/'version.ts', 'export const BRIDGE_PROTOCOL = 15;', 'export const BRIDGE_PROTOCOL = 16;')
    edit(ext/'background.js', 'const BRIDGE_PROTOCOL = 15;', 'const BRIDGE_PROTOCOL = 16;')
    edit(ext/'background.js', "import './pla-monitor.js';", "import './pla-finish-evidence.js';\nimport './pla-monitor.js';")
    edit(ext/'background.js', '"dom_adapter.js", "pairing_adapter.js", "pla-mode-port.js"', '"dom_adapter.js", "pla-finish-evidence.js", "pairing_adapter.js", "pla-mode-port.js"')
    p=ext/'manifest.json'
    manifest=json.loads(read(p))
    scripts=manifest['content_scripts'][0]['js']
    scripts.insert(scripts.index('pairing_adapter.js'),'pla-finish-evidence.js')
    write(p,json.dumps(manifest,indent=2)+'\n')
    edit(ext/'pla-monitor.js', '{call_id:call.call_id,tool:call.tool}}:{})',
         '{call_id:call.call_id,tool:call.tool,...(call.tool==="capability_invoke"&&PlaJudgeProtocol.finishNotice(call.finish)?{finish:PlaJudgeProtocol.finishNotice(call.finish)}:{})}}:{})')
    edit(ext/'background.js', "        turnId: String(message.turnId || ''),\n        clientId: String(source.tab),",
         "        turnId: String(message.turnId || ''),\n        finishEvidence: PlaJudgeProtocol.finishEvidence(message.finishEvidence),\n        clientId: String(source.tab),")
    edit(ext/'background.js', '        ...(message.confirmedSent===true?{confirmedSent:true}:{}),',
         '        ...(message.confirmedSent===true?{confirmedSent:true}:{}),\n        ...(message.finishReviewConfirm===true?{finishReviewConfirm:true,finishEvidence:PlaJudgeProtocol.finishEvidence(message.finishEvidence)}:{}),')
    p=ext/'content.js'
    edit(p, '      turnId: forTurn,\n      ...(terminalRequired ?',
         '      turnId: forTurn,\n      finishEvidence: plaFinishEvidenceFor(forTurn),\n      ...(terminalRequired ?')
    edit(p, '  async function requestGoalDraft(forTurn, current, terminalRequired = false) {', '''  // Only the exact live source generation can attach observed native receipts.
  function plaFinishEvidenceFor(forTurn) {
    if (turnId !== forTurn || CLF_DOM.conversationId() !== conversationId) return null;
    return globalThis.__plaTurnFinishEvidence?.(globalThis.PlaDom?.roleNode("user")) || null;
  }
  async function requestGoalDraft(forTurn, current, terminalRequired = false) {''')
    edit(p, "    if (draft.stage !== 'ready' || !draft.reply) return;",
         '''    if (draft.finishReview === 'awaiting') {
      if (!onDocument() || goalSourceGenerating(draft.turnId) || CLF_DOM.generating() ||
          pendingTools > 0 || nativeBusy || job?.busy || CLF_DOM.composerText()?.trim()) return;
      goalBusy = true;
      try {
        const result = await ask({type:'goal_ack',conversationId:target,token:draft.token,
          finishReviewConfirm:true,finishEvidence:plaFinishEvidenceFor(draft.turnId)});
        if (onDocument() && result?.ok && result.data?.acknowledged) {
          goalDraft=null; setGoalPhase('done');
        }
      } finally { goalBusy=false; }
      return;
    }
    if (draft.stage !== 'ready' || !draft.reply) return;''')
    edit(p, '    const who = modelLabel(draft?.model || goal.model);', '''    if (draft?.finishReview === 'reviewing' || draft?.finishReview === 'awaiting' || draft?.finishReview === 'held') {
      const held=draft.finishReview==='held';
      return {kind:'finish-review',stage:held?'Finish 复核暂停':draft.finishReview==='awaiting'?'等待原会话确认':'Finish 独立复核中',
        detail:held?'尚未确认完成 · '+(draft.error||'需要检查'):'独立辅助会话复核 · '+modelLabel(draft.model),
        body:'',steps:[],at:null,done:false};
    }
    const who = modelLabel(draft?.model || goal.model);''')
    edit(p, "      mode: goalConfig?.mode === 'loop' ? 'Loop' : 'Goal'",
         "      mode: view.kind==='finish-review' ? 'Finish' : goalConfig?.mode === 'loop' ? 'Loop' : 'Goal'")
    p=main/'goal.ts'
    s=read(p)
    s="import { plaFinishBlocked, plaFinishEvidence } from './pla-finish-state.js';\nimport { finishEvidence, finishProjection, unresolvedFinish } from './pla-finish-evidence.js';\n"+s
    s=replace(s,"  stage: GoalStage;\n  backend: GoalBackend;", "  stage: GoalStage;\n  finishReview?: 'reviewing' | 'awaiting' | 'held';\n  backend: GoalBackend;")
    s=replace(s,'  sessionId: string;\n  endpoint: GoalEndpoint;', '  sessionId: string;\n  finishEvidence?: ReturnType<typeof finishEvidence>;\n  endpoint: GoalEndpoint;')
    s=replace(s,'  deferStart?: boolean;', '  deferStart?: boolean;\n  finishEvidence?: unknown;')
    s=replace(s,"    stage: 'sending',\n    model: helper ?", "    stage: 'sending',\n    finishEvidence: finishEvidence(input.finishEvidence),\n    model: helper ?")
    s=replace(s,'    stage: draft.stage,\n    backend: draft.backend,','    stage: draft.stage,\n    finishReview: draft.finishReview,\n    backend: draft.backend,')
    s=replace(s,"    const decision = draft.backend === 'templates' ? templateGoalDecision(templateDecisionText(messages)", "    let decision = draft.backend === 'templates' ? templateGoalDecision(templateDecisionText(messages)")
    # Offline templates are not independent evidence. A held failure keeps the reply debt.
    anchor="    tooLongReplies.delete(draft.conversationId);\n    if (decision.action === 'stop') {"
    s=replace(s,anchor,'''    tooLongReplies.delete(draft.conversationId);
    if (decision.action === 'stop' && draft.mode === 'goal') {
      draft.finishReview = 'reviewing';
      draft.text = '';
      notifyGoalChange({conversationId:draft.conversationId});
      if (draft.backend === 'templates' || getConfig().ui.finishHoldOnStop === true) {
        draft.finishReview='held';
        return settle(draft,'failed','goal_helper_stop_unverified');
      }
      // A separate provider request (new temporary helper), never a second sender.
      const review = await requestGoalDecision({
        backend:draft.backend, endpoint, reasoning, sourceSessionId:draft.sessionId,
        key:key??'', model:draft.model, mode:'goal', helper:draft.helper,
        system:['PLA Finish independent review. A previous helper proposed stopping; do not trust its conclusion. Independently compare every user requirement with the actual evidence in the transcript. Stop ONLY if all requested work is evidenced; otherwise continue with a specific next instruction. If blocked or unverified, do not claim completion.',
          ...(draft.objective?[goalObjectiveMessage(draft.objective)]:[]),...reviewContext,...stepsContext,
          'Native Finish reports are model-reported positive widget observations, not independent proof. Missing reports prove nothing. '+JSON.stringify(finishProjection(plaFinishEvidence(draft.conversationId,draft.turnId)??draft.finishEvidence))+
          (plaFinishBlocked(draft.conversationId,draft.turnId)?' A durable unresolved Finish report exists for this exact turn.':'')],
        messages:messages.length?messages:[{role:'user',content:GOAL_OBJECTIVE_OPENING_TURN}],
        original:await originalRequestBlock(draft.sessionId,messages),
        trailer:'Independently verify the requirements and evidence; return the existing Goal decision protocol. Do not stop on an unresolved requirement.',
        signal:abort.signal
      });
      if (draft.acknowledged || drafts.get(draft.conversationId)!==draft) return;
      if (review.action==='stop') {
        if (unresolvedFinish(draft.finishEvidence)||plaFinishBlocked(draft.conversationId,draft.turnId)) {
          draft.finishReview='held';
          return settle(draft,'failed','goal_helper_stop_unverified');
        }
        // Do not discharge the durable debt yet. The exact owning page must
        // confirm idle/current state and any late native Finish receipt.
        draft.finishReview='awaiting';
        draft.stage='answering';
        notifyGoalChange({conversationId:draft.conversationId});
        return;
      }
      if (review.action!=='continue') {
        draft.finishReview='held';
        return settle(draft,'failed','goal_helper_stop_unverified');
      }
      draft.finishReview=undefined;
      decision=review;
    }
    if (decision.action === 'stop') {''')
    # Replace unreachable old Goal stop handling (Loop refusal stays unchanged).
    start=s.index("      if (getConfig().ui.finishHoldOnStop === true) {",s.index("    if (decision.action === 'stop') {",s.index("PLA Finish independent review")))
    end=s.index("    }\n    // A Goal whose chat",start)
    s=s[:start]+"      return settle(draft, 'failed', 'goal_helper_stop_unverified');\n"+s[end:]
    # Only the bridge's existing owner and turn checks call this. No Send.
    anchor='/** The browser ACK is not successful until the reply tombstone is crash-durable. */'
    s=replace(s,anchor,'''export function confirmPlaFinishReview(conversationId:string, token:string, clientId:string, late:unknown):boolean {
  const draft=drafts.get(conversationId);
  if (!draft || draft.token!==token || draft.clientId!==clientId || draft.acknowledged ||
      draft.finishReview!=='awaiting' || draft.stage!=='answering' || !goalArmedFor(conversationId) ||
      goalDrivingMode(conversationId)!=='goal' || draft.objective!==goalObjectiveFor(conversationId)) return false;
  if ((late!=null&&!finishEvidence(late)) || unresolvedFinish(draft.finishEvidence) || unresolvedFinish(late) || plaFinishBlocked(conversationId,draft.turnId)) {
    draft.finishReview='held';
    settle(draft,'failed','goal_helper_stop_unverified');
    return false;
  }
  draft.finishReview=undefined;
  noteGoalMet(draft);
  settle(draft,'no-reply');
  return true;
}

'''+anchor)
    # An unexpected transport exception during Finish never becomes completion.
    s=replace(s,"    const detail = (err as Error).message;\n    const failure = abort.signal.aborted",
         "    if (draft.finishReview==='reviewing') { draft.finishReview='held'; return settle(draft,'failed','goal_helper_stop_unverified'); }\n    const detail = (err as Error).message;\n    const failure = abort.signal.aborted")
    write(p,s)
    p=main/'bridge.ts'
    write(p,"import { observePlaFinishEvidence } from './pla-finish-state.js';\n"+read(p))
    edit(p,'  ackGoalDraftNow,','  ackGoalDraftNow,\n  confirmPlaFinishReview,')
    edit(p,'        clientId,\n        deferStart: true','        clientId,\n        finishEvidence: body[\'finishEvidence\'],\n        deferStart: true')
    edit(p,'      await acceptGoalReplyNow({\n        conversationId: id,\n        sessionId,\n        replyId: `turn:',"      await observePlaFinishEvidence(id,turnId,body['finishEvidence']);\n      await acceptGoalReplyNow({\n        conversationId: id,\n        sessionId,\n        replyId: `turn:")
    edit(p,"      if(body['confirmedSent']===true){",'''      if(body['finishReviewConfirm']===true){
        if(origin!=='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea'||!browserOf(req)||staleCompanion(req)||notChosenBrowser(req))
          return goalJson(res,403,{error:'finish_browser_required'},origin);
        const draft=goalViewFor(id,clientId);
        const session=await findSessionByConversation(id,{requireUnique:true});
        if(!draft||draft.token!==token||draft.finishReview!=='awaiting'||!session||
            !goalActiveFor(id)||goalModeFor(id)!=='goal'||await astraFinishOnly(session.id,id)||
            goalPendingReplyFor(id)?.turnId!==draft.turnId||
            await goalInputPriority(id,session.id,draft.turnId)||await chatStillWorking(id,draft.turnId,session.id))
          return goalJson(res,409,{error:'finish_source_not_current'},origin);
        await observePlaFinishEvidence(id,draft.turnId,body['finishEvidence']);
        if(!goalActiveFor(id)||goalPendingReplyFor(id)?.turnId!==draft.turnId||
            await goalInputPriority(id,session.id,draft.turnId)||await chatStillWorking(id,draft.turnId,session.id))
          return goalJson(res,409,{error:'finish_source_not_current'},origin);
        if(!confirmPlaFinishReview(id,token,clientId,body['finishEvidence']))
          return goalJson(res,409,{error:'finish_review_held'},origin);
        return goalJson(res,200,{acknowledged:await ackGoalDraftNow(id,token,clientId)},origin);
      }
      if(body['confirmedSent']===true){''')


def converge(delivery,dev,baseline,output):
    delivery,dev,baseline,output=map(Path.resolve,(delivery,dev,baseline,output))
    if output.exists() or output.parent!=(HERE.parent/'build').resolve():
        raise ValueError('Use a fresh independent build directory')
    verify(delivery)
    meta=json.loads(read(delivery/MANIFEST))
    devmeta=json.loads(read(dev/DEV))
    if meta.get('ui_revision')!='pla-ui-5' or sha(dev/DEV)!=meta['r5_development_sha256']:
        raise ValueError('Invalid R5 lineage')
    require_inventory(dev/'source',devmeta['source_sha256'])
    require_inventory(dev/'extension',devmeta['extension_sha256'])
    shared=HERE.parent/'extension'
    snapshot=meta['r5_shared_view_source_sha256']
    if any(sha(shared/name)!=digest for name,digest in snapshot.items()):
        raise ValueError('Shared source drift: review before integration')
    judge=shared/'judge_protocol.js'
    judgehash=sha(judge)
    j=read(judge)
    parser=j[j.index('  const callId='):j.index('  function unresolvedFinish(')]
    parser+=j[j.index('  function unresolvedFinish('):].split('\n  }',1)[0]+'\n  }'
    esbuild=Path(json.loads(read(baseline/MANIFEST))['locked_dependencies'])/'esbuild/lib/main.js'
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-r5-integration-') as tmp:
        tmp=Path(tmp); resource=tmp/'resource'; source=tmp/'source'; devext=tmp/'extension'
        shutil.copytree(delivery,resource); shutil.copytree(dev/'source',source); shutil.copytree(dev/'extension',devext)
        apply_delivery(source,devext)
        require_inventory(source,meta['r5_source_sha256'])
        require_inventory(devext,meta['extension_sha256'])
        integrate(source,resource/'extension',parser)
        marker='export function humanReply(reply: string): string {'
        assert read(source/'src/main/goal.ts').split(marker,1)[1]==read(dev/'source/src/main/goal.ts').split(marker,1)[1]
        opts={'entryPoints':[str(source/'src/main/pla-mode-sidecar.ts')],'outfile':str(resource/'app/engine.cjs'),'bundle':True,'platform':'node','format':'cjs','target':'node22','packages':'external','logLevel':'warning'}
        subprocess.run(['node','-e',"require(process.argv[1]).buildSync(JSON.parse(process.argv[2]))",str(esbuild),json.dumps(opts)],check=True,cwd=source)
        hashes=inventory(resource); del hashes[MANIFEST]
        changed=delta(hashes,meta['packaged_files_sha256'])
        expected=EXTRA|{'app/engine.cjs','extension/background.js','extension/content.js'}
        if changed!=expected: raise ValueError(f'Unexpected delta {changed}')
        for name in changed:
            if name.endswith(('.js','.cjs')): subprocess.run(['node','--check',str(resource/name)],check=True)
        sh=inventory(source)
        meta.update(status='portable_r5_integrated_candidate_not_installed',r5_pair_protocol=PAIR_PROTOCOL,r5_finish_state_version=1,
            r5_finish_boundary='single embedded Goal driver plus independent Finish review and exact owning page confirmation',
            r5_finish_parser_sha256=judgehash,r5_source_sha256=sh,
            bridge_boundary_sha256=sh['src/main/bridge.ts'],
            boundary_sha256={name:sh[name] for name in meta['boundary_sha256']},
            r5_changed_files=sorted(set(meta['r5_changed_files'])|EXTRA),
            app_sha256={name:sha(resource/'app'/name) for name in meta['app_sha256']},
            extension_sha256=inventory(resource/'extension'),packaged_files_sha256=hashes)
        write(resource/MANIFEST,json.dumps(meta,indent=2)+'\n')
        verify(resource)
        if sha(judge)!=judgehash or any(sha(shared/name)!=digest for name,digest in snapshot.items()):
            raise ValueError('Shared source changed during integration')
        resource.rename(output)
    print(json.dumps({'resource':str(output),'manifest_sha256':sha(output/MANIFEST),'delta':sorted(changed)},indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('delivery','dev','baseline','output'): p.add_argument('--'+name,required=True,type=Path)
    a=p.parse_args(); converge(a.delivery,a.dev,a.baseline,a.output)

