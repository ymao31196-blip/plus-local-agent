/* PLA presentation boundary. Planning, retries, validation and delivery are
 * CoS's original task-request/goal/input implementations. No send driver. */
import { draftTaskPlan, goalSwitchFor } from './goal.js';
import { runTaskRequest, cancelTaskRequest } from './task-request.js';
import { enqueueInput, inputArgs, listInputs, cancelInput, sessionInputPolicy } from './session/input.js';
import { findSessionByConversation } from './session/store.js';
import { isChatBlocked } from './session/blocked-chats.js';
import type { TaskProgressUpdate } from '../shared/task-progress.js';
import { z } from 'zod';

const id = z.string().uuid();
const base = z.object({ conversationId: id, requestId: id });
const draftArgs = base.extend({ text: z.string().trim().min(1).max(16000) }).strict();
const simpleArgs = base.strict();
const queueArgs = z.object({ conversationId: id }).strict();
const cancelArgs = queueArgs.extend({ ids: z.array(id).min(1).max(12) }).strict();
type Draft = { browser: string; conversationId: string; sessionId: string; text: string; createdAt: number;
  state: 'generating' | 'ready' | 'failed' | 'cancelled' | 'admitted'; stages?: string[]; progress?: TaskProgressUpdate; error?: string; admission?: Promise<unknown> };
// Only ephemeral preview/progress ownership, never execution state. The original
// durable outbox owns a plan after the user's explicit admission.
const previews = new Map<string, Draft>();
const MAX_PREVIEWS = 32;
const PREVIEW_TTL = 15 * 60_000;
const active = (row: { state: string }) => !['sent', 'failed', 'cancelled'].includes(row.state);

async function scope(conversationId: string) {
  const session = await findSessionByConversation(conversationId, { requireUnique: true });
  if (!session || session.conversationId !== conversationId || isChatBlocked(conversationId) ||
      session.origin?.kind === 'worker' || session.origin?.kind === 'helper') throw new Error('plan_scope_unavailable');
  return session;
}
async function idle(conversationId: string, expected?: string) {
  const session = await scope(conversationId);
  if (expected && expected !== session.id || goalSwitchFor(conversationId).enabled) throw new Error('plan_scope_changed_or_goal_on');
  const policy = await sessionInputPolicy(session.id);
  if (!policy.browserAllowed || (await listInputs()).some(row => row.sessionId === session.id && active(row)))
    throw new Error('plan_requires_idle_chat_and_empty_queue');
  return session;
}
function prune() {
  for (const [key, row] of previews) if (!row.admission && Date.now() - row.createdAt > PREVIEW_TTL) {
    if (row.state === 'generating') cancelTaskRequest(key);
    previews.delete(key);
  }
  // An acknowledged admission no longer needs a preview; recent results are
  // retained for retry of a lost admission response, with a bounded cache.
  for (const [key, row] of previews) if (previews.size >= MAX_PREVIEWS && row.state === 'admitted') previews.delete(key);
}
function publicDraft(row: Draft) {
  return { state: row.state, ...(row.stages ? { stages: row.stages } : {}), ...(row.progress ? { phase: row.progress.phase } : {}), ...(row.error ? { error: row.error } : {}) };
}
export function stopPlaPlanPreviews() { for (const [key, row] of previews) if (row.state === 'generating') cancelTaskRequest(key); previews.clear(); }

export async function plaPlanRequest(action: string, body: unknown, browser: string): Promise<unknown> {
  if (!browser) throw new Error('plan_browser_required');
  if (action === 'queue' || action === 'cancel_queue') {
    const args = action === 'queue' ? queueArgs.parse(body) : cancelArgs.parse(body);
    const session = await scope(args.conversationId);
    const rows = (await listInputs()).filter(row => row.sessionId === session.id && row.conversationId === args.conversationId && active(row) &&
      !row.finishOwner && !row.recovery && row.purpose !== 'decision' &&
      (row.authoredSource === 'objective' && row.stages !== undefined || row.authoredSource === 'none' && row.mode === 'finish'));
    if (action === 'queue') return { entries: rows.map(row => ({ id: row.id, text: row.text, state: row.state })) };
    const ids = cancelArgs.parse(body).ids;
    if (ids.some(key => !rows.some(row => row.id === key))) throw new Error('plan_queue_changed');
    const cancelled = [];
    for (const key of ids) if (await cancelInput(key)) cancelled.push(key);
    return { cancelled };
  }
  const args = (action === 'draft' ? draftArgs : simpleArgs).parse(body);
  const key = args.requestId;
  let row = previews.get(key);
  if (row && (row.browser !== browser || row.conversationId !== args.conversationId)) throw new Error('plan_request_not_owned');
  if (action === 'draft') {
    const { text } = draftArgs.parse(body);
    if (row) { if (row.text !== text) throw new Error('task_request_conflict'); return publicDraft(row); }
    prune();
    if (previews.size >= MAX_PREVIEWS) throw new Error('too_many_plan_previews');
    const session = await idle(args.conversationId);
    // Awaiting the recorder can let another request enter; reserve only once.
    if (previews.has(key)) throw new Error('task_request_conflict');
    for (const [oldKey, old] of previews) if (old.conversationId === args.conversationId && ['generating','ready'].includes(old.state)) {
      // Explicitly starting a new preview from the same browser retires an
      // abandoned draft after a reload/navigation, never an admitted plan.
      if (old.browser !== browser || old.admission) throw new Error('plan_already_generating');
      if (old.state === 'generating') cancelTaskRequest(oldKey);
      old.state = 'cancelled'; delete old.stages;
    }
    if (previews.size >= MAX_PREVIEWS) throw new Error('too_many_plan_previews');
    const target: Draft = { browser, conversationId: args.conversationId, sessionId: session.id, text, createdAt: Date.now(), state: 'generating' };
    previews.set(key, target);
    const publish = (progress: TaskProgressUpdate) => { target.progress = progress; };
    void runTaskRequest(key, JSON.stringify(['plan', text, 'chatgpt']), signal => draftTaskPlan(text, 'chatgpt', publish, signal), publish)
      .then(stages => { if (target.state === 'generating') { target.stages = stages; target.state = 'ready'; } })
      .catch(error => { if (target.state === 'generating') { target.state = 'failed'; target.error = String(error?.message || 'task_failed').slice(0, 300); } });
    return publicDraft(target);
  }
  if (!row) throw new Error('plan_request_not_found');
  if (action === 'status') return publicDraft(row);
  if (action === 'cancel') {
    if (row.admission || row.state === 'admitted') throw new Error('plan_already_admitted');
    if (row.state === 'generating') cancelTaskRequest(key);
    row.state = 'cancelled'; delete row.stages; return publicDraft(row);
  }
  if (action !== 'commit') throw new Error('invalid_plan_action');
  if (row.admission) return row.admission;
  if (row.state !== 'ready' || !row.stages) throw new Error('plan_not_ready');
  const target = row, stages = row.stages;
  const admission = (async () => {
    const session = await idle(target.conversationId, target.sessionId);
    // As in the original idle composer, send the complete plan in its first
    // message. The input store materializes later checkpoints on delivery.
    const entry = await enqueueInput(inputArgs.parse({ id: key, sessionId: session.id, projectId: session.projectId ?? null,
      text: stages[0], objective: target.text, authoredSource: 'objective', stages: stages.slice(1), mode: 'auto', afterTurn: true,
      dueAt: target.createdAt, model: null, reasoningEffort: null }));
    target.state = 'admitted'; return { state: 'admitted', id: entry.id };
  })();
  target.admission = admission;
  try { return await admission; } catch (error) { target.admission = undefined; throw error; }
}
