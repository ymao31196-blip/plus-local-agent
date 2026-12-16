"""Create a PLA-branded UI-only revision of an already verified portable mode engine.

The original runtime, bridge, recorder, helper, native send and permissions are
byte-for-byte unchanged. Only the explicit presentation allowlist can differ.
No installed resources, active profiles, or existing output are modified.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from desktop_runtime.mode_engine import ModeEngineProcess

REVISION = 'pla-ui-2'
LIGHT = {
    'page':'#f8f9fa','card':'#ffffff','ink':'#1f2937','soft':'#6b7280','faint':'#758094',
    'line':'#e5e7eb','edge':'#d1d5db','hover':'#f1f3f5','track':'#aeb8c4',
    'accent':'#047857','accent-wash':'#d1fae5','accent-fill':'#047857','on-accent':'#ffffff',
    'knob-off':'#ffffff','knob-on':'#ffffff','green':'#047857','green-wash':'#d1fae5',
    'red':'#b91c1c','red-wash':'#fee2e2',
}
DARK = {
    'page':'#111827','card':'#1f2937','ink':'#f3f4f6','soft':'#aeb8c8','faint':'#9ca3af',
    'line':'#374151','edge':'#4b5563','hover':'#303d4f','track':'#64748b',
    'accent':'#6ee7b7','accent-wash':'#143b31','accent-fill':'#047857','on-accent':'#ffffff',
    'knob-off':'#e5e7eb','knob-on':'#ffffff','green':'#6ee7b7','green-wash':'#143b31',
    'red':'#fca5a5','red-wash':'#48262c',
}
FONT = '"Segoe UI","Microsoft YaHei",system-ui,sans-serif'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root):
    # _verify checks pin, exact complete inventory, and all file digests.
    ModeEngineProcess(root, Path(tempfile.gettempdir()) / ('pla-ui-verify-'+uuid.uuid4().hex), require_portable=True)._verify()


def read(path):
    return path.read_text(encoding='utf-8')


def write(path, text):
    path.write_text(text, encoding='utf-8', newline='\n')


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Non-unique UI anchor: '+old[:100])
    return text.replace(old, new, 1)


def declarations(palette, prefix='--', important=''):
    return ';'.join(f'{prefix}{k}:{v}{important}' for k,v in palette.items())+';'


def restyle(extension):
    # Keep PLA Desktop's exact brand color (assert against the design source).
    desktop_css=read(ROOT/'desktop/ui/style.css')
    for key, value in [('brand',LIGHT['accent']),('bg-primary',LIGHT['card']),('bg-secondary',LIGHT['page']),('text-primary',LIGHT['ink'])]:
        if not re.search(r'--color-'+key+r':\s*'+re.escape(value)+r'\s*;',desktop_css):
            raise ValueError('PLA Desktop palette changed; update UI design tokens')

    p=extension/'pla-view.js'
    text=read(p)
    anchor='  ' + chr(96) + ';\n  const button = document.createElement("button");'
    text=replace(text,anchor,read(HERE/'pla_mode_ui.css')+'\n'+anchor)
    # In system mode prefer the page's explicit theme, then its computed
    # color scheme/OS. Explicit PLA theme remains an independent preference.
    text=replace(text,'  function paint(){modeView.render();if(!active||!valid())return;',"""  let themePreference='system', themeChanged=false;
  function syncPlaTheme(){
    const html=document.documentElement;
    const declared=html.dataset.theme || (html.classList.contains('dark')?'dark':html.classList.contains('light')?'light':'');
    const pageTheme=['dark','light'].includes(declared)?declared:matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light';
    const theme=['light','dark'].includes(themePreference)?themePreference:pageTheme;
    host.dataset.theme=theme;host.dataset.themePreference=themePreference;
    if(html.dataset.plaUiTheme!==theme)html.dataset.plaUiTheme=theme;
  }
  function paint(){syncPlaTheme();modeView.render();if(!active||!valid())return;""")
    text=replace(text,'host.dataset.theme=value.theme;setEnabled(value.showEntry);','if(!themeChanged)themePreference=value.theme;syncPlaTheme();setEnabled(value.showEntry);')
    text=replace(text,'if(changes.theme)host.dataset.theme=changes.theme.newValue||"system";','if(changes.theme){themeChanged=true;themePreference=changes.theme.newValue||"system";syncPlaTheme();scheduleLayout();}')
    # A <dialog> creates a native modal top layer. Rechecking underlying page
    # hit-tests during this modal can mistake its backdrop for an occlusion.
    # Keep the verified placement stable until dismissal; navigation still wins.
    text=replace(text,'    if(document.hidden)return;\n    if(modeView.snapshot().eligible===false)', '    if(document.hidden)return;\n    if(modeView.dialogOpen()&&host.isConnected&&!host.hidden)return;\n    if(modeView.snapshot().eligible===false)')
    text=replace(text,'function pause(remove){active=false;','function pause(remove){modeView.cancelDialogs();active=false;')
    text=replace(text,'\u4e0d\u662f CoS \u6574\u4f53\u4efb\u52a1\u8017\u65f6','\u4e0d\u662f PLA \u6574\u4f53\u4efb\u52a1\u8017\u65f6')
    write(p,text)

    p=extension/'mode_view.js'
    text=read(p)
    # Plan preview is part of the same generated presentation file. The trusted
    # click, epoch checks, backend requests and admission/cancel logic remain.
    text=replace(text,'async function runPlaPlanPreview({event, port, snapshot, render, control})',
                 'async function runPlaPlanPreview({event, port, snapshot, render, control, dialogs})')
    text=replace(text,'runPlaPlanPreview({event,port,snapshot,render,control})',
                 'runPlaPlanPreview({event,port,snapshot,render,control,dialogs})')
    text=replace(text,'    const controls = [];','    const controls = [];\n    const dialogs = createPlaModeDialogs(() => options.getRootNode());')
    text=replace(text,"if (s.conversationId !== name) { name = s.conversationId; notice = ''; }",
                 "if (s.conversationId !== name) { dialogs.cancel(); name = s.conversationId; notice = ''; }")
    text=replace(text,'if (next !== \'chat\' && !window.confirm(','if (next !== \'chat\' && !await dialogs.confirm(')
    text=replace(text,"const text=window.prompt(","const text=await dialogs.prompt(")
    text=replace(text,"if(!window.confirm('保存并由 CoS 启动此目标？'))return;","if(!await dialogs.confirm('保存并由 PLA 启动此目标？','启动目标'))return;")
    # The plan's original conditions are retained, including exact scope checks
    # after each asynchronous review/cancel interaction.
    text=replace(text,'if (window.confirm(', 'if (await dialogs.confirm(')
    text=replace(text,'const text = window.prompt(', 'const text = await dialogs.prompt(')
    text=replace(text,'if (!window.confirm(', 'if (!await dialogs.confirm(')
    # UI messages only; the original engine and transport identifiers are intact.
    ui_strings={
        'CoS 正在重试':'正在重试','CoS 正在投递':'正在投递',
        '等待 CoS 确认':'等待引擎确认','等待 CoS 会话':'等待识别会话','CoS 未连接':'模式引擎未连接',
        'CoS：需检查':'模式异常','CoS：':'模式：','由 CoS 保存目标':'由 PLA 保存目标',
        '状态由 CoS 引擎返回。Plan 使用 CoS 原始规划与队列；PLA 不独立续发。':'模式状态来自内置引擎。',
        '启用 CoS ':'启用 ','CoS 会依据当前会话和其配置判断':'PLA 会依据当前会话和其配置判断',
        'CoS 未确认模式变更':'未确认模式变更','CoS 控制暂不可用':'模式控制暂不可用',
        'CoS 原生 Plan':'Plan','关闭当前会话的 CoS 模式':'关闭当前会话的自动模式',
        '设置整体目标（CoS 保存后可能立即启动）':'设置整体目标',
        'CoS 未确认目标':'未确认目标','CoS 计划':'计划','CoS 将生成计划':'PLA 将生成计划',
        'CoS 生成的完整计划':'完整计划预览','CoS 入队状态':'计划入队状态','CoS Plan:':'Plan：',
    }
    for old,new in ui_strings.items():
        text=text.replace(old,new)
    text=replace(text,'      preview.textContent = notice || label;',
        "      preview.dataset.state = s.reason || !s.connected ? 'warning' : running ? 'running' : 'idle';\n      preview.textContent = notice || label;")
    text=replace(text,"const states = {","const states = {done:'\u76ee\u6807\u5224\u65ad\u5b8c\u6210',")
    text=replace(text,"const label = busy ? '\u7b49\u5f85\u5f15\u64ce\u786e\u8ba4'", "const label = planningHere ? (planControl.committing ? '\u6b63\u5728\u52a0\u5165\u961f\u5217' : planControl.cancelled ? '\u6b63\u5728\u53d6\u6d88' : planControl.phase ? '\u6b63\u5728\u751f\u6210\u8ba1\u5212' : '\u7b49\u5f85\u8ba1\u5212\u786e\u8ba4') : busy ? '\u7b49\u5f85\u5f15\u64ce\u786e\u8ba4'")
    text=replace(text,'(s.phase ? `\u6a21\u5f0f\uff1a${s.phase}` :',"(s.phase ? '\u5f15\u64ce\u5904\u7406\u4e2d' :")
    text=replace(text,"preview.dataset.state = s.reason || !s.connected ? 'warning' : running ? 'running' : 'idle';",
        "preview.dataset.state = s.reason ? 'error' : !s.connected ? 'warning' : notice && /\u5df2\u52a0\u5165|\u5df2\u5904\u7406/.test(notice) || s.phase === 'done' ? 'success' : notice && /\u672a\u786e\u8ba4|\u5f02\u5e38|\u4e0d\u53ef\u7528/.test(notice) ? 'warning' : running || planningHere || busy ? 'running' : 'idle';")
    # Distinguish the review screen from generation without making decisions.
    text=replace(text,"    const plan = draft.stages.map","    control.phase = ''; render();\n    const plan = draft.stages.map")
    text=replace(text,"if (s.conversationId !== name) { dialogs.cancel(); name = s.conversationId; notice = ''; }","if (s.conversationId !== name) { dialogs.cancel(); name = s.conversationId; notice = ''; }\n      if(!s.available)dialogs.cancel();")
    text=replace(text,"return Object.freeze({render,snapshot});","return Object.freeze({render,snapshot,dialogOpen:dialogs.isOpen,cancelDialogs:dialogs.cancel});")
    write(p,read(HERE/'pla_mode_dialog.js')+'\n'+text)

    # The PLA side panel keeps its existing DOM and monitoring handlers.
    p=extension/'panel.css'
    panel_palette=lambda c: {'bg':c['page'],'surface':c['card'],'text':c['ink'],
        'muted':c['soft'],'line':c['line'],'accent':c['accent'],'green':c['green'],
        'red':c['red'],'amber':'#92400e' if c is LIGHT else '#fcd34d'}
    css='\n/* PLA Desktop UI */\n:root{'+declarations(panel_palette(LIGHT))+'}\n'
    css+=":root[data-theme=dark]{"+declarations(panel_palette(DARK))+"}\n"
    css+="@media(prefers-color-scheme:dark){:root:not([data-theme=light]){"+declarations(panel_palette(DARK))+"}}\n"
    css+="""
body{font-family:"Segoe UI","Microsoft YaHei",system-ui,sans-serif}
.mark{background:transparent;width:36px;height:36px;object-fit:contain;border-radius:8px}
.scope,.metrics>div,.item,.layout-help,.pair-help{border-radius:12px}
.pill[data-state=connected]{background:color-mix(in srgb,var(--green) 14%,var(--surface));border-color:transparent}
button:focus-visible,a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
a{color:var(--accent)}.layout-help button:hover,.pair-help button:hover{background:var(--bg)}
"""
    css+="""
:root[data-theme=dark]{color-scheme:dark}:root[data-theme=light]{color-scheme:light}
header{flex-wrap:wrap;gap:8px}.brand{min-width:0}.pill{max-width:100%;white-space:normal;overflow-wrap:anywhere}
body{font-size:13px;line-height:1.5}main{min-width:0;gap:16px}
.pill[data-state=bridge_unavailable],.pill[data-state=runtime_unavailable]{background:color-mix(in srgb,var(--amber) 12%,var(--surface));border-color:transparent}
.layout-help button,.pair-help button,select{font:inherit;border-radius:8px}
.layout-help button:disabled,.pair-help button:disabled{opacity:.5;cursor:not-allowed}
@media(max-width:340px){main{padding:12px;gap:12px}header{padding:12px}.scope{padding:12px}.metrics{gap:5px}.metrics>div{padding:7px}.metrics strong{font-size:18px}.item-line{flex-wrap:wrap}.pill{font-size:11px}}
"""
    write(p,read(p)+css)
    p=extension/'panel.js'; text=read(p)
    text=replace(text,'chrome.storage.local.get({showEntry:true,theme:"system"}).then(value => {',"""let panelThemeChanged=false;
const applyPanelTheme=theme=>{theme=['system','light','dark'].includes(theme)?theme:'system';el("theme").value=theme;document.documentElement.dataset.theme=theme;};
chrome.storage.onChanged.addListener((changes,area)=>{if(area==='local'&&changes.theme){panelThemeChanged=true;applyPanelTheme(changes.theme.newValue);}});
chrome.storage.local.get({showEntry:true,theme:"system"}).then(value => {""")
    text=replace(text,'  el("theme").value=value.theme;\n  document.documentElement.dataset.theme=value.theme;','  if(!panelThemeChanged)applyPanelTheme(value.theme);')
    text=replace(text,'  document.documentElement.dataset.theme=theme;\n  chrome.storage.local.set({theme});','  panelThemeChanged=true;applyPanelTheme(theme);\n  chrome.storage.local.set({theme});')
    write(p,text)
    p=extension/'panel.html'; text=read(p)
    text=replace(text,'<span class="mark">P</span>','<img class="mark" src="icons/pla-brand.png" alt="PLA">')
    text=replace(text,'当前为单扩展开发版，模式使用内置 CoS 2.1.56 源码。无需另装 CoS 浏览器扩展。模式引擎由 PLA 桌面端启动和管理。此为候选构建，真实会话验收尚未完成。','模式引擎由 PLA 桌面端启动和管理。Goal、Loop 与 Plan 共享当前浏览器连接。')
    write(p,text)

    # Diagnostics retain every status/DOM id and controller, but use PLA's own
    # theme preference, logo and palette. No backend appearance overrides.
    p=extension/'popup.css'
    css='\n:root{'+declarations(LIGHT)+'--sans:'+FONT+';}\n'
    css+=":root[data-theme=dark]{color-scheme:dark;"+declarations(DARK)+"}\n:root[data-theme=light]{color-scheme:light}\n"
    css+="@media(prefers-color-scheme:dark){:root:not([data-theme=light]){"+declarations(DARK)+"}}\n"
    css+="""
.glyph{border-radius:8px;object-fit:contain} .card{border:1px solid var(--line);border-radius:12px}
.pill{border-radius:999px} .row:focus-visible,button:focus-visible{outline:2px solid var(--accent)}
html{max-width:100vw} .shell{border-radius:12px} h1{font-size:14px;font-weight:600;color:var(--ink)}
.caption{font-weight:600}.card{padding:0 12px}.actions button{border-radius:8px}
.row{min-width:0}.name{white-space:normal;overflow-wrap:anywhere}.meta{max-width:35%}
"""
    write(p,read(p)+css)
    p=extension/'popup.js'; text=read(p)
    a=text.index('const APP_APPEARANCE_KEY'); b=text.index('let overwriteEnabled',a)
    text=text[:a]+"""// Same local display preference used by PLA panel.html.
const plaTheme = value => {
  const root = document.documentElement;
  if (value === 'dark' || value === 'light') root.dataset.theme = value;
  else delete root.dataset.theme;
};
let plaThemeChanged = false;
chrome.storage.onChanged?.addListener?.((changes,area) => {
  if (area === 'local' && changes.theme) { plaThemeChanged=true; plaTheme(changes.theme.newValue); }
});
chrome.storage.local.get({theme:'system'}).then(row => { if(!plaThemeChanged) plaTheme(row.theme); }).catch(() => {});
\n"""+text[b:]
    text=text.replace('Chat On Steroids','PLA Desktop').replace('from CoS.', 'from PLA Desktop.')
    write(p,text)
    p=extension/'popup.html'; text=read(p)
    text=text.replace('Chat On Steroids','PLA Browser Companion').replace('CoS browser','PLA browser')
    text=replace(text,'class="glyph" src="icons/icon48.png"','class="glyph" src="icons/pla-brand.png"')
    text=text.replace('src="icons/icon32.png"','src="icons/pla-32.png"').replace('src="icons/icon48.png"','src="icons/pla-brand.png"')
    text=text.replace('Make sure PLA Browser Companion is open on this computer.','Make sure PLA Desktop and its integrated mode engine are running.')
    write(p,text)

    # The native ChatGPT surface and original recorder stay unchanged. Only
    # upstream extension-owned sheets/switches receive the PLA palette.
    p=extension/'overlay.css'
    css='\n/* PLA-owned colors, scoped to existing extension variables (never page colors). */\n'
    for theme,pal in [('light',LIGHT),('dark',DARK)]:
        css+=":root:root[data-clf-theme='"+theme+"']{"+declarations(pal,'--clf-app-',' !important')+'}\n'
    for theme,pal in [('light',LIGHT),('dark',DARK)]:
        css+=":root:root[data-pla-ui-theme='"+theme+"']{"+declarations(pal,'--clf-app-',' !important')+'}\n'
    write(p,read(p)+css)
    for p in sorted((extension/'_locales').glob('*/messages.json')):
        messages=json.loads(read(p))
        for key,row in messages.items():
            if key.startswith(('popup_','content_')) or key in ('extension_action_title','extension_name','extension_description'):
                row['message']=re.sub(r'\bCoS\b','PLA',row.get('message','').replace('Chat On Steroids','PLA Desktop').replace('CoS browser','PLA browser'))
        messages['extension_action_title']['message']='PLA Browser Companion'
        if p.parent.name=='zh_CN':
            messages['popup_app_not_running_help']['message']='请确认 PLA 桌面端及模式引擎已启动。扩展会自动连接。'
            messages['popup_version_mismatch_help']['message']='应用 v$1（协议 $2）；扩展 v$3（协议 $4）。请在扩展程序页面重新加载 PLA，并在当前任务完成后刷新 ChatGPT。'
        elif p.parent.name=='en':
            messages['popup_app_not_running_help']['message']='Make sure PLA Desktop and its mode engine are running. The extension connects automatically.'
            messages['popup_version_mismatch_help']['message']='App v$1 (protocol $2); extension v$3 (protocol $4). Reload the PLA extension and refresh ChatGPT after active work finishes.'
        write(p,json.dumps(messages,ensure_ascii=False,indent=2)+'\n')
    shutil.copy2(ROOT/'desktop/ui/brand-icon.png',extension/'icons/pla-brand.png')
    for size in (32,128):
        shutil.copy2(ROOT/f'desktop/src-tauri/icons/{size}x{size}.png',extension/f'icons/pla-{size}.png')
    p=extension/'manifest.json'; manifest=json.loads(read(p))
    manifest.update(name='PLA Browser Companion',description='PLA runtime monitor and integrated mode engine.',version_name='PLA Browser Companion / Mode engine 2.1.56',icons={'32':'icons/pla-32.png','128':'icons/pla-128.png'})
    manifest['action']['default_icon']={'32':'icons/pla-32.png','128':'icons/pla-128.png'}
    write(p,json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')


def package(source, output):
    source,output=source.resolve(),output.resolve()
    if output.exists() or source==output or source in output.parents or output in source.parents:
        raise ValueError('Use an independent new output directory')
    verify(source)
    metadata=json.loads(read(source/'PLA_COS_BACKEND_STAGE.json'))
    if metadata.get('ui_revision') or not metadata.get('plan'):
        raise ValueError('Expected original verified phase-7 resource')
    previous=metadata['packaged_files_sha256'].copy()
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-ui-stage-') as tmp:
        target=Path(tmp)/'resource'
        shutil.copytree(source,target)
        restyle(target/'extension')
        actual={p.relative_to(target).as_posix():sha(p) for p in target.rglob('*') if p.is_file() and p.name!='PLA_COS_BACKEND_STAGE.json'}
        allowed={'extension/'+n for n in ('pla-view.js','mode_view.js','panel.css','panel.html','panel.js','popup.css','popup.js','popup.html','overlay.css','manifest.json','icons/pla-brand.png','icons/pla-32.png','icons/pla-128.png')}
        allowed.update(n for n in previous if re.fullmatch(r'extension/_locales/[^/]+/messages\.json',n))
        changed={n for n in previous.keys()|actual.keys() if previous.get(n)!=actual.get(n)}
        if not changed or changed-allowed or previous.keys()-actual.keys():
            raise ValueError('Non-presentation artifact changed: '+str(sorted(changed-allowed)))
        old=json.loads(read(source/'extension/manifest.json'))
        new=json.loads(read(target/'extension/manifest.json'))
        def without_display_fields(manifest):
            # Compare everything, including optional permissions and future
            # manifest fields. Only these exact branding fields may differ.
            result={k:v for k,v in manifest.items() if k not in ('name','description','version_name','icons')}
            if 'action' in result:
                result['action']={k:v for k,v in result['action'].items() if k!='default_icon'}
            return result
        if without_display_fields(new)!=without_display_fields(old):
            raise ValueError('Extension authority or non-display manifest fields changed')
        metadata.update(ui_revision=REVISION,ui_changed_files=sorted(changed),
            ui_base_sha256=sha(source/'PLA_COS_BACKEND_STAGE.json'),
            extension_sha256={n.removeprefix('extension/'):h for n,h in actual.items() if n.startswith('extension/')},
            packaged_files_sha256=actual)
        write(target/'PLA_COS_BACKEND_STAGE.json',json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
        verify(target)
        target.rename(output)
    return dict(output=str(output),files=len(actual),changed=len(changed),backend_unchanged=True,ui_revision=REVISION)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(package(args.source,args.output)))
