const assert = require('node:assert/strict');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const { chromium } = require('../../.provider_envs/browser/node_modules/playwright');
const ext = path.resolve(__dirname, '../dist/extension');
const chrome = process.env.PLA_E2E_CHROME || 'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const id = 'idkmjhpfmbbhkopfhijahbigpdbfacea';
const report = {};
const style = '<style>body{margin:0}.editor{position:absolute;bottom:28px;left:25%;width:50%;height:72px;border:1px solid #aaa;border-radius:20px} .editor [contenteditable],.editor textarea{box-sizing:border-box;width:75%;height:65px}.editor button{position:absolute;right:6px;bottom:6px;width:44px;height:36px} form{margin:0}</style>';
const fixture = (body) => '<html><head>'+style+'</head><body>'+body+'</body></html>';
const wideForm = fixture('<form style="position:fixed;inset:0"><div class="editor"><div id="prompt-textarea" contenteditable="true" role="textbox"></div><button type="button">Send</button></div></form>');
const alternateComposer = fixture('<div id="prompt-textarea" hidden></div><div style="position:fixed;left:25%;right:25%;bottom:28px;display:flex;flex-direction:column"><form style="height:75px"><textarea aria-label="Message" style="width:75%;height:65px"></textarea><button type="button">Send</button></form></div>');
const dockedComposer = fixture('<div class="dock" style="position:fixed;left:25%;right:25%;bottom:28px;display:flex;flex-direction:column"><form style="height:75px"><textarea id="prompt-textarea" style="width:75%;height:65px"></textarea><button type="button">Send</button></form></div>');
// Screenshot regression: the editable column is narrower than the complete
// rounded composer; attachments can grow taller than the old height heuristic.
const nestedComposer = fixture('<div class="dock" style="position:fixed;left:20%;right:20%;bottom:28px;display:flex;flex-direction:column"><form style="background:white;border:1px solid #ddd;border-radius:28px;padding:12px"><div id="attachments"></div><div data-testid="composer" style="width:67%;margin-left:5%"><div id="prompt-textarea" contenteditable="true" style="min-height:32px"></div></div><div style="display:flex;justify-content:space-between"><button id="attach" type="button">Attach</button><button id="send" type="button">Send</button></div></form></div>');
const outerSurfaceComposer = fixture('<div class="dock" style="position:fixed;left:20%;right:20%;bottom:28px;display:grid;grid-template-columns:1fr"><div id="outer-surface" style="background:white;border:1px solid #ddd;border-radius:28px;padding:12px"><div style="height:200px;background:#eee"></div><form style="width:67%"><div id="prompt-textarea" contenteditable="true" style="min-height:32px"></div></form><div style="display:flex;justify-content:space-between"><button type="button">Attach</button><button type="button">Send</button></div></div></div>');
const auxiliaryNoteComposer = fixture('<div class="dock" style="position:fixed;left:20%;right:20%;bottom:28px;display:flex;flex-direction:column"><form><div style="height:32px;text-align:center">Native note</div><div id="outer-surface" style="background:white;border:1px solid #ddd;border-radius:28px;padding:12px"><div style="height:200px;background:#eee"></div><div id="prompt-textarea" contenteditable="true" style="min-height:32px"></div><button type="button">Send</button></div></form></div>');
const noComposer = fixture('<main><div contenteditable="true" role="textbox" style="width:300px;height:80px">Unrelated editor</div></main>');
const ambiguousComposer = fixture('<form style="position:fixed;left:15%;bottom:28px;width:30%"><textarea style="width:100%;height:65px"></textarea></form><form style="position:fixed;right:15%;bottom:28px;width:30%"><textarea style="width:100%;height:65px"></textarea></form>');
const blocked = dockedComposer.replace('</body>','<button style="position:fixed;inset:0;z-index:10" type="button">Native overlay</button></body>');
const blockedAbove = dockedComposer.replace('</body>','<button id="blocker" style="position:fixed;left:25%;right:25%;bottom:104px;height:120px;z-index:10" type="button">Native overlay above composer only</button></body>');
// Reproduce the zero-gap geometry from the real v0.2.3 diagnostic. A page
// reset on the shadow host can override its normal internal margin rule.
const resetComposer = fixture('<div class="dock" style="position:fixed;left:204px;bottom:24px;width:768px;display:flex;flex-direction:column"><div style="display:contents"><div style="display:flex;flex-direction:column"><form style="position:relative;display:flex;flex-direction:column"><div id="outer-surface" style="border-radius:26px;background:white;border:1px solid #ddd;display:flex;flex-direction:column"><div id="attachments" style="display:flex"></div><div style="height:50px;display:grid;grid-template-columns:51px 514px 1fr;align-items:center"><button type="button">+</button><div style="display:flex"><textarea style="width:100%;height:36px"></textarea></div><div style="display:flex;justify-content:space-evenly"><button type="button">A</button><button type="button">B</button><button type="button">C</button><button type="button">Send</button></div></div></div></form></div></div></div>').replace('</head>','<style>*,::before,::after{box-sizing:border-box;margin:0;padding:0}</style></head>');
// A native scroll-to-bottom affordance and disclaimer reserve their own
// positions relative to the painted surface, including while attachments grow.
const scrollingComposer = resetComposer.replace('border-radius:26px;background:white','position:relative;border-radius:26px;background:white').replace('<div id="attachments"','<button id="scroll-down" type="button" style="position:absolute;top:-42px;left:calc(50% - 18px);width:36px;height:36px;border-radius:50%">↓</button><div id="native-note" style="position:absolute;top:-68px;text-align:center;width:100%;height:20px">Native disclaimer</div><div id="attachments"');
// Scrolling chat messages can pass behind the opaque composer. The browser's
// hit test, unlike raw viewport rectangles, respects its stacking context.
const behindComposer = scrollingComposer.replace('<body>','<body><div id="chat-scroll" style="position:fixed;inset:0;overflow:auto;z-index:0"><div style="position:relative;height:2000px"><button id="chat-action" type="button" style="position:absolute;top:1500px;left:300px;width:80px;height:30px">Copy</button></div></div>').replace('class="dock" style="position:fixed','class="dock" style="z-index:2;position:fixed');

(async () => {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'pla-entry-'));
  let ctx;
  try {
    // Keep layout/UI tests independent of the installed production Native Host.
    // The fixed manifest key preserves the extension ID; only this temporary
    // copy uses a deliberately unregistered host name.
    const isolatedExt=path.join(profile,'extension-fixture');fs.cpSync(ext,isolatedExt,{recursive:true});
    const worker=path.join(isolatedExt,'background.js');
    fs.writeFileSync(worker,fs.readFileSync(worker,'utf8').replace('const HOST = "io.pla.browser_companion";', 'const HOST = "io.pla.browser_companion.layout_fixture_'+Date.now()+'";'));
    ctx = await chromium.launchPersistentContext(profile, {executablePath:chrome, headless:true, ignoreDefaultArgs:['--disable-extensions'], args:['--enable-unsafe-extension-debugging','--disable-default-apps']});
    const cdp = await ctx.browser().newBrowserCDPSession();
    assert.equal((await cdp.send('Extensions.loadUnpacked', {path:isolatedExt})).id,id);
    const page = await ctx.newPage();
    await page.setViewportSize({width:1125,height:705});
    let html = resetComposer;
    // All navigations are intercepted and served synthetic, local test data.
    await page.route('https://chatgpt.com/**', route => route.fulfill({contentType:'text/html',body:html}));
    await page.goto('https://chatgpt.com/pla-entry-fixture');
    const entry = page.locator('#pla-companion-entry');
    const geometry = () => page.evaluate(() => {
      const host=document.getElementById('pla-companion-entry');
      const a=host.getBoundingClientRect();
      const surface=document.querySelector('#outer-surface')||document.querySelector('.editor')||document.querySelector('form'),r=surface.getBoundingClientRect();
      if(host.dataset.placement==='integrated'){
        const native=[...surface.children].filter(e=>e!==host).flatMap(e=>[e]).map(e=>e.getBoundingClientRect()).filter(b=>b.height>0 && b.bottom>r.top);
        return {above:host.parentElement===surface && surface.firstElementChild===host && native.every(b=>b.top>=a.bottom-.5), aligned:Math.abs((a.left-r.left)-(r.right-a.right))<=2 && a.left>r.left && a.right<r.right, count:document.querySelectorAll('#pla-companion-entry').length};
      }
      return {above:a.bottom<=r.top+1 && r.top-a.bottom<=18, aligned:Math.abs(a.left-r.left)<=2 && Math.abs(a.right-r.right)<=2, count:document.querySelectorAll('#pla-companion-entry').length};
    });
    await entry.waitFor({state:'attached',timeout:5000});
    if(!await entry.isVisible()) {
      const probe=await ctx.newPage();await probe.goto('chrome-extension://'+id+'/panel.html');await page.bringToFront();
      await probe.evaluate(()=>document.querySelector('#layout-diagnostic').click());
      await probe.waitForFunction(()=>!document.querySelector('#layout-report').hidden,{},{timeout:5000});
      const d=JSON.parse(await probe.locator('#layout-report').inputValue());
      console.log('Reset fixture rejection:', JSON.stringify(d.attempts.flatMap(a=>a.results.map(r=>({reason:r.reason,gap:r.gap})))));
      await probe.close();
    }
    assert.equal(await entry.isVisible(),true,'host margin must survive the native stylesheet reset');
    const actualGap=()=>page.evaluate(()=>document.querySelector('#pla-companion-entry').getBoundingClientRect().top-document.querySelector('#outer-surface').getBoundingClientRect().top);
    assert.ok(Math.abs(await actualGap()-9)<=.5,'expected actual 8px inner margin plus border in reset page');
    assert.equal(await entry.getAttribute('data-placement'),'integrated');
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    await page.locator('textarea').focus();
    await page.evaluate(()=>{const a=document.querySelector('#attachments');for(let i=0;i<2;i++){const img=document.createElement('img');img.style='width:150px;height:160px;background:#ddd';a.append(img);}});
    await page.waitForTimeout(1400);
    assert.equal(await entry.isVisible(),true);assert.ok(Math.abs(await actualGap()-9)<=.5);
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await page.evaluate(()=>{const e=document.querySelector('#attachments img'),r=e.getBoundingClientRect();return document.activeElement.tagName==='TEXTAREA'&&document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===e;}),true);
    report.cssResetGapAndAttachments=true;
    // A real click via Chromium's accessibility tree/closed shadow DOM. Do
    // not change the production shadow mode or expose internal state to the page.
    page.on('dialog',d=>d.accept());
    const ax=await ctx.newCDPSession(page);
    const readModes=async()=>{
      const nodes=(await ax.send('Accessibility.getFullAXTree')).nodes;
      const radios=nodes.filter(n=>!n.ignored&&n.role?.value==='radio'&&['Chat','Plan','Goal','Loop'].includes(n.name?.value));
      assert.equal(radios.length,4);
      return Object.fromEntries(radios.map(n=>[n.name.value,{node:n.backendDOMNodeId,checked:n.properties.find(p=>p.name==='checked')?.value?.value==='true'}]));
    };
    const selectedMode=async()=>Object.entries(await readModes()).filter(([,r])=>r.checked).map(([name])=>name);
    const clickMode=async name=>{
      const mode=(await readModes())[name],box=(await ax.send('DOM.getBoxModel',{backendNodeId:mode.node})).model.border;
      await page.mouse.click((box[0]+box[4])/2,(box[1]+box[5])/2);
    };
    const stopGoal=async()=>{const node=(await ax.send('Accessibility.getFullAXTree')).nodes.find(n=>!n.ignored&&n.role?.value==='button'&&n.name?.value==='停止续发');assert.ok(node);const box=(await ax.send('DOM.getBoxModel',{backendNodeId:node.backendDOMNodeId})).model.border;await page.mouse.click((box[0]+box[4])/2,(box[1]+box[5])/2);};
    const A='/c/11111111-1111-4111-8111-111111111111',B='/c/22222222-2222-4222-8222-222222222222';
    await page.evaluate(p=>{history.pushState({},'',p);window.fixtureSubmits=0;document.querySelector('form').addEventListener('submit',e=>{e.preventDefault();window.fixtureSubmits++});},A);
    await page.waitForTimeout(250);assert.deepEqual(await selectedMode(),['Chat']);
    await page.locator('textarea').focus();await page.keyboard.type('retain draft');
    await clickMode('Plan');assert.deepEqual(await selectedMode(),['Plan']);
    assert.deepEqual(await page.evaluate(()=>({draft:document.querySelector('textarea').value,focused:document.activeElement.tagName==='TEXTAREA',submitted:window.fixtureSubmits,panel:document.getElementById('pla-companion-entry').dataset.panelRequest||null})),{draft:'retain draft',focused:true,submitted:0,panel:null});
    await clickMode('Goal');assert.deepEqual(await selectedMode(),['Goal']);
    await clickMode('Loop');assert.deepEqual(await selectedMode(),['Goal']);await stopGoal();await clickMode('Loop');assert.deepEqual(await selectedMode(),['Loop']);
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    report.modeSelectionPreservesDraftAndNoSubmit=true;
    await page.evaluate(p=>history.pushState({},'',p),B);await page.waitForTimeout(250);assert.deepEqual(await selectedMode(),['Chat']);
    await clickMode('Plan');assert.deepEqual(await selectedMode(),['Plan']);
    await page.evaluate(p=>history.pushState({},'',p),A);await page.waitForTimeout(250);assert.deepEqual(await selectedMode(),['Loop']);
    report.modeSelectionIsolatedByConversation=true;
    // Keyboard radio selection: focus the group via the native Tab order, not
    // via reading/injecting input events into the actual application.
    await page.locator('textarea').blur();await clickMode('Goal');await page.keyboard.press('ArrowLeft');assert.deepEqual(await selectedMode(),['Goal']);await stopGoal();await clickMode('Plan');await page.keyboard.press('ArrowLeft');assert.deepEqual(await selectedMode(),['Chat']);
    await page.keyboard.press('End');assert.deepEqual(await selectedMode(),['Loop']);
    assert.equal(await page.evaluate(()=>window.fixtureSubmits),0);
    report.modeKeyboardNavigation=true;
    await page.screenshot({path:path.resolve(__dirname,'../dist/inline-modes-attachments-e2e.png')});
    await ax.detach();
    html=scrollingComposer;await page.reload();await entry.waitFor({state:'visible',timeout:5000});
    const nativeVisible=()=>page.evaluate(()=>['scroll-down','native-note'].every(id=>{const e=document.getElementById(id),r=e.getBoundingClientRect();return e.hidden||document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===e;}));
    assert.equal(await entry.getAttribute('data-placement'),'integrated');
    assert.equal(await nativeVisible(),true);assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    await page.locator('textarea').focus();
    await page.evaluate(()=>{document.querySelector('#scroll-down').hidden=true;document.querySelector('#outer-surface').style.backgroundColor='rgb(39, 39, 39)';document.querySelector('#outer-surface').style.color='rgb(240, 240, 240)';const image=document.createElement('img');image.style='width:150px;height:160px;background:#ddd';document.querySelector('#attachments').append(image);});
    await page.waitForTimeout(1400);
    assert.equal(await entry.isVisible(),true);assert.equal(await nativeVisible(),true);
    assert.equal(await entry.evaluate(e=>e.style.getPropertyValue('--native-text')),'rgb(240, 240, 240)');
    assert.equal(await entry.evaluate(e=>e.style.getPropertyValue('--native-surface')),'rgb(39, 39, 39)');
    await page.evaluate(()=>document.querySelector('#scroll-down').hidden=false);
    await page.waitForTimeout(1400);
    assert.equal(await entry.isVisible(),true);assert.equal(await nativeVisible(),true);assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await page.evaluate(()=>document.activeElement.tagName==='TEXTAREA'),true);
    report.scrollButtonNoteThemeAndAttachments=true;
    html=behindComposer;await page.reload();await entry.waitFor({state:'visible',timeout:5000});
    await page.locator('textarea').focus();
    await page.evaluate(()=>{const img=document.createElement('img');img.style='width:150px;height:160px;background:#ddd';document.querySelector('#attachments').append(img);});
    await page.waitForTimeout(1200);
    assert.equal(await entry.getAttribute('data-placement'),'integrated');
    const coveredAction=await page.evaluate(()=>{
      const host=document.querySelector('#pla-companion-entry'),row=host.getBoundingClientRect(), action=document.querySelector('#chat-action'),scroller=document.querySelector('#chat-scroll');
      action.style.top=(row.top+400+2)+'px';scroller.scrollTop=400;
      const b=action.getBoundingClientRect(),hit=document.elementsFromPoint(b.left+5,b.top+5);
      return {overlaps:b.top<row.bottom&&b.bottom>row.top,hostAbove:hit.indexOf(host)>=0&&hit.indexOf(action)>hit.indexOf(host)};
    });
    assert.deepEqual(coveredAction,{overlaps:true,hostAbove:true});
    await page.waitForTimeout(2200);
    assert.equal(await entry.isVisible(),true,'scrolled chat control behind opaque composer must not hide PLA');
    assert.equal(await entry.getAttribute('data-placement'),'integrated');
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await page.evaluate(()=>document.activeElement.tagName==='TEXTAREA'),true);
    report.scrolledChatBehindComposer=true;
    await page.evaluate(()=>{
      const r=document.querySelector('#pla-companion-entry').getBoundingClientRect(),b=document.createElement('button');
      b.id='foreground-control';b.type='button';b.style=`position:fixed;z-index:10;left:${r.left+100}px;top:${r.top+6}px;width:20px;height:20px`;document.body.append(b);
    });
    await page.waitForFunction(()=>{const e=document.querySelector('#pla-companion-entry');return e.hidden||e.dataset.placement!=='integrated';},{},{timeout:4000});
    assert.equal(await page.evaluate(()=>{const b=document.querySelector('#foreground-control'),r=b.getBoundingClientRect();return document.elementFromPoint(r.left+10,r.top+10)===b;}),true);
    await page.evaluate(()=>document.querySelector('#foreground-control').remove());
    await page.waitForFunction(()=>document.querySelector('#pla-companion-entry')?.dataset.placement==='integrated'&&!document.querySelector('#pla-companion-entry').hidden,{},{timeout:5000});
    assert.equal(await page.evaluate(()=>document.activeElement.tagName==='TEXTAREA'),true);
    report.smallForegroundControlProtected=true;
    await page.setViewportSize({width:1600,height:800});html=nestedComposer;await page.reload();
    await entry.waitFor({state:'visible',timeout:5000});
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1},'align to complete rounded native composer, not inner editor');
    assert.equal(await page.evaluate(()=>document.getElementById('pla-companion-entry').parentElement===document.querySelector('form')),true);
    await page.locator('#prompt-textarea').focus();
    await page.evaluate(()=>{const a=document.querySelector('#attachments');a.style.height='270px';a.append(document.createElement('img'));a.firstChild.style='width:150px;height:160px;background:#ccc';});
    await page.waitForTimeout(1400);
    assert.equal(await entry.isVisible(),true);
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1},'no overlap after attachment expands the complete composer');
    assert.equal(await page.evaluate(()=>{const e=document.querySelector('#attachments img'),r=e.getBoundingClientRect();return document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===e;}),true);
    await page.evaluate(()=>{document.querySelector('#prompt-textarea').style.minHeight='145px';});
    await page.waitForTimeout(1400);
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1},'no overlap with a tall multiline composer');
    assert.equal(await page.evaluate(()=>document.activeElement.id==='prompt-textarea'),true);
    await page.evaluate(()=>{document.querySelector('#attachments').replaceChildren();document.querySelector('#attachments').style.height='';document.querySelector('#prompt-textarea').style.minHeight='32px';});
    await page.waitForTimeout(1400);
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    report.completeComposerWithAttachments=true;
    html=outerSurfaceComposer;await page.reload();await entry.waitFor({state:'visible',timeout:5000});
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await page.evaluate(()=>document.getElementById('pla-companion-entry').parentElement===document.querySelector('#outer-surface')),true);
    report.outerPaintedSurfaceAndGrid=true;
    html=auxiliaryNoteComposer;await page.reload();await entry.waitFor({state:'visible',timeout:5000});
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await page.evaluate(()=>document.getElementById('pla-companion-entry').parentElement===document.querySelector('#outer-surface')),true);
    report.auxiliaryNoteOutsideInput=true;
    html=wideForm;await page.reload();
    await entry.waitFor({state:'attached',timeout:5000});
    assert.equal(await entry.isVisible(),false,'do not overlay an unreservable fixed composer');
    report.unreservableWideFormHidden=true;
    html=alternateComposer;await page.reload();
    await entry.waitFor({state:'attached',timeout:5000});
    const alternateVisible = await entry.isVisible();
    report.alternateComposerVisible=alternateVisible;
    if(alternateVisible) {
      assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
      await page.locator('textarea').focus();
      await page.waitForTimeout(1200);
      assert.equal(await page.evaluate(()=>document.activeElement===document.querySelector('textarea')),true);
      await page.evaluate(()=>{const dialog=document.createElement('div');dialog.setAttribute('aria-modal','true');dialog.style='position:fixed;inset:0';document.body.append(dialog);});
      await entry.waitFor({state:'hidden',timeout:3000});
      await page.evaluate(()=>document.querySelector('[aria-modal=true]').remove());
      await entry.waitFor({state:'visible',timeout:3000});
      report.focusAndModal=true;
    }
    html=dockedComposer;await page.reload();await entry.waitFor({state:'visible',timeout:5000});
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await entry.getAttribute('data-placement'),'flow');
    assert.equal(await page.evaluate(()=>{const h=document.getElementById('pla-companion-entry');return h.nextElementSibling===document.querySelector('form') && h.parentElement===document.querySelector('.dock');}),true);
    await page.locator('textarea').focus();
    await page.setViewportSize({width:700,height:700});
    await page.waitForTimeout(1400);
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});
    assert.equal(await page.evaluate(()=>document.activeElement===document.querySelector('textarea')),true);
    assert.equal(await entry.getAttribute('data-placement'),'flow');
    report.flowDockAndResize=true;
    await page.setViewportSize({width:1600,height:800});
    html=noComposer;await page.reload();
    await entry.waitFor({state:'attached',timeout:5000});
    assert.equal(await entry.isVisible(),false);report.unrelatedEditorIgnored=true;
    html=ambiguousComposer;await page.reload();
    await entry.waitFor({state:'attached',timeout:5000});
    assert.equal(await entry.isVisible(),false);report.ambiguousEditorsIgnored=true;
    html=blocked;await page.reload();
    await entry.waitFor({state:'attached',timeout:5000});
    assert.equal(await entry.isVisible(),false);report.blockedRegionHidden=true;
    html=blockedAbove;await page.reload();await entry.waitFor({state:'attached',timeout:5000});
    assert.equal(await entry.isVisible(),false);report.blockedAboveNeverMovesSideways=true;
    // Exercise the actual panel-to-active-tab channel in an isolated profile.
    // Only test layout is reported; a sentinel chat text and page attributes
    // must never be serialized to the diagnostic.
    await page.evaluate(()=>{document.querySelector('#prompt-textarea').textContent='PLA_PRIVATE_FIXTURE_TEXT';document.querySelector('form').setAttribute('data-private','PLA_PRIVATE_FIXTURE_ATTR');});
    const panel=await ctx.newPage();await panel.goto('chrome-extension://'+id+'/panel.html');
    await page.bringToFront();await page.waitForTimeout(250);
    const diagnostic=async()=>{
      await panel.evaluate(()=>{document.querySelector('.layout-help').open=true;document.querySelector('#layout-diagnostic').click();});
      await panel.waitForFunction(()=>!document.querySelector('#layout-report').hidden,{},{timeout:5000});
      const raw=await panel.locator('#layout-report').inputValue();
      assert.ok(!raw.includes('PLA_PRIVATE_FIXTURE') && !raw.includes('https://chatgpt.com') && !raw.includes('prompt-textarea') && !raw.includes('task_id'));
      return JSON.parse(raw);
    };
    const rejected=await diagnostic();
    assert.equal(rejected.entryVisible,false);assert.equal(rejected.reason,'no_safe_flow');
    assert.ok(rejected.attempts.some(a=>a.results.some(r=>r.reason==='native_overlap'||r.reason==='hit_test_blocked')));
    report.panelDiagnosticHidden=true;
    await page.evaluate(()=>document.querySelector('#blocker').remove());
    await entry.waitFor({state:'visible',timeout:4000});
    assert.deepEqual(await geometry(),{above:true,aligned:true,count:1});report.recoveredAfterBlocker=true;
    const placed=await diagnostic();assert.equal(placed.entryVisible,true);assert.equal(placed.reason,'placed');
    report.panelDiagnosticPlacedAndPrivate=true;await panel.close();
    assert.equal(alternateVisible,true,'entry hidden when the legacy selector points to a hidden element');
  } finally {if(ctx)await ctx.close();fs.rmSync(profile,{recursive:true,force:true,maxRetries:8,retryDelay:300});console.log(JSON.stringify(report));}
})().catch(e=>{console.error(e.message);process.exitCode=1;});
