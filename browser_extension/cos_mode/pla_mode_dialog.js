/* PLA presentation-only dialog. No bridge, scheduler, or native send authority. */
function createPlaModeDialogs(getRoot) {
  let active = null;
  function cancel() { if (active) active.finish(null); }
  function open({title, message='', value=null, action='确认'}) {
    if (active) return Promise.resolve(null);
    const root = getRoot();
    if (!(root instanceof ShadowRoot) || !root.host.isConnected) return Promise.resolve(null);
    return new Promise(resolve => {
      const previous=root.activeElement || document.activeElement;
      const dialog=document.createElement('dialog');
      dialog.className='pla-mode-dialog';
      dialog.setAttribute('aria-label',title);
      const head=document.createElement('div'); head.className='pla-dialog-head';
      const eyebrow=document.createElement('span'); eyebrow.className='pla-dialog-eyebrow'; eyebrow.textContent='PLA · 工作流';
      const heading=document.createElement('h2'); heading.textContent=title; head.append(eyebrow,heading);
      const body=document.createElement('div'); body.className='pla-dialog-body';
      if (message) {const desc=document.createElement('div');desc.className='pla-dialog-description';desc.textContent=message;body.append(desc);}
      let editor=null;
      if(value!==null) {
        editor=document.createElement('textarea');editor.value=value;editor.maxLength=16000;
        editor.placeholder='输入完整目标和验收条件…';editor.setAttribute('aria-label','目标内容');
        body.append(editor);
      }
      const foot=document.createElement('div'); foot.className='pla-dialog-actions';
      const cancelButton=document.createElement('button');cancelButton.type='button';cancelButton.textContent='取消';
      const submit=document.createElement('button');submit.type='button';submit.className='pla-dialog-primary';submit.textContent=action;
      if(editor){const validate=()=>submit.disabled=!editor.value.trim();editor.addEventListener('input',validate);validate();}
      foot.append(cancelButton,submit);dialog.append(head,body,foot);root.append(dialog);
      let settled=false;
      function finish(value) {
        if(settled)return;settled=true;active=null;
        try{if(dialog.open)dialog.close();}catch{}
        dialog.remove();window.removeEventListener('pagehide',onHide);
        if(previous?.isConnected)previous.focus({preventScroll:true});
        resolve(value);
      }
      const onHide=()=>finish(null);
      active={finish};window.addEventListener('pagehide',onHide,{once:true});
      // Editing a workflow is not editing or sending the native chat draft.
      for (const type of ['keydown','keyup','beforeinput','input']) dialog.addEventListener(type,event=>event.stopPropagation());
      dialog.addEventListener('cancel',event=>{event.preventDefault();finish(null);});
      dialog.addEventListener('close',()=>finish(null));
      cancelButton.addEventListener('click',event=>{if(event.isTrusted)finish(null);});
      submit.addEventListener('click',event=>{
        if(!event.isTrusted||submit.disabled)return;
        finish(editor?editor.value:true);
      });
      try{dialog.showModal();(editor||cancelButton).focus();}
      catch{finish(null);}
    });
  }
  return Object.freeze({
    cancel,
    isOpen: () => active !== null,
    confirm: async (message,title='确认操作') => (await open({title,message}))===true,
    prompt: (title,value='') => open({title,value,action:'继续'})
  });
}
