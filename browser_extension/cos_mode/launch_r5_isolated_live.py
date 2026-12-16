"""Opt-in manual R5 account acceptance without PLA production Native Host.

Default is read-only preflight. --launch creates a fresh dedicated Chrome
profile and Mode Engine data root, then waits for the human to close Chrome.
No account credentials, existing profiles, tasks, or production tools read.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from verify_mode_ui_delivery import verify, ROOT, ModeEngineProcess

HERE=Path(__file__).resolve().parent
MANIFEST='PLA_COS_BACKEND_STAGE.json'


def preflight(candidate, expected, label):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}',label):
        raise ValueError('Invalid isolated test label')
    candidate=candidate.resolve()
    meta=json.loads((candidate/MANIFEST).read_text(encoding='utf-8'))
    actual=hashlib.sha256((candidate/MANIFEST).read_bytes()).hexdigest()
    if actual!=expected or meta.get('ui_revision')!='pla-ui-5' or meta.get('r5_pair_protocol')!=16 or meta.get('r5_finish_receipt_gate')!=1:
        raise ValueError('Expected exact R5 receipt-gated pair')
    verify(candidate,candidate,check_shared_source=True)
    local=Path(os.environ['LOCALAPPDATA']).resolve()
    target=(local/'PLA-R5-Isolated-Acceptance'/label).resolve()
    if local not in target.parents or target.exists():
        raise ValueError('Use a fresh isolated profile label; existing profiles are never reused')
    chrome=Path(os.environ.get('PLA_E2E_CHROME',r'C:\Program Files\Google\Chrome\Application\chrome.exe'))
    if not chrome.is_file() or not (ROOT/'.provider_envs/browser/node_modules/playwright/package.json').is_file() or not shutil.which('node'):
        raise ValueError('Chrome, Node and the existing local Playwright component are required')
    return candidate,target,chrome


def copy_extension(candidate,target,port):
    if not 49152<=port<=65535:
        raise ValueError('Expected isolated ephemeral port')
    dest=target/'extension'
    shutil.copytree(candidate/'extension',dest)
    worker=dest/'background.js'
    text=worker.read_text(encoding='utf-8')
    old='const PORTS = [48765];'
    if text.count(old)!=1:
        raise ValueError('Unexpected port layout')
    worker.write_text(text.replace(old,f'const PORTS = [{port}];'),encoding='utf-8')
    monitor=dest/'pla-monitor.js'
    text=monitor.read_text(encoding='utf-8')
    old='const HOST = "io.pla.browser_companion";'
    if text.count(old)!=1:
        raise ValueError('Unexpected Native Host layout')
    monitor.write_text(text.replace(old,'const HOST = "io.pla.r5_live_disabled";'),encoding='utf-8')
    manifest=dest/'manifest.json'
    data=json.loads(manifest.read_text(encoding='utf-8'))
    data['name']='PLA R5 Isolated Account Acceptance (no native host)'
    data['permissions'].remove('nativeMessaging')
    data['host_permissions']=[f'http://127.0.0.1:{port}/*' if x=='http://127.0.0.1:48765/*' else x for x in data['host_permissions']]
    if any('48765' in x for x in data['host_permissions']):
        raise ValueError('Production port retained')
    manifest.write_text(json.dumps(data,indent=2),encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--candidate',type=Path,required=True)
    p.add_argument('--manifest-sha256',required=True)
    p.add_argument('--label',required=True)
    p.add_argument('--launch',action='store_true',help='Explicitly launch a new browser and isolated mode child')
    a=p.parse_args()
    candidate,target,chrome=preflight(a.candidate,a.manifest_sha256.lower(),a.label)
    print('Verified candidate; fresh test root:',target,flush=True)
    if not a.launch:
        print('READ-ONLY PRECHECK; browser and engine were not started.')
        return
    target.mkdir(parents=True,exist_ok=False)
    engine=ModeEngineProcess(candidate,target/'mode-data',port=0,require_portable=True)
    try:
        ready=engine.start()
        copy_extension(candidate,target,ready['port'])
        print('Isolated engine ready. Manually sign in and use NEW disposable chats only. No PLA app or native tools.',flush=True)
        subprocess.run(['node',str(HERE/'launch_r5_isolated_live.cjs'),str(target),str(chrome)],check=True)
    finally:
        engine.stop()
        print('Only the owned isolated engine was stopped. Dedicated account profile remains private; do not copy it into reports.')


if __name__=='__main__':
    main()
