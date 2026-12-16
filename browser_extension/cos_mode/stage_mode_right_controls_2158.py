"""Keep the mode-row timer and actions flush right, on the accepted 2.1.58 source.

Presentation-only overlay. No scheduler, bridge, permission, or native page
changes. Retain the successful parent and create a separate extension candidate.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import HERE, BUILD, edit, sha
from stage_mode_delivery_r5 import inventory, delta
import stage_goal_shell_layout_2158_r5 as compatibility

PARENT = compatibility.TARGET
PIN = 'd35bd4fbc8cbc1efc8c19b0beaf7a47e6a2370cb39e973afad5693d66ef9adde'
TARGET = BUILD / 'cos-mode-r5-shell-layout-2158-right-controls-source'
MANIFEST = compatibility.SOURCE_MANIFEST
FILE = 'pla-view.js'
TEST = 'test_mode_right_controls_2158.cjs'


def patch(s):
    s = edit(s, '.mode-preview{margin-left:auto;border:', '.mode-preview{margin-left:0;border:')
    s = edit(s, '    .task-timer{flex:none;font-size:11px;',
        '''    /* Independent right-aligned group: hiding status or wrapping the mode row
       cannot move the timer/actions back to the left. Wrap within the group on
       very narrow composers and align every resulting line to the same edge. */
    .mode-controls{display:flex;align-items:center;justify-content:flex-end;gap:5px 8px;flex:0 0 auto;min-width:0;max-width:100%;margin-inline-start:auto;flex-wrap:wrap;box-sizing:border-box}
    .task-timer{flex:none;font-size:11px;''')
    s = edit(s, '.mode-preview{display:inline-flex;align-items:center;gap:5px;max-width:100%;',
                '.mode-preview{display:inline-flex;align-items:center;gap:5px;box-sizing:border-box;min-width:0;max-width:100%;')
    s = edit(s, '.mode-preview{margin-left:0;flex:0 1 auto}.task-timer{margin-left:auto}.mode-action{min-height:28px}',
                '.mode-preview{flex:0 1 auto}.mode-action{min-height:28px}')
    s = edit(s, ':host([data-layout=brief]) .mode-row{gap:3px 6px;padding:4px 0 6px}',
                ':host([data-layout=brief]) .mode-row{gap:3px 6px;padding:4px 0 6px}\n    :host([data-layout=brief]) .mode-controls{gap:3px 6px}')
    return edit(s, '  modeRow.append(span("mode-label","模式"),options,preview,taskTimer,modeAction,goalObjectiveButton);shell.append(monitorRow,activityDetails,modeRow);root.append(style,shell);',
        '''  const modeControls=document.createElement("div");modeControls.className="mode-controls";
  modeControls.append(taskTimer,modeAction,goalObjectiveButton);
  modeRow.append(span("mode-label","模式"),options,preview,modeControls);shell.append(monitorRow,activityDetails,modeRow);root.append(style,shell);''')


def expected():
    if sha(PARENT / MANIFEST) != PIN:
        raise ValueError('Accepted 2.1.58 source manifest changed')
    meta = json.loads((PARENT / MANIFEST).read_text(encoding='utf-8'))
    before = inventory(PARENT / 'extension')
    if before != meta['extension_sha256'] or meta['pair_protocol'] != 16:
        raise ValueError('Accepted source inventory/protocol mismatch')
    # Recheck the original exact compatibility transform, not just metadata.
    if compatibility.verify_source(PARENT) != meta:
        raise ValueError('Accepted compatibility lineage mismatch')
    return meta, before, patch((PARENT / 'extension' / FILE).read_text(encoding='utf-8')).encode('utf-8')


def check(root):
    meta, before, data = expected()
    ext = root / 'extension'
    after = inventory(ext)
    if before.keys() != after.keys() or delta(before, after) != {FILE} or (ext / FILE).read_bytes() != data:
        raise ValueError('Unexpected presentation overlay delta')
    subprocess.run(['node', '--check', str(ext / FILE)], check=True)
    return dict(status='SOURCE_VERIFIED_NOT_INSTALLED', parent_source_manifest_sha256=PIN,
                pair_protocol=16, parent_engine_sha256=meta['parent_engine_sha256'],
                upstream_commits=meta['upstream_commits'], changed_files=[FILE],
                extension_sha256=after, source_sha256={n: sha(HERE / n) for n in (Path(__file__).name, TEST)})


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
        _, _, data = expected()
        with tempfile.TemporaryDirectory(prefix='pla-right-controls-', dir=BUILD) as tmp:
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
