"""Real isolated Mode Engine, synthetic decision receipts: no browser/site access."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time
import uuid
from urllib.request import Request
from urllib.error import HTTPError
from test_backend_sidecar import A, B, ORIGIN, opener
from desktop_runtime.mode_engine import ModeEngineProcess

BROWSER='ab0123456789abcdef0123456789abcd'
CLIENT='fixture-human-pause-owner'

def projection_and_retention(candidate):
    # Execute the exact shipped functions, not replicas, without a browser or
    # hundreds of synthetic conversations in the actual engine.
    js = r"""
const fs=require('node:fs'),assert=require('node:assert/strict'),vm=require('node:vm'),path=require('node:path');
const root=process.argv[1],engine=fs.readFileSync(path.join(root,'app/engine.cjs'),'utf8'),
content=fs.readFileSync(path.join(root,'extension/content.js'),'utf8');
const section=(text,a,b)=>{const i=text.indexOf(a),j=text.indexOf(b,i+1);assert.ok(i>=0&&j>i);return text.slice(i,j);};
const ctx=vm.createContext({goalOutcomes:new Map(),MAX_GOAL_OUTCOMES:400,GOAL_OUTCOMES_STATE:'goal-outcomes',
  writeDurableSoon(){},goalObjectiveFor(){return '';}});
vm.runInContext(section(engine,'function snapshotGoalOutcomes()','async function humanPauseAllows(')+
  section(engine,'function noteGoalMet(draft)','function serialGoalSwitch(work)'),ctx);
const held={conversationId:'held-00001',turnId:'held-turn',model:'fixture',backend:'chatgpt',at:1,
  humanPause:{reason:'approval',sourceSeq:5,questionId:'question'}};
const history=Array.from({length:401},(_,i)=>({conversationId:'history-'+i,turnId:'done',model:'fixture',backend:'chatgpt',at:i+2}));
ctx.snapshot={version:1,outcomes:[held,...history]};
vm.runInContext('restoreGoalOutcomes(snapshot)',ctx);
assert.equal(ctx.goalOutcomes.get(held.conversationId).humanPause.reason,'approval');
vm.runInContext('noteGoalMet({conversationId:"new-complete",turnId:"done",model:"fixture",backend:"chatgpt"})',ctx);
assert.equal(ctx.goalOutcomes.size,401);
assert.ok(ctx.goalOutcomes.get(held.conversationId).humanPause);
vm.runInContext('forgetGoalOutcome("held-00001")',ctx);assert.ok(ctx.goalOutcomes.has(held.conversationId));
vm.runInContext('forgetGoalOutcome("held-00001",true)',ctx);assert.ok(!ctx.goalOutcomes.has(held.conversationId));
const view=vm.createContext({});vm.runInContext(section(content,'  function goalStageView(goal) {','    const draft = goal.draft || null;')+'}',view);
const projection=vm.runInContext('goalStageView({enabled:true,humanPause:{reason:"approval"},roundBudget:{blocked:"limit"}})',view);
assert.equal(projection.kind,'goal-human-pause');assert.equal(projection.body,'');assert.equal(projection.done,false);
assert.ok(projection.detail.includes('approval')&&projection.detail.includes('Goal')===false);
console.log('PASS active human hold survives completed-history eviction and restore; objective edit does not clear; explicit cancellation clears; projected pause has no prepared-send body');
"""
    subprocess.run(['node','-e',js,str(candidate)],check=True)


def run(candidate):
    projection_and_retention(candidate)
    with tempfile.TemporaryDirectory(prefix='pla-r5-human-pause-test-') as tmp:
        engine=ModeEngineProcess(candidate,Path(tmp)/'data',port=0,require_portable=True)
        token=None
        seen=set()
        def req(route,body=None,expected=200):
            h={'X-Extension-Protocol':'16','X-Extension-Version':'2.1.56','X-Extension-Host':'browser',
               'X-Extension-Browser':BROWSER,'X-Pla-Round-Protocol':'1','Origin':ORIGIN,'Content-Type':'application/json'}
            if token:h['Authorization']='Bearer '+token
            try:
                with opener.open(Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,
                        data=None if body is None else json.dumps(body).encode(),headers=h),timeout=12) as r:
                    code=r.status;data=json.load(r)
            except HTTPError as e:code=e.code;data=json.load(e)
            assert code==expected,(route,code,data)
            return data
        def wait(f):
            end=time.monotonic()+35
            while time.monotonic()<end:
                if v:=f():return v
                time.sleep(.15)
            raise AssertionError('timed out waiting for expected state')
        def state(chat,client=CLIENT):
            return req('/activity?conversationId='+chat+'&goalClient='+client)['goal']
        def seed(chat,turn,text,new_human=True):
            now=int(time.time()*1000)
            req('/events',{'conversationId':chat,'events':[
                *([{'kind':'user_message','time':now,'text':text,'messageId':str(uuid.uuid4()),'authoredNow':True}] if new_human else []),
                {'kind':'turn_start','time':now,'turnId':turn},
                {'kind':'assistant_message','time':now,'turnId':turn,'messageId':str(uuid.uuid4()),
                 'text':'Synthetic completed reply for '+turn,'state':'final','final':True,'goalEligible':True,'activeNow':True},
                {'kind':'turn_end','time':now,'turnId':turn,'outcome':'completed'}]})
        def start(chat,turn,expected=200):
            return req('/goal/draft',{'conversationId':chat,'turnId':turn,'clientId':CLIENT,'terminalRequired':True},expected)
        def helper(action,reply='',review=False,prompt=None):
            row=wait(lambda:next((r for r in req('/status').get('inputs',[]) if r.get('lifetime')=='temporary-planner'
                                  and not r.get('close') and r['id'] not in seen),None))
            seen.add(row['id'])
            args={'id':row['id'],'owner':'r5-human-pause-fixture','conversationId':None}
            claim=req('/input/claim',args)['input']
            assert ('PLA Finish independent review' in str(claim))==review,claim
            assert 'Human intervention rule' in str(claim),claim
            if prompt:assert prompt in str(claim),claim
            assert claim['model']=='fixture-pause-model' and claim['reasoningEffort']=='low'
            assert req('/input/claim',dict(args,authorize=True))['ok']
            assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
            assert req('/input/answer',dict(args,response=json.dumps({'action':action,'reply':reply})))['ok']
        def paused(chat,reason):
            def check():
                g=state(chat)
                if g.get('humanPause',None) and g['humanPause']['reason']==reason:
                    return g
                if g.get('draft',{} ) and g['draft'].get('stage')=='failed':raise AssertionError(g['draft'])
            g=wait(check)
            assert g['enabled'] and not g['pending'] and not (g.get('draft') or {}).get('reply'),g
            return g
        try:
            ready=engine.start();assert ready['port']>=49152
            token=req('/pair',{'reuse':True})['token']
            req('/pla/mode-settings/refresh_catalog',{})
            nonce=wait(lambda:(req('/status').get('modelCatalogRequest') or {}).get('nonce'))
            req('/models',{'nonce':nonce,'models':[{'id':'fixture-pause-model','label':'Pause fixture','efforts':['low','high']}]})
            s=req('/pla/mode-settings/get',{})
            req('/pla/mode-settings/save',{'revision':s['revision'],'settings':dict(s['settings'],helperModel='fixture-pause-model',helperReasoning='low',goalRoundLimit=2,
                prompt='Ordinary fixture prompt: use stop or continue.',objectivePrompt='Explicit fixture prompt: use stop or continue.')})
            seed(A,'pause-original','Please wait for my explicit approval before local work.')
            req('/settings',{'conversationId':A,'goal':True})
            start(A,'pause-original');helper('pause','Waiting for explicit human approval.',prompt='Ordinary fixture prompt')
            g=paused(A,'Waiting for explicit human approval.')
            assert g['roundBudget']['confirmed']==0 and not state(B).get('humanPause')
            assert start(A,'pause-original',409)['error'] in ('goal_waiting_human','goal_reply_not_pending')
            print('PASS pause: no send/no budget/no completion; same turn fenced; another conversation unpaused',flush=True)
            assert engine.stop();engine.start();assert req('/pair',{'reuse':True})['token']==token
            assert paused(A,'Waiting for explicit human approval.')['roundBudget']['confirmed']==0
            assert start(A,'pause-original',409)['error'] in ('goal_waiting_human','goal_reply_not_pending')
            # No new user message -> an invented turn must not unlock the pause.
            assert start(A,'not-a-real-new-turn',409)['error'] in ('goal_waiting_human','goal_reply_not_pending')
            seed(A,'late-final-only','',new_human=False)
            assert start(A,'late-final-only',409)['error'] in ('goal_waiting_human','goal_reply_not_pending')
            assert paused(A,'Waiting for explicit human approval.')['roundBudget']['confirmed']==0
            time.sleep(.05)
            seed(A,'pause-human-next','I approve. Please continue now.')
            wait(lambda:(state(A).get('pending') or {}).get('turnId')=='pause-human-next')
            start(A,'pause-human-next');helper('continue','Complete the newly authorized synthetic task.')
            g=wait(lambda:g if (g:=state(A)).get('draft') and g['draft']['stage']=='ready' else None)
            assert not g.get('humanPause') and g['roundBudget']['confirmed']==0
            d=g['draft'];ack={'conversationId':A,'token':d['token'],'clientId':CLIENT}
            assert req('/pla/goal-rounds/reserve',ack)['reserved']
            assert req('/goal/ack',dict(ack,confirmedSent=True))['acknowledged']
            assert state(A)['roundBudget']['confirmed']==1
            print('PASS restart persistence and actual new human turn resumes Goal without reset; successful send increments exactly once',flush=True)
            seed(B,'pause-finish-review','Check before completing. Human approval may be needed.')
            req('/settings',{'conversationId':B,'goal':True})
            req('/goal/objective',{'conversationId':B,'mode':'goal','text':'Explicit fixture objective'})
            start(B,'pause-finish-review');helper('stop',prompt='Explicit fixture prompt');helper('pause','Need a human to verify the approval.',review=True)
            assert paused(B,'Need a human to verify the approval.')['roundBudget']['confirmed']==0
            req('/goal/objective',{'conversationId':B,'mode':'goal','text':'Explicit fixture objective clarified'})
            assert paused(B,'Need a human to verify the approval.')['roundBudget']['confirmed']==0
            seed(B,'pause-explicit-next','I have not yet received the approval.')
            wait(lambda:(state(B).get('pending') or {}).get('turnId')=='pause-explicit-next')
            start(B,'pause-explicit-next');helper('pause','Approval is still required.',prompt='Explicit fixture prompt')
            assert paused(B,'Approval is still required.')['roundBudget']['confirmed']==0
            assert not state(A).get('humanPause') and state(A)['roundBudget']['confirmed']==1
            print('PASS explicit Goal and custom prompt; independent Finish review can pause; objective edit retains hold; new manual turn can pause again; budgets and conversations isolated',flush=True)
        finally:
            engine.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidate',required=True,type=Path)
    run(p.parse_args().candidate)
