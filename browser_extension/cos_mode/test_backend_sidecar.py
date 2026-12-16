"""Exercise the real bundled Electron engine, its encrypted pairing and
durable modes through an isolated loopback. All chat observations and helper
answers are fixtures; no browser or external model is contacted.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError
from desktop_runtime.mode_engine import ModeEngineProcess

ORIGIN='chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea'
A='11111111-1111-4111-8111-111111111111'
B='22222222-2222-4222-8222-222222222222'
TURN='pla-fixture-completed-turn'
opener=build_opener(ProxyHandler({}))


def run(artifact, chromium=False):
    with tempfile.TemporaryDirectory(prefix='pla-mode-sidecar-test-') as tmp:
        engine=ModeEngineProcess(artifact,Path(tmp)/'mode-data')
        token=None
        def request(route, body=None, *, expected=200, origin=ORIGIN, authorized=True):
            data=None if body is None else json.dumps(body).encode('utf-8')
            headers={'X-Extension-Protocol':'15','X-Extension-Version':'2.1.56','X-Extension-Host':'browser','X-Extension-Browser':'pla-sidecar-test-0001','Content-Type':'application/json'}
            if origin: headers['Origin']=origin
            if token and authorized: headers['Authorization']='Bearer '+token
            req=Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,data=data,headers=headers)
            try:
                with opener.open(req,timeout=8) as response: code=response.status;result=json.load(response)
            except HTTPError as ex: code=ex.code;result=json.load(ex)
            assert code==expected,(route,code,result.get('error'))
            return result
        try:
            ready=engine.start();assert ready['goalBackend']==ready['loopBackend']=='chatgpt'
            assert ready['port']>=49152
            assert request('/hello',origin=None)['app']=='pla-cos-mode-engine'
            request('/pair',{'reuse':True},expected=403,origin='https://example.test',authorized=False)
            request('/pair',{'reuse':True},expected=403,origin=None,authorized=False)
            token=request('/pair',{'reuse':True},authorized=False)['token'];assert token
            request('/activity?conversationId='+A,expected=401,authorized=False)
            when=int(time.time()*1000)
            for chat in (A,B):
                request('/events',{'conversationId':chat,'events':[{'kind':'user_message','time':when,'text':'Synthetic mode acceptance','messageId':'fixture-'+chat}]})
            request('/events',{'conversationId':A,'events':[{'kind':'turn_start','time':when,'turnId':TURN},{'kind':'assistant_message','time':when,'turnId':TURN,'messageId':'fixture-final','text':'Synthetic final response.','state':'final','final':True,'goalEligible':True,'activeNow':True},{'kind':'turn_end','time':when,'turnId':TURN,'outcome':'completed'}]})
            if chromium:
                here=Path(__file__).resolve().parent
                env=dict(os.environ,PLA_COS_STAGE=str(here.parent/'build'/'cos-mode-stage-4-upstream'),PLA_COS_PEER=str(artifact.resolve()),PLA_COS_SINGLE_TEST='1',PLA_COS_TEST_BRIDGE_PORT=str(ready['port']))
                subprocess.run(['node',str(here/'test_peer_e2e.cjs')],env=env,check=True,timeout=90)
                state=request('/activity?conversationId='+A)['goal']
                assert state['enabled'] is False and state['mode']=='loop' and state['objective']=='完整目标测试'
                assert request('/activity?conversationId='+B)['goal']['enabled'] is False
                assert engine.stop()
                print('SINGLE_EXTENSION_INDEPENDENT_BACKEND_PASS')
                return
            request('/settings',{'conversationId':A,'goal':True})
            request('/goal/objective',{'conversationId':A,'mode':'goal','text':'Finish the isolated fixture.'})
            assert request('/activity?conversationId='+A)['goal']['enabled'] is True
            assert request('/activity?conversationId='+B)['goal']['enabled'] is False
            refused=request('/goal/draft',{'conversationId':A,'turnId':'objective-fixture'},expected=409)
            assert refused['error']=='chat_still_working',refused.get('error')
            request('/goal/draft',{'conversationId':A,'turnId':TURN,'terminalRequired':True})
            end=time.monotonic()+15
            waiting=None
            while time.monotonic()<end:
                waiting=next((x for x in request('/status').get('inputs',[]) if x.get('lifetime')=='temporary-planner' and not x.get('close')),None)
                if waiting: break
                time.sleep(.2)
            assert waiting,'real browser-helper queue did not appear'
            owner='pla-fixture-owner'; ident={'id':waiting['id'],'owner':owner,'conversationId':None}
            claim=request('/input/claim',ident)
            assert claim.get('input'), 'helper claim not accepted'
            assert request('/input/claim',dict(ident,authorize=True)).get('ok') is True
            assert request('/input/ack',dict(ident,messageId='fixture-helper-message')).get('ok') is True
            request('/input/answer',dict(ident,owner='wrong-owner',response='{}'),expected=409)
            assert request('/input/answer',dict(ident,response=json.dumps({'action':'stop','reply':''}))).get('ok') is True
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                draft=request('/activity?conversationId='+A)['goal'].get('draft') or {}
                if draft.get('stage')=='no-reply':break
                time.sleep(.1)
            assert draft.get('stage')=='no-reply' and not draft.get('reply'),('stop decision not settled',draft.get('stage'),draft.get('error'))
            # Stop explicit mode regardless of how the UI would render the
            # outcome. The backend must persist the scoped switch and objective.
            request('/settings',{'conversationId':A,'goal':False})
            assert engine.stop()
            previous=token; engine.start()
            assert request('/pair',{'reuse':True},authorized=False)['token']==previous
            state=request('/activity?conversationId='+A)['goal']
            assert state['enabled'] is False and state['objective']=='Finish the isolated fixture.'
            assert request('/activity?conversationId='+B)['goal']['enabled'] is False
            assert engine.stop()
            print(json.dumps({'independentElectron':True,'secureStorage':True,'distinctOrigin':True,'chatgptBackend':True,'helperClaim':True,'helperAnswer':True,'stopDecisionSettled':True,'wrongOwnerDenied':True,'durableRestart':True,'crossChatIsolated':True,'gracefulShutdown':True,'realAccount':False,'nativeSends':0}))
        finally:
            engine.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--artifact',type=Path,required=True);p.add_argument('--chromium',action='store_true');a=p.parse_args();run(a.artifact,a.chromium)
