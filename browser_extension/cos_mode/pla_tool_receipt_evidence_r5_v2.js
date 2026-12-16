  // Presentation-only receipt from an exact already-mounted tool source relation.
  // V2: use only the already-validated turn membership supplied by the caller.
  // No payload inspection, local execution status, nearest-row or turn-complete shortcut.
  function plaDisplayTerminalResult(message){
    return message?.author?.role==='tool'&&message.author.name==='api_tool.call_tool'&&
      message.recipient==='all'&&message.status==='finished_successfully';
  }
  function plaDisplayReceiptEvidence(calls, sources, selected, messageAt) {
    const counts = new Map();
    for (const ref of sources.values()) if (ref.id) counts.set(ref.id,(counts.get(ref.id)||0)+1);
    const selectedRequests=new Map(), exactResults=new Map();
    const key=(source,tool,requestId)=>JSON.stringify([source,tool,requestId]);
    // Resolve only explicit parent links within the admitted turn. Intermediate
    // messages are not calls, so the first request boundary is decisive.
    function exactParent(response) {
      const seen=new Set();
      let id=str(response.metadata?.parent_id);
      while(id&&selected.has(id)&&!seen.has(id)&&seen.size<MAX_CALLS){
        seen.add(id);
        const m=messageAt(id);
        if(!m||conflictingRequestScope(m,response))return null;
        const request=requestOf(m);
        if(request)return request.messageId===id?id:null;
        if(m.author?.role!=='assistant'||m.recipient!=='all'||
           m.status!=='finished_successfully'||m.end_turn===true)return null;
        id=str(m.metadata?.parent_id);
      }
      return null;
    }
    for(const id of selected){
      const m=messageAt(id);
      if(!m)continue;
      const request=requestOf(m);
      if(request?.requestId&&request.path&&request.messageId===id){
        const k=key(plaDisplayPathSource(request.path),toolName(request.path),request.requestId);
        selectedRequests.set(k,(selectedRequests.get(k)||0)+1);
      }
      if(m.author?.role==='tool'&&m.author.name==='api_tool.call_tool'){
        const parent=exactParent(m);
        if(parent){
          const entries=exactResults.get(parent)||[];
          entries.push({id,response:m});exactResults.set(parent,entries);
        }
      }
    }
    const proof=new Map();
    for(const call of calls){
      const ref=sources.get(call.messageId);
      if(!ref||ref.source!==call.source||ref.tool!==call.tool)continue;
      const asked=messageAt(call.messageId),request=asked&&requestOf(asked);
      if(asked&&(!request||plaDisplayPathSource(request.path)!==call.source||
          toolName(request.path)!==call.tool||request.messageId!==call.messageId))continue;
      const item={createTime:request?num(request.createTime):null,returnedTime:null,answered:false};
      let response=null;
      if(ref.id&&ref.id!==call.messageId&&selected.has(ref.id)&&counts.get(ref.id)===1){
        response=messageAt(ref.id);
        // A typed source is itself exact. An explicit, resolved contradictory
        // request parent is still a reason to reject it.
        if(response){
          const parent=exactParent(response);
          if(parent&&parent!==call.messageId)response=null;
        }
      }else if(!ref.id&&request?.requestId&&selected.has(call.messageId)&&
          selectedRequests.get(key(call.source,call.tool,request.requestId))===1){
        const exact=exactResults.get(call.messageId)||[];
        if(exact.length===1&&exact[0].response.metadata?.request_id===request.requestId&&
            !counts.has(exact[0].id))response=exact[0].response;
      }
      if(response){
        const result=resultOf(response);
        if(plaDisplayTerminalResult(response)&&result&&plaDisplayResultSource(result)===call.source&&
           toolName(result.resource)===call.tool&&(!asked||!conflictingRequestScope(asked,response))){
          item.answered=true;item.returnedTime=num(response.create_time);
        }
      }
      proof.set(call.messageId,item);
    }
    return proof;
  }
