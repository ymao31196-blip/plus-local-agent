"""Isolated R5 mode settings and Plan policy source/bundle. No process startup."""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from restyle_mode_engine import HERE,read,write,replace,sha

PLA_ORIGIN='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea'


def backend(source):
    main=source/'src/main'; shared=source/'src/shared'
    goal=main/'goal.ts'
    text=read(goal)
    matches=[line for line in text.splitlines() if "system: ['You are a task planner, not the executor." in line]
    if len(matches)!=1:raise ValueError('Missing unique original Plan prompt')
    line=matches[0]; literal=line.split('system: [',1)[1].rsplit('],',1)[0]
    write(shared/'pla-mode-settings.ts','// Exact original planner prompt, retained as the editable default.\nexport const PLA_DEFAULT_PLAN_PROMPT = '+literal+';\n')
    text="import { PLA_DEFAULT_PLAN_PROMPT } from '../shared/pla-mode-settings.js';\n"+replace(text,line,'''    system: [
      (settings.planPrompt ?? PLA_DEFAULT_PLAN_PROMPT) === PLA_DEFAULT_PLAN_PROMPT
        ? PLA_DEFAULT_PLAN_PROMPT.replace('2 to 12 substantial workflow stages', `2 to ${settings.planMaxStages ?? 12} substantial workflow stages`)
        : settings.planPrompt!,
      `Mandatory response protocol: Return action continue; reply must be a JSON string encoding {"stages":["implementation workflow","verification workflow"]}. The stages array must contain 2 to ${settings.planMaxStages ?? 12} nonempty strings and its JSON encoding must be under 12000 characters. Do not execute the plan. Preserve the user's original authorization limits.`
    ],''')
    text=replace(text,'stages.length > 12 || stages.some(stage =>', 'stages.length > (settings.planMaxStages ?? 12) || stages.some(stage =>')
    text=replace(text,"  backend: GoalBackend; model: string; provider: GoalEndpoint['kind'];","  backend: GoalBackend; model: string; provider: GoalEndpoint['kind']; automaticApp: 'none' | 'pla';")
    text=replace(text,"    provider: settings.provider.kind\n  };","    provider: settings.provider.kind, automaticApp: settings.automaticApp ?? 'none'\n  };")
    write(goal,text)
    p=shared/'types.ts';write(p,replace(read(p),'  helperReasoning?: ReasoningEffort;', '  helperReasoning?: ReasoningEffort;\n  planPrompt?: string;\n  planMaxStages?: number;\n  automaticApp?: \'none\' | \'pla\';'))
    p=main/'config.ts';text=read(p)
    text="import { PLA_DEFAULT_PLAN_PROMPT } from '../shared/pla-mode-settings.js';\n"+replace(text,
        "      helperReasoning: z.enum(REASONING_EFFORTS).optional().default('high').catch('high'),",
        "      helperReasoning: z.enum(REASONING_EFFORTS).optional().default('high').catch('high'),\n      planPrompt: z.string().trim().min(1).max(MAX_GOAL_SYSTEM_PROMPT_CHARS).optional().default(PLA_DEFAULT_PLAN_PROMPT).catch(PLA_DEFAULT_PLAN_PROMPT),\n      planMaxStages: z.number().int().min(2).max(12).optional().default(12).catch(12),\n      automaticApp: z.enum(['none','pla']).optional().default('none').catch('none'),")
    write(p,text)
    shutil.copy2(HERE/'pla_mode_settings_r5.ts',main/'pla-mode-settings.ts')
    p=main/'bridge.ts';text=read(p)
    anchor="  if (route.startsWith('/pla/plan/') && req.method === 'POST') {"
    text="import { plaModeSettingsRequest } from './pla-mode-settings.js';\n"+replace(text,anchor,f"""  if (route.startsWith('/pla/mode-settings/') && req.method === 'POST') {{
    const action = route.slice('/pla/mode-settings/'.length);
    const browser = browserOf(req);
    if (origin !== '{PLA_ORIGIN}' || !browser || staleCompanion(req) || notChosenBrowser(req))
      return json(res, 403, {{ error: 'mode_settings_browser_required' }}, origin);
    if (!['get','save','refresh_catalog'].includes(action)) return json(res, 404, {{error:'invalid_mode_settings_action'}}, origin);
    try {{ return json(res, 200, await plaModeSettingsRequest(action, await readBody(req, 512*1024)), origin); }}
    catch (error) {{ return json(res, 409, {{error: error instanceof Error ? error.message.slice(0,120) : 'mode_settings_failed'}}, origin); }}
  }}

"""+anchor)
    write(p,text)


def extension(ext):
    # Separate the PLA identity from CoS connector proofs. Only the exact
    # observed account app ID from the existing PLA display allowlist qualifies.
    p=ext/'usage.js';text=read(p)
    text=replace(text,'      const byName = new Map();\n      for (const hint of list.slice(0, 2000)) {','      const byName = new Map(), plaNames = new Set();\n      for (const hint of list.slice(0, 2000)) {')
    text=replace(text,"        if (!id || typeof hint.name !== 'string' || !(CORE_NAME.test(hint.name) || PLUGINS_NAME.test(hint.name))) continue;",
        "        if(id==='asdk_app_6ac9118036f4819196b7908f6809c9fc' && typeof hint.name==='string' && hint.name.length>0 && hint.name.length<=80) plaNames.add(hint.name);\n        if (!id || typeof hint.name !== 'string' || !(CORE_NAME.test(hint.name) || PLUGINS_NAME.test(hint.name))) continue;")
    text=replace(text,'      if ((!byName.size && !pluginList) || byName.size > 16) return;','      if ((!byName.size && !plaNames.size && !pluginList) || byName.size > 16) return;')
    text=replace(text,"      coreMention = { type: 'cos-core-mention', path: plain?.path ?? null, name: plain?.path ? CORE_APP_NAME : null, candidates, pluginList };",
        """      const plaCandidate=plaNames.size===1?{name:[...plaNames][0],path:'app://asdk_app_6ac9118036f4819196b7908f6809c9fc'}:
        !pluginList&&!plaNames.size?coreMention?.plaCandidate??null:null;
      coreMention = { type: 'cos-core-mention', path: plain?.path ?? null, name: plain?.path ? CORE_APP_NAME : null, candidates, pluginList, plaCandidate };""")
    write(p,text)
    p=ext/'content.js';text=read(p)
    text=replace(text,'  let coreCandidates = [];','  let coreCandidates = [], plaAutomaticCandidate = null;')
    text=replace(text,'    corePluginList = event.data.pluginList === true;',"""    const candidate=event.data.plaCandidate;
    plaAutomaticCandidate=candidate?.path==='app://asdk_app_6ac9118036f4819196b7908f6809c9fc'&&typeof candidate.name==='string'&&candidate.name.length>0&&candidate.name.length<=80?{path:candidate.path,name:candidate.name}:null;
    corePluginList = event.data.pluginList === true;""")
    text=replace(text,'  function currentCoreMention() {',"""  function currentPlaAutomaticMention() {
    return goalConfig?.automaticApp==='pla'&&plaAutomaticCandidate?{...plaAutomaticCandidate}:null;
  }
  function currentCoreMention() {""")
    text=replace(text,'sendSubmittedText(sendingTarget, true, null, null, matchesSubmittedUser, null, null, null);','sendSubmittedText(sendingTarget, true, null, null, matchesSubmittedUser, null, null, currentPlaAutomaticMention());')
    text=replace(text,'}, null, matchesSubmittedUser, null, null, null);\n      if (!onDocument() || !sendAttempted) return;','}, null, matchesSubmittedUser, null, null, currentPlaAutomaticMention());\n      if (!onDocument() || !sendAttempted) return;')
    text=replace(text,'        : input.recovery || agent ? currentCoreMention()','        : input.recovery || agent ? currentCoreMention()\n          : input.finishOwner || input.authoredSource === \'objective\' || input.authoredSource === \'none\' && input.mode === \'finish\' ? currentPlaAutomaticMention()')
    write(p,text)
    # Plan's UI reports only what it actually observed from its request/queue.
    p=ext/'mode_view.js';text=read(p)
    text=replace(text,"let busy = false, notice = '', name = null, planControl = null;","let busy = false, notice = '', name = null, planControl = null, planNotice = '';")
    text=replace(text,"name = s.conversationId; notice = '';","name = s.conversationId; notice = ''; planNotice = '';")
    text=replace(text,"busy = true; notice = ''; const control =","busy = true; notice = ''; planNotice = ''; const control =")
    text=replace(text,"if (snapshot().conversationId === s.conversationId) notice = message || '';","if (snapshot().conversationId === s.conversationId) {notice = message || '';planNotice = notice;}")
    text=replace(text,"    return Object.freeze({render,snapshot,dialogOpen:dialogs.isOpen,cancelDialogs:dialogs.cancel});",'''    function activitySnapshot(here) {
      const s=snapshot();
      if(!here||!s.available||s.conversationId!==here)return null;
      if(planControl?.conversationId===here||planNotice&&s.mode==='chat'){
        return {kind:'plan',mode:'Plan',stage:planControl?.conversationId===here?preview.textContent:'上次 Plan：'+planNotice,detail:'入队不等于执行完成',body:'',steps:[],at:null,done:false};
      }
      if(['goal','loop'].includes(s.mode))return {kind:'mode-setting',mode:s.mode==='loop'?'Loop':'Goal',stage:preview.textContent,detail:s.reason||'',body:'',steps:[],at:null,done:false};
      return null;
    }
    return Object.freeze({render,snapshot,activitySnapshot,dialogOpen:dialogs.isOpen,cancelDialogs:dialogs.cancel});''')
    write(p,text)
    p=ext/'pla-view.js';text=read(p)
    text=replace(text,'    const stage=status?.stage||null;','    const stage=status?.stage||(typeof modeView!== "undefined"?modeView.activitySnapshot?.(here):null)||null;')
    text=replace(text,'    const kind=stage&&!status.native?"mode":"tools";','    const kind=stage&&!status?.native?"mode":"tools";\n    if(typeof preview!=="undefined")preview.hidden=kind==="mode";')
    text=replace(text,'stagePort?.claim(here,host,stage?.kind||null);','stagePort?.claim(here,host,status?.stage?.kind||null);')
    write(p,text)
    p=ext/'background.js';text=read(p)
    anchor="  async pla_plan(message, _sender, source) {"
    text=replace(text,anchor,'''  async pla_mode_settings_r5(message, sender) {
    if(sender?.id!==chrome.runtime.id || sender.tab || sender.url!==chrome.runtime.getURL('panel.html') || globalThis.__cosBrowserWorker)
      return {ok:false,error:'mode_settings_panel_required'};
    const action=message.action;
    if(!['get','save','refresh_catalog'].includes(action))return {ok:false,error:'invalid_mode_settings_action'};
    await load();
    return call('/pla/mode-settings/'+action,{method:'POST',body:JSON.stringify(message.body||{})});
  },
'''+anchor)
    write(p,text)
    p=ext/'panel.html';text=read(p);anchor='    <div id="notice" role="status"></div>'
    text=replace(text,anchor,anchor+'\n'+read(HERE/'pla_mode_settings_r5_panel.html').rstrip())
    text=replace(text,'<script src="panel.js"></script>','<script src="panel.js"></script><script src="pla-mode-settings.js"></script>')
    write(p,text);shutil.copy2(HERE/'pla_mode_settings_r5_panel.js',ext/'pla-mode-settings.js')
    p=ext/'panel.css';write(p,read(p)+'\n#pla-ms-fields{border:0;padding:0;margin:8px 0;min-width:0;display:grid;gap:10px}#pla-ms-fields label{display:grid;gap:4px;min-width:0}#pla-ms-fields select,#pla-ms-fields input{max-width:100%;min-width:0}#pla-ms-fields input{background:var(--bg);color:var(--text);border:1px solid var(--line);padding:6px;border-radius:6px}\n')


def package(backend_base,ui_base,output):
    backend_base,ui_base,output=backend_base.resolve(),ui_base.resolve(),output.resolve()
    if output.exists() or any(output==p or output in p.parents or p in output.parents for p in (backend_base,ui_base)):
        raise ValueError('Use independent new output')
    meta=json.loads(read(backend_base/'PLA_COS_BACKEND_STAGE.json'))
    ui=json.loads(read(ui_base/'PLA_R5_DEV_STAGE.json'))
    if meta.get('upstream_commit')!='ebbf2ba70da9ff79e6e98af772acf7556b36f907' or not meta.get('plan') or ui.get('revision')!='pla-ui-5-dev':raise ValueError('Unexpected stage')
    original=meta['backend_original_sha256']|meta['boundary_sha256']
    for name,digest in original.items():
        if sha(backend_base/'source'/name)!=digest:raise ValueError('Source drift: '+name)
    for name,digest in ui['extension_sha256'].items():
        if sha(ui_base/'extension'/name)!=digest:raise ValueError('UI drift: '+name)
    deps=Path(meta['locked_dependencies']);esbuild=deps/'esbuild/lib/main.js'
    if not esbuild.is_file():raise ValueError('Locked source dependencies missing')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-r5-settings-') as temp:
        target=Path(temp)/'dev';target.mkdir();source=target/'source';ext=target/'extension';app=target/'app';app.mkdir()
        shutil.copytree(backend_base/'source',source);shutil.copytree(ui_base/'extension',ext)
        before={p.relative_to(source).as_posix():sha(p) for p in source.rglob('*') if p.is_file()}
        backend(source);extension(ext)
        after={p.relative_to(source).as_posix():sha(p) for p in source.rglob('*') if p.is_file()}
        changed={k for k in before.keys()|after.keys() if before.get(k)!=after.get(k)}
        if changed!={'src/main/goal.ts','src/main/config.ts','src/main/bridge.ts','src/main/pla-mode-settings.ts','src/shared/types.ts','src/shared/pla-mode-settings.ts'}:raise ValueError('Unexpected change: '+str(changed))
        opts={'entryPoints':[str(source/'src/main/pla-mode-sidecar.ts')],'outfile':str(app/'engine.cjs'),'bundle':True,'platform':'node','format':'cjs','target':'node22','packages':'external','logLevel':'warning'}
        subprocess.run(['node','-e',"require(process.argv[1]).buildSync(JSON.parse(process.argv[2]))",str(esbuild),json.dumps(opts)],check=True,cwd=source)
        for file in (app/'engine.cjs',ext/'background.js',ext/'pla-mode-settings.js',ext/'content.js',ext/'usage.js',ext/'mode_view.js',ext/'pla-view.js'):
            subprocess.run(['node','--check',str(file)],check=True)
        write(target/'PLA_R5_SETTINGS_DEV_STAGE.json',json.dumps(dict(dev_only=True,source_changed=sorted(changed),source_sha256=after,engine_sha256=sha(app/'engine.cjs'),extension_sha256={p.relative_to(ext).as_posix():sha(p) for p in ext.rglob('*') if p.is_file()},parent_ui_sha256=sha(ui_base/'PLA_R5_DEV_STAGE.json'),parent_backend_sha256=sha(backend_base/'PLA_COS_BACKEND_STAGE.json')),indent=2)+'\n')
        target.rename(output)
    return str(output)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('backend','ui','output'):p.add_argument('--'+key,required=True,type=Path)
    a=p.parse_args();print(package(a.backend,a.ui,a.output))
