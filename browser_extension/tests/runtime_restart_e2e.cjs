// Destructive operations are confined to test-owned child processes and a uniquely named registry key.
const assert = require("node:assert/strict");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path"), net=require("node:net");
const {spawn,execFileSync}=require("node:child_process");
const {chromium}=require("../../.provider_envs/browser/node_modules/playwright");
const root=path.resolve(__dirname,"../..");
const python=process.env.PLA_E2E_PYTHON || path.join(root,".desktop-build/venv/Scripts/python.exe");
const chrome=process.env.PLA_E2E_CHROME || "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const ID="idkmjhpfmbbhkopfhijahbigpdbfacea";
const report={};
const layoutOnly=process.argv.includes('--layout-only');
const widgetPairing=process.argv.includes('--widget-pairing');
const modeOnly=process.argv.includes('--modes');
if(modeOnly){require('./window_workflow_e2e.cjs');return;}
const pairOnly=process.argv.includes('--active-pairing');
const modePackageSmoke=process.argv.includes('--mode-package-smoke');
const uiCandidate=process.argv.includes('--ui-candidate');
const A="11111111-1111-4111-8111-111111111111", B="22222222-2222-4222-8222-222222222222";
const B_SESSION="isolated-session-b-not-the-web-route";
const digest=x=>require("node:crypto").createHash("sha256").update("openai-session-v1:"+x).digest("hex");
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const run=(exe,args,options={})=>execFileSync(exe,args,{encoding:"utf8",timeout:25000,windowsHide:true,...options}).trim();
async function freePort(){const s=net.createServer();await new Promise(r=>s.listen(0,"127.0.0.1",r));const p=s.address().port;await new Promise(r=>s.close(r));return p;}
(async()=>{
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),"pla-browser-isolation-"));
 const suffix=path.basename(tmp).split("-").pop().toLowerCase().replace(/[^a-z0-9]/g,"");
 const name="io.pla.browser_companion.test_"+suffix;
 const key="HKCU\\Software\\Google\\Chrome\\NativeMessagingHosts\\"+name;
 const edgeKey="HKCU\\Software\\Microsoft\\Edge\\NativeMessagingHosts\\"+name;
 let keys=[],ctx,proc=null,logFd,port;
 const data=path.join(tmp,"data"),state=path.join(data,"state"),workspace=path.join(data,"workspace");
 const profile=path.join(tmp,"profile"),extension=path.join(tmp,"extension"),hostDir=path.join(tmp,"host");
 const endpoint=()=> "http://127.0.0.1:"+port+"/mcp";
 const receipt=(op,session=A)=>JSON.parse(run(python,[path.join(__dirname,"isolation_mcp.py"),endpoint(),op,session]));
 const stop=async()=>{
   if(!proc || proc.exitCode!==null)return;
   const child=proc;
   // Only the exact test-owned Python launcher and descendants are terminated.
   run("taskkill.exe",["/PID",String(child.pid),"/T","/F"]);
   for(let i=0;i<50 && child.exitCode===null;i++)await wait(100);
   assert.notEqual(child.exitCode,null,"isolated Runtime did not exit");
   proc=null;
 };
 try{
   fs.mkdirSync(state,{recursive:true});fs.mkdirSync(workspace,{recursive:true});
   fs.writeFileSync(path.join(workspace,"wait.py"),"import time\nfrom pathlib import Path\nwith Path('runs.txt').open('a') as f: f.write('started\\n')\ntime.sleep(45)\n");
   const candidateResources=path.join(root,"desktop/src-tauri/resources");
   const candidateMode=path.join(candidateResources,"mode-engine");
   if(uiCandidate)assert.match(JSON.parse(fs.readFileSync(path.join(candidateMode,"PLA_COS_BACKEND_STAGE.json"),"utf8")).ui_revision,/^pla-ui-/);
   fs.cpSync(uiCandidate?path.join(candidateMode,"extension"):path.join(root,"browser_extension/dist/extension"),extension,{recursive:true});
   const monitor=path.join(extension,uiCandidate?"pla-monitor.js":"background.js");
   const monitorSource=fs.readFileSync(monitor,"utf8");
   assert.ok(monitorSource.includes('const HOST = "io.pla.browser_companion";'));
   fs.writeFileSync(monitor,monitorSource.replace('const HOST = "io.pla.browser_companion";','const HOST = "'+name+'";'));
   if(uiCandidate){
     // Test the independent PLA native monitor without touching the installed
     // production mode listener/profile. Mode transport has its own E2E fixture.
     const worker=path.join(extension,"background.js"),source=fs.readFileSync(worker,"utf8"),ports=/const PORTS = \[[^\]\r\n]+\];/g;
     assert.equal((source.match(ports)||[]).length,1);
     fs.writeFileSync(worker,source.replace(ports,"const PORTS = [0];"));
   }
   fs.cpSync(path.join(root,"browser_extension/dist/native/pla-browser-host"),hostDir,{recursive:true});
   port=await freePort();
   assert.notEqual(port,18766);
   const baseExe=uiCandidate?path.join(candidateResources,"runtime/pla-runtime.exe"):modePackageSmoke?path.join(root,"browser_extension/dist/runtime/pla-runtime/pla-runtime.exe"):run(python,["-c","import sys; print(sys._base_executable)"]);
   const base=path.dirname(baseExe);
   const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>! /^(PLA_|AGENT_|PYTHONPATH$)/i.test(k)));
   const pathKey=Object.keys(env).find(k=>k.toLowerCase()==="path")||"PATH";
   env[pathKey]=path.join(base,"Library/bin")+";"+base+";"+env[pathKey];
   Object.assign(env,{PLA_DATA_ROOT:data,AGENT_PLA_ROOT:data,AGENT_WORKSPACE:workspace,
      AGENT_WORKSPACES_CONFIG:path.join(data,"config","workspaces.local.yaml"),
      AGENT_TASK_DB:path.join(state,"tasks.sqlite3"),PLA_EVENT_DB:path.join(state,"events.sqlite3"),
      PLA_HOOK_DB:path.join(state,"hooks.sqlite3"),PLA_GATE_DB:path.join(state,"gates.sqlite3"),
      AGENT_TRANSACTION_DB:path.join(state,"transactions.sqlite3"),
      PLA_RESOURCE_ROOT:uiCandidate?candidateResources:root,PLA_RUNTIME_PORT:String(port),PLA_EXTERNAL_PROVIDERS:"",
      PLA_EXTERNAL_OBSERVERS:"",PLA_COMPUTER_USE_INDICATOR:"0",PLA_PROGRAM_PERMISSIONS_FILE:path.join(data,"permissions.json"),
      PLA_BROWSER_PAIRING_WIDGET:widgetPairing?"1":"0"});
   const start=async()=>{
     logFd=fs.openSync(path.join(tmp,"runtime.log"),"a");
     proc=spawn(modePackageSmoke||uiCandidate?baseExe:python,[modePackageSmoke||uiCandidate?"runtime":path.join(root,"src/server.py"),"--http","--host","127.0.0.1","--port",String(port)],{cwd:data,env,stdio:["ignore",logFd,logFd],windowsHide:true});
     fs.closeSync(logFd);logFd=null;
     for(let i=0;i<80;i++){
       if(proc.exitCode!==null)throw Error("isolated Runtime exited: "+fs.readFileSync(path.join(tmp,"runtime.log"),"utf8").slice(-2500));
       const ready=await new Promise(r=>{const s=net.connect(port,"127.0.0.1");s.on("connect",()=>{s.destroy();r(true)});s.on("error",()=>r(false));});
       if(ready){receipt("ping");return;}
       await wait(250);
     }
     throw Error("isolated Runtime did not listen");
   };
   await start();
   const hostExe=path.join(hostDir,"pla-browser-host.exe");
   fs.writeFileSync(path.join(hostDir,"host-config.json"),JSON.stringify({data_root:data,runtime_exe:baseExe,port,device:"PLA isolated E2E",device_id:"f".repeat(32)}));
   if(modePackageSmoke){
     const turn=require('node:crypto').randomBytes(32).toString('hex');
     const result=JSON.parse(run(python,[path.join(__dirname,'isolation_mcp.py'),endpoint(),'mode_report',A,turn,'goal','complete','[]']));assert.equal(result.recorded,true);
     const body=Buffer.from(JSON.stringify({protocol:1,op:'snapshot',conversation:{route:digest(A),turn:require('node:crypto').createHash('sha256').update(turn).digest('hex')}}));
     const header=Buffer.alloc(4);header.writeUInt32LE(body.length);
     const response=require('node:child_process').spawnSync(hostExe,['chrome-extension://'+ID+'/'],{input:Buffer.concat([header,body]),windowsHide:true,timeout:15000});
     assert.equal(response.status,0);const snapshot=JSON.parse(response.stdout.subarray(4,4+response.stdout.readUInt32LE()));
     assert.equal(snapshot.scope,'conversation');assert.equal(snapshot.mode.available,true);assert.equal(snapshot.mode.report.decision,'complete');assert.equal(snapshot.mode.pending_tools,false);report.packagedModeProjection=true;return;
   }
   const hostManifest=path.join(tmp,"native-host.json");
   fs.writeFileSync(hostManifest,JSON.stringify({name,description:"PLA isolated E2E",path:hostExe,type:"stdio",allowed_origins:["chrome-extension://"+ID+"/"]}));
   for(const k of [key,edgeKey]){run("reg.exe",["add",k,"/ve","/t","REG_SZ","/d",hostManifest,"/f"]);keys.push(k);}
   // Wrong origin must not return any metadata.
   const bad= require("node:child_process").spawnSync(hostExe,["chrome-extension://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/"],{input:Buffer.alloc(0),windowsHide:true});
   assert.equal(bad.status,2);assert.equal(bad.stdout.length,0);report.wrongOriginRejected=true;
   ctx=await chromium.launchPersistentContext(profile,{executablePath:chrome,headless:true,ignoreDefaultArgs:["--disable-extensions"],args:["--enable-unsafe-extension-debugging","--disable-default-apps",...(uiCandidate?["--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1"]:[])]});
   const cdp=await ctx.browser().newBrowserCDPSession();
   assert.equal((await cdp.send("Extensions.loadUnpacked",{path:extension})).id,ID);
   const panel=await ctx.newPage();
   await panel.goto("chrome-extension://"+ID+"/panel.html");
   await panel.locator("#scope-select").selectOption("global");
   await panel.locator("#connection[data-state=connected]").waitFor({timeout:18000});
   report.isolatedNativeConnected=true;
   if(uiCandidate){
     const first=receipt("completed");
     await panel.locator("#tasks .item").filter({hasText:"任务 "+first.task_id.slice(0,10)}).locator(".completed").waitFor({timeout:15000});
     report.uiCandidateNativeTaskObserved=true;
     assert.match(await panel.title(),/PLA/);
     await panel.locator("#theme").selectOption("dark");
     assert.equal(await panel.evaluate(()=>getComputedStyle(document.documentElement).getPropertyValue("--accent").trim()),"#6ee7b7");
     report.uiCandidateDarkNativeConnected=true;
     return;
   }
   if(modeOnly||pairOnly){
     const first=receipt("completed");
     await panel.locator("#tasks .item").filter({hasText:"任务 "+first.task_id.slice(0,10)}).locator(".completed").waitFor({timeout:15000});
     const reportMode=(session,turn,mode,decision,steps=[])=>JSON.parse(run(python,[path.join(__dirname,"isolation_mcp.py"),endpoint(),"mode_report",session,turn,mode,decision,JSON.stringify(steps)]));
     await require('./mode_fixture_e2e.cjs')({ctx,A,B,report,reportMode,pairOnly});return;
   }
   // The isolated browser receives synthetic HTML only; no real ChatGPT login or page data.
   const chat=await ctx.newPage();
   await chat.setViewportSize({width:1600,height:800});
   await chat.route("https://chatgpt.com/**",route=>route.fulfill({contentType:"text/html",body:'<html><body><div class="dock" style="position:fixed;left:20%;right:20%;bottom:30px;display:flex;flex-direction:column"><form style="margin:0;padding:12px;border:1px solid #dce0e7;border-radius:18px;background:white"><div id="attachments" style="display:flex;gap:8px"></div><div data-testid="composer" style="width:67%"><div id="prompt-textarea" contenteditable="true" style="height:42px;outline:none" role="textbox" aria-label="Test input"></div></div><button type="button">Send</button></form></div></body></html>'}));
   await chat.goto("https://chatgpt.com/c/"+A);
   const ax=await ctx.newCDPSession(chat);
   const entry=chat.locator("#pla-companion-entry");
   const inlineText=async()=>{
     const tree=await ax.send("Accessibility.getFullAXTree");
     return tree.nodes.find(n=>!n.ignored&&n.role?.value==="button"&&n.name?.value?.startsWith("PLA "))?.name?.value||"";
   };
   const seeInline=async(predicate,what)=>{
     await chat.bringToFront();await entry.waitFor({timeout:12000});
     let text="";for(let i=0;i<60;i++){text=await inlineText();if(predicate(text))return text;await wait(250);}
     throw Error("Inline did not show "+what+":"+text);
   };
   await seeInline(t=>t.includes("在线"),"connected");
   report.inlineConnected=true;
   const dockGeometry=()=>chat.evaluate(()=>{
     const host=document.getElementById('pla-companion-entry'), form=document.querySelector('form');
     const a=host.getBoundingClientRect(),b=form.getBoundingClientRect();
     const input=document.querySelector('#prompt-textarea').getBoundingClientRect(), attachment=document.querySelector('#attachments').getBoundingClientRect();
     return {aligned:Math.abs((a.left-b.left)-(b.right-a.right))<=2 && a.left>b.left, above:a.bottom<=input.top && a.bottom<=attachment.top+.5, flow:host.parentElement===form && host.dataset.placement==='integrated', height:a.height, bottom:b.bottom};
   });
   const idle=await dockGeometry();
   assert.equal(idle.aligned&&idle.above&&idle.flow,true);
   await panel.bringToFront();
   const taskRow=id=>panel.locator("#tasks .item").filter({hasText:"任务 "+id.slice(0,10)});
   const completed=receipt("completed").task_id;
   await taskRow(completed).locator(".completed").waitFor({timeout:15000});
   const successText=await seeInline(t=>t.includes("最近调用 list_directory")&&t.includes("成功"),"real successful call");
   assert.match(successText,/刚刚 · \d{2}:\d{2}/);
   await panel.bringToFront();
   const failed=receipt("failed").task_id;
   await taskRow(failed).locator(".failed").waitFor({timeout:15000});
   await panel.locator("#activities .item").filter({hasText:"read_text"}).locator(".failed").first().waitFor({timeout:15000});
   report.realCompletedAndFailure=true;
   const afterFailure=await seeInline(t=>t.includes("在线")&&t.includes("无后台任务")&&t.includes("最近调用 read_text")&&t.includes("失败"),"real failure next to tool, independent idle count");
   assert.match(afterFailure,/刚刚 · \d{2}:\d{2}/);
   report.inlineToolTimeAndOutcome=true;
   // B's real failed call has a different host session identifier. The web
   // route must stay unmatched until the user-attested receipt is supplied.
   const bResult=receipt(widgetPairing?"completed":"failed",B_SESSION),bTask=bResult.task_id;
   await chat.evaluate(b=>history.pushState({}, "", "/c/"+b),B);
   const bBefore=await seeInline(t=>t.includes("待匹配")&&t.includes("在线"),"unmatched B");
   assert.ok(!bBefore.includes("read_text")&&!bBefore.includes("无后台任务"));
   const snapshot=route=>panel.evaluate(route=>chrome.runtime.sendMessage({op:"snapshot",route}),route);
   const first=await snapshot(digest(A));
   assert.equal(first.scope,"conversation");
   assert.ok(first.tasks.some(t=>t.task_id===failed));
   assert.ok(!first.tasks.some(t=>t.task_id===bTask));
   assert.equal((await snapshot(digest(B))).scope,"unmatched");
   if(widgetPairing){
     assert.match(bResult.browser_receipt,/^[0-9a-f]{64}$/);
     // Actual UI resource served by the isolated Runtime. The ChatGPT host is
     // simulated, but the iframe, extension, Native Host and MCP are real.
     const html=receipt("widget_html").html;
     await chat.route("https://web-sandbox.oaiusercontent.com/**",route=>route.fulfill({contentType:"text/html",body:html}));
     await chat.route("https://example.invalid/**",route=>route.fulfill({contentType:"text/html",body:html}));
     const mount=async(token,origin,delay=0)=>chat.evaluate(({token,origin,delay})=>{
       const frame=document.createElement("iframe");frame.src=origin+"/pla-widget";
       frame.style="width:300px;height:60px";document.body.append(frame);
       const listener=e=>{
         if(e.source!==frame.contentWindow||e.origin!==origin)return;
         if(e.data?.method==="ui/initialize")frame.contentWindow.postMessage({jsonrpc:"2.0",id:e.data.id,result:{protocolVersion:"2026-01-26",hostInfo:{name:"fixture",version:"1"},hostCapabilities:{}}},origin);
         if(e.data?.method==="ui/notifications/initialized"){
           window.removeEventListener("message",listener);
           setTimeout(()=>frame.contentWindow?.postMessage({jsonrpc:"2.0",method:"ui/notifications/tool-result",params:{_meta:{"io.pla.browser_receipt":token}}},origin),delay);
         }
       };window.addEventListener("message",listener);
       return true;
     },{token,origin,delay});
     await mount(bResult.browser_receipt,"https://example.invalid");
     await wait(1200);assert.equal((await snapshot(digest(B))).scope,"unmatched","foreign iframe must not bind even with a real token");
     await chat.evaluate(()=>document.querySelectorAll("iframe").forEach(f=>f.remove()));
     await mount(bResult.browser_receipt,"https://web-sandbox.oaiusercontent.com");
     await seeInline(t=>t.includes("当前会话")&&t.includes("list_directory")&&t.includes("成功"),"automatic receipt binding");
     report.widgetAutomaticPairing=true;
     // A frame mounted before navigation cannot bind a later route, even
     // if an otherwise valid receipt arrives after the new URL is active.
     const C="33333333-3333-4333-8333-333333333333",c=receipt("failed","opaque-C");
     await mount(c.browser_receipt,"https://web-sandbox.oaiusercontent.com",1500);
     await wait(250);await chat.evaluate(c=>history.pushState({},"","/c/"+c),C);
     await wait(2400);assert.equal((await snapshot(digest(C))).scope,"unmatched");
     report.staleWidgetRejected=true;
     await chat.evaluate(b=>{document.querySelectorAll("iframe").forEach(f=>f.remove());history.pushState({},"","/c/"+b);},B);
   }else{
     const bind=await panel.evaluate(({route,code})=>chrome.runtime.sendMessage({op:"bind_conversation",route,code}),{route:digest(B),code:digest(B_SESSION).slice(0,10)});
     assert.equal(bind.ok,true);
   }
   const second=await snapshot(digest(B));
   assert.equal(second.scope,"conversation");
   assert.ok(second.tasks.some(t=>t.task_id===bTask));
   assert.ok(!second.tasks.some(t=>t.task_id===failed));
   await seeInline(t=>t.includes("当前会话")&&t.includes(widgetPairing?"list_directory":"read_text")&&t.includes(widgetPairing?"成功":"失败"),"bound B");
   await chat.evaluate(a=>history.pushState({}, "", "/c/"+a),A);
   await seeInline(t=>t.includes("当前会话")&&t.includes("read_text"),"switch back to A");
   report[widgetPairing?"scopedRealCallsAndWidgetBinding":"scopedRealCallsAndManualBinding"]=true;
   await panel.bringToFront();
   const running=receipt("running").task_id;
   await taskRow(running).locator(".running").waitFor({timeout:15000});
   for(let i=0;!fs.existsSync(path.join(workspace,"runs.txt")) && i<30;i++)await wait(200);
   assert.equal(fs.readFileSync(path.join(workspace,"runs.txt"),"utf8").trim(),"started");
   report.realRunning=true;
   const activeText=await seeInline(t=>/运行 [1-9]\d*/.test(t)&&t.includes("最近调用 run_process")&&t.includes("终态未确认"),"real running count and unconfirmed tool terminal");
   assert.equal(activeText.includes(running),false);
   assert.equal(activeText.includes("当前会话"),true);
   assert.equal(activeText.includes("失败"),false);
   assert.match(activeText,/刚刚 · \d{2}:\d{2}/);
   await chat.locator('#prompt-textarea').focus();
   await chat.evaluate(()=>{const parent=document.querySelector('#attachments');for(let i=0;i<2;i++){const image=document.createElement('div');image.style='width:150px;height:160px;background:#e4e7eb;border-radius:12px';parent.append(image);}parent.style.marginBottom='12px';});
   await wait(1200);
   const busy=await dockGeometry();
   assert.equal(busy.aligned&&busy.above&&busy.flow,true);
   assert.ok(Math.abs(busy.height-idle.height)<=2,'tool history must not expand the task bar');
   assert.ok(Math.abs(busy.bottom-idle.bottom)<=2,'composer bottom changed');
   assert.equal(await chat.evaluate(()=>document.activeElement.id==='prompt-textarea'),true);
   assert.equal(await chat.evaluate(()=>{const e=document.querySelector('#attachments div'),r=e.getBoundingClientRect();return document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)===e;}),true);
   await chat.locator('.dock').screenshot({path:path.join(root,"browser_extension/dist/inline-attachments-e2e.png")});
   report.inlineIntegratedStableHeight=true;
   report.inlineRunningConversation=true;
   if(layoutOnly)return; // No repeat of the previously verified restart/idle/uninstall scenario.
   await stop();
   await seeInline(t=>t.includes("Runtime离线")&&!t.includes("运行 1")&&!t.includes("read_text"),"offline without stale activity");
   report.inlineOfflineCleared=true;
   await panel.bringToFront();
   await panel.locator("#connection[data-state=runtime_unavailable]").waitFor({timeout:15000});
   assert.equal(await panel.locator("#running").textContent(),"—");
   assert.equal(await panel.locator("#tasks .item").count(),0);
   assert.equal(await panel.locator("#activities .item").count(),0);
   report.realRuntimeStopClearsState=true;
   await start();
   await panel.locator("#connection[data-state=connected]").waitFor({timeout:20000});
   await taskRow(completed).locator(".completed").waitFor({timeout:15000});
   await taskRow(running).locator(".failed").waitFor({timeout:15000});
   await taskRow(running).getByText("Runtime 重启中断，未自动重放").waitFor();
   assert.equal(fs.readFileSync(path.join(workspace,"runs.txt"),"utf8").trim(),"started");
   report.realRestartRecoveryNoReplay=true;
   const persisted=await snapshot(digest(B));
   assert.equal(persisted.scope,"conversation");
   assert.ok(persisted.tasks.some(t=>t.task_id===bTask));
   report.bindingSurvivesRestart=true;
   await seeInline(t=>t.includes("在线")&&!/运行 [1-9]\d*/.test(t),"recovered connection and cleared running count");
   report.inlineRecovered=true;
   await panel.bringToFront();
   const newTask=receipt("completed").task_id;
   await taskRow(newTask).locator(".completed").waitFor({timeout:15000});
   report.newTaskAfterRestart=true;
   // An extension panel closing must eventually release its native port.
   const worker=ctx.serviceWorkers().find(w=>w.url().includes(ID));
   await chat.close();
   await panel.close();
   await wait(16500);
   assert.equal(await worker.evaluate(()=>port===null),true);
   report.idlePortReleased=true;
   const panel2=await ctx.newPage();
   await panel2.goto("chrome-extension://"+ID+"/panel.html");
   await panel2.locator("#connection[data-state=connected]").waitFor({timeout:15000});
   report.portReopened=true;
   await cdp.send("Extensions.uninstall",{id:ID});
   assert.equal(receipt("ping").ready,true);
   const after=receipt("completed").task_id;
   assert.match(after,/^[0-9a-f]{32}$/);
   report.mcpIndependentAfterUninstall=true;
 }finally{
   if(ctx)await ctx.close().catch(()=>{});
   try{await stop();}finally{
     for(const k of keys)try{run("reg.exe",["delete",k,"/f"])}catch{}
     if(logFd!==undefined&&logFd!==null)fs.closeSync(logFd);
     if(fs.existsSync(path.join(tmp,"runtime.log")) && !(uiCandidate?report.uiCandidateNativeTaskObserved:modePackageSmoke?report.packagedModeProjection:pairOnly?report.pairingFinished:modeOnly?report.modesFinished:layoutOnly?report.inlineIntegratedStableHeight:report.realRestartRecoveryNoReplay))
       console.log("Isolated runtime final diagnostics:",fs.readFileSync(path.join(tmp,"runtime.log"),"utf8").slice(-1300));
     fs.rmSync(tmp,{recursive:true,force:true,maxRetries:8,retryDelay:300});
     console.log(JSON.stringify(report,null,2));
   }
 }
})().catch(e=>{console.error(e.message);process.exitCode=1});
