// Common public-UI adapter for the owned temporary planner/driver.
// Observes readiness only; never grants permission, inserts text or clicks Send.
(() => {
  function create(D){
    const unexpectedTool=()=>!!document.querySelector('[data-message-author-role="tool"],[data-testid="tool-call"],[data-testid="connector-call"],[data-testid="tool-approval"],[data-codex-approval-surface="true"]');
    function resultText(node){
      // Native Markdown rendering can add language/copy controls around code.
      // Read the single code payload when present, never the surrounding UI.
      const parts=D.assistantParts(node),roots=parts.length?parts:[node];
      const codes=roots.flatMap(part=>[...part.querySelectorAll('pre code')]).filter(code=>!code.closest('[data-interrupted],[data-testid="tool-call"],[data-testid="connector-call"]'));
      if(codes.length>1)return null;
      return codes.length===1?codes[0].textContent:D.assistantText(node);
    }
    const transcript='[data-message-author-role],[data-testid^="conversation-turn-"],[data-turn-key],[data-chatgpt-search-unit-key],[data-content-search-unit-key],aside,nav,[role=menu],[role=menuitem],#pla-companion-entry';
    const heading='h1,h2,h3,[role=heading]';
    const labelText=e=>(e.innerText||e.textContent||"").trim();
    const title=/^(temporary chat|you're in (a )?temporary chat|you’re in (a )?temporary chat|临时聊天|临时会话|你正在使用临时(?:聊天|会话))$/i;
    const privacy=/(not in (your )?(chat )?history|won['’]t (appear|be saved|show up) in (your )?(chat )?history|will not (appear|be saved|show up) in (your )?(chat )?history|不会(?:出现在|保存在|显示在)(?:你的)?(?:聊天)?历史记录)/i;
    function visible(e){
      if(!e?.isConnected||e.closest('[hidden],[aria-hidden=true],[inert]'))return false;
      for(let n=e;n;n=n.parentElement){const s=getComputedStyle(n);if(s.display==="none"||["hidden","collapse"].includes(s.visibility)||Number(s.opacity)===0)return false;}
      return !!D.rect(e);
    }
    // A site-reported account mismatch is not a license to retry on another
    // identity. Inspect only rendered native notices, never account metadata
    // or the user's drafted/quoted transcript. Latch the notice for this job.
    let accountFault=false;
    const accountText=/(?:你的|您的)?(?:账户|账号|帳戶|帳號)已(?:经|經)?(?:切换|切換|变更|變更)[。.!！,，]?\s*[请請](?:重新[发發]送|重[发發])(?:消息|訊息|信息)?|your account (?:has (?:been )?|was )?(?:changed|switched)[.!]?\s*please (?:resend (?:your |the )?message|send (?:your |the )?message again|try again)/i;
    const accountAuthored='[contenteditable],textarea,pre,code,.markdown,[data-message-author-role="user"],[data-content-search-unit-key$=":user"],#pla-companion-entry';
    function accountChanged(){
      if(accountFault)return true;
      // Prefer semantic error/alert surfaces, with a narrow exact-text
      // fallback for native toast layouts that lack an accessible role.
      const notices='[role=alert],[role=status],[aria-live=assertive],[data-testid="error-message"],[data-testid="conversation-error"],[data-sonner-toast],[role=dialog],dialog[open]';
      for(const e of document.querySelectorAll(notices)){
        if(e.closest(accountAuthored)||!visible(e))continue;
        if(accountText.test(labelText(e).replace(/\s+/g," "))){accountFault=true;return true;}
      }
      for(const e of document.querySelectorAll('p,span,div')){
        if(e.children.length||e.closest(transcript+','+accountAuthored)||!visible(e))continue;
        const text=labelText(e).replace(/\s+/g," ");
        const match=accountText.exec(text);
        if(match&&text.replace(/[。.!！\s]+$/,"")===match[0].replace(/[。.!！\s]+$/,"")){accountFault=true;return true;}
      }
      return false;
    }
    const privacyVisible=scope=>[...scope.querySelectorAll('p,li,span,div')].some(e=>(!e.children.length||e.matches('p,li'))&&visible(e)&&!e.closest(transcript)&&privacy.test(labelText(e)));
    function introduction(){
      const dialogs=[...document.querySelectorAll('[role=dialog],dialog[open]')].filter(visible);
      if(dialogs.length!==1)return null;
      const dialog=dialogs[0];
      if(![...dialog.querySelectorAll(heading)].some(e=>visible(e)&&title.test(labelText(e)))||!privacyVisible(dialog))return null;
      const buttons=[...dialog.querySelectorAll('button')].filter(b=>visible(b)&&!b.disabled&&b.getAttribute('aria-disabled')!=="true"&&/^(continue|继续)$/i.test(labelText(b)));
      return buttons.length===1?buttons[0]:null;
    }
    function modeControls(){
      return [...document.querySelectorAll('button,[role=switch],[role=checkbox]')].filter(b=>visible(b)&&!b.closest(transcript+', [role=dialog],dialog'));
    }
    function explicitlyOff(){
      return modeControls().some(b=>{
        const label=(b.getAttribute("aria-label")||b.getAttribute("title")||"").trim();
        return title.test(label)&&(b.getAttribute("aria-pressed")==="false"||b.getAttribute("aria-checked")==="false")||/^(turn on temporary chat|start a temporary chat|enter temporary chat|开启临时(?:聊天|会话)|启用临时(?:聊天|会话)|进入临时(?:聊天|会话))$/i.test(label);
      });
    }
    function temporary(){
      // Positive, visible public mode evidence; a requested URL or a menu item
      // alone never proves that Temporary Chat is active.
      if(explicitlyOff())return null;
      const checked=modeControls().some(b=>{
        const pressed=b.getAttribute("aria-pressed")==="true"||b.getAttribute("aria-checked")==="true";
        const label=(b.getAttribute("aria-label")||b.getAttribute("title")||"").trim();
        if(pressed&&title.test(label)||/^(exit temporary chat|turn off temporary chat|退出临时(?:聊天|会话)|关闭临时(?:聊天|会话))$/i.test(label))return true;
        if([...b.querySelectorAll("svg use")].some(use=>{
          const ref=use.getAttribute("href")||use.getAttribute("xlink:href")||"";
          if(!ref.endsWith("#chat-temp-checked"))return false;
          return visible(use);
        }))return true;
        const paths=[...b.querySelectorAll("svg path")];
        return paths.length===4&&paths.every(visible)&&/^\s*M16\.8525 7\.06128/.test(paths[0].getAttribute("d")||"")&&/^\s*M9\.99902 2\.25171/.test(paths[3].getAttribute("d")||"");
      });
      if(checked)return "control";
      // A native empty-state heading plus the matching privacy explanation.
      if(D.roleNode("user")||D.roleNode("assistant"))return false;
      return [...document.querySelectorAll(heading)].some(e=>{
        if(!visible(e)||e.closest(transcript+', [role=dialog],dialog')||!title.test(labelText(e)))return false;
        const surface=e.closest('main,header,[role=main]');
        return !!surface&&privacyVisible(surface);
      })?"welcome":null;
    }
    const emptyPage=()=>!unexpectedTool()&&!D.roleNode("user")&&!D.roleNode("assistant")&&![...document.querySelectorAll('[role=dialog],dialog[open]')].some(visible);
    const emptyMode=()=>temporary()&&emptyPage();
    // Same public native composer and model controls serve Plan, Goal and Loop.
    // No requested URL, generic delay, model name guess or account metadata can
    // authorize the document. The current native selection is the policy.
    const modelSelector='button[data-testid="model-switcher-dropdown-button"],button[data-testid="model-switcher"],button[aria-label="Select model" i],button[aria-label="Change model" i],button[aria-label="Model selector" i],button[aria-label="选择模型"],button[aria-label="切换模型"],button[aria-label="模型选择"]';
    const modelExcluded='[data-message-author-role],[data-turn-key],[data-chatgpt-search-unit-key],[data-content-search-unit-key],aside,[role=menu],[role=menuitem],[role=dialog],dialog,#pla-companion-entry';
    const initMs=1000;
    function modelState(){
      if(document.readyState!=="complete")return null;
      const controls=[...document.querySelectorAll(modelSelector)].filter(e=>visible(e)&&!e.closest(modelExcluded));
      if(controls.length>1)return null;
      const control=controls[0]||null;
      const editor=D.resolve(),surface=editor&&D.scope(editor);
      if(surface?.closest('[aria-busy=true]')||[...document.querySelectorAll('header[aria-busy=true],[role=banner][aria-busy=true]')].some(visible))return null;
      if(control&&(control.getAttribute("aria-expanded")==="true"||control.getAttribute("data-state")==="open"||control.closest('[aria-busy=true]')))return null;
      // A stable, non-switchable model is valid when using the native
      // default. Disabled alone is not proof of loading or account state.
      const key=control?[control.getAttribute("data-testid")||"",control.getAttribute("aria-label")||"",labelText(control),control.disabled,control.getAttribute("aria-disabled")||""].join("|"):"native-default";
      if(control&&!labelText(control)&&!control.getAttribute("aria-label")||control&&/^(loading|加载中|正在加载)[.…\s]*$/i.test(labelText(control)))return null;
      return {control,key};
    }
    const sameModel=(a,b)=>!!a&&!!b&&a.control===b.control&&a.key===b.key;
    let modelCandidate=null,preparation=null;
    function stableModel(now=Date.now()){
      const model=modelState();
      if(!model){modelCandidate=null;return null;}
      if(!sameModel(model,modelCandidate?.model))modelCandidate={model,since:now};
      return now-modelCandidate.since>=initMs?model:null;
    }
    function prepare(now=Date.now()){
      const wait=hint=>{preparation=null;return {hint};};
      if(accountChanged())return wait("account_changed");
      if(document.readyState!=="complete")return wait("waiting_page");
      const proof=temporary();
      if(!proof)return wait("waiting_temporary");
      if(!emptyPage())return wait("waiting_composer");
      const model=stableModel(now);
      if(!model)return wait("waiting_model");
      const baseline=D.capture(false);
      if(!baseline)return wait("waiting_composer");
      if(!preparation||preparation.baseline.editor!==baseline.editor||preparation.baseline.surface!==baseline.surface||!sameModel(preparation.model,model)||preparation.proof!==proof){
        preparation={baseline,model,proof,since:now};
        return {hint:"waiting_native_ready"};
      }
      if(now-preparation.since<initMs)return {hint:"waiting_native_ready"};
      return {hint:"prepared",snapshot:preparation};
    }
    function verifyPrepared(snapshot){
      if(!snapshot||snapshot!==preparation||accountChanged()||!emptyMode()||temporary()!==snapshot.proof)return false;
      const baseline=D.capture(false),model=modelState();
      return !!baseline&&baseline.editor===snapshot.baseline.editor&&baseline.surface===snapshot.baseline.surface&&sameModel(model,snapshot.model)&&Date.now()-snapshot.since>=initMs;
    }
    // Model/control initialization can restart as the native editor remounts.
    // Re-observe readiness before the one-use send permit, never reinsert.
    const deliveryReady=()=>!accountChanged()&&!!stableModel();
    return {unexpectedTool,resultText,accountChanged,introduction,temporary,explicitlyOff,emptyPage,emptyMode,prepare,verifyPrepared,deliveryReady};
  }
  globalThis.PlaHelperPage={create};
})();
