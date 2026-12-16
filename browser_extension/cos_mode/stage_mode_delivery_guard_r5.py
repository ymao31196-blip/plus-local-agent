"""R5 delivery guard overlay. Only browser-side confirmation changes.
The protocol-16 engine, dependency inventory and humanReply lineage are unchanged.
"""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from stage_mode_delivery_r5 import HERE, MANIFEST, inventory, delta, read, write, replace, sha, verify

CHANGED={'extension/pairing_adapter.js','extension/background.js','extension/content.js'}

def edit(path,old,new):
    write(path,replace(read(path),old,new))

def harden(ext):
    p=ext/'pairing_adapter.js'
    # Only exact native current source turn; ignore unrelated, historical,
    # invalidated or expired challenges. An accepted late receipt is recorded
    # before the pending entry is removed (same JS turn).
    edit(p,'  globalThis.__plaTurnToolEvidence=()=>turnCalls(PlaDom.roleNode("user")).length;', '''  globalThis.__plaTurnToolEvidence=()=>turnCalls(PlaDom.roleNode("user")).length;
  globalThis.__plaTurnFinishPending=user=>{
    syncRoute();
    const id=PlaDom.messageId(user);
    if(!enabled||!pageLive||!id||user!==PlaDom.roleNode("user"))return false;
    return [...pending.values()].some(p=>{
      if(!alive(p))return false;
      const turn=verifyTurn(p);
      return turn?.user===user&&turn.userId===id;
    });
  };''')
    p=ext/'content.js'
    edit(p,'  async function requestGoalDraft(forTurn, current, terminalRequired = false) {', '''  // Rechecked in the actual source document immediately before the worker
  // forwards a Finish confirmation. Never use a stale ACK's evidence snapshot.
  function plaFinishConfirmation(draft) {
    if (!alive || !draft || goalDraft!==draft || draft.finishReview!=='awaiting' ||
        draft.conversationId!==conversationId || CLF_DOM.conversationId()!==conversationId ||
        !goalUsable() || goalConfig?.queuePending || goalConfig?.slotWait ||
        goalSourceGenerating(draft.turnId) || CLF_DOM.generating() || pendingTools>0 ||
        nativeBusy || job?.busy || CLF_DOM.composerText()?.trim() ||
        typeof globalThis.__plaTurnFinishPending!=='function' ||
        globalThis.__plaTurnFinishPending(globalThis.PlaDom?.roleNode("user"))) return null;
    return {ok:true, finishEvidence:plaFinishEvidenceFor(draft.turnId)};
  }
  async function requestGoalDraft(forTurn, current, terminalRequired = false) {''')
    edit(p,'''      if (!onDocument() || goalSourceGenerating(draft.turnId) || CLF_DOM.generating() ||
          pendingTools > 0 || nativeBusy || job?.busy || CLF_DOM.composerText()?.trim()) return;
      goalBusy = true;
      try {
        const result = await ask({type:'goal_ack',conversationId:target,token:draft.token,
          finishReviewConfirm:true,finishEvidence:plaFinishEvidenceFor(draft.turnId)});
        if (onDocument() && result?.ok && result.data?.acknowledged) {
          goalDraft=null; setGoalPhase('done');
        }
      } finally { goalBusy=false; }
      return;''','''      if (!onDocument() || !plaFinishConfirmation(draft)) return;
      goalBusy = true;
      try {
        const result = await ask({type:'goal_ack',conversationId:target,token:draft.token,
          turnId:draft.turnId,finishReviewConfirm:true},()=>onDocument()&&goalDraft===draft);
        if (onDocument() && goalDraft?.token===draft.token && result?.ok && result.data?.acknowledged) {
          goalDraft=null; setGoalPhase('done');
        }
      } finally {
        if (onDocument()) { goalBusy=false; goalIdled(); }
      }
      return;''')
    edit(p,"      if (message.type === 'clf-archive-chat') {",'''      if (message.type === 'pla-finish-confirm-check') {
        if (_sender?.id!==chrome.runtime.id ||
            (_sender.url&&_sender.url!==chrome.runtime.getURL('background.js')) ||
            !goalBusy || goalDraft?.token!==message.token ||
            goalDraft?.turnId!==message.turnId || conversationId!==message.conversationId) {
          sendResponse({ok:false}); return false;
        }
        sendResponse(plaFinishConfirmation(goalDraft)||{ok:false}); return false;
      }
      if (message.type === 'clf-archive-chat') {''')
    p=ext/'background.js'
    # Optional callback is used ONLY for Finish. It runs after discovery and
    # pairing, immediately before the HTTP request, including on auth retries.
    edit(p,'    const { timeoutMs = REQUEST_TIMEOUT_MS, isCurrent, ...rest } = init;', '    const { timeoutMs = REQUEST_TIMEOUT_MS, isCurrent, finishBody, ...rest } = init;') if '    const { timeoutMs = REQUEST_TIMEOUT_MS, isCurrent, ...rest } = init;' in read(p) else edit(p,'  const { timeoutMs = REQUEST_TIMEOUT_MS, isCurrent, ...rest } = init;', '  const { timeoutMs = REQUEST_TIMEOUT_MS, isCurrent, finishBody, ...rest } = init;')
    edit(p,"  try {\n    const response = await fetchBounded(\n      `http://127.0.0.1:${found.port}${path}`,",'''  try {
    if (finishBody) {
      rest.body=await finishBody();
      if (!rest.body || (isCurrent&&!isCurrent())) return {ok:false,status:409,error:'finish_source_not_current'};
    }
    const response = await fetchBounded(
      `http://127.0.0.1:${found.port}${path}`,''')
    edit(p,"          ...(init.body ? { 'content-type': 'application/json' } : {}),","          ...(rest.body ? { 'content-type': 'application/json' } : {}),")
    edit(p,"    const result = await call('/goal/ack', {",'''    if (message.finishReviewConfirm===true) {
      const conversationId=cleanConversationId(message.conversationId);
      const token=String(message.token||''),turnId=String(message.turnId||'');
      if(!conversationId||!token||!turnId) return {ok:false,error:'finish_source_not_current'};
      const result=await call('/goal/ack',{
        method:'POST',isCurrent:()=>ownsDocument(source),
        finishBody:async()=>{
          if(!ownsDocument(source))return null;
          const proof=await tabReply(source.tab,{type:'pla-finish-confirm-check',conversationId,token,turnId},{documentId:source.documentId});
          if(!ownsDocument(source)||proof?.ok!==true)return null;
          const observed=PlaJudgeProtocol.finishEvidence(proof.finishEvidence);
          if(proof.finishEvidence!=null&&!observed)return null;
          return JSON.stringify({conversationId,token,clientId:String(source.tab),finishReviewConfirm:true,finishEvidence:observed});
        }
      });
      return ownsDocument(source)?result:{ok:false,error:'stale_document'};
    }
    const result = await call('/goal/ack', {''')
    edit(p,"        ...(message.finishReviewConfirm===true?{finishReviewConfirm:true,finishEvidence:PlaJudgeProtocol.finishEvidence(message.finishEvidence)}:{}),\n",'')

def converge(parent,output):
    parent,output=parent.resolve(),output.resolve()
    if output.exists() or output.parent!=(HERE.parent/'build').resolve():
        raise ValueError('Use a fresh candidate output')
    verify(parent)
    meta=json.loads(read(parent/MANIFEST))
    if meta.get('ui_revision')!='pla-ui-5' or meta.get('r5_pair_protocol')!=16 or meta.get('r5_finish_state_version')!=1 or meta.get('r5_finish_receipt_gate'):
        raise ValueError('Expected verified R5 v2 input')
    snapshot=meta['r5_shared_view_source_sha256']
    shared=HERE.parent/'extension'
    if any(sha(shared/name)!=digest for name,digest in snapshot.items()) or sha(shared/'judge_protocol.js')!=meta['r5_finish_parser_sha256']:
        raise ValueError('Shared extension source drift')
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-r5-guard-') as tmp:
        resource=Path(tmp)/'resource'
        shutil.copytree(parent,resource)
        harden(resource/'extension')
        hashes=inventory(resource);del hashes[MANIFEST]
        if delta(hashes,meta['packaged_files_sha256'])!=CHANGED:
            raise ValueError('Unexpected guard resource delta')
        for name in CHANGED:subprocess.run(['node','--check',str(resource/name)],check=True)
        meta.update(status='portable_r5_delivery_guard_candidate_not_installed',r5_finish_receipt_gate=1,
            r5_guard_parent_manifest_sha256=sha(parent/MANIFEST),
            r5_changed_files=sorted(set(meta['r5_changed_files'])|CHANGED),
            extension_sha256=inventory(resource/'extension'),packaged_files_sha256=hashes)
        write(resource/MANIFEST,json.dumps(meta,indent=2)+'\n')
        verify(resource)
        if any(sha(shared/name)!=digest for name,digest in snapshot.items()) or sha(shared/'judge_protocol.js')!=meta['r5_finish_parser_sha256']:
            raise ValueError('Shared source changed during convergence')
        resource.rename(output)
    print(json.dumps({'resource':str(output),'metadata_sha256':sha(output/MANIFEST),'changed':sorted(CHANGED)},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent',type=Path,required=True); p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();converge(a.parent,a.output)

