/* Contract against the pinned, staged CoS source, not a second driver. */
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createPlaCosModePort } = require('./mode_port');

const stage = process.env.PLA_COS_STAGE;
if (!stage) throw new Error('Set PLA_COS_STAGE to the isolated CoS source stage');
const content = fs.readFileSync(path.join(stage, 'extension', 'content.js'), 'utf8');

function section(start, end) {
  const at = content.indexOf(start);
  const until = content.indexOf(end, at + start.length);
  assert.ok(at >= 0 && until > at, `Missing upstream contract: ${start}`);
  return content.slice(at, until);
}

test('Original CoS setSetting and setMode own Goal/Loop/off transitions', async () => {
  const requests = [];
  const sandbox = vm.createContext({ requests, createPlaCosModePort });
  // The upstream functions, including their request logic and server-authority
  // merge, are executed verbatim. Only the transport is a fixture.
  vm.runInContext(`
    let menuBusy = false, conversationId = 'chat-a', context = null;
    let goalConfig = {enabled:false, own:true, mode:'goal', objective:''};
    const renderMenu = () => {}, renderControl = () => {}, pullActivity = () => {};
    const readContext = value => value;
    const ask = async message => {
      requests.push(JSON.parse(JSON.stringify(message)));
      const mode = 'loop' in message ? 'loop' : 'goal';
      return {ok:true, data:{goal:{enabled:message[mode],mode,own:true}}};
    };
    ${section('  async function setSetting(key, on) {', content.includes('  // Single-extension UI port.') ? '  // Single-extension UI port.' : '  // PLA presentation port;')}
    globalThis.port = createPlaCosModePort({
      composerChat: () => ({state:'chat',id:conversationId}),
      configuration: () => goalConfig, connected:()=>true, eligible:()=>true,
      usable:()=>goalConfig.enabled, phase:()=>'',reason:()=>'',setMode,
      saveObjective: async () => { throw new Error('not in this case'); }
    });
  `, sandbox);
  const click = { isTrusted:true };
  assert.equal((await sandbox.port.requestMode(click, 'chat-a', 'goal')).ok, true);
  assert.equal((await sandbox.port.requestMode(click, 'chat-a', 'loop')).ok, true);
  assert.equal((await sandbox.port.requestMode(click, 'chat-a', 'chat')).ok, true);
  assert.deepEqual(JSON.parse(JSON.stringify(requests)), [
    {type:'settings_set',conversationId:'chat-a',goal:true},
    {type:'settings_set',conversationId:'chat-a',loop:true},
    {type:'settings_set',conversationId:'chat-a',loop:false}
  ]);
});

test('Original saveObjective submits exact target, adopts backend state and starts an idle goal', async () => {
  const requests = [], draftRequests = [];
  const sandbox = vm.createContext({ requests, draftRequests, createPlaCosModePort });
  vm.runInContext(`
    let objectiveBusy=false, objectiveError='', goalConfig={enabled:false,own:true,mode:'goal',objective:''};
    let conversationId='chat-a', menuEditing=false, menuDraft='', generating=false, goalBusy=false, nativeBusy=false, job=null;
    let goalTurnId=null, goalRetries=0, alive=true, epoch=1;
    const CLF_DOM={generating:()=>false};
    const renderMenu=()=>{}, renderControl=()=>{}, injectStage=()=>{}, setGoalPhase=()=>{}, goalIdled=()=>{};
    const composerChat=()=>({state:'chat',id:conversationId});
    const ask=async message=>{requests.push(JSON.parse(JSON.stringify(message)));return {ok:true,data:{enabled:true,mode:message.mode,objective:message.text}};};
    const requestGoalDraft=async (turn,current)=>{if(current())draftRequests.push(turn);};
    ${section('  async function saveObjective(text, mode) {', '  /**\n   * Writes and sends the first message')}
    globalThis.port=createPlaCosModePort({composerChat,configuration:()=>goalConfig,
      connected:()=>true,eligible:()=>true,usable:()=>goalConfig.enabled,
      phase:()=>'',reason:()=>objectiveError,setMode:async()=>{},saveObjective});
  `,sandbox);
  const result = await sandbox.port.saveAndStart({isTrusted:true},'chat-a','  original goal  ','goal');
  assert.equal(result.ok,true);
  assert.equal(result.snapshot.objective,'original goal');
  assert.deepEqual(JSON.parse(JSON.stringify(requests)),[{type:'goal_objective',conversationId:'chat-a',text:'original goal',mode:'goal'}]);
  assert.equal(draftRequests.length,1);
  assert.match(draftRequests[0],/^objective-/);
});
