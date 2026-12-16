const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("../../.provider_envs/browser/node_modules/playwright");
const EXTENSION = path.resolve(__dirname, "../dist/extension");
const ID = "idkmjhpfmbbhkopfhijahbigpdbfacea";
const CHROME = process.env.PLA_E2E_CHROME || "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
const report = {};
(async () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "pla-browser-e2e-"));
  let context;
  try {
    context = await chromium.launchPersistentContext(profile, {
      executablePath: CHROME, headless: true,
      ignoreDefaultArgs: ["--disable-extensions"],
      args: ["--enable-unsafe-extension-debugging", "--disable-default-apps",
             ...(process.env.PLA_E2E_LOAD_FLAGS ? ["--disable-extensions-except=" + EXTENSION, "--load-extension=" + EXTENSION] : [])],
    });
    const chat = context.pages()[0] || await context.newPage();
    const cdp = context.browser() ? await context.browser().newBrowserCDPSession() : await context.newCDPSession(chat);
    let worker = context.serviceWorkers().find(w => w.url().includes(ID));
    if (!worker) {
      try {
        const res = await cdp.send("Extensions.loadUnpacked", {path: EXTENSION});
        assert.equal(res.id, ID);
      } catch (error) {
        worker = context.serviceWorkers().find(w => w.url().includes(ID));
        if (!worker) throw error;
      }
    }
    report.extensionLoaded = true;
    const panel = await context.newPage();
    await panel.setViewportSize({width:380,height:900});
    await panel.goto("chrome-extension://" + ID + "/panel.html");
    await panel.locator("#scope-select").selectOption("global");
    await panel.locator("#connection[data-state=connected]").waitFor({timeout: 15000});
    worker = worker || context.serviceWorkers().find(w => w.url().includes(ID));
    if (!worker) worker = await context.waitForEvent("serviceworker", {timeout: 10000});
    await panel.locator("#activities .item").first().waitFor({timeout: 10000});
    assert.ok(await panel.locator("#activities .item").count() > 0);
    report.liveActivityRows = await panel.locator("#activities .item").count();
    report.liveTaskRows = await panel.locator("#tasks .item").count();
    const python = process.env.PLA_E2E_PYTHON || path.resolve(__dirname,"../../.desktop-build/venv/Scripts/python.exe");
    const task = execFileSync(python,[path.join(__dirname,"live_task.py"),process.env.PLA_E2E_MCP || "http://127.0.0.1:18766/mcp"],{encoding:"utf8",timeout:20000}).trim();
    assert.match(task,/^[0-9a-f]{32}$/);
    await panel.locator("#tasks .item").filter({hasText:"任务 " + task.slice(0,10)}).locator(".completed").waitFor({timeout:15000});
    report.newLiveTaskCompleted = true;

    // Actual logged-out web page is optional, because it may be blocked by network
    // or account access. The following fixture isolates page adapter tests.
    try {
      await chat.bringToFront();
      await chat.goto("https://chatgpt.com/", {waitUntil: "domcontentloaded",timeout: 15000});
      await chat.locator("#pla-companion-entry").waitFor({state:"attached",timeout: 6000});
      report.actualPage = {entryMounted: true, entryVisible:await chat.locator("#pla-companion-entry").isVisible(), composerFound: !!(await chat.locator("#prompt-textarea").count())};
    } catch (e) {
      report.actualPage = {entryMounted: false, reason: String(e.message).split("\n")[0].slice(0,160)};
    }
    await chat.route("https://chatgpt.com/**", route => route.fulfill({contentType:"text/html",body:
      '<!doctype html><html><body><main><div style="position:fixed;bottom:20px;right:150px;width:500px;display:flex;flex-direction:column"><form style="height:90px"><div id="prompt-textarea" contenteditable="true">Test composer</div></form></div></main></body></html>'}));
    await chat.goto("https://chatgpt.com/c/pla-e2e-1", {waitUntil:"domcontentloaded"});
    await chat.locator("#pla-companion-entry").waitFor({timeout: 8000});
    assert.equal(await chat.locator("#pla-companion-entry").count(),1);
    await chat.evaluate(() => history.pushState({}, "", "/c/pla-e2e-2"));
    await chat.waitForTimeout(1400);
    assert.equal(await chat.locator("#pla-companion-entry").count(),1);
    await chat.reload({waitUntil:"domcontentloaded"});
    await chat.locator("#pla-companion-entry").waitFor({timeout: 8000});
    assert.equal(await chat.locator("#pla-companion-entry").count(),1);
    report.fixtureNavigationAndRefresh = true;

    await panel.bringToFront();
    await panel.locator("#show-entry").uncheck();
    await chat.bringToFront();
    await chat.locator("#pla-companion-entry").waitFor({state:"detached",timeout: 8000});
    await panel.bringToFront();
    await panel.locator("#show-entry").check();
    await chat.bringToFront();
    await chat.locator("#pla-companion-entry").waitFor({timeout: 8000});
    report.entryToggle = true;
    await panel.bringToFront();
    await panel.locator("#theme").selectOption("dark");
    await chat.bringToFront();
    await chat.locator("#pla-companion-entry[data-theme=dark]").waitFor({timeout:8000});
    await panel.bringToFront();
    await panel.locator("#theme").selectOption("light");
    await chat.bringToFront();
    await chat.locator("#pla-companion-entry[data-theme=light]").waitFor({timeout:8000});
    await panel.bringToFront();
    await panel.locator("#theme").selectOption("system");
    await chat.bringToFront();
    await chat.locator("#pla-companion-entry[data-theme=system]").waitFor({timeout:8000});
    report.themeModes = true;

    // Disconnect the actual native messaging channel, then allow poll/reconnect.
    // The installed PLA Runtime itself remains undisturbed.
    await worker.evaluate(() => { if (!port) throw new Error("No native port"); disconnect(port); });
    const offline = await panel.evaluate(() => chrome.runtime.sendMessage({op:"snapshot"}));
    assert.equal(offline.state, "bridge_unavailable");
    await panel.bringToFront();
    await panel.reload({waitUntil:"domcontentloaded"});
    await panel.locator("#connection[data-state=connected]").waitFor({timeout: 15000});
    report.nativeReconnect = true;
    await panel.screenshot({path:path.join(__dirname,"../dist/panel-e2e.png"),fullPage:true});

    // Uninstall only this isolated profile's unpacked extension.
    await cdp.send("Extensions.uninstall", {id: ID});
    await chat.reload({waitUntil:"domcontentloaded"});
    assert.equal(await chat.locator("#pla-companion-entry").count(),0);
    report.uninstallCleanPage = true;
  } finally {
    if(context) await context.close();
    fs.rmSync(profile, {recursive:true,force:true,maxRetries:5,retryDelay:300});
    console.log(JSON.stringify(report,null,2));
  }
})().catch(e=>{console.error(e); process.exitCode=1;});
