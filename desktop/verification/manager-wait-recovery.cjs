// Calls the real UI actions against controlled Tauri responses (no real service).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../ui/app.js'), 'utf8');
const actions = source.slice(source.indexOf('function renderLaunchControls()'), source.indexOf("$('start').onclick"));
assert.ok(actions.includes('async function stopService()'));
const state = {
  t: 10, phase: 'local', callback: null, reply: null, notes: [], refreshes: 0,
  buttons: new Map(), invokeCounts: {}, stopAccepted: true, confirmed:false
};
function button(id) {
  if (!state.buttons.has(id)) state.buttons.set(id, {textContent:'', focus(){}});
  return state.buttons.get(id);
}
const c = vm.createContext({
  $:button, state, document:{querySelectorAll:()=>[]},
  window:{confirm:()=>state.stopAccepted},
  setInterval:cb=>(state.callback=cb,1), clearInterval:()=>{}, Date:{now:()=>state.t},
  friendlyError:String, notice:text=>state.notes.push(text),
  savedRemoteConfiguration:()=>true, renderVerification(){}, view(){},
  invoke:(name)=>{
    state.invokeCounts[name]=(state.invokeCounts[name]||0)+1;
    if(name==='desktop_start') return new Promise((resolve,reject)=>{state.reply={resolve,reject};});
    if(name==='desktop_start_progress') return Promise.resolve({phase:state.phase});
    if(name==='desktop_stop') return Promise.resolve({outcome:'owned_processes_closed'});
    throw Error(name);
  },
});
vm.runInContext('let busy=false,launchPending=false,stopPending=false,updateInstalling=false,connectionIncomplete=false,'
  + 'launchSequence=0,launchMessage="",paintedLaunchState="",statusReadFailed=false;'
  + 'let snapshot={runtime:"stopped",tunnel:"stopped",config:{credential_saved:true,tunnel_id:"test"}};'
  + 'function updateStatusDisplay(){renderLaunchControls()} async function refresh(){state.refreshes++;statusReadFailed=false;}'
  + 'async function refreshReadOnly(){state.refreshes++;}'+actions,c);
const run=expr=>vm.runInContext(expr,c);
(async()=>{
  let promise=run('launchAction(true)');
  await state.callback(); state.t+=21000; await state.callback();
  assert.match(button('launch-status').textContent,/仍在启动/);
  assert.equal(button('stop').disabled,false);
  state.reply.resolve({outcome:'launch_unconfirmed',message:'远程结果未确认'});
  await promise;
  assert.equal(state.refreshes,0); assert.equal(run('statusReadFailed'),true);
  assert.equal(button('stop').disabled,false);
  assert.ok(state.notes.includes('远程结果未确认'));
  assert.doesNotMatch(button('launch-status').textContent,/连接失败/);
  // A missing completion is not a failed local service. Stop remains available
  // even if the last successful read said both processes were stopped.
  run('statusReadFailed=false;launchMessage="";');
  promise=run('launchAction(true)');
  state.reply.reject(Error('等待回执')); await promise;
  assert.equal(run('statusReadFailed'),true); assert.equal(button('stop').disabled,false);
  state.stopAccepted=false;
  await run('stopService()'); assert.equal(state.invokeCounts.desktop_stop,undefined);
  state.stopAccepted=true; await run('stopService()');
  assert.equal(state.invokeCounts.desktop_stop,1); assert.equal(state.refreshes,1);
  console.log('PASS: delayed phase, unknown remote result, missing reply, confirmed Stop and status reread');
})().catch(e=>{console.error(e);process.exitCode=1});
