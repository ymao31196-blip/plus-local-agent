// Real Chromium UI + original CoS UI-control functions, with a synthetic
// transport. No real account, CoS service, or production Native Host is used.
const assert=require('node:assert/strict');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const source=process.env.PLA_COS_STAGE, view=process.env.PLA_COS_VIEW;
if(!source||!view)throw new Error('Set PLA_COS_STAGE and PLA_COS_VIEW');
const chrome=process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const A='11111111-1111-4111-8111-111111111111',B='22222222-2222-4222-8222-222222222222';
const upstream=fs.readFileSync(path.join(source,'extension','content.js'),'utf8');
function section(start,end){const a=upstream.indexOf(start),b=upstream.indexOf(end,a+start.length);assert.ok(a>=0&&b>a);return upstream.slice(a,b);}
const control=section('  async function setSetting(key, on) {','  // PLA presentation port;');
const objective=section('  async function saveObjective(text, mode) {','  /**\n   * Writes and sends the first message');
const fixturePort=`(()=>{
 let menuBusy=false, context=null, conversationId=location.pathname.split('/').at(-1);
 let goalConfig={enabled:false,own:true,mode:'goal',objective:''};
 let objectiveBusy=false,objectiveError='',menuEditing=false,menuDraft='',generating=false,goalBusy=false,nativeBusy=false,job=null,goalTurnId=null,goalRetries=0,alive=true,epoch=1;
 const calls=[];
 const renderMenu=()=>{},renderControl=()=>{},pullActivity=()=>{},injectStage=()=>{},setGoalPhase=()=>{},goalIdled=()=>{};
 const readContext=x=>x, CLF_DOM={generating:()=>false};
 const composerChat=()=>location.pathname.split('/').at(-1)===conversationId?{state:'chat',id:conversationId}:{state:'moving',id:''};
 const record=async message=>{calls.push(JSON.parse(JSON.stringify(message)));await chrome.storage.local.set({fixtureCalls:calls});};
 const ask=async message=>{await record(message);if(message.type==='settings_set'){const mode='loop' in message?'loop':'goal';return {ok:true,data:{goal:{enabled:message[mode],mode,own:true}}};} if(message.type==='goal_objective')return {ok:true,data:{enabled:true,mode:message.mode,objective:message.text}};throw Error('unexpected fixture action');};
 const requestGoalDraft=async(turn,current)=>{if(current())await record({type:'fixture_original_goal_draft',turn});};
 ${control}
 ${objective}
 globalThis.PLA_COS_MODE_PORT=createPlaCosModePort({composerChat,configuration:()=>goalConfig,connected:()=>conversationId==='${A}',eligible:()=>!new URL(location.href).searchParams.has('temporary-chat'),usable:()=>goalConfig.enabled,phase:()=>'',reason:()=>objectiveError,setMode,saveObjective});
})();`;
const html=`<!doctype html><html><head><style>body{margin:0}*,::before,::after{box-sizing:border-box;margin:0;padding:0}.dock{position:fixed;left:18%;right:18%;bottom:24px;display:flex;flex-direction:column}form{display:flex;flex-direction:column;background:white;border:1px solid #ddd;border-radius:26px;padding:12px}textarea{min-height:48px;width:100%}form button{align-self:flex-end}</style></head><body><div class="dock"><form id="composer"><textarea id="prompt-textarea">原生草稿，不得改变</textarea><button type="submit" data-testid="send-button">Send</button></form></div><script>window.nativeSends=0;document.querySelector('form').addEventListener('submit',e=>{e.preventDefault();window.nativeSends++})</script></body></html>`;
(async()=>{
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'pla-cos-view-'));let ctx;
 try{
  const dir=path.join(profile,'fixture');fs.cpSync(view,dir,{recursive:true});
  const manifest=JSON.parse(fs.readFileSync(path.join(dir,'manifest.json'),'utf8'));
  assert.ok(!manifest.content_scripts.some(x=>x.world==='MAIN'));
  assert.ok(!manifest.content_scripts.flatMap(x=>x.js).some(x=>/workflow|judge|helper|mode_engine/.test(x)));
  const workerFile=path.join(dir,'background.js'), worker=fs.readFileSync(workerFile,'utf8');
  assert.ok(!/workflowHub|modeLeases|modeRequest|helper_result/.test(worker));
  fs.writeFileSync(workerFile,worker.replace('io.pla.browser_companion','io.pla.browser_companion.cos_view_fixture'));
  fs.writeFileSync(path.join(dir,'fixture-cos.js'),fixturePort);
  const bundle=manifest.content_scripts[0].js;bundle.splice(bundle.indexOf('mode_view.js'),0,'fixture-cos.js');
  fs.writeFileSync(path.join(dir,'manifest.json'),JSON.stringify(manifest));
  ctx=await chromium.launchPersistentContext(profile,{executablePath:chrome,headless:true,ignoreDefaultArgs:['--disable-extensions'],args:['--enable-unsafe-extension-debugging','--disable-default-apps']});
  const cdp=await ctx.browser().newBrowserCDPSession();
  await cdp.send('Extensions.loadUnpacked',{path:dir});
  const sw=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker');
  const page=await ctx.newPage();await page.setViewportSize({width:1125,height:705});
  await page.route('https://chatgpt.com/**',route=>route.fulfill({contentType:'text/html; charset=utf-8',body:html}));
  page.on('dialog',d=>d.type()==='prompt'?d.accept('完整目标测试'):d.accept());
  await page.goto('https://chatgpt.com/c/'+A);await page.locator('#pla-companion-entry').waitFor({state:'visible',timeout:10000});
  const ax=await ctx.newCDPSession(page);
  const tree=async()=> (await ax.send('Accessibility.getFullAXTree')).nodes.filter(n=>!n.ignored);
  const radio=async name=>(await tree()).find(n=>n.role?.value==='radio'&&n.name?.value===name);
  const prop=(node,name)=>node?.properties?.find(p=>p.name===name)?.value?.value;
  const checked=async name=>String(prop(await radio(name),'checked'))==='true';
  async function eventually(test,description){const end=Date.now()+8000;while(Date.now()<end){if(await test())return;await page.waitForTimeout(150);}throw Error(description);}
  async function clickNode(node){assert.ok(node?.backendDOMNodeId);const box=(await ax.send('DOM.getBoxModel',{backendNodeId:node.backendDOMNodeId})).model.border;await page.mouse.click((box[0]+box[4])/2,(box[1]+box[5])/2);}
  const calls=()=>sw.evaluate(async()=> (await chrome.storage.local.get({fixtureCalls:[]})).fixtureCalls);
  await eventually(()=>checked('Chat'),'initial authoritative Chat');
  assert.equal(prop(await radio('Plan'),'disabled'),true);
  await clickNode(await radio('Goal'));await eventually(()=>checked('Goal'),'Goal not confirmed');
  assert.equal((await calls()).length,1);
  const edit=(await tree()).find(n=>n.role?.value==='button'&&n.name?.value==='设置目标并启动');await clickNode(edit);
  await eventually(async()=> (await calls()).length===3,'objective and original draft request');
  await clickNode(await radio('Loop'));await eventually(()=>checked('Loop'),'Loop not confirmed');
  const stop=(await tree()).find(n=>n.role?.value==='button'&&n.name?.value==='停止续发');await clickNode(stop);
  await eventually(()=>checked('Chat'),'stop not confirmed');
  const log=await calls();assert.equal(log.length,5);
  assert.deepEqual(log.map(x=>x.type),['settings_set','goal_objective','fixture_original_goal_draft','settings_set','settings_set']);
  assert.equal(log[0].goal,true);assert.equal(log[1].text,'完整目标测试');assert.equal(log[3].loop,true);assert.equal(log[4].loop,false);
  assert.equal(await page.locator('textarea').inputValue(),'原生草稿，不得改变');assert.equal(await page.evaluate(()=>window.nativeSends),0);
  assert.equal(await page.locator('#pla-companion-entry').getAttribute('data-placement'),'integrated');
  await page.goto('https://chatgpt.com/c/'+B);await page.locator('#pla-companion-entry').waitFor({state:'visible'});
  await eventually(async()=>prop(await radio('Goal'),'disabled')===true,'offline chat controls must be disabled');
  assert.deepEqual(await calls(),log);
  await page.goto('https://chatgpt.com/c/'+A+'?temporary-chat=true');await page.waitForTimeout(1500);
  assert.equal(await page.locator('#pla-companion-entry').isVisible(),false);
  console.log(JSON.stringify({realChromium:true,originalCosModeFunctions:true,originalPlaLayout:true,goal:true,loop:true,stop:true,objective:true,planUnavailable:true,unmatchedDisabled:true,helperHidden:true,nativeSends:0,requests:log.length,production:false},null,2));
 }finally{await ctx?.close();fs.rmSync(profile,{recursive:true,force:true,maxRetries:3,retryDelay:300});}
})().catch(e=>{console.error(e);process.exitCode=1;});
