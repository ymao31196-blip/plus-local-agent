"""Display tool invocation name and time only; keep internal evidence unchanged."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import HERE, BUILD, edit, sha
from stage_mode_delivery_r5 import inventory, delta
import stage_mode_right_region_2158 as parent

PARENT = parent.TARGET
PIN = '1b9eea5d8a6257c3955588320227b20401294e63b7a6eed2360f5a9bf5d7b64b'
TARGET = BUILD / 'cos-mode-r5-shell-layout-2158-call-time-source'
MANIFEST = parent.MANIFEST
FILES = {'content.js', 'pla-view.js'}
TEST = 'test_tool_call_time_only_2158.cjs'


def content(s):
    s = edit(s, '''  function plaReceiptPresentation(call,now=Date.now()){
    const state=call.answered?'returned':call.clockResolved&& !call.clockFailed&&now<call.deadline?'waiting':'expired';
    const exact=state==='returned'?call.returnedTime:call.createTime;
    const ms=exact??(state==='returned'?call.firstConfirmedAt:call.firstSeenAt);
    const timeKind=exact!==null?(state==='returned'?'回传时间':'调用时间'):(state==='returned'?'确认时间':call.clockResolved&&!call.clockFailed?'首次观察':'首次观察（历史时钟未核验）');
    return {state,label:state==='returned'?'✓ 回传成功':state==='waiting'?'◷ 等待回传':'未确认回传',
      timeLabel:plaReceiptClock(ms),timeKind,deadline:state==='waiting'?call.deadline:null};
  }''', '''  // Presentation only: never substitute a result/confirmation timestamp for
  // invocation time. If its exact time is unavailable, distinguish observation.
  function plaCallPresentation(call,now=Date.now()){
    const exact=plaReceiptTime(call.createTime,now);
    if(exact!==null)return {timeLabel:plaReceiptClock(exact),timeKind:'调用时间'};
    const observed=plaReceiptTime(call.firstSeenAt,now);
    return observed===null?{timeLabel:'--:--:--',timeKind:'调用时间不可用'}:
      {timeLabel:'≈ '+plaReceiptClock(observed),timeKind:'首次观察时间（调用时间不可用）'};
  }''')
    s = edit(s, '''    const now=Date.now(), last=calls[calls.length-1];
    const {source,tool,answered,createTime}=last;
    const pending=calls.map(c=>plaReceiptPresentation(c,now).deadline).filter(Number.isFinite);
    return {count:calls.length,counts:{pla:calls.filter(c=>c.source==='pla').length,cos:calls.filter(c=>c.source==='cos').length},
      nextDeadline:pending.length?Math.min(...pending):null,
      latest:{source,tool,answered,createTime,...plaReceiptPresentation(last,now)}};''', '''    const last=calls[calls.length-1];
    const {source,tool}=last;
    return {count:calls.length,counts:{pla:calls.filter(c=>c.source==='pla').length,cos:calls.filter(c=>c.source==='cos').length},
      latest:{source,tool,...plaCallPresentation(last)}};''')
    s = edit(s, '''        const receipt=plaReceiptPresentation(call,now);
        return {
          kind:'tool_call',seq:i+1,callId:'pla-display:'+call.messageId,tool:call.tool,
          summary:{kind:'other',title:(call.source==='pla'?'PLA':'CoS')+' · '+call.tool,metric:receipt.label+' · '+receipt.timeLabel},
          displayOutcome:{label:receipt.label+' · '+receipt.timeKind+' '+receipt.timeLabel+
            (receipt.state==='returned'?'（仅确认回传，执行结果以工具实际返回为准）':'')},
          time:call.createTime??0
        };''', '''        const shown=plaCallPresentation(call,now);
        return {
          kind:'tool_call',seq:i+1,callId:'pla-display:'+call.messageId,tool:call.tool,
          summary:{kind:'other',title:(call.source==='pla'?'PLA':'CoS')+' · '+call.tool,metric:shown.timeLabel},
          displayOutcome:{label:shown.timeKind+' '+shown.timeLabel},
          time:call.createTime??0
        };''')
    return edit(s, '''        for(const node of body.querySelectorAll('.pla-clf-metric')){
          const label=node.textContent||'';
          if(label.startsWith('✓ 回传成功'))node.dataset.plaReturnState='returned';
          else if(label.startsWith('◷ 等待回传'))node.dataset.plaReturnState='waiting';
          else if(label.startsWith('未确认回传'))node.dataset.plaReturnState='expired';
          else delete node.dataset.plaReturnState;
        }''', '''        for(const node of body.querySelectorAll('.pla-clf-metric'))delete node.dataset.plaReturnState;''')


def view(s):
    start=s.index('  let plaReceiptTimer=null,plaReceiptTimerAt=null;')
    stop=s.index('  function resetToolStatus(){', start)
    s=edit(s,s[start:stop],'')
    s=edit(s,'    schedulePlaReceiptDeadline(null);\n','')
    s=edit(s,'    schedulePlaReceiptDeadline(data?.nextDeadline??null);\n','')
    s=edit(s,'        activityCounts.textContent=data?.count?"工具 "+data.count+" 次":"";','        activityCounts.textContent="";')
    s=edit(s,'''        activityState.textContent=call.label+' · '+call.timeLabel;
        activityState.dataset.returned=String(call.answered);
        activityState.dataset.returnState=call.state;
        activityState.title=call.timeKind+' '+call.timeLabel+(call.answered?'（仅确认回传）':'');
        activityCounts.textContent=["共 "+data.count+" 次",metrics.dataset.active==="true"?metrics.textContent:""].filter(Boolean).join(" · ");''',
        '''        activityState.textContent=call.timeLabel;
        activityState.title=call.timeKind;
        activityCounts.textContent="";''')
    # No phantom gap from the empty count span in the compact strip.
    s=edit(s, '    .activity-counts{white-space:nowrap;color:var(--muted);font-size:11px;flex:none}',
             '    .activity-counts{white-space:nowrap;color:var(--muted);font-size:11px;flex:none}.activity-counts:empty{display:none}')
    # Remove obsolete return-state highlighting in the style strings. Keep
    # route reset defensive against any stale attributes on existing nodes.
    s=edit(s, '    .activity-state[data-returned=true]{color:var(--green)}\\n','')
    for state,color in [('returned','green'),('waiting','amber'),('expired','muted')]:
        s=edit(s,f'    .activity-state[data-return-state={state}],.activity-details .pla-clf-metric[data-pla-return-state={state}]{{color:var(--{color})}}\\n','')
    return s


def expected():
    if sha(PARENT / MANIFEST) != PIN:
        raise ValueError('Parent source manifest changed')
    meta=json.loads((PARENT/MANIFEST).read_text(encoding='utf-8'))
    if parent.check(PARENT)!=meta:
        raise ValueError('Parent source lineage mismatch')
    transforms={'content.js':content,'pla-view.js':view}
    return meta,{n:fn((PARENT/'extension'/n).read_text(encoding='utf-8')).encode('utf-8') for n,fn in transforms.items()}


def check(root):
    meta,data=expected()
    ext=root/'extension'
    before,after=meta['extension_sha256'],inventory(ext)
    if before.keys()!=after.keys() or delta(before,after)!=FILES or any((ext/n).read_bytes()!=b for n,b in data.items()):
        raise ValueError('Unexpected display-only source delta')
    for n in FILES: subprocess.run(['node','--check',str(ext/n)],check=True)
    return dict(status='SOURCE_VERIFIED_NOT_INSTALLED',parent_source_manifest_sha256=PIN,
                pair_protocol=meta['pair_protocol'],parent_engine_sha256=meta['parent_engine_sha256'],
                upstream_commits=meta['upstream_commits'],changed_files=sorted(FILES),extension_sha256=after,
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
        with tempfile.TemporaryDirectory(prefix='pla-call-time-',dir=BUILD) as tmp:
            root=Path(tmp)/'source'
            shutil.copytree(PARENT/'extension',root/'extension')
            for n,b in data.items(): (root/'extension'/n).write_bytes(b)
            meta=check(root)
            test(root)
            (root/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
            root.rename(TARGET)
    print('SOURCE_VERIFIED_NOT_INSTALLED',TARGET,sha(TARGET/MANIFEST),flush=True)


if __name__=='__main__': main()
