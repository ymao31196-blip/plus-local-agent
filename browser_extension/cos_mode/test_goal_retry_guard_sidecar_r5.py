"""Isolated real sidecar regression; synthetic browser protocol only, no live site."""
import argparse
import json
from pathlib import Path
import tempfile
import time
import uuid
from urllib.request import Request
from urllib.error import HTTPError
from test_backend_sidecar import A, B, ORIGIN, opener
from desktop_runtime.mode_engine import ModeEngineProcess

BROWSER = 'ab0123456789abcdef0123456789abcd'
CLIENT = 'retry-guard-fixture'


def run(candidate):
    with tempfile.TemporaryDirectory(prefix='pla-r5-retry-guard-fixture-') as tmp:
        engine = ModeEngineProcess(candidate, Path(tmp)/'data', port=0, require_portable=True)
        token = None
        seen = set()

        def req(route, body=None, expected=200):
            headers = {'X-Extension-Protocol':'16','X-Extension-Version':'2.1.56',
                       'X-Extension-Host':'browser','X-Extension-Browser':BROWSER,
                       'X-Pla-Round-Protocol':'1','Origin':ORIGIN,'Content-Type':'application/json'}
            if token: headers['Authorization'] = 'Bearer '+token
            try:
                with opener.open(Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,
                    data=None if body is None else json.dumps(body).encode(), headers=headers), timeout=12) as res:
                    code, data = res.status, json.load(res)
            except HTTPError as err:
                code, data = err.code, json.load(err)
            assert code == expected, (route, code, data)
            return data

        def wait(fn):
            deadline = time.monotonic()+35
            while time.monotonic()<deadline:
                if result := fn(): return result
                time.sleep(.15)
            raise AssertionError('fixture timed out waiting for expected state')

        def status(chat):
            return req('/activity?conversationId='+chat+'&goalClient='+CLIENT)['goal']

        def seed(chat, turn):
            now = int(time.time()*1000)
            req('/events', {'conversationId':chat,'events':[
                {'kind':'user_message','time':now,'text':'Synthetic test '+turn,'messageId':str(uuid.uuid4()),'authoredNow':True},
                {'kind':'turn_start','time':now,'turnId':turn},
                {'kind':'assistant_message','time':now,'turnId':turn,'messageId':str(uuid.uuid4()),'text':'Synthetic result for '+turn,'state':'final','final':True,'goalEligible':True,'activeNow':True},
                {'kind':'turn_end','time':now,'turnId':turn,'outcome':'completed'}]})

        def start(chat, turn, expected=200):
            return req('/goal/draft', {'conversationId':chat,'turnId':turn,'clientId':CLIENT,'terminalRequired':True}, expected)

        def open_helpers():
            return [r for r in req('/status').get('inputs',[]) if r.get('lifetime')=='temporary-planner' and not r.get('close') and r['id'] not in seen]

        def helper(response):
            rows = wait(open_helpers)
            assert len(rows)==1, rows
            r = rows[0]; seen.add(r['id'])
            args = {'id':r['id'],'owner':CLIENT,'conversationId':None}
            assert req('/input/claim',args)['input']
            assert req('/input/claim',dict(args,authorize=True))['ok']
            assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
            assert req('/input/answer',dict(args,response=response))['ok']

        def stage(chat, want):
            return wait(lambda: d if (d:=status(chat).get('draft') or {}).get('stage')==want else None)

        try:
            engine.start()
            token = req('/pair',{'reuse':True})['token']
            req('/pla/mode-settings/refresh_catalog',{})
            nonce = wait(lambda:(req('/status').get('modelCatalogRequest') or {}).get('nonce'))
            req('/models',{'nonce':nonce,'models':[{'id':'retry-fixture-model','label':'Retry fixture','efforts':['low']}]})
            settings = req('/pla/mode-settings/get',{})
            req('/pla/mode-settings/save',{'revision':settings['revision'],'settings':dict(settings['settings'],helperModel='retry-fixture-model',helperReasoning='low',goalRoundLimit=5)})
            seed(A,'retry-source');req('/settings',{'conversationId':A,'goal':True})
            for attempt in range(1,4):
                g=start(A,'retry-source')['goal']
                assert start(A,'retry-source')['goal']['token']==g['token']
                helper('not structured JSON')
                failed=stage(A,'failed')
                assert failed['error']==('goal_helper_retry_limit' if attempt==3 else 'invalid_goal_decision_json'), failed
                assert failed['retryable']==(attempt<3), failed
                assert req('/goal/ack',{'conversationId':A,'token':failed['token'],'clientId':CLIENT})['acknowledged']
                assert status(A)['pending']['turnId']=='retry-source'
                assert status(A)['roundBudget']['confirmed']==0
                print(f'PASS actual helper {attempt}/3: {failed["error"]}, retryable={failed["retryable"]}',flush=True)
            assert start(A,'retry-source')['goal']['error']=='goal_helper_retry_limit'
            assert not open_helpers()
            assert engine.stop();engine.start()
            assert req('/pair',{'reuse':True})['token']==token
            refused=start(A,'retry-source',409)
            assert refused['error']=='goal_helper_retry_limit' and refused['retryable'] is False, refused
            assert status(A)['pending']['turnId']=='retry-source' and not open_helpers()
            print('PASS actual sidecar restart blocks fourth request; pending source retained',flush=True)
            seed(B,'other-source');req('/settings',{'conversationId':B,'goal':True})
            # Use fixture strings outside the inherited English word normalizer.
            start(B,'other-source');helper(json.dumps({'action':'continue','reply':'继续检查用例乙。'}))
            other = stage(B,'ready');assert other['reply']=='继续检查用例乙。', other
            print('PASS independent conversation can still draft',flush=True)
            seed(A,'new-human-source');wait(lambda:(status(A).get('pending') or {}).get('turnId')=='new-human-source')
            start(A,'new-human-source');helper(json.dumps({'action':'continue','reply':'继续检查新用例甲。'}))
            new = stage(A,'ready');assert new['reply']=='继续检查新用例甲。', new
            assert status(A)['roundBudget']['confirmed']==0
            print('PASS new human source resets only its own budget; no main send simulated',flush=True)
        finally:
            engine.stop()


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidate',required=True,type=Path)
    run(p.parse_args().candidate)
