"""Assemble ONE PLA extension from the verified CoS source and retained PLA UI.

No external extension messages, old scheduler, copied credentials, or installed
files. The first integration still uses the original CoS HTTP backend; moving
that backend into PLA is a separate source integration, not a protocol rewrite.
"""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from stage_cos_engine import HOOK, HERE, SUPPORTED_BASELINES, sha
from stage_cos_peer import PLA_ID, read_json, write_json, verify


def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'Single extension anchor changed: {old[:100]}')
    return text.replace(old, new, 1)


def update(path, old, new):
    path.write_text(change(path.read_text(encoding='utf-8'), old, new), encoding='utf-8', newline='\n')


SINGLE_HOOK = '''  // Single-extension UI port. The existing recorder is the one engine owner.
  if (!TEST_MODE) {
    const ordinaryRoute = () => {
      const u = new URL(location.href);
      return u.origin === 'https://chatgpt.com' && !u.search && !u.hash;
    };
    const port = createPlaCosModePort({
      composerChat: () => {
        const where = composerChat();
        if (!ordinaryRoute() || (where.state === 'chat' && PlaSessionIdentity.mainId(location.href) !== where.id))
          return {state:'moving', id:''};
        return where;
      },
      configuration: () => goalConfig,
      connected: () => alive && status.connected === true && status.paired === true,
      eligible: () => alive && ordinaryRoute() && !desktopDecisionChat(),
      usable: goalUsable, phase: () => goalPhase,
      reason: () => goalError || objectiveError || '', setMode, saveObjective,
      modeSettled: () => !menuBusy, objectiveSettled: () => !objectiveBusy
    });
    Object.defineProperty(globalThis, 'PLA_COS_MODE_PORT', {value: port, configurable: true});
    rememberCleanup(() => {
      if (globalThis.PLA_COS_MODE_PORT === port) delete globalThis.PLA_COS_MODE_PORT;
    });
  }

'''


def stage(source, view, output):
    source, view, output = map(Path.resolve, (source, view, output))
    if output.exists() or source in output.parents or view in output.parents or (HERE.parent / 'extension').resolve() in (output, *output.parents):
        raise ValueError('Use a new independent development output directory')
    baseline, ui = read_json(source / 'PLA_COS_STAGE.json'), read_json(view / 'PLA_COS_VIEW_STAGE.json')
    version = baseline['upstream_version']
    pin = SUPPORTED_BASELINES.get(version)
    if version != '2.1.56' or baseline['upstream_commit'] != pin or baseline['license'] != 'MIT':
        raise ValueError('Expected pinned CoS 2.1.56 MIT source')
    verify(source, baseline['unchanged_core_sha256'])
    verify(source, baseline['patched_sha256'])
    verify(view, ui['output_sha256'])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='cos-single-') as temp:
        root = Path(temp) / 'artifact'
        ext = root / 'extension'
        shutil.copytree(source / 'extension', ext)
        shutil.copy2(source / 'LICENSE', ext / 'CoS-LICENSE')
        pm, cm = read_json(view / 'manifest.json'), read_json(ext / 'manifest.json')
        key = hashlib.sha256(base64.b64decode(pm['key'])).hexdigest()[:32]
        if ''.join(chr(97 + int(c, 16)) for c in key) != PLA_ID:
            raise ValueError('PLA native host identity changed')
        for name in ['session_identity.js', 'dom_adapter.js', 'pairing_adapter.js', 'panel.html', 'panel.css', 'panel.js', 'mode_view.js']:
            shutil.copy2(view / name, ext / name)
        shutil.copy2(view / 'content.js', ext / 'pla-view.js')
        shutil.copy2(view / 'background.js', ext / 'pla-monitor.js')
        # The service worker is an ES module; avoid importScripts in MV3 modules.
        update(ext/'pla-monitor.js', 'if(typeof importScripts==="function")importScripts("session_identity.js");', 'import "./session_identity.js";')
        update(ext/'pla-monitor.js', '  if (sender.id !== chrome.runtime.id) return false;', '  if (sender.id !== chrome.runtime.id || (msg && Object.hasOwn(msg,"type"))) return false;')
        update(ext/'background.js', "import './i18n.js';", "import './i18n.js';\nimport './pla-monitor.js';")
        # The original CoS worker replies unknown_message for any unrecognized
        # message. Ignore PLA's op namespace so the existing monitor can reply.
        update(ext/'background.js', '  const handler = message && typeof message.type', '  if (message && Object.hasOwn(message, "op")) return false;\n  const handler = message && typeof message.type')
        # Do not introduce CoS's unrelated remote browser-control capability.
        bg = ext/'background.js'
        raw = bg.read_text(encoding='utf-8')
        start, end = raw.index('function getBrowserController() {'), raw.index('function pumpBrowserControl()')
        raw = raw[:start] + 'function getBrowserController() { return Promise.resolve(null); }\n' + raw[end:]
        bg.write_text(raw, encoding='utf-8', newline='\n')
        # Repeat the exact static script order in recovery; PLA's own IIFEs are
        # idempotent, the port is disposed with the original CoS recorder.
        scripts = cm['content_scripts'][0]['js']
        scripts[scripts.index('pla-mode-port.js'):scripts.index('content.js')] = ['session_identity.js','dom_adapter.js','pairing_adapter.js','pla-mode-port.js','mode_view.js']
        scripts.append('pla-view.js')
        update(bg, "await chrome.scripting.executeScript({ target, files: ['content.js'] });", 'await chrome.scripting.executeScript({ target, files: '+json.dumps(scripts[3:])+' });')
        update(ext/'content.js', HOOK, SINGLE_HOOK)
        # Keep the ChatGPT transcript native by default (existing upstream
        # optional renderer remains, and native stop/recovery remains visible).
        update(ext/'content.js', 'let RENDER_STREAM = TEST_MODE ? false : true;', 'let RENDER_STREAM = false;')
        update(ext/'panel.html', '<div id="notice" role="status"></div>', '<div id="notice" role="status"></div>\n    <details class="layout-help"><summary>内置模式引擎</summary><p>当前为单扩展开发版，模式使用内置 CoS 2.1.56 源码。无需另装 CoS 浏览器扩展。桌面后端迁移尚未完成。</p><a href="popup.html" target="_blank" rel="noopener">模式引擎连接与诊断</a></details>')
        # The original popup is an internal diagnostic page, never a second
        # extension. Disable the unrelated optional sign-in transfer UI.
        update(ext/'popup.js', "$('signInTransfer').hidden = !status?.signInOffer && !transferredSignIn && !$('signInTransferResult').textContent;", "$('signInTransfer').hidden = true;")
        pm.update(name='PLA Browser Companion - Embedded CoS development',
                  version=cm['version'], version_name='PLA development / CoS 2.1.56',
                  description='Single PLA extension with embedded CoS mode recorder and PLA monitor.',
                  minimum_chrome_version=cm['minimum_chrome_version'],
                  default_locale=cm['default_locale'],
                  background=cm['background'], content_scripts=cm['content_scripts'])
        pm['permissions'] = list(dict.fromkeys(pm['permissions']+cm['permissions']))
        pm['host_permissions'] = [p for p in cm['host_permissions'] if p.startswith('http://127.0.0.1:') or p in ['https://chatgpt.com/*','https://chat.openai.com/*']]
        # No wildcard hosts, cookies, or cross-extension authority.
        for key in ['optional_permissions','optional_host_permissions','externally_connectable']:
            pm.pop(key, None)
        write_json(ext/'manifest.json', pm)
        write_json(root/'PLA_COS_SINGLE_STAGE.json', {
            'status':'development_only_not_installed', 'upstream_commit':pin, 'upstream_version':version,
            'extension_count':1, 'pla_extension_id':PLA_ID, 'backend_patched':False,
            'backend_still_required':'CoS 2.1.56 desktop bridge', 'plan_available':False,
            'cross_extension_transport':False, 'legacy_driver_loaded':False,
            'permissions_added':sorted(set(pm['permissions'])-set(read_json(view/'manifest.json')['permissions'])),
            'host_permissions':pm['host_permissions'],
            'sha256':{p.relative_to(ext).as_posix():sha(p) for p in sorted(ext.rglob('*')) if p.is_file()}
        })
        root.rename(output)
    return output


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, required=True)
    p.add_argument('--view', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    print(stage(a.source,a.view,a.output))
