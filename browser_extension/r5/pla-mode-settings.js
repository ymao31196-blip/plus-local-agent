// Runs only in the extension's own side panel. No direct page mutation.
(()=>{
  const $=id=>document.getElementById('pla-ms-'+id), container=document.getElementById('pla-mode-settings');
  const prompts=['prompt','objectivePrompt','loopPrompt','planPrompt'];
  let current=null,busy=false,catalog=null;
  function note(text){$('status').textContent=text;}
  const option=(value,label)=>{const o=document.createElement('option');o.value=value;o.textContent=label;return o;};
  function efforts(preferred){
    const model=catalog?.models?.find(x=>x.id===$('helperModel').value);
    $('helperReasoning').replaceChildren();
    for(const e of model?.efforts||[])$('helperReasoning').append(option(e,e));
    if(!model?.efforts?.length||!model.efforts.includes(preferred))$('helperReasoning').append(option(preferred,preferred+'（原设置）'));
    $('helperReasoning').value=preferred;
    $('helperReasoning').disabled=catalog?.state!=='ready'||!model?.efforts?.length;
  }
  function models(preferred,effort){
    $('helperModel').replaceChildren();
    for(const m of catalog?.models||[])$('helperModel').append(option(m.id,m.label));
    if(!catalog?.models?.some(x=>x.id===preferred))$('helperModel').append(option(preferred,preferred+'（当前保存值，未核验）'));
    $('helperModel').value=preferred;
    $('helperModel').disabled=catalog?.state!=='ready'||!catalog?.models?.length;
    efforts(effort);
  }
  function show(data,replace){
    if(!data?.settings||!data?.revision||!data?.catalog)throw Error('invalid_response');
    const preferred=replace?data.settings.helperModel:$('helperModel').value;
    const effort=replace?data.settings.helperReasoning:$('helperReasoning').value;
    catalog=data.catalog;
    if(replace){
      current=data;for(const key of prompts)$(key).value=data.settings[key];
      $('planMaxStages').value=data.settings.planMaxStages;
      $('automaticApp').value=data.settings.automaticApp;
      for(const key of ['goalRoundLimit','loopRoundLimit'])$(key).value=data.settings[key]??'';
    }
    models(preferred,effort);
    $('fields').disabled=!current;
    note(catalog.state==='pending'?'正在读取账号模型；请保持已打开的 ChatGPT 页面空闲，稍后刷新。':catalog.state==='ready'?'已读取引擎设置和账号模型目录。':'设置已读取；暂无经过核验的账号模型目录。');
  }
  async function request(action,body={},replace=true){
    if(busy)return;busy=true;$('save').disabled=$('load').disabled=$('catalog').disabled=true;
    try{const result=await chrome.runtime.sendMessage({type:'pla_mode_settings_r5',action,body});
      if(!result?.ok)throw Error(result?.data?.error||result?.error||'engine_unavailable');
      show(result.data,replace);if(action==='save')note('已保存。后续辅助会话使用新配置。');
    }catch(e){note('未保存 / 无法读取：'+String(e.message||e).slice(0,120));}
    finally{busy=false;$('save').disabled=$('load').disabled=$('catalog').disabled=false;}
  }
  container.addEventListener('toggle',()=>{if(container.open&&!current)void request('get');});
  $('load').addEventListener('click',e=>{if(e.isTrusted&&(!current||confirm('重新读取并放弃未保存的修改？')))void request('get');});
  $('catalog').addEventListener('click',async e=>{if(!e.isTrusted)return;await request('refresh_catalog',{},!current);});
  $('helperModel').addEventListener('change',()=>{const model=catalog?.models?.find(x=>x.id===$('helperModel').value);efforts(model?.efforts?.includes($('helperReasoning').value)?$('helperReasoning').value:(model?.efforts?.[0]||current.settings.helperReasoning));});
  $('save').addEventListener('click',e=>{
    if(!e.isTrusted||!current||busy)return;
    const settings=Object.fromEntries(prompts.map(key=>[key,$(key).value.trim()]));
    settings.helperModel=$('helperModel').value;settings.helperReasoning=$('helperReasoning').value;settings.planMaxStages=Number($('planMaxStages').value);
    settings.automaticApp=$('automaticApp').value;
    for(const key of ['goalRoundLimit','loopRoundLimit']){if(!$(key).checkValidity()){note('最大轮数应为 1–10000 或留空。');return;}settings[key]=$(key).value===''?null:Number($(key).value);}
    if(prompts.some(key=>!settings[key])||!$('planMaxStages').checkValidity()){note('提示词不能为空，阶段数应在 2–12 内。');return;}
    if(JSON.stringify(settings)!==JSON.stringify(current.settings)&&!confirm('保存全局设置？若续发策略变化，旧待发送草稿将撤销。'))return;
    void request('save',{revision:current.revision,settings});
  });
})();
