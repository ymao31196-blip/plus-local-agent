// Shared public conversation identity. A digest identifies a web route, not
// proof of a MCP session. The Native Host remains authoritative for binding.
(() => {
  const hex=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
  const pathId=path=>/^\/(?:g\/[^/]+\/)?c\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/.exec(path)?.[1]||null;
  function mainId(value){
    try{
      const u=new URL(value);
      return u.origin==='https://chatgpt.com'&&!u.searchParams.has('temporary-chat')&&!u.searchParams.has('pla-judge')?pathId(u.pathname):null;
    }catch{return null;}
  }
  async function digest(id){
    if(!id)return null;
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode('openai-session-v1:'+id))),b=>b.toString(16).padStart(2,'0')).join('');
  }
  const routeOf=url=>digest(mainId(url));
  function topDocument(sender){
    try{return Number.isInteger(sender.tab?.id)&&typeof sender.documentId==='string'&&!!sender.documentId&&sender.frameId===0&&new URL(sender.url).origin==='https://chatgpt.com'&&(!sender.documentLifecycle||sender.documentLifecycle==='active');}catch{return false;}
  }
  async function sourceTab(tabs,tab,route,exact=null){
    let t;
    try{t=await tabs.get(tab);}catch{return {ok:false,reason:'source_tab_unavailable'};}
    if(!t||typeof t.url!=='string')return {ok:false,reason:'source_tab_unavailable'};
    if(t.pendingUrl||t.discarded)return {ok:false,reason:'source_navigation_pending'};
    if(exact?t.url!==exact:await routeOf(t.url)!==route)return {ok:false,reason:'source_route_changed'};
    return {ok:true,url:t.url};
  }
  // MessageSender.url can be stale after a native SPA transition. The live
  // tab, a reply from its exact original document, and a second live URL check
  // must agree. No active-tab lookup or foreground requirement.
  async function verifyDocument(tabs,sender,route,op='session_route_check',extra={}){
    if(!topDocument(sender)||!hex(route))return false;
    const tab=sender.tab.id,first=await sourceTab(tabs,tab,route);
    if(!first.ok)return false;
    try{
      const proof=await tabs.sendMessage(tab,{op,route,url:first.url,...extra},{documentId:sender.documentId});
      return proof?.ok===true&&(await sourceTab(tabs,tab,route,first.url)).ok;
    }catch{return false;}
  }
  globalThis.PlaSessionIdentity={hex,pathId,mainId,digest,routeOf,topDocument,sourceTab,verifyDocument};
  if(typeof module!=='undefined')module.exports=globalThis.PlaSessionIdentity;
})();
