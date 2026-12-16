"""Relocate R3's read-only Fiber tool view into the existing PLA status strip."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import tempfile
from restyle_mode_engine import read, write, replace, sha, verify, HERE

REVISION = 'pla-ui-4'


def integrate(extension):
    p = extension/'content.js'
    write(p, replace(read(p), read(HERE/'pla_tool_activity.js').strip(),
                     read(HERE/'pla_tool_status.js').strip()))
    p = extension/'overlay.css'
    text = read(p)
    marker = '/* PLA additive tool activity reuses CoS disclosure rows, not native overwrite. */'
    if text.count(marker) != 1: raise ValueError('Expected trailing R3 chat activity CSS')
    write(p, text.split(marker)[0].rstrip()+'\n')
    p = extension/'pla-view.js'
    text = read(p)
    text = replace(text, '  const button = document.createElement("button");',
                   '  style.textContent += '+json.dumps(read(HERE/'pla_tool_status.css'),ensure_ascii=False)+';\n  const button = document.createElement("button");')
    text = replace(text, '  header.append(span("brand","PLA"),scopeLabel,dot,label,latest,metrics,span("arrow","›"));',
                   '  header.append(span("brand","PLA"),scopeLabel,dot,label);\n'+read(HERE/'pla_tool_status_view.js').rstrip())
    text = replace(text, 'shell.append(button,modeRow);root.append(style,shell);',
                   'shell.append(monitorRow,activityDetails,modeRow);root.append(style,shell);')
    text = replace(text, '      nativeTaskClock.reset();modeMatched=false;modeView.render();',
                   '      resetToolStatus();nativeTaskClock.reset();modeMatched=false;modeView.render();') if '      nativeTaskClock.reset();modeMatched=false;modeView.render();' in text else replace(text,'    nativeTaskClock.reset();modeMatched=false;modeView.render();','    resetToolStatus();nativeTaskClock.reset();modeMatched=false;modeView.render();')
    text = replace(text, '    button.setAttribute("aria-label",caption+"；打开PLA详情");',
                   '    button.setAttribute("aria-label",caption+"；打开PLA详情");\n    renderToolStatus();')
    # The visible call list is derived solely from each page's Fiber evidence.
    # A Runtime pairing continues to govern backend task control, not display.
    text = replace(text, 'const scopeLabel=span("scope","待匹配");',
                   'const scopeLabel=span("scope","当前页面");')
    text = replace(text, 'scopeLabel.textContent=connected?"当前会话":data?.binding_state==="conflict"?"匹配冲突":"待匹配";',
                   'scopeLabel.textContent=routeId(location.pathname)?"当前聊天":"当前页面";')
    text = replace(text, 'if (!connected) metrics.textContent=state==="connected"?(routeId(location.pathname)?"等待工具回执":"尚无会话"):"后台 —";',
                   'if (!connected) metrics.textContent=routeId(location.pathname)?"等待工具调用":"尚无会话";')
    text = replace(text, 'const tool=connected?data.latest_tool:null;',
                   'const tool=null; // Tool display is exclusively current-page Fiber evidence.')
    text = replace(text, 'function pause(remove){modeView.cancelDialogs();active=false;',
                   'function pause(remove){modeView.cancelDialogs();active=false;resetToolStatus();')
    text = replace(text, 'function paint(){syncPlaTheme();modeView.render();if(!active||!valid())return;',
                   'function paint(){syncPlaTheme();modeView.render();if(!active||!valid())return;renderToolStatus();')
    callback = 'button.addEventListener("click",async event=>{if(!event.isTrusted)return;try{const result=await chrome.runtime.sendMessage({op:"open"});host.dataset.panelRequest=result?.ok?"accepted":"toolbar-required";}catch{if(!valid())pause(true);}});'
    text = replace(text, callback, 'async function openPlaPanel(event){if(!event.isTrusted)return;try{const result=await chrome.runtime.sendMessage({op:"open"});host.dataset.panelRequest=result?.ok?"accepted":"toolbar-required";}catch{if(!valid())pause(true);}}\n  button.addEventListener("click",openPlaPanel);')
    write(p,text)


def package(source,output):
    source,output=source.resolve(),output.resolve()
    if output.exists() or source==output or source in output.parents or output in source.parents:
        raise ValueError('Use independent new output')
    verify(source)
    metadata=json.loads(read(source/'PLA_COS_BACKEND_STAGE.json'))
    if metadata.get('ui_revision')!='pla-ui-3': raise ValueError('Expected verified PLA UI R3')
    old=metadata['packaged_files_sha256'].copy()
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-status-stage-') as temp:
        target=Path(temp)/'resource'; shutil.copytree(source,target)
        integrate(target/'extension')
        actual={p.relative_to(target).as_posix():sha(p) for p in target.rglob('*') if p.is_file() and p.name!='PLA_COS_BACKEND_STAGE.json'}
        changed={n for n in old.keys()|actual.keys() if old.get(n)!=actual.get(n)}
        if changed!={'extension/content.js','extension/overlay.css','extension/pla-view.js'}:raise ValueError('Unexpected resource change: '+str(changed))
        metadata.update(ui_revision=REVISION,ui_changed_files=sorted(set(metadata['ui_changed_files'])|changed),
                        ui_parent_sha256=sha(source/'PLA_COS_BACKEND_STAGE.json'),
                        extension_sha256={n.removeprefix('extension/'):h for n,h in actual.items() if n.startswith('extension/')},
                        packaged_files_sha256=actual,tool_activity='display_only_original_fiber_status_strip')
        write(target/'PLA_COS_BACKEND_STAGE.json',json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        verify(target);target.rename(output)
    return dict(output=str(output),files=len(actual),changed=sorted(changed),ui_revision=REVISION,backend_unchanged=True,fiber_unchanged=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True,type=Path);p.add_argument('--output',required=True,type=Path)
    a=p.parse_args();print(json.dumps(package(a.source,a.output)))
