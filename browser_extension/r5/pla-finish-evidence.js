(() => {
  const callId=v=>typeof v==="string"&&/^[0-9a-f]{32}$/.test(v);
  const count=v=>Number.isInteger(v)&&v>=0&&v<=64;
  function finishNotice(v){
    if(!v||Object.keys(v).sort().join(",")!=="checks,remaining,status"||!["review","blocked"].includes(v.status)||!count(v.remaining)||!v.checks||Object.keys(v.checks).sort().join(",")!=="failed,passed,unverified"||!Object.values(v.checks).every(count)||Object.values(v.checks).reduce((a,b)=>a+b,0)>64)return null;
    return {status:v.status,checks:{passed:v.checks.passed,failed:v.checks.failed,unverified:v.checks.unverified},remaining:v.remaining};
  }
  function finishEvidence(v){
    if(v==null)return null;
    if(Object.keys(v).sort().join(",")!=="calls,noticeCount,notices"||!Array.isArray(v.calls)||v.calls.length>128||!v.calls.every(callId)||new Set(v.calls).size!==v.calls.length||!Array.isArray(v.notices)||v.notices.length>8||!Number.isInteger(v.noticeCount)||v.noticeCount<v.notices.length||v.noticeCount>v.calls.length||v.notices.length!==Math.min(8,v.noticeCount))return null;
    const notices=[];
    for(const item of v.notices){
      if(!item||Object.keys(item).sort().join(",")!=="call_id,notice"||!v.calls.includes(item.call_id)||notices.some(n=>n.call_id===item.call_id))return null;
      const notice=finishNotice(item.notice);if(!notice)return null;
      notices.push({call_id:item.call_id,notice});
    }
    return {calls:v.calls.slice(),noticeCount:v.noticeCount,notices};
  }
  function finishProjection(evidence){
    const v=finishEvidence(evidence);return v?{observedCalls:v.calls.length,noticeCount:v.noticeCount,notices:v.notices.map(n=>n.notice),coverage:"positive_widget_receipts_only",noticeMeaning:"model_reported_not_independently_verified"}:null;
  }
  function unresolvedFinish(evidence){
    const v=finishEvidence(evidence);return !!v&&(v.noticeCount>1||v.notices.some(({notice:n})=>n.status==="blocked"||n.remaining>0||n.checks.failed>0||n.checks.unverified>0));
  }
  globalThis.PlaJudgeProtocol=Object.freeze({finishNotice,finishEvidence,finishProjection,unresolvedFinish});
})();
