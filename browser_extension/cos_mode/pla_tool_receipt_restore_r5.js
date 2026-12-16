  let plaReceiptClockFlight=null,plaReceiptClockNotify=null;
  function restorePlaReceiptClocks(here){
    if(!plaToolPage(here)||plaToolSnapshot.here!==here||plaReceiptClockFlight)return;
    const unresolved=plaToolSnapshot.calls.filter(c=>!c.clockResolved);
    if(!unresolved.length)return;
    const calls=unresolved.map(({messageId,source,tool,firstSeenAt})=>({messageId,source,tool,firstSeenAt}));
    const flight={here,calls};plaReceiptClockFlight=flight;
    const finish=result=>{
      if(plaReceiptClockFlight!==flight)return;
      plaReceiptClockFlight=null;
      if(!plaToolPage(here)||plaToolSnapshot.here!==here)return;
      const anchors=new Map();
      if(result?.ok===true&&result.conversationId===here&&Array.isArray(result.anchors)&&result.anchors.length===calls.length){
        for(const anchor of result.anchors){
          if(!anchor||anchors.has(anchor.messageId)){anchors.clear();break;}
          anchors.set(anchor.messageId,anchor);
        }
      }
      const requested=new Map(calls.map(call=>[call.messageId,call]));
      plaToolSnapshot={here,calls:plaToolSnapshot.calls.map(call=>{
        const req=requested.get(call.messageId),anchor=anchors.get(call.messageId);
        if(!req||req.source!==call.source||req.tool!==call.tool||call.clockResolved)return call;
        return plaAdoptReceiptClock(call,anchor?.source===call.source&&anchor?.tool===call.tool?anchor.firstSeenAt:null);
      })};
      try{plaReceiptClockNotify?.();}catch{}
      restorePlaReceiptClocks(here);
    };
    let timer;
    Promise.race([
      Promise.resolve().then(()=>chrome.runtime.sendMessage({type:'pla-receipt-clock-v1',conversationId:here,calls})),
      new Promise(resolve=>timer=setTimeout(()=>resolve(null),3000))
    ]).then(finish,()=>finish(null)).finally(()=>clearTimeout(timer));
  }
