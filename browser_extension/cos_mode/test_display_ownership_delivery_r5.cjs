// V4 actual extracted route/refresh and browser CSS fixture, no signed-in profile or network.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const stage=path.resolve(process.argv[2]), extension=path.join(stage,'extension');
const read=n=>fs.readFileSync(path.join(extension,n),'utf8');
const v=read('pla-view.js'), c=read('content.js'), css=read('overlay.css');
const meta=JSON.parse(fs.readFileSync(path.join(stage,'PLA_COS_BACKEND_STAGE.json'),'utf8'));
const section=(src,a,b)=>{const i=src.indexOf(a),j=src.indexOf(b,i+a.length);assert.ok(i>=0&&j>i);return src.slice(i,j)};
assert.equal(meta.r5_display_ownership_delivery,2);
assert.ok(v.includes('modeRow.className="mode-row";modeRow.hidden=true;'));
assert.ok(v.includes('.mode-row[hidden]{display:none!important}'));
assert.match(section(c,'  function injectStage() {','  async function retireUnsentCompaction'),/^  function injectStage\(\) \{\s*removeStagePanel\(\);\s*\}\s*$/);
assert.match(css,/\[data-clf-stage\]\s*\{\s*display:\s*none\s*!important;/);
const identity=require(path.join(extension,'session_identity.js'));
const chat='11111111-1111-4111-8111-111111111111';
const parts=section(v,'  function routeId(path) {','  function checkNavigation() {') + section(v,'  async function refresh(){','  const controls=');
(async()=>{
  const requests=[], states=[];
  const sandbox={URL,location:{href:'https://chatgpt.com/',pathname:'/'},PlaSessionIdentity:{...identity,digest:async x=>x?'a'.repeat(64):null},
    modeRow:{hidden:true},modeView:{cancelDialogs(){},snapshot:()=>({eligible:true})},active:true,checking:false,generation:1,
    checkNavigation:()=>false,document:{hidden:false},chrome:{runtime:{sendMessage:async m=>{requests.push(m);return {state:'connected',scope:m.route?'conversation':'unmatched'}}}},
    update:x=>states.push(x),scheduleLayout(){},valid:()=>true,pause(){}};
  vm.runInNewContext(parts,sandbox);
  assert.equal(sandbox.syncModeVisibility(),false);assert.equal(sandbox.modeRow.hidden,true);
  await sandbox.refresh();assert.equal(requests.length,1);assert.equal(requests[0].route,null);assert.equal(requests[0].observeTools,false);assert.equal(states[0].scope,'unmatched');
  sandbox.location={href:'https://chatgpt.com/c/'+chat,pathname:'/c/'+chat};
  assert.equal(sandbox.syncModeVisibility(),true);assert.equal(sandbox.modeRow.hidden,false);
  await sandbox.refresh();assert.equal(requests[1].route,'a'.repeat(64));assert.equal(requests[1].observeTools,true);assert.equal(states[1].scope,'conversation');
  sandbox.location={href:'https://chatgpt.com/c/'+chat+'?temporary-chat=true',pathname:'/c/'+chat};
  assert.equal(sandbox.syncModeVisibility(),false);await sandbox.refresh();assert.equal(requests[2].route,null);assert.equal(requests[2].observeTools,false);
  const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking']});
  try {
    const page=await browser.newPage();await page.route('**/*',r=>r.abort());
    await page.setContent('<div id="host"></div><div data-clf-stage class="clf-stage">legacy stage</div><textarea>native draft</textarea>');
    await page.addStyleTag({content:css});
    const wholeStyle=section(v,'  style.textContent =','  const button = document.createElement("button");');
    await page.evaluate(src=>{const root=document.getElementById('host').attachShadow({mode:'open'});const style=document.createElement('style');new Function('style',src)(style);root.append(style);const monitor=document.createElement('div');monitor.className='monitor-row';monitor.textContent='PLA';const row=document.createElement('div');row.className='mode-row';row.hidden=true;row.textContent='Chat Plan Goal Loop';root.append(monitor,row);},wholeStyle);
    assert.equal(await page.locator('[data-clf-stage]').isVisible(),false);
    assert.equal(await page.locator('.mode-row').isVisible(),false);
    assert.equal(await page.locator('.monitor-row').isVisible(),true);
    await page.locator('.mode-row').evaluate(n=>n.hidden=false);
    assert.equal(await page.locator('.mode-row').isVisible(),true);
    assert.equal(await page.locator('[data-clf-stage]').isVisible(),false);
    await page.locator('.mode-row').evaluate(n=>n.hidden=true);
    assert.equal(await page.locator('.mode-row').isVisible(),false);
    assert.equal(await page.locator('textarea').inputValue(),'native draft');
  } finally {await browser.close();}
  console.log('PASS blank global-only refresh; real route scoped refresh; temporary suppression; Chromium mode row/monitor visibility, stale CoS CSS and untouched draft');
})().catch(e=>{console.error(e);process.exitCode=1;});
