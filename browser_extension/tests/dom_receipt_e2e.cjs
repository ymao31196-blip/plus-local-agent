// Real Chromium DOM contract; isolated local fixture, no ChatGPT network.
const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true});
  try{
    const page=await browser.newPage();
    await page.setContent('<main id="chat"><article data-turn="user"><div data-message-author-role="user" data-message-id="old-user">old</div></article><article data-turn="assistant"><div data-message-author-role="assistant" data-message-id="old-answer">old answer</div><button data-testid="copy-turn-action-button">Copy</button></article></main><form data-chatgpt-composer><div id="prompt-textarea" contenteditable="true" style="width:400px;height:40px"></div><button data-testid="send-button" disabled>Send</button></form>');
    await page.addScriptTag({path:path.resolve(__dirname,'../dist/extension/dom_adapter.js')});
    const results=await page.evaluate(()=>{
      const D=PlaDom,chat=document.querySelector('#chat'),baseline=D.mark(),expected='First line\nSecond line';
      chat.insertAdjacentHTML('beforeend','<div data-turn-key="exchange-2"><div data-content-search-unit-key="exchange-2:user" data-chatgpt-selection-message-id="new-user"><div data-user-message-bubble><div class="whitespace-pre-wrap">First line<br><div class="whitespace-pre-wrap">Second line</div><button>Show more</button></div></div></div><div data-chatgpt-search-unit-key="exchange-2:assistant" data-chatgpt-search-message-ids="new-answer"><div class="markdown">Final answer</div><button data-testid="copy-turn-action-button">Copy response</button></div></div>');
      const evidence=D.observe(baseline,expected),accepted=D.acceptedUser(baseline,expected);
      const results={confirmed:!!accepted,settled:evidence.state==='settled',rejectedWrong:!D.acceptedUser(baseline,'First line\nWrong'),newest:accepted?.getAttribute('data-content-search-unit-key')==='exchange-2:user',text:typeof D.assistantText==='function'?D.assistantText(evidence.assistant):null};
      const assistant=evidence.assistant,copy=assistant.querySelector('button');
      copy.style.opacity='0';
      assistant.querySelector('.markdown').insertAdjacentHTML('beforeend','<div data-testid="tool-call">PRIVATE_TOOL_PAYLOAD</div>');
      results.hoverAction=D.observe(baseline,expected).state==='settled';
      results.toolExcluded=D.assistantText(assistant)==='Final answer';
      assistant.setAttribute('aria-busy','true');results.busy=D.observe(baseline,expected).state==='tool_busy';assistant.removeAttribute('aria-busy');
      // New shell: the toolbar is a sibling of the inner article. It is not
      // owned by that article, but it is owned by the unique shell turn.
      const nested=document.createElement('article');nested.dataset.turn='assistant';
      const outer=assistant.parentElement;outer.insertBefore(nested,assistant);nested.append(assistant);outer.append(copy);
      results.outerToolbar=D.observe(baseline,expected).state==='settled';
      const form=document.querySelector('form');form.remove();
      results.detachedComposer=D.observe(baseline,expected).state==='settled'&&!D.capture(false);
      document.body.append(form);
      copy.remove();
      const codeCopy=document.createElement('button');codeCopy.dataset.testid='copy-response-button';assistant.querySelector('.markdown').append(codeCopy);
      results.codeNotTerminal=D.observe(baseline,expected).reason==='terminal_missing';
      codeCopy.remove();outer.append(copy);
      const approval=document.createElement('div');approval.dataset.codexApprovalSurface='true';approval.innerHTML='<button>Allow once</button>';outer.append(approval);
      results.approvalWaiting=D.observe(baseline,expected).state==='tool_busy';approval.remove();
      const primary=form.querySelector('button');primary.removeAttribute('data-testid');primary.disabled=false;primary.className='size-token-button-composer bg-composer-primary';primary.innerHTML='<svg width="24" height="24"><path d="M4.5 5.75 L19 5.75"/></svg>';
      results.localizedStop=D.observe(baseline,expected).state==='generating'&&!D.capture(false);
      primary.innerHTML='<svg width="24" height="24"><path d="M12 20 L12 4"/></svg>';form.querySelector('#prompt-textarea').textContent='Next instruction';
      results.localizedSend=D.sendControls?.(form.querySelector('#prompt-textarea'))?.[0]===primary;
      form.querySelector('#prompt-textarea').textContent='';primary.setAttribute('data-state','closed');
      results.noBlindSend=D.sendControls?.(form.querySelector('#prompt-textarea'))?.length===0;
      // The current assistant's search-unit node can have no own box, with
      // arbitrarily deep display:contents wrappers around its authored body.
      const body=assistant.querySelector('.markdown');assistant.style.display='contents';let parent=assistant;
      for(let i=0;i<4;i++){const wrap=document.createElement('div');wrap.style.display='contents';parent.append(wrap);parent=wrap;}
      parent.append(body);results.deepContents=D.observe(baseline,expected).state==='settled'&&D.assistantText(assistant)==='Final answer';
      // Positive idle signal alone is not a terminal. Require a witnessed
      // native generation of this exact accepted question.
      copy.remove();primary.removeAttribute('data-state');primary.setAttribute('data-testid','voice-mode-button');primary.setAttribute('aria-label','启动语音模式');
      const unwitnessed={...baseline};delete unwitnessed.lifecycle;
      results.noWitness=D.observe(unwitnessed,expected).reason==='terminal_missing';
      results.idleEdge=D.observe(baseline,expected).terminal==='idle_edge';
      results.otherQuestion=D.observe(baseline,'not this question').state!=='settled';
      const children=[...body.childNodes];body.replaceChildren();results.emptyCandidate=D.observe(baseline,expected).state!=='settled';
      body.append(...children);
      outer.append(approval);results.idleApproval=D.observe(baseline,expected).state==='tool_busy';approval.remove();
      primary.removeAttribute('data-testid');primary.setAttribute('aria-label','语音听写');results.dictationNotIdle=D.observe(baseline,expected).reason==='terminal_missing';
      primary.setAttribute('aria-label','启动语音模式');outer.setAttribute('aria-busy','true');results.idleBusy=D.observe(baseline,expected).state==='tool_busy';outer.removeAttribute('aria-busy');
      primary.setAttribute('aria-label','停止生成');results.resumeVeto=D.observe(baseline,expected).state==='generating';
      const toolOnly=document.createElement('div');toolOnly.dataset.messageAuthorRole='assistant';toolOnly.innerHTML='<span data-testid="tool-call">not final prose</span>';
      results.toolOnly=D.assistantText(toolOnly)==='';
      const cursor=D.mark();
      accepted.setAttribute('data-content-search-unit-key','exchange-3:user');
      const replacement=accepted.cloneNode(true);replacement.removeAttribute('data-chatgpt-selection-message-id');replacement.setAttribute('data-message-id','new-user');accepted.replaceWith(replacement);
      results.rejectedRemount=!D.acceptedUser(cursor,expected);
      // Dedicated helper only: exact live receipt before native removal.
      chat.replaceChildren();const empty=D.mark();
      chat.innerHTML='<article data-turn="user"><div data-message-author-role="user" data-message-id="helper-question">prompt</div></article><article data-turn="assistant"><div data-message-author-role="assistant" data-message-id="helper-result">result</div></article>';
      primary.setAttribute('aria-label','停止生成');const observed=D.observe(empty,'prompt');
      const receipt={user:observed.user,assistant:observed.assistant};
      observed.user.closest('article').remove();primary.setAttribute('aria-label','启动语音模式');
      results.receiptRetained=D.observe(empty,'prompt',D.scope,false,null,receipt).terminal==='idle_edge';
      results.noReceiptFallback=D.observe(empty,'prompt').state!=='settled';
      chat.insertAdjacentHTML('afterbegin','<article data-turn="user"><div data-message-author-role="user">different</div></article>');
      results.otherUserVeto=D.observe(empty,'prompt',D.scope,false,null,receipt).state!=='settled';
      chat.firstElementChild.remove();observed.assistant.setAttribute('data-message-id','different-assistant');
      // A different node with a different native message ID is not the receipt.
      const different=observed.assistant.cloneNode(true);different.setAttribute('data-message-id','unrelated');observed.assistant.replaceWith(different);
      results.otherAssistantVeto=D.observe(empty,'prompt',D.scope,false,null,receipt).state!=='settled';
      // Historical reference only walks public, already-rendered transcript rows.
      chat.innerHTML='<article data-turn="user"><div data-message-author-role="user">Original plan P35 P36<span style="display:none">HIDDEN_SENTINEL</span><button>BUTTON_SENTINEL</button></div></article><article data-turn="assistant"><div data-content-search-unit-key="prior:assistant"><div class="markdown">P35 then P36<div data-testid="tool-call">TOOL_SECRET</div><span style="opacity:0"><span>OPACITY_SECRET</span></span></div></div></article>';
      const aside=document.createElement('aside');aside.innerHTML='<div data-message-author-role="user">UNRELATED_SURFACE</div>';document.body.prepend(aside);
      const prior=D.mark();chat.insertAdjacentHTML('beforeend','<article data-turn="user"><div data-message-author-role="user">NEW_AFTER_CAPTURE</div></article>');
      const ref=D.goalReference(prior),serialized=JSON.stringify(ref);
      results.historyReference=ref.messages.length===2&&ref.messages[0].role==='user'&&ref.messages[0].content==='Original plan P35 P36'&&ref.messages[1].content==='P35 then P36'&&!/HIDDEN_SENTINEL|BUTTON_SENTINEL|TOOL_SECRET|OPACITY_SECRET|UNRELATED_SURFACE|NEW_AFTER_CAPTURE/.test(serialized);
      aside.remove();
      chat.innerHTML=Array.from({length:30},(_,i)=>'<article data-turn="user"><div data-message-author-role="user">'+i+' '+('x'.repeat(1000))+'</div></article>').join('');
      const bounded=D.goalReference(D.mark());
      results.historyBound=bounded.messages.length<=24&&bounded.messages.reduce((n,r)=>n+r.content.length,0)<=10000&&bounded.omitted>0&&bounded.messages[0].content.startsWith('0 ')&&bounded.messages.at(-1).content.startsWith('29 ');
      return results;
    });
    console.log(JSON.stringify(results));
    assert.deepEqual(results,{confirmed:true,settled:true,rejectedWrong:true,newest:true,text:'Final answer',hoverAction:true,toolExcluded:true,busy:true,outerToolbar:true,detachedComposer:true,codeNotTerminal:true,approvalWaiting:true,localizedStop:true,localizedSend:true,noBlindSend:true,deepContents:true,noWitness:true,idleEdge:true,otherQuestion:true,emptyCandidate:true,idleApproval:true,dictationNotIdle:true,idleBusy:true,resumeVeto:true,toolOnly:true,rejectedRemount:true,receiptRetained:true,noReceiptFallback:true,otherUserVeto:true,otherAssistantVeto:true,historyReference:true,historyBound:true});
    console.log('PASS mixed legacy and search-unit renderer, nested/clamped user content, exact receipt and assistant final');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
