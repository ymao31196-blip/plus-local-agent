// Source regression against a synthetic localhost fixture, never a signed-in site.
// Cases follow upstream shell-compat tests (MIT, CoS contributors 2026).
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const [candidate, parent] = process.argv.slice(2);
const { chromium } = require(path.resolve(parent, '../../../.provider_envs/browser/node_modules/playwright'));
const read = (root, file) => fs.readFileSync(path.join(root, 'extension', file), 'utf8');
const id = n => String(n).padStart(8, '0') + '-1111-4111-8111-111111111111';
const U = id(1), T = id(2), F = id(3), A = id(4), C = id(5), R = id(6), THREAD = id(7), POSITION = 'fallback-turn-0';
const url = 'http://127.0.0.1:8766/c/' + THREAD;
let passed = 0;
const pass = name => { passed++; console.log('PASS ' + name); };

function fixture({ search = T, native = U, focus = false, tool = true, finished = true,
                   wrongReceipt = false, foreign = false, contradict = false, twice = false } = {}) {
  const turns = [{ user: U, exchange: T, answer: A, native, search, call: C, result: R }];
  if (twice) turns.push({ user: id(11), exchange: id(12), answer: id(14), native: id(11), search, call: id(15), result: id(16) });
  const rows = turns.map(t => {
    const slot = t.search ?? t.exchange;
    return `<div data-turn-key="${t.native}"><div ${t.search == null ? '' : `data-content-search-turn-key="${t.search}"`}>
       <div data-content-search-unit-key="${slot}:0:user"><div data-user-message-bubble><div class="whitespace-pre-wrap">hello ${t.user}</div></div></div>
       <div><span hidden data-chatgpt-agent-turn-start></span><button aria-expanded="true">Worked for 1s</button><div data-markdown-text-style="assistant-message">Commentary fixture</div></div>
       <div data-content-search-unit-key="${slot}:2:assistant"><div data-markdown-text-style="assistant-message">Answer ${t.answer}</div></div>
    </div></div>`;
  }).join('');
  return { html: `<div id="root"><aside id="app-shell-sidebar"></aside><main ${focus ? 'data-app-shell-focus-area="main"' : 'data-app-shell-main-surface'}><div data-thread-find-target="conversation">${rows}</div></main></div>`,
    turns, tool, finished, wrongReceipt, foreign, contradict };
}

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.PLA_E2E_CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless: true,
    args: ['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1', '--disable-background-networking', '--no-first-run'] });
  try {
    const ctx = await browser.newContext({ serviceWorkers: 'block' });
    let body = '';
    await ctx.route('**/*', r => r.request().url() === url ? r.fulfill({ contentType: 'text/html', body }) : r.abort());
    const page = await ctx.newPage();
    async function scan(root, options = {}) {
      const f = fixture(options); body = f.html; await page.goto(url);
      await page.evaluate(({ THREAD, F, f }) => {
        Object.defineProperty(HTMLElement.prototype, 'getClientRects', { value() { return this.hidden ? [] : [{}]; }, configurable: true });
        window.postMessage = data => queueMicrotask(() => window.dispatchEvent(new MessageEvent('message', { data, source: window, origin: location.origin })));
        const chain = (props, parent = null) => ({ memoizedProps: props, return: parent });
        const mapping = {};
        const server = 'PLA-TEST', tool = 'capability_invoke', resource = '/asdk_app_6ac9118036f4819196b7908f6809c9fc/link_fixture/capability_invoke';
        for (const t of f.turns) {
          if (!f.tool) continue;
          mapping[t.call] = { id: t.call, message: { id: t.call, author: { role: 'assistant' }, recipient: 'api_tool.call_tool', metadata: { request_id: `fixture-${t.call}` }, create_time: 1700000000, content: { content_type: 'code', text: JSON.stringify({ path: resource, args: {} }) } } };
          if (f.finished) mapping[t.result] = { id: t.result, message: { id: t.result, author: { role: 'tool', name: 'api_tool.call_tool' }, recipient: 'all', status: 'finished_successfully', metadata: { request_id: f.wrongReceipt ? 'wrong' : `fixture-${t.call}`, parent_id: t.call, invoked_resource: { app_name: server, resource_uri: resource } }, create_time: 1700000001, content: { content_type: 'text', parts: ['synthetic result'] } } };
        }
        const top = chain({ client: { getQueryCache: () => ({ getAll: () => [{ queryKey: ['chatgpt-conversation', THREAD], state: { data: { conversation_id: THREAD, mapping } } }] }) } });
        [...document.querySelectorAll('[data-turn-key]')].forEach((section, i) => {
          const t = f.turns[i], items = [{ type: 'reasoning', presentation: 'preamble', content: 'Commentary fixture' }];
          if (f.tool) items.push({ type: 'mcp-tool-call', callId: t.call, completed: f.finished, invocation: { server, tool }, result: null });
          const entry = { id: t.exchange, conversationId: f.foreign ? F : THREAD, turn: { status: f.finished ? 'complete' : 'in_progress', messageIds: [t.user, ...(f.tool ? [t.call, ...(f.finished ? [t.result] : [])] : []), t.answer], items: [
            { type: 'user-message', messageId: t.user, serverMessageId: f.contradict ? F : t.user, message: `hello ${t.user}` },
            { type: 'chatgpt-reasoning-group', items },
            { type: 'assistant-message', messageId: t.answer, content: `Answer ${t.answer}`, phase: 'final_answer', completed: f.finished }
          ] } };
          const row = chain({ entry }, top); section.__reactFiber$fixture = row;
          section.querySelector('[data-content-search-unit-key$=":assistant"] [data-markdown-text-style]').__reactFiber$fixture = chain({ item: entry.turn.items[2], conversationId: entry.conversationId }, row);
        });
      }, { THREAD, F, f });
      const source = read(root, 'fiber.js'), ask = source.match(/const ASK = '([^']+)'/)[1];
      await page.evaluate(source);
      const data = await page.evaluate(ask => new Promise((resolve, reject) => {
        const nonce = 'synthetic-shell-2158', timer = setTimeout(() => reject(Error('No scan reply')), 3000);
        window.addEventListener('message', function listener(e) { if (e.data?.source !== ask.replace('-ask', '-reply') || e.data.nonce !== nonce) return; clearTimeout(timer); window.removeEventListener('message', listener); resolve(e.data); });
        window.postMessage({ source: ask, nonce }, location.origin);
      }), ask);
      assert.equal(data.scanOk, true);
      await page.evaluate(read(root, 'chatgpt-dom.js'));
      const dom = await page.evaluate(() => CLF_DOM.turns().map(t => ({ id: t.id, role: t.role, stamp: t.node.getAttribute('data-pla-clf-fiber-turn') })));
      const stamps = await page.locator('[data-turn-key]').evaluateAll(nodes => nodes.map(n => n.getAttribute('data-pla-clf-fiber-turn')));
      return { data, dom, stamps };
    }
    const legacy = await scan(parent), same = await scan(candidate);
    assert.equal(legacy.data.turns.length, 1); assert.deepEqual(same.data.turns, legacy.data.turns); pass('legacy exact evidence is unchanged');
    for (const [label, options] of [['opening-id layout', { search: U }], ['positional search', { search: POSITION }], ['missing search', { search: null }], ['focus-only main', { focus: true }], ['combined opening-id and focus-only', { search: U, focus: true }]]) {
      const old = await scan(parent, options), next = await scan(candidate, options);
      assert.equal(old.data.turns.length, 0, `old ${label}`); assert.equal(next.data.turns.length, 1, label);
      const turn = next.data.turns[0]; assert.equal(turn.turnId, T); assert.equal(turn.endMessageId, A); assert.equal(turn.conversationId, THREAD);
      assert.deepEqual(turn.calls, legacy.data.turns[0].calls); assert.deepEqual(turn.displayCalls, legacy.data.turns[0].displayCalls);
      assert.equal(turn.displayCalls[0].answered, true); assert.ok(next.stamps[0]); assert.ok(next.dom.some(t => t.role === 'assistant' && t.stamp));
      pass(label + ': exact final, ownership, PLA receipt and DOM join');
    }
    for (const options of [{ search: F }, { search: U, native: F }, { search: POSITION, native: POSITION }, { search: U, contradict: true }]) {
      const out = await scan(candidate, options); assert.equal(out.data.turns.length, 0); assert.equal(out.stamps[0], null); pass('conflicting identity rejected ' + JSON.stringify(options));
    }
    const pending = await scan(candidate, { search: U, finished: false });
    assert.equal(pending.data.turns[0].endMessageId, null); assert.equal(pending.data.turns[0].displayCalls[0].answered, false); pass('unfinished final and receipt remain pending');
    const wrong = await scan(candidate, { search: U, wrongReceipt: true });
    assert.equal(wrong.data.turns[0].displayCalls[0].answered, false); pass('wrong request id still cannot confirm PLA receipt');
    const plain = await scan(candidate, { search: U, tool: false }); assert.equal(plain.data.turns[0].endMessageId, A); pass('tool-free completed Goal turn');
    const foreign = await scan(candidate, { search: U, foreign: true }); assert.notEqual(foreign.data.turns[0].conversationId, THREAD); pass('foreign conversation never relabelled');
    const repeated = await scan(candidate, { search: POSITION, twice: true });
    assert.deepEqual(repeated.data.turns.map(t => t.turnId), [T, id(12)]); assert.deepEqual(repeated.data.turns.map(t => t.endMessageId), [A, id(14)]); assert.notEqual(repeated.stamps[0], repeated.stamps[1]); pass('adjacent reused positional keys stay separate');
    await ctx.close();
  } finally { await browser.close(); }
  console.log(`PASS ${passed} upstream shell-layout source regression groups`);
}
main().catch(e => { console.error(e); process.exitCode = 1; });
