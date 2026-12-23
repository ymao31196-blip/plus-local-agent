// Skill Library user-page E2E in real Edge DOM; management RPC is mocked.
'use strict';
const {chromium}=require(process.env.PLA_UX_PLAYWRIGHT_PATH || '../browser-component/node_modules/playwright');
const {pathToFileURL}=require('node:url');
const path=require('node:path');
const assert=require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1100,height:850}});
    const errors=[];
    page.setDefaultTimeout(6000);
    page.on('pageerror',e=>errors.push(e.message));
    page.on('dialog',d=>d.accept());
    await page.addInitScript(()=>{
      window.calls=[];
      window.registered=[];
      window.diskSkillNames=['first'];
      window.cache=[];
      window.toggled={};
      window.failSync=false;window.pendingRecovery=false;
      window.__TAURI__={core:{invoke:async(method,request)=>{
        if(method!=='manage')throw Error('unexpected management method');
        const {command,args={}}=request;
        window.calls.push({command,args});
        if(command==='status')return {config:{version:'test',onboarding_complete:true,
          data_directory:'private',runtime_port:18081,health_port:18082,
          browser_port:8931,browser_enabled:false,autostart:false},
          runtime:'stopped',tunnel:'stopped',browser:'disabled',
          workspaces:{roots:{},config_sha256:'workspace-sha'}};
        if(command==='skill_permissions')return {
          available_roots:{approved:{path:'D:\\ExampleSkills',read:true,write:true}},
          local_roots:['approved'],writable_roots:[]
        };
        if(command==='skill_action'){
          if(window.skillSetupScenario&&!window.includedEnabled)throw Error('Skill provider unavailable');
          const a=args.arguments||{};
          if(args.action==='sources')return {data:{sources:window.registered}};
          if(args.action==='states')return {data:{skills:window.cache}};
          if(args.action==='find')return {data:{matches:window.cache.filter(s=>s.effective_enabled&&a.query==='论文')
            .map(s=>({ref:s.ref,description:'用于论文语言检查'}))}};
          if(args.action==='manage'){
            if(a.action==='add'){
              if(window.registered.some(s=>s.id===a.source_id))throw Error('duplicate ID');
              window.registered.push({id:a.source_id,kind:a.kind,location:a.location,
                enabled:true,branch:a.branch||'main',cached_skill_count:0});
              return {data:{action:'added'}};
            }
            if(a.action==='update'){
              const s=window.registered.find(x=>x.id===a.source_id);s.enabled=a.enabled;
              window.cache=window.cache.map(x=>({...x,source_enabled:s.enabled,
                effective_enabled:s.enabled&&x.enabled}));
              return {data:{action:'updated'}};
            }
            if(a.action==='remove'){
              window.registered=window.registered.filter(x=>x.id!==a.source_id);
              window.cache=window.cache.filter(x=>x.source_id!==a.source_id);
              return {data:{action:'removed'}};
            }
          }
          if(args.action==='toggle'){
            window.toggled[a.source_id+':'+a.name]=a.enabled;
            window.cache=window.cache.map(x=>x.name===a.name&&x.source_id===a.source_id?
              {...x,enabled:a.enabled,effective_enabled:a.enabled&&x.source_enabled}:x);
            return {data:{enabled:a.enabled}};
          }
          if(args.action==='sync'){
            const results={};
            for(const s of window.registered.filter(x=>!a.source_id||x.id===a.source_id)){
              if(!s.enabled){results[s.id]={status:'disabled'};continue;}
              if(window.failSync){results[s.id]={status:'error',error:'simulated offline',cached_version:s.cached_version};continue;}
              window.cache=window.cache.filter(x=>x.source_id!==s.id);
              for(const name of window.diskSkillNames){
                const enabled=window.toggled[s.id+':'+name]!==false;
                window.cache.push({name,source_id:s.id,ref:s.id+':'+name,
                  enabled,source_enabled:s.enabled,effective_enabled:enabled});
              }
              s.cached_skill_count=window.diskSkillNames.length;s.cached_version='test-hash';
              results[s.id]={status:'updated',skill_count:s.cached_skill_count,
                ...(window.pendingRecovery?{mutation_recovery:{pending:[{reason:'test pending'}]}}:{})};
            }
            return {data:{results}};
          }
          if(args.action==='load')return {data:{content:'# '+a.name+'\nA test Skill.',ref:a.name}};
          throw Error('unsupported Skill RPC '+args.action);
        }
        if(command==='provider_catalog') return window.skillSetupScenario?{
          runtime_observed:true,providers:[{provider_id:'skill-library',execution_files_present:!!window.includedInstalled,
            install_supported:true,lifecycle:{enabled:!!window.includedEnabled,state:window.includedEnabled?'ready':'stopped'}}]
        }:{providers:[],runtime_observed:false};
        if(command==='provider_install'){
          if(args.skill_package!==null)throw Error('normal install must not supply a package');
          if(!args.confirmed) return {provider_id:'skill-library',skill_package_origin:'bundled',sha256:'bundled-skill'};
          if(args.expected_sha256!=='bundled-skill')throw Error('unreviewed plan');
          window.includedInstalled=true;return {started:true,job:'installer:skill-library'};
        }
        if(command==='provider_action'&&args.action==='enable'){
          window.includedEnabled=true;return {status:'completed'};
        }
        if(command==='installation_status')return {jobs:window.includedInstalled?
          [{job:'installer:skill-library',state:'installed',provider_id:'skill-library'}]:[],installed_receipts:[]};
        if(command==='activity_recent')return {records:[],events:[]};
        throw Error('unexpected command '+command);
      }}};
    });
    const target=pathToFileURL(path.join(__dirname,'../ui/index.html')).href;
    await page.goto(target);
    await page.waitForFunction(()=>!document.querySelector('#refresh').disabled);
    assert.equal(await page.locator('nav [data-view="skill-list"]').count(),1);
    assert.equal(await page.locator('nav [data-view="skills"]').count(),0);
    assert.equal(await page.locator('#skill-group').count(),0);
    await page.locator('nav [data-view="skill-list"]').click();
    await page.waitForFunction(()=>document.querySelector('#skill-list-status').textContent.includes('尚未添加技能来源'));
    assert.equal(await page.locator('#skill-source-location').inputValue(),'');
    assert.match(await page.locator('#skill-source-location').getAttribute('placeholder'),/先授权读取/);
    await page.locator('#skill-open-sources').click();
    assert.equal(await page.locator('#skill-sources-panel').isVisible(),true);
    assert.equal(await page.locator('#skill-list-panel').isVisible(),false);
    await page.locator('#skill-show-add-source').click();
    await page.locator('#skill-source-location').fill('D:\\ExampleSkills');
    await page.reload();
    await page.waitForFunction(()=>!document.querySelector('#refresh').disabled);
    await page.locator('nav [data-view="skill-list"]').click();
    await page.locator('#skill-open-sources').click();
    assert.equal(await page.locator('#skill-source-location').inputValue(),'D:\\ExampleSkills');
    await page.locator('#skill-show-add-source').click();
    await page.locator('#skill-source-add').click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-summary').textContent.includes('1 个来源'));
    assert.equal(await page.evaluate(()=>window.calls.filter(c=>c.command==='skill_action'&&c.args.action==='manage'&&c.args.arguments.action==='add').length),1);
    await page.locator('#skill-show-add-source').click();
    await page.locator('#skill-source-add').click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-result').textContent.includes('已检查已有来源'));
    assert.equal(await page.evaluate(()=>window.calls.filter(c=>c.command==='skill_action'&&c.args.action==='manage'&&c.args.arguments.action==='add').length),1);
    assert.equal(await page.locator('#skill-roots .permission-row').count(),1);
    await page.locator('#skill-permissions-details > summary').click();
    await page.locator('input[data-permission="read"]').uncheck();
    assert.ok(await page.locator('input[data-permission="write"]').isDisabled());
    await page.locator('input[data-permission="read"]').check();
    await page.locator('#skill-close-sources').click();
    await page.waitForFunction(()=>document.querySelector('#skill-list-status').textContent.includes('已收录 1 个技能'));
    await page.locator('#skill-list-query').fill('论文');
    await page.waitForFunction(()=>document.querySelector('#skill-list-items').textContent.includes('用于论文语言检查'));
    await page.locator('#skill-list-query').fill('');
    await page.locator('#skill-list-items button').first().click();
    assert.match(await page.locator('#skill-list-content').textContent(),/A test Skill/);
    await page.locator('#skill-list-items button').last().click();
    await page.waitForFunction(()=>document.querySelector('#skill-list-status').textContent.includes('0 个当前可用'));
    await page.evaluate(()=>{window.diskSkillNames.push('second');});
    await page.locator('#reload-skill-list').click();
    await page.waitForFunction(()=>document.querySelector('#skill-list-status').textContent.includes('已收录 1 个技能'));
    await page.locator('#skill-sync-all').click();
    await page.waitForFunction(()=>document.querySelector('#skill-list-status').textContent.includes('已收录 2 个技能'));
    assert.match(await page.locator('#skill-sync-status').textContent(),/已检查 1 个来源/);
    await page.locator('#skill-open-sources').click();
    await page.getByRole('button',{name:'停用来源',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-items').textContent.includes('已停用'));
    await page.getByRole('button',{name:'启用来源',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-items').textContent.includes('已启用'));
    await page.locator('#skill-close-sources').click();
    assert.match(await page.locator('#skill-list-status').textContent(),/1 个当前可用/);
    await page.locator('#skill-open-sources').click();
    await page.getByRole('button',{name:'取消登记',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-summary').textContent.includes('0 个来源'));
    assert.equal(await page.evaluate(()=>window.diskSkillNames.length),2);
    // GitHub URL is normalized to owner/repo without exposing Git operations.
    await page.locator('#skill-show-add-source').click();
    await page.locator('#skill-source-kind').selectOption('github');
    await page.locator('#skill-source-location').fill('https://github.com/example/skill-repo.git');
    await page.evaluate(()=>window.failSync=true);
    await page.locator('#skill-source-add').click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-summary').textContent.includes('1 个来源'));
    assert.equal(await page.evaluate(()=>window.registered[0].kind),'github');
    assert.equal(await page.evaluate(()=>window.registered[0].location),'example/skill-repo');
    await page.waitForFunction(()=>document.querySelector('#skill-source-items').textContent.includes('没有可继续使用的上次收录结果'));
    await page.locator('#skill-source-branch').fill('different');
    assert.ok(await page.locator('#skill-source-add').isDisabled());
    assert.match(await page.locator('#skill-source-candidate').textContent(),/分支「main」/);
    await page.locator('#skill-source-branch').fill('main');
    await page.evaluate(()=>{window.failSync=false;window.pendingRecovery=true;});
    await page.getByRole('button',{name:'同步此来源',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-items').textContent.includes('待恢复'));
    assert.ok(await page.getByRole('button',{name:'检查并恢复索引',exact:true}).isVisible());
    await page.evaluate(()=>{window.pendingRecovery=false;window.failSync=true;});
    await page.getByRole('button',{name:'检查并恢复索引',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#skill-source-items').textContent.includes('仍保留上次成功收录的结果'));
    assert.match(await page.locator('#skill-source-items').textContent(),/simulated offline/);
    await page.evaluate(()=>{window.skillSetupScenario=true;window.registered=[];window.cache=[];});
    await page.getByRole('button',{name:'返回技能列表',exact:true}).click();
    await page.locator('#reload-skill-list').click();
    const entry=page.locator('#skill-entry-action');
    await entry.getByRole('button',{name:'安装技能库（使用内置安装包）',exact:true}).click();
    assert.ok(!await page.evaluate(()=>window.calls.some(c=>c.command==='provider_install'&&c.args.confirmed)));
    await entry.getByRole('button',{name:'确认安装',exact:true}).click();
    await entry.getByRole('button',{name:'启用技能库',exact:true}).click();
    await page.waitForFunction(()=>document.querySelector('#skill-list-status').textContent.includes('尚未添加技能来源'));
    assert.ok(await page.getByRole('button',{name:'添加自己的技能来源（可稍后）'}).isVisible());
    assert.deepEqual(errors,[]);
    console.log('PASS: one entry, WebView draft, add/deduplicate, cache vs sync, read, Skill toggle, source enable/disable, remove without deleting original, permissions');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});

