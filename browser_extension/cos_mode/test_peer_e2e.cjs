// Real Chromium external messaging. A minimal isolated CoS fixture uses the
// unmodified upstream controls but a synthetic transport; never pair or log in.
const assert=require('node:assert/strict');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const P=require('./peer_protocol.js');
const source=process.env.PLA_COS_STAGE, stage=process.env.PLA_COS_PEER;
const single=process.env.PLA_COS_SINGLE_TEST==='1';
const planTest=process.env.PLA_COS_PLAN_TEST==='1';
if(!source||!stage)throw Error('Set PLA_COS_STAGE and PLA_COS_PEER');
// Only the isolated Vitest bridge may supply this value. Never scan the
// production CoS port range in a fixture, even if discovery fails.
const livePort=process.env.PLA_COS_TEST_BRIDGE_PORT?Number(process.env.PLA_COS_TEST_BRIDGE_PORT):null;
if(livePort!==null)assert.ok(Number.isInteger(livePort)&&livePort>=49152&&livePort<=65535,'Expected OS-assigned isolated high port');
if(single)assert.notEqual(livePort,null,'Single build acceptance requires isolated real backend');
const chrome=process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const upstream=fs.readFileSync(path.join(source,'extension','content.js'),'utf8');
function section(start,end){const a=upstream.indexOf(start),b=upstream.indexOf(end,a+start.length);assert.ok(a>=0&&b>a);return upstream.slice(a,b);}
const control=section('  async function setSetting(key, on) {','  // PLA presentation port;');
const objective=section('  async function saveObjective(text, mode) {','  /**\n   * Writes and sends the first message');
const recover=section('  function maybeRecoverDurableGoalTurn() {','  /**\n   * Waits for the finished turn to be finished');
const fixturePort=`(()=>{
 let menuBusy=false, context=null, conversationId=location.pathname.split('/').at(-1);
 let goalConfig={enabled:false,own:true,mode:'goal',objective:''};
 let objectiveBusy=false,objectiveError='',menuEditing=false,menuDraft='',generating=false,goalBusy=false,nativeBusy=false,job=null,goalTurnId=null,goalRetries=0,alive=true,epoch=1;
 const calls=[],draftResults=[];const live=${livePort!==null};let connected=!live,registration=null,goalDraft=null,goalTicketId=null;
 const renderMenu=()=>{},renderControl=()=>{},pullActivity=()=>{},injectStage=()=>{},setGoalPhase=()=>{};
 const goalUsable=()=>goalConfig.enabled===true&&!goalConfig.blocked;
 // The real recorder periodically refreshes /activity and calls its durable
 // pickup routine. Drive that exact routine once after the objective save
 // in this minimal page; no synthetic turn can substitute for a durable one.
 const goalIdled=()=>{if(live)void (async()=>{
   const state=await transport({type:'activity',conversationId});
   if(state?.ok&&state.data?.goal){goalConfig=state.data.goal;maybeRecoverDurableGoalTurn();}
 })()};
 const readContext=x=>x, CLF_DOM={generating:()=>false};
 const composerChat=()=>location.pathname.split('/').at(-1)===conversationId?{state:'chat',id:conversationId}:{state:'moving',id:''};
 const record=async message=>{calls.push(JSON.parse(JSON.stringify(message)));await chrome.storage.local.set({fixtureCalls:calls});};
 const transport=async message=>{
   registration??=chrome.runtime.sendMessage({type:'register_document',navigationEpoch:epoch});
   const registered=await registration;
   if(!registered?.ok){registration=null;return registered;}
   return chrome.runtime.sendMessage({...message,navigationEpoch:epoch});
 };
 const ask=async message=>{await record(message);if(live)return transport(message);if(message.type==='settings_set'){await new Promise(r=>setTimeout(r,350));const mode='loop' in message?'loop':'goal';return {ok:true,data:{goal:{enabled:message[mode],mode,own:true}}};} if(message.type==='goal_objective')return {ok:true,data:{enabled:true,mode:message.mode,objective:message.text}};throw Error('unexpected fixture action');};
 const requestGoalDraft=async(turn,current,terminalRequired=false)=>{if(current()){
   await record({type:'fixture_original_goal_draft',turn});
   if(live){const reply=await transport({type:'goal_draft',conversationId,turnId:turn,...(terminalRequired?{terminalRequired:true}:{})});
     draftResults.push({turn,terminalRequired,accepted:reply?.ok===true,error:reply?.data?.error||reply?.error||'',status:reply?.status||0});
     if(reply?.ok)goalDraft=reply.data?.goal||{};
     await chrome.storage.local.set({fixtureDraftResults:draftResults});}
 }};
 ${control}
 ${objective}
 ${recover}
 const authority=Object.freeze({});
 const port=createPlaCosModePort({composerChat,configuration:()=>goalConfig,connected:()=>connected&&conversationId==='${A}',eligible:()=>!new URL(location.href).searchParams.has('temporary-chat'),usable:()=>goalConfig.enabled,phase:()=>'',reason:()=>objectiveError,setMode,saveObjective,peerAuthority:authority,modeSettled:()=>!menuBusy,objectiveSettled:()=>!objectiveBusy,planRequest:(conversationId,action,body)=>ask({...body,type:'pla_plan',conversationId,action})});
 ${single?'globalThis.PLA_COS_MODE_PORT=port;':'installPlaCosPeerPage({port,authority,isAlive:()=>alive});'}
 if(live&&conversationId==='${A}'&&!location.search)void (async()=>{
   for(let attempt=0;attempt<30;attempt++){
     try{const reply=await transport({type:'activity',conversationId});
       if(reply?.ok&&reply.data?.goal){goalConfig=reply.data.goal;connected=true;return;}}
     catch{} await new Promise(r=>setTimeout(r,350));
   }
 })();
})();`;
const html=`<!doctype html><html><head><style>body{margin:0}*,::before,::after{box-sizing:border-box;margin:0;padding:0}.dock{position:fixed;left:18%;right:18%;bottom:24px;display:flex;flex-direction:column}form{display:flex;flex-direction:column;background:white;border:1px solid #ddd;border-radius:26px;padding:12px}textarea{min-height:48px;width:100%}form button{align-self:flex-end}@media(max-width:600px){.dock{left:12px;right:12px}}</style></head><body><div class="dock"><form id="composer"><textarea id="prompt-textarea">原生草稿，不得改变</textarea><button type="submit" data-testid="send-button">Send</button></form></div><script>window.nativeSends=0;document.querySelector('form').addEventListener('submit',e=>{e.preventDefault();window.nativeSends++})</script></body></html>`;
(async()=>{
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'pla-cos-peer-'));let ctx;
 try{
  const pla=path.join(profile,'pla'), cos=single?pla:path.join(profile,'cos');fs.cpSync(path.join(stage,single?'extension':'pla-extension'),pla,{recursive:true});if(!single)fs.mkdirSync(cos);
  const workerFile=path.join(pla,single?'pla-monitor.js':'background.js'), worker=fs.readFileSync(workerFile,'utf8');
  assert.ok(!/workflowHub|modeLeases|modeRequest|helper_result/.test(worker));
  fs.writeFileSync(workerFile,worker.replace('io.pla.browser_companion','io.pla.browser_companion.cos_peer_fixture'));
  let fixtureManifest={manifest_version:3,name:'CoS peer fixture',version:'1.0',permissions:['storage','tabs'],background:{service_worker:'background.js',type:'module'},externally_connectable:{ids:[P.PLA_ID]},content_scripts:[{matches:['https://chatgpt.com/*'],js:['pla-mode-port.js','pla-peer-protocol.js','pla-peer-page.js','fixture.js'],run_at:'document_idle'}]};
  if(livePort!==null){
    if(!single)fs.cpSync(path.join(stage,'cos-extension'),cos,{recursive:true});
    const original=fs.readFileSync(path.join(cos,'background.js'),'utf8');
    const ports=/const PORTS = \[[^\]\r\n]+\];/g;
    assert.equal((original.match(ports)||[]).length,1);
    let fixtureWorker=original.replace(ports,`const PORTS = [${livePort}];`);
    if(planTest){
      const testId=process.env.PLA_COS_TEST_BROWSER_ID;assert.match(testId,/^[a-z0-9]{16,64}$/);
      const generate="browserId = [...globalThis.crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2, '0')).join('');";
      assert.ok(fixtureWorker.includes(generate));fixtureWorker=fixtureWorker.replace(generate,`browserId = ${JSON.stringify(testId)};`);
    }
    fs.writeFileSync(path.join(cos,'background.js'),fixtureWorker);
    // Use the full upstream worker and exact content control functions, but
    // no real ChatGPT recorder, usage probe or MAIN-world instrumentation.
    const full=JSON.parse(fs.readFileSync(path.join(cos,'manifest.json'),'utf8'));
    if(single){
      assert.equal(full.externally_connectable,undefined);
      assert.ok(!full.permissions.includes('cookies')&&!full.host_permissions.includes('https://*/*'));
      assert.ok(!full.content_scripts.flatMap(x=>x.js).some(x=>/peer_|pla-peer|workflow|judge|helper|mode_engine/.test(x)));
      fixtureManifest={...full,content_scripts:full.content_scripts.filter(x=>x.world!=='MAIN'),host_permissions:['http://127.0.0.1/*','https://chatgpt.com/*']};
    }else fixtureManifest={...full,content_scripts:fixtureManifest.content_scripts,host_permissions:['http://127.0.0.1/*','https://chatgpt.com/*'],optional_permissions:[],optional_host_permissions:[]};
    // A restoration attempt by the upstream worker must not activate the real
    // recorder or its page probes in a synthetic document.
    for(const file of ['content.js','usage.js','fiber.js'])fs.writeFileSync(path.join(cos,file),'// deliberately disabled by the isolated test fixture\n');
  }else{
    for(const name of ['pla-mode-port.js','pla-peer-protocol.js','pla-peer-page.js','pla-peer-background.js'])fs.copyFileSync(path.join(stage,'cos-extension',name),path.join(cos,name));
    fs.writeFileSync(path.join(cos,'background.js'),"import './pla-peer-protocol.js';\nimport './pla-peer-background.js';");
  }
  fs.writeFileSync(path.join(cos,single?'content.js':'fixture.js'),fixturePort);
  fs.writeFileSync(path.join(cos,'manifest.json'),JSON.stringify(fixtureManifest));
  ctx=await chromium.launchPersistentContext(profile,{executablePath:chrome,headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps','--no-proxy-server','--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1']});
  const cdp=await ctx.browser().newBrowserCDPSession();
  const pl=await cdp.send('Extensions.loadUnpacked',{path:pla});
  const co=single?pl:await cdp.send('Extensions.loadUnpacked',{path:cos});
  assert.equal(pl.id,P.PLA_ID);
  const waitWorker=async id=>{const prefix='chrome-extension://'+id+'/';let sw=ctx.serviceWorkers().find(w=>w.url().startsWith(prefix));if(!sw)sw=await ctx.waitForEvent('serviceworker',{predicate:w=>w.url().startsWith(prefix)});return sw;};
  const ps=await waitWorker(pl.id),cs=await waitWorker(co.id);
  if(!single)await ps.evaluate(id=>chrome.storage.local.set({plaCosPeerId:id}),co.id);
  if(single){
    assert.equal(ctx.serviceWorkers().filter(w=>w.url().startsWith('chrome-extension://')).length,1);
    const panel=await ctx.newPage();await panel.goto('chrome-extension://'+pl.id+'/panel.html');
    const result=await panel.evaluate(()=>chrome.runtime.sendMessage({op:'snapshot'}));
    assert.ok(result&&typeof result.state==='string'&&result.error!=='unknown_message','PLA monitor namespace must be answered by its own listener: '+JSON.stringify(result));
    await panel.close();
  }
  const page=await ctx.newPage();await page.setViewportSize({width:1125,height:705});
  await ctx.route('https://chatgpt.com/**',r=>r.fulfill({contentType:'text/html; charset=utf-8',body:html}));
  page.on('dialog',d=>d.type()==='prompt'?d.accept('完整目标测试'):d.accept());
  await page.goto('https://chatgpt.com/c/'+A);await page.locator('#pla-companion-entry').waitFor({state:'visible',timeout:10000});
  const ax=await ctx.newCDPSession(page);
  const tree=async()=> (await ax.send('Accessibility.getFullAXTree')).nodes.filter(n=>!n.ignored);
  const radio=async name=>(await tree()).find(n=>n.role?.value==='radio'&&n.name?.value===name);
  const prop=(node,name)=>node?.properties?.find(p=>p.name===name)?.value?.value;
  const checked=async name=>String(prop(await radio(name),'checked'))==='true';
  async function eventually(test,description){const end=Date.now()+12000;while(Date.now()<end){if(await test())return;await page.waitForTimeout(150);}throw Error(description);}
  async function clickNode(node){assert.ok(node?.backendDOMNodeId);const box=(await ax.send('DOM.getBoxModel',{backendNodeId:node.backendDOMNodeId})).model.border;await page.mouse.click((box[0]+box[4])/2,(box[1]+box[5])/2);}
  const calls=()=>cs.evaluate(async()=> (await chrome.storage.local.get({fixtureCalls:[]})).fixtureCalls);
  const revision=single?JSON.parse(fs.readFileSync(path.join(stage,'PLA_COS_BACKEND_STAGE.json'),'utf8')).ui_revision:'';
  const themed=typeof revision==='string'&&revision.startsWith('pla-ui-');
  const visual2=revision==='pla-ui-2';
  const findDialogNode=async (role,name)=>(await tree()).find(n=>n.role?.value===role&&n.name?.value===name);
  async function respondPlaDialog(value, cancel=false){
    if(!themed)return;
    await eventually(async()=> (await tree()).some(n=>n.role?.value==='dialog'),'PLA dialog did not open');
    if(value!=null){
      const field=await findDialogNode('textbox','目标内容');
      await clickNode(field);await page.keyboard.press('Control+a');await page.keyboard.insertText(value);
      if(visual2){await page.keyboard.press('End');await page.keyboard.press('Enter');await page.keyboard.press('Backspace');assert.equal(await page.evaluate(()=>window.nativeSends),0);}
    }
    if(process.env.PLA_UI_SCREENSHOT_DIR&&!cancel&&value!=null){
      await page.screenshot({path:path.join(process.env.PLA_UI_SCREENSHOT_DIR,planTest?'plan-target.png':'goal-target.png')});
    }
    await clickNode(await findDialogNode('button',cancel?'取消':value!=null?'继续':'确认'));
  }
  if(themed&&!planTest){
    const check=await ctx.newPage();await check.goto('chrome-extension://'+pl.id+'/panel.html');
    const accent=()=>check.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue('--accent').trim());
    await check.locator('#theme').selectOption('light');
    await eventually(async()=>await accent()==='#047857','PLA light panel palette');
    if(process.env.PLA_UI_SCREENSHOT_DIR)await check.screenshot({path:path.join(process.env.PLA_UI_SCREENSHOT_DIR,'panel-light.png')});
    await check.locator('#theme').selectOption('dark');
    await eventually(async()=>await accent()==='#6ee7b7','PLA dark panel palette');
    if(visual2){
      await check.setViewportSize({width:320,height:760});
      assert.equal(await check.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'narrow panel overflow');
      assert.equal(await check.evaluate(()=>getComputedStyle(document.documentElement).colorScheme),'dark');
    }
    if(process.env.PLA_UI_SCREENSHOT_DIR)await check.screenshot({path:path.join(process.env.PLA_UI_SCREENSHOT_DIR,'panel-dark.png')});
    await check.goto('chrome-extension://'+pl.id+'/popup.html');
    await eventually(async()=>await accent()==='#6ee7b7','PLA diagnostic palette');
    assert.match(await check.title(),/PLA/);
    if(visual2){
      assert.equal(await check.evaluate(()=>getComputedStyle(document.documentElement).colorScheme),'dark');
      assert.equal(await check.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,'narrow popup overflow');
      assert.doesNotMatch(await check.locator('body').innerText(),/Chat On Steroids|\bCoS\b/);
    }
    if(process.env.PLA_UI_SCREENSHOT_DIR)await check.screenshot({path:path.join(process.env.PLA_UI_SCREENSHOT_DIR,'diagnostic-dark.png')});
    await cs.evaluate(()=>chrome.storage.local.set({theme:'light'}));
    await eventually(async()=>await accent()==='#047857','PLA diagnostic light palette');
    await check.close();await page.bringToFront();
    // Cancellation must be inert: no scheduler or mode write.
    await eventually(async()=>await checked('Chat')&&prop(await radio('Goal'),'disabled')!==true,'Goal controls connected');
    if(visual2){
      await cs.evaluate(()=>chrome.storage.local.set({theme:'system'}));
      await page.evaluate(()=>document.documentElement.classList.add('dark'));
      await eventually(async()=>await page.locator('#pla-companion-entry').getAttribute('data-theme')==='dark','page dark theme');
      await page.evaluate(()=>{document.documentElement.classList.remove('dark');document.documentElement.classList.add('light')});
      await eventually(async()=>await page.locator('#pla-companion-entry').getAttribute('data-theme')==='light','page light theme');
      await cs.evaluate(()=>chrome.storage.local.set({theme:'dark'}));
      await eventually(async()=>await page.locator('#pla-companion-entry').getAttribute('data-theme')==='dark','explicit theme overrides page');
      await cs.evaluate(()=>chrome.storage.local.set({theme:'system'}));
      await eventually(async()=>await page.locator('#pla-companion-entry').getAttribute('data-theme')==='light','system theme restored');
      await page.setViewportSize({width:390,height:780});
      await eventually(async()=>await page.locator('#pla-companion-entry').isVisible()&&await page.evaluate(()=>{const a=document.querySelector('#pla-companion-entry').getBoundingClientRect(),b=document.querySelector('#prompt-textarea').getBoundingClientRect();return a.width>0&&a.left>=0&&a.right<=innerWidth&&a.bottom<=b.top;}),'narrow composer placement');
      if(process.env.PLA_UI_SCREENSHOT_DIR)await page.screenshot({path:path.join(process.env.PLA_UI_SCREENSHOT_DIR,'composer-narrow.png')});
      await page.locator('#prompt-textarea').focus();
      await clickNode(await radio('Goal'));
      await eventually(async()=> (await tree()).some(n=>n.role?.value==='dialog'),'narrow confirmation opens');
      // The native top layer must survive multiple layout polling cycles.
      await page.waitForTimeout(2300);
      assert.ok((await tree()).some(n=>n.role?.value==='dialog'),'dialog was prematurely displaced');
      if(process.env.PLA_UI_SCREENSHOT_DIR)await page.screenshot({path:path.join(process.env.PLA_UI_SCREENSHOT_DIR,'dialog-narrow.png')});
      await respondPlaDialog(null,true);
      assert.equal(await page.evaluate(()=>document.activeElement.id),'prompt-textarea','native editor focus restored');
      assert.equal(await page.locator('#prompt-textarea').inputValue(),'原生草稿，不得改变');
      await page.setViewportSize({width:1125,height:705});
      await eventually(async()=>await page.locator('#pla-companion-entry').isVisible(),'wide composer restored');
    }else{await clickNode(await radio('Goal'));await respondPlaDialog(null,true);}
    assert.equal(await checked('Chat'),true);assert.deepEqual(await calls(),[]);
  }
  if(!single){
    await page.waitForTimeout(1300);
    assert.equal(prop(await radio('Goal'),'disabled'),true,'default deny');
    assert.deepEqual(await calls(),[]);
    await cs.evaluate(()=>chrome.storage.local.set({plaModePeerEnabled:true}));
  }
  await eventually(()=>checked('Chat'),'initial authoritative Chat');
  if(!single){
    const denial=await ps.evaluate(({peer,id})=>chrome.runtime.sendMessage(peer,{protocol:'pla-cos-mode-v1',op:'mode',conversationId:id,mode:'goal'}),{peer:co.id,id:A});
    assert.equal(denial.ok,false,'extension worker without page document must be denied');
  }
  const stageHasPlan=single&&fs.existsSync(path.join(stage,'PLA_COS_BACKEND_STAGE.json'))&&JSON.parse(fs.readFileSync(path.join(stage,'PLA_COS_BACKEND_STAGE.json'),'utf8')).plan===true;
  assert.equal(prop(await radio('Plan'),'disabled')===true,!stageHasPlan);
  if(planTest){
    assert.ok(stageHasPlan&&livePort);
    page.on('pageerror',err=>console.error('Fixture page error',err.message));
    await eventually(async()=>await checked('Chat')&&prop(await radio('Plan'),'disabled')!==true,'Plan controls connected');
    await clickNode(await radio('Plan'));
    await respondPlaDialog('完整目标测试');await respondPlaDialog(null);
    try { await eventually(async()=> (await calls()).some(x=>x.type==='pla_plan'&&x.action==='commit'),'Plan confirmation did not invoke original queue admission'); }
    catch(error){console.error('Plan diagnostic',JSON.stringify(await calls()),JSON.stringify((await tree()).map(n=>n.name?.value).filter(x=>x&&/CoS|Plan/.test(x))));throw error;}
    await eventually(async()=> prop(await radio('Plan'),'disabled')!==true,'Plan admission not confirmed');
    await clickNode(await radio('Plan'));await respondPlaDialog(null);
    await eventually(async()=> (await calls()).some(x=>x.type==='pla_plan'&&x.action==='cancel_queue'),'Plan queue cancellation not requested');
    await eventually(async()=> prop(await radio('Plan'),'disabled')!==true,'Plan cancellation not confirmed');
    assert.equal(await page.locator('textarea').inputValue(),'原生草稿，不得改变');
    assert.equal(await page.evaluate(()=>window.nativeSends),0);
    console.log('BROWSER_PLAN_PREVIEW_CONFIRM_CANCEL_PASS');
    return;
  }
  await clickNode(await radio('Goal'));await respondPlaDialog(null);await eventually(()=>checked('Goal'),'Goal not confirmed');
  assert.equal((await tree()).some(n=>String(n.name?.value||'').includes('CoS 未确认模式变更')),false);
  assert.equal((await calls()).length,1);
  const edit=(await tree()).find(n=>n.role?.value==='button'&&n.name?.value==='设置目标并启动');await clickNode(edit);await respondPlaDialog('完整目标测试');await respondPlaDialog(null);
  await eventually(async()=> (await calls()).length>=(livePort!==null?4:3),'objective and original draft request');
  await eventually(async()=>prop(await radio('Loop'),'disabled')!==true,'objective action confirmed');
  let draftResults=[];
  if(livePort!==null){
    await eventually(async()=>{draftResults=await cs.evaluate(async()=> (await chrome.storage.local.get({fixtureDraftResults:[]})).fixtureDraftResults);return draftResults.length===2;},'both provisional and durable goal requests');
    assert.match(draftResults[0].turn,/^objective-/);
    assert.equal(draftResults[0].error,'chat_still_working');
    assert.equal(draftResults[0].accepted,false);
    assert.equal(draftResults[1].turn,'pla-fixture-completed-turn');
    assert.equal(draftResults[1].terminalRequired,true);
    assert.equal(draftResults[1].accepted,true,'actual CoS durable draft confirmation: '+JSON.stringify(draftResults));
  }
  await clickNode(await radio('Loop'));await respondPlaDialog(null);await eventually(()=>checked('Loop'),'Loop not confirmed');
  const stop=(await tree()).find(n=>n.role?.value==='button'&&n.name?.value==='停止续发');await clickNode(stop);
  await eventually(()=>checked('Chat'),'stop not confirmed');
  const log=await calls();
  assert.deepEqual(log.map(x=>x.type),['settings_set','goal_objective','fixture_original_goal_draft',...(livePort!==null?['fixture_original_goal_draft']:[]),'settings_set','settings_set']);
  assert.equal(log[0].goal,true);assert.equal(log[1].text,'完整目标测试');assert.equal(log.at(-2).loop,true);assert.equal(log.at(-1).loop,false);
  assert.equal(await page.locator('textarea').inputValue(),'原生草稿，不得改变');assert.equal(await page.evaluate(()=>window.nativeSends),0);
  if(!single){
    await cs.evaluate(()=>chrome.storage.local.set({plaModePeerEnabled:false}));
    await eventually(async()=>prop(await radio('Goal'),'disabled')===true,'revocation must disable control');
    await cs.evaluate(()=>chrome.storage.local.set({plaModePeerEnabled:true}));
    await eventually(()=>checked('Chat'),'explicit re-enable');
  }
  await page.goto('https://chatgpt.com/c/'+B);await page.locator('#pla-companion-entry').waitFor({state:'visible'});
  await eventually(async()=>prop(await radio('Goal'),'disabled')===true,'offline chat controls must be disabled');
  assert.deepEqual(await calls(),log);
  await page.goto('https://chatgpt.com/c/'+A+'?temporary-chat=true');await page.waitForTimeout(1500);
  assert.equal(await page.locator('#pla-companion-entry').isVisible(),false);
  console.log(JSON.stringify({realChromium:true,twoExtensions:!single,externalPeer:!single,monitorNamespace:single,actualBackendBridge:livePort!==null,defaultDenied:!single,noDocumentDenied:!single,revocation:!single,originalCosModeFunctions:true,goal:true,loop:true,stop:true,objective:true,planAvailable:stageHasPlan,unmatchedDisabled:true,helperHidden:true,nativeSends:0,requests:log.length,draftResults,production:false},null,2));
 }finally{await ctx?.close();fs.rmSync(profile,{recursive:true,force:true,maxRetries:3,retryDelay:300});}
})().catch(e=>{console.error(e);process.exitCode=1;});
