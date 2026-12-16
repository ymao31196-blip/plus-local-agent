"""Source-only port of CoS 2.1.58's two shell compatibility commits into PLA R5 V8.

Upstream: https://github.com/totec448-spec/chat-on-steroids
85e37ab3752fe45b20928f26b72563962427f1ab and
2605deedd6d5ade1b08b98232309578b411f275d (MIT; copyright 2026 Chat On
Steroids contributors; existing CoS license/notice stays in the extension).
No new page access, no permission changes, no engine build or installation.
Reject changed inputs and retain the V8 resource and diagnostics untouched.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import HERE, BUILD, MANIFEST, edit, sha
from stage_mode_delivery_r5 import inventory, delta

PARENT = BUILD / 'cos-mode-r5-receipt-isolation-v8'
PIN = 'be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228'
TARGET = BUILD / 'cos-mode-r5-shell-layout-2158-source'
SOURCE_MANIFEST = 'SOURCE_VERIFICATION.json'
COMMITS = ('85e37ab3752fe45b20928f26b72563962427f1ab',
           '2605deedd6d5ade1b08b98232309578b411f275d')
FILES = {'fiber.js', 'chatgpt-dom.js'}
TEST = 'test_goal_shell_layout_2158_r5.cjs'


def surface(s):
    return edit(s, '''  const SHELL_TURN = '[data-app-shell-main-surface] [data-thread-find-target="conversation"] [data-turn-key]';''',
                '''  const SHELL_TURN = ':is([data-app-shell-main-surface], [data-app-shell-focus-area="main"]) [data-thread-find-target="conversation"] [data-turn-key]';''')


def fiber(s):
    s = surface(s)
    s = edit(s, '''    if (!entry || !turnId || entry.id !== turnId || entry.turn.items.length > MAX_TURN_ITEMS) return null;''',
        '''    if (!entry || !str(entry.id) || entry.turn.items.length > MAX_TURN_ITEMS) return null;
    if (entry.id !== turnId) {
      // The search index can use the opening message id or a positional key
      // instead of the exchange id. Prove the mounted exchange through its own
      // stable key and typed entry; reject a conflicting search identity.
      const nativeKey = str(section.getAttribute('data-turn-key'));
      const opening = entry.turn.items.find(item => item?.type === 'user-message');
      const openingId = str(opening?.messageId) || str(opening?.serverMessageId);
      if (!nativeKey || /^fallback-turn-\\d+$/.test(nativeKey) ||
          (nativeKey !== entry.id && nativeKey !== openingId)) return null;
      if (turnId && turnId !== nativeKey && !/^fallback-turn-\\d+$/.test(turnId)) return null;
    }
    const slotKey = turnId || entry.id;''')
    s = edit(s, '        const key = `${turnId}:${index}:${role}`;',
                '        const key = `${slotKey}:${index}:${role}`;')
    s = edit(s, '      if (id && previous && previous.turnId === id) previous.sections.push(section);',
                '      if (id && previous && previous.turnId === id && !section.matches?.(SHELL_TURN) && !previous.fiberSection?.matches?.(SHELL_TURN)) previous.sections.push(section);')
    return edit(s, '          turnId: group.turnId,',
                   '          turnId: shell ? shell.entry.id : group.turnId,')


def expected():
    if sha(PARENT / MANIFEST) != PIN:
        raise ValueError('V8 parent manifest pin mismatch')
    meta = json.loads((PARENT / MANIFEST).read_text(encoding='utf-8'))
    base = PARENT / 'extension'
    before = inventory(base)
    if before != meta['extension_sha256'] or meta.get('r5_pair_protocol') != 16:
        raise ValueError('V8 source inventory or protocol mismatch')
    engine = PARENT / 'app/engine.cjs'
    if sha(engine) != meta['packaged_files_sha256']['app/engine.cjs']:
        raise ValueError('V8 engine hash mismatch')
    outputs = {name: patch((base / name).read_text(encoding='utf-8')).encode('utf-8')
               for name, patch in [('fiber.js', fiber), ('chatgpt-dom.js', surface)]}
    return meta, before, outputs


def verify_source(root):
    meta, before, outputs = expected()
    ext = root / 'extension'
    after = inventory(ext)
    if delta(before, after) != FILES or before.keys() != after.keys():
        raise ValueError('Unexpected extension source delta')
    for name, data in outputs.items():
        if (ext / name).read_bytes() != data:
            raise ValueError('Source transform mismatch: ' + name)
    if (ext / 'manifest.json').read_bytes() != (PARENT / 'extension/manifest.json').read_bytes():
        raise ValueError('Extension manifest changed')
    for name in FILES:
        subprocess.run(['node', '--check', str(ext / name)], check=True)
    return dict(status='SOURCE_VERIFIED_NOT_INSTALLED', parent_manifest_sha256=PIN,
                upstream_commits=list(COMMITS), pair_protocol=16,
                parent_engine_sha256=meta['packaged_files_sha256']['app/engine.cjs'],
                changed_files=sorted(FILES), extension_sha256=after,
                source_sha256={n: sha(HERE / n) for n in (Path(__file__).name, TEST)})


def regression(root):
    cases = [(TEST, root, PARENT),
             ('test_goal_receipt_isolation_r5.cjs', root, BUILD / 'cos-mode-r5-observer-delivery-v7'),
             ('test_goal_observer_lifecycle_r5.cjs', root, BUILD / 'cos-mode-r5-goal-retry-guard-v6'),
             ('test_goal_retry_guard_r5.cjs', PARENT)]
    for test, *args in cases:
        subprocess.run(['node', str(HERE / test), *map(str, args)], check=True, timeout=180)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--verify-only', action='store_true')
    a = p.parse_args()
    if a.verify_only:
        meta = verify_source(TARGET)
        if json.loads((TARGET / SOURCE_MANIFEST).read_text(encoding='utf-8')) != meta:
            raise ValueError('Source manifest mismatch')
        regression(TARGET)
    else:
        if TARGET.exists():
            raise FileExistsError(f'Refuse overwrite {TARGET}; verify it instead')
        _, _, outputs = expected()
        with tempfile.TemporaryDirectory(prefix='pla-2158-source-', dir=BUILD) as tmp:
            root = Path(tmp) / 'source'
            ext = root / 'extension'
            shutil.copytree(PARENT / 'extension', ext)
            for name, data in outputs.items():
                (ext / name).write_bytes(data)
            meta = verify_source(root)
            regression(root)
            (root / SOURCE_MANIFEST).write_text(json.dumps(meta, indent=2) + '\n', encoding='utf-8', newline='\n')
            root.rename(TARGET)
    print('SOURCE_VERIFIED_NOT_INSTALLED', TARGET, sha(TARGET / SOURCE_MANIFEST), flush=True)


if __name__ == '__main__':
    main()
