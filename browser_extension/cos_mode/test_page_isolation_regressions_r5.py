"""Run unchanged R5 fixture logic against the namespaced candidate.

Original V4 test files stay byte-identical. Adapt only the explicit namespace
and newly awaited coexistence probe in the offline fixture; never alter product
files or skip assertions. The CSS test additionally checks foreign visibility.
"""
from pathlib import Path
import argparse
import subprocess
import tempfile
import os
from stage_page_isolation_r5 import namespace, edit, HERE
import stage_page_isolation_r5 as isolation

FIXTURES = (
    'test_tool_receipt_display_r5.cjs',
    'test_tool_receipt_clock_r5.cjs',
    'test_display_ownership_delivery_r5.cjs',
    'test_mode_finish_r5_gate.cjs',
)


def adapt(name):
    source = namespace((HERE / name).read_text(encoding='utf-8'))
    if name == 'test_mode_finish_r5_gate.cjs':
        source = edit(source, '      if (!onDocument() || !plaFinishConfirmation(draft)) return;',
            '      if (!await plaCheckModeDriver() || !onDocument() || goalBusy || !goalUsable() ||\\n          !plaFinishConfirmation(draft)) return;')
        source = edit(source, 'goalBusy:false,', 'goalBusy:false,plaCheckModeDriver:async()=>true,')
        source = edit(source, ' assert.equal(contentCtx.goalBusy,true);\n oldDocument=false;',
            ' await new Promise(setImmediate);\n assert.equal(contentCtx.goalBusy,true);\n oldDocument=false;')
    if name == 'test_display_ownership_delivery_r5.cjs':
        source = edit(source, '<textarea>native draft</textarea>', '<div data-clf-stage>foreign stage</div><textarea>native draft</textarea>')
        source = edit(source, "    await page.addStyleTag({content:css});", """    await page.addStyleTag({content:css});
    assert.equal(await page.locator('[data-clf-stage]').isVisible(),true,'PLA CSS must not hide foreign stage');""")
    return source


def run(candidate, name, engine=False):
    if name not in FIXTURES: raise ValueError('Unknown R5 fixture')
    if engine and name != 'test_mode_finish_r5_gate.cjs': raise ValueError('Engine input only for Finish gate')
    # Keep the original fixture's require paths; write only an owned temporary
    # file alongside it, and clean it up after node exits.
    fd, name_temp = tempfile.mkstemp(prefix='pla-v5-fixture-', suffix='.cjs', dir=HERE)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as fp:
            fp.write(adapt(name))
        args=['node', name_temp, str(candidate.resolve())]
        if engine: args.append('--engine')
        subprocess.run(args,check=True,timeout=120)
    finally:
        Path(name_temp).unlink()


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--candidate',type=Path,required=True)
    p.add_argument('--fixture',choices=FIXTURES)
    p.add_argument('--engine',action='store_true')
    p.add_argument('--verify-parent',type=Path)
    a=p.parse_args()
    if a.verify_parent:
        # The private workspace intentionally excludes generated candidates.
        # The exact reviewed parent is explicitly passed and hash-checked by
        # verify_isolation; the candidate's overlay sources are checked here.
        isolation.PARENT=a.verify_parent.resolve(strict=True)
        isolation.verify_isolation(a.candidate)
        raise SystemExit(0)
    for fixture in ([a.fixture] if a.fixture else FIXTURES):
        print('Running '+fixture,flush=True)
        run(a.candidate,fixture,a.engine)
