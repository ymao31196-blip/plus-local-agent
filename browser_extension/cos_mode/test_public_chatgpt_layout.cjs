// Public DOM-only smoke: no existing browser profile, sign-in, user prompt,
// account data, real Native Host, or production mode-engine connection.
const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const { chromium } = require('../../.provider_envs/browser/node_modules/playwright');
const root = path.resolve(__dirname, '../..');
const artifact = path.resolve(process.argv[2] || path.join(root,'browser_extension/build/cos-mode-portable-stage-8-ui-r2'));
const shots = path.resolve(process.argv[3] || path.join(root,'browser_extension/build/pla-ui-stage-8-r2-preview'));
const chrome = process.env.PLA_E2E_CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
(async()=>{
  const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'pla-public-layout-'));
  let ctx; const report={publicPageOnly:true,account:false,sends:0,productionBridge:false};
  try{
    const ext=path.join(tmp,'extension');fs.cpSync(path.join(artifact,'extension'),ext,{recursive:true});
    const manifest=JSON.parse(fs.readFileSync(path.join(ext,'manifest.json'),'utf8'));
    manifest.content_scripts=manifest.content_scripts.filter(s=>s.world!=='MAIN');
    manifest.host_permissions=['https://chatgpt.com/*','https://chat.openai.com/*'];
    fs.writeFileSync(path.join(ext,'manifest.json'),JSON.stringify(manifest));
    // Keep the exact presentation/DOM adapter. Disable the recorder and all
    // production backends in this public layout-only fixture.
    fs.writeFileSync(path.join(ext,'content.js'),'// layout-only recorder disabled\n');
    const worker=path.join(ext,'background.js'),w=fs.readFileSync(worker,'utf8'),ports=/const PORTS = \[[^\]\r\n]+\];/g;
    assert.equal((w.match(ports)||[]).length,1);fs.writeFileSync(worker,w.replace(ports,'const PORTS = [0];'));
    const monitor=path.join(ext,'pla-monitor.js');fs.writeFileSync(monitor,fs.readFileSync(monitor,'utf8').replace('io.pla.browser_companion','io.pla.browser_companion.public_layout_fixture'));
    ctx=await chromium.launchPersistentContext(path.join(tmp,'profile'),{executablePath:chrome,headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps']});
    const cdp=await ctx.browser().newBrowserCDPSession();await cdp.send('Extensions.loadUnpacked',{path:ext});
    const page=await ctx.newPage(); await page.setViewportSize({width:1280,height:800});
    try{await page.goto('https://chatgpt.com/',{waitUntil:'domcontentloaded',timeout:40000});}catch(e){report.navigationBlocked=e.name;console.log(JSON.stringify(report));return;}
    const editor=page.locator('#prompt-textarea').first();
    try{await editor.waitFor({state:'visible',timeout:20000});}catch{report.publicComposerUnavailable=true;report.siteOrigin=new URL(page.url()).origin;console.log(JSON.stringify(report));return;}
    const host=page.locator('#pla-companion-entry');
    const original=await editor.evaluate(e=>e.value??e.innerText);
    const measure=async()=>page.evaluate(()=>{
      const a=document.querySelector('#pla-companion-entry')?.getBoundingClientRect(), b=document.querySelector('#prompt-textarea')?.getBoundingClientRect();
      return {entryVisible:!!a&&a.width>0&&a.height>0,withinViewport:!!a&&a.left>=-1&&a.right<=innerWidth+1,aboveEditor:!!a&&!!b&&a.bottom<=b.top+1};
    });
    await host.waitFor({state:'visible',timeout:15000});await page.waitForTimeout(1600);
    report.wide=await measure();assert.ok(report.wide.entryVisible&&report.wide.withinViewport&&report.wide.aboveEditor);
    fs.mkdirSync(shots,{recursive:true});await page.screenshot({path:path.join(shots,'public-chatgpt-wide.png')});
    await page.setViewportSize({width:390,height:780});await page.waitForTimeout(2200);
    report.narrow=await measure();assert.ok(!report.narrow.entryVisible||(report.narrow.withinViewport&&report.narrow.aboveEditor));
    await page.screenshot({path:path.join(shots,'public-chatgpt-narrow.png')});
    assert.equal(await editor.evaluate(e=>e.value??e.innerText),original);report.draftUnchanged=true;report.pass=true;
    console.log(JSON.stringify(report));
  }finally{
    if(ctx)await ctx.close().catch(()=>{});
    fs.rmSync(tmp,{recursive:true,force:true,maxRetries:8,retryDelay:200});
  }
})().catch(e=>{console.error(e.message);process.exitCode=1;});
