"""Independent R5 receipt-repair overlay; the installed unified V2 pair is immutable.

Only the display-only fiber.js transform changes. No production use, network,
browser control, or new page-reading path. The build must run the receipt gate.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import tempfile

from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha
from stage_mode_delivery_r5 import inventory, delta
from verify_mode_ui_delivery import verify

HERE = Path(__file__).resolve().parent
PARENT = BUILD / 'cos-mode-r5-human-pause-delivery-v2'
PIN = '61e0d23fb48adee7a182e5290fe73ce385d53bff82fa236848bb3ae10f65864f'
FIBER = 'extension/fiber.js'
FIBER_PIN = 'f4c6602217d30ddb08ed5c7e6a778340c65ec213dfc06259622ff28ec847be9a'
SOURCES = ('stage_tool_receipt_repair_r5.py', 'pla_tool_receipt_evidence_r5_v2.js',
           'test_tool_receipt_repair_r5.cjs')


def patch_fiber(text):
    old = (HERE/'pla_tool_receipt_evidence_r5.js').read_text(encoding='utf-8')
    new = (HERE/'pla_tool_receipt_evidence_r5_v2.js').read_text(encoding='utf-8')
    text = edit(text, old, new)
    # shellCurrentPath was already validated and already visited in the legacy
    # metadata loop. Reuse exactly those IDs; do not enumerate other branches.
    text = edit(text,
        '    for (const id of new Set([...ids, ...invocationIds, ...shellCurrentPath(live, entry)])) {',
        '    const currentPath = shellCurrentPath(live, entry);\n'
        '    for (const id of new Set([...ids, ...invocationIds, ...currentPath])) {')
    return edit(text,
        '    const displayProof=plaDisplayReceiptEvidence(displayCalls,displaySources,selected,messageAt);',
        '    const receiptMembership=new Set([...selected,...currentPath]);\n'
        '    const displayProof=plaDisplayReceiptEvidence(displayCalls,displaySources,receiptMembership,messageAt);')


def converge(parent, output):
    parent, output = parent.resolve(), output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or output == parent:
        raise ValueError('Use a new independent candidate directory')
    if sha(parent/MANIFEST) != PIN or sha(parent/FIBER) != FIBER_PIN:
        raise ValueError('Unexpected unified R5 parent')
    verify(parent,parent,check_shared_source=True)
    meta = json.loads((parent/MANIFEST).read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='pla-r5-receipt-repair-',dir=BUILD) as tmp:
        resource = Path(tmp)/'resource'
        shutil.copytree(parent,resource)
        f=resource/FIBER
        f.write_text(patch_fiber(f.read_text(encoding='utf-8')),encoding='utf-8',newline='\n')
        hashes=inventory(resource)
        del hashes[MANIFEST]
        if delta(hashes,meta['packaged_files_sha256'])!={FIBER}:
            raise ValueError('Unexpected repair delta')
        meta.update(status='portable_r5_receipt_repair_not_installed',
            r5_tool_receipt_repair=2,
            r5_tool_receipt_repair_parent_manifest_sha256=PIN,
            r5_tool_receipt_repair_parent_fiber_sha256=FIBER_PIN,
            r5_tool_receipt_repair_sources_sha256={n:sha(HERE/n) for n in SOURCES},
            extension_sha256=inventory(resource/'extension'),packaged_files_sha256=hashes)
        (resource/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
        verify(resource,resource,check_shared_source=True)
        if sha(parent/MANIFEST)!=PIN or sha(parent/FIBER)!=FIBER_PIN:
            raise ValueError('Parent drift')
        resource.rename(output)
    print(json.dumps({'candidate':str(output),'manifest_sha256':sha(output/MANIFEST),
                      'changed':[FIBER],'status':'PORTABLE_RESOURCE_VERIFIED'}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent',type=Path,default=PARENT)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    converge(args.parent,args.output)
