// Extension-only durable timing anchors. These never store returned/answered
// state, result payloads or task authority. The service worker serializes
// same-conversation observations across documents; storage failure fails grey.
const PLA_RECEIPT_CLOCK_KEY='plaR5ToolReceiptClockV1';
const PLA_RECEIPT_CLOCK_LIMIT=16384;
let plaReceiptClockQueue=Promise.resolve();
function plaClockValidTime(value,now){
  return Number.isSafeInteger(value)&&value>=1577836800000&&value<=now+5000;
}
function plaClockInputs(message,now){
  const here=cleanConversationId(message?.conversationId);
  if(!here||!Array.isArray(message.calls)||!message.calls.length||message.calls.length>200)return null;
  const ids=new Set(),calls=[];
  for(const call of message.calls){
    if(!call||!['pla','cos'].includes(call.source)||typeof call.tool!=='string'||
        !/^[a-z0-9_.-]{1,64}$/i.test(call.tool)||typeof call.messageId!=='string'||!call.messageId||
        call.messageId.length>200||ids.has(call.messageId)||!plaClockValidTime(call.firstSeenAt,now))return null;
    ids.add(call.messageId);
    calls.push({messageId:call.messageId,source:call.source,tool:call.tool,firstSeenAt:Math.min(call.firstSeenAt,now)});
  }
  return {here,calls};
}
async function plaClockHash(here,call){
  const data=new TextEncoder().encode(JSON.stringify([here,call.messageId,call.source,call.tool]));
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),n=>n.toString(16).padStart(2,'0')).join('');
}
function plaClockMerge(records,entries,now){
  if(records===undefined)records={};
  if(!records||typeof records!=='object'||Array.isArray(records))return null;
  const keys=Object.keys(records);
  if(keys.length>PLA_RECEIPT_CLOCK_LIMIT||keys.some(k=>!/^[0-9a-f]{64}$/.test(k)||!plaClockValidTime(records[k],now)))return null;
  const next={...records},anchors=[];
  let count=keys.length,changed=false;
  for(const {key,call} of entries){
    if(!/^[0-9a-f]{64}$/.test(key))return null;
    const old=Object.hasOwn(next,key)?next[key]:null;
    if(old===null&&count>=PLA_RECEIPT_CLOCK_LIMIT){anchors.push({...call,firstSeenAt:null});continue;}
    const firstSeenAt=Math.min(old??call.firstSeenAt,call.firstSeenAt);
    if(old===null)count++;
    if(old!==firstSeenAt){next[key]=firstSeenAt;changed=true;}
    anchors.push({...call,firstSeenAt});
  }
  return {records:next,anchors,changed};
}
async function plaReceiptClockMessage(message,sender){
  const input=plaClockInputs(message,Date.now());
  if(!input||sender?.id!==chrome.runtime.id||sender.frameId!==0||!sender.documentId||
      !Number.isInteger(sender.tab?.id)||conversationFromUrl(sender.url)!==input.here)return {ok:false};
  // Verify the currently mounted tab URL, not caller-provided association.
  const tab=await chrome.tabs.get(sender.tab.id);
  if(conversationFromUrl(tab?.url)!==input.here)return {ok:false};
  const entries=await Promise.all(input.calls.map(async call=>({key:await plaClockHash(input.here,call),call})));
  const run=async()=>{
    const fresh=await chrome.tabs.get(sender.tab.id);
    if(conversationFromUrl(fresh?.url)!==input.here)return {ok:false};
    const stored=await chrome.storage.local.get(PLA_RECEIPT_CLOCK_KEY);
    const merged=plaClockMerge(stored[PLA_RECEIPT_CLOCK_KEY],entries,Date.now());
    if(!merged)return {ok:false};
    if(merged.changed)await chrome.storage.local.set({[PLA_RECEIPT_CLOCK_KEY]:merged.records});
    return {ok:true,conversationId:input.here,anchors:merged.anchors};
  };
  const result=plaReceiptClockQueue.then(run,run);
  plaReceiptClockQueue=result.catch(()=>{});
  return result;
}
