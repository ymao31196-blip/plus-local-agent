"""Isolated real Electron bridge acceptance of R5 Finish and pair fencing."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import time
import uuid
from urllib.request import Request
from urllib.error import HTTPError
from restyle_mode_engine import HERE
from test_backend_sidecar import A, B, ORIGIN, opener
from desktop_runtime.mode_engine import ModeEngineProcess

C='33333333-3333-4333-8333-333333333333'
D='44444444-4444-4444-8444-444444444444'
CLIENT='fixture-finish-owner'
BROWSER='ab0123456789abcdef0123456789abcd'


def evidence(blocked=False):
    call='a'*32
    return {'calls':[call],'noticeCount':1,'notices':[{'call_id':call,
        'notice':{'status':'blocked' if blocked else 'review',
                  'checks':{'passed':1,'failed':int(blocked),'unverified':0},
                  'remaining':int(blocked)}}]}


def run(candidate,fallback_only=False,receipt_gate_only=False):
    CLIENT_ID='7' if receipt_gate_only else CLIENT
    with tempfile.TemporaryDirectory(prefix='pla-r5-finish-') as tmp:
        engine=ModeEngineProcess(candidate,Path(tmp)/'data',port=0,require_portable=True)
        token=None
        def req(route,body=None,expected=200,protocol=16):
            h={'X-Extension-Protocol':str(protocol),'X-Extension-Version':'2.1.56',
               'X-Extension-Host':'browser','X-Extension-Browser':BROWSER,
               'X-Pla-Round-Protocol':'1','Origin':ORIGIN,'Content-Type':'application/json'}
            if token:h['Authorization']='Bearer '+token
            try:
                with opener.open(Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,
                    data=None if body is None else json.dumps(body).encode(),headers=h),timeout=12) as r:
                    status=r.status; result=json.load(r)
            except HTTPError as e:status=e.code;result=json.load(e)
            assert status==expected,(route,status,result)
            return result
        def wait(probe):
            until=time.monotonic()+25
            while time.monotonic()<until:
                if value:=probe():return value
                time.sleep(.15)
            raise AssertionError('expected Finish stage/helper did not appear')
        def state(chat,client=CLIENT_ID):
            return req('/activity?conversationId='+chat+'&goalClient='+client)['goal']
        def draft(chat,stage=None,finish=None):
            row=state(chat).get('draft')
            return row if row and (stage is None or row.get('stage')==stage) and (finish is None or row.get('finishReview')==finish) else None
        def seed(chat,turn):
            now=int(time.time()*1000)
            req('/events',{'conversationId':chat,'events':[
                {'kind':'user_message','time':now,'text':'Implement and independently verify the synthetic task','messageId':str(uuid.uuid4())},
                {'kind':'turn_start','time':now,'turnId':turn},
                {'kind':'assistant_message','time':now,'turnId':turn,'messageId':str(uuid.uuid4()),
                 'text':'Synthetic implementation checkpoint','state':'final','final':True,'goalEligible':True,'activeNow':True},
                {'kind':'turn_end','time':now,'turnId':turn,'outcome':'completed'}]})
            req('/settings',{'conversationId':chat,'goal':True})
        seen=set()
        def helper(action,review=False):
            row=wait(lambda:next((r for r in req('/status').get('inputs',[]) if r.get('lifetime')=='temporary-planner' and
                                  not r.get('close') and r['id'] not in seen),None))
            seen.add(row['id'])
            args={'id':row['id'],'owner':'r5-finish-fixture','conversationId':None}
            claim=req('/input/claim',args)['input']
            assert ('PLA Finish independent review' in str(claim))==review,claim
            assert claim['model']=='fixture-finish-model' and claim['reasoningEffort']=='low',claim
            assert req('/input/claim',dict(args,authorize=True))['ok']
            assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
            decision={'action':action,'reply':''}
            if action=='continue':decision['reply']='Continue with the missing fixture verification.'
            assert req('/input/answer',dict(args,response=json.dumps(decision)))['ok']
            return claim
        def start(chat,turn,observed=None):
            seed(chat,turn)
            req('/goal/draft',{'conversationId':chat,'turnId':turn,'clientId':CLIENT_ID,
                             'terminalRequired':True,'finishEvidence':observed})
            helper('stop')
            d=wait(lambda:draft(chat,finish='reviewing'))
            assert d['stage'] in ('sending','answering') and not d['reply']
            return d
        def fallback(chat):
            start(chat,'finish-fallback')
            helper('invalid',True)
            d=wait(lambda:draft(chat,'failed','held'))
            assert not d['reply'] and not d['retryable'] and state(chat)['pending']
            assert state(chat)['roundBudget']['confirmed']==0
            print('PASS malformed independent review holds the original pending turn without a send or completion')
        try:
            engine.start()
            assert req('/hello',protocol=15)['bridge']==16
            req('/pair',{'reuse':True},426,15)
            token=req('/pair',{'reuse':True})['token']
            req('/settings',{'conversationId':A,'goal':True},426,15)
            req('/pla/mode-settings/get',{},426,15)
            req('/input/claim',{'id':'old-companion'},426,15)
            req('/pla/mode-settings/refresh_catalog',{})
            nonce=wait(lambda:(req('/status').get('modelCatalogRequest') or {}).get('nonce'))
            req('/models',{'nonce':nonce,'models':[{'id':'fixture-finish-model','label':'Finish fixture','efforts':['low','high']}]})
            s=req('/pla/mode-settings/get',{})
            req('/pla/mode-settings/save',{'revision':s['revision'],'settings':dict(s['settings'],
                helperModel='fixture-finish-model',helperReasoning='low',goalRoundLimit=2)})
            if fallback_only:
                fallback(A)
                return
            if receipt_gate_only:
                start(A,'finish-late-gate-a')
                helper('stop',True)
                d=wait(lambda:draft(A,finish='awaiting'))
                fixture={'port':engine.ready['port'],'bridgeToken':token,'browser':BROWSER,'origin':ORIGIN,
                    'conversationId':A,'turnId':'finish-late-gate-a','draftToken':d['token']}
                stage=json.loads((candidate/'PLA_COS_BACKEND_STAGE.json').read_text(encoding='utf-8'))
                gate=(['node',str(HERE/'test_mode_finish_r5_gate.cjs'),str(candidate),'--engine']
                      if stage.get('r5_page_isolation') != 1 else
                      [sys.executable,str(HERE/'test_page_isolation_regressions_r5.py'),'--candidate',str(candidate),
                       '--fixture','test_mode_finish_r5_gate.cjs','--engine'])
                subprocess.run(gate,
                    input=json.dumps(fixture),text=True,check=True,timeout=40)
                d=wait(lambda:draft(A,'failed','held'))
                assert not d['retryable'] and state(A)['pending'] and state(A)['roundBudget']['confirmed']==0
                assert state(B).get('draft') is None
                print('PASS actual isolated Engine held exact late receipt, zero sends, different conversation empty')
                return
            start(A,'finish-a',evidence())
            helper('continue',True)
            d=wait(lambda:draft(A,'ready'))
            # The preserved upstream humanReply deliberately perturbs text.
            # First helper returned no text; only the second could make this draft.
            assert d['reply'].strip() and len(d['reply'])>10 and not d.get('finishReview'),d
            ack={'conversationId':A,'token':d['token'],'clientId':CLIENT}
            assert req('/pla/goal-rounds/reserve',ack)['reserved']
            req('/goal/ack',dict(ack,confirmedSent=True))
            assert state(A)['roundBudget']['confirmed']==1
            req('/settings',{'conversationId':A,'goal':False})
            start(B,'finish-b')
            helper('stop',True)
            d=wait(lambda:draft(B,finish='awaiting'))
            assert d['stage']=='answering' and not d['reply'] and state(B)['pending']
            assert state(A).get('draft') is None and state(B,'other-tab').get('draft') is None
            ack={'conversationId':B,'token':d['token'],'clientId':CLIENT,'finishReviewConfirm':True}
            req('/goal/ack',dict(ack,clientId='other-tab'),409)
            req('/goal/ack',dict(ack,finishEvidence=evidence(True)),409)
            d=wait(lambda:draft(B,'failed','held'))
            assert not d['retryable'] and state(B)['pending'] and state(B)['roundBudget']['confirmed']==0
            if json.loads((candidate/'PLA_COS_BACKEND_STAGE.json').read_text(encoding='utf-8')).get('r5_finish_state_version')==1:
                assert engine.stop();engine.start()
                assert req('/pair',{'reuse':True})['token']==token
                assert state(B)['pending']
                # The source page and its receipt cache disappeared. A restart
                # must not erase the already observed blocked tool evidence.
                req('/goal/draft',{'conversationId':B,'turnId':'finish-b','clientId':CLIENT,
                                 'terminalRequired':True,'finishEvidence':None})
                helper('stop')
                claim=helper('stop',True)
                assert 'durable unresolved Finish report' in str(claim)
                d=wait(lambda:draft(B,'failed','held'))
                assert state(B)['pending'] and state(B)['roundBudget']['confirmed']==0
            req('/settings',{'conversationId':B,'goal':False})
            start(C,'finish-c',evidence())
            helper('stop',True)
            d=wait(lambda:draft(C,finish='awaiting'))
            ack={'conversationId':C,'token':d['token'],'clientId':CLIENT,'finishReviewConfirm':True,'finishEvidence':evidence()}
            assert req('/goal/ack',ack)['acknowledged']
            assert state(C)['pending'] is None and state(C)['roundBudget']['confirmed']==0
            assert not req('/goal/ack',ack,409).get('acknowledged')
            print('PASS protocol 16 pair/operations fence; independent Finish continuation, exact owner and late blocked receipt, confirmed completion with no send, independent conversation budgets')
            fallback(D)
        finally:engine.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidate',required=True,type=Path);options=p.add_mutually_exclusive_group();options.add_argument('--fallback-only',action='store_true');options.add_argument('--receipt-gate-only',action='store_true');a=p.parse_args();run(a.candidate,a.fallback_only,a.receipt_gate_only)
