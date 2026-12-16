/* Exact extension ID selected explicitly by the user; no automatic discovery. */
(() => {
  'use strict';
  const input=document.getElementById('pla-cos-peer-id'), status=document.getElementById('pla-cos-peer-status');
  const save=document.getElementById('pla-cos-peer-save'), remove=document.getElementById('pla-cos-peer-remove');
  save.disabled=remove.disabled=true;
  chrome.storage.local.get('plaCosPeerId').then(s=>{
    input.value=s.plaCosPeerId||'';
    save.disabled=remove.disabled=false;
  }).catch(()=>{status.textContent='无法读取设置';});
  save.addEventListener('click',async event=>{
    if(!event.isTrusted)return;
    const id=input.value.trim();
    if(!/^[a-p]{32}$/.test(id)||id===chrome.runtime.id){status.textContent='请输入 CoS 接入版扩展的 32 位 ID';return;}
    if(!confirm('连接此 CoS 扩展？PLA 将读取当前会话的模式和目标，并可在你明确操作后委托 CoS 启动续发。'))return;
    try{await chrome.storage.local.set({plaCosPeerId:id});status.textContent='已保存 ID，等待 CoS 确认';}
    catch{status.textContent='保存未确认';}
  });
  remove.addEventListener('click',async event=>{
    if(!event.isTrusted)return;
    try{await chrome.storage.local.remove('plaCosPeerId');input.value='';status.textContent='已断开 PLA 控制；不会自动停止已运行的 CoS 任务';}
    catch{status.textContent='断开未确认';}
  });
})();
