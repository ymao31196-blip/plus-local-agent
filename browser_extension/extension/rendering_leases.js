// Browser-only rendering assistance. Authority comes exclusively from the
// workflow hub; this module never reads a transcript or accepts arbitrary CDP.
(() => {
  const chatUrl=url=>{try{return new URL(url).origin==="https://chatgpt.com";}catch{return false;}};
  const missing=e=>/no tab with id|invalid tab id/i.test(String(e?.message||e));
  const notAttached=e=>/not attached|no debugger attached/i.test(String(e?.message||e));
  class RenderingLeases{
    constructor(browser,journal,opts={}){
      this.browser=browser;this.journal=journal;this.timeout=opts.timeout||5000;
      this.onCancel=opts.onCancel||(()=>{});this.onActivity=opts.onActivity||(()=>{});
      this.wanted=new Map();this.rows=new Map();this.blocked=new Map();this.running=new Map();this.dirty=new Set();this.writes=Promise.resolve();
      this.loaded=this.restore();
      // Observe initial read failures without creating unhandled rejections.
      this.loaded.catch(()=>{});
    }
    async restore(){
      const rows=await this.journal.load();
      if(Array.isArray(rows))for(const r of rows.slice(0,32)){
        if(Number.isInteger(r?.tab)&&r.tab>=0&&typeof r.key==="string"&&chatUrl(r.url)&&(r.mayAttach===true||r.restoreDiscard===true)){
          // Stored custody only authorizes cleanup, not reattachment.
          this.rows.set(r.tab,{tab:r.tab,key:r.key,url:r.url,mayAttach:r.mayAttach===true,restoreDiscard:r.restoreDiscard===true,retired:true});
        }
      }
    }
    save(){
      const rows=[...this.rows.values()].map(r=>({tab:r.tab,key:r.key,url:r.url,mayAttach:!!r.mayAttach,restoreDiscard:!!r.restoreDiscard,attached:!!r.attached,ready:!!r.ready}));
      const write=this.writes.then(()=>this.journal.save(rows));
      this.writes=write.catch(()=>{});return write;
    }
    hasWork(){return this.wanted.size>0||this.rows.size>0||this.running.size>0;}
    state(tab,key){
      const r=this.rows.get(tab);
      if(r?.key===key&&r.ready&&!r.retired)return "protected";
      if(this.blocked.get(tab)===key)return "unavailable";
      return "pending";
    }
    current(t){const w=this.wanted.get(t.tab);return w?.key===t.key&&w.url===t.url&&this.blocked.get(t.tab)!==t.key;}
    project(targets){
      const next=new Map();
      for(const t of targets.slice(0,16))if(Number.isInteger(t.tab)&&t.tab>=0&&typeof t.key==="string"&&chatUrl(t.url)&&typeof t.validate==="function")next.set(t.tab,t);
      this.wanted=next;
      for(const [id,key] of this.blocked)if(next.get(id)?.key!==key)this.blocked.delete(id);
      return this.loaded.then(()=>{
        this.onActivity();
        return Promise.allSettled([...new Set([...this.rows.keys(),...this.wanted.keys()])].map(id=>this.kick(id)));
      });
    }
    kick(id){
      if(this.running.has(id)){this.dirty.add(id);return this.running.get(id);}
      const task=Promise.resolve().then(()=>this.reconcile(id)).catch(()=>{}).finally(()=>{
        this.running.delete(id);
        if(this.dirty.delete(id))this.kick(id);
        this.onActivity();
      });
      this.running.set(id,task);return task;
    }
    async reconcile(id){
      const old=this.rows.get(id),target=this.wanted.get(id);
      // The hub may rebind a helper's URL within the same ticket/document.
      // Retain an already owned attachment only after the new exact target
      // validates; avoid detaching/re-attaching for native URL rewrites.
      if(old?.ready&&!old.retired&&target&&old.key===target.key&&old.url!==target.url&&this.current(target)){
        try{
          if(await this.exact(target)&&await this.bound(target.validate())&&await this.exact(target)){
            old.url=target.url;await this.save();return;
          }
        }catch{}
      }
      if(old&&(old.retired||!target||old.key!==target.key||old.url!==target.url||!this.current(target))){
        if(!await this.release(old))return;
      }
      if(this.rows.has(id))return;
      const next=this.wanted.get(id);
      if(next&&this.current(next))await this.acquire(next);
    }
    async bound(work){
      let timer;
      try{return await Promise.race([work,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error("render command timeout")),this.timeout);})]);}
      finally{clearTimeout(timer);}
    }
    // A side effect can finish after its caller's deadline. Keep per-tab
    // custody until it settles; NEVER launch a competing attach or restore.
    // Other tabs and the workflow state machine remain independent.
    async drain(work,r){
      let overdue=false;
      const timer=setTimeout(()=>{overdue=true;r.retired=true;this.blocked.set(r.tab,r.key);this.onActivity();},this.timeout);
      try{const result=await work;if(overdue)throw Error("render operation completed late");return result;}
      finally{clearTimeout(timer);}
    }
    async exact(t){
      const tab=await this.bound(this.browser.tabs.get(t.tab));
      return this.current(t)&&tab?.url===t.url&&!tab.pendingUrl&&!tab.discarded?tab:null;
    }
    async acquire(t){
      // No debugger operation before the exact leased document and URL agree.
      let tab;
      try{
        tab=await this.exact(t);
        if(!tab||!await this.bound(t.validate())||!(tab=await this.exact(t)))return;
      }catch{return;}
      const r={tab:t.tab,key:t.key,url:t.url,mayAttach:true,restoreDiscard:false,attached:false,ready:false,retired:false,releasing:false};
      this.rows.set(t.tab,r);
      try{
        // Commit conservative custody before a possibly interrupted side effect.
        await this.save();
        if(!this.current(t)){r.mayAttach=false;await this.release(r);return;}
        let attached=false;
        const attaching=this.browser.debugger.attach({tabId:t.tab},"1.3").then(()=>{attached=true;r.attached=true;});
        try{await this.drain(attaching,r);}catch(e){if(!attached)r.mayAttach=false;throw e;}
        if(!this.current(t)||!await this.exact(t))throw Error("render target changed");
        await this.bound(this.browser.debugger.sendCommand({tabId:t.tab},"Emulation.setFocusEmulationEnabled",{enabled:true}));
        if(!this.current(t)||!(tab=await this.exact(t)))throw Error("render target changed");
        if(tab.autoDiscardable===true){
          r.restoreDiscard=true;await this.save();
          if(!this.current(t)||!(tab=await this.exact(t)))throw Error("render target changed");
          if(tab.autoDiscardable===true)await this.drain(this.browser.tabs.update(t.tab,{autoDiscardable:false}),r);
          else {r.restoreDiscard=false;await this.save();}
        }
        if(!this.current(t)||!await this.exact(t))throw Error("render target changed");
        r.ready=true;await this.save();
      }catch{
        // A foreign debugger keeps its session. No attach retry within this
        // same run; DOM observation remains available unless the user cancels.
        const next=this.wanted.get(t.tab),ownedTransition=r.attached&&!r.retired&&next?.key===t.key&&next.url!==t.url&&this.blocked.get(t.tab)!==t.key;
        r.retired=true;if(!ownedTransition)this.blocked.set(t.tab,t.key);await this.release(r);
      }
    }
    async release(r){
      r.ready=false;r.retired=true;r.releasing=true;
      try{
        if(r.mayAttach){
          try{await this.drain(this.browser.debugger.detach({tabId:r.tab}),r);}
          catch(e){if(!notAttached(e)&&!missing(e))return false;}
          r.mayAttach=false;r.attached=false;
        }
        if(r.restoreDiscard){
          try{
            const tab=await this.browser.tabs.get(r.tab);
            if(tab?.autoDiscardable===false)await this.drain(this.browser.tabs.update(r.tab,{autoDiscardable:true}),r);
          }catch(e){if(!missing(e))return false;}
          r.restoreDiscard=false;
        }
        if(this.rows.get(r.tab)===r)this.rows.delete(r.tab);
        await this.save();return true;
      }finally{r.releasing=false;}
    }
    detached(tab,reason){
      const r=this.rows.get(tab);
      if(!r||r.releasing||r.retired)return;
      r.attached=false;r.mayAttach=false;r.ready=false;r.retired=true;this.blocked.set(tab,r.key);
      if(reason==="canceled_by_user")this.onCancel(tab,r.key);
      this.kick(tab);
    }
  }
  globalThis.PlaRenderingLeases=RenderingLeases;
  if(typeof module!=="undefined")module.exports={RenderingLeases};
})();
