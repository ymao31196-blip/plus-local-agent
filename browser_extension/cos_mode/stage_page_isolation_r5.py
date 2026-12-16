"""R5 page ownership isolation overlay; no production/browser actions.

Exact V4 parent; changes only the extension's own namespaces and automation
admission. A detected legacy observer is a veto, never a new grant. Do not
remove foreign page observers, operate foreign controls or import their state.
"""
from pathlib import Path
import argparse
import json
import re
import shutil
import subprocess
import tempfile

from stage_goal_human_pause_r5 import BUILD, MANIFEST, edit, sha
from stage_mode_delivery_r5 import inventory, delta
from verify_mode_ui_delivery import verify
from stage_display_ownership_delivery_r5 import verify_delivery

HERE = Path(__file__).resolve().parent
PARENT = BUILD / 'cos-mode-r5-display-ownership-v4'
PIN = 'aa241fc645d39f0e63e5f80a8c98ae0ae4da1de18d97d666c4a136e4cba6fab6'
SOURCES = ('stage_page_isolation_r5.py', 'test_page_isolation_r5.cjs')
PAGE_EVENTS = ('cos-app-sighting', 'cos-conversation-deleted', 'cos-core-mention',
               'cos-history-rate-limit', 'cos-request-origin', 'cos-request-trace',
               'cos-resume-request', 'cos-resume-response', 'cos-send-model',
               'cos-send-request', 'cos-usage', 'cos-usage-request')


def namespace(text):
    # Extension-only classes, messages, stamps and storage keys. The bridge's
    # x-clf-* headers and the original engine protocol are deliberately untouched.
    text = re.sub(r'(?<![\w-])clf-', 'pla-clf-', text)
    text = text.replace('data-clf-', 'data-pla-clf-').replace('--clf-', '--pla-clf-')
    text = re.sub(r'\bclf(?=[A-Z][A-Za-z]+)', 'plaClf', text)
    text = re.sub(r'\b__cosUsage', '__plaUsage', text)
    text = text.replace('__clfFiberHelper', '__plaFiberHelper')
    pattern = r'(?<![\w-])(?:' + '|'.join(map(re.escape, sorted(PAGE_EVENTS, key=len, reverse=True))) + r')(?![\w-])'
    return re.sub(pattern, lambda m: 'pla-' + m.group(0), text)


def patch_fiber(text):
    # Only report presence of the old observer slots, no foreign state or page
    # content. Legacy PLA from an in-place extension upgrade is also a veto.
    return edit(text, "    const data = event.data;\n    if (!data || typeof data !== 'object' || ![ASK,",
        """    const data = event.data;
    if (data?.source === 'pla-mode-driver-ask' && event.origin === location.origin) {
      const nonce = typeof data.nonce === 'string' ? data.nonce.slice(0,64) : '';
      if (nonce) post({source:'pla-mode-driver-reply',nonce,
        foreign: Boolean(window.__clfFiberHelper || window.__cosUsageObserver)},location.origin);
      return;
    }
    if (!data || typeof data !== 'object' || ![ASK,""")


def patch_usage(text):
    # Each observer used to repeatedly wrap the other's fetch/WS wrapper when
    # refreshed. Do not attach or reattach ours on a conflicted document.
    text = edit(text, '  const OBSERVER_VERSION = 8;',
        """  const foreignObserver = () => Boolean(window.__clfFiberHelper || window.__cosUsageObserver);
  if (foreignObserver()) return;
  const OBSERVER_VERSION = 8;""")
    text = edit(text, "if (!active || typeof window.WebSocket !== 'function'",
        "if (!active || foreignObserver() || typeof window.WebSocket !== 'function'")
    text = edit(text, "active && !observedSockets.has(socket)", "active && !foreignObserver() && !observedSockets.has(socket)")
    text = edit(text, "if (!active) { streams.clear(); return; }",
        "if (!active || foreignObserver()) { streams.clear(); return; }")
    text = edit(text, "if (!active || window.fetch === observedFetch",
        "if (!active || foreignObserver() || window.fetch === observedFetch")
    text = edit(text, "    observedFetch = function (...args) {\n",
        "    observedFetch = function (...args) {\n      if (!active || foreignObserver()) return downstreamFetch.apply(this, args);\n")
    text = edit(text, "    if (active) nativePost(...args);", "    if (active && !foreignObserver()) nativePost(...args);") if '    if (active) nativePost(...args);' in text else edit(text, 'const post = (...args) => { if (active) nativePost(...args); };', 'const post = (...args) => { if (active && !foreignObserver()) nativePost(...args); };')
    return text


DRIVER = """  // This probe is only a negative coexistence fence, not send authority.
  // Missing/foreign proof leaves the original obligation intact. Other native,
  // document, round-budget and human-pause gates still have to pass.
  function plaCheckModeDriver() {
    let nonce;
    try { nonce = window.crypto.randomUUID(); } catch { return Promise.resolve(false); }
    return new Promise(resolve => {
      let timer;
      const finish = result => {
        clearTimeout(timer);
        window.removeEventListener('message', receive);
        resolve(result);
      };
      const receive = event => {
        const data = event.data;
        if (event.source !== window || event.origin !== location.origin ||
            data?.source !== 'pla-mode-driver-reply' || data.nonce !== nonce ||
            typeof data.foreign !== 'boolean') return;
        finish(!data.foreign);
      };
      window.addEventListener('message', receive);
      timer = setTimeout(() => finish(false), 750);
      try { window.postMessage({source:'pla-mode-driver-ask',nonce},location.origin); }
      catch { finish(false); }
    });
  }
  const PLA_DRIVER_HOLD = '检测到其他自动化监听器或页面隔离未就绪；保留待续发状态，请使用单一模式驱动';

"""


def patch_content(text):
    text = edit(text, '  function sendSubmittedText(stillCurrent,', DRIVER+'  async function sendSubmittedText(stillCurrent,')
    text = edit(text,
        '    return CLF_DOM.send({ stillCurrent, stillCurrentAfterClick, clearAcceptedDraft, beforeSend, acceptUserReceipt,',
        '''    if (!await plaCheckModeDriver() || !stillCurrent()) { explain?.('page-busy'); return false; }
    const authorize = async current => {
      if (!await plaCheckModeDriver() || !current()) return false;
      return beforeSend ? beforeSend(current) : true;
    };
    return CLF_DOM.send({ stillCurrent, stillCurrentAfterClick, clearAcceptedDraft, beforeSend: authorize, acceptUserReceipt,''')
    text = edit(text, "  async function requestGoalDraft(forTurn, current, terminalRequired = false) {\n    goalTypingSince = 0;",
        """  async function requestGoalDraft(forTurn, current, terminalRequired = false) {
    const driverAllowed = await plaCheckModeDriver();
    if (!current()) return;
    if (!driverAllowed) {
      setGoalPhase('settling', PLA_DRIVER_HOLD);
      void retryGoalDraft(forTurn, true);
      return;
    }
    goalTypingSince = 0;""")
    text = edit(text, "      const failure = reply?.data || reply || {};\n      if (failure.error === 'goal_waiting_human')",
        """      const failure = reply?.data || reply || {};
      if (failure.error === 'pla_mode_driver_conflict') {
        setGoalPhase('settling', PLA_DRIVER_HOLD);
        void retryGoalDraft(forTurn, true);
        return;
      }
      if (failure.error === 'goal_waiting_human')""")
    text = edit(text, "    if (draft.finishReview === 'awaiting') {\n      if (!onDocument() || !plaFinishConfirmation(draft)) return;",
        """    if (draft.finishReview === 'awaiting') {
      if (!await plaCheckModeDriver() || !onDocument() || goalBusy || !goalUsable() ||
          !plaFinishConfirmation(draft)) return;""")
    text = edit(text, "    if (draft.stage !== 'ready' || !draft.reply) return;\n    // A turn started",
        """    if (draft.stage !== 'ready' || !draft.reply) return;
    if (!await plaCheckModeDriver()) {
      if (onDocument() && goalDraft?.token === draft.token) setGoalPhase('settling', PLA_DRIVER_HOLD);
      return;
    }
    if (!onDocument() || goalBusy || !goalUsable() || goalDraft?.token !== draft.token ||
        goalConfig?.queuePending || goalConfig?.slotWait) return;
    // A turn started""")
    text = edit(text, '  async function inspectRepairPage(message) {\n    const target = conversationId, forEpoch = epoch;',
        """  async function inspectRepairPage(message) {
    const target = conversationId, forEpoch = epoch;
    if (!await plaCheckModeDriver()) return {safe:false,why:'page-busy'};""")
    text = edit(text, '  async function acceptDesktopInput(message) {\n    if (message.edit)',
        '''  async function acceptDesktopInput(message) {
    if (!await plaCheckModeDriver()) return false;
    if (message.edit)''')
    text = edit(text, "      const authorized = await ask({ type: 'desktop_input', id: input.id, owner: input.owner, conversationId: target, authorize: true });",
        """      if (!await plaCheckModeDriver() || !idle() || !editor.current()) return false;
      const authorized = await ask({ type: 'desktop_input', id: input.id, owner: input.owner, conversationId: target, authorize: true });""")
    text = edit(text, "      if (message.type === 'pla-finish-confirm-check') {",
        """      if (message.type === 'pla-mode-driver-check') {
        if (_sender?.id!==chrome.runtime.id ||
            (_sender.url&&_sender.url!==chrome.runtime.getURL('background.js'))) {
          sendResponse({ok:false}); return false;
        }
        void plaCheckModeDriver().then(allowed=>sendResponse({ok:alive&&allowed})).catch(()=>sendResponse({ok:false}));
        return true;
      }
      if (message.type === 'pla-finish-confirm-check') {""")
    return text


def patch_worker(text):
    # The worker's own document check is still mandatory; this only adds a veto
    # before creating helper work or changing the automation queue.
    gate = """    if (!(await tabReply(source.tab,{type:'pla-mode-driver-check'},{documentId:source.documentId}))?.ok || !ownsDocument(source))
      return {ok:false,status:409,error:'pla_mode_driver_conflict',data:{error:'pla_mode_driver_conflict',retryable:true}};
"""
    text = edit(text, "  async goal_draft(message, _sender, source) {\n    await load();\n    if (!ownsDocument(source)) return { ok: false, error: 'stale_document' };\n",
        "  async goal_draft(message, _sender, source) {\n    await load();\n    if (!ownsDocument(source)) return { ok: false, error: 'stale_document' };\n"+gate)
    text = edit(text, "  async goal_open(message, _sender, source) {\n    await load();\n    if (!ownsDocument(source)) return { ok: false, error: 'stale_document' };\n",
        "  async goal_open(message, _sender, source) {\n    await load();\n    if (!ownsDocument(source)) return { ok: false, error: 'stale_document' };\n"+gate)
    text = edit(text, "    const body = {conversationId};\n    if (['draft','status','cancel','commit'].includes(action))",
        """    if (['draft','commit','queue'].includes(action)) {
"""+gate+"""    }
    const body = {conversationId};
    if (['draft','status','cancel','commit'].includes(action))""")
    # Goal owed-follow-up repairs may otherwise reload a page which failed to
    # identify itself. Do not claim a repair of an existing tab without a fresh
    # exact-document response. Other recovery policies are unchanged.
    text = edit(text, "      if (!target && policy.browserOnly === true) continue;",
        """      if (!target && policy.browserOnly === true) continue;
      if (target && reason === 'goal' &&
          (!documentId || !(await tabReply(target.id,{type:'pla-mode-driver-check'},{documentId}))?.ok ||
           tabDocuments[String(target.id)] !== documentId)) {
        await call(`/status?repairHeld=${encodeURIComponent(token)}&why=page-busy`);
        continue;
      }""")
    return text


def verify_isolation(resource):
    meta = json.loads((resource / MANIFEST).read_text(encoding='utf-8'))
    if meta.get('r5_page_isolation') != 1 or meta.get('r5_page_isolation_parent_manifest_sha256') != PIN:
        raise ValueError('Invalid page isolation lineage')
    if meta.get('r5_display_ownership_delivery') != 2 or meta.get('r5_tool_receipt_repair') != 2 or meta.get('r5_human_pause') != 2:
        raise ValueError('Missing inherited R5 delivery')
    if meta.get('r5_page_isolation_sources_sha256') != {name: sha(HERE/name) for name in SOURCES}:
        raise ValueError('Page isolation source drift')
    if sha(PARENT / MANIFEST) != PIN:
        raise ValueError('Page isolation parent drift')
    parent = json.loads((PARENT / MANIFEST).read_text(encoding='utf-8'))
    changed = delta(meta['packaged_files_sha256'], parent['packaged_files_sha256'])
    if sorted(changed) != meta.get('r5_page_isolation_changed_files') or not changed or any(not n.startswith('extension/') for n in changed):
        raise ValueError('Unexpected page isolation delta')
    verify(resource, resource, check_shared_source=True)
    verify_delivery(resource)
    print('R5_PAGE_ISOLATION_SOURCE_AND_RESOURCE_PASS')


def converge(parent, output):
    parent, output = parent.resolve(), output.resolve()
    if output.exists() or output.parent != BUILD.resolve() or output == parent:
        raise ValueError('Use a new independent child of browser_extension/build')
    if sha(parent / MANIFEST) != PIN:
        raise ValueError('Unexpected display V4 parent')
    verify(parent, parent, check_shared_source=True)
    verify_delivery(parent)
    meta = json.loads((parent / MANIFEST).read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='pla-r5-page-isolation-', dir=BUILD) as temp:
        resource = Path(temp)/'resource'
        shutil.copytree(parent, resource)
        # No backend wire/API names are renamed; change the paired extension only.
        for f in (resource/'extension').iterdir():
            if f.suffix not in {'.js','.css','.html'}: continue
            src = f.read_text(encoding='utf-8')
            new = namespace(src)
            new = {'fiber.js':patch_fiber,'content.js':patch_content,'usage.js':patch_usage,
                   'background.js':patch_worker}.get(f.name,lambda x:x)(new)
            if new != src:
                f.write_text(new, encoding='utf-8', newline='\n')
                if f.suffix == '.js': subprocess.run(['node','--check',str(f)],check=True)
        hashes = inventory(resource)
        del hashes[MANIFEST]
        changed = delta(hashes, meta['packaged_files_sha256'])
        if not changed or any(not name.startswith('extension/') for name in changed):
            raise ValueError('Unexpected page isolation delta')
        meta.update(status='portable_r5_page_isolation_not_installed',r5_page_isolation=1,
            r5_page_isolation_parent_manifest_sha256=PIN,
            r5_page_isolation_changed_files=sorted(changed),
            r5_page_isolation_sources_sha256={name:sha(HERE/name) for name in SOURCES},
            extension_sha256=inventory(resource/'extension'),packaged_files_sha256=hashes)
        (resource/MANIFEST).write_text(json.dumps(meta,indent=2)+'\n',encoding='utf-8',newline='\n')
        verify_isolation(resource)
        if sha(parent/MANIFEST)!=PIN: raise ValueError('Parent drift')
        resource.rename(output)
    print(json.dumps({'candidate':str(output),'manifest_sha256':sha(output/MANIFEST),
                    'status':'PORTABLE_RESOURCE_VERIFIED_NOT_INSTALLED','changed':sorted(changed)},indent=2))


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group(required=True)
    group.add_argument('--output',type=Path)
    group.add_argument('--verify-resource',type=Path)
    a=p.parse_args()
    if a.verify_resource: verify_isolation(a.verify_resource)
    else: converge(PARENT,a.output)

