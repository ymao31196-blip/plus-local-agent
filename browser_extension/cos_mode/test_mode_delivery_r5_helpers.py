"""Verify explicit Goal and Loop prompts reach real helper claims in R5.
Only synthetic observations and receipts on an isolated portable engine.
"""
import argparse
import json
from pathlib import Path
import tempfile
import time
import uuid
from urllib.request import Request
from urllib.error import HTTPError
from restyle_mode_engine import ROOT
from test_backend_sidecar import A,B,ORIGIN,opener
from desktop_runtime.mode_engine import ModeEngineProcess


def run(artifact):
    with tempfile.TemporaryDirectory(prefix='pla-r5-helper-claims-') as tmp:
        engine=ModeEngineProcess(artifact,Path(tmp)/'data',require_portable=True);token=None
        client='fixture-owner-tab'
        def req(route,body=None,expected=200,protocol=True):
            headers={'X-Extension-Protocol':str(json.loads((artifact/'PLA_COS_BACKEND_STAGE.json').read_text(encoding='utf-8')).get('r5_pair_protocol',15)),'X-Extension-Version':'2.1.56','X-Extension-Host':'browser','X-Extension-Browser':'ab0123456789abcdef0123456789abcd','Origin':ORIGIN,'Content-Type':'application/json'}
            if protocol:headers['X-Pla-Round-Protocol']='1'
            if token:headers['Authorization']='Bearer '+token
            try:
                with opener.open(Request(f'http://127.0.0.1:{engine.ready["port"]}'+route,data=None if body is None else json.dumps(body).encode(),headers=headers),timeout=10) as resp:code=resp.status;row=json.load(resp)
            except HTTPError as ex:code=ex.code;row=json.load(ex)
            assert code==expected,(route,code,row)
            return row
        def wait(probe):
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                if value:=probe():return value
                time.sleep(.15)
            raise AssertionError('timed out')
        def seed(chat,turn):
            now=int(time.time()*1000)
            req('/events',{'conversationId':chat,'events':[{'kind':'user_message','time':now,'text':'Synthetic task with unfinished work','messageId':str(uuid.uuid4())},{'kind':'turn_start','time':now,'turnId':turn},{'kind':'assistant_message','time':now,'turnId':turn,'messageId':str(uuid.uuid4()),'text':'Checkpoint only','state':'final','final':True,'goalEligible':True,'activeNow':True},{'kind':'turn_end','time':now,'turnId':turn,'outcome':'completed'}]})
        def activity(chat):return req('/activity?conversationId='+chat+'&goalClient='+client)['goal']
        try:
            engine.start();token=req('/pair',{'reuse':True})['token']
            req('/pla/mode-settings/refresh_catalog',{})
            nonce=wait(lambda:(req('/status').get('modelCatalogRequest') or {}).get('nonce'))
            req('/models',{'nonce':nonce,'models':[{'id':'fixture-r5-helper','label':'Fixture Helper','efforts':['low','high']}]})
            s=req('/pla/mode-settings/get',{}); wanted=dict(s['settings'],helperModel='fixture-r5-helper',helperReasoning='low',objectivePrompt='R5 explicit objective sentinel',loopPrompt='R5 loop sentinel',goalRoundLimit=1,loopRoundLimit=1)
            req('/pla/mode-settings/save',{'revision':s['revision'],'settings':wanted})
            for chat,mode,prompt in [(A,'goal','R5 explicit objective sentinel'),(B,'loop','R5 loop sentinel')]:
                turn='fixture-'+mode
                seed(chat,turn);req('/settings',{'conversationId':chat,mode:True})
                if mode=='goal':req('/goal/objective',{'conversationId':chat,'mode':'goal','text':'Explicit fixture objective'})
                p={'conversationId':chat,'turnId':turn,'terminalRequired':True,'clientId':client}
                assert req('/goal/draft',p,409,False)['error']=='pla_round_protocol_required'
                req('/goal/draft',p)
                helper=wait(lambda:next((row for row in req('/status').get('inputs',[]) if row.get('lifetime')=='temporary-planner' and not row.get('close')),None))
                args={'id':helper['id'],'owner':'r5-helper-fixture','conversationId':None}
                claimed=req('/input/claim',args)['input'];assert prompt in str(claimed),(mode,claimed)
                assert claimed['model']=='fixture-r5-helper' and claimed['reasoningEffort']=='low'
                assert req('/input/claim',dict(args,authorize=True))['ok']
                assert req('/input/ack',dict(args,messageId=str(uuid.uuid4())))['ok']
                assert req('/input/answer',dict(args,response=json.dumps({'action':'continue','reply':'Continue the synthetic task with verification.'})))['ok']
                draft=wait(lambda:(d if (d:=activity(chat).get('draft') or {}).get('stage')=='ready' else None))
                receipt=dict(conversationId=chat,token=draft['token'],clientId=client)
                assert req('/pla/goal-rounds/reserve',receipt)['reserved']
                req('/goal/ack',dict(receipt,confirmedSent=True))
                assert activity(chat)['roundBudget']=={'confirmed':1,'limit':1,'blocked':'limit'}
                req('/settings',{'conversationId':chat,mode:False})
            print('PASS actual explicit Goal and Loop helper prompts, observed model and reasoning applied to claims, old protocol denied, independent confirmed continuation budgets')
        finally:engine.stop()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--candidate',required=True,type=Path);run(p.parse_args().candidate)
