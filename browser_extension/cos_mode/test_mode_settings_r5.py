"""R5 settings and Plan bounds against isolated Electron and synthetic helper receipts.
No production port, data, browser profile, network account, or native sends.
"""
import argparse
import json
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from urllib.request import Request
from urllib.error import HTTPError
from restyle_mode_engine import sha
from test_backend_sidecar import A, B, ORIGIN, opener
from desktop_runtime.mode_engine import ModeEngineProcess


def run(stage, baseline):
    stage,baseline=stage.resolve(),baseline.resolve()
    changed=json.loads((stage/'PLA_R5_SETTINGS_DEV_STAGE.json').read_text(encoding='utf-8'))
    assert changed['dev_only'] and sha(stage/'app/engine.cjs')==changed['engine_sha256']
    original=json.loads((baseline/'PLA_COS_BACKEND_STAGE.json').read_text(encoding='utf-8'))
    # Create a fixture-only nonportable resource in a new temp directory.
    with tempfile.TemporaryDirectory(prefix='pla-r5-mode-settings-test-') as tmp:
        temp=Path(tmp); artifact=temp/'fixture'; app=artifact/'app'; app.mkdir(parents=True)
        for name in ('main.cjs','CoS-LICENSE','package.json'):
            shutil.copy2(baseline/'app'/name,app/name)
        shutil.copy2(stage/'app/engine.cjs',app/'engine.cjs')
        original['app_sha256']={p.name:sha(p) for p in app.iterdir()}
        (artifact/'PLA_COS_BACKEND_STAGE.json').write_text(json.dumps(original),encoding='utf-8')
        subprocess.run(['node','-e',"require('node:fs').symlinkSync(process.argv[1],process.argv[2],'junction')",original['locked_dependencies'],str(app/'node_modules')],check=True)
        engine=ModeEngineProcess(artifact,temp/'data',port=0)
        token=None
        def req(route, body=None, *, expected=200, origin=ORIGIN, auth=True):
            headers={'X-Extension-Protocol':'15','X-Extension-Version':'2.1.56','X-Extension-Host':'browser','X-Extension-Browser':'ab0123456789abcdef0123456789abcd','X-Pla-Round-Protocol':'1','Content-Type':'application/json'}
            if origin:headers['Origin']=origin
            if token and auth:headers['Authorization']='Bearer '+token
            data=None if body is None else json.dumps(body).encode('utf-8')
            try:
                with opener.open(Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,data=data,headers=headers),timeout=10) as response:code=response.status; value=json.load(response)
            except HTTPError as err: code=err.code;value=json.load(err)
            assert code==expected,(route,code,value.get('error'))
            return value
        def settings(action,body=None,**kw):return req('/pla/mode-settings/'+action,body or {},**kw)
        def wait(probe):
            end=time.monotonic()+20
            while time.monotonic()<end:
                if result:=probe():return result
                time.sleep(.15)
            raise AssertionError('timed out')
        try:
            ready=engine.start();assert ready['port']>=49152
            token=req('/pair',{'reuse':True},auth=False)['token']
            settings('get',auth=False,expected=401);settings('get',origin=None,expected=403)
            start=settings('get'); assert start['settings']['planMaxStages']==12 and start['settings']['automaticApp']=='none'
            unverified=dict(start['settings'],helperModel='invented-model')
            assert settings('save',{'revision':start['revision'],'settings':unverified},expected=409)['error']=='model_not_observed'
            assert settings('save',{'revision':start['revision'],'settings':dict(start['settings'],planMaxStages=1)},expected=409)['error']=='invalid_mode_settings'
            settings('refresh_catalog')
            nonce=wait(lambda:(req('/status').get('modelCatalogRequest') or {}).get('nonce'))
            req('/models',{'nonce':nonce,'models':[{'id':'fixture-observed-model','label':'Fixture Model','efforts':['high','low']}]})
            catalog=settings('get');assert catalog['catalog']['state']=='ready'
            wanted=dict(catalog['settings'],helperModel='fixture-observed-model',helperReasoning='low',prompt='Goal fixture prompt',objectivePrompt='Objective fixture prompt',loopPrompt='Loop fixture prompt',planPrompt='Plan fixture custom system instructions',planMaxStages=2,automaticApp='pla')
            if 'goalRoundLimit' in wanted:
                assert wanted['goalRoundLimit'] is None and wanted['loopRoundLimit'] is None
                wanted.update(goalRoundLimit=1,loopRoundLimit=2)
            assert settings('save',{'revision':catalog['revision'],'settings':wanted})['settings']==wanted
            assert settings('save',{'revision':catalog['revision'],'settings':wanted},expected=409)['error']=='mode_settings_conflict'
            # Confirm real helper sees the custom plan and actual observed model;
            # an oversized response is not admitted.
            now=int(time.time()*1000)
            req('/events',{'conversationId':A,'events':[{'kind':'user_message','time':now,'text':'Fixture task','messageId':str(uuid.uuid4())},{'kind':'turn_start','time':now,'turnId':'fixture-before-plan'},{'kind':'assistant_message','time':now,'turnId':'fixture-before-plan','messageId':str(uuid.uuid4()),'text':'Fixture answer','state':'final','final':True,'goalEligible':True,'activeNow':True},{'kind':'turn_end','time':now,'turnId':'fixture-before-plan','outcome':'completed'}]})
            ref={'conversationId':A,'requestId':str(uuid.uuid4())}
            assert req('/pla/plan/draft',dict(ref,text='Plan the synthetic task'))['state']=='generating'
            helper=wait(lambda:next((x for x in req('/status').get('inputs',[]) if x.get('lifetime')=='temporary-planner' and not x.get('close')),None))
            args={'id':helper['id'],'owner':'pla-r5-test-owner','conversationId':None}
            claim=req('/input/claim',args)['input']; assert 'Plan fixture custom system instructions' in str(claim),claim
            assert '2 to 2' in str(claim),claim
            assert claim.get('model')=='fixture-observed-model',claim.get('model')
            assert claim.get('reasoningEffort')=='low',claim.get('reasoningEffort')
            assert req('/input/claim',dict(args,authorize=True))['ok']
            assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
            assert req('/input/answer',dict(args,response=json.dumps({'action':'continue','reply':json.dumps({'stages':['one','two','three']})})))['ok']
            result=wait(lambda:(row if (row:=req('/pla/plan/status',ref))['state']!='generating' else None))
            assert result['state']=='failed',result
            req('/pla/plan/commit',ref,expected=409)
            assert req('/pla/plan/queue',{'conversationId':A})['entries']==[]
            data=json.loads((temp/'data/config.json').read_text(encoding='utf-8'))
            assert data['goal']['planPrompt']==wanted['planPrompt'] and data['goal']['planMaxStages']==2
            assert data['goal']['helperModel']==wanted['helperModel']
            assert data['goal']['automaticApp']=='pla'
            assert data['readOnly'] is True and not data['roots']
            print('PASS authenticated settings, actual observed model/effort, stale-save refusal, durable prompt and stage cap, custom planner helper, oversized-plan denial, no queued input')
            if 'goalRoundLimit' in wanted:
                client='rounds-fixture-tab'
                req('/settings',{'conversationId':A,'goal':True})
                def seed_turn(turn):
                    now=int(time.time()*1000)
                    req('/events',{'conversationId':A,'events':[{'kind':'user_message','time':now,'text':'Fixture round: '+turn,'messageId':str(uuid.uuid4())},{'kind':'turn_start','time':now,'turnId':turn},{'kind':'assistant_message','time':now,'turnId':turn,'messageId':str(uuid.uuid4()),'text':'Fixture work remains at checkpoint '+turn,'state':'final','final':True,'goalEligible':True,'activeNow':True},{'kind':'turn_end','time':now,'turnId':turn,'outcome':'completed'}]})
                def activity():return req('/activity?conversationId='+A+'&goalClient='+client)['goal']
                def draft_round(turn):
                    seed_turn(turn)
                    req('/goal/draft',{'conversationId':A,'turnId':turn,'terminalRequired':True,'clientId':client})
                    helper=wait(lambda:next((x for x in req('/status').get('inputs',[]) if x.get('lifetime')=='temporary-planner' and not x.get('close')),None))
                    args={'id':helper['id'],'owner':'pla-rounds-fixture-owner','conversationId':None}
                    claim=req('/input/claim',args)['input']; assert 'Goal fixture prompt' in str(claim),claim
                    assert req('/input/claim',dict(args,authorize=True))['ok']
                    assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
                    assert req('/input/answer',dict(args,response=json.dumps({'action':'continue','reply':'Please continue the original fixture task: '+turn+'.'})))['ok']
                    try:return wait(lambda:(d if (d:=activity().get('draft') or {}).get('stage')=='ready' else None))
                    except AssertionError as err:raise AssertionError(('draft not ready',activity())) from err
                first=draft_round('budget-first')
                args={'conversationId':A,'token':first['token'],'clientId':client}
                assert req('/pla/goal-rounds/reserve',args)['reserved']
                assert activity()['roundBudget']=={'confirmed':0,'limit':1,'blocked':'receipt'}
                req('/pla/goal-rounds/reserve',args,expected=409)
                req('/goal/ack',dict(args,confirmedSent=True))
                req('/goal/ack',dict(args,confirmedSent=True))
                assert activity()['roundBudget']=={'confirmed':1,'limit':1,'blocked':'limit'}
                seed_turn('budget-next')
                refused=req('/goal/draft',{'conversationId':A,'turnId':'budget-next','terminalRequired':True,'clientId':client},expected=409)
                assert refused['error']=='pla_round_budget_paused',refused
                cfg=settings('get')
                settings('save',{'revision':cfg['revision'],'settings':dict(cfg['settings'],goalRoundLimit=2)})
                assert activity()['roundBudget']=={'confirmed':1,'limit':2,'blocked':None}
                second=draft_round('budget-after-extension')
                args={'conversationId':A,'token':second['token'],'clientId':client}
                assert req('/pla/goal-rounds/reserve',args)['reserved']
                req('/goal/ack',args)  # ordinary ACK is NOT a delivery receipt
                assert activity()['roundBudget']=={'confirmed':1,'limit':2,'blocked':'receipt'}
                req('/goal/ack',dict(args,confirmedSent=True))
                assert activity()['roundBudget']=={'confirmed':2,'limit':2,'blocked':'limit'}
                req('/settings',{'conversationId':B,'loop':True})
                other=req('/activity?conversationId='+B+'&goalClient='+client)['goal']
                assert other['mode']=='loop' and other['roundBudget']=={'confirmed':0,'limit':2,'blocked':None}
                assert engine.stop()
                engine.start()
                assert req('/pair',{'reuse':True},auth=False)['token']==token
                assert activity()['roundBudget']=={'confirmed':2,'limit':2,'blocked':'limit'}
                assert req('/activity?conversationId='+B+'&goalClient='+client)['goal']['roundBudget']['confirmed']==0
                print('PASS durable round reservation, duplicate receipt, no count on ordinary ACK, pause instead of finish, extended budget resume, restart persistence')
        finally:
            engine.stop()
            # Unlink the fixture junction explicitly, never traverse the shared dependencies.
            (app/'node_modules').rmdir()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--stage',type=Path,required=True);p.add_argument('--baseline',type=Path,required=True);a=p.parse_args();run(a.stage,a.baseline)
