// Synthetic Chromium geometry test of the actual presentation construction.
// No account, site, extension permissions, automation, or native host access.
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const { chromium } = require('../../.provider_envs/browser/node_modules/playwright');
const [candidate, parent] = process.argv.slice(2);
const read = (root, name) => fs.readFileSync(path.join(root, 'extension', name), 'utf8');
const widths = [1000, 760, 620, 520, 460, 420, 360, 320, 270, 240, 200];
const variants = [
  { name: 'chat', mode: 'chat' },
  { name: 'chat-hidden-status', mode: 'chat', hidden: true },
  { name: 'goal', mode: 'goal' },
  { name: 'goal-hidden-status', mode: 'goal', hidden: true },
  { name: 'goal-existing-objective', mode: 'goal', objective: 'fixture' },
  { name: 'loop-long-status-and-timer', mode: 'loop', text: '正在等待较长的任务状态说明，确认布局在换行后仍然靠右', timer: '计时 123:45:56' },
  { name: 'disconnected', mode: 'chat', available: false }
];

async function mount(page, root) {
  await page.goto('about:blank');
  await page.setContent('<!doctype html><meta charset=utf-8><style>body{margin:0}#fixture{width:1000px;margin:auto}</style><div id=fixture></div>');
  await page.addScriptTag({ content: read(root, 'mode_view.js') });
  const source = read(root, 'pla-view.js'), end = source.indexOf('  let modeMatched=false;');
  assert.ok(end > 0, 'presentation construction anchor');
  // Continue only the real construction prefix in the local fixture, with a
  // mock presentation snapshot. The actual mode view renders its own buttons.
  await page.addScriptTag({ content: source.slice(0, end) + `
    host.hidden=false;host.dataset.placement='integrated';modeRow.hidden=false;
    document.getElementById('fixture').append(host);
    let state={};globalThis.PLA_COS_MODE_PORT={snapshot:()=>state};
    globalThis.layoutSample=(width, variant, brief)=>{
      document.getElementById('fixture').style.width=width+'px';
      host.dataset.layout=brief?'brief':'full';
      state={available:variant.available!==false,connected:variant.available!==false,eligible:true,
        conversationId:'fixture',mode:variant.mode,objective:variant.objective||'',phase:'',reason:'',planAvailable:true};
      modeView.render();preview.hidden=!!variant.hidden;
      if(variant.text)preview.textContent=variant.text;
      taskTimer.textContent=variant.timer||'计时 00:03';
      const box=e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}};
      const visible=[taskTimer,modeAction,goalObjectiveButton].filter(e=>!e.hidden);
      const group=root.querySelector('.mode-controls');
      return {row:box(modeRow),group:group?box(group):null,items:visible.map(e=>({label:e.textContent,...box(e)})),
        buttons:[modeAction.hidden,goalObjectiveButton.hidden],statusHidden:preview.hidden};
    };
  })();` });
}

function verify(sample, label) {
  const { row, group, items } = sample, tolerance = 1.25;
  assert.ok(group, `${label}: independent control group`);
  assert.ok(Math.abs(group.right - row.right) <= tolerance, `${label}: right edge ${group.right} != ${row.right}`);
  assert.ok(group.left >= row.left - tolerance, `${label}: group overflow`);
  for (const item of items) {
    assert.ok(item.left >= row.left - tolerance && item.right <= row.right + tolerance, `${label}: item outside row: ${item.label}`);
  }
  // Every line is flush right, including when controls wrap vertically. Items
  // of different heights on one flex line share their middle rather than top.
  const lines = [];
  for (const item of items) {
    const mid = (item.top + item.bottom) / 2;
    let line = lines.find(l => Math.abs(l.mid - mid) <= tolerance);
    if (!line) lines.push(line = { mid, items: [] });
    line.items.push(item);
  }
  for (const line of lines) {
    const right = Math.max(...line.items.map(i => i.right));
    assert.ok(Math.abs(row.right - right) <= tolerance, `${label}: wrapped line not right aligned`);
    for (let i = 1; i < line.items.length; i++) assert.ok(line.items[i-1].right <= line.items[i].left + tolerance, `${label}: overlapping controls`);
  }
}

async function main() {
  const browser = await chromium.launch({executablePath: process.env.PLA_E2E_CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', headless:true,
    args:['--host-resolver-rules=MAP * ~NOTFOUND', '--disable-background-networking', '--no-first-run']});
  try {
    const page = await browser.newPage({viewport:{width:1200,height:900}});
    await mount(page, parent);
    const before = await page.evaluate(() => layoutSample(1000, {mode:'chat',hidden:true}, false));
    assert.ok(before.row.right - before.items[0].right > 40, 'reproduce original misalignment when status is hidden');
    console.log('PASS original source reproduces timer displacement');
    await mount(page, candidate);
    let cases = 0;
    for (const width of widths) for (const brief of [false,true]) for (const variant of variants) {
      const sample = await page.evaluate(({width,variant,brief}) => layoutSample(width,variant,brief), {width,variant,brief});
      const running = variant.available!==false && ['goal','loop'].includes(variant.mode);
      assert.equal(sample.items.length, running ? 3 : 1);
      assert.deepEqual(sample.buttons,[!running,!running]);
      if (running) {
        assert.equal(sample.items[1].label,'停止续发');
        assert.equal(sample.items[2].label,variant.objective?'修改目标并启动':'设置目标并启动');
      }
      verify(sample, `${width}px ${brief?'brief':'full'} ${variant.name}`);
      cases++;
    }
    console.log(`PASS ${cases} actual Chromium layout/state combinations, all visible controls flush right`);
  } finally { await browser.close(); }
}
main().catch(e=>{console.error(e); process.exitCode=1});
