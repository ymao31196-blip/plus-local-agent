// Exercise the actual assembled engine functions with a controlled durable store.
// No authenticated browser, network, real user data or production process.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const src = fs.readFileSync(path.join(process.argv[2], 'app/engine.cjs'), 'utf8');
const slice = (a, b) => {
  const i = src.indexOf(a), j = src.indexOf(b, i + a.length);
  assert.ok(i >= 0 && j > i, `${a} / ${b}`);
  return src.slice(i, j);
};
const actual = [
  slice('const PLA_GOAL_HELPER_ATTEMPT_LIMIT =', 'function goalDrivingMode('),
  slice('function boundGoalReplies(', 'function persistGoalRepliesSoon('),
  slice('function goalDraftNeedsIntervention(', 'function pendingGoalReplies('),
  slice('function settle2(draft, stage, error = null)', 'async function requestGoalDecision('),
].join('\n');
const failurePattern = src.match(/SETTLED_FAILURE = (\/[^\n]+\/);/);
assert.ok(failurePattern);
let calls = 0, writes = 0, logs = [], failWrite = false, active = true, priority = false, busy = false;
let backend = 'chatgpt', mode = 'goal', persisted = null, afterWrite = null;
const ctx = vm.createContext({
  drafts: new Map(), goalReplies: new Map(), GOAL_REPLY_TTL_MS: 86400000,
  MAX_GOAL_REPLIES: 200, BROWSER_PICKUP_ATTEMPT_LIMIT: 8, BROWSER_PICKUP_MAX_ATTEMPTS: 3,
  GOAL_REPLIES_STATE:'goal-replies',
  goalHumanPauseFor: ()=>null, goalActiveFor: ()=>active, goalDrivingMode: ()=>mode, goalBackendFor: ()=>backend,
  noticeRefusal: (_key, msg)=>logs.push(msg), logInfo: msg=>logs.push(msg), logWarn: msg=>logs.push(msg),
  notifyGoalChange:()=>{}, handleGoalReply:()=>{}, persistGoalRepliesSoon:()=>{},
  goalInputPriority:async()=>priority, chatStillWorking:async()=>busy,
  beginGoalDraft:(id, token)=>{
    const draft = ctx.drafts.get(id);
    if (!draft || draft.token !== token || draft.acknowledged || draft.work) return false;
    assert.equal(draft.stage, 'sending');
    calls++; draft.work = true; return true;
  },
  writeDurableNow:async (name, data)=>{
    assert.equal(name, 'goal-replies'); writes++;
    if (failWrite) throw Error('fixture disk failure');
    persisted = JSON.parse(JSON.stringify(data));
    if (afterWrite) await afterWrite();
  },
});
vm.runInContext(`const SETTLED_FAILURE=${failurePattern[1]};\n${actual}`,ctx);
const row = (id, turn='turn-a') => ({conversationId:id, sessionId:'session-'+id,
  replyId:'reply-'+turn,turnId:turn,eventSeq:10,acceptedAt:Date.now(),state:'pending'});
let serial = 0;
function draft(id, turn='turn-a', b=backend, m=mode) {
  const d={conversationId:id,sessionId:'session-'+id,token:'d-'+(++serial),turnId:turn,
    backend:b,mode:m,stage:'sending',acknowledged:false,work:null};
  ctx.drafts.set(id,d); return d;
}
function start(d, expected=ctx.goalPendingReplyFor(d.conversationId)) { return ctx.beginPlaGoalDraft(d.conversationId,d.token,expected); }
function count(id) { return ctx.plaGoalHelperAttempts(ctx.goalReplies.get(id)); }
function fail(d, error='timeout_or_cancelled') {ctx.settle2(d,'failed',error);d.acknowledged=true;}

(async()=>{
  const id='abc12345';ctx.goalReplies.set(id,row(id));
  const a=draft(id);
  // Parallel duplicate callbacks and later polling do not spend another slot.
  assert.deepEqual(await Promise.all([start(a),start(a),start(a)]),[null,null,null]);
  assert.equal(calls,1);assert.equal(writes,1);assert.equal(count(id),1);
  assert.equal(await start(a),null);assert.equal(calls,1);assert.equal(writes,1);
  fail(a);assert.equal(a.error,'timeout_or_cancelled');assert.equal(ctx.goalDraftNeedsIntervention(id),false);
  const b=draft(id);assert.equal(await start(b),null);fail(b);assert.equal(count(id),2);
  const c=draft(id);assert.equal(await start(c),null);assert.equal(count(id),3);
  c.stage='ready';assert.equal(ctx.goalDraftNeedsIntervention(id),false,'successful third draft remains deliverable');
  fail(c);assert.equal(c.error,'goal_helper_retry_limit');
  assert.equal(ctx.retryableGoalFailure(c.error),false);assert.equal(ctx.goalDraftNeedsIntervention(id),true);
  assert.equal(await start(c),null,'return the existing settled draft without sending');assert.equal(calls,3);assert.equal(writes,3);
  assert.equal(ctx.goalPendingReplyFor(id).turnId,'turn-a','never mark a failed attempt complete');
  // Actual serializer/restore, no volatile draft survives restart.
  const stable=JSON.parse(JSON.stringify(ctx.snapshotGoalReplies()));
  assert.equal(stable.replies[0].plaHelperAttempts,3);assert.equal(persisted.replies[0].plaHelperAttempts,3);
  ctx.drafts.clear();ctx.restoreGoalReplies(stable);
  assert.equal(count(id),3);assert.equal(ctx.goalDraftNeedsIntervention(id),true);
  const d=draft(id);assert.equal(await start(d),'goal_helper_retry_limit');assert.equal(calls,3);assert.equal(writes,3);
  // Invalid/stale ownership must not spend a slot or dispatch.
  const other='def67890';ctx.goalReplies.set(other,row(other));const e=draft(other);
  assert.equal(await start(e,{...ctx.goalPendingReplyFor(other),acceptedAt:1}),'goal_reply_not_pending');
  assert.equal(count(other),0);assert.equal(calls,3);
  const wrong=draft(other);wrong.sessionId='foreign';assert.equal(await start(wrong),'goal_reply_not_pending');
  assert.equal(count(other),0);
  // If durable storage fails, dispatch remains forbidden. Conservatively retain the slot.
  const f=draft(other);failWrite=true;assert.equal(await start(f),'goal_reply_not_durable');failWrite=false;
  assert.equal(count(other),1);assert.equal(calls,3);
  // Human turn replaces the source while the reservation is being written.
  const g=draft(other);afterWrite=async()=>ctx.goalReplies.set(other,row(other,'turn-new'));
  assert.equal(await start(g),'goal_reply_not_pending');afterWrite=null;
  assert.equal(count(other),0);assert.equal(calls,3);
  const h=draft(other,'turn-new');assert.equal(await start(h),null);assert.equal(count(other),1);
  // No send if work starts after persistence. The new reservation is spent, not sent.
  const z='zzz12345';ctx.goalReplies.set(z,row(z));const i=draft(z);priority=true;
  assert.equal(await start(i),'user_input_pending');priority=false;assert.equal(count(z),1);assert.equal(calls,4);
  const j=draft(z);busy=true;assert.equal(await start(j),'chat_still_working');busy=false;assert.equal(calls,4);
  // Changing backend/mode does not grant the failed browser draft new authority.
  const k=draft(z);afterWrite=async()=>{mode='loop';};assert.equal(await start(k),'goal_reply_not_pending');afterWrite=null;
  mode='goal';assert.equal(calls,4);
  // API and Loop, as before, do not consume this Goal-browser retry budget.
  backend='api';const l=draft(id);assert.equal(await start(l),null);assert.equal(calls,5);assert.equal(count(id),3);
  backend='chatgpt';mode='loop';const m=draft(id);assert.equal(await start(m),null);assert.equal(calls,6);assert.equal(count(id),3);
  mode='goal';
  // Same-turn provisional->stable ID upgrade must preserve the attempt field, not reset it.
  const accept=slice('async function acceptGoalReplyNow(input)', 'function handleGoalReply(');
  assert.ok(accept.includes('provisionalUpgrade && plaGoalHelperAttempts(current2) > 0'));
  assert.ok(!ctx.retryableGoalFailure('goal_browser_send_unconfirmed'),'existing ambiguous-send hold is unchanged');
  assert.ok(logs.some(s=>s.includes('helper admitted 3/3')));assert.ok(logs.some(s=>s.includes('retry limit reached')));
  console.log('PASS durable three-attempt limit, duplicate admission, third-ready delivery, restart hold, stale ownership, uncertain storage, newer human turn, busy/priority fences, mode/backend isolation, provisional-ID preservation and ambiguous send hold');
})().catch(e=>{console.error(e);process.exitCode=1;});
