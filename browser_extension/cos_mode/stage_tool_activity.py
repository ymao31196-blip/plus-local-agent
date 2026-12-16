"""Add read-only PLA/CoS tool activity to verified R2, preserving mode behavior.

Reuses the pinned Fiber readers, exact parent/receipt joins, and CoS stream
row/group renderer. The additional field is presentation-only: it is never
accepted as recorder evidence, local execution authority, or Goal progress.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import tempfile
from restyle_mode_engine import read, write, replace, sha, verify, HERE

REVISION = 'pla-ui-3'


def integrate(extension):
    p = extension/'fiber.js'
    text = read(p)
    text = replace(text, 'const VERSION = 22;', 'const VERSION = 23;')
    text = replace(text, '  // Captured before the page can swap them.',
                   read(HERE/'pla_tool_sources.js')+'  // Captured before the page can swap them.')
    # Parameterize the original reader; the default/recorder path is unchanged.
    text = replace(text, 'function resultParentsOf(messages) {',
                   'function resultParentsOf(messages, display = false) {')
    text = replace(text, 'if (!result || !ownResult(result)) continue;\n      const visited',
                   'if (!result || !(display ? plaDisplayResultSource(result) : ownResult(result))) continue;\n      const visited')
    text = replace(text, 'if (request) { if (identify(request, result)) parentId = id; break; }',
                   'if (request) { if (identify(request, result) && (!display || plaDisplayPathSource(request.path) === plaDisplayResultSource(result))) parentId = id; break; }')
    text = replace(text, 'function completedCallOf(message) {', 'function completedCallOf(message, display = false) {')
    text = replace(text, 'if (!result || !ownResult(result) || !messageId || !requestId || !tool) return null;',
                   'if (!result || !(display ? plaDisplayResultSource(result) : ownResult(result)) || !messageId || !requestId || !tool) return null;')
    text = replace(text, 'function callsOf(messages, codeReceipts) {', 'function callsOf(messages, codeReceipts, display = false) {')
    text = replace(text, 'const resultParents = resultParentsOf(messages);\n    // Results first',
                   'const resultParents = resultParentsOf(messages, display);\n    // Results first')
    text = replace(text, 'if (!result || !ownResult(result)) continue;\n      const parent = resultParents.get(message);',
                   'if (!result || !(display ? plaDisplayResultSource(result) : ownResult(result))) continue;\n      const parent = resultParents.get(message);')
    text = replace(text, 'const completed = request ? null : completedCallOf(messages[at]);\n      if ((!request || !ownRequestPath(request.path)) && !completed) continue;',
                   'const completed = request ? null : completedCallOf(messages[at], display);\n      const source = display ? (request ? plaDisplayPathSource(request.path) : plaDisplayResultSource(completed)) : null;\n      if (display ? !source : ((!request || !ownRequestPath(request.path)) && !completed)) continue;')
    text = replace(text, 'messageId: id,\n        tool,\n        order: 0,',
                   'messageId: id,\n        tool,\n        ...(display ? {source} : {}),\n        order: 0,')
    text = replace(text, 'const hasResult = codeReceipts.has(id) ? codeReceipts.get(id) : Boolean(completed) || answered.has(id);',
                   'const hasResult = display ? Boolean(completed) || answered.has(id) : codeReceipts.has(id) ? codeReceipts.get(id) : Boolean(completed) || answered.has(id);')
    text = replace(text, 'function viewCallsOf(fiber) {\n    const turn = turnViewOf(fiber);',
                   'function viewCallsOf(fiber, display = false, explicitTurn = null) {\n    const turn = explicitTurn || turnViewOf(fiber);')
    text = replace(text, 'if (!app || !ownServerName(app) || !tool || !id) continue;',
                   'const source = display ? plaDisplaySource(app) : null;\n        if (!app || !(display ? source : ownServerName(app)) || !tool || !id) continue;')
    text = replace(text, 'messageId: id,\n          tool,\n          order: out.length,\n          answered: turn.status',
                   'messageId: id,\n          tool,\n          ...(display ? {source} : {}),\n          order: out.length,\n          answered: display ? item.completed === true : turn.status')
    # The typed shell has exact item ids of its own; never merge two competing
    # representations of the same physical call or borrow a neighboring result.
    text = replace(text, 'const calls = legacyCalls.length ? legacyCalls : group.search ? viewCallsOf(fiber) : legacyCalls;',
                   'const calls = legacyCalls.length ? legacyCalls : group.search ? viewCallsOf(fiber) : legacyCalls;\n        const displayCalls = shell ? viewCallsOf(fiber,true,shell.entry.turn) : viewTurn ? viewCallsOf(fiber,true,viewTurn) : callsOf(messages,codeReceipts,true);')
    text = replace(text, '          calls,\n          codeModeCalls,',
                   '          calls,\n          displayCalls,\n          codeModeCalls,')
    write(p,text)

    p = extension/'content.js'; text = read(p)
    text = replace(text, 'const FIBER_VERSION = 22;', 'const FIBER_VERSION = 23;')
    text = replace(text, '  const streamRootsByKey = new Map();',
                   '  const streamRootsByKey = new Map();\n'+read(HERE/'pla_tool_activity.js'))
    text = replace(text, '      calls: kept,\n      codeModeCalls,',
                   '      calls: kept,\n      displayCalls: readPlaDisplayCalls(raw.displayCalls),\n      codeModeCalls,')
    text = replace(text, 'function resetConversation() {\n    pendingResumes.clear();',
                   'function resetConversation() {\n    clearPlaToolActivity();\n    pendingResumes.clear();')
    text = replace(text, '      renderStreams,\n      foldBootstrap,',
                   '      renderStreams,\n      paintPlaToolActivity,\n      readPlaDisplayCalls,\n      foldBootstrap,')
    text = replace(text, '    renderRepairNotices(sourceTurns);\n    restorePresentationViewport(viewportAnchor);',
                   '    renderRepairNotices(sourceTurns);\n    paintPlaToolActivity();\n    restorePresentationViewport(viewportAnchor);')
    text = replace(text, '    for (const [index, value] of fiberTurns) if (value === null) fiberTurns.delete(index);',
                   '    for (const [index, value] of fiberTurns) if (value === null) fiberTurns.delete(index);\n    paintPlaToolActivity();')
    text = replace(text, '    alive = false;\n    for (const check of pageViewChecks)',
                   '    alive = false;\n    clearPlaToolActivity();\n    for (const check of pageViewChecks)')
    write(p,text)
    p = extension/'overlay.css'
    write(p,read(p)+'''\n/* PLA additive tool activity reuses CoS disclosure rows, not native overwrite. */
.pla-tool-activity.clf-stream{margin:.3rem auto .35rem;padding:.35rem .6rem;box-sizing:border-box;border:1px solid var(--clf-app-line,#d1d5db);border-radius:10px;color:var(--clf-app-ink,inherit);background:var(--clf-app-card,transparent);max-width:min(100%,var(--thread-content-max-width,48rem))}
.pla-tool-activity-label{color:var(--clf-app-soft,inherit);font-size:11px;font-weight:600;margin:0 0 .25rem;overflow-wrap:anywhere}
.pla-tool-activity-body{min-width:0;max-width:100%}
.pla-tool-activity .clf-stream-tool_call,.pla-tool-activity .clf-stream-group-head{opacity:1;flex-wrap:wrap;max-width:100%}
.pla-tool-activity .clf-metric{color:var(--clf-app-soft,inherit);white-space:normal;overflow-wrap:anywhere}
.pla-tool-activity .clf-stream-text{overflow-wrap:anywhere;min-width:0}
''')


def package(source,output):
    source,output=source.resolve(),output.resolve()
    if output.exists() or source==output or source in output.parents or output in source.parents:
        raise ValueError('Use independent new output')
    verify(source)
    metadata=json.loads(read(source/'PLA_COS_BACKEND_STAGE.json'))
    if metadata.get('ui_revision')!='pla-ui-2': raise ValueError('Expected verified PLA UI R2')
    old=metadata['packaged_files_sha256'].copy()
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-activity-stage-') as temp:
        target=Path(temp)/'resource'; shutil.copytree(source,target)
        integrate(target/'extension')
        actual={p.relative_to(target).as_posix():sha(p) for p in target.rglob('*') if p.is_file() and p.name!='PLA_COS_BACKEND_STAGE.json'}
        changed={n for n in old.keys()|actual.keys() if old.get(n)!=actual.get(n)}
        if changed!={'extension/fiber.js','extension/content.js','extension/overlay.css'}: raise ValueError('Unexpected resource change: '+str(changed))
        metadata.update(ui_revision=REVISION,ui_changed_files=sorted(set(metadata['ui_changed_files'])|changed),
                        ui_parent_sha256=sha(source/'PLA_COS_BACKEND_STAGE.json'),
                        extension_sha256={n.removeprefix('extension/'):h for n,h in actual.items() if n.startswith('extension/')},
                        packaged_files_sha256=actual,tool_activity='display_only_original_fiber_and_stream_renderer')
        write(target/'PLA_COS_BACKEND_STAGE.json',json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        verify(target);target.rename(output)
    return dict(output=str(output),files=len(actual),changed=sorted(changed),ui_revision=REVISION,backend_unchanged=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();print(json.dumps(package(a.source,a.output)))
