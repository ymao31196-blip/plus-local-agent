// Service worker only: route/document ownership and one-use helper tickets.
(() => {
  // Background timers may be throttled to minute-scale intervals. Ownership
  // is still checked against the exact live document before any side effect.
  const hex=PlaJudgeProtocol.hex,ttl=180000,maxAge=60*60*1000,helperAge=5*60*1000;
  const random=()=>Array.from(crypto.getRandomValues(new Uint8Array(32)),n=>n.toString(16).padStart(2,"0")).join("");
  const identity=globalThis.PlaSessionIdentity||(typeof module!=="undefined"?require("./session_identity.js"):null);
  const routeOf=identity.routeOf;
  const helperUrl=(url,ticket)=>PlaJudgeProtocol.helperRoute(url,ticket)==="root";
  const rootUrl=ticket=>"https://chatgpt.com/?temporary-chat=true&pla-judge="+ticket+"#pla-judge="+ticket;
  const ownedUrl=j=>j.url||rootUrl(j.ticket);
  const sent=j=>["sending","accepted"].includes(j.delivery)&&!!j.doc;
  const helperState=(j,url)=>PlaJudgeProtocol.helperState(url,j.ticket,j.conversation??PlaJudgeProtocol.helperAddress(ownedUrl(j),j.ticket)?.conversation??null,sent(j));
  const failure=reason=>({ok:false,reason});
  const routeReasons=new Set(["address_invalid","origin_invalid","path_invalid","mode_conflict","mode_off","marker_conflict","bootstrap_changed","conversation_changed","tab_unavailable","tab_loading","bootstrap_wait","stale_report","route_pending","mode_unconfirmed","document_wait","document_refused","discarded","ready_query","ready_control"]);
  const routeReason=v=>routeReasons.has(v)?v:null;
  // Read-only checks may be delayed by a suspended renderer. Never let an
  // optional renderer response hold the entire serialized workflow queue.
  async function boundedRead(work,ms=2500){
    let timer;try{return await Promise.race([work,new Promise(resolve=>{timer=setTimeout(()=>resolve(null),ms);})]);}catch{return null;}finally{clearTimeout(timer);}
  }
  function sourceSender(s){
    try{return new URL(s.url).origin==="https://chatgpt.com"&&(s.frameId===undefined||s.frameId===0)&&(!s.documentLifecycle||s.documentLifecycle==="active");}catch{return false;}
  }
  class WorkflowHub{
    constructor(tabs,now=()=>Date.now(),bootstrapUrl="about:blank",journal=null,rendering=null,loopEvidence=null,helperBudget=null){
      this.tabs=tabs;this.now=now;this.bootstrapUrl=bootstrapUrl;this.leases=new Map();this.journal=journal;this.queue=Promise.resolve();this.restored=false;
      this.rendering=rendering;
      this.loopEvidence=loopEvidence;
      this.helperBudget=helperBudget;
      // Independent completion obligations survive releasing a live lease.
      // Session RAM only: no automatic recovery or send authority.
      this.obligations=new Map();
      this.retiring=new Set();
    }
    // MV3 workers are disposable; the journal is trusted session RAM, not
    // local/sync disk storage. Serialize mutations and commit before replying
    // so a worker restart cannot replay a consumed helper ticket or advance.
    transact(fn){
      const task=this.queue.then(async()=>{
        if(!this.restored){
          const rows=this.journal?await this.journal.load():[];
          if(Array.isArray(rows)&&rows.length<=8)for(const l of rows){
            if(hex(l?.route)&&hex(l.run)&&Number.isInteger(l.tab)&&typeof l.doc==="string"&&Number.isFinite(l.started)&&Number.isFinite(l.touched)&&Number.isInteger(l.round)&&l.round>=1&&l.round<=8&&["plan","goal","loop"].includes(l.mode))this.leases.set(l.route,{...l,checking:false});
          }
          const retained=this.journal?.loadObligations?await this.journal.loadObligations():[];
          if(Array.isArray(retained)&&retained.length<=24)for(const o of retained){
            if(hex(o?.run)&&hex(o.route)&&["goal","plan","loop"].includes(o.mode)&&["pending","verifying","held","verified"].includes(o.status)&&Number.isFinite(o.updated))this.obligations.set(o.run,o);
          }
          this.restored=true;
        }
        // A rejected save must not publish an uncommitted in-memory permit.
        // External helper tabs may have opened, but cannot claim lost authority.
        const before=this.journal?structuredClone([...this.leases.entries()]):null;
        const beforeObligations=this.journal?structuredClone([...this.obligations.entries()]):null;
        try{
          this.sweep();
          const result=await fn();
          this.trimObligations();
          if(this.journal)await this.journal.save([...this.leases.values()].map(l=>({...l,checking:false})),[...this.obligations.values()]);
          return result;
        }catch(error){
          if(before)this.leases=new Map(before);
          if(beforeObligations)this.obligations=new Map(beforeObligations);
          throw error;
        }finally{
          // Rendering is a projection of committed workflow ownership. A
          // hung browser tab must not hold the workflow transaction queue.
          if(this.rendering)void this.rendering.project(this.renderingTargets()).catch(()=>{});
        }
      });
      this.queue=task.catch(()=>{});return task;
    }
    sweep(){
      const now=this.now();
      for(const [key,l] of this.leases){
        if(now-l.touched>ttl||now-l.started>=maxAge)this.release(l,"expired");
        else if(l.job&&now>=(l.job.reviewDeadline||l.job.created+helperAge)&&!["ready","failed"].includes(l.job.stage))this.expireHelper(l,l.job);
      }
    }
    expireHelper(l,j){j.stage="failed";j.prompt=null;j.failure="timeout";if(j.hint==="result_source_wait")j.detail="source_changed";else if(j.hint==="response_delivery")j.detail="result_delivery";else if(j.hint==="helper_route_wait")j.detail="helper_route_wait";this.markObligation(l,"held");return failure("helper_timeout");}
    helperGuard(l,j){
      if(!this.live(l)||l.job!==j)return failure("lease_lost");
      if(j.stage==="failed")return failure("not_ready");
      if(j.stage!=="ready"&&this.now()>=(j.reviewDeadline||j.created+helperAge))return this.expireHelper(l,j);
      return {ok:true};
    }
    helperTrace(j){
      if(!j||!Number.isFinite(j.created))return null;
      const now=this.now();return {kind:["plan","goal","loop","finish"].includes(j.kind)?j.kind:null,attempt:Number.isInteger(j.attempt)?Math.min(3,Math.max(1,j.attempt)):1,stage:["opening","waiting","generating","ready","failed"].includes(j.stage)?j.stage:null,delivery:["pending","claimed","sending","accepted"].includes(j.delivery)?j.delivery:null,route:routeReason(j.routeReason),bound:!!j.conversation,prepared:!!j.prepareDoc,responseObserved:j.responseObserved===true,elapsed:Math.min(3600,Math.max(0,Math.floor((now-j.created)/1000))),remaining:Math.min(300,Math.max(0,Math.ceil(((j.reviewDeadline||j.created+helperAge)-now)/1000)))};
    }
    obligation(l){
      let o=this.obligations.get(l.run);
      if(!o){o={run:l.run,route:l.route,tab:l.tab,doc:l.doc,mode:l.mode,status:"pending",objective:null,savedObjective:null,latestHuman:null,humanInstructions:[],stages:null,observedRounds:0,contextAnchor:null,reviewRound:null,finishRounds:[],updated:this.now()};this.obligations.set(l.run,o);}
      return o;
    }
    markObligation(l,status,extra={}){
      const o=this.obligation(l);Object.assign(o,extra,{status,updated:this.now()});return o;
    }
    obligationView(l){
      const o=this.obligation(l);
      const current=(o.finishRounds||[]).find(row=>row.round===l.round)?.evidence;
      return {status:o.status,observedRounds:o.observedRounds,criteria:o.stages?.length||1,reviewRound:o.reviewRound,finish:PlaJudgeProtocol.finishProjection(current),finishUnresolved:PlaJudgeProtocol.unresolvedFinish(current)};
    }
    release(l,reason){
      const o=this.obligation(l);
      if(o.status!=="verified"||reason!=="complete")this.markObligation(l,"held",{reason:["stopped","plan_finished","limit","expired","navigation","debugger_cancelled","user_interrupted"].includes(reason)?reason:"interrupted"});
      this.leases.delete(l.route);
    }
    trimObligations(){
      const active=new Set([...this.leases.values()].map(l=>l.run));
      // Bound retained text as well as count; never evict a live obligation
      // to make room. The journal contains no extra assistant transcripts.
      const sizes=new Map([...this.obligations.values()].map(o=>[o.run,JSON.stringify(o).length]));
      let size=[...sizes.values()].reduce((a,b)=>a+b,0);
      for(const o of [...this.obligations.values()].sort((a,b)=>a.updated-b.updated)){
        if(this.obligations.size<=24&&size<=1500000)break;
        if(!active.has(o.run)){this.obligations.delete(o.run);size-=sizes.get(o.run);}
      }
    }
    owns(l,s){return l&&l.tab===s.tab?.id&&l.doc===s.documentId;}
    live(l){return this.leases.get(l.route)===l&&this.now()-l.started<maxAge&&this.now()-l.touched<=ttl;}
    renderingTargets(){
      const targets=[];
      for(const l of this.leases.values()){
        if(!this.live(l)||typeof l.url!=="string")continue;
        const validate=()=>this.check(l,"start");
        targets.push({tab:l.tab,key:l.run+":"+l.doc,url:l.url,validate});
        const j=l.job;
        if(j&&Number.isInteger(j.tab)&&["waiting","generating"].includes(j.stage)){
          const targetUrl=ownedUrl(j);
          targets.push({tab:j.tab,key:j.ticket,url:targetUrl,validate:async()=>{
            if(!this.live(l)||l.job!==j||ownedUrl(j)!==targetUrl||!await validate())return false;
            if(helperUrl(targetUrl,j.ticket)&&!j.doc&&!j.prepareDoc)return true;
            try{return (await this.tabs.sendMessage(j.tab,{op:"helper_render_check",ticket:j.ticket,url:targetUrl},{documentId:j.doc||j.prepareDoc}))?.ok===true;}catch{return false;}
          }});
        }
      }
      return targets;
    }
    maintain(){return this.transact(()=>{});}
    tracks(tab){return [...this.leases.values()].some(l=>l.tab===tab||l.job?.tab===tab);}
    // Like an outbox's document owner, the browser-issued documentId and
    // spent native-send lease own the helper. Tab events merely wake this
    // live probe; an old URL from onUpdated or MessageSender never binds a
    // conversation. No candidate chain or exact historical href comparison.
    async syncHelper(l,j,reported=null,force=false){
      const pending=reason=>{j.routeReason=reason;j.navigationPending=true;return failure("helper_loading");};
      const valid=this.helperGuard(l,j);if(!valid.ok)return valid;
      const live=await boundedRead(this.tabs.get(j.tab));
      if(!live)return pending("tab_unavailable");
      if(live.discarded){j.routeReason="discarded";return failure("helper_discarded");}
      if(live.pendingUrl||live.status==="loading")return pending("tab_loading");
      if(!j.prepareDoc&&!j.doc&&live.url===this.bootstrapUrl)return pending("bootstrap_wait");
      const state=helperState(j,live.url);
      if(state.status==="invalid"){j.routeReason=routeReason(state.reason);return failure("helper_route");}
      if(reported!==null&&reported!==live.url)return pending("stale_report");
      if(state.reason==="route_pending"){j.hint="helper_route_wait";return pending("route_pending");}
      const doc=j.doc||j.prepareDoc||j.introDoc;
      if(doc&&(force||live.url!==ownedUrl(j)||j.navigationPending||state.status==="waiting")){
        const proof=await boundedRead(this.tabs.sendMessage(j.tab,{op:"helper_render_check",ticket:j.ticket,url:live.url},{documentId:doc}));
        const again=await boundedRead(this.tabs.get(j.tab));
        if(!again||again.url!==live.url||again.pendingUrl||again.status==="loading")return pending("tab_loading");
        if(again.discarded){j.routeReason="discarded";return failure("helper_discarded");}
        if(proof?.ok!==true){
          if(proof?.waiting===true||!proof){j.hint="helper_route_wait";return pending(state.reason||"document_wait");}
          j.routeReason="document_refused";
          return failure("helper_document");
        }
        // A missing URL marker is not consent. Only a currently visible
        // native temporary control and exact native send evidence in this
        // original document can corroborate that exceptional readback.
        if(state.status==="waiting"&&proof.temporary!=="control"){j.hint="helper_route_wait";return pending("mode_unconfirmed");}
      }else if(state.status!=="ready"){j.hint="helper_route_wait";return pending(state.reason||"document_wait");}
      const final=this.helperGuard(l,j);if(!final.ok)return final;
      j.url=live.url;j.conversation=state.conversation;j.navigationPending=false;j.routeReason=state.status==="waiting"?"ready_control":"ready_query";
      if(j.hint==="helper_route_wait")j.hint=null;
      return {ok:true};
    }
    navigation(tab,change){return this.transact(async()=>{
      for(const [route,l] of this.leases){
        if(l.tab===tab&&(change.discarded===true||change.status==="loading"||typeof change.url==="string"&&change.url!==l.url))this.release(l,"navigation");
        else if(l.job?.tab===tab&&["waiting","generating"].includes(l.job.stage)){
          const j=l.job;
          const fail=detail=>{j.stage="failed";j.prompt=null;j.failure="mode_changed";j.detail=detail;};
          const result=await this.syncHelper(l,j,null,true);
          if(result.reason==="helper_discarded")fail("helper_discarded");
          else if(result.reason==="helper_route")fail("helper_route_changed");
          else if(result.reason==="helper_document"&&change.status==="complete")fail("helper_document_changed");
        }
      }
    });}
    renderingCancelled(tab,key){
      // Cancellation by the browser user is an actual revocation, not just
      // a weaker rendering capability. Notify the exact source document now
      // so an in-flight continuation cannot rely only on the next poll.
      const owner=[...this.leases.values()].find(l=>l.tab===tab&&key===l.run+":"+l.doc||l.job?.tab===tab&&key===l.job.ticket);
      if(owner)void this.tabs.sendMessage(owner.tab,{op:"workflow_revoke",route:owner.route,run:owner.run,reason:"debugger_cancelled"},{documentId:owner.doc}).catch(()=>{});
      return this.transact(()=>{
      for(const [route,l] of this.leases){
        if(l.tab===tab&&key===l.run+":"+l.doc)this.release(l,"debugger_cancelled");
        else if(l.job?.tab===tab&&l.job.ticket===key){l.job.stage="failed";l.job.prompt=null;}
      }
      });
    }
    // MessageSender.url is the document's original URL on some SPA transitions.
    // Use live browser tab metadata, never a client-supplied replacement URL.
    async sourceTab(tab,route,exact=null){
      return identity.sourceTab(this.tabs,tab,route,exact);
    }
    async check(l,purpose,extra={}){
      if(!this.live(l))return false;
      try{
        if(!(await this.sourceTab(l.tab,l.route,l.url)).ok||!this.live(l))return false;
        const v=await boundedRead(this.tabs.sendMessage(l.tab,{op:"workflow_check",route:l.route,run:l.run,round:l.round,purpose,...extra,url:l.url},{documentId:l.doc}));
        return v?.ok===true&&(await this.sourceTab(l.tab,l.route,l.url)).ok&&this.live(l);
      }catch{return false;}
    }
    async finishEvidence(l){
      if(!this.live(l))return null;
      try{
        if(!(await this.sourceTab(l.tab,l.route,l.url)).ok)return null;
        const v=await boundedRead(this.tabs.sendMessage(l.tab,{op:"workflow_check",route:l.route,run:l.run,round:l.round,purpose:"finish_evidence",url:l.url},{documentId:l.doc}));
        if(v?.ok!==true||!(await this.sourceTab(l.tab,l.route,l.url)).ok||!this.live(l))return null;
        // The isolated source document obtained these only through accepted
        // Native Host widget receipts linked to its exact rendered turn.
        return PlaJudgeProtocol.finishEvidence(v.finish);
      }catch{return null;}
    }
    async freezeFinish(l){
      const rows=(this.obligation(l).finishRounds||[]).filter(row=>row.round<l.round);
      const evidence=await this.finishEvidence(l);
      if(evidence?.calls.length)rows.push({round:l.round,evidence});
      return rows;
    }
    async request(m,s){
      const result=await this.transact(()=>this.handle(m,s));
      // Receipt/decision first, retirement second. A journal rejection must
      // leave the helper and its native response available for the same ACK.
      // Retirement is intentionally outside the workflow transaction queue.
      if(m.op==="helper_result"&&result?.ok){
        const l=[...this.leases.values()].find(x=>x.job?.ticket===m.ticket&&x.job.tab===s.tab?.id&&x.job.doc===s.documentId);
        if(l?.job.stage==="ready")await this.retireHelper(l,l.job);
      }
      return result;
    }
    async retireHelper(l,job){
      if(this.retiring.has(job.ticket))return;
      this.retiring.add(job.ticket);
      const current=()=>this.live(l)&&l.job===job&&job.stage==="ready";
      const proofRequest=()=>boundedRead(this.tabs.sendMessage(job.tab,{op:"helper_close_check",ticket:job.ticket},{documentId:job.doc}),1200);
      try{
        if(!current())return;
        const proof=await proofRequest();
        if(proof?.ok!==true||proof.url!==ownedUrl(job)||!current())return;
        const safe=tab=>tab?.url===proof.url&&!tab.active&&!tab.pinned&&!tab.pendingUrl&&!tab.discarded;
        if(!safe(await boundedRead(this.tabs.get(job.tab)))||!current())return;
        const again=await proofRequest();
        if(again?.ok===true&&again.url===proof.url&&safe(await boundedRead(this.tabs.get(job.tab)))&&current())await this.tabs.remove(job.tab);
      }catch{}finally{this.retiring.delete(job.ticket);}
    }
    async budgetFor(){try{return this.helperBudget?await this.helperBudget.read():PlaJudgeProtocol.maxPrompt;}catch{return PlaJudgeProtocol.maxPrompt;}}
    async learnTimeout(l){
      const j=l.job;
      if(!this.helperBudget||!j||j.budgetChecked||j.stage!=="failed"||j.failure!=="timeout"||j.delivery!=="accepted"||j.responseObserved||!j.doc||j.promptLength<=PlaJudgeProtocol.minPrompt||this.now()-j.created<helperAge||!this.live(l))return;
      j.budgetChecked=true;
      // Timeout alone is not evidence. Recheck the exact delivered helper
      // for an actually unanswered request; a lost/reloaded/cancelled page
      // or partial answer cannot teach the budget.
      try{
        const url=ownedUrl(j),fresh=await this.tabs.get(j.tab);
        if(fresh?.url!==url||fresh.pendingUrl||fresh.discarded)return;
        let timer;const proof=await Promise.race([this.tabs.sendMessage(j.tab,{op:"helper_timeout_check",ticket:j.ticket,url},{documentId:j.doc}),new Promise(resolve=>{timer=setTimeout(()=>resolve(null),1200);})]).finally(()=>clearTimeout(timer));
        const again=await this.tabs.get(j.tab);
        if(proof?.ok===true&&again?.url===url&&!again.pendingUrl&&!again.discarded&&this.live(l)&&l.job===j)await this.helperBudget.learn(j.promptLength);
      }catch{}
    }
    async openHelper(l,kind,ticket,prompt,omittedRounds=0,attempt=1,repeated=false,reviewDeadline=null,promptBudget=null){
      const job={kind,ticket,prompt,promptLength:prompt.length,responseObserved:false,omittedRounds,attempt,repeated,created:this.now(),reviewDeadline,promptBudget,stage:"opening",delivery:"pending",hint:null,tab:null,prepareDoc:null,doc:null,decision:null,url:rootUrl(ticket),conversation:null,introDoc:null};
      l.job=job;
      try{
        const start=this.helperGuard(l,job);if(!start.ok)return start;
        const tab=await this.tabs.create({url:this.bootstrapUrl,active:false});
        if(!this.live(l)||l.job!==job||!Number.isInteger(tab?.id))return failure("navigation");
        job.tab=tab.id;
        await new Promise(resolve=>setTimeout(resolve,350));
        const fresh=await this.tabs.get(tab.id);
        if(!this.live(l)||l.job!==job||!fresh||fresh.active||fresh.url!==this.bootstrapUrl||!await this.check(l,"judge"))return failure("navigation");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        job.stage="waiting";
        await this.tabs.update(tab.id,{url:job.url});
        const final=this.helperGuard(l,job);return final.ok?{ok:true,omittedRounds,helperStarted:job.created}:final;
      }catch{job.stage="failed";job.prompt=null;return failure("helper_open");}
    }
    async handle(m,s){
      if(!Number.isInteger(s.tab?.id)||typeof s.documentId!=="string"||!s.documentId)return failure("document");
      if(m.op.startsWith("helper_"))return this.helper(m,s);
      if(!hex(m.route)||!hex(m.run))return failure("route");
      let l=this.leases.get(m.route);
      // Navigation may change sender.url before the old document can release
      // its lease. Revocation itself cannot grant authority to any document.
      if(m.op==="workflow_stop"){
        if(!this.owns(l,s)||l.run!==m.run)return failure("lease_lost");
        if(m.reason==="judge_timeout"&&(await this.sourceTab(l.tab,l.route,l.url)).ok)await this.learnTimeout(l);
        this.release(l,m.reason);return {ok:true};
      }
      if(!sourceSender(s))return failure("document");
      if(m.op==="workflow_obligation"){
        const o=this.obligations.get(m.run);
        if(!o||o.route!==m.route||o.tab!==s.tab.id||o.doc!==s.documentId||o.status!=="held"||l?.run===m.run||!(await this.sourceTab(o.tab,o.route)).ok)return failure("not_ready");
        return {ok:true,obligation:{mode:o.mode,objective:o.objective,savedObjective:o.savedObjective,humanInstructions:o.humanInstructions||[],latestHuman:o.latestHuman,stages:o.stages,observedRounds:o.observedRounds,reason:o.reason||null,finishRounds:(o.finishRounds||[]).map(row=>({round:row.round,...PlaJudgeProtocol.finishProjection(row.evidence)}))}};
      }
      if(m.op==="workflow_start"){
        if(!["plan","goal","loop"].includes(m.mode))return failure("mode");
        if(!l&&this.obligations.has(m.run))return failure("occupied");
        if(l?(!this.owns(l,s)||l.run!==m.run||l.mode!==m.mode):([...this.leases.values()].some(x=>x.tab===s.tab.id)||this.leases.size>=8))return failure("occupied");
        const source=await this.sourceTab(s.tab.id,m.route,l?.url);
        if(!source.ok)return source;
        const reference=PlaJudgeProtocol.reference(m.historyReference);
        const saved=PlaJudgeProtocol.objectiveValue(m.savedObjective);
        const objective=PlaJudgeProtocol.objectiveValue(m.objective);
        if(reference===false||saved===false||objective===false||m.mode!=="goal"&&(reference!==null||saved!==null))return failure("context_invalid");
        const referenceAnchor=await PlaJudgeProtocol.fingerprint(reference);
        const savedObjectiveAnchor=await PlaJudgeProtocol.fingerprint(saved);
        // Only the exact unadvanced start may be acknowledged again after a
        // lost response. No helper claim or native send is replayed.
        if(l){
          if(l.round!==1||l.job||l.outbox||l.plan||l.loopOpened||l.humanRound||l.handled?.length||l.referenceAnchor!==referenceAnchor||l.savedObjectiveAnchor!==savedObjectiveAnchor)return failure("occupied");
        }else{
          l={route:m.route,run:m.run,mode:m.mode,tab:s.tab.id,doc:s.documentId,url:source.url,round:1,started:this.now(),touched:this.now(),job:null,outbox:null,handled:[],checking:false,referenceAnchor,savedObjectiveAnchor};
          this.leases.set(m.route,l);
        }
        if(!await this.check(l,"start")){
          if(this.leases.get(l.route)===l)this.leases.delete(l.route);
          const latest=await this.sourceTab(s.tab.id,m.route,source.url);
          return latest.ok?failure("source_document_unconfirmed"):latest;
        }
        l.touched=this.now();
        const o=this.obligation(l);
        if(o.objective!==null&&o.objective!==objective||o.savedObjective!==null&&o.savedObjective!==saved)return failure("context_changed");
        this.markObligation(l,"pending",{objective,savedObjective:saved});
        return {ok:true,round:1};
      }
      if(!this.owns(l,s)||l.run!==m.run)return failure("lease_lost");
      const source=await this.sourceTab(l.tab,l.route,l.url);
      if(!source.ok)return source;
      // A verified native human submission can supersede a pending judge or
      // an already-spent advance. A retained prefix must match the worker's
      // prior commitment; no old helper ticket survives this transaction.
      if(m.op==="workflow_human"){
        if(!["goal","loop"].includes(l.mode)||!this.live(l)||![l.round,l.round-1].includes(m.round)||!Array.isArray(m.rounds)||m.rounds.length>=8||m.rounds.length>m.round||typeof m.objective!=="string"||!m.objective.trim()||m.objective.length>12000)return failure("round");
        const rows=m.rounds.length?PlaJudgeProtocol.context(m.objective,m.rounds,m.rounds.length,l.mode):null;
        if(m.rounds.length&&!rows)return failure("context_invalid");
        const anchored=l.anchoredRound??(l.contextAnchor?(l.job?l.round:l.round-1):0);
        if(anchored>m.rounds.length||anchored&&l.contextAnchor!==await PlaJudgeProtocol.fingerprint({objective:m.objective,rounds:rows.rounds.slice(0,anchored)}))return failure("context_changed");
        if(m.instruction!==undefined&&(typeof m.instruction!=="string"||!m.instruction.trim()||m.instruction.length>24000))return failure("context_invalid");
        if(!await this.check(l,"human",m.instruction===undefined?{}:{instruction:m.instruction}))return failure("not_ready");
        l.job=null;l.outbox=null;l.loopProof=null;l.round=m.rounds.length+1;l.humanRound=l.round;l.anchoredRound=m.rounds.length;l.contextAnchor=rows?await PlaJudgeProtocol.fingerprint(rows):null;l.touched=this.now();
        const humanInstructions=(rows?.rounds||[]).filter(row=>row.origin==="human").map(row=>row.instruction);
        if(m.instruction!==undefined)humanInstructions.push(m.instruction);
        this.markObligation(l,"pending",{reviewRound:null,contextAnchor:l.contextAnchor,observedRounds:m.rounds.length,humanInstructions,latestHuman:humanInstructions.at(-1)||null,finishRounds:(this.obligation(l).finishRounds||[]).filter(row=>row.round<=m.rounds.length)});return {ok:true,round:l.round};
      }
      // Receipt acknowledgement is the only replayable mutation after a
      // click. It returns the committed round, never another send permit.
      if(m.op==="workflow_receipt"&&this.live(l)&&hex(m.outbox)){
        const done=l.handled?.find(x=>x.id===m.outbox&&x.sourceRound===m.round);
        if(done)return {ok:true,round:done.round};
      }
      if(m.round!==l.round||!this.live(l))return failure("round");
      l.touched=this.now();
      if(m.op==="workflow_poll"){
        await this.learnTimeout(l);
        if(l.job?.stage==="failed"&&this.obligation(l).status!=="held")this.markObligation(l,"held");
        return {ok:true,stage:l.job?.stage||"none",action:l.job?.decision?.action||null,delivery:l.job?.delivery||null,hint:l.job?.hint||null,failure:l.job?.failure||null,detail:l.job?.detail||null,helperTrace:this.helperTrace(l.job),outbox:l.outbox?.state||null,obligation:this.obligationView(l),planStages:l.mode==="plan"&&l.job?.kind==="plan"&&l.job.stage==="ready"?l.job.decision.stages:null};
      }
      if(l.checking)return failure("busy");
      l.checking=true;
      try{
        if(m.op==="workflow_plan"){
          if(l.mode!=="plan"||l.job||l.plan||l.outbox||!await this.check(l,"judge"))return failure("not_ready");
          const ticket=random(),prompt=PlaJudgeProtocol.buildPlan(ticket,m.objective,await this.budgetFor());
          if(!prompt)return failure("context_limit");
          l.objectiveAnchor=await PlaJudgeProtocol.fingerprint(m.objective);
          this.markObligation(l,"pending",{objective:m.objective});
          return this.openHelper(l,"plan",ticket,prompt);
        }
        if(m.op==="workflow_plan_commit"){
          const stages=PlaJudgeProtocol.planStages(m.stages,1);
          if(l.mode!=="plan"||l.job?.kind!=="plan"||l.job.stage!=="ready"||l.plan||l.outbox||!stages||typeof m.objective!=="string"||l.objectiveAnchor!==await PlaJudgeProtocol.fingerprint(m.objective)||!await this.check(l,"plan_commit"))return failure("not_ready");
          const text=PlaJudgeProtocol.planOpening(stages);
          if(m.objective.length+text.length>24000)return failure("context_limit");
          l.plan={stages,next:0};l.outbox={id:random(),sourceRound:l.round,nextRound:1,state:"prepared",text,initial:true};
          this.markObligation(l,"pending",{stages:stages.slice()});
          return {ok:true,round:1,outbox:l.outbox.id,text};
        }
        if(m.op==="workflow_loop_open"){
          if(l.mode!=="loop"||l.loopOpened||l.round!==1||l.job||l.outbox||typeof m.objective!=="string"||!m.objective.trim()||m.objective.length>12000||typeof m.text!=="string"||!m.text.trim()||m.text.length>2000||!await this.check(l,"loop_open"))return failure("not_ready");
          l.loopOpened=true;
          this.markObligation(l,"pending",{objective:m.objective});
          l.outbox={id:random(),sourceRound:1,nextRound:1,state:"prepared",text:m.text,initial:true};
          return {ok:true,round:1,outbox:l.outbox.id,text:l.outbox.text};
        }
        if(m.op==="workflow_checkpoint"){
          if(l.mode!=="plan"||!l.plan||l.plan.next!==l.round||l.job||l.outbox||!await this.check(l,"judge"))return failure("not_ready");
          const finishRounds=await this.freezeFinish(l);
          if(!await this.check(l,"judge"))return failure("not_ready");
          this.markObligation(l,"pending",{observedRounds:l.round,finishRounds});
          if(l.plan.next===l.plan.stages.length)return {ok:true,complete:true};
          l.job={kind:"checkpoint",stage:"ready",decision:{action:"continue",reply:PlaJudgeProtocol.checkpointText(l.plan.stages[l.plan.next],l.plan.next+1,l.plan.stages.length)}};
          return {ok:true,complete:false};
        }
        if(m.op==="workflow_judge"||m.op==="workflow_retry"||m.op==="workflow_verify"){
          const retry=m.op==="workflow_retry";
          const verify=m.op==="workflow_verify";
          if(l.mode==="plan"||l.outbox||l.mode==="loop"&&!l.loopOpened||l.round>=8&&l.mode!=="goal"||(verify?l.mode!=="goal"||l.job?.stage!=="ready"||l.job.decision?.action!=="verify"||l.job.kind!=="goal":retry?l.mode!=="loop"||l.job?.stage!=="ready"||l.job.decision?.action!=="retry"||l.job.attempt>=3:!!l.job))return failure("not_ready");
          const reviewDeadline=verify||retry?l.job.reviewDeadline||l.job.created+helperAge:null;
          if(reviewDeadline&&this.now()>=reviewDeadline)return failure("review_timeout");
          const data=PlaJudgeProtocol.context(m.objective,m.rounds,l.round,l.mode);
          if(!data)return failure("context_invalid");
          const reference=PlaJudgeProtocol.reference(m.historyReference);
          const saved=PlaJudgeProtocol.objectiveValue(m.savedObjective);
          if(reference===false||saved===false||l.mode!=="goal"&&(reference!==null||saved!==null)||l.referenceAnchor!==await PlaJudgeProtocol.fingerprint(reference)||l.savedObjectiveAnchor&&l.savedObjectiveAnchor!==await PlaJudgeProtocol.fingerprint(saved)||!l.savedObjectiveAnchor&&saved!==null)return failure("context_changed");
          const latest=data.rounds.at(-1);
          if(latest.origin!==(l.round===1||l.humanRound===l.round?"human":"automatic")||l.mode==="goal"&&l.round===1&&l.humanRound!==1&&latest.instruction!==data.objective)return failure("context_invalid");
          // The content document owns the transcript; the worker remembers
          // only a commitment to the exact prior rounds between judgments.
          if(retry||verify?l.contextAnchor!==await PlaJudgeProtocol.fingerprint(data):l.round>1&&(!hex(l.contextAnchor)||l.contextAnchor!==await PlaJudgeProtocol.fingerprint({objective:data.objective,rounds:data.rounds.slice(0,-1)})))return failure("context_changed");
          // Explicit activation is the sole initial exception. Later
          // automatic Loop turns must have a nonce-scoped native MCP report.
          // The report is evidence of a call, not of substantive task success.
          if(!retry&&l.mode==="loop"&&latest.origin==="automatic"){
            const proof=l.loopProof;
            if(!proof?.before||!this.loopEvidence)return failure("loop_evidence_missing");
            const seen=await this.loopEvidence(l.route,proof.digest).catch(()=>null);
            if(!seen||seen.proof!==proof.before.proof||seen.runtime!==proof.before.runtime||seen.report!==true||seen.idle!==true)return failure("loop_evidence_missing");
          }
          const attempt=retry?l.job.attempt+1:1;
          const promptBudget=verify?l.job.promptBudget:await this.budgetFor();
          if(!await this.check(l,"judge"))return failure("not_ready");
          // Both decision helpers receive the same frozen positive receipt
          // snapshot. Later receipts cannot retroactively grant completion.
          const finishRounds=retry||verify?(this.obligation(l).finishRounds||[]):await this.freezeFinish(l);
          const ticket=random(),built=PlaJudgeProtocol.buildPrompt({ticket,mode:l.mode,objective:data.objective,rounds:data.rounds,round:l.round,historyReference:reference,savedObjective:saved,attempt,limit:promptBudget,finishReview:verify,finishRounds});
          if(!built)return failure("context_limit");
          if(!await this.check(l,"judge"))return failure("not_ready");
          l.contextAnchor=await PlaJudgeProtocol.fingerprint(data);
          l.anchoredRound=l.round;
          const latestHuman=data.rounds.findLast(row=>row.origin==="human");
          this.markObligation(l,verify?"verifying":"pending",{objective:data.objective,savedObjective:saved,latestHuman:latestHuman?.instruction||null,humanInstructions:data.rounds.filter(row=>row.origin==="human").map(row=>row.instruction),contextAnchor:l.contextAnchor,observedRounds:l.round,reviewRound:verify?l.round:null,finishRounds});
          return this.openHelper(l,verify?"finish":l.mode,ticket,built.prompt,built.omitted.length,attempt,l.mode==="goal"&&PlaJudgeProtocol.repeats(data.rounds),reviewDeadline,promptBudget);
        }
        if(m.op==="workflow_complete"){
          if(l.mode!=="goal"||l.outbox||l.job?.kind!=="finish"||l.job.stage!=="ready"||l.job.decision?.action!=="complete"||this.now()>=l.job.reviewDeadline||this.obligation(l).reviewRound!==l.round||!await this.check(l,"complete"))return failure("not_ready");
          const late=await this.finishEvidence(l);
          if(PlaJudgeProtocol.unresolvedFinish(late)){
            const finishRounds=(this.obligation(l).finishRounds||[]).filter(row=>row.round<l.round);
            finishRounds.push({round:l.round,evidence:late});
            this.markObligation(l,"held",{finishRounds,reason:"finish_unresolved"});return failure("finish_unresolved");
          }
          if(!await this.check(l,"complete"))return failure("not_ready");
          if(this.now()>=l.job.reviewDeadline)return failure("review_timeout");
          this.markObligation(l,"verified",{reason:"independent_review",contextAnchor:l.contextAnchor});
          return {ok:true};
        }
        if(m.op==="workflow_advance"){
          if(l.job?.stage!=="ready"||l.job.decision?.action!=="continue"||l.round>=8||l.outbox&&l.outbox.state!=="prepared"||!await this.check(l,"advance"))return failure("not_ready");
          // Preparing freezes exactly what will be typed. The source round
          // and decision stay owed until a real native receipt is committed.
          if(!l.outbox){
            const instruction=l.job.kind==="checkpoint"?l.job.decision.reply:PlaJudgeProtocol.nextText(l.job.decision.reply);
            l.outbox={id:random(),sourceRound:l.round,nextRound:l.round+1,state:"prepared",text:instruction,instruction};
            if(l.mode==="loop"){
              const token=random(),digest=await PlaJudgeProtocol.turnDigest(token);
              const before=this.loopEvidence?await this.loopEvidence(l.route,digest).catch(()=>null):null;
              l.outbox.loopProof={digest,before:before?.report===false&&before.idle===true?{proof:before.proof,runtime:before.runtime}:null};
              l.outbox.proofToken=token;l.outbox.text+=PlaJudgeProtocol.loopProofSuffix(token);
            }
          }
          return {ok:true,round:l.round+1,outbox:l.outbox.id,text:l.outbox.text,...(l.mode==="loop"?{instruction:l.outbox.instruction,proofToken:l.outbox.proofToken}:{})};
        }
        if(m.op==="workflow_send"){
          const o=l.outbox;
          if(!o||o.id!==m.outbox||o.sourceRound!==l.round||o.state!=="prepared"||!await this.check(l,"send",{outbox:o.id}))return failure("not_ready");
          o.state="sending";return {ok:true};
        }
        if(m.op==="workflow_receipt"){
          const o=l.outbox;
          if(!o||o.id!==m.outbox||o.sourceRound!==l.round||o.state!=="sending"||!await this.check(l,"receipt",{outbox:o.id}))return failure("send_unconfirmed");
          const next=o.nextRound??l.round+1;
          l.handled=[...(l.handled||[]),{id:o.id,sourceRound:l.round,round:next}].slice(-8);
          if(l.mode==="plan"&&l.plan)l.plan.next++;
          if(l.mode==="loop")l.loopProof=o.loopProof||null;
          l.job=null;l.outbox=null;l.round=next;
          return {ok:true,round:l.round};
        }
        return failure("invalid");
      }finally{l.checking=false;}
    }
    async helper(m,s){
      if(!hex(m.ticket))return failure("helper_route");
      const l=[...this.leases.values()].find(x=>x.job?.ticket===m.ticket&&x.job.tab===s.tab.id);
      if(!l||!this.live(l))return failure("lease_lost");
      const job=l.job;
      const pageUrl=typeof m.pageUrl==="string"?m.pageUrl:s.url;
      // Revocation can arrive after the old helper's URL changed. It cannot
      // transfer custody or return content, so accept it only from its
      // existing prepared/claimed document, never a replacement document.
      if(m.op==="helper_abort"&&(job.doc||job.prepareDoc||job.introDoc)===s.documentId&&["waiting","generating"].includes(job.stage)){
        return this.abortHelper(job,m);
      }
      if(!sourceSender(s))return failure("document");
      const owner=job.doc||job.prepareDoc||job.introDoc;
      if(owner&&owner!==s.documentId)return failure("helper_document");
      if(!["waiting","generating","ready"].includes(job.stage))return failure("not_ready");
      // The claimed document may report a new URL while MessageSender still
      // carries its original URL. Only current tab metadata + exact document
      // proof matters; stale reported URLs can retry, not commit a result.
      const routeProof=await this.syncHelper(l,job,pageUrl);
      if(!routeProof.ok)return routeProof;
      // An acknowledgement lost after a successful journal commit may be
      // read again, but a changed response or another document cannot mutate
      // that decision. Never hand out a second native send permit here.
      if(m.op==="helper_result"&&job.stage==="ready"){
        if(job.doc!==s.documentId||!job.resultAnchor||typeof m.response!=="string"||m.response.length>(job.kind==="plan"?13000:5000))return failure("spent");
        return await PlaJudgeProtocol.fingerprint(m.response)===job.resultAnchor?{ok:true}:failure("spent");
      }
      if(job.stage==="ready")return failure("spent");
      // Like a desktop input claim, preparation binds a document but exposes
      // no reference text. Its acknowledgement is safely repeatable.
      if(m.op==="helper_prepare"){
        if(job.stage!=="waiting"||job.doc||job.prepareDoc&&job.prepareDoc!==s.documentId||!helperUrl(pageUrl,m.ticket))return failure("not_ready");
        const fresh=await this.tabs.get(job.tab).catch(()=>null);
        if(fresh?.url!==pageUrl||fresh.pendingUrl||fresh.discarded||fresh.status==="loading"||!await this.check(l,"judge")||l.job!==job)return failure("not_ready");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        job.prepareDoc=s.documentId;
        return {ok:true,modelPolicy:"native"};
      }
      if(m.op==="helper_status"){
        const waiting=job.stage==="waiting"&&!job.doc&&job.prepareDoc===s.documentId&&["waiting_temporary","waiting_composer","waiting_intro","waiting_page","waiting_model","waiting_native_ready"].includes(m.hint);
        const sending=job.stage==="generating"&&job.doc===s.documentId&&["claimed_waiting_model","claimed_waiting_native","draft_inserted","draft_waiting_model","waiting_receipt"].includes(m.hint);
        const responding=job.stage==="generating"&&job.doc===s.documentId&&job.delivery==="accepted"&&["response_streaming","response_settling","response_delivery"].includes(m.hint);
        if(!waiting&&!sending&&!responding)return failure("not_ready");
        if(responding)job.responseObserved=true;
        job.hint=m.hint;return {ok:true};
      }
      if(m.op==="helper_intro"){
        if(job.stage!=="waiting"||job.doc||job.prepareDoc!==s.documentId||job.introDoc||!helperUrl(pageUrl,m.ticket)||!await this.check(l,"judge"))return failure("not_ready");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        job.introDoc=s.documentId;return {ok:true};
      }
      if(m.op==="helper_abort"&&job.stage==="waiting"&&!job.doc&&(!job.prepareDoc||job.prepareDoc===s.documentId)&&(!job.introDoc||job.introDoc===s.documentId)){
        return this.abortHelper(job,m);
      }
      if(m.op==="helper_claim"){
        if(job.stage!=="waiting"||job.doc||job.prepareDoc!==s.documentId||job.introDoc&&job.introDoc!==s.documentId||!helperUrl(pageUrl,m.ticket)||m.temporary!==true||!await this.check(l,"judge"))return failure("not_ready");
        // The prepared snapshot must still be valid in that exact document
        // after the worker receives the claim. A URL and boolean are not enough.
        const proof=await this.tabs.sendMessage(job.tab,{op:"helper_prepared_check",ticket:job.ticket,url:pageUrl},{documentId:job.prepareDoc}).catch(()=>null);
        const fresh=await this.tabs.get(job.tab).catch(()=>null);
        if(proof?.ok!==true||fresh?.url!==pageUrl||fresh.pendingUrl||fresh.discarded||fresh.status==="loading"||!await this.check(l,"judge"))return failure("not_ready");
        if(l.job!==job||job.stage!=="waiting"||job.doc)return failure("claimed");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        job.doc=s.documentId;job.stage="generating";job.delivery="claimed";job.hint=null;
        const prompt=job.prompt;job.prompt=null;return {ok:true,prompt,kind:job.kind||l.mode};
      }
      if(job.doc!==s.documentId||job.stage!=="generating")return failure("helper_document");
      if(m.op==="helper_check")return await this.check(l,"judge")?this.helperGuard(l,job):failure("navigation");
      if(m.op==="helper_send"){
        if(job.delivery!=="claimed"||!helperUrl(pageUrl,m.ticket)||!await this.check(l,"judge"))return failure("not_ready");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        job.delivery="sending";return {ok:true};
      }
      if(m.op==="helper_receipt"){
        if(!["sending","accepted"].includes(job.delivery)||!await this.check(l,"judge"))return failure("send_unconfirmed");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        job.delivery="accepted";job.hint=null;return {ok:true};
      }
      if(m.op==="helper_abort")return this.abortHelper(job,m);
      if(m.op==="helper_result"){
        if(job.delivery!=="accepted")return failure("send_unconfirmed");
        const stages=job.kind==="plan"?PlaJudgeProtocol.parsePlan(m.response,job.ticket):null;
        // A well-formed forbidden Loop completion is not a valid decision.
        // Retire its ticket and ask a fresh helper on the same frozen source.
        let decision=job.kind==="plan"?(stages?{stages}:null):PlaJudgeProtocol.parse(m.response,job.ticket,l.mode==="loop"?"goal":l.mode);
        if(!decision){job.stage="failed";job.failure="invalid_result";job.detail="result_format";return failure("result");}
        job.responseObserved=true;
        if(!await this.check(l,"judge")){job.hint="result_source_wait";return failure("source_wait");}
        const anchor=await PlaJudgeProtocol.fingerprint(m.response);
        const proof=await boundedRead(this.tabs.sendMessage(job.tab,{op:"helper_result_check",ticket:job.ticket,url:pageUrl,anchor},{documentId:job.doc}));
        const fresh=await boundedRead(this.tabs.get(job.tab));
        if(proof?.ok!==true||proof.url!==pageUrl||fresh?.url!==pageUrl||fresh.pendingUrl||fresh.discarded||fresh.status==="loading")return failure("helper_loading");
        const permit=this.helperGuard(l,job);if(!permit.ok)return permit;
        if(l.mode==="loop"&&decision.action==="complete"){
          decision={action:job.attempt<3?"retry":"blocked",reply:""};job.detail="loop_stop_refused";
        }else if(job.omittedRounds&&decision.action==="complete")decision={action:"blocked",reply:""};
        else if(l.mode==="goal"&&decision.action==="complete"&&PlaJudgeProtocol.unresolvedFinish((this.obligation(l).finishRounds||[]).find(row=>row.round===l.round)?.evidence)){
          decision={action:"blocked",reply:""};job.detail="finish_unresolved";
        }
        else if(l.mode==="goal"&&job.repeated&&decision.action==="continue"){decision={action:"blocked",reply:""};job.detail="repeated_answer";}
        if(l.job!==job||job.stage!=="generating")return failure("spent");
        job.resultAnchor=anchor;
        job.decision=decision;job.stage="ready";job.hint="result_committed";
        if(l.mode==="goal"&&decision.action==="complete"&&job.kind!=="finish"){
          job.decision={action:"verify",reply:""};
          this.markObligation(l,"verifying",{reviewRound:l.round});
        }else if(decision.action==="blocked")this.markObligation(l,"held");
        else if(decision.action==="continue"||decision.action==="retry")this.markObligation(l,"pending",{reviewRound:null});
        return {ok:true};
      }
      return failure("invalid");
    }
    abortHelper(job,m){
      job.stage="failed";job.prompt=null;job.failure=["account_changed","send_unconfirmed","mode_changed","invalid_result","timeout","error"].includes(m.reason)?m.reason:"error";
      if(m.detail==="helper_route_changed"&&routeReason(m.routeReason))job.routeReason=routeReason(m.routeReason);
      job.detail=job.failure==="account_changed"?"account_changed":["preflight_changed","insert_failed","mode_changed","editor_missing","draft_missing","draft_mismatch","draft_layout_mismatch","draft_escape_mismatch","native_error","native_busy","native_initializing","attachment","send_missing","send_ambiguous","send_disabled","permit_refused","click_error","receipt_missing","receipt_text_mismatch","helper_user_edit","helper_user_control","helper_tool","helper_interrupted","helper_native_state","source_changed","result_format","result_delivery","helper_route_wait","helper_route_changed","helper_document_changed","helper_discarded","helper_mode_off","helper_send_lost"].includes(m.detail)?m.detail:null;
      return {ok:true};
    }
    closed(tab){return this.transact(()=>this.dropTab(tab));}
    dropTab(tab){
      for(const [key,l] of this.leases){
        if(l.tab===tab)this.release(l,"navigation");
        else if(l.job?.tab===tab&&l.job.stage!=="ready"){l.job.stage="failed";l.job.prompt=null;}
      }
    }
  }
  globalThis.PlaWorkflowHub=WorkflowHub;
  if(typeof module!=="undefined")module.exports={WorkflowHub,routeOf,helperUrl};
})();
