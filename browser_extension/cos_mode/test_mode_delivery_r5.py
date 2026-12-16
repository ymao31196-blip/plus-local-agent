"""Cross-component acceptance of the exact portable candidate, not a release.

Tests new integration boundaries: Desktop resource preparation, real browser
panel -> service worker -> real Electron, and durable Plan projection/admission.
All model/chat/receipt inputs are synthetic; no installed resource is touched.
"""
from pathlib import Path
import argparse
import json
import sys
import tempfile
import time
import uuid
import subprocess
from urllib.request import Request
from urllib.error import HTTPError
from restyle_mode_engine import ROOT, HERE
from test_backend_sidecar import A,B,ORIGIN,opener
from desktop_runtime.mode_engine import ModeEngineProcess
sys.path.insert(0,str(ROOT/'desktop/packaging'))
from prepare_mode_engine_resource import prepare


def run(candidate):
    browser='ab0123456789abcdef0123456789abcd'
    with tempfile.TemporaryDirectory(prefix='pla-r5-delivery-test-') as tmp:
        tmp=Path(tmp); prepared=prepare(candidate,tmp/'resources/mode-engine')
        engine=ModeEngineProcess(prepared,tmp/'mode-data',port=0,require_portable=True); token=None
        def req(route,body=None,expected=200):
            headers={'X-Extension-Protocol':str(json.loads((candidate/'PLA_COS_BACKEND_STAGE.json').read_text(encoding='utf-8')).get('r5_pair_protocol',15)),'X-Extension-Version':'2.1.56','X-Extension-Host':'browser','X-Extension-Browser':browser,'X-Pla-Round-Protocol':'1','Origin':ORIGIN,'Content-Type':'application/json'}
            if token:headers['Authorization']='Bearer '+token
            try:
                with opener.open(Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,data=None if body is None else json.dumps(body).encode(),headers=headers),timeout=12) as response: code=response.status; value=json.load(response)
            except HTTPError as err:code=err.code;value=json.load(err)
            assert code==expected,(route,code,value)
            return value
        def settings():return req('/pla/mode-settings/get',{})
        def save(**changes):
            s=settings();return req('/pla/mode-settings/save',{'revision':s['revision'],'settings':dict(s['settings'],**changes)})
        def wait(probe):
            end=time.monotonic()+25
            while time.monotonic()<end:
                if value:=probe():return value
                time.sleep(.15)
            raise AssertionError('expected state never arrived')
        def seed(chat,turn):
            now=int(time.time()*1000)
            req('/events',{'conversationId':chat,'events':[{'kind':'user_message','time':now,'text':'Synthetic plan task','messageId':str(uuid.uuid4())},{'kind':'turn_start','time':now,'turnId':turn},{'kind':'assistant_message','time':now,'turnId':turn,'messageId':str(uuid.uuid4()),'text':'Fixture complete turn','state':'final','final':True,'goalEligible':True,'activeNow':True},{'kind':'turn_end','time':now,'turnId':turn,'outcome':'completed'}]})
        def plan(action,ref,expected=200):return req('/pla/plan/'+action,ref,expected)
        def make_plan(stages):
            ref={'conversationId':A,'requestId':str(uuid.uuid4())}
            assert plan('draft',dict(ref,text='Fixture plan with explicit stages'))['state']=='generating'
            helper=wait(lambda:next((r for r in req('/status').get('inputs',[]) if r.get('lifetime')=='temporary-planner' and not r.get('close')),None))
            args={'id':helper['id'],'owner':'delivery-fixture-owner','conversationId':None}
            claimed=req('/input/claim',args)['input'];assert 'delivery plan prompt' in str(claimed)
            assert claimed['model']=='fixture-delivery-model' and claimed['reasoningEffort']=='low'
            assert req('/input/claim',dict(args,authorize=True))['ok']
            assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
            assert req('/input/answer',dict(args,response=json.dumps({'action':'continue','reply':json.dumps({'stages':stages})})))['ok']
            result=wait(lambda:(r if (r:=plan('status',ref))['state']!='generating' else None))
            assert result['state']=='ready',result
            return ref
        def projection(chat):return req('/activity?conversationId='+chat)['goal']['plaPlan']
        try:
            ready=engine.start();assert ready['port']>=49152
            token=req('/pair',{'reuse':True})['token']
            req('/pla/mode-settings/refresh_catalog',{})
            nonce=wait(lambda:(req('/status').get('modelCatalogRequest') or {}).get('nonce'))
            req('/models',{'nonce':nonce,'models':[{'id':'fixture-delivery-model','label':'Delivery fixture','efforts':['high','low']}]})
            subprocess.run(['node',str(HERE/'test_mode_delivery_r5_panel.cjs'),str(prepared),str(ready['port']),browser],check=True,timeout=80)
            assert settings()['settings']['goalRoundLimit']==2 and settings()['settings']['loopRoundLimit']==3
            seed(A,'delivery-plan-a');seed(B,'delivery-plan-b')
            ref=make_plan(['first','second','third']);save(planMaxStages=2)
            denied=plan('commit',ref,409);assert denied['error']=='plan_stage_limit_changed',denied
            assert projection(A) is None and projection(B) is None
            assert plan('cancel',ref)['state']=='cancelled'
            ref=make_plan(['implementation','verification']);assert plan('commit',ref)['state']=='admitted'
            state=projection(A);assert state and state['kind']=='plan' and state['pending']==1,state
            assert projection(B) is None
            assert engine.stop();engine.start();assert req('/pair',{'reuse':True})['token']==token
            assert projection(A)==state and projection(B) is None
            assert settings()['settings']['planMaxStages']==2
            print('PASS prepared portable resource, native supervisor verification/start, Plan stale admission denied, actual Plan queue projection across restart, other conversation empty, settings retained')
        finally:engine.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidate',required=True,type=Path);run(p.parse_args().candidate)
