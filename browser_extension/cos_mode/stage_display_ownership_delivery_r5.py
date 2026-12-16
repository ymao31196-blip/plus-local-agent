"""Stage and verify the V4 R5 display delivery; never modify the V3 candidate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_display_ownership_r5 import BUILD, MANIFEST, edit, sha, inventory, delta, verify

HERE = Path(__file__).resolve().parent
PARENT = BUILD / 'cos-mode-r5-display-ownership-v3'
PIN = '688db1d90b461e206370ebb535f76d2ff9a0a4d31780ae663321312eabb82817'
SOURCES = ('stage_display_ownership_delivery_r5.py', 'test_display_ownership_delivery_r5.cjs',
           'test_tool_receipt_display_r5.cjs')


def verify_delivery(resource: Path):
    meta = json.loads((resource / MANIFEST).read_text(encoding='utf-8'))
    if (meta.get('r5_display_ownership') != 1 or
            meta.get('r5_display_ownership_delivery') != 2 or
            meta.get('r5_display_ownership_delivery_parent_manifest_sha256') != PIN or
            meta.get('r5_display_ownership_delivery_changed_files') != ['extension/pla-view.js']):
        raise ValueError('Invalid R5 display delivery lineage')
    hashes = meta.get('r5_display_ownership_delivery_sources_sha256', {})
    if set(hashes) != set(SOURCES):
        raise ValueError('Incomplete display delivery source inventory')
    for name in SOURCES:
        if sha(HERE / name) != hashes[name]:
            raise ValueError('Display delivery source drift: ' + name)
    print('R5_DISPLAY_DELIVERY_SOURCE_PASS')


def converge(parent: Path, output: Path):
    parent, output = parent.resolve(), output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or output == parent:
        raise ValueError('Use a new independent child of browser_extension/build')
    if sha(parent / MANIFEST) != PIN:
        raise ValueError('Unexpected V3 display parent')
    verify(parent, parent, check_shared_source=True)
    meta = json.loads((parent / MANIFEST).read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='pla-r5-display-delivery-', dir=BUILD) as temp:
        resource = Path(temp) / 'resource'
        shutil.copytree(parent, resource)
        view = resource / 'extension/pla-view.js'
        if sha(view) != meta['packaged_files_sha256']['extension/pla-view.js']:
            raise ValueError('Unexpected parent view')
        source = view.read_text(encoding='utf-8')
        source = edit(source,
            'document.hidden||!routeId(location.pathname)||modeView.snapshot().eligible===false',
            'document.hidden||modeView.snapshot().eligible===false')
        source = edit(source,
            'const data=await chrome.runtime.sendMessage({op:"status",route,observeTools:true});',
            'const data=await chrome.runtime.sendMessage({op:"status",route,observeTools:!!route});')
        view.write_text(source, encoding='utf-8', newline='\n')
        subprocess.run(['node', '--check', str(view)], check=True)
        hashes = inventory(resource)
        del hashes[MANIFEST]
        if delta(hashes, meta['packaged_files_sha256']) != {'extension/pla-view.js'}:
            raise ValueError('Unexpected V4 delta')
        meta.update(
            status='portable_r5_display_ownership_delivery_not_installed',
            r5_display_ownership_delivery=2,
            r5_display_ownership_delivery_parent_manifest_sha256=PIN,
            r5_display_ownership_delivery_changed_files=['extension/pla-view.js'],
            r5_display_ownership_delivery_sources_sha256={n: sha(HERE / n) for n in SOURCES},
            extension_sha256=inventory(resource / 'extension'),
            packaged_files_sha256=hashes,
        )
        (resource / MANIFEST).write_text(json.dumps(meta, indent=2) + '\n', encoding='utf-8', newline='\n')
        verify(resource, resource, check_shared_source=True)
        verify_delivery(resource)
        if sha(parent / MANIFEST) != PIN:
            raise ValueError('V3 parent changed during staging')
        resource.rename(output)
    print(json.dumps({'candidate': str(output), 'manifest_sha256': sha(output / MANIFEST),
                      'status': 'PORTABLE_RESOURCE_VERIFIED_NOT_INSTALLED'}, indent=2))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--parent', type=Path, default=PARENT)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument('--output', type=Path)
    g.add_argument('--verify-resource', type=Path)
    a = p.parse_args()
    if a.verify_resource:
        verify_delivery(a.verify_resource)
    else:
        converge(a.parent, a.output)
