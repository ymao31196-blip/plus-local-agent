"""R5 tool-return display overlay and independent candidate. Guard V3 remains immutable.

--validate copies only the four pinned JS sources to an isolated temporary
directory, syntax-checks them, and runs the focused offline source/UI fixture.
No installer, running extension, engine, session ownership or Finish path changed.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
PARENT = HERE.parent / 'build' / 'cos-mode-r5-delivery-guard-v3'
PARENT_PIN='0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802'
RECEIPT_SOURCES={
    'pla_tool_receipt_evidence_r5.js','pla_tool_receipt_state_r5.js',
    'pla_tool_receipt_clock_r5.js','pla_tool_receipt_restore_r5.js',
    'stage_tool_receipt_r5.py','test_tool_receipt_r5.cjs',
    'test_tool_receipt_clock_r5.cjs','test_mode_status_r5.cjs',
}
PINS = {
    'fiber.js': 'e538b019b4d3971ec89b11b4aa997665e1ca9dc9e9729f90fd4ca66a18cc5f22',
    'content.js': 'd4b8458ccc70e8feac1cdf4872e051480ce94a64317c5cf8a78e7ba8507f01b8',
    'pla-view.js': '7e670109772ab24379f76c45705fa1f232d0ccdab711f6dabbbc25de9d513cc2',
    'background.js': '2604f2a21f7e25120e5bd5caecfc1396ae2bb71391a060cb7fddb2343508a236',
}

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Expected exactly one source anchor: {old[:180]!r}')
    return text.replace(old, new, 1)

def patch_fiber(text):
    text = replace(text, 'const VERSION = 23;', 'const VERSION = 24;')
    helper = (HERE/'pla_tool_receipt_evidence_r5.js').read_text(encoding='utf-8')
    text = replace(text, '  function shellRequestMetadata(fiber, queries, shell, conversation, sightings = []) {',
        helper+'  function shellRequestMetadata(fiber, queries, shell, conversation, sightings = [], displayCalls = [], displaySources = new Map()) {')
    text = replace(text, '    return out;\n  }\n  /** Public shell titles/preambles have no ids of their own.',
        '''    // This adds only evidence to the separate display projection; legacy
    // request identities, recorder, Finish and mode gates remain unchanged.
    const displayProof=plaDisplayReceiptEvidence(displayCalls,displaySources,selected,messageAt);
    for (const call of displayCalls) {
      const proof=displayProof.get(call.messageId);
      if (!proof) continue;
      call.answered=call.answered||proof.answered;
      call.createTime=proof.createTime??call.createTime;
      if (proof.answered) call.returnedTime=proof.returnedTime;
    }
    return out;
  }
  /** Public shell titles/preambles have no ids of their own.''')
    text = replace(text, 'function viewCallsOf(fiber, display = false, explicitTurn = null) {',
        'function viewCallsOf(fiber, display = false, explicitTurn = null, displaySources = null) {')
    text = replace(text, '''        const source = display ? plaDisplaySource(app) : null;
        if (!app || !(display ? source : ownServerName(app)) || !tool || !id) continue;
        if (seen.has(id)) duplicated.add(id);''',
        '''        const source = display ? plaDisplaySource(app) : null;
        if (!app || !(display ? source : ownServerName(app)) || !tool || !id) continue;
        if (display && displaySources) displaySources.set(id,{id:str(item.widgetStateSource?.messageId),source,tool});
        if (seen.has(id)) duplicated.add(id);''')
    text = replace(text, '    visit(turn.items);\n    const kept = duplicated.size ? out.filter(call => !duplicated.has(call.messageId)) : out;',
        '    visit(turn.items);\n    if (duplicated.size && displaySources) displaySources.clear();\n    const kept = duplicated.size ? out.filter(call => !duplicated.has(call.messageId)) : out;')
    text = replace(text, '        const displayCalls = shell ? viewCallsOf(fiber,true,shell.entry.turn) : viewTurn ? viewCallsOf(fiber,true,viewTurn) : callsOf(messages,codeReceipts,true);',
        '        const displaySources = new Map();\n        const displayCalls = shell ? viewCallsOf(fiber,true,shell.entry.turn,displaySources) : viewTurn ? viewCallsOf(fiber,true,viewTurn) : callsOf(messages,codeReceipts,true);')
    text = replace(text, 'const metadata = shell ? shellRequestMetadata(fiber, queries, shell, conversation, shellSightings) : messages;',
        'const metadata = shell ? shellRequestMetadata(fiber, queries, shell, conversation, shellSightings, displayCalls, displaySources) : messages;')
    # Preserve legacy result-pairing semantics; only attach the exact result's timestamp
    # to the already-confirmed display call.
    text = replace(text, '    const answered = new Set();\n    const resultParents = resultParentsOf(messages, display);',
        '    const answered = new Set(), returnedTimes = new Map();\n    const resultParents = resultParentsOf(messages, display);')
    text = replace(text, '      if (parent) answered.add(parent);\n    }\n\n    const duplicated',
        '''      if (parent) {
        answered.add(parent);
        if (display && message.author?.role==='tool' && message.author.name==='api_tool.call_tool' &&
            message.status==='finished_successfully') returnedTimes.set(parent,num(message.create_time));
      }
    }

    const duplicated''')
    text = replace(text, '        answered: hasResult,\n        // ChatGPT',
        '        answered: hasResult,\n        ...(display && hasResult ? {returnedTime: completed ? completed.createTime : returnedTimes.get(id)??null} : {}),\n        // ChatGPT')
    # A completed invocation/turn is not a returned response. This applies
    # only to display calls; legacy recorder/Goal/Finish logic is unchanged.
    text = replace(text, "answered: display ? item.completed === true : turn.status === 'complete',",
        "answered: display ? false : turn.status === 'complete',")
    text = replace(text, 'const answered = new Set(), returnedTimes = new Map();',
        'const answered = new Set(), returnedTimes = new Map(), returnCounts = new Map();')
    text = replace(text, '''      const parent = resultParents.get(message);
      if (parent) {
        answered.add(parent);''',
        '''      if (display && !plaDisplayTerminalResult(message)) continue;
      const parent = resultParents.get(message);
      if (parent) {
        if (display) returnCounts.set(parent,(returnCounts.get(parent)||0)+1);
        answered.add(parent);''')
    text = replace(text, 'const completed = request ? null : completedCallOf(messages[at], display);',
        'const completed = request || (display&&!plaDisplayTerminalResult(messages[at])) ? null : completedCallOf(messages[at], display);')
    text = replace(text, 'const hasResult = display ? Boolean(completed) || answered.has(id) : codeReceipts.has(id) ? codeReceipts.get(id) : Boolean(completed) || answered.has(id);',
        'const hasResult = display ? (Boolean(completed) || (answered.has(id)&&returnCounts.get(id)===1))&&(!codeReceipts.has(id)||codeReceipts.get(id)===true) : codeReceipts.has(id) ? codeReceipts.get(id) : Boolean(completed) || answered.has(id);')
    return text

def patch_background(text):
    worker=(HERE/'pla_tool_receipt_clock_r5.js').read_text(encoding='utf-8')
    text=replace(text,'chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {',
        worker+'''
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if(message?.type==='pla-receipt-clock-v1'){
    plaReceiptClockMessage(message,sender).then(sendResponse,()=>sendResponse({ok:false}));
    return true;
  }''')
    return text

def patch_content(text):
    text = replace(text, 'const FIBER_VERSION = 23;', 'const FIBER_VERSION = 24;')
    helper = (HERE/'pla_tool_receipt_state_r5.js').read_text(encoding='utf-8')+(HERE/'pla_tool_receipt_restore_r5.js').read_text(encoding='utf-8')
    text = replace(text, '  function readPlaDisplayCalls(raw) {', helper+'  function readPlaDisplayCalls(raw) {')
    text = replace(text, 'answered:call.answered===true,createTime:Number.isFinite(call.createTime)?call.createTime:null});',
        'answered:call.answered===true,createTime:Number.isFinite(call.createTime)?call.createTime:null,\n        returnedTime:Number.isFinite(call.returnedTime)?call.returnedTime:null});')
    text = replace(text, 'merged.set(call.messageId,old?{...call,answered:old.answered||call.answered,createTime:call.createTime??old.createTime}:call);',
        'merged.set(call.messageId,plaMergeReceipt(old,call));')
    text = replace(text, '''    const {source,tool,answered,createTime}=calls[calls.length-1];
    return {count:calls.length,counts:{pla:calls.filter(c=>c.source==='pla').length,cos:calls.filter(c=>c.source==='cos').length},
      latest:{source,tool,answered,createTime}};''',
        '''    const now=Date.now(), last=calls[calls.length-1];
    const {source,tool,answered,createTime}=last;
    const pending=calls.map(c=>plaReceiptPresentation(c,now).deadline).filter(Number.isFinite);
    return {count:calls.length,counts:{pla:calls.filter(c=>c.source==='pla').length,cos:calls.filter(c=>c.source==='cos').length},
      nextDeadline:pending.length?Math.min(...pending):null,
      latest:{source,tool,answered,createTime,...plaReceiptPresentation(last,now)}};''')
    text = replace(text, '''      const entries=plaToolSnapshot.calls.map((call,i)=>({
        kind:'tool_call',seq:i+1,callId:'pla-display:'+call.messageId,tool:call.tool,
        summary:{kind:'other',title:(call.source==='pla'?'PLA':'CoS')+' · '+call.tool,metric:call.answered?'已回传':'未确认回传'},
        displayOutcome:{label:call.answered?'已回传（执行结果以工具实际返回为准）':'尚无已确认的返回'},
        time:call.createTime===null?0:call.createTime*(call.createTime<1e12?1000:1)
      }));''',
        '''      const now=Date.now();
      const entries=plaToolSnapshot.calls.map((call,i)=>{
        const receipt=plaReceiptPresentation(call,now);
        return {
          kind:'tool_call',seq:i+1,callId:'pla-display:'+call.messageId,tool:call.tool,
          summary:{kind:'other',title:(call.source==='pla'?'PLA':'CoS')+' · '+call.tool,metric:receipt.label+' · '+receipt.timeLabel},
          displayOutcome:{label:receipt.label+' · '+receipt.timeKind+' '+receipt.timeLabel+
            (receipt.state==='returned'?'（仅确认回传，执行结果以工具实际返回为准）':'')},
          time:call.createTime??0
        };
      });''')
    text = replace(text, '        renderStreamChunk(body,entries,record,rows,groups);\n        for(const k of record.rows.keys())',
        '''        renderStreamChunk(body,entries,record,rows,groups);
        for(const node of body.querySelectorAll('.clf-metric')){
          const label=node.textContent||'';
          if(label.startsWith('✓ 回传成功'))node.dataset.plaReturnState='returned';
          else if(label.startsWith('◷ 等待回传'))node.dataset.plaReturnState='waiting';
          else if(label.startsWith('未确认回传'))node.dataset.plaReturnState='expired';
          else delete node.dataset.plaReturnState;
        }
        for(const k of record.rows.keys())''')
    text=replace(text, '    plaToolSnapshot = {here:null,calls:[]};',
        '    plaToolSnapshot = {here:null,calls:[]};\n    plaReceiptClockFlight=null;')
    text=replace(text, '      plaToolSnapshot={here,calls:[...history.filter(c=>c.messageId!==chosen),selected].slice(-FIBER_MAX_CALLS)};',
        '      plaToolSnapshot={here,calls:[...history.filter(c=>c.messageId!==chosen),selected].slice(-FIBER_MAX_CALLS)};\n      restorePlaReceiptClocks(here);')
    text=replace(text,'globalThis.PLA_COS_TOOL_STATUS=Object.freeze({read:readPlaToolStatus,render:renderPlaToolStatus});',
        'globalThis.PLA_COS_TOOL_STATUS=Object.freeze({read:readPlaToolStatus,render:renderPlaToolStatus,onClockChange:fn=>{plaReceiptClockNotify=typeof fn==="function"?fn:null;}});')
    return text

def patch_view(text):
    css = '''
    .activity-state[data-return-state=returned],.activity-details .clf-metric[data-pla-return-state=returned]{color:var(--green)}
    .activity-state[data-return-state=waiting],.activity-details .clf-metric[data-pla-return-state=waiting]{color:var(--amber)}
    .activity-state[data-return-state=expired],.activity-details .clf-metric[data-pla-return-state=expired]{color:var(--muted)}
    .activity-state{font-variant-numeric:tabular-nums}
    @container(max-width:360px){.activity-summary .activity-state{white-space:normal;max-width:100%;overflow-wrap:anywhere}}
    '''
    import json
    text = replace(text, '  const button = document.createElement("button");',
        '  style.textContent += '+json.dumps(css,ensure_ascii=False)+';\n  const button = document.createElement("button");')
    text = replace(text, '  function resetToolStatus(){',
        '''  let plaReceiptTimer=null,plaReceiptTimerAt=null;
  function schedulePlaReceiptDeadline(deadline){
    if(plaReceiptTimerAt===deadline&&plaReceiptTimer!==null)return;
    if(plaReceiptTimer!==null)clearTimeout(plaReceiptTimer);
    plaReceiptTimer=null;plaReceiptTimerAt=null;
    if(!Number.isFinite(deadline))return;
    plaReceiptTimerAt=deadline;
    plaReceiptTimer=setTimeout(()=>{
      plaReceiptTimer=null;plaReceiptTimerAt=null;
      if(active&&activityRoute===routeId(location.pathname))renderToolStatus();
    },Math.max(1,deadline-Date.now()));
  }
  function resetToolStatus(){
    schedulePlaReceiptDeadline(null);''')
    text = replace(text, '    activityState.removeAttribute("data-returned");\n    activityToggle.title=',
        '    activityState.removeAttribute("data-returned");activityState.removeAttribute("data-return-state");\n    activityToggle.title=')
    text = replace(text, '    if(activityRoute!==here){resetToolStatus();activityRoute=here;}\n    const stage=',
        '    if(activityRoute!==here){resetToolStatus();activityRoute=here;}\n    schedulePlaReceiptDeadline(data?.nextDeadline??null);\n    const stage=')
    text = replace(text, '      activitySignature=signature;activityState.removeAttribute("data-returned");',
        '      activitySignature=signature;activityState.removeAttribute("data-returned");activityState.removeAttribute("data-return-state");activityState.removeAttribute("title");')
    text = replace(text, '        activityState.textContent=call.answered?"已回传":"未确认回传";activityState.dataset.returned=String(call.answered);',
        '''        activityState.textContent=call.label+' · '+call.timeLabel;
        activityState.dataset.returned=String(call.answered);
        activityState.dataset.returnState=call.state;
        activityState.title=call.timeKind+' '+call.timeLabel+(call.answered?'（仅确认回传）':'');''')
    text=replace(text,'  activityToggle.addEventListener("click",event=>{',
        '  globalThis.PLA_COS_TOOL_STATUS?.onClockChange(()=>{if(active)renderToolStatus();});\n  activityToggle.addEventListener("click",event=>{')
    return text

def stage_sources(parent, output):
    src=parent/'extension'
    if output.exists():
        raise ValueError('Use a fresh isolated source directory')
    for name,pin in PINS.items():
        if sha(src/name)!=pin:
            raise ValueError('Guard V3 source drift: '+name)
    output.mkdir()
    for name,patch in [('fiber.js',patch_fiber),('content.js',patch_content),('pla-view.js',patch_view),('background.js',patch_background)]:
        (output/name).write_text(patch((src/name).read_text(encoding='utf-8')),encoding='utf-8',newline='\n')
    if any(sha(src/name)!=pin for name,pin in PINS.items()):
        raise ValueError('Guard V3 mutated during source validation')

def validate(parent):
    with tempfile.TemporaryDirectory(prefix='pla-r5-return-source-') as td:
        stage=Path(td)
        stage_sources(parent,stage/'extension')
        for name in PINS:
            subprocess.run(['node','--check',str(stage/'extension'/name)],check=True)
        subprocess.run(['node',str(HERE/'test_tool_receipt_r5.cjs'),str(stage)],check=True)
        if any(sha(parent/'extension'/name)!=pin for name,pin in PINS.items()):
            raise ValueError('Guard V3 changed during test')
    print('PASS four pinned source overlays, syntax, receipt evidence and presentation fixtures; parent unchanged')

def converge(parent,output):
    # No installer build, no shared/generated resource replacement.
    from stage_mode_delivery_r5 import inventory, delta, MANIFEST
    from verify_mode_ui_delivery import verify as verify_ui
    parent,output=parent.resolve(),output.resolve()
    if output.exists() or output.parent!=(HERE.parent/'build').resolve() or output==parent:
        raise ValueError('Use a fresh independent candidate under browser_extension/build')
    if sha(parent/MANIFEST)!=PARENT_PIN:
        raise ValueError('Expected exact Guard V3 lineage')
    verify_ui(parent,parent,check_shared_source=True)
    meta=json.loads((parent/MANIFEST).read_text(encoding='utf-8'))
    if meta.get('r5_pair_protocol')!=16 or meta.get('r5_finish_receipt_gate')!=1 or meta.get('r5_tool_receipt_display'):
        raise ValueError('Invalid Guard V3 parent')
    sources={name:sha(HERE/name) for name in sorted(RECEIPT_SOURCES)}
    changed={'extension/'+name for name in PINS}
    with tempfile.TemporaryDirectory(prefix='pla-r5-returns-',dir=output.parent) as tmp:
        resource=Path(tmp)/'resource'
        shutil.copytree(parent,resource)
        staged=Path(tmp)/'patched'
        stage_sources(parent,staged)
        for name in PINS:
            shutil.copy2(staged/name,resource/'extension'/name)
            subprocess.run(['node','--check',str(resource/'extension'/name)],check=True)
        hashes=inventory(resource);del hashes[MANIFEST]
        if delta(hashes,meta['packaged_files_sha256'])!=changed:
            raise ValueError('Unexpected receipt overlay inventory delta')
        meta.update(status='portable_r5_tool_receipt_candidate_not_installed',
            r5_tool_receipt_display=1,r5_tool_receipt_parent_manifest_sha256=PARENT_PIN,
            r5_tool_receipt_source_sha256=sources,
            r5_changed_files=sorted(set(meta['r5_changed_files'])|changed),
            extension_sha256=inventory(resource/'extension'),packaged_files_sha256=hashes)
        (resource/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
        check=verify_ui(resource,resource,check_shared_source=True)
        if sha(parent/MANIFEST)!=PARENT_PIN or any(sha(HERE/name)!=digest for name,digest in sources.items()):
            raise ValueError('Source or parent drift during candidate assembly')
        verify_ui(parent,parent)
        resource.rename(output)
    print(json.dumps({'resource':str(output),'metadata_sha256':sha(output/MANIFEST),
                      'files_verified':check['files_verified'],'changed':sorted(changed),
                      'parent_manifest_sha256':PARENT_PIN},ensure_ascii=False))


def resume_staged(parent,staging,output):
    from stage_mode_delivery_r5 import inventory,delta,MANIFEST
    from verify_mode_ui_delivery import verify as verify_ui
    parent,staging,output=parent.resolve(),staging.resolve(),output.resolve()
    build=(HERE.parent/'build').resolve()
    if staging.parent!=build or not staging.name.startswith('pla-r5-returns-') or output.parent!=build or output.exists():
        raise ValueError('Expected owned interrupted staging directory and new candidate name')
    resource=staging/'resource'
    if resource.resolve()!=resource or sha(parent/MANIFEST)!=PARENT_PIN or sha(resource/MANIFEST)!=PARENT_PIN:
        raise ValueError('Staging no longer has exact Guard V3 parent manifest')
    verify_ui(parent,parent,check_shared_source=True,source_only=True)
    meta=json.loads((parent/MANIFEST).read_text(encoding='utf-8'))
    sources={name:sha(HERE/name) for name in sorted(RECEIPT_SOURCES)}
    # Verify that the interrupted copy already contains exactly the current
    # source transformation. Reuse it, do not replay copy or prior operations.
    for name,patch in [('fiber.js',patch_fiber),('content.js',patch_content),('pla-view.js',patch_view),('background.js',patch_background)]:
        original=parent/'extension'/name
        expected=patch(original.read_text(encoding='utf-8')).encode('utf-8')
        if sha(original)!=PINS[name] or (resource/'extension'/name).read_bytes()!=expected:
            raise ValueError('Interrupted patch does not match current source: '+name)
        subprocess.run(['node','--check',str(resource/'extension'/name)],check=True)
    print('Resume: four exact patched sources verified; inventory started',flush=True)
    changed={'extension/'+name for name in PINS}
    hashes=inventory(resource);del hashes[MANIFEST]
    if delta(hashes,meta['packaged_files_sha256'])!=changed:
        raise ValueError('Interrupted resource inventory differs outside exact four files')
    meta.update(status='portable_r5_tool_receipt_candidate_not_installed',
        r5_tool_receipt_display=1,r5_tool_receipt_parent_manifest_sha256=PARENT_PIN,
        r5_tool_receipt_source_sha256=sources,
        r5_changed_files=sorted(set(meta['r5_changed_files'])|changed),
        extension_sha256=inventory(resource/'extension'),packaged_files_sha256=hashes)
    # No original resource is ever changed. Only the owned interrupted staging
    # manifest is replaced after the complete delta has been verified.
    (resource/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('Resume: exact inventory delta verified; production verifier started',flush=True)
    check=verify_ui(resource,resource,check_shared_source=True)
    if sha(parent/MANIFEST)!=PARENT_PIN or any(sha(HERE/name)!=digest for name,digest in sources.items()):
        raise ValueError('Source or parent drift')
    resource.rename(output)
    print(json.dumps({'resource':str(output),'metadata_sha256':sha(output/MANIFEST),
                      'files_verified':check['files_verified'],'changed':sorted(changed),
                      'parent_manifest_sha256':PARENT_PIN},ensure_ascii=False),flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent',type=Path,default=PARENT)
    actions=parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--validate',action='store_true')
    actions.add_argument('--output',type=Path)
    parser.add_argument('--resume-staging',type=Path)
    args=parser.parse_args()
    if args.validate:
        if args.resume_staging: parser.error('--resume-staging requires --output')
        validate(args.parent.resolve())
    elif args.resume_staging: resume_staged(args.parent,args.resume_staging,args.output)
    else: converge(args.parent,args.output)
