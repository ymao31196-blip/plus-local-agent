"""Real isolated Electron + original CoS planner and durable queued stages.
Only loopback fixture observations/answers; no actual account or native sends."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid
from urllib.request import Request
from urllib.error import HTTPError
from test_backend_sidecar import A, B, ORIGIN, opener
from desktop_runtime.mode_engine import ModeEngineProcess


def run(artifact, chromium=False):
    with tempfile.TemporaryDirectory(prefix='pla-original-plan-') as tmp:
        engine=ModeEngineProcess(artifact,Path(tmp)/'data')
        token=None
        def req(route, body=None, *, expected=200, browser='ab0123456789abcdef0123456789abcd', origin=ORIGIN, auth=True):
            headers={'X-Extension-Protocol':'15','X-Extension-Version':'2.1.56','X-Extension-Host':'browser','X-Extension-Browser':browser,'Content-Type':'application/json'}
            if origin: headers['Origin']=origin
            if token and auth: headers['Authorization']='Bearer '+token
            data=None if body is None else json.dumps(body).encode()
            request=Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,data=data,headers=headers)
            try:
                with opener.open(request,timeout=10) as response: code=response.status; result=json.load(response)
            except HTTPError as exc: code=exc.code; result=json.load(exc)
            assert code==expected,(route,code,result)
            return result
        def plan(action, body=None, **kwargs): return req('/pla/plan/'+action,body or {'conversationId':A},**kwargs)
        def wait(probe, label):
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                value=probe()
                if value: return value
                time.sleep(.15)
            raise AssertionError(label)
        def helper(): return wait(lambda:next((x for x in req('/status').get('inputs',[]) if x.get('lifetime')=='temporary-planner' and not x.get('close')),None),'no helper offered')
        def deliver(row, chat, *, response=None):
            args={'id':row['id'],'owner':'pla-plan-fixture-owner','conversationId':chat}
            entry=req('/input/claim',args).get('input'); assert entry,('claim refused',row)
            assert req('/input/claim',dict(args,authorize=True))['ok']
            assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
            if response is not None: assert req('/input/answer',dict(args,response=json.dumps(response)))['ok']
            return entry
        def seed(chat, name):
            now=int(time.time()*1000)
            req('/events',{'conversationId':chat,'events':[{'kind':'user_message','time':now,'text':'Synthetic context','messageId':str(uuid.uuid4())},{'kind':'turn_start','time':now,'turnId':name},{'kind':'assistant_message','time':now,'turnId':name,'messageId':str(uuid.uuid4()),'text':'Completed fixture','state':'final','final':True,'goalEligible':True,'activeNow':True},{'kind':'turn_end','time':now,'turnId':name,'outcome':'completed'}]})
        try:
            engine.start();token=req('/pair',{'reuse':True},auth=False)['token']
            seed(A,'before-plan'); seed(B,'other-chat')
            if chromium:
                here=Path(__file__).resolve().parent
                env=dict(os.environ,PLA_COS_STAGE=str(here.parent/'build'/'cos-mode-stage-4-upstream'),PLA_COS_PEER=str(artifact.resolve()),PLA_COS_SINGLE_TEST='1',PLA_COS_PLAN_TEST='1',PLA_COS_TEST_BRIDGE_PORT=str(engine.ready['port']),PLA_COS_TEST_BROWSER_ID='ab0123456789abcdef0123456789abcd')
                child=subprocess.Popen(['node',str(here/'test_peer_e2e.cjs')],env=env)
                try:
                    queued_helper=helper()
                    deliver(queued_helper,None,response={'action':'continue','reply':json.dumps({'stages':['Complete original task','Verify result']})})
                    assert child.wait(timeout=55)==0
                    assert plan('queue')['entries']==[]
                    assert engine.stop()
                    print('ORIGINAL_COS_PLAN_BROWSER_BRIDGE_PASS')
                    return
                finally:
                    if child.poll() is None: child.terminate();child.wait(timeout=5)
            plan('queue',auth=False,expected=401)
            plan('queue',origin=None,expected=403)
            # A planner response that violates the upstream two-stage minimum
            # cannot become a task. Cancelling a draft likewise admits nothing.
            invalid={'conversationId':A,'requestId':str(uuid.uuid4()),'text':'Invalid result fixture'}
            invalid_ref={k:v for k,v in invalid.items() if k!='text'}
            assert plan('draft',invalid)['state']=='generating'
            deliver(helper(),None,response={'action':'continue','reply':json.dumps({'stages':['Too few stages']})})
            rejected=wait(lambda:(r if (r:=plan('status',invalid_ref))['state']!='generating' else None),'invalid planner result never settled')
            assert rejected['state']=='failed',rejected
            plan('commit',invalid_ref,expected=409)
            assert plan('queue')['entries']==[]
            cancelled={'conversationId':A,'requestId':str(uuid.uuid4()),'text':'Cancelled preview fixture'}
            cancelled_ref={k:v for k,v in cancelled.items() if k!='text'}
            assert plan('draft',cancelled)['state']=='generating'; helper()
            assert plan('cancel',cancelled_ref)['state']=='cancelled'
            plan('commit',cancelled_ref,expected=409)
            assert plan('queue')['entries']==[]
            wait(lambda:not any(x.get('lifetime')=='temporary-planner' and not x.get('close') for x in req('/status').get('inputs',[])),'cancelled helper not retired')
            req('/settings',{'conversationId':A,'goal':True})
            plan('draft',{'conversationId':A,'requestId':str(uuid.uuid4()),'text':'Goal must not mix'},expected=409)
            req('/settings',{'conversationId':A,'goal':False})
            req('/events',{'conversationId':B,'events':[{'kind':'turn_start','time':int(time.time()*1000),'turnId':'busy-fixture'}]})
            plan('draft',{'conversationId':B,'requestId':str(uuid.uuid4()),'text':'Do not interfere with active turn'},expected=409)
            start={'conversationId':A,'requestId':str(uuid.uuid4()),'text':'Complete the full synthetic task with validation.'}
            ref={k:v for k,v in start.items() if k!='text'}
            assert plan('draft',start)['state']=='generating'
            plan('status',ref,browser='cd0123456789abcdef0123456789abcd',expected=409)
            plan('status',dict(ref,conversationId=B),expected=409)
            plan('commit',ref,expected=409)
            stages=['Implement the entire task with constraints.','Verify and repair the resulting product.','Audit final requirements and report evidence.']
            helper_entry=deliver(helper(),None,response={'action':'continue','reply':json.dumps({'stages':stages})})
            assert 'task planner' in str(helper_entry)
            result=wait(lambda:(r if (r:=plan('status',ref))['state']!='generating' else None),'no planner result')
            assert result['state']=='ready' and result['stages']==stages,result
            assert plan('queue')['entries']==[] and plan('queue',{'conversationId':B})['entries']==[]
            assert plan('commit',ref)['state']=='admitted'
            assert plan('commit',ref)['id']==ref['requestId']
            assert len(plan('queue')['entries'])==1
            first=wait(lambda:next((x for x in req('/status').get('inputs',[]) if x['id']==ref['requestId']),None),'initial input not offered')
            sent=deliver(first,A)
            assert all(stage in sent['text'] or stage in sent.get('deliveryText','') for stage in stages),sent
            assert start['text'] in (sent.get('deliveryText') or sent['text']),sent
            assert 'session_finish' not in (sent.get('deliveryText') or sent['text'])
            queued=plan('queue')['entries']; assert [x['text'] for x in queued]==stages[1:],queued
            assert not any(x['id']==queued[0]['id'] for x in req('/status').get('inputs',[])),'checkpoint offered without new completion'
            assert engine.stop(); engine.start()
            assert req('/pair',{'reuse':True},auth=False)['token']==token
            assert [x['id'] for x in plan('queue')['entries']]==[x['id'] for x in queued]
            seed(A,'plan-stage-one-completed')
            checkpoint=wait(lambda:next((x for x in req('/status').get('inputs',[]) if x['id']==queued[0]['id']),None),'checkpoint not released after completed turn')
            deliver(checkpoint,A)
            remaining=plan('queue')['entries']; assert len(remaining)==1 and remaining[0]['id']==queued[1]['id']
            plan('cancel_queue',{'conversationId':B,'ids':[remaining[0]['id']]},expected=409)
            assert plan('cancel_queue',{'conversationId':A,'ids':[remaining[0]['id']]})['cancelled']==[remaining[0]['id']]
            assert plan('queue')['entries']==[]
            assert engine.stop()
            print('ORIGINAL_COS_PLAN_QUEUE_PASS (synthetic helper + exact original outbox; no real account/native sends)')
        finally: engine.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--artifact',type=Path,required=True);p.add_argument('--chromium',action='store_true');a=p.parse_args();run(a.artifact,a.chromium)
