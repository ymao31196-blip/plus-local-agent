// Offline UI acceptance. All status, activity, logs and diagnostics are fixtures.
// PLA_TEST_PLAYWRIGHT can point to an existing reviewed dependency in another checkout.
'use strict';
const {chromium} = require(process.env.PLA_TEST_PLAYWRIGHT || '../browser-component/node_modules/playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const {pathToFileURL} = require('node:url');

async function main() {
  const browser = await chromium.launch({channel:'msedge', headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1040,height:760}});
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route(/^https?:/, route=>route.abort());
    await page.addInitScript(()=>{
      window.testing = {calls:[], secret:'PRIVATE_FIXTURE', row:true, failed:false, holdStatus:false};
      window.__TAURI__ = {core:{invoke:async (method, req)=>{
        const t = window.testing;
        if (method === 'autostart_status') return false;
        if (method !== 'manage') return {};
        t.calls.push(req.command);
        if(req.command==='status') {
          if (t.holdStatus) await new Promise(resolve=>{t.resume=resolve;});
          return {config:{version:'fixture',data_directory:'D:\\' + '模拟路径'.repeat(45),onboarding_complete:true,
            runtime_port:18001,health_port:18002,tunnel_id:'',browser_enabled:false,autostart:false},runtime:'ready',
            tunnel:'ready', browser:'disabled',workspaces:{roots:{},config_sha256:'fixture'},last_error:''};
        }
        if(req.command==='activity_recent') {
          const e={id:'known',source:'native_mcp',tool:'read_text',started_at:new Date().toISOString(),
            conversation_number:1234,outcome:t.failed?'failed':'success',failure_class:'policy_denied',policy_reason:'root_access_denied',
            message:t.secret};
          return {available:true,runtime_alive:true,runtime_started_at:new Date(Date.now()-10000).toISOString(),
            activities:t.row?[e]:[], component_activities:[],conversations:{available:true,identified_count:1,conversations:[{conversation_number:1234}],
              recently_stopped_count:1,recently_stopped:[{conversation_number:999}]}};
        }
        if(req.command==='logs')return {lines:['local synthesized log']};
        if(req.command==='diagnose')return {report_path:'D:\\LOCAL-ONLY\\diagnostics.json',priv:t.secret};
        return {};
      }}};
    });
    await page.goto(pathToFileURL(path.join(__dirname,'../ui/index.html')).href);
    await page.waitForSelector('details.activity-row summary');
    const row=page.locator('details.activity-row summary').first();
    await row.focus(); await page.keyboard.press('Enter');
    assert.equal(await page.locator('details.activity-row[open]').count(),1);
    await page.evaluate(()=>refreshActivity());
    assert.ok(await row.evaluate(el=>el===document.activeElement));
    assert.match(await page.locator('#conversation-identities').innerText(),/C1234/);
    assert.match(await page.locator('#conversation-recent').innerText(),/C999/);
    await page.evaluate(()=>{testing.row=false; return refreshActivity();});
    assert.equal(await page.evaluate(()=>document.activeElement.id),'activity-filter');
    // Reads coalesce. Writes remain single-flight. Neither re-enables policy-disabled controls.
    const concurrency=await page.evaluate(async()=>{
      const token=document.getElementById('show-web-api-token'); token.disabled=true;
      const button=document.getElementById('activity-filter'); button.focus();
      testing.calls=[]; testing.holdStatus=true; const first=refreshReadOnly(); const again=refreshReadOnly();
      await new Promise(r=>setTimeout(r,0));
      const during=document.activeElement.id; let writes=0;
      const w=action(async()=>{writes++;}); const dup=action(async()=>{writes++;});
      testing.holdStatus=false; testing.resume(); await Promise.all([first,again,w,dup]);
      return {during,writes,blocked:token.disabled,count:testing.calls.filter(x=>x==='status').length};
    });
    assert.deepEqual(concurrency,{during:'activity-filter',writes:1,blocked:true,count:1});
    await page.locator('nav [data-view="logs"]').focus(); await page.keyboard.press('Enter');
    assert.equal(await page.locator('nav [aria-current="page"]').innerText(),'日志诊断');
    await page.evaluate(()=>{testing.calls=[]; testing.row=true; testing.failed=true;});
    await page.locator('#diag-check').click();
    await page.waitForFunction(()=>document.querySelector('#diag-summary').textContent.includes('均已就绪'));
    assert.doesNotMatch(await page.locator('#diag-summary').innerText(),/目录权限|PRIVATE_FIXTURE|模拟路径/);
    assert.deepEqual(await page.evaluate(()=>testing.calls),['status']);
    await page.locator('nav [data-view="overview"]').click();
    await page.evaluate(()=>refreshActivity());
    await page.locator('.activity-row summary').first().click();
    await page.locator('button[data-activity-diagnostic]').click();
    const safe=await page.locator('#diag-activity-summary').innerText();
    assert.match(safe,/目录权限/);
    assert.doesNotMatch(safe,/PRIVATE_FIXTURE|模拟路径|LOCAL-ONLY/);
    assert.match(await page.locator('#diag-activity-heading').innerText(),/C1234/);
    assert.match(await page.locator('#diag-activity-next').innerText(),/文件夹/);
    await page.locator('#diag-activity-next').click();
    assert.equal(await page.locator('nav [aria-current="page"]').getAttribute('data-view'),'workspaces');
    assert.equal(await page.evaluate(()=>document.activeElement.id),'heading');
    const decision=await page.evaluate(()=>{
      return [diagnosticAdvice(null)[0], diagnosticAdvice({runtime:'exited'})[0],
        activityRecovery({failure_class:'policy_denied',policy_reason:'component_disabled'}).page,
        activityRecovery({failure_class:'timeout'}).next];
    });
    assert.match(decision[0],/不能确认/); assert.match(decision[1],/意外退出/);
    assert.equal(decision[2],'component-management'); assert.match(decision[3],/确认原操作/);
    await page.locator('nav [data-view="logs"]').click();
    await page.locator('#diag-log-details summary').focus(); await page.keyboard.press('Enter');
    await page.locator('#load-logs').click(); assert.match(await page.locator('#log-output').innerText(),/synthesized/);
    await page.locator('#diag-history summary').click();
    await page.waitForFunction(()=>document.getElementById('diag-folder').textContent.endsWith('logs'));
    assert.match(await page.locator('#diag-folder').innerText(),/模拟路径.*logs$/);
    await page.locator('#diag-report-details summary').click();
    assert.equal(await page.evaluate(()=>testing.calls.includes('diagnose')),false);
    await page.locator('#diagnose').click(); assert.match(await page.locator('#diag-saved').innerText(),/LOCAL-ONLY/);
    assert.doesNotMatch(await page.locator('#diag-summary').innerText(),/PRIVATE_FIXTURE|LOCAL-ONLY/);
    // Physical 760x600 at nominal 100/125/150% maps to these logical viewport sizes.
    // This is not Windows DPI or screen reader certification.
    for(const [width,height] of [[1040,760],[760,600],[608,480],[506,400]]) {
      await page.setViewportSize({width,height});
      for(const name of ['overview','logs','workspaces','setup','component-management','skill-list','about']) {
        await page.locator('nav [data-view="'+name+'"]').click();
        const dims=await page.evaluate(()=>[document.documentElement.scrollWidth,innerWidth]);
        assert.ok(dims[0]<=dims[1]+1, width+' / '+name+' horizontal overflow: '+dims);
      }
    }
    // Compute rendered subtitle foreground vs the actual card background.
    await page.locator('nav [data-view="overview"]').click();
    await page.evaluate(()=>{testing.row=true; return refreshActivity();});
    const ratio=await page.locator('.activity-subtitle').first().evaluate(el=>{
      const rgb=s=>s.match(/[\d.]+/g).slice(0,3).map(Number);
      const lum=(s)=>rgb(s).map(v=>{v/=255;return v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4;}).reduce((a,v,i)=>a+v*[0.2126,0.7152,0.0722][i],0);
      let bg=el; while(bg&&getComputedStyle(bg).backgroundColor==='rgba(0, 0, 0, 0)')bg=bg.parentElement;
      const x=lum(getComputedStyle(el).color),y=lum(bg?getComputedStyle(bg).backgroundColor:'rgb(255,255,255)');
      return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);
    });
    assert.ok(ratio>=4.5,'contrast '+ratio); assert.deepEqual(errors,[]);
    console.log('PASS: local-only diagnostic categorization; no automatic logs/report; focused, removed and open activity rows; 4-digit attribution; disabled guards and single-flight; 7 pages at four logical sizes; rendered subtitle contrast '+ratio.toFixed(2)+':1.');
  } finally {await browser.close();}
}
main().catch(e=>{console.error(e);process.exitCode=1;});
