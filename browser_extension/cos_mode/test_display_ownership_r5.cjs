// Offline regressions for the R5 PLA-only display ownership overlay.
// No signed-in profile, network, Runtime or production extension is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const candidate = process.argv[2] ? path.resolve(process.argv[2]) : null;
if (!candidate) throw new Error('Pass the staged candidate directory');
const extension = path.join(candidate, 'extension');
const read = name => fs.readFileSync(path.join(extension, name), 'utf8');
const view = read('pla-view.js');
const content = read('content.js');
const css = read('overlay.css');
const manifest = JSON.parse(fs.readFileSync(path.join(candidate, 'PLA_COS_BACKEND_STAGE.json'), 'utf8'));
const identity = require(path.join(extension, 'session_identity.js'));

function section(source, start, end) {
  const a = source.indexOf(start);
  const b = source.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a, 'Missing expected source section');
  return source.slice(a, b);
}

assert.equal(manifest.ui_revision, 'pla-ui-5');
assert.equal(manifest.r5_tool_receipt_repair, 2);
assert.equal(manifest.r5_human_pause, 2);
assert.equal(manifest.r5_display_ownership, 1);
assert.deepEqual(new Set(manifest.r5_display_ownership_changed_files), new Set([
  'extension/content.js', 'extension/overlay.css', 'extension/pla-view.js'
]));

// Blank/new and Temporary Chats cannot use modes. A real conversation route
// restores the mode row. The always-visible PLA monitor is a separate row.
assert.ok(view.includes('const modeRow=document.createElement("div");modeRow.className="mode-row";modeRow.hidden=true;'));
assert.ok(view.includes('.mode-row[hidden]{display:none!important}'));
assert.match(view, /async function refresh\(\)\{checkNavigation\(\);if\(!active\|\|checking\|\|document\.hidden\|\|!routeId\(location\.pathname\)\|\|modeView\.snapshot\(\)\.eligible===false\)return;/);
assert.match(view, /resetToolStatus\(\);nativeTaskClock\.reset\(\);modeMatched=false;syncModeVisibility\(\);modeView\.render\(\);/);
assert.match(view, /function paint\(\)\{syncPlaTheme\(\);syncModeVisibility\(\);modeView\.render\(\);/);

const routeBlock = section(view, '  function routeId(path) {', '  function checkNavigation() {');
let cancelled = 0;
const context = {
  URL,
  location: { href: 'https://chatgpt.com/', pathname: '/' },
  PlaSessionIdentity: identity,
  modeRow: { hidden: true },
  modeView: { cancelDialogs() { cancelled++; } },
};
vm.runInNewContext(routeBlock, context);
assert.equal(context.syncModeVisibility(), false);
assert.equal(context.modeRow.hidden, true);
assert.equal(cancelled, 1);

const chatId = '11111111-1111-4111-8111-111111111111';
context.location = { href: 'https://chatgpt.com/c/' + chatId, pathname: '/c/' + chatId };
assert.equal(context.syncModeVisibility(), true);
assert.equal(context.modeRow.hidden, false);

context.location = { href: 'https://chatgpt.com/?temporary-chat=true', pathname: '/' };
assert.equal(context.syncModeVisibility(), false);
assert.equal(context.modeRow.hidden, true);

context.location = { href: 'https://chatgpt.com/c/' + chatId + '?temporary-chat=true', pathname: '/c/' + chatId };
assert.equal(context.syncModeVisibility(), false);
assert.equal(context.modeRow.hidden, true);

context.location = { href: 'https://chatgpt.com/g/project/c/' + chatId, pathname: '/g/project/c/' + chatId };
assert.equal(context.syncModeVisibility(), true);
assert.equal(context.modeRow.hidden, false);

// CoS still publishes read-only stage state, but its legacy renderer is now
// cleanup-only. Existing stale nodes are removed even if stagePanel is null.
assert.ok(content.includes('globalThis.PLA_COS_STAGE_STATUS = Object.freeze({ read: readPlaModeStage, claim: claimPlaModeStage });'));
const cleanupBlock = section(content, '  let stagePanel = null;', '  /** Only terminal Goal cards linger');
const injectBlock = section(content, '  function injectStage() {', '  async function retireUnsentCompaction');
assert.doesNotMatch(injectBlock, /stageView\(|plaModeStageClaimed\(|composerStack\(|buildStage\(/);
assert.match(css, /\[data-clf-stage\]\s*\{\s*display:\s*none\s*!important;/);

let staleRemoved = 0;
const stale = [{ remove() { staleRemoved++; } }, { remove() { staleRemoved++; } }];
const sandbox = {
  document: {
    querySelectorAll(selector) {
      assert.equal(selector, '[data-clf-stage]');
      return stale;
    },
  },
  rootRemoved: 0,
};
const seededCleanup = cleanupBlock.replace(
  'let stagePanel = null;',
  'let stagePanel = { root: { remove() { globalThis.rootRemoved++; } } };'
);
vm.runInNewContext(seededCleanup + '\n' + injectBlock +
  '\ninjectStage(); globalThis.stagePanelAfter = stagePanel;', sandbox);
assert.equal(staleRemoved, 2);
assert.equal(sandbox.rootRemoved, 1);
assert.equal(sandbox.stagePanelAfter, null);

console.log('PASS empty-chat/temporary-chat mode suppression, real-chat restoration, monitor separation, CoS stage cleanup and no-flash CSS guard');
