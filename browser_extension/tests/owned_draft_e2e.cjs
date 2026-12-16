// Isolated native editor delivery checks; no actual ChatGPT page or network.
const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true});
  try{
    const page=await browser.newPage();
    await page.route('**/*',route=>route.abort());
    await page.setContent('<form data-chatgpt-composer><div id="prompt-textarea" contenteditable="true" style="width:400px;height:60px"></div><button type="button" aria-label="Send" disabled>Send</button></form>');
    await page.addScriptTag({path:path.resolve(__dirname,'../dist/extension/dom_adapter.js')});
    const results=await page.evaluate(async()=>{
      const D=PlaDom,results={};
      for(const scenario of ['rich_paragraphs','remount_after_grant','draft_changed','space_changed','escape_changed','mode_off','ambiguous','permit_refused','grant_then_changed','attachment','markdown_receipt','literal_payload']){
        const text=scenario==='literal_payload'?'Header\n'+JSON.stringify({task:'  preserve  spaces\tand\nindentation',path:'C:\\work\\[x]\\test.py',markup:'<b>& literal </b>',code:'x = "a";\ny = "\\\\"'}):'Literal <b> & JSON\n{"action":"continue"}';
        document.body.innerHTML='<form data-chatgpt-composer><div id="prompt-textarea" contenteditable="true" style="width:400px;height:60px"></div><div id="attachments"></div><button type="button" aria-label="Send" disabled>Send</button></form>';
        let editor=D.resolve(),button=document.querySelector('button'),allowed=true,clicks=0,permits=0,insertions=0,failure=null;
        if(scenario==='markdown_receipt'||scenario==='literal_payload')editor.setAttribute('data-composer-markdown','');
        const onClick=()=>clicks++;
        button.addEventListener('click',onClick);
        const baseline=D.capture(false);
        if(!baseline)throw new Error('capture failed');
        editor.addEventListener('input',()=>{
          if(scenario==='rich_paragraphs'){
            // Native rich-text normalization: two logical lines become two
            // paragraphs. Chromium innerText inserts an additional blank line.
            const lines=editor.innerText.split('\n');
            editor.replaceChildren(...lines.map(line=>{const p=document.createElement('p');p.textContent=line;return p;}));
          }
          if(scenario==='draft_changed')editor.textContent='different draft';
          if(scenario==='space_changed')editor.textContent=text.replace('Literal ','Literal');
          if(scenario==='escape_changed')editor.textContent=text.replace('<','\\<');
          if(scenario==='mode_off')allowed=false;
          if(scenario==='ambiguous'){const second=button.cloneNode(true);second.disabled=false;button.after(second);}
          if(scenario==='attachment')document.querySelector('#attachments').innerHTML='<span>file.pdf</span>';
          button.disabled=false;
        },{once:true});
        const ok=await D.submit(text,baseline,()=>allowed,D.scope,()=>{},{
          inserting:()=>insertions++,failure:value=>failure=value,
          authorize:async()=>{
            permits++;
            if(scenario==='permit_refused')return false;
            if(scenario==='grant_then_changed')editor.textContent='different after grant';
            if(scenario==='remount_after_grant'){
              const next=editor.cloneNode(true);editor.replaceWith(next);editor=next;
              const nextButton=button.cloneNode(true);button.replaceWith(nextButton);button=nextButton;button.addEventListener('click',onClick);
            }
            return true;
          }
        });
        results[scenario]={ok,clicks,permits,insertions,failure,exact:D.normalize(D.draft(editor))===D.normalize(text)};
        if(scenario==='rich_paragraphs')results[scenario].literal=!editor.querySelector('b');
        if(scenario==='literal_payload'){
          results[scenario].literal=!editor.querySelector('b');
          const raw=editor.textContent.replace(/\u00a0/g," ");
          results[scenario].jsonPreserved=JSON.stringify(JSON.parse(raw.slice(raw.indexOf("{"))))===JSON.stringify(JSON.parse(text.slice(text.indexOf("{"))));
        }
        if(scenario==='markdown_receipt'||scenario==='literal_payload'){
          const row=document.createElement('div');row.dataset.messageAuthorRole='user';
          row.textContent=text.replace(/[\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e\n]/g,c=>'\\'+c);
          document.body.append(row);
          results[scenario].escapedReceipt=!!D.acceptedUser(baseline,text);
          const human={...baseline};delete human.ownedNative;
          results[scenario].humanRejected=!D.acceptedUser(human,text);
          row.textContent=row.textContent.replace(scenario==='literal_payload'?'preserve  spaces':'Literal ',scenario==='literal_payload'?'preserve spaces':'Literal');
          results[scenario].changedRejected=!D.acceptedUser(baseline,text);
        }
      }
      return results;
    });
    console.log(JSON.stringify(results));
    if(process.argv.includes('--old-rich-probe')){
      assert.equal(results.rich_paragraphs.ok,false);assert.equal(results.rich_paragraphs.failure,'draft_mismatch');assert.equal(results.rich_paragraphs.clicks,0);
      console.log('REPRO native rich paragraph normalization produces draft mismatch');return;
    }
    assert.equal(results.rich_paragraphs.ok,true);assert.equal(results.rich_paragraphs.clicks,1);assert.equal(results.rich_paragraphs.permits,1);assert.equal(results.rich_paragraphs.literal,true);
    assert.deepEqual(results.remount_after_grant,{ok:true,clicks:1,permits:1,insertions:1,failure:null,exact:true});
    for(const [scenario,failure,permits] of [['draft_changed','draft_mismatch',0],['space_changed','draft_layout_mismatch',0],['escape_changed','draft_escape_mismatch',0],['mode_off','mode_changed',0],['ambiguous','send_ambiguous',0],['permit_refused','permit_refused',1],['grant_then_changed','draft_mismatch',1],['attachment','attachment',0]]){
      assert.equal(results[scenario].ok,false);assert.equal(results[scenario].clicks,0);assert.equal(results[scenario].permits,permits);assert.equal(results[scenario].insertions,1);assert.equal(results[scenario].failure,failure);
    }
    assert.equal(results.markdown_receipt.ok,true);assert.equal(results.markdown_receipt.escapedReceipt,true);assert.equal(results.markdown_receipt.humanRejected,true);assert.equal(results.markdown_receipt.changedRejected,true);
    assert.equal(results.literal_payload.ok,true);assert.equal(results.literal_payload.clicks,1);assert.equal(results.literal_payload.literal,true);assert.equal(results.literal_payload.jsonPreserved,true);assert.equal(results.literal_payload.escapedReceipt,true);assert.equal(results.literal_payload.humanRejected,true);assert.equal(results.literal_payload.changedRejected,true);
    console.log('PASS literal HTML edit, rich paragraph normalization, owned Markdown receipt, remount and eight fail-closed cases');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
