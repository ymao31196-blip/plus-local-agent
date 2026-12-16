// Regression coverage for the active 2.1.58-lineage extension's display-only call feed.
// Exercises the real Fiber extraction and isolated-world history projection offline.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const [candidate, parent] = process.argv.slice(2);
assert.ok(candidate && parent, 'usage: node test_tool_call_order_2158.cjs <candidate-root> <parent-root>');
const read = (root, name) => fs.readFileSync(path.join(root, 'extension', name), 'utf8');
const between = (source, start, end) => {
  const a = source.indexOf(start), b = source.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a, `source block: ${start}`);
  return source.slice(a, b);
};
const plain = value => JSON.parse(JSON.stringify(value));
let passed = 0;
const pass = label => { passed++; console.log('PASS ' + label); };

const fiberSource = read(candidate, 'fiber.js');
const parentFiber = read(parent, 'fiber.js');
const contentSource = read(candidate, 'content.js');
const parentContent = read(parent, 'content.js');

function fiberWorld() {
  const context = vm.createContext({
    window: { addEventListener() {}, removeEventListener() {}, postMessage() {} },
    console
  });
  assert.ok(fiberSource.trimEnd().endsWith('})();'), 'Fiber helper closure');
  const instrumented = fiberSource.trimEnd().slice(0, -5) +
    '\n  globalThis.__fiberTest = { callsOf, viewCallsOf, displayCallChronology };\n})();';
  vm.runInContext(instrumented, context, { timeout: 5000 });
  return context.__fiberTest;
}

const fiber = fiberWorld();
const displayRequest = (id, seconds, pathName = '/PLA-TEST/link_fixture/read_text') => ({
  id: `display-${id}`,
  author: { role: 'assistant' },
  recipient: 'api_tool.call_tool',
  create_time: seconds,
  metadata: { request_id: `request-${id}` },
  content: { text: JSON.stringify({ path: pathName, args: {} }) }
});
const ownRequest = (id, seconds) => displayRequest(id, seconds, '/Chat On Steroids Core/link_fixture/read');

async function main() {
{
  const messages = Array.from({ length: 297 }, (_, i) => displayRequest(i, 1_700_000_000 + ((i * 71) % 297)));
  const calls = fiber.callsOf(messages, new Map(), true);
  assert.equal(calls.length, 297, 'display extraction must pass the historical 200-call boundary');
  const times = Array.from(calls, call => call.createTime);
  assert.deepEqual(times, [...times].sort((a, b) => a - b));
  assert.equal(calls[0].createTime, 1_700_000_000);
  assert.equal(calls.at(-1).createTime, 1_700_000_296);
  pass('297 display calls survive extraction and are ordered by invocation time');
}

{
  const resultOnly = {
    id: 'result-only-call', author: { role: 'tool', name: 'api_tool.call_tool' }, recipient: 'all',
    status: 'finished_successfully', create_time: 1_700_000_500,
    metadata: { request_id: 'result-only-request', invoked_resource: {
      app_name: 'PLA-TEST', resource_uri: '/PLA-TEST/link_fixture/read_text'
    } }
  };
  const [call] = fiber.callsOf([resultOnly], new Map(), true);
  assert.ok(call);
  assert.equal(call.createTime, null, 'result timestamp is not an invocation timestamp');
  assert.equal(call.returnedTime, 1_700_000_500, 'result time remains available as return evidence');
  assert.equal(call.answered, true);
  pass('result-only rehydrated call is labelled by observation time, never by result time');
}

{
  const count = 1250, base = 1_700_001_000;
  const messages = Array.from({ length: count }, (_, i) => {
    const rank = (i * 719) % count;
    return displayRequest(rank, base + rank);
  });
  const calls = fiber.callsOf(messages, new Map(), true);
  assert.equal(calls.length, 1000, 'display projection has its own 1000-call bound');
  assert.equal(calls[0].createTime, base + 250, 'oldest retained call is the 251st chronological call');
  assert.equal(calls.at(-1).createTime, base + 1249, 'newest invocation must not be truncated by provider array order');
  assert.ok(calls.every((call, i) => i === 0 || calls[i - 1].createTime <= call.createTime));
  assert.deepEqual(Array.from(calls, call => call.order), Array.from({ length: 1000 }, (_, i) => i));
  pass('1250 calls are sorted before the 1000-entry display cap; newest 1000 are retained');
}

{
  const turn = { items: Array.from({ length: 297 }, (_, i) => ({
    type: 'mcp-tool-call', callId: `typed-${i}`,
    invocation: { server: 'plus-local-agent', tool: 'read_text' }
  })) };
  const display = fiber.viewCallsOf(null, true, turn, new Map());
  assert.equal(display.length, 297);
  assert.equal(display[0].order, 0);
  assert.equal(display.at(-1).order, 296);
  const ownTurn = { items: Array.from({ length: 297 }, (_, i) => ({
    type: 'mcp-tool-call', callId: `own-${i}`,
    invocation: { server: 'Chat On Steroids Core', tool: 'read' }
  })) };
  assert.equal(fiber.viewCallsOf(null, false, ownTurn).length, 200,
    'trusted own-call evidence must retain its original 200-call boundary');
  assert.equal(fiber.callsOf(Array.from({ length: 297 }, (_, i) => ownRequest(i, 1_700_000_000 + i)), new Map(), false).length, 200,
    'legacy own-request attribution must retain its original 200-call boundary');
  pass('typed display reader exceeds 200 while both trusted attribution paths remain capped at 200');
}

function contentWorld({ realClockRestore = false } = {}) {
  let now = Date.now() - 10 * 60_000;
  let route = 'fixture-thread';
  let turns = [];
  class FixedDate extends Date { static now() { return now; } }
  const batches = [];
  const context = vm.createContext({
    Date: FixedDate,
    Promise,
    setTimeout,
    clearTimeout,
    alive: true,
    conversationId: route,
    location: { origin: 'https://chatgpt.com', search: '', hash: '' },
    document: { hidden: false },
    generating: false,
    fiberPresent: true,
    fiberAsking: null,
    FIBER_MAX_CALLS: 200,
    FIBER_MAX_DISPLAY_CALLS: 1000,
    FIBER_MAX_DISPLAY_SCAN_CALLS: 5000,
    TOOL_NAME: /^[a-z0-9_.-]{1,64}$/i,
    CLF_DOM: { conversationId: () => route, presentationTurns: () => turns },
    desktopDecisionChat: () => false,
    presentationScrollActive: () => false,
    fiberTurnFor: turn => turn.evidence,
    refreshFiber: async () => {},
    chrome: { runtime: { sendMessage: async message => {
      batches.push(message.calls.length);
      return { ok: true, conversationId: route, anchors: message.calls.map(call => ({
        ...call, firstSeenAt: call.firstSeenAt - 1000
      })) };
    } } }
  });
  const block = between(contentSource, '  let plaToolSnapshot =', '  // Both scripts run');
  vm.runInContext(block, context, { timeout: 5000 });
  if (!realClockRestore) vm.runInContext('restorePlaReceiptClocks=()=>{};', context);
  vm.runInContext('refreshPlaToolStatus=()=>{};', context);
  return {
    context,
    batches,
    now: () => now,
    setNow: value => { now = value; },
    setTurns: groups => {
      turns = groups.map(({ id, calls, thread = route }) => ({
        id, role: 'assistant', node: { isConnected: true, parentElement: {} },
        evidence: { conversationId: thread, conversationConflict: false,
          displayCalls: context.readPlaDisplayCalls(calls) }
      }));
    },
    snapshot: () => plain(vm.runInContext('plaToolSnapshot', context)),
    status: () => plain(context.readPlaToolStatus(route)),
    paint: () => context.paintPlaToolActivity(),
    setSnapshot: calls => vm.runInContext('plaToolSnapshot={here:conversationId,calls:__batchCalls};',
      Object.assign(context, { __batchCalls: calls }))
  };
}

const makeCall = (id, seconds, order = 0) => ({
  messageId: `tool-${id}`, source: id % 2 ? 'pla' : 'cos', tool: 'read_text',
  order, answered: false, createTime: seconds, returnedTime: null
});

{
  const world = contentWorld();
  const base = 1_700_010_000;
  const raw = Array.from({ length: 1250 }, (_, i) => {
    const rank = (i * 719) % 1250;
    return makeCall(rank, base + rank, rank);
  });
  const parsed = world.context.readPlaDisplayCalls(raw);
  assert.equal(parsed.length, 1000);
  assert.equal(parsed[0].createTime, base + 250);
  assert.equal(parsed.at(-1).createTime, base + 1249);
  assert.ok(parsed.every((call, i) => i === 0 || parsed[i - 1].createTime <= call.createTime));
  pass('isolated-world validator sorts before truncation and accepts up to 1000 display calls');
}

{
  const world = contentWorld();
  const base = 1_700_020_000;
  const older = Array.from({ length: 750 }, (_, i) => makeCall(i, base + i, i)).reverse();
  const newer = Array.from({ length: 750 }, (_, i) => makeCall(i + 750, base + i + 750, i)).reverse();
  world.setTurns([{ id: 'older-turn', calls: older }, { id: 'newer-turn', calls: newer }]);
  world.paint();
  const snapshot = world.snapshot();
  assert.equal(snapshot.calls.length, 1000);
  assert.equal(snapshot.calls[0].createTime, (base + 500) * 1000);
  assert.equal(snapshot.calls.at(-1).createTime, (base + 1499) * 1000);
  assert.ok(snapshot.calls.every((call, i) => i === 0 || snapshot.calls[i - 1].createTime <= call.createTime));
  assert.equal(world.status().latest.tool, 'read_text');
  pass('1500 calls across turns render as the newest 1000 in chronological order');
}

{
  const world = contentWorld({ realClockRestore: true });
  const firstSeenAt = world.now() - 5000;
  const calls = Array.from({ length: 1000 }, (_, i) => ({
    messageId: `clock-${i}`, source: 'pla', tool: 'read_text', createTime: null,
    firstSeenAt: firstSeenAt + i, deadline: firstSeenAt + i + 60_000, clockResolved: false
  }));
  world.setSnapshot(calls);
  vm.runInContext('restorePlaReceiptClocks(conversationId);', world.context);
  for (let i = 0; i < 50 && world.batches.length < 5; i++) await new Promise(resolve => setTimeout(resolve, 10));
  assert.deepEqual(world.batches, [200, 200, 200, 200, 200]);
  assert.ok(world.snapshot().calls.every(call => call.clockResolved === true));
  pass('1000 missing clocks are restored in five batches, preserving the background 200-call contract');
}

{
  const view = read(candidate, 'pla-view.js');
  assert.equal(read(candidate, 'background.js'), read(parent, 'background.js'));
  assert.equal(read(candidate, 'manifest.json'), read(parent, 'manifest.json'));
  assert.notEqual(view, read(parent, 'pla-view.js'));
  assert.match(view, /const HOVER_OVERLAY_SELECTOR=/);
  assert.match(view, /const hitStackAt=/);
  assert.equal(fiberSource, parentFiber);
  assert.equal(contentSource, parentContent);
  assert.match(fiberSource, /const MAX_CALLS = 200;/);
  assert.match(fiberSource, /const MAX_DISPLAY_CALLS = 1000;/);
  assert.match(contentSource, /const FIBER_MAX_CALLS = 200;/);
  assert.match(contentSource, /const FIBER_MAX_DISPLAY_CALLS = 1000;/);
  pass('prior Fiber/content chronology fix is preserved unchanged; manifest/background contract is unchanged; composer hover guard is separately scoped');
}

  console.log(`PASS ${passed} tool-call chronology regression groups`);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
