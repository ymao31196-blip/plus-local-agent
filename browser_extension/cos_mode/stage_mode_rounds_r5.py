"""R5 receipt-bound Goal/Loop round budget on top of the verified settings stage.

No production data or account. A native send may never exceed the budget or
be guessed successful; uncertain receipts pause rather than count as rounds.
"""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from restyle_mode_engine import HERE,read,write,replace,sha


def integrate(target):
    main=target/'source/src/main';shared=target/'source/src/shared';ext=target/'extension'
    shutil.copy2(HERE/'pla_goal_rounds_r5.ts',main/'pla-goal-rounds.ts')
    p=shared/'types.ts';write(p,replace(read(p),"  automaticApp?: 'none' | 'pla';","  automaticApp?: 'none' | 'pla';\n  goalRoundLimit?: number | null;\n  loopRoundLimit?: number | null;"))
    p=main/'config.ts';write(p,replace(read(p),"      automaticApp: z.enum(['none','pla']).optional().default('none').catch('none'),","      automaticApp: z.enum(['none','pla']).optional().default('none').catch('none'),\n      goalRoundLimit: z.number().int().min(1).max(10000).nullable().optional().default(null).catch(null),\n      loopRoundLimit: z.number().int().min(1).max(10000).nullable().optional().default(null).catch(null),"))
    p=main/'pla-mode-settings.ts';text=read(p)
    text=replace(text,"    automaticApp: goal.automaticApp ?? 'none'","    automaticApp: goal.automaticApp ?? 'none',goalRoundLimit:goal.goalRoundLimit??null,loopRoundLimit:goal.loopRoundLimit??null")
    text=replace(text,"    automaticApp:z.enum(['none','pla'])","    automaticApp:z.enum(['none','pla']),goalRoundLimit:z.number().int().min(1).max(10000).nullable(),loopRoundLimit:z.number().int().min(1).max(10000).nullable()")
    write(p,text)
    p=main/'goal.ts';text=read(p)
    text="import { createHash } from 'node:crypto';\nimport { plaRoundStatus } from './pla-goal-rounds.js';\n"+text
    text=replace(text,"type GoalSwitchRow = { enabled: boolean; mode: GoalMode; afterTurn?: boolean; at: number;","type GoalSwitchRow = { enabled: boolean; mode: GoalMode; afterTurn?: boolean; at: number; roundEpoch?: number;")
    text=replace(text,"goalSwitches.set(raw.conversationId, { enabled: raw.role === 'decision' ? false : raw.enabled, mode: raw.mode, at,","goalSwitches.set(raw.conversationId, { enabled: raw.role === 'decision' ? false : raw.enabled, mode: raw.mode, at, roundEpoch:Number.isSafeInteger(raw.roundEpoch)&&raw.roundEpoch!>0?raw.roundEpoch:at,")
    text=replace(text,"        afterTurn: afterTurn ?? before?.afterTurn ?? false, at: Date.now() });","        afterTurn: afterTurn ?? before?.afterTurn ?? false, at: Date.now(), roundEpoch:before&&was.mode===next.mode&&(was.enabled||!next.enabled)?(before.roundEpoch??before.at):Date.now() });")
    anchor="export function goalArmedFor(conversationId: string): boolean {"
    text=replace(text,anchor,"""export function plaRoundContext(conversationId:string) {
  const row=goalSwitches.get(conversationId),mode=row?.mode??goalDrivingMode(conversationId);
  const runKey=createHash('sha256').update(JSON.stringify([row?.roundEpoch??row?.at??0,mode,goalObjectiveFor(conversationId)])).digest('hex');
  const limit=(mode==='loop'?getConfig().goal.loopRoundLimit:getConfig().goal.goalRoundLimit)??null;
  return {runKey,limit,status:plaRoundStatus(conversationId,runKey,limit)};
}

"""+anchor)
    text=replace(text,"    if (reply.state !== 'pending' || now - reply.acceptedAt >= GOAL_REPLY_TTL_MS) continue;\n    owed.push({","    if (reply.state !== 'pending' || now - reply.acceptedAt >= GOAL_REPLY_TTL_MS || plaRoundContext(reply.conversationId).status.blocked) continue;\n    owed.push({")
    write(p,text)
    p=main/'pla-mode-sidecar.ts';text=read(p)
    text="import { restorePlaGoalRounds } from './pla-goal-rounds.js';\n"+replace(text,'  await restoreChatModels();','  await restoreChatModels();\n  await restorePlaGoalRounds();')
    write(p,text)
    p=main/'bridge.ts';text=read(p)
    text="import { plaRoundContext } from './goal.js';\nimport { reservePlaRound,releasePlaRound,confirmPlaRound } from './pla-goal-rounds.js';\n"+text
    cors='x-extension-browser, x-extension-host, x-extension-engine'
    if text.count(cors)!=2:raise ValueError('Unexpected CORS anchors')
    text=text.replace(cors,cors+', x-pla-round-protocol')
    text=replace(text,"      let draft = superseded || silenceSuppressed ? null : goalViewFor(id, goalClient);","      let draft = superseded || silenceSuppressed || req.headers['x-pla-round-protocol']!=='1' ? null : goalViewFor(id, goalClient);")
    text=replace(text,'      ...goalProgressFor(goalModeFor(id), draft),','      ...goalProgressFor(goalModeFor(id), draft),\n      roundBudget:plaRoundContext(id).status,')
    text=replace(text,"    if (!goalActiveFor(id)) return goalJson(res, 409, { error: 'goal_disabled' }, origin);","    if (!goalActiveFor(id)) return goalJson(res, 409, { error: 'goal_disabled' }, origin);\n    if(req.headers['x-pla-round-protocol']!=='1')return goalJson(res,409,{error:'pla_round_protocol_required',retryable:false},origin);\n    if(plaRoundContext(id).status.blocked) return goalJson(res,409,{error:'pla_round_budget_paused',retryable:false},origin);")
    anchor="  if (route === '/goal/ack' && req.method === 'POST') {"
    text=replace(text,anchor,"""  if ((route === '/pla/goal-rounds/reserve'||route==='/pla/goal-rounds/release')&&req.method==='POST') {
    if(origin!=='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea'||!browserOf(req)||staleCompanion(req)||notChosenBrowser(req)||req.headers['x-pla-round-protocol']!=='1')
      return goalJson(res,403,{error:'round_browser_required'},origin);
    const body=await readBody(req) as Record<string,unknown>;
    const id=conversationId(body?.conversationId),token=typeof body?.token==='string'?body.token:'',clientId=typeof body?.clientId==='string'?body.clientId:'';
    if(!id||!token||token.length>256||!clientId||clientId.length>100)return goalJson(res,400,{error:'bad_round_reservation'},origin);
    try{
      if(route.endsWith('/release'))return goalJson(res,200,{released:await releasePlaRound(id,token,clientId)},origin);
      const ready=goalViewFor(id,clientId);
      if(!goalActiveFor(id)||!ready||ready.token!==token||ready.stage!=='ready')return goalJson(res,409,{error:'round_draft_not_ready'},origin);
      const context=plaRoundContext(id);
      const reserved=await reservePlaRound(id,context.runKey,token,clientId,context.limit);
      const current=goalViewFor(id,clientId),latest=plaRoundContext(id);
      if(reserved&&(!goalActiveFor(id)||current?.token!==token||current.stage!=='ready'||latest.runKey!==context.runKey||
          latest.limit!==null&&latest.status.confirmed>=latest.limit)){
        await releasePlaRound(id,token,clientId);
        return goalJson(res,409,{error:'round_authority_changed'},origin);
      }
      return goalJson(res,reserved?200:409,{reserved,...(!reserved?{error:'pla_round_budget_paused'}:{})},origin);
    }catch{return goalJson(res,503,{error:'round_ledger_not_durable'},origin);}
  }

"""+anchor)
    text=replace(text,"      return goalJson(res, 200, { acknowledged: await ackGoalDraftNow(id, token, clientId) }, origin);","      if(body['confirmedSent']===true){\n        if(origin!=='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea'||!browserOf(req)||staleCompanion(req)||notChosenBrowser(req)||req.headers['x-pla-round-protocol']!=='1') return goalJson(res,403,{error:'round_browser_required'},origin);\n        await confirmPlaRound(id,token,clientId);\n      }\n      return goalJson(res, 200, { acknowledged: await ackGoalDraftNow(id, token, clientId) }, origin);")
    write(p,text)
    p=ext/'background.js';text=read(p)
    text=replace(text,"    'x-extension-protocol': String(BRIDGE_PROTOCOL),","    'x-extension-protocol': String(BRIDGE_PROTOCOL),\n    'x-pla-round-protocol':'1',")
    text=replace(text,'  async goal_ack(message, _sender, source) {',"""  async pla_goal_round(message, _sender, source) {
    await load();
    if(!ownsDocument(source)||!['reserve','release'].includes(message.action))return {ok:false,error:'stale_document'};
    const result=await call('/pla/goal-rounds/'+message.action,{method:'POST',body:JSON.stringify({conversationId:message.conversationId,token:message.token,clientId:String(source.tab)}),isCurrent:()=>ownsDocument(source)});
    return ownsDocument(source)?result:{ok:false,error:'stale_document'};
  },
  async goal_ack(message, _sender, source) {""")
    text=replace(text,"        ...(message.nativeBusy === true ? { nativeBusy: true } : {}),\n        clientId: String(source.tab)","        ...(message.nativeBusy === true ? { nativeBusy: true } : {}),\n        ...(message.confirmedSent===true?{confirmedSent:true}:{}),\n        clientId: String(source.tab)")
    text=replace(text,"    'goal_ack',\n    'goal_objective',","    'goal_ack',\n    'pla_goal_round',\n    'goal_objective',")
    write(p,text)
    p=ext/'content.js';text=read(p)
    text=replace(text,"        goalConfig.hasKey === true &&","        goalConfig.hasKey === true &&\n        (!goalConfig.roundBudget?.blocked || (goalBusy&&goalConfig.roundBudget.blocked==='receipt')) &&")
    text=replace(text,"      await ask({ type: 'goal_ack', conversationId, token: draft.token }).catch(() => undefined);\n      return;\n    }\n    if (goalWasSpent","      await ask({ type: 'goal_ack', conversationId, token: draft.token, confirmedSent:true }).catch(() => undefined);\n      return;\n    }\n    if(goalConfig?.roundBudget?.blocked)return;\n    if (goalWasSpent")
    text=replace(text,"        // The page inserted this reply, and ChatGPT stores inserted text Markdown-escaped: a raw","""        // Durable reservation follows every original send-authorization condition.
        const permit=await ask({type:'pla_goal_round',action:'reserve',conversationId:target,token:draft.token});
        if(!permit?.ok||permit.data?.reserved!==true)return false;
        if(!sendCurrent()||!current()||sourceBusy()){
          await ask({type:'pla_goal_round',action:'release',conversationId:target,token:draft.token}).catch(()=>undefined);
          return false;
        }
        // The page inserted this reply, and ChatGPT stores inserted text Markdown-escaped: a raw""")
    text=replace(text,"      rememberGoalSpent(target, draft.token);\n      await ask({ type: 'goal_ack', conversationId: target, token: draft.token }).catch(() => undefined);","      rememberGoalSpent(target, draft.token);\n      await ask({ type: 'goal_ack', conversationId: target, token: draft.token, confirmedSent:true }).catch(() => undefined);")
    text=replace(text,"      }, null, matchesSubmittedUser, null, null, currentPlaAutomaticMention());\n      if (!onDocument() || !sendAttempted) return;","      }, (user,chat)=>chat===target&&typeof user.id==='string'&&!!user.id, matchesSubmittedUser, 30000, null, currentPlaAutomaticMention(), since=>sentRequestSince(since,forEpoch), false, onDocument);\n      if (!onDocument() || !sendAttempted) return;")
    text=replace(text,"    if (!goal) return null;\n    const draft = goal.draft || null;","""    if (!goal) return null;
    const budget=goal.roundBudget;
    if(budget?.blocked&&(goal.enabled===true||(!goal.own&&goal.objective))){
      const detail='已确认续发 '+budget.confirmed+' / '+(budget.limit??'不限');
      return {kind:'goal-budget',stage:budget.blocked==='limit'?'已达到续发轮数上限（暂停）':budget.blocked==='receipt'?'等待续发回执，不会自动重发':'续发账本需要检查',detail,body:'',steps:[],at:null,done:false};
    }
    const draft = goal.draft || null;""")
    text=replace(text,"kind: view.kind, stage: String(view.stage || ''), detail: String(view.detail || ''),","kind: view.kind, stage: String(view.stage || ''), detail: [String(view.detail || ''),view.kind.startsWith('goal')&&view.kind!=='goal-budget'&&goalConfig?.roundBudget?'已确认续发 '+goalConfig.roundBudget.confirmed+' / '+(goalConfig.roundBudget.limit??'不限'):''].filter(Boolean).join(' · '),")
    write(p,text)
    p=ext/'panel.html';text=read(p)
    text=replace(text,'        <button type="button" id="pla-ms-save">保存模式设置</button>','''        <label>Goal 最大续发轮数（留空不限）<input id="pla-ms-goalRoundLimit" type="number" min="1" max="10000" step="1"></label>
        <label>Loop 最大续发轮数（留空不限）<input id="pla-ms-loopRoundLimit" type="number" min="1" max="10000" step="1"></label>
        <p class="muted">达到上限后暂停而不是完成；增加上限可继续。仅计入已确认发送。回执不明确时请先检查当前聊天，避免重复发送。</p>
        <button type="button" id="pla-ms-save">保存模式设置</button>''')
    write(p,text)
    p=ext/'pla-mode-settings.js';text=read(p)
    text=replace(text,"      $('automaticApp').value=data.settings.automaticApp;","      $('automaticApp').value=data.settings.automaticApp;\n      for(const key of ['goalRoundLimit','loopRoundLimit'])$(key).value=data.settings[key]??'';")
    text=replace(text,"    settings.automaticApp=$('automaticApp').value;","    settings.automaticApp=$('automaticApp').value;\n    for(const key of ['goalRoundLimit','loopRoundLimit']){if(!$(key).checkValidity()){note('最大轮数应为 1–10000 或留空。');return;}settings[key]=$(key).value===''?null:Number($(key).value);}")
    write(p,text)


def package(source,baseline,output):
    source,baseline,output=(p.resolve() for p in (source,baseline,output))
    if output.exists() or any(output==p or p in output.parents or output in p.parents for p in (source,baseline)):raise ValueError('Use independent new output')
    meta=json.loads(read(source/'PLA_R5_SETTINGS_DEV_STAGE.json'))
    assert meta['dev_only']
    for folder,key in [('source','source_sha256'),('extension','extension_sha256')]:
        for name,digest in meta[key].items():
            if sha(source/folder/name)!=digest:raise ValueError('Parent drift: '+name)
    original=json.loads(read(baseline/'PLA_COS_BACKEND_STAGE.json'));esbuild=Path(original['locked_dependencies'])/'esbuild/lib/main.js'
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-r5-rounds-') as temp:
        target=Path(temp)/'dev';target.mkdir();(target/'app').mkdir()
        shutil.copytree(source/'source',target/'source');shutil.copytree(source/'extension',target/'extension')
        integrate(target)
        opts={'entryPoints':[str(target/'source/src/main/pla-mode-sidecar.ts')],'outfile':str(target/'app/engine.cjs'),'bundle':True,'platform':'node','format':'cjs','target':'node22','packages':'external','logLevel':'warning'}
        subprocess.run(['node','-e',"require(process.argv[1]).buildSync(JSON.parse(process.argv[2]))",str(esbuild),json.dumps(opts)],check=True,cwd=target/'source')
        for path in [target/'app/engine.cjs',*(target/'extension'/p for p in ['background.js','content.js','pla-mode-settings.js'])]:subprocess.run(['node','--check',str(path)],check=True)
        result=dict(dev_only=True,source_sha256={p.relative_to(target/'source').as_posix():sha(p) for p in (target/'source').rglob('*') if p.is_file()},extension_sha256={p.relative_to(target/'extension').as_posix():sha(p) for p in (target/'extension').rglob('*') if p.is_file()},engine_sha256=sha(target/'app/engine.cjs'),parent_sha256=sha(source/'PLA_R5_SETTINGS_DEV_STAGE.json'))
        write(target/'PLA_R5_SETTINGS_DEV_STAGE.json',json.dumps(result,indent=2)+'\n');target.rename(output)
    return str(output)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('source','baseline','output'):p.add_argument('--'+key,required=True,type=Path)
    a=p.parse_args();print(package(a.source,a.baseline,a.output))
