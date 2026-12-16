"""Prefer new observed invocations, never require a result or exact timestamp."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import HERE, BUILD, edit, sha
from stage_mode_delivery_r5 import inventory, delta
import stage_tool_call_time_only_2158 as parent

PARENT = parent.TARGET
PIN = '4b9041cbc52f6822d98e02518b28bb0621208e14f38ad7cbac83bbe278de5760'
TARGET = BUILD / 'cos-mode-r5-shell-layout-2158-latest-call-source'
MANIFEST = parent.MANIFEST
FILE = 'content.js'
TEST = 'test_latest_tool_call_2158.cjs'


def patch(s):
    s = edit(s, '''      const calls=[],owners=new Map();
      for(const turn of CLF_DOM.presentationTurns()){
        if(turn.role!=='assistant')continue;''', '''      const calls=[],owners=new Map(),turnOrder=new Map();
      for(const turn of CLF_DOM.presentationTurns()){
        if(turn.role!=='assistant')continue;''')
    s = edit(s, '''        if(evidence.conversationId!==here||!evidence.displayCalls?.length)continue;
        if(!(turn.nodes||[turn.node]).some(n=>n?.isConnected&&n.parentElement))continue;
        for(const call of evidence.displayCalls){
          owners.set(call.messageId,(owners.get(call.messageId)||0)+1);
          calls.push(call);
        }''', '''        if(evidence.conversationId!==here)continue;
        if(!(turn.nodes||[turn.node]).some(n=>n?.isConnected&&n.parentElement))continue;
        // A stable mounted turn can establish relative order even without clocks.
        // Positional fallback keys are not identities across virtualized scans.
        const key=typeof turn.id==='string'&&turn.id&&!/^fallback-turn-\\d+$/.test(turn.id)?turn.id:null;
        if(key)turnOrder.set(key,turnOrder.has(key)?null:turnOrder.size);
        for(const call of evidence.displayCalls||[]){
          owners.set(call.messageId,(owners.get(call.messageId)||0)+1);
          calls.push({...call,displayTurnId:key});
        }''')
    s = edit(s, '''      const prior=plaToolSnapshot.here===here?plaToolSnapshot.calls:[];
      const merged=new Map(prior.map(c=>[c.messageId,c]));
      for(const call of calls){
        const old=merged.get(call.messageId);
        if(old&&(old.tool!==call.tool||old.source!==call.source)){clearPlaToolActivity();return;}
        merged.set(call.messageId,plaMergeReceipt(old,call));
      }
      const history=[...merged.values()];
      const previous=prior.at(-1),latest=calls.at(-1);
      // A partial scan may contain only an older visible turn. Do not let it
      // displace the last verified call unless chronology or current order proves it.
      const currentIds=new Set(calls.map(c=>c.messageId));
      const latestIsNewer=!previous||currentIds.has(previous.messageId)||
        (latest.createTime!==null&&previous.createTime!==null&&latest.createTime>=previous.createTime);
      const chosen=latestIsNewer?latest.messageId:previous.messageId;
      const selected=merged.get(chosen);''', '''      const prior=plaToolSnapshot.here===here?plaToolSnapshot.calls:[];
      const priorIds=new Set(prior.map(c=>c.messageId));
      const merged=new Map(prior.map(c=>[c.messageId,c]));
      const now=Date.now();
      for(const call of calls){
        const old=merged.get(call.messageId);
        if(old&&(old.tool!==call.tool||old.source!==call.source)){clearPlaToolActivity();return;}
        merged.set(call.messageId,plaMergeReceipt(old,{...call,displayTurnId:call.displayTurnId??old?.displayTurnId??null},now));
      }
      const history=[...merged.values()];
      let selected=prior.length?merged.get(prior.at(-1).messageId):null;
      for(const call of calls){
        const candidate=merged.get(call.messageId);
        if(!selected){selected=candidate;continue;}
        if(candidate.messageId===selected.messageId)continue;
        // Merge normalizes seconds/milliseconds and retains source invocation
        // time. Neither completion, receipt clock nor scan refresh can advance it.
        const a=plaReceiptTime(candidate.createTime,now),b=plaReceiptTime(selected.createTime,now);
        if(a!==null&&b!==null&&a!==b){if(a>b)selected=candidate;continue;}
        const x=turnOrder.get(candidate.displayTurnId),y=turnOrder.get(selected.displayTurnId);
        if(Number.isInteger(x)&&Number.isInteger(y)&&x!==y){if(x>y)selected=candidate;continue;}
        // Without a comparable clock/turn order, an unseen exact invocation is
        // the newest *observed* call. Known historical ids cannot steal the strip
        // on a partial scan or a late receipt, regardless of array order.
        if(!priorIds.has(candidate.messageId))selected=candidate;
      }
      const chosen=selected.messageId;''')
    return s


def expected():
    if sha(PARENT / MANIFEST) != PIN:
        raise ValueError('Parent source manifest changed')
    meta=json.loads((PARENT/MANIFEST).read_text(encoding='utf-8'))
    if parent.check(PARENT)!=meta:
        raise ValueError('Parent source lineage mismatch')
    return meta,patch((PARENT/'extension'/FILE).read_text(encoding='utf-8')).encode('utf-8')


def check(root):
    meta,data=expected()
    ext=root/'extension'
    before,after=meta['extension_sha256'],inventory(ext)
    if before.keys()!=after.keys() or delta(before,after)!={FILE} or (ext/FILE).read_bytes()!=data:
        raise ValueError('Unexpected latest-call source delta')
    subprocess.run(['node','--check',str(ext/FILE)],check=True)
    return dict(status='SOURCE_VERIFIED_NOT_INSTALLED',parent_source_manifest_sha256=PIN,
                pair_protocol=meta['pair_protocol'],parent_engine_sha256=meta['parent_engine_sha256'],
                upstream_commits=meta['upstream_commits'],changed_files=[FILE],extension_sha256=after,
                source_sha256={n:sha(HERE/n) for n in (Path(__file__).name,TEST)})


def test(root):
    subprocess.run(['node',str(HERE/TEST),str(root),str(PARENT)],check=True,timeout=120)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--verify-only',action='store_true')
    a=p.parse_args()
    if a.verify_only:
        if check(TARGET)!=json.loads((TARGET/MANIFEST).read_text(encoding='utf-8')):
            raise ValueError('Source manifest mismatch')
        test(TARGET)
    else:
        if TARGET.exists(): raise FileExistsError('Preserve existing candidate; use --verify-only')
        _,data=expected()
        with tempfile.TemporaryDirectory(prefix='pla-latest-call-',dir=BUILD) as tmp:
            root=Path(tmp)/'source'
            shutil.copytree(PARENT/'extension',root/'extension')
            (root/'extension'/FILE).write_bytes(data)
            meta=check(root)
            test(root)
            (root/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
            root.rename(TARGET)
    print('SOURCE_VERIFIED_NOT_INSTALLED',TARGET,sha(TARGET/MANIFEST),flush=True)


if __name__=='__main__': main()
