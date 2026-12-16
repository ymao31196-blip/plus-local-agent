"""Stage the retained PLA presentation and monitor, without the legacy mode driver.

The output intentionally lacks a live CoS transport until the backend and
permission boundary are integrated. It has the current PLA manifest privileges
only, no MAIN-world scripts, and never writes to the production extension.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

HERE = Path(__file__).resolve().parent
PLA = HERE.parent / 'extension'


def section(text: str, start: str, end: str) -> str:
    if text.count(start) != 1 or text.count(end) != 1:
        raise ValueError(f'UI source anchor changed: {start!r} / {end!r}')
    a, b = text.index(start), text.index(end)
    if a >= b:
        raise ValueError('Source slice order changed')
    return text[a:b]


def replace(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f'Nonunique source replacement: {old[:90]!r}')
    return text.replace(old, new, 1)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def view_code(content: str, clock: str) -> str:
    start = section(content, '(() => {', '  // Goal selection arms')
    start = replace(start, 'if (globalThis.__plaCompanionEntry || globalThis.__plaJudgePage) return;',
                    'if (globalThis.__plaCompanionEntry) return;')
    start = replace(start, '  // Monitor never reads transcript. Goal/Loop may transfer only the explicitly\n  // authorized run\'s original draft and fresh response to an owned helper.',
                    '  // Presentation and matched PLA monitoring only. CoS owns mode execution.')
    markup = section(content, '  const modes=[', '  const nativeTaskClock=')
    timing = section(clock, '  const elapsedSeconds=', '  const random=')
    state = section(content, '  const labels =', '  function valid()')
    state = replace(state, 'workflowTimer', 'paintTimer')
    state = replace(state, '    stopPair("");pairingStatus="";\n    if(goalArmed||goalPending||workflow?.run?.mode==="goal")goalTransition="navigation";\n    goalArmed=false;goalPending=null;nativeTaskClock.reset();workflow?.reset();modeMatched=false;\n    renderMode(modeByConversation.get(routeId(lastPath))||"chat");',
                    '    nativeTaskClock.reset();modeMatched=false;modeView.render();')
    state = replace(state, section(state, '    const knownCounts=', '    scopeLabel.textContent='), '')
    state = replace(state, '(pairingStatus||"等待工具回执")', '"等待工具回执"')
    layout = section(content, '  function bounded(node)', '  // Independent work scheduler:')
    layout = replace(layout, '    if(document.hidden)return;', '    if(document.hidden)return;\n    if(modeView.snapshot().eligible===false){releaseFlow();return;}')
    return start + markup + timing + '''
  const nativeTaskClock = new NativeTaskClock();
  const modeAction=document.createElement("button");modeAction.type="button";modeAction.className="mode-action";modeAction.hidden=true;
  const goalObjectiveButton=document.createElement("button");goalObjectiveButton.type="button";goalObjectiveButton.className="mode-action";goalObjectiveButton.hidden=true;
  const modeView=createPlaCosModeView({modes,options,preview,modeAction,objectiveButton:goalObjectiveButton,span,getPort:()=>globalThis.PLA_COS_MODE_PORT});
  modeRow.append(span("mode-label","模式"),options,preview,taskTimer,modeAction,goalObjectiveButton);shell.append(button,modeRow);root.append(style,shell);
  let modeMatched=false;
''' + state + '''
  function valid(){try{return !!chrome.runtime.id;}catch{return false;}}
  function pause(remove){active=false;generation++;checking=false;nativeTaskClock.reset();
    clearInterval(placementTimer);clearInterval(refreshTimer);clearInterval(paintTimer);clearTimeout(layoutTimer);
    placementTimer=refreshTimer=paintTimer=layoutTimer=null;observer?.disconnect();observer=null;sizeObserver?.disconnect();sizeObserver=null;watchedSurface=null;
    if(remove){host.remove();flowAnchor=null;rejectedFlow=null;rejectedIntegrated=null;}
  }
  async function refresh(){checkNavigation();if(!active||checking||document.hidden||modeView.snapshot().eligible===false)return;
    const epoch=generation,path=location.pathname,url=location.href;checking=true;
    try{const route=await routeDigest(path);if(epoch!==generation||url!==location.href||!active)return;
      const data=await chrome.runtime.sendMessage({op:"status",route,observeTools:true});
      if(epoch===generation&&active&&url===location.href)update(data||{state:"bridge_unavailable"});
    }catch{if(epoch===generation&&active&&url===location.href)update({state:"bridge_unavailable"});if(!valid())pause(true);}
    finally{if(checkNavigation())refresh();else if(epoch===generation){checking=false;scheduleLayout();}}
  }
  const controls="button,a[href],input,textarea,select,[contenteditable],[role=button],[role=menuitem],[role=dialog]";
  const D=PlaDom,visibleRect=D.viewportRect,findComposer=()=>D.resolve(lastLayout);
  function paint(){modeView.render();if(!active||!valid())return;
    const editor=D.resolve(),stops=D.stopControls(editor);nativeTaskClock.sample(Date.now(),stops.length===1?"generating":stops.length===0&&D.writable(editor)?"idle":"unknown");
    const value=nativeTaskClock.read(Date.now());taskTimer.textContent=value?(value.running?"计时 ":"耗时 ")+formatElapsed(value.seconds):"计时 --:--";
    taskTimer.dataset.running=String(!!value?.running);taskTimer.title="原生回复观察耗时，不是 CoS 整体任务耗时";
  }
''' + layout + '''
  function resume(){if(!enabled||active||document.hidden||!valid())return;active=true;generation++;update({state:"checking"});paint();
    sizeObserver=new ResizeObserver(scheduleLayout);place();observer=new MutationObserver(records=>{if(records.some(r=>r.type!=="attributes"))scheduleLayout();});
    observer.observe(document.documentElement,{subtree:true,childList:true});placementTimer=setInterval(place,1000);paintTimer=setInterval(paint,500);refreshTimer=setInterval(refresh,3000);void refresh();
  }
  button.addEventListener("click",async event=>{if(!event.isTrusted)return;try{const result=await chrome.runtime.sendMessage({op:"open"});host.dataset.panelRequest=result?.ok?"accepted":"toolbar-required";}catch{if(!valid())pause(true);}});
  window.addEventListener("resize",scheduleLayout,{passive:true});window.addEventListener("scroll",scheduleLayout,{capture:true,passive:true});window.visualViewport?.addEventListener("resize",scheduleLayout,{passive:true});
  document.addEventListener("visibilitychange",()=>{if(!valid()){pause(true);return;}if(!document.hidden){resume();paint();scheduleLayout();void refresh();}});
  window.addEventListener("pagehide",()=>pause(true));window.addEventListener("pageshow",resume);window.addEventListener("popstate",()=>{if(checkNavigation()&&active)refresh();});window.navigation?.addEventListener("currententrychange",()=>{if(checkNavigation()&&active)refresh();});
  function setEnabled(value){enabled=value===true;if(enabled)resume();else pause(true);}
  chrome.storage.local.get({showEntry:true,theme:"system"}).then(value=>{host.dataset.theme=value.theme;setEnabled(value.showEntry);}).catch(()=>pause(true));
  chrome.storage.onChanged.addListener((changes,area)=>{if(area!=="local")return;if(changes.theme)host.dataset.theme=changes.theme.newValue||"system";if(changes.showEntry)setEnabled(changes.showEntry.newValue);if(changes.conversationBindings&&active){generation++;checking=false;update({state:"checking"});refresh();}});
  chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
    if(sender.id!==chrome.runtime.id||sender.url!==chrome.runtime.getURL("panel.html"))return false;
    if(msg?.op==="conversation_route"){const url=location.href;routeDigest(location.pathname).then(route=>reply({route:url===location.href?route:null}),()=>reply({route:null}));return true;}
    if(msg?.op!=="layout_diagnostic")return false;const s=modeView.snapshot();
    reply({version:chrome.runtime.getManifest().version,viewport:[innerWidth,innerHeight],enabled,active,documentHidden:document.hidden,entryVisible:host.isConnected&&!host.hidden,...lastLayout,pairing:{matched:modeMatched,widget:globalThis.__plaPairingDiagnostic?.()||null},mode:{engine:"cos-port",connected:s.connected,available:s.available,mode:s.available?s.mode:null,planAvailable:s.planAvailable}});return false;
  });
})();
'''


def monitor_code(background: str) -> str:
    monitor = section(background, 'const HOST =', '// One explicit run per route')
    monitor += 'let bindingWrite=Promise.resolve();\n' + background[background.index('function changeBinding('):]
    monitor = replace(monitor, '    const finish=call?.tool==="capability_invoke"?PlaJudgeProtocol.finishNotice(call.finish):null;\n', '')
    monitor = replace(monitor, ',...(finish?{finish}:{})', '')
    monitor = replace(monitor, section(monitor, '  if(chatPage&&workflowHub&&', '  if(msg?.op==="widget_receipt"'), '')
    return 'if(typeof importScripts==="function")importScripts("session_identity.js");\n' + monitor


def stage(output: Path) -> dict:
    output=output.resolve()
    if output.exists() or output==PLA.resolve() or PLA.resolve() in output.parents:
        raise FileExistsError('Refusing to overwrite an existing tree or production extension')
    output.parent.mkdir(parents=True,exist_ok=True)
    copied=['session_identity.js','dom_adapter.js','pairing_adapter.js','panel.html','panel.css','panel.js']
    originals={name:(PLA/name).read_bytes() for name in ['content.js','background.js','window_workflow.js','manifest.json',*copied]}
    source={name:originals[name].decode('utf-8').replace('\r\n','\n') for name in ['content.js','background.js','window_workflow.js']}
    source_hashes={name:hashlib.sha256(value).hexdigest() for name,value in originals.items()}
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-view-') as td:
        root=Path(td)/'extension';root.mkdir()
        for name in copied:
            (root/name).write_bytes(originals[name])
        shutil.copyfile(HERE/'mode_view.js',root/'mode_view.js')
        shutil.copyfile(HERE/'mode_port.js',root/'mode_port.js')
        (root/'content.js').write_text(view_code(source['content.js'],source['window_workflow.js']),encoding='utf-8')
        (root/'background.js').write_text(monitor_code(source['background.js']),encoding='utf-8')
        manifest=json.loads(originals['manifest.json'].decode('utf-8'))
        manifest['name']='PLA Browser Companion — CoS presentation development'
        manifest['description']='Isolated presentation stage. CoS transport not installed.'
        manifest['content_scripts']=[{'matches':['https://chatgpt.com/*'],'js':['session_identity.js','dom_adapter.js','pairing_adapter.js','mode_port.js','mode_view.js','content.js'],'run_at':'document_idle'}]
        (root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if any(sha(PLA/name)!=digest for name,digest in source_hashes.items()):raise RuntimeError('PLA source changed during staging')
        facts={'status':'presentation_only_not_installed','source_sha256':source_hashes,'output_sha256':{p.name:sha(p) for p in root.iterdir() if p.is_file()},'legacy_driver_loaded':False,'live_cos_transport':False,'permission_change':False}
        (root/'PLA_COS_VIEW_STAGE.json').write_text(json.dumps(facts,indent=2)+'\n',encoding='utf-8')
        root.rename(output)
    return facts


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',required=True,type=Path)
    print(json.dumps(stage(parser.parse_args().output),indent=2))
