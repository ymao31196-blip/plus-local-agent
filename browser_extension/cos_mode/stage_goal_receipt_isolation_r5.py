"""Pinned V7 -> V8 isolation of optional receipt projection; no new page access."""
from __future__ import annotations
import argparse
import json
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha
from stage_mode_delivery_r5 import inventory, delta
from verify_mode_ui_delivery import verify
import stage_goal_observer_delivery_r5 as v7

HERE = Path(__file__).resolve().parent
PARENT_NAME = 'cos-mode-r5-observer-delivery-v7'
PIN = 'e937d7fe92d5b5e2623c158110f5a279f82b484e5a35d1dd55b8d7187d9e76a9'
FIBER_PIN = '4757c40749887aedce6fd8e544a1b629d4662f7b1556334777a6033a4e41df8d'
CONTENT_PIN = 'e7b3915a8f7f556cd94d41039f1f7e16812d63a1dd9ff73288d48f2443f0e395'
FILES = ('extension/fiber.js', 'extension/content.js')
SOURCES = ('stage_goal_receipt_isolation_r5.py', 'test_goal_receipt_isolation_r5.cjs')

def patch_fiber(s):
    s = edit(s, 'displaySources = new Map()) {\n    if (conversation.conflict)', 'displaySources = new Map(), readStats = null) {\n    if (conversation.conflict)')
    s = edit(s, '''    const receiptMembership=new Set([...selected,...currentPath]);
    const displayProof=plaDisplayReceiptEvidence(displayCalls,displaySources,receiptMembership,messageAt);
    for (const call of displayCalls) {
      const proof=displayProof.get(call.messageId);
      if (!proof) continue;
      call.answered=call.answered||proof.answered;
      call.createTime=proof.createTime??call.createTime;
      if (proof.answered) call.returnedTime=proof.returnedTime;
    }''', '''    // Optional UI projection must never discard the verified legacy metadata.
    // Compute atomically: on any error preserve only the original native evidence.
    try {
      const receiptMembership=new Set([...selected,...currentPath]);
      const displayProof=plaDisplayReceiptEvidence(displayCalls,displaySources,receiptMembership,messageAt);
      const projected=displayCalls.map(call => {
        const proof=displayProof.get(call.messageId);
        if (!proof) return call;
        return {...call, answered:call.answered||proof.answered,
          createTime:proof.createTime??call.createTime,
          ...(proof.answered ? {returnedTime:proof.returnedTime} : {})};
      });
      displayCalls.splice(0,displayCalls.length,...projected);
    } catch {
      if (readStats) readStats.displayErrors++;
    }''')
    s = edit(s, 'function turnsOf(scanToken) {','function turnsOf(scanToken, readStats) {')
    s = edit(s, '''    } catch {
      return out;
    }
    // A descriptor index''','''    } catch {
      readStats.sectionQueryErrors++;
      return out;
    }
    readStats.sections=sections.length;
    // A descriptor index''')
    s = edit(s,'    const responseBudget = { remaining: MAX_RESPONSE_TEXT };\n    for (const at of [...selected]', '    readStats.selected=selected.size;\n    const responseBudget = { remaining: MAX_RESPONSE_TEXT };\n    for (const at of [...selected]')
    s = edit(s, '''        if (!fiber) continue;
        const shell = section.matches?.(SHELL_TURN) ? shellTurnSource(fiber, section, group.turnId) : null;
        if (section.matches?.(SHELL_TURN) && !shell) continue;''','''        if (!fiber) { readStats.missingFiber++; continue; }
        const shell = section.matches?.(SHELL_TURN) ? shellTurnSource(fiber, section, group.turnId) : null;
        if (section.matches?.(SHELL_TURN) && !shell) { readStats.missingShell++; continue; }''')
    s = edit(s, '''        const displaySources = new Map();
        const displayCalls = shell ? viewCallsOf(fiber,true,shell.entry.turn,displaySources) : viewTurn ? viewCallsOf(fiber,true,viewTurn) : callsOf(messages,codeReceipts,true);''','''        const displaySources = new Map();
        let displayCalls = [];
        try {
          displayCalls = shell ? viewCallsOf(fiber,true,shell.entry.turn,displaySources) : viewTurn ? viewCallsOf(fiber,true,viewTurn) : callsOf(messages,codeReceipts,true);
        } catch {
          // Absence of optional display evidence cannot grant a receipt or veto a real final.
          displaySources.clear();
          readStats.displayErrors++;
        }''')
    s = edit(s,'shellRequestMetadata(fiber, queries, shell, conversation, shellSightings, displayCalls, displaySources) : messages;', 'shellRequestMetadata(fiber, queries, shell, conversation, shellSightings, displayCalls, displaySources, readStats) : messages;')
    s = edit(s,'generatedImages.length === 0 && !endMessageId && trace.length === 0\n        ) continue;', 'generatedImages.length === 0 && !endMessageId && trace.length === 0\n        ) { readStats.noEvidence++; continue; }')
    s = edit(s,'''        // One unreadable turn must not cost the others their evidence.
        entry = null;''','''        // Core evidence still fails closed. Only bounded, aggregate reasons leave the helper.
        readStats.coreErrors++;
        entry = null;''')
    s = edit(s,'    let turns = [];\n    let scanOk = true;', '''    let turns = [];
    const readStats={sections:0,selected:0,missingFiber:0,missingShell:0,
      sectionQueryErrors:0,coreErrors:0,displayErrors:0,noEvidence:0};
    let scanOk = true;''')
    s = edit(s,'      turns = turnsOf(scanToken);','      turns = turnsOf(scanToken, readStats);')
    s = edit(s,'post({ source: REPLY, nonce, scanToken, v: VERSION, scanOk, rows, turns }, location.origin);','post({ source: REPLY, nonce, scanToken, v: VERSION, scanOk, rows, turns, readStats }, location.origin);')
    return s

def patch_content(s):
    # Display decoder can fail independently without weakening any validated core data.
    start=s.index('  function readPlaDisplayCalls(raw) {')
    end=s.index('  function plaToolPage(here)',start)
    old=s[start:end]
    body=old.splitlines()[1:-1]
    new='  function readPlaDisplayCalls(raw) {\n    try {\n'+'\n'.join('  '+line for line in body)+'\n    } catch { return []; }\n  }\n'
    s=edit(s, old, new)
    # Aggregate diagnostic only, field-rebuilt and never used for authority.
    s=edit(s, '    pulledAt: 0,\n    lastError: null,','    pulledAt: 0,\n    pageRead: null,\n    lastError: null,')
    s=edit(s, '''        if (data.scanOk !== true) return finish(null);
        const turns = [];''','''        if (data.scanOk !== true) return finish(null);
        const readStats = {};
        for (const key of ['sections','selected','missingFiber','missingShell',
          'sectionQueryErrors','coreErrors','displayErrors','noEvidence']) {
          const value = data.readStats?.[key];
          if (Number.isSafeInteger(value) && value >= 0 && value <= 1000000) readStats[key] = value;
        }
        const turns = [];''')
    s=edit(s, 'finish({ rows: new Map(), turns, scanToken: data.scanToken });','finish({ rows: new Map(), turns, scanToken: data.scanToken, readStats });')
    s=edit(s, 'finish({ rows, turns, scanToken: data.scanToken });','finish({ rows, turns, scanToken: data.scanToken, readStats });')
    s=edit(s, '        scanToken: answer.scanToken,\n        turns: answer.turns.filter', '        scanToken: answer.scanToken,\n        readStats: answer.readStats,\n        turns: answer.turns.filter')
    s=edit(s, '    const readableScan = fiberTurns.size > 0;', '''    const readableScan = fiberTurns.size > 0;
    // Popup diagnostics only; never a completion or ownership signal.
    observed.pageRead = {...answer.readStats, accepted:fiberTurns.size};''')
    return s

def expected(lineage):
    parent=lineage.resolve(strict=True)/PARENT_NAME
    if sha(parent/MANIFEST) != PIN or sha(parent/FILES[0]) != FIBER_PIN or sha(parent/FILES[1]) != CONTENT_PIN:
        raise ValueError('V7 pin mismatch')
    # The complete V7 manifest is independently pinned; all inherited files
    # will be rehashed in the V8 resource by verify(). Rewalking every ancestral
    # installation here would repeat identical inventory checks without adding proof.
    if sha(lineage/v7.V6/MANIFEST) != v7.observer.PIN:
        raise ValueError('V6 lineage pin mismatch')
    outputs={FILES[0]:patch_fiber((parent/FILES[0]).read_text(encoding='utf-8')).encode(),
             FILES[1]:patch_content((parent/FILES[1]).read_text(encoding='utf-8')).encode()}
    meta=json.loads((parent/MANIFEST).read_text(encoding='utf-8'))
    for name,content in outputs.items():
        digest=hashlib.sha256(content).hexdigest()
        meta['packaged_files_sha256'][name]=digest
        meta['extension_sha256'][Path(name).name]=digest
    meta.update(status='portable_r5_receipt_isolation_not_installed',
        r5_goal_receipt_isolation=1, r5_goal_receipt_isolation_parent_manifest_sha256=PIN,
        r5_goal_receipt_isolation_changed_files=list(FILES),
        r5_goal_receipt_isolation_sources_sha256={n:sha(HERE/n) for n in SOURCES})
    return parent, outputs, meta

def verify_delivery(resource,lineage,*,tests=True):
    parent,outputs,meta=expected(lineage)
    if json.loads((resource/MANIFEST).read_text(encoding='utf-8'))!=meta:
        raise ValueError('V8 manifest mismatch')
    if any((resource/name).read_bytes()!=content for name,content in outputs.items()):
        raise ValueError('V8 transform mismatch')
    if delta(meta['packaged_files_sha256'],json.loads((parent/MANIFEST).read_text(encoding='utf-8'))['packaged_files_sha256'])!=set(FILES):
        raise ValueError('Unexpected V8 delta')
    verify(resource,resource,check_shared_source=True)
    if tests:
        for name in FILES: subprocess.run(['node','--check',str(resource/name)],check=True)
        subprocess.run(['node',str(HERE/SOURCES[1]),str(resource),str(parent)],check=True,timeout=120)
        subprocess.run(['node',str(HERE/'test_goal_observer_lifecycle_r5.cjs'),str(resource),str(lineage/v7.V6)],check=True)
        subprocess.run(['node',str(HERE/'test_goal_retry_guard_r5.cjs'),str(resource)],check=True)
    print('R5_V8_RECEIPT_ISOLATION_PASS',sha(resource/MANIFEST),flush=True)

def stage(output):
    output=output.resolve()
    if output.parent!=BUILD.resolve() or output.exists(): raise ValueError('Require fresh child of build')
    parent,outputs,meta=expected(BUILD)
    with tempfile.TemporaryDirectory(prefix='pla-v8-',dir=BUILD) as tmp:
        child=Path(tmp)/'resource'
        shutil.copytree(parent,child)
        for name,content in outputs.items(): (child/name).write_bytes(content)
        (child/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
        verify_delivery(child,BUILD)
        child.rename(output)
    print(json.dumps({'candidate':str(output),'manifest_sha256':sha(output/MANIFEST),'files':len(meta['packaged_files_sha256']),'status':'VERIFIED_NOT_INSTALLED'}))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--output',type=Path);g.add_argument('--verify-resource',type=Path)
    p.add_argument('--lineage-root',type=Path)
    a=p.parse_args()
    if a.verify_resource: verify_delivery(a.verify_resource.resolve(),a.lineage_root or a.verify_resource.resolve().parent)
    else: stage(a.output)

