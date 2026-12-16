// The page and model are synthetic. Browser, MV3, Native Host, MCP server,
// broker/event store, and the native DOM input/submit adapter are real.
const assert=require('node:assert/strict');
const path=require('node:path');
const fixture=`<!doctype html><html><head><style>
body{font:14px system-ui;margin:0}main{height:calc(100vh - 240px);overflow:auto}.dock{position:fixed;left:18%;right:18%;bottom:25px;display:flex;flex-direction:column}form{margin:0;padding:12px;border:1px solid #dce0e7;border-radius:18px;background:white}#prompt-textarea{min-height:45px;max-height:100px;overflow:auto;outline:none}article{padding:6px 20%;}article button{display:block}
</style></head><body><main id="chat"><article data-turn="user"><div data-message-author-role="user">Synthetic earlier prompt</div></article><article data-turn="assistant"><div data-message-author-role="assistant">Synthetic earlier result</div><button data-testid="copy-turn-action-button">Copy</button></article></main><div class="dock"><form><div id="attachments"></div><div data-testid="composer"><div id="prompt-textarea" contenteditable="true" role="textbox"></div></div><button type="button" id="control" data-testid="send-button" disabled>Send</button></form></div><script>
const editor=document.querySelector('#prompt-textarea'), control=document.querySelector('#control'), chat=document.querySelector('#chat');window.fixtureTurns=[];
editor.addEventListener('input',()=>{if(control.dataset.testid==='send-button')control.disabled=!editor.innerText.trim()});
control.addEventListener('click',()=>{if(control.dataset.testid==='stop-button'){finish();return;}const text=editor.innerText,token=text.match(/[0-9a-f]{64}/)?.[0];window.fixtureTurns.push({text,token});const article=document.createElement('article');article.dataset.turn='user';const node=document.createElement('div');node.dataset.messageAuthorRole='user';node.innerText=text;article.append(node);chat.append(article);editor.replaceChildren();control.dataset.testid='stop-button';control.disabled=false;control.textContent='Stop';});
function finish(){const article=document.createElement('article');article.dataset.turn='assistant';const node=document.createElement('div');node.dataset.messageAuthorRole='assistant';node.textContent='Synthetic assistant turn';const copy=document.createElement('button');copy.dataset.testid='copy-turn-action-button';copy.textContent='Copy';article.append(node,copy);chat.append(article);control.dataset.testid='send-button';control.disabled=true;control.textContent='Send';}window.fixtureFinish=finish;
</script></body></html>`;

module.exports=async({ctx,A,B,report,reportMode,pairOnly=false})=>{
  const chat=await ctx.newPage();await chat.setViewportSize({width:1440,height:900});chat.on('dialog',d=>d.accept());
  await chat.route('https://chatgpt.com/**',route=>route.fulfill({contentType:'text/html',body:fixture}));
  await chat.goto('https://chatgpt.com/c/'+A);await chat.bringToFront();
  const ax=await ctx.newCDPSession(chat),entry=chat.locator('#pla-companion-entry');
  const tree=async()=> (await ax.send('Accessibility.getFullAXTree')).nodes.filter(n=>!n.ignored);
  const waitFor=async(fn,label,timeout=16000)=>{const end=Date.now()+timeout;while(Date.now()<end){const result=await fn();if(result)return result;await new Promise(r=>setTimeout(r,200));}throw Error('Mode fixture timeout: '+label+'; '+(await tree()).filter(n=>n.role?.value==='status'||n.role?.value==='button').map(n=>n.name?.value).filter(Boolean).slice(-15).join(' | '));};
  const nativeCount=()=>chat.evaluate(()=>window.fixtureTurns.length);
  const latest=()=>chat.evaluate(()=>window.fixtureTurns.at(-1));
  const status=async text=>(await tree()).some(n=>n.name?.value?.includes(text));
  const click=async(name,role)=>{
    const n=await waitFor(async()=> (await tree()).find(n=>n.name?.value===name&&n.role?.value===role),name);
    const box=(await ax.send('DOM.getBoxModel',{backendNodeId:n.backendDOMNodeId})).model.border;
    await chat.mouse.click((box[0]+box[4])/2,(box[1]+box[5])/2);
  };
  const editorSelector='#prompt-textarea,[data-composer-markdown]';
  const setDraft=async()=>{await chat.locator(editorSelector).focus();await chat.keyboard.type('Synthetic one-step task');};
  const start=async(mode,count)=>{await setDraft();await click(mode,'radio');await waitFor(()=>status('待启动'),'ready');await click('启动并发送','button');await waitFor(async()=>await nativeCount()===count,'native submit');const turn=await latest();assert.match(turn.token,/^[0-9a-f]{64}$/);assert.match(turn.text,/Synthetic one-step task/);return turn.token;};
  const finish=()=>chat.evaluate(()=>window.fixtureFinish());
  if(pairOnly){
    await chat.goto('https://chatgpt.com/c/'+B);
    await waitFor(()=>status('待匹配'),'unmatched route');
    assert.equal(await status('匹配并发送'),false,'Chat never shows matching send');
    await click('Plan','radio');
    // Real empty composers can include an always visible attachment launcher,
    // a voice control instead of Send, and a legitimate empty HTML editable
    // attribute. The previous preflight rejected the launcher as a preview.
    await chat.evaluate(()=>{
      const editor=document.querySelector('#prompt-textarea'),control=document.querySelector('#control');
      editor.setAttribute('contenteditable','');editor.setAttribute('data-composer-markdown','');editor.id='fixture-new-shell-editor';editor.style.minHeight='45px';document.querySelector('form').setAttribute('data-chatgpt-composer','');
      const launcher=document.createElement('button');launcher.type='button';launcher.dataset.testid='composer-attachment-button';launcher.textContent='+';
      document.querySelector('form').append(launcher);
      control.dataset.testid='voice-mode-button';control.disabled=false;control.textContent='Voice';
      editor.addEventListener('input',()=>{
        if(control.dataset.testid==='stop-button')return;
        const has=!!editor.innerText.trim();control.dataset.testid=has?'send-button':'voice-mode-button';control.disabled=false;control.textContent=has?'Send':'Voice';
      });
    });
    await setDraft();await click('匹配并发送','button');
    await waitFor(()=>status('需空白输入框'),'draft protection');
    assert.equal(await nativeCount(),0);assert.equal(await chat.locator(editorSelector).innerText(),'Synthetic one-step task');
    report.pairDraftProtected=true;
    await chat.locator(editorSelector).fill('');
    await chat.evaluate(()=>{
      const preview=document.createElement('div');preview.id='fixture-preview';preview.dataset.testid='attachment-preview';preview.textContent='Synthetic attachment preview';
      document.querySelector('#attachments').append(preview);
    });
    await click('匹配并发送','button');await waitFor(()=>status('检测到附件或上传预览'),'real preview protection');
    assert.equal(await nativeCount(),0);report.pairAttachmentProtected=true;
    await chat.evaluate(()=>document.querySelector('#fixture-preview').remove());
    await click('匹配并发送','button');
    await waitFor(async()=>await nativeCount()===1,'single pairing submit');
    const token=(await latest()).token;
    assert.match((await latest()).text,/PLA 会话身份验证/);
    reportMode('opaque-pair-B',token,'goal','complete',[]);
    await finish();
    await waitFor(()=>status('PLA 当前会话'),'challenge matched');
    report.challengeMatched=true;
    report.emptyToolbarSupported=true;
    await new Promise(r=>setTimeout(r,4000));assert.equal(await nativeCount(),1);report.noModeContinuation=true;
    await chat.reload();await waitFor(()=>status('PLA 当前会话'),'binding restored');report.challengeRestored=true;
    await chat.goto('https://chatgpt.com/c/33333333-3333-4333-8333-333333333333');
    await waitFor(()=>status('待匹配'),'third route not matched');
    await click('Plan','radio');
    report.otherRouteIsolated=true;
    await click('匹配并发送','button');await waitFor(async()=>await nativeCount()===1,'second pairing submit');
    const second=(await latest()).token;
    await click('取消匹配','button');
    reportMode('opaque-pair-C',second,'goal','complete',[]);await finish();
    await new Promise(r=>setTimeout(r,3500));assert.ok(await status('待匹配'));report.cancelledChallengeRejected=true;
    await click('匹配并发送','button');await waitFor(async()=>await nativeCount()===2,'fresh pairing after cancellation');
    const third=(await latest()).token;assert.notEqual(third,second);
    reportMode('opaque-pair-C',third,'goal','complete',[]);await finish();
    await waitFor(()=>status('PLA 当前会话'),'independent C matched');report.secondConversationMatched=true;
    await chat.goto('https://chatgpt.com/c/44444444-4444-4444-8444-444444444444');
    await waitFor(()=>status('待匹配'),'route D unmatched');
    await click('Plan','radio');
    await click('匹配并发送','button');await waitFor(async()=>await nativeCount()===1,'D pairing submit');
    const fourth=(await latest()).token;
    await chat.goto('https://chatgpt.com/c/'+B);
    reportMode('opaque-pair-D',fourth,'goal','complete',[]);
    await waitFor(()=>status('PLA 当前会话'),'B restored after navigation');
    await chat.goto('https://chatgpt.com/c/44444444-4444-4444-8444-444444444444');
    await waitFor(()=>status('待匹配'),'D late report not bound');report.navigationRejectsLateReport=true;
    // Pair as part of an actual Plan task: do not send any extra standalone
    // matching message, and do not require matching before the work begins.
    await chat.goto('https://chatgpt.com/c/55555555-5555-4555-8555-555555555555');
    await waitFor(()=>status('待匹配'),'E unmatched route');
    await setDraft();await click('Plan','radio');await click('启动并发送','button');
    await waitFor(async()=>await nativeCount()===1,'first work message includes optional identity proof');
    const combined=await latest();assert.match(combined.text,/Synthetic one-step task/);assert.match(combined.text,/PLA 首轮只读身份核验/);
    reportMode('opaque-combined-E',combined.token,'goal','complete',[]);
    await finish();await waitFor(()=>status('PLA 当前会话'),'combined proof binds actual session');
    await waitFor(()=>status('本轮计划已回复'),'independent Plan settles',18000);
    assert.equal(await nativeCount(),1);report.workflowPiggybackMatched=true;
    await chat.close();report.pairingFinished=true;return;
  }
  throw Error('Use window_workflow_e2e.cjs for v0.4 workflow verification.');
};
