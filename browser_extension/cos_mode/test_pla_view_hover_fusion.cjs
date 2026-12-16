// Real Chromium geometry regression for the PLA composer-fusion placement adapter.
// No account, production extension, native host, or network access is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../../.provider_envs/browser/node_modules/playwright');

const [candidateRoot, parentRoot] = process.argv.slice(2);
assert.ok(candidateRoot && parentRoot,
  'usage: node test_pla_view_hover_fusion.cjs <candidate-root> <parent-root>');
const view = root => fs.readFileSync(path.join(root, 'extension', 'pla-view.js'), 'utf8');
const candidate = view(candidateRoot), parent = view(parentRoot);
const chromePath = process.env.PLA_E2E_CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const html = `<!doctype html><html><head><meta charset="utf-8"><style>
  *{box-sizing:border-box}html,body{margin:0;width:100%;height:100%;font:14px system-ui,sans-serif}
  .dock{position:fixed;left:18%;right:18%;bottom:28px}
  form{display:flex;flex-direction:column;flex-wrap:nowrap;gap:8px;width:100%;padding:12px;
    border:1px solid #d0d0d0;border-radius:24px;background:#fff;color:#222;box-shadow:0 2px 8px #0001}
  textarea{display:block;width:100%;height:48px;resize:none;border:1px solid #ddd;border-radius:8px;padding:8px}
  #send{align-self:flex-end;padding:7px 16px}
</style></head><body><main class="dock"><form id="composer"><textarea id="prompt-textarea">Preserve this native draft</textarea><button id="send" type="submit">Send</button></form></main></body></html>`;
const init = `
  globalThis.chrome={
    runtime:{id:'pla-hover-fixture',getURL:p=>'chrome-extension://pla-hover-fixture/'+p,
      getManifest:()=>({version:'2.1.56'}),
      sendMessage:async m=>m?.op==='status'?{state:'connected',scope:'conversation',running:0,queued:0,pending_tools:false}:{ok:true},
      onMessage:{addListener(){}}},
    storage:{local:{get:async defaults=>({...defaults,showEntry:true,theme:'system'})},onChanged:{addListener(){}}}
  };
  globalThis.PlaSessionIdentity={mainId:url=>new URL(url).pathname==='/c/fixture'?'fixture-chat':null,
    digest:async id=>id?'digest:'+id:null};
  globalThis.PlaDom={
    resolve:()=>document.querySelector('#prompt-textarea'),
    viewportRect:node=>{if(!node?.isConnected)return null;const r=node.getBoundingClientRect(),s=getComputedStyle(node);
      return r.width>0&&r.height>0&&s.display!=='none'&&s.visibility!=='hidden'?r:null;},
    stopControls:()=>[],writable:()=>true
  };
  globalThis.createPlaCosModeView=()=>({cancelDialogs(){},render(){},dialogOpen(){return false;},
    snapshot:()=>({eligible:true,connected:true,available:true,mode:'chat',planAvailable:true}),activitySnapshot:()=>null});
  globalThis.PLA_COS_TOOL_STATUS={read:()=>null,render:()=>true,onClockChange(){}};
  globalThis.PLA_COS_STAGE_STATUS={read:()=>null,claim(){}};
  globalThis.__plaTurnToolEvidence=()=>0;
`;

async function mount(browser, source) {
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 } });
  await page.addInitScript({ content: init });
  await page.route('https://chatgpt.com/**', route => route.fulfill({
    status: 200, contentType: 'text/html; charset=utf-8', body: html
  }));
  await page.goto('https://chatgpt.com/c/fixture');
  await page.addScriptTag({ content: source });
  await page.locator('#pla-companion-entry').waitFor({ state: 'visible', timeout: 10000 });
  await page.waitForFunction(() => document.querySelector('#pla-companion-entry')?.dataset.placement === 'integrated',
    null, { timeout: 10000 });
  return page;
}

async function addOverlay(page, kind, size = 'large') {
  await page.evaluate(({ kind, size }) => {
    document.getElementById('pla-hover-fixture-overlay')?.remove();
    const host = document.getElementById('pla-companion-entry');
    const r = host.getBoundingClientRect();
    const overlay = document.createElement('div');
    overlay.id = 'pla-hover-fixture-overlay';
    if (kind === 'tooltip') overlay.setAttribute('role', 'tooltip');
    if (kind === 'hover-card') overlay.dataset.testid = 'hover-card';
    if (kind === 'floating-menu') overlay.setAttribute('data-radix-popper-content-wrapper', '');
    if (kind === 'semantic-menu') overlay.setAttribute('role', 'menu');
    if (kind === 'native-control') overlay.dataset.fixture = 'ordinary-floating-control';
    const width = size === 'large' ? Math.min(220, r.width * 0.55) : 12;
    const height = size === 'large' ? 42 : 12;
    const left = size === 'large' ? r.left + (r.width - width) / 2 : r.left + 5;
    const top = size === 'large' ? r.top + (r.height - height) / 2 : r.top + 5;
    Object.assign(overlay.style, { position: 'fixed', zIndex: '2147483647', left: `${left}px`,
      top: `${top}px`, width: `${width}px`, height: `${height}px`, background: '#20242b',
      color: 'white', borderRadius: '6px', pointerEvents: 'auto', padding: '2px' });
    const control = document.createElement('button');
    control.type = 'button'; control.textContent = '悬浮标签';
    Object.assign(control.style, { width: '100%', height: '100%', fontSize: '10px', padding: '0' });
    overlay.append(control);
    document.body.append(overlay);
  }, { kind, size });
  await page.waitForTimeout(180);
  return page.locator('#pla-companion-entry').evaluate(host => ({
    placement: host.dataset.placement || null,
    visible: !host.hidden && host.getBoundingClientRect().width > 0,
    stillInsideNativeComposer: host.parentElement === document.querySelector('#composer'),
    parent: host.parentElement?.tagName || null
  }));
}

async function modalPreservation(page) {
  await page.evaluate(() => {
    const modal = document.createElement('div');
    modal.id = 'pla-hover-fixture-modal';
    modal.setAttribute('aria-modal', 'true');
    Object.assign(modal.style, { position: 'fixed', zIndex: '2147483647', inset: '0',
      background: 'rgba(0,0,0,.12)' });
    document.body.append(modal);
  });
  await page.waitForTimeout(180);
  const during = await page.locator('#pla-companion-entry').evaluate(host => ({
    placement: host.dataset.placement || null,
    visible: !host.hidden && host.getBoundingClientRect().width > 0,
    stillInsideNativeComposer: host.parentElement === document.querySelector('#composer')
  }));
  await page.evaluate(() => document.getElementById('pla-hover-fixture-modal')?.remove());
  await page.waitForTimeout(180);
  const after = await page.locator('#pla-companion-entry').evaluate(host => ({
    placement: host.dataset.placement || null,
    visible: !host.hidden && host.getBoundingClientRect().width > 0,
    stillInsideNativeComposer: host.parentElement === document.querySelector('#composer')
  }));
  return { during, after };
}

async function main() {
  const browser = await chromium.launch({ executablePath: chromePath, headless: true,
    args: ['--host-resolver-rules=MAP * ~NOTFOUND', '--disable-background-networking', '--no-first-run'] });
  const pages = [];
  try {
    const old = await mount(browser, parent); pages.push(old);
    const oldTooltip = await addOverlay(old, 'tooltip', 'large');
    assert.notEqual(oldTooltip.placement, 'integrated',
      'parent baseline should reproduce the hover-overlay false collision');
    console.log('PASS parent baseline reproduces detachment under a floating tooltip');

    const next = await mount(browser, candidate); pages.push(next);
    const tooltip = await addOverlay(next, 'tooltip', 'large');
    assert.equal(tooltip.placement, 'integrated');
    assert.equal(tooltip.visible, true);
    assert.equal(tooltip.stillInsideNativeComposer, true);
    console.log('PASS role=tooltip over the integrated UI no longer detaches the PLA surface');

    const hoverCard = await addOverlay(next, 'hover-card', 'small');
    assert.equal(hoverCard.placement, 'integrated');
    assert.equal(hoverCard.visible, true);
    assert.equal(hoverCard.stillInsideNativeComposer, true);
    console.log('PASS small hover-card control is ignored by both sampled hit testing and external occlusion');

    const floatingMenu = await addOverlay(next, 'floating-menu', 'large');
    assert.equal(floatingMenu.placement, 'integrated');
    assert.equal(floatingMenu.visible, true);
    assert.equal(floatingMenu.stillInsideNativeComposer, true);
    console.log('PASS interactive portal menu stays above the composer without detaching PLA');

    const semanticMenu = await addOverlay(next, 'semantic-menu', 'small');
    assert.equal(semanticMenu.placement, 'integrated');
    assert.equal(semanticMenu.visible, true);
    assert.equal(semanticMenu.stillInsideNativeComposer, true);
    console.log('PASS positioned role=menu overlay is treated as transient presentation');

    const modal = await modalPreservation(next);
    assert.equal(modal.during.placement, 'integrated');
    assert.equal(modal.during.visible, true);
    assert.equal(modal.during.stillInsideNativeComposer, true);
    assert.equal(modal.after.placement, 'integrated');
    assert.equal(modal.after.visible, true);
    assert.equal(modal.after.stillInsideNativeComposer, true);
    console.log('PASS an open native modal no longer ejects an already integrated PLA surface');

    const realControl = await addOverlay(next, 'native-control', 'small');
    assert.notEqual(realControl.placement, 'integrated',
      'an ordinary floating native control must remain a real obstruction');
    console.log('PASS ordinary non-tooltip native control remains protected by the original collision guard');

    const draft = await next.locator('#prompt-textarea').inputValue();
    assert.equal(draft, 'Preserve this native draft');
    console.log('PASS native composer draft is unchanged');
    console.log('PASS 8 hover-fusion regression groups');
  } finally {
    for (const page of pages) await page.close().catch(() => {});
    await browser.close();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
