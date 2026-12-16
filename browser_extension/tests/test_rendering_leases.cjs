const test=require('node:test'),assert=require('node:assert/strict');
const {RenderingLeases}=require('../extension/rendering_leases.js');
const url='https://chatgpt.com/c/11111111-1111-4111-8111-111111111111';
const helper='https://chatgpt.com/?temporary-chat=true&pla-judge='+ 'c'.repeat(64);
const delay=ms=>new Promise(r=>setTimeout(r,ms));
function fixture(opts={},initial=[]){
  let rows=structuredClone(initial),events=[],attached=new Set(),cancelled=[];
  const tabs=new Map([[1,{url,autoDiscardable:true}],[2,{url:helper,autoDiscardable:false}],[3,{url:'https://example.org/',autoDiscardable:true}]]);
  const browser={tabs:{
    get:async id=>{if(!tabs.has(id))throw Error('No tab with id');return {...tabs.get(id)};},
    update:async(id,change)=>{events.push(['update',id,change]);Object.assign(tabs.get(id),change);return {...tabs.get(id)};}
  },debugger:{
    attach:async({tabId})=>{events.push(['attach',tabId]);if(opts.foreign===tabId)throw Error('Another debugger is already attached');if(opts.wait&&tabId===1)await opts.wait;attached.add(tabId);},
    sendCommand:async({tabId},method,params)=>{events.push(['command',tabId,method,params]);if(opts.focusFailure===tabId)throw Error('focus failed');},
    detach:async({tabId})=>{events.push(['detach',tabId]);if(opts.releaseFailure)throw Error('temporary release failure');if(!attached.delete(tabId))throw Error('Debugger is not attached');}
  }};
  for(const row of initial)if(row.mayAttach)attached.add(row.tab);
  const journal={load:async()=>structuredClone(rows),save:async value=>{rows=structuredClone(value);}};
  const manager=new RenderingLeases(browser,journal,{timeout:opts.timeout||1000,onCancel:(tab,key)=>cancelled.push([tab,key])});
  const target=(tab=1,key='run1',check=true)=>({tab,key,url:tab===2?helper:url,validate:async()=>check});
  const idle=async()=>{for(let i=0;i<100&&manager.running.size;i++)await delay(2);assert.equal(manager.running.size,0);};
  return {manager,tabs,attached,events,cancelled,rows:()=>rows,target,idle};
}
test('protect only verified target, restore original autoDiscardable, no foreign page access',async()=>{
  const f=fixture();
  await f.manager.project([f.target(),f.target(2,'helper'),f.target(3,'wrong')]);await f.idle();
  assert.deepEqual([...f.attached].sort(),[1,2]);assert.equal(f.tabs.get(1).autoDiscardable,false);assert.equal(f.tabs.get(2).autoDiscardable,false);
  assert.equal(f.manager.state(1,'run1'),'protected');
  assert.deepEqual(f.events.filter(e=>e[0]==='command').map(e=>e.slice(2)),Array(2).fill(['Emulation.setFocusEmulationEnabled',{enabled:true}]));
  assert.equal(f.events.some(e=>e[1]===3),false);
  await f.manager.project([]);await f.idle();
  assert.equal(f.attached.size,0);assert.deepEqual(f.rows(),[]);assert.equal(f.tabs.get(1).autoDiscardable,true);assert.equal(f.tabs.get(2).autoDiscardable,false);
  assert.equal(f.events.some(e=>e[0]==='update'&&e[1]===2),false);
});
test('wrong document or competing debugger never steals an attachment',async()=>{
  const f=fixture({foreign:1});
  await f.manager.project([f.target(1,'invalid',false)]);await f.idle();assert.deepEqual(f.events,[]);
  await f.manager.project([f.target()]);await f.idle();assert.equal(f.manager.state(1,'run1'),'unavailable');
  await f.manager.project([f.target()]);await f.idle();
  assert.deepEqual(f.events,[['attach',1]]);
});
test('same owned ticket moves rendering custody only after exact new URL/document verification',async()=>{
  const f=fixture(),initial=f.target(2,'helper');
  await f.manager.project([initial]);await f.idle();
  const next='https://chatgpt.com/c/22222222-2222-4222-8222-222222222222?temporary-chat=true&model=auto#answer';
  f.tabs.get(2).url=next;
  await f.manager.project([{...initial,url:next}]);await f.idle();
  assert.equal(f.manager.state(2,'helper'),'protected');assert.equal(f.rows()[0].url,next);
  assert.deepEqual(f.events.filter(x=>['attach','detach'].includes(x[0])),[['attach',2]]);
  const foreign=next.replace(/22222222/g,'33333333');f.tabs.get(2).url=foreign;
  await f.manager.project([{...initial,url:foreign,validate:async()=>false}]);await f.idle();
  assert.equal(f.attached.size,0);assert.equal(f.events.filter(x=>x[0]==='attach').length,1);
});
test('user debugger cancellation releases protection and cannot reattach during same run',async()=>{
  const f=fixture();await f.manager.project([f.target()]);await f.idle();
  f.attached.delete(1);f.manager.detached(1,'canceled_by_user');await f.idle();
  assert.deepEqual(f.cancelled,[[1,'run1']]);assert.equal(f.tabs.get(1).autoDiscardable,true);
  await f.manager.project([f.target()]);await f.idle();assert.equal(f.events.filter(x=>x[0]==='attach').length,1);
  await f.manager.project([]);await f.manager.project([f.target(1,'run2')]);await f.idle();assert.equal(f.manager.state(1,'run2'),'protected');
});
test('focus failure releases own attachment and avoids changing discard setting',async()=>{
  const f=fixture({focusFailure:1});await f.manager.project([f.target()]);await f.idle();
  assert.equal(f.attached.size,0);assert.equal(f.tabs.get(1).autoDiscardable,true);assert.equal(f.manager.state(1,'run1'),'unavailable');
  assert.deepEqual(f.rows(),[]);
});
test('late attach is drained and released without blocking unrelated owned tab',async()=>{
  let release;const wait=new Promise(r=>release=r),f=fixture({wait,timeout:30});
  const pending=f.manager.project([f.target(),f.target(2,'other')]);await delay(70);
  assert.equal(f.manager.state(1,'run1'),'unavailable');assert.equal(f.manager.state(2,'other'),'protected');
  const stopping=f.manager.project([f.target(2,'other')]);release();await Promise.all([pending,stopping]);await f.idle();
  assert.deepEqual([...f.attached],[2]);assert.equal(f.tabs.get(1).autoDiscardable,true);
});
test('orphan session custody is cleanup only, failed releases remain recoverable',async()=>{
  const opts={releaseFailure:true},f=fixture(opts,[{tab:1,key:'orphan',url,mayAttach:true,restoreDiscard:true}]);f.tabs.get(1).autoDiscardable=false;
  await f.manager.project([]);await f.idle();assert.equal(f.rows().length,1);assert.equal(f.attached.has(1),true);
  opts.releaseFailure=false;await f.manager.project([]);await f.idle();assert.deepEqual(f.rows(),[]);
  assert.equal(f.attached.size,0);assert.equal(f.tabs.get(1).autoDiscardable,true);assert.equal(f.events.some(e=>e[0]==='attach'),false);
});
