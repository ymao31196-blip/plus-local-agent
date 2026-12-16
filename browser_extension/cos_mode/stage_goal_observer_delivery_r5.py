"""Pin the approved V7 source overlay into an independent portable R5 pair.

Do not change old candidates or installed resources. Verification recomputes
both V6 and V7 transforms, checks full inventory and inherited source lineage.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

import stage_goal_retry_guard_r5 as guard
import stage_goal_observer_lifecycle_r5 as observer
import stage_page_isolation_r5 as isolation
from stage_goal_human_pause_r5 import BUILD, MANIFEST, sha
from stage_mode_delivery_r5 import inventory, delta
from verify_mode_ui_delivery import verify

HERE = Path(__file__).resolve().parent
V6 = 'cos-mode-r5-goal-retry-guard-v6'
V5 = 'cos-mode-r5-page-isolation-v5'
V4 = 'cos-mode-r5-display-ownership-v4'
SOURCE = 'cos-mode-r5-observer-lifecycle-v7-source'
SOURCES = ('stage_goal_observer_delivery_r5.py','stage_goal_observer_lifecycle_r5.py',
           'test_goal_observer_lifecycle_r5.cjs','test_goal_retry_guard_sidecar_r5.py')


def parents(lineage: Path):
    lineage = lineage.resolve(strict=True)
    v5, v6, v4 = lineage/V5, lineage/V6, lineage/V4
    if sha(v6/MANIFEST) != observer.PIN or sha(v5/MANIFEST) != guard.PIN or sha(v4/MANIFEST) != isolation.PIN:
        raise ValueError('V7 requires exact V4/V5/V6 lineage')
    guard.PARENT, isolation.PARENT, observer.PARENT = v5, v4, v6
    guard.verify_candidate(v6)
    expected_engine = guard.patch_engine((v5/'app/engine.cjs').read_text(encoding='utf-8')).encode('utf-8')
    if (v6/'app/engine.cjs').read_bytes() != expected_engine:
        raise ValueError('V6 engine differs from exact source transform')
    content, source_meta = observer.source_and_manifest()
    source = lineage/SOURCE
    if ((source/'extension/content.js').read_bytes() != content or
            json.loads((source/observer.SOURCE_MANIFEST).read_text(encoding='utf-8')) != source_meta):
        raise ValueError('V7 source artifact differs from exact source transform')
    parent_meta = json.loads((v6/MANIFEST).read_text(encoding='utf-8'))
    parent_meta['extension_sha256']['content.js'] = hashlib.sha256(content).hexdigest()
    parent_meta['packaged_files_sha256']['extension/content.js'] = parent_meta['extension_sha256']['content.js']
    parent_meta.update(status='portable_r5_observer_lifecycle_not_installed',
        r5_observer_lifecycle=1, r5_observer_lifecycle_parent_manifest_sha256=observer.PIN,
        r5_observer_lifecycle_source_manifest_sha256=sha(source/observer.SOURCE_MANIFEST),
        r5_observer_lifecycle_sources_sha256={n:sha(HERE/n) for n in SOURCES},
        r5_observer_lifecycle_changed_files=['extension/content.js'])
    return v6, content, parent_meta


def verify_delivery(resource: Path, lineage: Path, *, tests=True):
    v6, content, expected = parents(lineage)
    resource = resource.resolve(strict=True)
    if ((resource/'extension/content.js').read_bytes() != content or
            json.loads((resource/MANIFEST).read_text(encoding='utf-8')) != expected):
        raise ValueError('V7 exact content/manifest mismatch')
    verify(resource, resource, check_shared_source=True)
    if delta(expected['packaged_files_sha256'],json.loads((v6/MANIFEST).read_text(encoding='utf-8'))['packaged_files_sha256']) != {'extension/content.js'}:
        raise ValueError('Unexpected V7 delta')
    if tests:
        subprocess.run(['node','--check',str(resource/'extension/content.js')],check=True)
        subprocess.run(['node',str(HERE/'test_goal_observer_lifecycle_r5.cjs'),str(resource),str(v6)],check=True)
        subprocess.run(['node',str(HERE/'test_goal_retry_guard_r5.cjs'),str(resource)],check=True)
    print('R5_V7_SOURCE_LINEAGE_RESOURCE_PASS',sha(resource/MANIFEST),flush=True)


def stage(output: Path):
    output = output.resolve()
    if output.parent != BUILD.resolve() or output.exists():
        raise ValueError('Require a fresh child of browser_extension/build')
    v6, content, expected = parents(BUILD)
    with tempfile.TemporaryDirectory(prefix='pla-v7-delivery-',dir=BUILD) as tmp:
        child = Path(tmp)/'resource'
        shutil.copytree(v6,child)
        (child/'extension/content.js').write_bytes(content)
        hashes = inventory(child)
        del hashes[MANIFEST]
        if hashes != expected['packaged_files_sha256']:
            raise ValueError('V7 resource inventory mismatch')
        (child/MANIFEST).write_text(json.dumps(expected,indent=2)+'\n',encoding='utf-8',newline='\n')
        verify_delivery(child,BUILD)
        child.rename(output)
    print(json.dumps({'candidate':str(output),'manifest_sha256':sha(output/MANIFEST),
        'status':'PORTABLE_RESOURCE_VERIFIED_NOT_INSTALLED','files':len(expected['packaged_files_sha256'])},indent=2))


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--output',type=Path);g.add_argument('--verify-resource',type=Path)
    p.add_argument('--lineage-root',type=Path)
    a=p.parse_args()
    if a.verify_resource: verify_delivery(a.verify_resource,a.lineage_root or a.verify_resource.resolve().parent)
    else: stage(a.output)
