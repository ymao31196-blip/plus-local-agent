  const PLA_RETURN_WAIT_MS=60_000;
  function plaReceiptTime(value,now=Date.now()){
    if(!Number.isFinite(value))return null;
    const ms=value<1e12?value*1000:value;
    return ms>=1577836800000&&ms<=now+60_000?ms:null;
  }
  function plaReceiptClock(ms){
    return new Date(ms).toLocaleTimeString('zh-CN',{hour12:false,hour:'2-digit',minute:'2-digit',second:'2-digit'});
  }
  function plaMergeReceipt(old,call,now=Date.now()){
    const createTime=old?.createTime??plaReceiptTime(call.createTime,now);
    const returnedTime=old?.returnedTime??plaReceiptTime(call.returnedTime,now);
    const firstSeenAt=old?.firstSeenAt??now;
    const answered=old?.answered===true||call.answered===true;
    const firstConfirmedAt=old?.firstConfirmedAt??(answered?now:null);
    // Once the waiting window starts, later scans cannot extend it. Better
    // source timestamps may shorten it but cannot turn an expired item yellow.
    const candidate=Math.min(createTime??firstSeenAt,firstSeenAt)+PLA_RETURN_WAIT_MS;
    const deadline=Math.min(old?.deadline??candidate,candidate);
    return {...call,answered,createTime,returnedTime,firstSeenAt,firstConfirmedAt,deadline,
      clockResolved:createTime!==null||old?.clockResolved===true,clockFailed:old?.clockFailed===true};
  }
  function plaAdoptReceiptClock(call,anchor,now=Date.now()){
    const ms=plaReceiptTime(anchor,now);
    if(ms===null||ms>call.firstSeenAt)return {...call,clockResolved:true,clockFailed:true,deadline:Math.min(call.deadline,now)};
    return {...call,firstSeenAt:ms,clockResolved:true,clockFailed:false,
      deadline:Math.min(call.deadline,ms+PLA_RETURN_WAIT_MS)};
  }
  function plaReceiptPresentation(call,now=Date.now()){
    const state=call.answered?'returned':call.clockResolved&& !call.clockFailed&&now<call.deadline?'waiting':'expired';
    const exact=state==='returned'?call.returnedTime:call.createTime;
    const ms=exact??(state==='returned'?call.firstConfirmedAt:call.firstSeenAt);
    const timeKind=exact!==null?(state==='returned'?'回传时间':'调用时间'):(state==='returned'?'确认时间':call.clockResolved&&!call.clockFailed?'首次观察':'首次观察（历史时钟未核验）');
    return {state,label:state==='returned'?'✓ 回传成功':state==='waiting'?'◷ 等待回传':'未确认回传',
      timeLabel:plaReceiptClock(ms),timeKind,deadline:state==='waiting'?call.deadline:null};
  }
