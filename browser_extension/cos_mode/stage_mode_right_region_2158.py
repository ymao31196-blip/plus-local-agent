"""Use one right-aligned region for all present and future mode-row controls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import HERE, BUILD, edit, sha
from stage_mode_delivery_r5 import inventory, delta
import stage_mode_right_controls_2158 as parent

PARENT = parent.TARGET
PIN = 'e24ff52a41eac5a5ba6423b5ccce90d3f393e6823404d1e80c8b00243733cdb2'
TARGET = BUILD / 'cos-mode-r5-shell-layout-2158-right-region-source'
MANIFEST = parent.MANIFEST
FILE = 'pla-view.js'
TEST = 'test_mode_right_region_2158.cjs'


def patch(s):
    s = edit(s, '''    /* Independent right-aligned group: hiding status or wrapping the mode row
       cannot move the timer/actions back to the left. Wrap within the group on
       very narrow composers and align every resulting line to the same edge. */''',
        '''    /* Mode selector belongs to the left; all status and action controls live
       in this right region. Its layout is independent of which children exist,
       are visible, or change text. Future controls must be children here. */''')
    s = edit(s, '    .mode-controls{display:flex;align-items:center;justify-content:flex-end;gap:5px 8px;flex:0 0 auto;min-width:0;max-width:100%;margin-inline-start:auto;flex-wrap:wrap;box-sizing:border-box}',
        '''    .mode-controls{display:flex;align-items:center;justify-content:flex-end;gap:5px 8px;flex:0 0 auto;min-width:0;max-width:100%;margin-inline-start:auto;flex-wrap:wrap;box-sizing:border-box}
    .mode-controls>*{box-sizing:border-box;min-inline-size:0;max-inline-size:100%;flex:0 1 auto;overflow-wrap:anywhere}
    .mode-controls>button{white-space:normal}''')
    return edit(s, '''  modeControls.append(taskTimer,modeAction,goalObjectiveButton);
  modeRow.append(span("mode-label","模式"),options,preview,modeControls);shell.append(monitorRow,activityDetails,modeRow);root.append(style,shell);''',
        '''  // Keep the entire right side in one layout region, including the state pill.
  modeControls.append(preview,taskTimer,modeAction,goalObjectiveButton);
  modeRow.append(span("mode-label","模式"),options,modeControls);shell.append(monitorRow,activityDetails,modeRow);root.append(style,shell);''')


def expected():
    if sha(PARENT / MANIFEST) != PIN:
        raise ValueError('Parent source manifest changed')
    meta = json.loads((PARENT / MANIFEST).read_text(encoding='utf-8'))
    if parent.check(PARENT) != meta:
        raise ValueError('Parent source lineage mismatch')
    return meta, patch((PARENT / 'extension' / FILE).read_text(encoding='utf-8')).encode('utf-8')


def check(root):
    meta, data = expected()
    ext = root / 'extension'
    before, after = meta['extension_sha256'], inventory(ext)
    if before.keys() != after.keys() or delta(before, after) != {FILE} or (ext / FILE).read_bytes() != data:
        raise ValueError('Unexpected right-region source delta')
    subprocess.run(['node', '--check', str(ext / FILE)], check=True)
    return dict(status='SOURCE_VERIFIED_NOT_INSTALLED', parent_source_manifest_sha256=PIN,
                pair_protocol=meta['pair_protocol'], parent_engine_sha256=meta['parent_engine_sha256'],
                upstream_commits=meta['upstream_commits'], changed_files=[FILE], extension_sha256=after,
                source_sha256={n: sha(HERE / n) for n in (Path(__file__).name, TEST)})


def test(root):
    subprocess.run(['node', str(HERE / TEST), str(root), str(PARENT)], check=True, timeout=120)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--verify-only', action='store_true')
    args = p.parse_args()
    if args.verify_only:
        if check(TARGET) != json.loads((TARGET / MANIFEST).read_text(encoding='utf-8')):
            raise ValueError('Source manifest mismatch')
        test(TARGET)
    else:
        if TARGET.exists():
            raise FileExistsError('Preserve existing candidate; use --verify-only')
        _, data = expected()
        with tempfile.TemporaryDirectory(prefix='pla-right-region-', dir=BUILD) as tmp:
            root = Path(tmp) / 'source'
            shutil.copytree(PARENT / 'extension', root / 'extension')
            (root / 'extension' / FILE).write_bytes(data)
            meta = check(root)
            test(root)
            (root / MANIFEST).write_text(json.dumps(meta, indent=2) + '\n', encoding='utf-8', newline='\n')
            root.rename(TARGET)
    print('SOURCE_VERIFIED_NOT_INSTALLED', TARGET, sha(TARGET / MANIFEST), flush=True)


if __name__ == '__main__':
    main()
