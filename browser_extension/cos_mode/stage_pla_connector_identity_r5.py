"""Detach the active R5 extension's mode identity from CoS without rebuilding Desktop.

The existing PLA App ID is the explicit local deployment pin, NOT a name
heuristic or proof that an MCP request reached PLA. Only the native page's
exact-ID sighting supplies a mention/name. Existing execution/receipt gates,
the extension ID, bridge protocol, native host and backend bytes stay intact.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / 'build'
PARENT = BUILD / 'cos-mode-r5-shell-layout-2158-gear-menu-fusion-fix'
TARGET = BUILD / 'pla-r5-connector-identity-v1'
PIN = '48807551024ea878bd04665225c9ae18dcef5fb8d070cb8f28b7db17c4667ee7'
APP = 'asdk_app_6ac9118036f4819196b7908f6809c9fc'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob('*') if p.is_file()}


def edit(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f'Unexpected source anchor: {old[:100]!r}')
    return s.replace(old, new, 1)


def span(s, start, end, replacement):
    if s.count(start) != 1:
        raise ValueError(f'Unexpected source start: {start}')
    a = s.index(start)
    b = s.index(end, a + len(start))
    return s[:a] + replacement + s[b:]


def background(s):
    s = span(s, 'function cleanOwnCoreApp(value) {', '/** The app\'s names,', f'''const PLA_CONNECTOR_ID = '{APP}';
function cleanOwnCoreApp(value) {{
  return value?.appId === PLA_CONNECTOR_ID && typeof value.name === 'string' &&
    value.name.trim() && value.name.length <= 80 && !/[\\x00-\\x1f\\x7f]/.test(value.name)
    ? {{ appId: PLA_CONNECTOR_ID, name: value.name }} : null;
}}

// Project only our explicitly pinned connector. Legacy backend status is not
// an identity source and cannot re-enrol CoS or another machine's connector.
function plaConnectorIdentity() {{
  const app = cleanOwnCoreApp(ownCoreApp);
  return {{connectorNames: {{core: app?.name || '', desktop: '', plugins: ''}},
    connectorApps: {{core: app ? [{{...app, linkId: null}}] : [], desktop: [], plugins: []}},
    ownCoreApp: app}};
}}

''')
    s = edit(s, 'identity: { connectorNames, connectorApps, ownCoreApp }', 'identity: plaConnectorIdentity()')
    s = edit(s, '      connectorNames,\n      connectorApps,\n      ownCoreApp,', '      ...plaConnectorIdentity(),')
    s = span(s, '  async core_plugin(message, _sender, source) {', '  // A page read ChatGPT', '''  async core_plugin(message, _sender, source) {
    if (!ownsDocument(source)) return { ok: false };
    if (message.missing === true && message.appId === undefined) {
      await rememberOwnCoreApp(null);
      return { ok: true, observed: false };
    }
    const observed = cleanOwnCoreApp(message);
    if (!observed) return { ok: false };
    await rememberOwnCoreApp(observed);
    // A page sighting is not a served-request or tunnel proof. Do not feed
    // the legacy backend's CoS Core installation/proof state.
    return { ok: true, observed: true };
  },
''')
    return s


def content(s):
    s = edit(s, '  let coreCandidates = [], plaAutomaticCandidate = null;', f'''  const PLA_CONNECTOR_ID = '{APP}';
  let plaAutomaticCandidate = null;''')
    s = span(s, '    const valid = (path) =>', '    corePluginList =', '''    const candidate = event.data.plaCandidate;
    plaAutomaticCandidate = candidate?.path === `app://${PLA_CONNECTOR_ID}` &&
      typeof candidate.name === 'string' && candidate.name.trim() && candidate.name.length <= 80 &&
      !/[\\x00-\\x1f\\x7f]/.test(candidate.name) ? {path:candidate.path, name:candidate.name} : null;
''')
    s = span(s, '  function reportCorePlugin() {', '  /**\n   * Whether ordinary app-owned prompts', '''  function reportCorePlugin() {
    const core = plaAutomaticCandidate;
    const report = core ? JSON.stringify(core) : corePluginList ? 'missing' : null;
    if (!report || report === reportedCorePlugin) return;
    reportedCorePlugin = report;
    const message = core ? {type:'core_plugin', appId:PLA_CONNECTOR_ID, name:core.name}
      : {type:'core_plugin', missing:true};
    void ask(message).then(reply => { if (!reply?.ok) reportedCorePlugin = null; })
      .catch(() => { reportedCorePlugin = null; });
  }
  function currentPlaAutomaticMention() {
    return goalConfig?.automaticApp === 'pla' && plaAutomaticCandidate ? {...plaAutomaticCandidate} : null;
  }
  function currentCoreMention() {
    if (plaAutomaticCandidate) return {...plaAutomaticCandidate};
    // A complete list revokes a stale sighting. Never fall back to CoS or a
    // same-named foreign app. Before a list arrives only the exact saved ID
    // is eligible, as in the original cross-tab bootstrap.
    return !corePluginList && knownOwnCore?.path === `app://${PLA_CONNECTOR_ID}`
      ? {...knownOwnCore} : null;
  }
  function currentPluginsMention() { return null; }
''')
    s = span(s, "  const LEGACY_CONNECTORS = ['TobisComputer'];", '  /**\n   * One visible turn', '''  function ourConnectorApp(name) {
    return typeof name === 'string' && !!name && CLF_DOM.connectorApps().some(app =>
      app.appId === PLA_CONNECTOR_ID && app.name === name);
  }

  function ourConnectorSeen(seen) {
    if (!seen) return false;
    const path = typeof seen.path === 'string' ? seen.path : '';
    const id = /^\\/(asdk_app_[A-Za-z0-9_-]+)(?:\\/|$)/.exec(path)?.[1];
    if (id) return id === PLA_CONNECTOR_ID && seen.own !== false;
    if (typeof seen.own === 'boolean') return seen.own;
    if (ourConnectorApp(seen.app)) return true;
    const end = path.indexOf('/', 1);
    return end > 1 && ourConnectorApp(path.slice(1, end));
  }

''')
    s = edit(s, "known && typeof known.appId === 'string' && /^asdk_app_[A-Za-z0-9_-]{1,160}$/.test(known.appId) &&", 'known && known.appId === PLA_CONNECTOR_ID &&')
    s = edit(s, '  let ownNamesKnown = false;\n', '')
    s = edit(s, 'if (reply?.connectorNames && CLF_DOM.setConnectorNames(reply.connectorNames)) { ownNamesKnown = true; reportCorePlugin(); }', 'if (reply?.connectorNames && CLF_DOM.setConnectorNames(reply.connectorNames)) reportCorePlugin();')
    return s


def dom(s):
    s = span(s, '  let ownConnectors = null;', '  /** This install\'s proven connector apps', '''  function setConnectorNames(names) {
    // Compatibility with the old bridge envelope; the names themselves do
    // not grant identity. connectorNames() projects exact app sightings.
    return !!names && typeof names.core === 'string' && names.desktop === '' && names.plugins === '';
  }
''')
    s = edit(s, "if (!app || typeof app.appId !== 'string' || !/^asdk_app_[A-Za-z0-9_-]{1,160}$/.test(app.appId)) continue;", f"if (surface !== 'core' || app?.appId !== '{APP}') continue;")
    s = edit(s, 'const connectorNames = () => [...(ownConnectors || PLAIN_CONNECTORS)];', "const connectorNames = () => [ownApps.find(app => app.surface === 'core')?.name || '', '', ''];")
    return s


def fiber(s):
    s = span(s, '  let OUR_APPS =', '  /** The Plugins connector', '''  // CoS names above remain display labels only. Never adopt a connector
  // by its name or from the legacy bridge's advertised aliases.
  let OUR_APPS = ['', '', ''];
  function adoptAppNames(_names) { /* identity derives from exact IDs below */ }
''')
    s = edit(s, "if (!app || typeof app.appId !== 'string' || !APP_ID.test(app.appId) || !SURFACES.includes(app.surface)) continue;", f"if (app?.appId !== '{APP}' || app.surface !== 'core') continue;")
    s = edit(s, '    OUR_APP_IDS = next;', "    OUR_APP_IDS = next;\n    OUR_APPS = [next[0]?.name || '', '', ''];")
    s = edit(s, "    if (typeof name !== 'string') return false;\n    for (let at = 0; at < LEGACY_APPS.length; at++) if (LEGACY_APPS[at] === name) return true;", "    if (typeof name !== 'string' || !name) return false;")
    s = edit(s, '    if (!known.length) return true;', '    if (!known.length) return false;')
    s = edit(s, '    if (appId && OUR_APP_IDS.some(app => app.appId === appId)) return true;', f"    if (appId) return appId === '{APP}';")
    s = edit(s, '    if (typeof path !== \'string\' || path.charCodeAt(0) !== 47) return false;\n    const linkId = linkIdOf(path);', f"    if (typeof path !== 'string' || path.charCodeAt(0) !== 47) return false;\n    const appId = appIdOf(path);\n    if (appId) return appId === '{APP}';\n    const linkId = linkIdOf(path);")
    s = edit(s, '    const names = [...OUR_APPS];', '    const names = OUR_APPS.filter(Boolean);')
    return s


def usage(s):
    # Keep the already validated exact-ID observer and complete-list revocation.
    # CoS hints are no longer candidates for our own automatic connector.
    return edit(s, "if (!id || typeof hint.name !== 'string' || !(CORE_NAME.test(hint.name) || PLUGINS_NAME.test(hint.name))) continue;", f"if (id !== '{APP}' || typeof hint.name !== 'string') continue;")


TRANSFORMS = {'background.js': background, 'content.js': content,
              'chatgpt-dom.js': dom, 'fiber.js': fiber, 'usage.js': usage}


def main():
    marker = PARENT / 'CURRENT_ACTIVE_SOURCE.json'
    if sha(marker) != PIN:
        raise ValueError('Active parent manifest changed')
    meta = json.loads(marker.read_text(encoding='utf-8-sig'))
    base = PARENT / 'extension'
    before = inventory(base)
    if before != meta['extension_sha256'] or meta['pair_protocol'] != 16:
        raise ValueError('Active parent inventory/protocol mismatch')
    if TARGET.exists():
        raise FileExistsError(TARGET)
    with tempfile.TemporaryDirectory(prefix='pla-connector-stage-', dir=BUILD) as temp:
        dest = Path(temp) / 'extension'
        shutil.copytree(base, dest)
        for name, transform in TRANSFORMS.items():
            p = dest / name
            original = p.read_text(encoding='utf-8')
            p.write_text(transform(original), encoding='utf-8', newline='\n')
            subprocess.run(['node', '--check', str(p)], check=True)
        after = inventory(dest)
        assert before.keys() == after.keys()
        assert {k for k in before if before[k] != after[k]} == set(TRANSFORMS)
        assert inventory(base) == before
        subprocess.run(['node', str(HERE / 'test_pla_connector_identity_r5.cjs'), str(dest)], check=True)
        record = {'status': 'SOURCE_VERIFIED_NOT_INSTALLED', 'parent_manifest_sha256': PIN,
                  'parent_engine_sha256': meta['parent_engine_sha256'], 'pair_protocol': 16,
                  'pla_app_id': APP, 'extension_sha256': after,
                  'changed_files': sorted(TRANSFORMS), 'live_acceptance': 'pending',
                  'desktop_rebuilt': False, 'backend_changed': False}
        TARGET.mkdir()
        shutil.move(str(dest), str(TARGET / 'extension'))
        (TARGET / 'CONNECTOR_IDENTITY_STAGE.json').write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8')
    print(f'PASS: exact active parent, five source deltas, unchanged key/permissions/protocol: {TARGET}')


if __name__ == '__main__':
    main()
