"""Stage the R5 PLA-only empty-chat and legacy CoS presentation fix.

The reviewed receipt-repair candidate remains immutable. This creates a new
portable candidate; it does not build, install, publish, or touch production.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha
from stage_mode_delivery_r5 import inventory, delta
from verify_mode_ui_delivery import verify

HERE = Path(__file__).resolve().parent
PARENT = BUILD / 'cos-mode-r5-human-pause-receipt-repair-v2'
PIN = '385c9b669a4314bf786de4478b351bb4f69741850281e19774fc682a9df1bb62'
CHANGES = {'extension/content.js', 'extension/overlay.css', 'extension/pla-view.js'}
SOURCES = ('stage_display_ownership_r5.py', 'test_display_ownership_r5.cjs',
           'verify_mode_ui_delivery.py')


def patch_view(source: str) -> str:
    source = edit(source,
        '  const modeRow=document.createElement("div");modeRow.className="mode-row";',
        '  const modeRow=document.createElement("div");modeRow.className="mode-row";modeRow.hidden=true;')
    source = edit(source,
        '    .mode-row{display:flex;align-items:center;flex-wrap:wrap;gap:5px 8px;padding:6px 0 8px;min-width:0;color:inherit}',
        '    .mode-row{display:flex;align-items:center;flex-wrap:wrap;gap:5px 8px;padding:6px 0 8px;min-width:0;color:inherit}\n    .mode-row[hidden]{display:none!important}')
    source = edit(source,
        '''  async function routeDigest(path) {
    return PlaSessionIdentity.digest(routeId(path));
  }
  function checkNavigation() {''',
        '''  async function routeDigest(path) {
    return PlaSessionIdentity.digest(routeId(path));
  }
  function syncModeVisibility() {
    const hasConversation = !!routeId(location.pathname);
    modeRow.hidden = !hasConversation;
    if (!hasConversation) modeView.cancelDialogs();
    return hasConversation;
  }
  function checkNavigation() {''')
    source = edit(source,
        '    resetToolStatus();nativeTaskClock.reset();modeMatched=false;modeView.render();',
        '    resetToolStatus();nativeTaskClock.reset();modeMatched=false;syncModeVisibility();modeView.render();')
    source = edit(source,
        '  function paint(){syncPlaTheme();modeView.render();if(!active||!valid())return;renderToolStatus();',
        '  function paint(){syncPlaTheme();syncModeVisibility();modeView.render();if(!active||!valid())return;renderToolStatus();')
    source = edit(source,
        '  async function refresh(){checkNavigation();if(!active||checking||document.hidden||modeView.snapshot().eligible===false)return;',
        '  async function refresh(){checkNavigation();if(!active||checking||document.hidden||!routeId(location.pathname)||modeView.snapshot().eligible===false)return;')
    return source


def patch_content(source: str) -> str:
    source = edit(source,
        '''  function removeStagePanel() {
    if (!stagePanel) return;
    stagePanel.root.remove();
    stagePanel = null;
  }''',
        '''  function removeStagePanel() {
    if (stagePanel) {
      stagePanel.root.remove();
      stagePanel = null;
    }
    // Remove stale CoS cards left by an earlier content-script instance too.
    for (const stale of document.querySelectorAll('[data-clf-stage]')) stale.remove();
  }''')
    start = '  function injectStage() {'
    end = '  async function retireUnsentCompaction'
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError('Unexpected legacy CoS stage injection anchors')
    first = source.index(start)
    last = source.index(end, first + len(start))
    if last <= first:
        raise ValueError('Legacy CoS stage function order changed')
    replacement = '''  /**
   * PLA owns the integrated presentation surface. CoS remains the execution
   * engine and exposes read-only stage state through PLA_COS_STAGE_STATUS.
   * Never mount the legacy grey card, including during startup races.
   */
  function injectStage() {
    removeStagePanel();
  }

'''
    return source[:first] + replacement + source[last:]


def patch_overlay(source: str) -> str:
    return edit(source, '.clf-stage {',
        '''/* The integrated PLA surface owns stage presentation. Fail closed before
   the cleanup callback runs, so a legacy CoS card cannot flash. */
[data-clf-stage] {
  display: none !important;
}

.clf-stage {''')


def converge(parent: Path, output: Path) -> dict:
    parent, output = parent.resolve(), output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or output == parent:
        raise ValueError('Use a new independent child of browser_extension/build')
    if sha(parent / MANIFEST) != PIN:
        raise ValueError('Unexpected R5 receipt-repair parent manifest')
    verify(parent, parent)
    meta = json.loads((parent / MANIFEST).read_text(encoding='utf-8'))
    if meta.get('ui_revision') != 'pla-ui-5' or meta.get('r5_tool_receipt_repair') != 2 or meta.get('r5_human_pause') != 2:
        raise ValueError('Parent does not contain the reviewed R5 repair and human-pause pair')

    with tempfile.TemporaryDirectory(prefix='pla-r5-display-ownership-', dir=BUILD) as temp:
        resource = Path(temp) / 'resource'
        shutil.copytree(parent, resource)
        transforms = {
            'extension/content.js': patch_content,
            'extension/overlay.css': patch_overlay,
            'extension/pla-view.js': patch_view,
        }
        for name, transform in transforms.items():
            file = resource / name
            if sha(file) != meta['packaged_files_sha256'].get(name):
                raise ValueError('Unexpected parent asset: ' + name)
            file.write_text(transform(file.read_text(encoding='utf-8')),
                            encoding='utf-8', newline='\n')
            if name.endswith('.js'):
                subprocess.run(['node', '--check', str(file)], check=True)

        hashes = inventory(resource)
        del hashes[MANIFEST]
        if delta(hashes, meta['packaged_files_sha256']) != CHANGES:
            raise ValueError('Unexpected display-ownership resource delta')

        meta.update(
            status='portable_r5_display_ownership_not_installed',
            r5_display_ownership=1,
            r5_display_ownership_parent_manifest_sha256=PIN,
            r5_display_ownership_changed_files=sorted(CHANGES),
            r5_display_ownership_sources_sha256={name: sha(HERE / name) for name in SOURCES},
            extension_sha256=inventory(resource / 'extension'),
            packaged_files_sha256=hashes,
        )
        (resource / MANIFEST).write_text(json.dumps(meta, indent=2) + '\n',
                                         encoding='utf-8', newline='\n')
        verify(resource, resource, check_shared_source=True)
        if sha(parent / MANIFEST) != PIN:
            raise ValueError('Immutable parent manifest changed during staging')
        resource.rename(output)

    result = {
        'candidate': str(output),
        'manifest_sha256': sha(output / MANIFEST),
        'changed': sorted(CHANGES),
        'status': 'PORTABLE_RESOURCE_VERIFIED_NOT_INSTALLED',
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent', type=Path, default=PARENT)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    converge(args.parent, args.output)
