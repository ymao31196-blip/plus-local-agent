"""Build two isolated extensions. The installed CoS desktop is not modified.

The output is for development review only; installing the CoS fork would
activate the original upstream extension's behavior, including pairing.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from stage_cos_engine import SUPPORTED_BASELINES, HOOK, HERE, sha

PLA_ID = 'idkmjhpfmbbhkopfhijahbigpdbfacea'
PEER_HOOK = '''  // PLA peer presentation port; keep the recorder lifetime and CoS engine.
  if (!TEST_MODE && globalThis.chrome?.runtime?.onMessage) {
    const plaPeerAuthority = Object.freeze({});
    const plaCosModePort = createPlaCosModePort({
      composerChat, configuration: () => goalConfig,
      connected: () => alive && status.connected === true && status.paired === true,
      eligible: () => alive && !desktopDecisionChat(),
      usable: goalUsable, phase: () => goalPhase,
      reason: () => goalError || objectiveError || '', setMode, saveObjective,
      peerAuthority: plaPeerAuthority, modeSettled: () => !menuBusy,
      objectiveSettled: () => !objectiveBusy
    });
    rememberCleanup(installPlaCosPeerPage({port: plaCosModePort, authority: plaPeerAuthority, isAlive: () => alive}));
  }

'''


def read_json(p):
    return json.loads(p.read_text(encoding='utf-8'))


def write_json(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def replace(p, old, new):
    data = p.read_text(encoding='utf-8')
    if data.count(old) != 1:
        raise ValueError(f'Expected one anchor: {p.name}')
    p.write_text(data.replace(old, new), encoding='utf-8', newline='\n')


def verify(root, entries):
    for name, expected in entries.items():
        if sha(root / name) != expected:
            raise ValueError(f'Baseline hash changed: {name}')


def install_file(root, name, target=None):
    shutil.copy2(HERE / name, root / (target or name))


def stage(source, view, output):
    source, view, output = map(Path.resolve, (source, view, output))
    if output.exists() or source in output.parents or view in output.parents:
        raise ValueError('Use a new independent output directory')
    baseline = read_json(source / 'PLA_COS_STAGE.json')
    ui = read_json(view / 'PLA_COS_VIEW_STAGE.json')
    version = baseline['upstream_version']
    pin = SUPPORTED_BASELINES.get(version)
    if not pin or baseline['upstream_commit'] != pin or baseline['license'] != 'MIT':
        raise ValueError('Unexpected CoS baseline')
    verify(source, baseline['unchanged_core_sha256'])
    verify(source, baseline['patched_sha256'])
    verify(view, ui['output_sha256'])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='cos-peer-') as temporary:
        root = Path(temporary) / 'artifact'
        cos, pla = root / 'cos-extension', root / 'pla-extension'
        shutil.copytree(source / 'extension', cos)
        shutil.copytree(view, pla)
        shutil.copy2(source / 'LICENSE', root / 'CoS-LICENSE')
        pm, cm = read_json(pla / 'manifest.json'), read_json(cos / 'manifest.json')
        digest = hashlib.sha256(base64.b64decode(pm['key'])).hexdigest()[:32]
        if ''.join(chr(97 + int(c, 16)) for c in digest) != PLA_ID:
            raise ValueError('Unexpected PLA extension identity')
        if 'externally_connectable' in cm:
            raise ValueError('Unexpected CoS external access')
        cm['externally_connectable'] = {'ids': [PLA_ID]}
        cb = cm['content_scripts'][0]['js']
        index = cb.index('content.js')
        cb[index:index] = ['pla-peer-protocol.js', 'pla-peer-page.js']
        install_file(cos, 'mode_port.js', 'pla-mode-port.js')
        for name in ('protocol', 'background', 'page', 'optin'):
            install_file(cos, 'peer_' + name + '.js', 'pla-peer-' + name + '.js')
        replace(cos / 'content.js', HOOK, PEER_HOOK)
        replace(cos / 'background.js', "import './i18n.js';", "import './i18n.js';\nimport './pla-peer-protocol.js';\nimport './pla-peer-background.js';")
        # The original recorder also revives existing tabs after an extension
        # reload. Inject the same helper dependencies as the static manifest.
        replace(cos / 'background.js', "await chrome.scripting.executeScript({ target, files: ['content.js'] });", "await chrome.scripting.executeScript({ target, files: ['pla-mode-port.js', 'pla-peer-protocol.js', 'pla-peer-page.js', 'content.js'] });")
        replace(cos / 'popup.html', '<script src="popup.js"></script>', '''<script src="popup.js"></script>
    <section>
      <label><input id="pla-peer-consent" type="checkbox" disabled> Allow PLA mode controls in the current chat</label>
      <p>Off by default. While enabled, the PLA extension can read mode/goal and request mode changes or save/start a goal in the same ChatGPT document. Revoking access does not stop existing tasks.</p>
      <p>CoS extension ID: <code id="pla-peer-id"></code></p>
      <p id="pla-peer-status" role="status"></p>
    </section>
    <script src="pla-peer-optin.js"></script>''')
        write_json(cos / 'manifest.json', cm)
        pb = pm['content_scripts'][0]['js']
        index = pb.index('mode_port.js')
        pb[index:index+1] = ['peer_protocol.js','peer_port.js']
        (pla / 'mode_port.js').unlink()
        for name in ('peer_protocol.js','peer_port.js','peer_settings.js'):
            install_file(pla, name)
        pm['description'] = 'PLA presentation and monitor with opt-in CoS peer transport. Development stage.'
        write_json(pla / 'manifest.json', pm)
        replace(pla / 'panel.html', '<div id="notice" role="status"></div>', '''<div id="notice" role="status"></div>
    <details class="layout-help"><summary>CoS 模式引擎（接入版）</summary>
      <p>先在 CoS 接入版弹窗明确授权 PLA，再填写该扩展 ID。PLA 不接管配对凭据，也不独立续发。</p>
      <label>CoS ID <input id="pla-cos-peer-id" type="text" maxlength="32" autocomplete="off" spellcheck="false"></label>
      <button id="pla-cos-peer-save" type="button">连接</button>
      <button id="pla-cos-peer-remove" type="button">断开</button>
      <div id="pla-cos-peer-status" role="status"></div>
    </details>''')
        replace(pla / 'panel.html', '<script src="panel.js"></script>', '<script src="panel.js"></script><script src="peer_settings.js"></script>')
        write_json(root / 'PLA_COS_PEER_STAGE.json', {
            'status':'development_only_not_installed', 'upstream_commit':pin, 'upstream_version':version,
            'backend_source_verified': baseline['unchanged_core_sha256'], 'backend_patched':False,
            'pla_extension_id':PLA_ID, 'consent_default':False,
            'pla_permissions_unchanged':pm['permissions'] == read_json(view / 'manifest.json')['permissions'],
            'plan_available':False, 'live_backend_tested':False,
            'cos_sha256':{str(p.relative_to(cos)).replace('\\','/'):sha(p) for p in sorted(cos.rglob('*')) if p.is_file()},
            'pla_sha256':{str(p.relative_to(pla)).replace('\\','/'):sha(p) for p in sorted(pla.rglob('*')) if p.is_file()},
        })
        shutil.move(str(root), str(output))
    return output


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--view', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args()
    print(stage(args.source,args.view,args.output))
