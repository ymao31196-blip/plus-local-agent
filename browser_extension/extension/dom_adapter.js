// Public, rendered DOM only. Shared by the PLA entry, pairing and workflows.
(() => {
  const sendSelector='button[data-testid="send-button"],button[data-testid="composer-send-button"],button[aria-label="Send" i],button[aria-label="Send prompt" i],button[aria-label="Send message" i],button[aria-label="发送提示"],button[aria-label="发送消息"],button[aria-label="发送"]';
  const stopSelector='button[data-testid="stop-button"],button[data-testid="composer-stop-button"],button[aria-label="Stop generating"],button[aria-label="Stop streaming"],button[aria-label="Stop answering"],button[aria-label="停止生成"],button[aria-label="停止响应"],button[aria-label="停止回答"],button[aria-label="停止"]';
  const failSelector='[data-testid="error-message"],[data-testid="conversation-error"],[data-testid="retry-button"],[aria-modal=true],dialog[open]';
  const excluded='[data-message-author-role],article[data-turn],[data-turn-key],[data-chatgpt-search-unit-key],[data-content-search-unit-key],[data-testid^="conversation-turn-"],[hidden],[aria-hidden=true],[inert],[role=dialog],#pla-companion-entry';
  const semantic='form,[data-testid="composer"],[data-type="unified-composer"],[data-chatgpt-composer]';
  const explicit='form[data-chatgpt-composer] [contenteditable],form [data-composer-markdown][contenteditable],[data-testid="composer"] textarea,[data-testid="composer"] [contenteditable],[data-type="unified-composer"] textarea,[data-type="unified-composer"] [contenteditable]';
  function rect(e){
    if(!e?.isConnected||e.closest('[hidden],[aria-hidden=true],[inert]'))return null;
    const r=e.getBoundingClientRect(),s=getComputedStyle(e);
    return r.width>0&&r.height>0&&s.display!=="none"&&!["hidden","collapse"].includes(s.visibility)&&Number(s.opacity)!==0?r:null;
  }
  function viewportRect(e){const r=rect(e);return r&&r.bottom>0&&r.right>0&&r.top<innerHeight&&r.left<innerWidth?r:null;}
  function scope(e){return e?.closest('form')||e?.closest(semantic)||null;}
  function structural(e){return !!e&&!e.closest(excluded)&&!!scope(e)&&(e.matches('textarea')||e.hasAttribute('contenteditable')&&e.isContentEditable);}
  function writable(e){return structural(e)&&!e.disabled&&!e.readOnly&&e.getAttribute('aria-disabled')!=='true'&&!e.closest('[aria-disabled=true]');}
  function resolve(diagnostics={}){
    const collect=selector=>[...document.querySelectorAll(selector)].filter(e=>structural(e)&&viewportRect(e));
    const exact=collect('#prompt-textarea');
    diagnostics.exactEditors=exact.length;diagnostics.fallbackEditors=0;
    if(exact.length)return exact.length===1?exact[0]:null;
    const known=collect(explicit);
    diagnostics.fallbackEditors=known.length;
    if(known.length)return known.length===1?known[0]:null;
    const other=collect('form textarea,form [contenteditable]').filter(e=>{
      const r=viewportRect(e);return r&&r.width>=120&&r.bottom>=innerHeight*.55;
    });
    diagnostics.fallbackEditors=other.length;
    return other.length===1?other[0]:null;
  }
  const visibleAll=selector=>[...document.querySelectorAll(selector)].filter(viewportRect);
  const usable=e=>!!e&&!e.disabled&&e.getAttribute('aria-disabled')!=='true';
  const draft=e=>e?.matches('textarea')?e.value:e?.innerText||"";
  // Contenteditable may render a paragraph boundary as one extra blank
  // line (notably plaintext-only). Preserve nonblank lines and indentation.
  const normalize=value=>String(value??"").replace(/\r\n?/g,"\n").replace(/\u00a0/g," ").split("\n").map(s=>s.trimEnd()).join("\n").replace(/\n{2,}/g,"\n\n").trim();
  const hasDraft=e=>/[^\s\u200b\u00a0]/.test(draft(e));
  // A native rich editor can store a line as a P/DIV sibling or a BR.
  // innerText is CSS-dependent (e.g. P adds a blank line and normal
  // white-space collapses authored spaces); textContent drops BR entirely.
  // Read the authored nodes and represent the actual line structure.
  function logicalLines(root,exclude="style,script,noscript,template"){
    const block=n=>n.nodeType===Node.ELEMENT_NODE&&/^(P|DIV|LI|PRE|BLOCKQUOTE|H[1-6])$/.test(n.tagName);
    const children=n=>[...n.childNodes].filter(c=>c.nodeType===Node.TEXT_NODE||c.nodeType===Node.ELEMENT_NODE&&!c.matches(exclude));
    const read=n=>{
      if(n.nodeType===Node.TEXT_NODE)return n.nodeValue||"";
      if(n.tagName==="BR")return "\n";
      const parts=children(n);
      // A lone BR in an empty native paragraph is its insertion caret.
      if(block(n)&&parts.length===1&&parts[0].tagName==="BR")return "";
      let out="",previousBlock=false,seen=false;
      for(const child of parts){
        const currentBlock=block(child);
        if(seen&&(previousBlock||currentBlock))out+="\n";
        out+=read(child);seen=true;previousBlock=currentBlock;
      }
      return out;
    };
    return root?read(root):"";
  }
  // Permit only known structural newline representation, not an arbitrary
  // whitespace-free comparison. Spaces within JSON/code must remain intact.
  const withoutLines=v=>String(v??"").replace(/\r\n?/g,"\n").replace(/\u00a0/g," ").replace(/\n/g,"");
  function editorMatches(editor,expected){
    if(!editor)return false;
    if(editor.matches("textarea"))return normalize(draft(editor))===normalize(expected);
    const logical=logicalLines(editor),wanted=normalize(expected);
    return normalize(logical)===wanted||
      normalize(draft(editor))===wanted&&withoutLines(logical)===withoutLines(expected);
  }
  // Exactly one native representation layer, only for known app-owned
  // Markdown-composer receipts, never on an unowned human message.
  const unescapeNativeMarkdown=value=>String(value).replace(/\\(\r?\n|[\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e])/g,"$1");
  function draftFailure(editor,expected){
    const raw=editor.matches("textarea")?draft(editor):logicalLines(editor);
    if(normalize(unescapeNativeMarkdown(raw))===normalize(expected))return "draft_escape_mismatch";
    if(raw.replace(/\s+/g,"")===expected.replace(/\s+/g,""))return "draft_layout_mismatch";
    return "draft_mismatch";
  }
  // Semantic selectors first; newer localized composers reuse a single
  // primary button. Only look at the exact native composer, never transcript
  // buttons, and use the observed stop-square shape as a busy veto.
  const primarySelector='button[class*="size-token-button-composer"][class*="bg-composer-primary"]';
  const voiceSelector='button[data-testid="composer-speech-button"],button[data-testid="composer-dictate-button"],button[data-testid="voice-mode-button"],button[aria-label^="Start Voice" i],button[aria-label^="Voice" i],button[aria-label^="Dictate" i],button[aria-label*="语音"],button[aria-label*="听写"]';
  // The round-ending alternative needs a positive idle control, not just
  // the absence of Stop. Dictation itself is deliberately not evidence.
  const idleVoiceSelector='button[data-testid="composer-speech-button"],button[data-testid="voice-mode-button"],button[data-testid="composer-voice-button"],button[aria-label="Start Voice" i],button[aria-label="Start voice mode" i],button[aria-label="Voice mode" i],button[aria-label="Voice" i],button[aria-label="开始语音"],button[aria-label="启动语音"],button[aria-label="语音模式"],button[aria-label="开始语音模式"],button[aria-label="启动语音模式"],button[aria-label="开始语音对话"],button[aria-label="使用语音模式"]';
  function primaryControls(editor){
    const surface=scope(editor);
    return surface?[...surface.querySelectorAll(primarySelector)].filter(e=>rect(e)&&scope(e)===surface&&!e.closest(excluded)):[];
  }
  function squareStop(e){
    const paths=e.querySelectorAll('svg path');
    return !e.hasAttribute('data-state')&&paths.length===1&&/^\s*M4\.5 5\.75/.test(paths[0].getAttribute('d')||'');
  }
  function stopControls(editor=resolve()){
    const labelled=[...document.querySelectorAll(stopSelector)].filter(e=>rect(e)&&!e.closest(excluded));
    return [...new Set([...labelled,...primaryControls(editor).filter(squareStop)])];
  }
  function idleVoice(editor){
    const surface=scope(editor);
    if(!surface||!writable(editor)||hasDraft(editor)||attachments(surface).blocked||stopControls(editor).length||sendControls(editor).some(usable))return null;
    const voices=[...surface.querySelectorAll(idleVoiceSelector)].filter(e=>rect(e)&&usable(e)&&scope(e)===surface&&!e.closest(excluded)&&!e.matches('[data-testid="composer-dictate-button"],[aria-label^="Dictate" i],[aria-label*="dictation" i],[aria-label*="听写"]')&&e.getAttribute('aria-pressed')!=='true'&&e.getAttribute('aria-expanded')!=='true');
    if(voices.length!==1)return null;
    const primary=primaryControls(editor);
    return primary.length>1||primary.length===1&&primary[0]!==voices[0]?null:voices[0];
  }
  // Kept only on the baseline of the authorized native submission. A
  // witnessed stop can arrive before React commits the matching user row.
  function noteGeneration(baseline){
    if(!baseline||baseline.lifecycle?.sawStop)return !!baseline?.lifecycle?.sawStop;
    if(stopControls().length!==1)return false;
    (baseline.lifecycle||={}).sawStop=true;return true;
  }
  function sendControls(editor=resolve()){
    const surface=scope(editor);
    if(!surface)return [];
    const labelled=[...surface.querySelectorAll(sendSelector+',button[type="submit"]')].filter(e=>viewportRect(e)&&scope(e)===surface&&!e.closest(excluded));
    if(labelled.length)return labelled;
    // A localized send without a testid is only a candidate in a populated
    // composer with exactly one primary slot, never a guess among buttons.
    const primary=primaryControls(editor);
    if(!hasDraft(editor)||primary.length!==1)return [];
    const button=primary[0],paths=button.querySelectorAll('svg path');
    if(button.matches(voiceSelector)||button.hasAttribute('data-state')||squareStop(button)||stopControls(editor).length||paths.length<1||paths.length>2)return [];
    return [button];
  }
  function attachments(surface){
    if(!surface)return {files:0,previews:0,launchers:0,blocked:true};
    const launcher='button[data-testid="attachment-button"],button[data-testid="composer-attachment-button"],button[data-testid="add-attachment-button"],button[data-testid="attach-file-button"],button[data-testid="composer-plus-btn"]';
    const files=[...surface.querySelectorAll('input[type=file]')].filter(e=>e.files?.length).length;
    const candidates=[...surface.querySelectorAll('img,video,audio,[data-testid*="attachment"],[data-testid*="file-preview"],[data-testid*="remove-file"],#attachments>*')].filter(viewportRect);
    const launchers=candidates.filter(e=>e.matches(launcher)).length,previews=candidates.length-launchers;
    return {files,previews,launchers,media:candidates.filter(e=>e.matches('img,video,audio')).length,
      previewMarkers:candidates.filter(e=>!e.matches(launcher)&&e.matches('[data-testid*="attachment"],[data-testid*="file-preview"],[data-testid*="remove-file"]')).length,
      attachmentChildren:candidates.filter(e=>!e.matches(launcher)&&e.matches('#attachments>*')).length,blocked:files>0||previews>0};
  }
  // Both native transcript renderers can coexist in one document. Enumerate
  // in document order, not by selector priority (old rows must not mask new).
  const slotSelector=role=>'[data-chatgpt-search-unit-key$=":'+role+'"],[data-content-search-unit-key$=":'+role+'"]';
  const roleAttr=role=>'[data-message-author-role="'+role+'"]';
  const legacyRole=role=>'article[data-turn="'+role+'"],section[data-testid^="conversation-turn"][data-turn="'+role+'"]';
  const rowExcluded='[hidden],[aria-hidden=true],[inert],[contenteditable],.markdown,[data-markdown-text-style],#pla-companion-entry,[role=dialog]';
  function rowVisible(n){
    if(n.closest('[hidden],[aria-hidden=true],[inert]'))return false;
    if(rect(n))return true;
    // Native search-unit wrappers can be nested display:contents nodes,
    // which legitimately have no client rectangle of their own.
    return getComputedStyle(n).display==="contents"&&[...n.children].some(rowVisible);
  }
  function roleRows(role){
    const slot=slotSelector(role),explicit=roleAttr(role),legacy=legacyRole(role);
    const rows=[...document.querySelectorAll(slot+','+explicit+','+legacy)].filter(n=>!n.parentElement?.closest(rowExcluded)&&rowVisible(n));
    const known=new Set(rows);
    return rows.filter(n=>{
      const outer=n.parentElement?.closest(slot);
      if(outer&&known.has(outer))return false;
      if(n.matches(legacy)&&!n.matches(slot+','+explicit)&&n.querySelector(slot+','+explicit))return false;
      const parent=n.parentElement?.closest(explicit);
      return !parent||!known.has(parent);
    });
  }
  const roleNode=role=>roleRows(role).at(-1)||null;
  // A native message ID and a native slot key are distinct identity domains.
  // The slot key only detects reuse/remount; it is never an MCP conversation ID.
  function nativeKeys(node){
    if(!node)return [];
    const keys=[];
    const selectors='[data-message-id],[data-chatgpt-selection-message-id],[data-chatgpt-search-message-ids],[data-chatgpt-search-unit-key],[data-content-search-unit-key]';
    for(const part of [node,...node.querySelectorAll(selectors)]){
      if(part!==node&&part.closest('.markdown,[data-markdown-text-style]'))continue;
      for(const attr of ['data-message-id','data-chatgpt-selection-message-id','data-chatgpt-search-message-ids','data-chatgpt-search-unit-key','data-content-search-unit-key']){
        const value=part.getAttribute(attr);
        if(!value||value.length>512)continue;
        if(attr.endsWith('search-unit-key'))keys.push('slot:'+value);
        else for(const id of value.split(/[\s,]+/).filter(Boolean))keys.push('message:'+id);
      }
    }
    return keys;
  }
  const messageId=e=>e?.getAttribute('data-message-id')||e?.getAttribute('data-chatgpt-selection-message-id')||null;
  // An iframe must be a descendant of exactly one public native assistant
  // row. Bind to the preceding user, never the latest turn by timestamp.
  // Ambiguous/virtualized rows without stable explicit IDs stay unverified.
  function frameTurn(frame){
    if(!frame?.isConnected||!frame.closest("main"))return null;
    const users=roleRows("user"),assistants=roleRows("assistant");
    const owners=assistants.filter(n=>n.contains(frame));
    if(owners.length!==1)return null;
    return nativeTurn(owners[0],users,assistants);
  }
  function nativeTurn(assistant,users=roleRows("user"),assistants=roleRows("assistant")){
    if(!assistants.includes(assistant)||!assistant.closest("main"))return null;
    const user=users.filter(n=>n.compareDocumentPosition(assistant)&Node.DOCUMENT_POSITION_FOLLOWING).at(-1);
    if(!user||user.closest("main")!==assistant.closest("main")||user.contains(assistant)||assistant.contains(user))return null;
    // Do not skip a closer, currently hidden/unrecognized user row and
    // accidentally give its tool to an earlier visible user.
    const possibleUsers=assistant.closest("main").querySelectorAll(slotSelector("user")+','+roleAttr("user")+','+legacyRole("user"));
    if([...possibleUsers].some(n=>!user.contains(n)&&!n.contains(user)&&
      (user.compareDocumentPosition(n)&Node.DOCUMENT_POSITION_FOLLOWING)&&
      (n.compareDocumentPosition(assistant)&Node.DOCUMENT_POSITION_FOLLOWING)))return null;
    const userId=messageId(user),assistantId=messageId(assistant),all=[...users,...assistants];
    if(!userId||!assistantId||userId===assistantId||userId.length>512||assistantId.length>512||
      all.filter(n=>messageId(n)===userId).length!==1||all.filter(n=>messageId(n)===assistantId).length!==1)return null;
    return {user,assistant,userId,assistantId};
  }
  function sameMessage(a,b){
    if(!a||!b)return false;if(a===b)return true;
    const ak=nativeKeys(a),bk=nativeKeys(b),am=ak.filter(k=>k.startsWith('message:')),bm=bk.filter(k=>k.startsWith('message:'));
    return am.length&&bm.length?am.some(k=>bm.includes(k)):ak.some(k=>bk.includes(k));
  }
  const snapshot=rows=>({nodes:new Set(rows),keys:new Set(rows.flatMap(nativeKeys))});
  function mark(){
    const users=roleRows("user"),assistants=roleRows("assistant"),user=users.at(-1)||null,assistant=assistants.at(-1)||null;
    return {user,assistant,userId:messageId(user),assistantId:messageId(assistant),priorUsers:snapshot(users),priorAssistants:snapshot(assistants)};
  }
  function distinct(e,prior,id,seen){
    if(!e||e===prior||id&&messageId(e)===id||seen?.nodes.has(e)||nativeKeys(e).some(k=>seen?.keys.has(k)))return false;
    return !prior?.isConnected||!!(prior.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING);
  }
  const notAuthored='button,[role=button],script,style,template,noscript,[hidden],[aria-hidden=true],[inert],#pla-companion-entry,[data-testid*="copy"],[data-testid*="feedback"]';
  // Read full authored content even when a native bubble is visually clamped.
  // Preserve actual text/line breaks; never use fuzzy or substring matching.
  const approvalSelector='[data-testid="tool-approval"],[data-codex-approval-surface="true"]';
  const assistantNonProse='[data-interrupted],[data-message-author-role="tool"],[data-testid="tool-call"],[data-testid="connector-call"],[data-testid="cot-v5-tool-icon-pile"],span[class*="tool-message"],'+approvalSelector;
  function plain(root,extra="",visibleOnly=false){
    let text="";
    const newline=()=>{if(text&&!text.endsWith("\n"))text+="\n";};
    const walk=n=>{
      if(n.nodeType===Node.TEXT_NODE){text+=n.nodeValue;return;}
      if(n.nodeType!==Node.ELEMENT_NODE||n!==root&&(n.matches(notAuthored)||extra&&n.matches(extra)))return;
      if(visibleOnly){const s=getComputedStyle(n);if(s.display==="none"||["hidden","collapse"].includes(s.visibility)||Number(s.opacity)===0||n.matches('details:not([open]),[aria-hidden=true],[hidden],[inert]'))return;}
      if(n.tagName==="BR"){text+="\n";return;}
      const block=n!==root&&/^(DIV|P|LI|PRE|BLOCKQUOTE|TR|H[1-6])$/.test(n.tagName);
      if(block)newline();
      for(const child of n.childNodes)walk(child);
      if(n!==root&&/^(TD|TH)$/.test(n.tagName)&&n.nextElementSibling)text+=" | ";
      if(block)newline();
    };
    if(root)walk(root);return text.trim();
  }
  function outerParts(node,selector,reject){
    if(!node)return [];
    return [...node.querySelectorAll(selector)].filter(part=>{
      if(part.closest(notAuthored)||reject?.(part))return false;
      const parent=part.parentElement?.closest(selector);
      return !parent||parent===node||!node.contains(parent);
    });
  }
  function userText(node){
    const bodies=outerParts(node,'[data-message-content],.whitespace-pre-wrap,[data-user-message-text]');
    if(bodies.length)return bodies.map(n=>plain(n)).filter(Boolean).join("\n");
    const bubbles=outerParts(node,'[data-user-message-bubble]');
    return bubbles.length?bubbles.map(n=>plain(n)).filter(Boolean).join("\n"):plain(node);
  }
  function ownedReceiptText(node){
    const bodies=outerParts(node,'[data-message-content],.whitespace-pre-wrap,[data-user-message-text]');
    const bubbles=outerParts(node,'[data-user-message-bubble]');
    const roots=bodies.length?bodies:bubbles.length?bubbles:[node];
    return roots.map(n=>logicalLines(n,notAuthored)).join("\n");
  }
  function assistantParts(node){
    const selector='.markdown,[data-markdown-text-style="assistant-message"],[data-message-content]';
    if(node?.matches(selector)&&!node.closest(notAuthored+','+assistantNonProse))return [node];
    return outerParts(node,selector,part=>!!part.closest(assistantNonProse));
  }
  function assistantText(node){
    const parts=assistantParts(node);
    if(parts.length)return parts.map(n=>plain(n,assistantNonProse)).filter(Boolean).join("\n\n");
    return node?.matches(roleAttr("assistant"))&&!node.closest(assistantNonProse)?plain(node,assistantNonProse):"";
  }
  // Goal only, after the user has armed it and is actually submitting a
  // native draft. Snapshot only the rendered prior rows in the same main
  // transcript. No lazy loading, hidden state, links, attachments or tools.
  function goalReference(baseline){
    const candidates=[...[...(baseline?.priorUsers?.nodes||[])].map(node=>({node,role:"user"})),...[...(baseline?.priorAssistants?.nodes||[])].map(node=>({node,role:"assistant"}))];
    candidates.sort((a,b)=>a.node===b.node?0:a.node.compareDocumentPosition(b.node)&Node.DOCUMENT_POSITION_FOLLOWING?-1:1);
    const main=(baseline?.user||baseline?.assistant)?.closest("main,[role=main]")||null;
    const allowed=candidates.filter(({node})=>{
      if(!main||!node.isConnected||node.closest("main,[role=main]")!==main||node.closest('nav,aside,[role=navigation],[role=dialog],'+notAuthored))return false;
      for(let p=node;p;p=p.parentElement){const s=getComputedStyle(p);if(s.display==="none"||["hidden","collapse"].includes(s.visibility)||Number(s.opacity)===0)return false;if(p===main)break;}
      return true;
    });
    const first=allowed.find(row=>row.role==="user"),selected=[...new Set([...(first?[first]:[]),...allowed.slice(-(first?23:24))])];
    const kept=[];let chars=0,clipped=0;
    // Protect the first rendered user request, then newest references.
    for(const row of [...(first?[first]:[]),...selected.filter(r=>r!==first).reverse()]){
      const {node,role}=row;
      const parts=role==="assistant"?assistantParts(node):outerParts(node,'[data-message-content],.whitespace-pre-wrap,[data-user-message-text],[data-user-message-bubble]');
      const roots=parts.length?parts:node.matches(roleAttr(role))?[node]:[];
      let content=roots.filter(n=>{
        for(let p=n;p&&p!==node;p=p.parentElement){const s=getComputedStyle(p);if(s.display==="none"||["hidden","collapse"].includes(s.visibility)||Number(s.opacity)===0||p.matches('details:not([open]),'+notAuthored+','+assistantNonProse))return false;}
        return true;
      }).map(n=>plain(n,assistantNonProse,true)).filter(Boolean).join("\n\n");
      if(!content)continue;
      const originalLength=content.length,limit=Math.min(4000,10000-chars);
      if(limit<256&&content.length>limit||limit<=0)continue;
      if(content.length>limit){const marker="\n[历史文本有省略]\n",half=Math.floor((limit-marker.length)/2);content=content.slice(0,half)+marker+content.slice(-(limit-marker.length-half));}
      if(content.length<originalLength)clipped++;
      chars+=content.length;kept.push({row,role,content});
    }
    kept.sort((a,b)=>allowed.indexOf(a.row)-allowed.indexOf(b.row));
    return {messages:kept.map(({role,content})=>({role,content})),omitted:candidates.length-kept.length,clipped};
  }
  function acceptedUser(baseline,expected,diagnostics={}){
    const user=roleNode("user");
    diagnostics.shape=!user?"none":user.matches(slotSelector("user"))?"search_unit":user.matches(roleAttr("user"))?"message_role":"legacy_turn";
    if(!user){diagnostics.reason="no_user_row";return null;}
    if(!distinct(user,baseline.user,baseline.userId,baseline.priorUsers)){diagnostics.reason="old_user_row";return null;}
    const text=userText(user);
    const wanted=normalize(expected);
    if(normalize(text)!==wanted){
      const owned=baseline.ownedNative,logical=owned?ownedReceiptText(user):null;
      const exact=owned&&normalize(logical)===wanted;
      const escaped=owned?.markdown===true&&[logical,text].some(v=>normalize(unescapeNativeMarkdown(v))===wanted);
      if(!exact&&!escaped){diagnostics.reason="text_mismatch";return null;}
    }
    diagnostics.reason="confirmed";return user;
  }
  // A user is submitting via the native control, not PLA. No assumptions
  // about the extension's mount geometry or an enabled automated send button.
  function captureIntent(editor,diagnostics={}){
    const reject=reason=>{diagnostics.reason=reason;return null;};
    if(!editor||resolve()!==editor||!writable(editor))return reject("editor");
    const surface=scope(editor);if(!surface)return reject("surface");
    if(attachments(surface).blocked)return reject("attachment");
    if(stopControls(editor).length)return reject("busy");
    const initial=draft(editor);
    if(!normalize(initial))return reject("draft_required");
    if(initial.length>12000)return reject("too_long");
    diagnostics.reason="ready";return {editor,surface,initial,...mark()};
  }
  const turnBoundary='article[data-turn],[data-testid^="conversation-turn-"],[data-turn-key]';
  const finalSelector='[data-testid="copy-turn-action-button"],[data-testid="good-response-turn-action-button"],[data-testid="bad-response-turn-action-button"],[data-testid="copy-response-button"],[aria-label="Copy response" i],[aria-label="复制回复"],[aria-label="复制回答"],[aria-label="Good response" i],[aria-label="Bad response" i],[aria-label="好评"],[aria-label="差评"]';
  function finalAction(turn,assistant){
    const layout=e=>{
      if(!e.isConnected||e.closest('[hidden],[aria-hidden=true],[inert]'))return false;
      const r=e.getBoundingClientRect(),s=getComputedStyle(e);
      // Native action bars often use opacity:0 until hover; layout/semantic
      // availability is evidence, not whether the user hovered this answer.
      return r.width>0&&r.height>0&&s.display!=="none"&&!["hidden","collapse"].includes(s.visibility);
    };
    return [...turn.querySelectorAll(finalSelector)].some(e=>e.matches('button,[role=button]')&&layout(e)&&usable(e)&&(assistant.contains(e)||!!(assistant.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING))&&!e.closest(roleAttr("user")+','+slotSelector("user")+',.markdown,[data-markdown-text-style],'+assistantNonProse));
  }
  function turnScopes(assistant,user){
    // A response toolbar can be a sibling of the message/article inside a
    // shell turn. Walk only explicit native turn envelopes, and refuse any
    // envelope containing a different user or assistant. No history fallback.
    const users=roleRows("user"),assistants=roleRows("assistant"),scopes=[assistant];
    for(let node=assistant.parentElement;node;node=node.parentElement){
      if(!node.matches(turnBoundary))continue;
      if(assistants.some(a=>a!==assistant&&node.contains(a))||users.some(u=>u!==user&&node.contains(u)))break;
      scopes.push(node);
    }
    return scopes;
  }
  function turnActivity(turn){
    // Public rendered activity markers only, no private model state and no
    // tool arguments/results in a judge prompt. Count/length changes reset
    // the stability window even when final prose has not changed.
    const selector='[data-message-author-role="tool"],[data-testid="tool-call"],[data-testid="connector-call"],[data-testid="cot-v5-tool-icon-pile"],span[class*="tool-message"],[data-interrupted],div.pointer-events-none.contents,'+approvalSelector;
    const nodes=[...turn.querySelectorAll(selector)].filter(n=>!n.parentElement?.closest(selector)&&!n.closest('[hidden],[aria-hidden=true],[inert]'));
    const busySelector='[aria-busy=true],[data-streaming=true],[data-is-streaming=true],'+approvalSelector;
    const busy=turn.matches(busySelector)||[...turn.querySelectorAll(busySelector)].some(n=>!n.closest('[hidden],[aria-hidden=true],[inert]'));
    return {busy,activity:nodes.map(n=>String((n.textContent||"").length)).join(",")};
  }
  function observe(baseline,expected,surfaceFor=scope,transient=false,proof=null,receipt=null){
    if(visibleAll(failSelector).length)return {state:transient?"waiting":"unsafe",reason:"page_error"};
    const editor=resolve(),stops=stopControls(editor);
    if(stops.length>1)return {state:transient?"waiting":"unsafe",reason:"ambiguous_stop"};
    const life=baseline.lifecycle||={};
    if(stops.length===1)life.sawStop=true;
    const assistant=roleNode("assistant"),exactUser=acceptedUser(baseline,expected);
    // Some temporary chats remove the user row at completion. Only a
    // previously committed receipt in the pristine dedicated helper may
    // bridge this render change, with a witnessed generation and one new
    // assistant. A different visible user row always vetoes the fallback.
    const retained=!!receipt?.user&&!exactUser&&!roleNode("user")&&!baseline.user&&!baseline.assistant&&life.sawStop&&roleRows("assistant").length===1&&(!receipt.assistant||sameMessage(assistant,receipt.assistant));
    const user=exactUser||(retained?receipt.user:null),accepted=!!user;
    const fresh=accepted&&distinct(assistant,baseline.assistant,baseline.assistantId,baseline.priorAssistants)&&(retained||!!(user.compareDocumentPosition(assistant)&Node.DOCUMENT_POSITION_FOLLOWING));
    if(accepted&&life.sawStop&&!life.user){life.user=user;life.userKeys=nativeKeys(user);}
    const sameUser=accepted&&(life.user===user||life.userKeys?.length&&nativeKeys(user).some(k=>life.userKeys.includes(k)));
    if(stops.length===1)return {state:"generating",accepted,user,assistant:fresh?assistant:null,reason:"native_stream",witnessed:true};
    if(!fresh)return {state:"waiting",accepted,reason:accepted?"assistant_not_new":"user_not_confirmed"};
    const scopes=turnScopes(assistant,user),turn=scopes.at(-1);
    if(turn.matches('[data-interrupted=true]')||turn.querySelector('[data-interrupted=true],'+failSelector))return {state:"unsafe",reason:"interrupted"};
    const activity=turnActivity(turn);
    if(activity.busy||[...document.querySelectorAll(approvalSelector)].some(e=>rect(e)&&e.querySelector('button:not([disabled])')))return {state:"tool_busy",accepted,user,assistant,activity:activity.activity,reason:"turn_busy"};
    const done=scopes.some(scope=>finalAction(scope,assistant));
    // The observation contract is independent from the composer mounting.
    // Positive proof of the new response's terminal may open the judge;
    // expiry, native input edits and capture/submit still gate continuation.
    const surface=editor&&surfaceFor(editor);
    const composerBusy=editor&&(hasDraft(editor)||surface&&attachments(surface).blocked||sendControls(editor).some(usable));
    // While a user drafts a new instruction, an already stabilized source
    // can still be checked. Drafting is not a new reply or send permission.
    const prior=!!proof&&sameMessage(user,proof.user)&&sameMessage(assistant,proof.assistant)&&activity.activity===proof.activity&&(done||proof.terminal==="idle_edge"&&life.sawStop&&sameUser);
    if(composerBusy&&!prior)return {state:"waiting",accepted,user,assistant,activity:activity.activity,reason:"composer_not_ready"};
    // New native renderers may not expose any of the response-action
    // selectors. Only a witnessed local generation, the same exact
    // accepted question, a positive idle voice control and authored
    // reply content can be a *candidate*. Callers apply a longer quiet
    // window and revalidate the evidence before every side effect.
    const voice=idleVoice(editor);
    const edge=!done&&!!life.sawStop&&!!sameUser&&(!!voice||composerBusy&&prior)&&!!assistantText(assistant).trim();
    const readiness={witnessed:!!life.sawStop,idleVoice:!!voice,action:done};
    if(!done&&!edge)return {state:"waiting",accepted,user,assistant,activity:activity.activity,reason:"terminal_missing",readiness};
    return {state:"settled",accepted:true,user,assistant,activity:activity.activity,terminal:done?"action":"idle_edge",reason:done?"terminal_candidate":"idle_edge_candidate",readiness};
  }
  function capture(first,surfaceFor=scope,diagnostics={}){
    const reject=reason=>{diagnostics.reason=reason;return null;};
    const editor=resolve(),surface=editor&&surfaceFor(editor);
    if(!writable(editor))return reject("editor");
    if(!surface)return reject("surface");
    if(attachments(surface).blocked)return reject("attachment");
    if(hasDraft(editor)!==first)return reject(first?"draft_required":"draft_present");
    if(stopControls(editor).length)return reject("busy");
    if(visibleAll(failSelector).length)return reject("visible_error");
    const sends=sendControls(editor);
    if(first?(sends.length!==1||!usable(sends[0])||!surface.contains(sends[0])):sends.some(usable))return reject("send");
    diagnostics.reason="ready";
    return {editor,surface,initial:draft(editor),...mark()};
  }
  // A queued Plan owns a separately authored draft, not the in-flight turn.
  // Do not send or read that turn into the planner; retain only its native
  // message identity and witnessed generation for a later delivery boundary.
  function captureQueuedPlan(surfaceFor=scope,diagnostics={}){
    const reject=reason=>{diagnostics.reason=reason;return null;};
    const editor=resolve(),surface=editor&&surfaceFor(editor);
    if(!writable(editor)||!surface)return reject("editor");
    if(attachments(surface).blocked)return reject("attachment");
    if(visibleAll(failSelector).length)return reject("visible_error");
    const initial=draft(editor),user=roleNode("user");
    if(!initial.trim()||initial.length>12000)return reject("draft_required");
    if(stopControls(editor).length!==1||!user)return reject("busy");
    diagnostics.reason="ready";
    return {editor,surface,initial,queued:true,...mark()};
  }
  function queuedDraft(anchor,surfaceFor=scope){
    const editor=resolve(),surface=editor&&surfaceFor(editor);
    return !!anchor?.queued&&writable(editor)&&!!surface&&!attachments(surface).blocked&&!visibleAll(failSelector).length&&
      sameMessage(anchor.user,roleNode("user"))&&draft(editor)===anchor.initial&&editorMatches(editor,anchor.initial);
  }
  function queuedBoundary(anchor,surfaceFor=scope){
    const editor=resolve(),surface=editor&&surfaceFor(editor),user=roleNode("user"),assistant=roleNode("assistant");
    if(!anchor?.queued||!sameMessage(anchor.user,user)||visibleAll(failSelector).length)return {state:"unsafe"};
    if(!writable(editor)||!surface||attachments(surface).blocked||stopControls(editor).length||!assistant||
      !(user.compareDocumentPosition(assistant)&Node.DOCUMENT_POSITION_FOLLOWING))return {state:"waiting"};
    const scopes=turnScopes(assistant,user),turn=scopes.at(-1);
    if(turn.matches('[data-interrupted=true]')||turn.querySelector('[data-interrupted=true],'+failSelector))return {state:"unsafe"};
    const activity=turnActivity(turn),sends=sendControls(editor);
    if(activity.busy||[...document.querySelectorAll(approvalSelector)].some(e=>rect(e)&&e.querySelector('button:not([disabled])'))||
      sends.length!==1||!usable(sends[0])||!surface.contains(sends[0]))return {state:"waiting"};
    const text=assistantText(assistant);
    if(!text.trim())return {state:"waiting"};
    // This draft is nonempty, so a positive idle Send (rather than the empty
    // composer voice control) is the only allowed fallback after the witnessed
    // Stop. The caller applies the longer quiet window and rechecks on permit.
    return {state:"settled",user,assistant,activity:activity.activity,text,terminal:scopes.some(s=>finalAction(s,assistant))?"action":"idle_edge"};
  }
  // One insertion and at most one click. No retry of an uncertain submission.
  // 'current' is checked before insertion and throughout the asynchronous wait.
  function insertLiteral(editor,text){
    // Native rich-text edit, with literal text nodes and explicit hard
    // breaks; no HTML interpretation of user data or synthetic clipboard.
    // A textarea/plaintext-only editor uses the native text operation.
    if(editor.matches('textarea,[contenteditable="plaintext-only"]'))return document.execCommand("insertText",false,text);
    const fragment=document.createElement("span");
    text.replace(/\r\n?/g,"\n").split("\n").forEach((line,index)=>{
      if(index)fragment.append(document.createElement("br"));
      fragment.append(document.createTextNode(line));
    });
    return document.execCommand("insertHTML",false,fragment.innerHTML);
  }
  async function submitOwnedDraft(text,baseline,current,surfaceFor,writing,delivery){
    const fail=reason=>{delivery.failure?.(reason);return false;};
    if(typeof text!=="string"||!text.trim()||text.length>24000||!current()||!baseline||normalize(baseline.initial)!==""&&!delivery.allowNonempty)return fail("preflight_changed");
    const editor=baseline.editor,surface=surfaceFor(editor);
    if(resolve()!==editor||!writable(editor)||draft(editor)!==baseline.initial||!editorMatches(editor,baseline.initial)||!surface||attachments(surface).blocked||stopControls(editor).length||visibleAll(failSelector).length)return fail("preflight_changed");
    const value=baseline.initial+text;
    if(value.length>24000)return fail("preflight_changed");
    // Insertion is attempted exactly once. The real draft, not execCommand's
    // return value or the survival of its old DOM node, proves the write.
    writing(true);
    try{
      editor.focus();
      if(editor.matches('textarea'))editor.setSelectionRange(0,editor.value.length);
      else{const r=document.createRange();r.selectNodeContents(editor);const selection=window.getSelection();if(!selection)return fail("insert_failed");selection.removeAllRanges();selection.addRange(r);if(!selection.rangeCount||!editor.contains(selection.anchorNode)||!editor.contains(selection.focusNode))return fail("preflight_changed");}
      if(document.activeElement!==editor||!current()||resolve()!==editor)return fail("preflight_changed");
      delivery.inserting?.();
      insertLiteral(editor,value);
    }catch{return fail("insert_failed");}finally{writing(false);}
    const deadline=Date.now()+15000;
    let reported=false,permitted=false,waitingModel=false,last="draft_missing";
    while(Date.now()<deadline){
      if(!current())return fail("mode_changed");
      if(visibleAll(failSelector).length)return fail("native_error");
      const active=resolve(),container=active&&surfaceFor(active);
      if(stopControls(active).length)return fail("native_busy");
      if(container&&attachments(container).blocked)return fail("attachment");
      if(!active||!container||!writable(active))last="editor_missing";
      else if(!editorMatches(active,value)){
        if(hasDraft(active)||normalize(logicalLines(active)))return fail(draftFailure(active,value));
        last="draft_missing";
      }else{
        // A newly mounted composer is acceptable only in the same owned
        // document, with the whole draft intact. Never reinsert into it.
        if(!reported){reported=true;await delivery.stage?.("draft_inserted");continue;}
        const sends=sendControls(active);
        if(sends.length>1)return fail("send_ambiguous");
        if(!sends.length||!container.contains(sends[0]))last="send_missing";
        else if(!usable(sends[0]))last="send_disabled";
        else if(delivery.ready&&!delivery.ready()){
          // Model/composer initialization may restart during native insertion.
          // Wait before the send permit; after a consumed permit fail closed.
          if(permitted)return fail("native_initializing");
          last="native_initializing";
          if(!waitingModel){waitingModel=true;await delivery.stage?.("draft_waiting_model");}
        }
        else if(!permitted){
          if(!await delivery.authorize())return fail("permit_refused");
          permitted=true;continue; // resolve and verify afresh after the await
        }else{
          // No await separates this final exact draft/unique control check
          // from the one native click. A consumed permit is never retried.
          baseline.ownedNative={markdown:active.matches("[data-composer-markdown]")&&!!active.closest("form[data-chatgpt-composer]")};
          delivery.clicking?.();
          writing(true);
          try{sends[0].click();noteGeneration(baseline);return true;}
          catch{return fail("click_error");}finally{writing(false);}
        }
      }
      await new Promise(r=>setTimeout(r,50));
    }
    return fail(last);
  }
  async function submit(text,baseline,current,surfaceFor=scope,writing=()=>{},delivery=null){
    if(delivery)return submitOwnedDraft(text,baseline,current,surfaceFor,writing,delivery);
    // Main automatic continuation already holds its one-use advance permit.
    // Use the same literal writer and verification for its empty composer.
    // Leave ordinary user sends and the nonempty Plan/Loop append path intact.
    if(baseline&&normalize(baseline.initial)==="")return submitOwnedDraft(text,baseline,current,surfaceFor,writing,{authorize:async()=>current()});
    if(typeof text!=="string"||!text.trim()||text.length>24000||!current()||resolve()!==baseline.editor||!writable(baseline.editor)||draft(baseline.editor)!==baseline.initial)return false;
    const editor=baseline.editor;
    if(!surfaceFor(editor)||attachments(surfaceFor(editor)).blocked||stopControls(editor).length||visibleAll(failSelector).length)return false;
    const value=baseline.initial+text;
    if(value.length>24000)return false;
    writing(true);
    try{
      editor.focus();
      if(editor.matches('textarea'))editor.setSelectionRange(editor.value.length,editor.value.length);
      else{const r=document.createRange();r.selectNodeContents(editor);r.collapse(false);const selection=window.getSelection();if(!selection)return false;selection.removeAllRanges();selection.addRange(r);}
      if(document.activeElement!==editor||!current()||resolve()!==editor||!document.execCommand('insertText',false,text))return false;
    }catch{return false;}finally{writing(false);}
    const ready=()=>current()&&resolve()===editor&&writable(editor)&&normalize(draft(editor))===normalize(value)&&!stopControls(editor).length&&!visibleAll(failSelector).length;
    for(let attempt=0;attempt<40;attempt++){
      if(!ready())return false;
      const surface=surfaceFor(editor),sends=sendControls(editor);
      if(!surface||attachments(surface).blocked||sends.length>1)return false;
      if(sends.length===1&&surface.contains(sends[0])&&usable(sends[0])){
        writing(true);try{sends[0].click();noteGeneration(baseline);return true;}finally{writing(false);}
      }
      await new Promise(r=>setTimeout(r,50));
    }
    return false;
  }
  globalThis.PlaDom={resolve,scope,writable,rect,viewportRect,visibleAll,usable,draft,hasDraft,normalize,attachments,roleNode,messageId,frameTurn,nativeTurn,mark,captureIntent,goalReference,acceptedUser,assistantText,assistantParts,capture,captureQueuedPlan,queuedDraft,queuedBoundary,observe,submit,noteGeneration,sendControls,stopControls,sendSelector,stopSelector,failSelector,sameMessage};
})();
