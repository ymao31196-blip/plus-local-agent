// No live account or network. Exercise the actual staged reader and renderer.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {chromium} = require('../../.provider_envs/browser/node_modules/playwright');
const stage = process.argv[2];
if (!stage) throw Error('Pass staged resource directory');
const load = name => fs.readFileSync(path.join(stage,'extension',name),'utf8');
const fiber = load('fiber.js'), original = load('content.js');
const A='11111111-1111-4111-8111-111111111111', B='22222222-2222-4222-8222-222222222222';
const PLA='asdk_app_6ac9118036f4819196b7908f6809c9fc', COS='asdk_app_6b0943e0a6b08191bbe28882de74e66a';
const window={postMessage(){},addEventListener(){},removeEventListener(){}};
const ctx=vm.createContext({window,console});
assert.ok(fiber.trimEnd().endsWith('})();'));
vm.runInContext(fiber.trimEnd().slice(0,-5)+'globalThis.reader={callsOf,viewCallsOf,plaDisplaySource};})();',ctx);
const {callsOf,viewCallsOf,plaDisplaySource}=ctx.reader;
const ask=(id,app,tool='exec_command')=>({id,author:{role:'assistant'},recipient:'api_tool.call_tool',create_time:1234567890,metadata:{request_id:'req-'+id},content:{text:JSON.stringify({path:'/'+app+'/link_test/'+tool,args:{secret:'DO_NOT_EXPOSE'}})}});
const reply=(id,parent,app,appId,tool='exec_command')=>({id,author:{role:'tool',name:'api_tool.call_tool'},recipient:'all',metadata:{parent_id:parent,request_id:'req-'+parent,invoked_resource:{app_name:app,resource_uri:'/'+appId+'/link_test/'+tool}},content:{text:'RESULT_DO_NOT_EXPOSE'}});
const p=ask('p','PLA-TEST','capability_invoke'), c=ask('c','Chat On Steroids Core'), unrelated=ask('x','Other App');
const messages=[p,c,unrelated,reply('r','p','PLA-TEST',PLA,'capability_invoke')];
const project=m=>JSON.parse(JSON.stringify(callsOf(m,new Map(),true)));
const calls=project(messages);
assert.deepEqual(calls.map(x=>[x.source,x.tool,x.answered]),[['pla','capability_invoke',true],['cos','exec_command',false]]);
assert.deepEqual(Array.from(callsOf(messages,new Map()),x=>x.tool),['exec_command']);
assert.equal(JSON.stringify(calls).includes('DO_NOT_EXPOSE'),false);
assert.equal(project([p,p]).length,0);
assert.equal(project([p,reply('wrong','p','Chat On Steroids Core',COS,'capability_invoke')])[0].answered,false);
assert.equal(project([p,reply('wrong','p','PLA-TEST',PLA,'other_tool')])[0].answered,false);
assert.equal(project([p,reply('wrong','p','PLA-TEST',PLA,'capability_invoke')].map((m,i)=>i?({...m,metadata:{...m.metadata,request_id:'wrong'}}):m))[0].answered,false);
assert.equal(project([p,ask('p2','PLA-TEST','capability_invoke')]).length,2);
assert.equal(project([p,reply('r','p','PLA-TEST',PLA,'capability_invoke')]).length,1);
assert.equal(plaDisplaySource('PLA-TEST','/'+COS+'/link_test/tool'),null);
assert.equal(plaDisplaySource('unrelated','/'+COS+'/link_test/tool'),'cos');
assert.equal(plaDisplaySource('Chat_On_Steroids_Plugins'),'cos');
const item=(callId,server,completed)=>({type:'mcp-tool-call',callId,invocation:{server,tool:'exec_command',args:{secret:'DO_NOT_EXPOSE'}},completed});
const typed={status:'complete',items:[{type:'chatgpt-reasoning-group',items:[item('t1','PLA-TEST',true),item('t2','Chat_On_Steroids_Core',false),item('t3','Other',true)]}]};
assert.deepEqual(Array.from(viewCallsOf(null,true,typed),x=>[x.source,x.answered]),[['pla',true],['cos',false]]);
assert.equal(viewCallsOf(null,true,{items:[item('dup','PLA-TEST',true),item('dup','Chat_On_Steroids_Core',true)]}).length,0);
console.log('PASS original Fiber dual-source reading, deterministic result association, duplicates, privacy, original mode-reader isolation');

function section(start,end) {
  const a=original.indexOf(start),b=original.indexOf(end,a+start.length);
  assert.ok(a>=0&&b>a,'missing '+start+' / '+end); return original.slice(a,b);
}
const activity=fs.readFileSync(path.join(__dirname,'pla_tool_activity.js'),'utf8').trim();
assert.ok(original.includes(activity),'staged view differs from tested implementation');
const renderer=section('  function streamRow(entry, expandedTools) {',"  /** The app's own reload/reopen notices");
const icons=section('  const TOOL_ICON_PATHS = {','  // ----------------------------------------------------------- fiber evidence');
const details=section('  function streamToolDetails(entry) {','  const detailKey =');
const harness='(()=>{'+
  'const location={origin:"https://chatgpt.com",search:"",hash:""};'+
  'let alive=true,conversationId='+JSON.stringify(A)+',route=conversationId,fiberPresent=true,fiberAsking=false,epoch=1,turns=[];'+
  'const FIBER_MAX_CALLS=200,TOOL_NAME=/^[a-z0-9_.-]{1,64}$/i,CLF_DOM={conversationId:()=>route,presentationTurns:()=>turns},fiberTurnFor=t=>t.evidence;'+
  'const presentationScrollActive=()=>false,desktopDecisionChat=()=>false,t=(k,f,...x)=>f.replace("$1",x[0]),tn=(k,n,s,p)=>(n===1?s:p).replace("$1",n);'+
  'const SHOW_TIMES=false,clockText=()=>"",browserRepairRow=()=>false,detailCacheGet=()=>null,detailKey=()=>"",renderRecordedDetail=()=>{},requestRecordedDetail=()=>{},setAttr=(n,k,v)=>n.setAttribute(k,v);'+
  icons+details+renderer+activity+
  'window.fixture={paint:paintPlaToolActivity,setRoute:x=>route=x,setTurns:x=>turns=x.map(t=>({role:"assistant",node:document.getElementById(t.node),evidence:{conversationId:t.conversationId,conversationConflict:t.conflict,displayCalls:readPlaDisplayCalls(t.calls)}})),read:readPlaDisplayCalls};})();';

(async()=>{
 const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1','--disable-background-networking']});
 try {
  const page=await browser.newPage({viewport:{width:900,height:720}});
  await page.route('**/*',route=>route.abort());
  await page.setContent('<main style="max-width:740px;margin:auto"><section id="answer">Original answer</section><section id="second">Second answer</section><section id="shell" data-turn-key="shell"><div data-content-search-unit-key="shell:user">Question</div><div>Shell answer</div></section><form><textarea id="draft">Preserved native draft</textarea><button>Send</button></form></main><script>window.nativeSends=0;document.querySelector("form").addEventListener("submit",e=>{e.preventDefault();window.nativeSends++});</script>');
  await page.addStyleTag({content:load('overlay.css')});
  await page.addScriptTag({content:harness});
  await page.locator('#draft').focus();
  const paint=async (entries,route=A)=>page.evaluate(({entries,route})=>{fixture.setRoute(route);fixture.setTurns(entries);fixture.paint();},{entries,route});
  const turn=(node,calls,conversationId=A,conflict=false)=>({node,calls,conversationId,conflict});
  await paint([turn('answer',calls)]);
  const root=page.locator('.pla-tool-activity');
  assert.equal(await root.count(),1);
  assert.match(await root.locator('.pla-tool-activity-label').textContent(),/PLA 1.*CoS 1/);
  assert.equal(await root.locator('.clf-stream-tool-disclosure').count(),2);
  assert.equal(await page.evaluate(()=>document.activeElement.id),'draft');
  assert.equal(await page.locator('#draft').inputValue(),'Preserved native draft');
  assert.equal(await page.evaluate(()=>nativeSends),0);
  await root.locator('.clf-stream-group-head').click();
  const pRow=root.locator('.clf-stream-tool-disclosure').first();
  await pRow.locator('summary').click();
  assert.match(await pRow.innerText(),/capability_invoke/);
  assert.match(await root.innerText(),/exec_command/);
  await paint([turn('answer',[calls[0],{...calls[1],answered:true}])]);
  assert.equal(await pRow.evaluate(n=>n.open),true);
  assert.equal(await root.locator('.clf-stream-tool-group').evaluate(n=>n.open),true);
  for (const [theme,background,foreground] of [
    ['light','rgb(255, 255, 255)','rgb(31, 41, 55)'],
    ['dark','rgb(31, 41, 55)','rgb(243, 244, 246)']
  ]) {
    await page.evaluate(theme=>document.documentElement.setAttribute('data-pla-ui-theme',theme),theme);
    assert.deepEqual(await root.evaluate(n=>{const s=getComputedStyle(n);return [s.backgroundColor,s.color];}),[background,foreground]);
  }
  for(const width of [390,320]){
   await page.setViewportSize({width,height:720});
   await page.evaluate(()=>document.documentElement.classList.add('dark'));
   assert.equal(await root.evaluate(n=>{const r=n.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth;}),true);
  }
  assert.equal(await page.locator('#answer').textContent(),'Original answer');
  await paint([turn('answer',calls),turn('second',calls)]);
  assert.equal(await root.count(),0);
  await paint([turn('answer',calls,B),turn('second',calls,A,true)]);
  assert.equal(await root.count(),0);
  await paint([turn('shell',calls)]);
  assert.equal(await root.count(),1);
  assert.equal(await root.evaluate(n=>n.previousElementSibling.getAttribute('data-content-search-unit-key')),'shell:user');
  await paint([turn('shell',calls)],B);
  assert.equal(await root.count(),0);
  assert.equal(await page.locator('#draft').inputValue(),'Preserved native draft');
  assert.equal(await page.evaluate(()=>nativeSends),0);
  console.log('PASS original group/disclosure rendering, per-turn ownership, poll persistence, shell placement, light/dark PLA palettes, narrow viewport, native draft and no send');
 } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
