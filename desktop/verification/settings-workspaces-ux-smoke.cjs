// Real Desktop HTML, local WebView-style Edge DOM, fake management bridge only.
// No installed Runtime, real workspace grants, host shell or provider calls.
'use strict';
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLA_DESKTOP_PLAYWRIGHT_DIR || '../browser-component/node_modules/playwright');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1024, height: 768 } });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      const realNow = Date.now.bind(Date);
      const created = realNow() / 1000;
      const exact = (request_id, created_at) => ({
        request_id, created_at, proposal_sha256: 'sha-' + request_id,
        proposal: { shell: 'powershell', resolved_cwd: 'D:\\Fixture\\Course',
          timeout: 5, cmd: 'display only; nothing executes', max_lifetime_seconds: 900 }
      });
      const f = window.fixture = {
        nowOffset: 0, calls: [], confirms: [], answer: true, unavailable: false,
        runtime: 'stopped', apiActive: false, sandbox: false, rev: 'fixture-1',
        roots: { fixture_drive: { path: 'D:\\', read: true, write: false, execute: false } },
        programs: [{ path: 'D:\\Fixture\\reader.exe', enabled: true }],
        commands: [exact('ok', created), exact('old', created - 1200)],
        sessions: [],
        mode: 'trusted', modeDeadline: created + 250, revoked: false
      };
      Date.now = () => realNow() + f.nowOffset;
      window.confirm = message => { f.confirms.push(message); return f.answer; };
      window.__TAURI__ = { core: { invoke: async (method, request) => {
        if (method === 'autostart_status') return false;
        if (method === 'signed_update_check') return { status: 'latest' };
        if (method !== 'manage') throw Error('unexpected native RPC ' + method);
        const { command, args = {} } = request;
        f.calls.push([command, { ...args }]);
        if (command === 'status') return {
          config: { version: 'fixture', data_directory: 'fake', onboarding_complete: true,
            runtime_port: 18081, health_port: 18082, tunnel_id: '', browser_port: 8931,
            browser_enabled: false, autostart: false, web_api_enabled: f.apiActive },
          runtime: f.runtime, tunnel: 'stopped', browser: 'disabled',
          web_api: { enabled: f.apiActive, active: f.apiActive, endpoint: 'http://127.0.0.1:1/fake' },
          owned_processes: f.runtime === 'ready' ? { runtime: { pid: 101 } } : {},
          workspaces: { roots: f.roots, config_sha256: f.rev }
        };
        if (command === 'activity_recent') return { available: true, activities: [] };
        if (command === 'repository_list') return { repositories: [] };
        if (command === 'provider_list') return { providers: [] };
        if (command === 'workspace_save') {
          if (args.expected_sha256 !== f.rev) throw Error('configuration changed');
          f.roots[args.name] = { path: args.path, read: args.read, write: args.write, execute: args.execute };
          f.rev = 'fixture-2';
          return {};
        }
        if (command === 'workspace_remove') {
          if (args.expected_sha256 !== f.rev) throw Error('configuration changed');
          delete f.roots[args.name];
          f.rev = 'fixture-3';
          return {};
        }
        if (command === 'program_permissions') {
          if (args.operation === 'list') return { programs: f.programs, config_sha256: 'programs-1' };
          if (args.operation === 'revoke') { f.programs = []; return {}; }
        }
        if (command === 'reviewed_shell') {
          if (args.operation === 'list') {
            if (f.unavailable) throw Error('fixture unavailable');
            return { pending: f.commands, errors: [], review_ttl_seconds: 900 };
          }
          if (args.operation === 'rules') return { rules: [], config_sha256: 'rules-1' };
          if (args.operation === 'sandbox_policy') return { enabled: f.sandbox };
          if (args.operation === 'decide' && !args.approve) {
            f.commands = f.commands.filter(x => x.request_id !== args.request_id);
            return { status: 'rejected' };
          }
        }
        if (command === 'host_shell_session' && args.operation === 'list') {
          return { pending: f.sessions, active: f.revoked ? [{ request_id: 'dummy-session',
            display_name: 'fixture', root: 'fixture', cwd: '.', status: 'termination_requested' }] : [],
            recent: [], review_ttl_seconds: 900 };
        }
        if (command === 'host_shell_authorization') {
          if (args.operation === 'get') return { mode: f.mode, effective_mode: f.mode,
            expires_at: f.modeDeadline, config_sha256: 'policy-1', allowed_roots: ['fixture'] };
          if (args.operation === 'set' && args.mode === 'reviewed') {
            f.mode = 'reviewed';
            f.revoked = true;
            return { revoked_active_work: { interactive_termination_requested: 1, one_shot_cancelled: 0, complete: true } };
          }
        }
        if (command === 'web_api_test') return { ok: false, status: 'configuration_mismatch' };
        throw Error('unexpected management RPC ' + command + ' / ' + args.operation);
      }}};
    });
    const nav = name => page.locator('aside nav [data-view="' + name + '"]').click();
    const expectText = async (selector, needle) => {
      await page.waitForFunction(({ selector, needle }) =>
        document.querySelector(selector)?.textContent.includes(needle), { selector, needle });
    };
    const writes = async command => page.evaluate(name =>
      window.fixture.calls.filter(([c]) => c === name), command);
    await page.goto(pathToFileURL(path.join(__dirname, '../ui/index.html')).href);
    await expectText('#workspace-list-heading', '（1）');

    await nav('workspaces');
    assert.match(await page.locator('#workspace-list').textContent(), /整个磁盘/);
    await page.locator('#workspace-add').focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#workspace-path').evaluate(el => document.activeElement === el), true);
    assert.equal(await page.locator('#allow-read').isChecked(), true);
    assert.equal(await page.locator('#allow-write').isChecked(), false);
    assert.equal(await page.locator('#allow-execute').isChecked(), false);
    await page.locator('#workspace-path').fill('d:/');
    await expectText('#workspace-scope', '范围较广');
    await page.locator('#workspace-name').fill('dup');
    await page.locator('#save-workspace').click();
    await expectText('#workspace-feedback', '已经有授权');
    assert.equal((await writes('workspace_save')).length, 0);
    await page.locator('#workspace-path').fill('D:\\Fixture\\Course');
    await page.locator('#workspace-name').fill('course');
    await page.locator('#save-workspace').click();
    await expectText('#workspace-feedback', '已允许 PLA');
    const grant = (await writes('workspace_save'))[0][1];
    assert.deepEqual([grant.read, grant.write, grant.execute], [true, false, false]);
    await page.getByRole('button', { name: '查看／编辑' }).last().click();
    assert.equal(await page.locator('#workspace-form-heading').evaluate(el => el === document.activeElement), true);
    await page.locator('#workspace-path').fill('D:\\Changed');
    await page.locator('#cancel-workspace-edit').click();
    assert.equal(await page.locator('#workspace-path').inputValue(), '');
    assert.equal(await page.locator('#workspace-list button[data-workspace-focus="edit:course"]').evaluate(el => el === document.activeElement), true);
    await page.locator('#workspace-list button[data-workspace-focus="edit:course"]').click();
    await page.evaluate(() => { fixture.rev = 'outside-change'; return refresh(); });
    await page.locator('#save-workspace').click();
    await expectText('#workspace-feedback', '授权已变化');
    assert.equal((await writes('workspace_save')).length, 1);
    await page.locator('#cancel-workspace-edit').click();
    await page.locator('#workspace-list button[data-workspace-focus="remove:course"]').click();
    await expectText('#workspace-feedback', '原文件保留');
    assert.equal((await writes('workspace_remove')).length, 1);

    await page.evaluate(() => { fixture.runtime = 'ready'; return refresh(); });
    await expectText('#workspace-availability', '不能更改授权');
    assert.equal(await page.locator('#save-workspace').getAttribute('data-domain-disabled'), 'true');
    await page.evaluate(() => { fixture.runtime = 'stopped'; return refresh(); });

    await nav('about');
    await expectText('#settings-approval-message', '有 1 个请求');
    await expectText('#host-shell-authorization-status', '到期：');
    assert.equal(await page.locator('#settings-approval-banner button').count(), 1);
    await page.locator('#settings-approval-link').focus();
    await page.keyboard.press('Enter');
    assert.equal(await page.locator('#settings-pending-heading').evaluate(el => el === document.activeElement), true);
    const expiredCard = page.locator('[data-review-card="command"]').nth(1);
    assert.equal(await expiredCard.getByRole('button', { name: '仅允许本次' }).isDisabled(), true);
    assert.match(await expiredCard.textContent(), /已过期/);
    const before = (await writes('reviewed_shell')).filter(([, a]) => a.operation === 'decide').length;
    const validCard = page.locator('[data-review-card="command"]').first();
    await validCard.getByRole('button', { name: '拒绝本次' }).click();
    await expectText('#reviewed-shell-feedback', '已拒绝');
    const refused = (await writes('reviewed_shell')).filter(([, a]) => a.operation === 'decide').slice(before);
    assert.equal(refused.length, 1);
    assert.equal(refused[0][1].approve, false);
    assert.equal(refused[0][1].expected_sha256, 'sha-ok');
    await page.locator('#settings-approval-banner').waitFor({ state: 'hidden' });

    await page.evaluate(() => {
      fixture.commands = [{
        request_id: 'changed', created_at: Date.now() / 1000, proposal_sha256: 'original-digest',
        proposal: { shell: 'powershell', resolved_cwd: 'D:\\Fixture', timeout: 3, cmd: 'static fixture' }
      }];
    });
    await page.locator('#reviewed-shell-refresh').click();
    await expectText('#reviewed-shell-list', 'static fixture');
    await page.evaluate(() => { fixture.commands = fixture.commands.map(item => ({ ...item, proposal_sha256: 'changed-digest' })); });
    const decideCount = (await writes('reviewed_shell')).filter(([, a]) => a.operation === 'decide').length;
    await page.locator('[data-review-card="command"]').getByRole('button', { name: '仅允许本次' }).click();
    await expectText('#reviewed-shell-feedback', '没有提交决定');
    assert.equal((await writes('reviewed_shell')).filter(([, a]) => a.operation === 'decide').length, decideCount);

    await page.evaluate(() => { fixture.unavailable = true; });
    await page.locator('#reviewed-shell-refresh').click();
    await expectText('#reviewed-shell-list', '暂时无法读取');
    assert.equal(await page.locator('#reviewed-shell-list button').count(), 0);

    await page.locator('#host-shell-mode-reviewed').click();
    await expectText('#host-shell-policy-feedback', '已请求停止 1 个交互会话');
    await expectText('#host-shell-session-active', '尚未确认进程已结束');
    await expectText('#host-shell-authorization-status', '每次确认（默认）');

    await expectText('#program-permissions-list', '以后可以启动');
    await page.getByRole('button', { name: '移除此条授权' }).click();
    await expectText('#program-permissions-feedback', '已有进程不受此操作影响');
    assert.match(await page.evaluate(() => fixture.confirms.at(-1)), /不会结束已运行的进程/);

    await page.evaluate(() => { fixture.runtime = 'ready'; fixture.apiActive = true; return refresh(); });
    await page.locator('#web-api-details summary').click();
    await page.locator('#test-web-api').click();
    await expectText('#web-api-public-test', '实际权限与设置不同');
    assert.match(await page.locator('#web-api-test-state').textContent(), /configuration_mismatch/);
    assert.equal((await writes('web_api_token')).length, 0);
    assert.equal((await writes('configure')).length, 0);
    assert.equal(await page.locator('#host-shell-mode-unrestricted').isVisible(), false);
    for (const size of [{ width: 1024, height: 768 }, { width: 760, height: 600 }]) {
      await page.setViewportSize(size);
      assert.equal(await page.evaluate(() =>
        document.documentElement.scrollWidth <= window.innerWidth + 2), true, 'viewport must not scroll horizontally');
    }
    assert.deepEqual(errors, []);
    console.log('PASS: Settings navigation and focus; expiry/digest-race/read-failure and reject; conservative stop receipts; program revoke; API failure; read-only workspace/duplicate/cancel/conflict/revoke; 760/1024 CSS viewports (mock bridge only)');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
