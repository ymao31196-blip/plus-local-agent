  // Presentation-only receipt from an exact already-mounted tool source relation.
  // No result body, arguments, inferred neighboring result, or turn-complete fallback.
  function plaDisplayTerminalResult(message){
    return message?.author?.role==='tool'&&message.author.name==='api_tool.call_tool'&&
      message.recipient==='all'&&message.status==='finished_successfully';
  }
  function plaDisplayReceiptEvidence(calls, sources, selected, messageAt) {
    const counts = new Map();
    for (const ref of sources.values()) if (ref.id) counts.set(ref.id,(counts.get(ref.id)||0)+1);
    // Text-only tools can have no widget source. In that case use only a
    // unique exact selected request/result pair with the same request scope.
    // If two child calls share the same connector/tool/scope, refuse this fallback.
    const selectedRequests=new Map(), directResults=new Map();
    const key=(source,tool,requestId)=>JSON.stringify([source,tool,requestId]);
    for(const id of selected){
      const m=messageAt(id);
      if(!m)continue;
      const request=requestOf(m);
      if(request?.requestId&&request.path){
        const k=key(plaDisplayPathSource(request.path),toolName(request.path),request.requestId);
        selectedRequests.set(k,(selectedRequests.get(k)||0)+1);
      }
      const parent=str(m.metadata?.parent_id);
      if(m.author?.role==='tool'&&m.author.name==='api_tool.call_tool'&&parent){
        const entries=directResults.get(parent)||[];
        entries.push({id,response:m});directResults.set(parent,entries);
      }
    }
    const proof = new Map();
    for (const call of calls) {
      const ref = sources.get(call.messageId);
      if (!ref || ref.source !== call.source || ref.tool !== call.tool) continue;
      const asked = messageAt(call.messageId);
      const request = asked && requestOf(asked);
      if (asked && (!request || plaDisplayPathSource(request.path)!==call.source ||
          toolName(request.path)!==call.tool || request.messageId!==call.messageId)) continue;
      const start = request ? num(request.createTime) : null;
      const item = {createTime:start,returnedTime:null,answered:false};
      let response=null;
      if(ref.id&&ref.id!==call.messageId&&selected.has(ref.id)&&counts.get(ref.id)===1){
        response=messageAt(ref.id);
      }else if(!ref.id&&request?.requestId&&selected.has(call.messageId)&&
          selectedRequests.get(key(call.source,call.tool,request.requestId))===1){
        const exact=directResults.get(call.messageId)||[];
        if(exact.length===1&&exact[0].response.metadata?.request_id===request.requestId&&
            !counts.has(exact[0].id)) response=exact[0].response;
      }
      if(response){
        const result=resultOf(response);
        if (plaDisplayTerminalResult(response) &&
            result && plaDisplayResultSource(result)===call.source && toolName(result.resource)===call.tool &&
            (!asked || !conflictingRequestScope(asked,response))) {
          item.answered=true;
          item.returnedTime=num(response.create_time);
        }
      }
      proof.set(call.messageId,item);
    }
    return proof;
  }
