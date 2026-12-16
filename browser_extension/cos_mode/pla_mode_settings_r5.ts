/** Authenticated mode-only settings; no roots, credentials, or execution authority. */
import { createHash } from 'node:crypto';
import { z } from 'zod';
import { getConfig, updateConfig } from './config.js';
import { getChatModels, requestChatModels } from './chat-models.js';
import { retireGoalDrafts } from './goal.js';
import { REASONING_EFFORTS } from '../shared/session.js';
import { DEFAULT_HELPER_CHAT_MODEL, resolveChatModel } from '../shared/chat-models.js';
import { MAX_GOAL_SYSTEM_PROMPT_CHARS } from '../shared/goal.js';
import { PLA_DEFAULT_PLAN_PROMPT } from '../shared/pla-mode-settings.js';
import type { GoalSettings } from '../shared/types.js';

function fields(goal: GoalSettings) {
  return {
    helperModel: goal.helperModel ?? DEFAULT_HELPER_CHAT_MODEL,
    helperReasoning: goal.helperReasoning ?? 'high',
    prompt: goal.prompt, objectivePrompt: goal.objectivePrompt, loopPrompt: goal.loopPrompt,
    planPrompt: goal.planPrompt ?? PLA_DEFAULT_PLAN_PROMPT,
    planMaxStages: goal.planMaxStages ?? 12,
    automaticApp: goal.automaticApp ?? 'none'
  };
}
function revision(goal: GoalSettings) {
  return createHash('sha256').update(JSON.stringify(fields(goal))).digest('hex');
}
function snapshot() {
  const config = getConfig().goal;
  return { settings: fields(config), revision: revision(config), catalog: getChatModels() };
}
const prompt = z.string().trim().min(1).max(MAX_GOAL_SYSTEM_PROMPT_CHARS);
const args=z.object({
  revision:z.string().regex(/^[a-f0-9]{64}$/),
  settings:z.object({helperModel:z.string().trim().min(1).max(80),
    helperReasoning:z.enum(REASONING_EFFORTS),prompt,objectivePrompt:prompt,loopPrompt:prompt,
    planPrompt:prompt,planMaxStages:z.number().int().min(2).max(12),
    automaticApp:z.enum(['none','pla'])}).strict()
}).strict();

export async function plaModeSettingsRequest(action: string, body: unknown) {
  if(action==='get') return snapshot();
  if(action==='refresh_catalog') { requestChatModels(false); return snapshot(); }
  if(action!=='save') throw new Error('invalid_mode_settings_action');
  const wanted=args.safeParse(body);
  if(!wanted.success) throw new Error('invalid_mode_settings');
  await updateConfig(latest=>{
    const old=fields(latest.goal), next=wanted.data.settings;
    if(revision(latest.goal)!==wanted.data.revision) throw new Error('mode_settings_conflict');
    const modelChanged=next.helperModel!==old.helperModel, effortChanged=next.helperReasoning!==old.helperReasoning;
    if(modelChanged||effortChanged){
      const catalog=getChatModels();
      const offered=resolveChatModel(catalog.models,next.helperModel);
      if(catalog.state!=='ready'||!offered||offered.id!==next.helperModel) throw new Error('model_not_observed');
      if((effortChanged||offered.efforts.length)&&!offered.efforts.includes(next.helperReasoning))
        throw new Error('reasoning_not_observed');
    }
    return {...latest,goal:{...latest.goal,...next}};
  },(next,prior)=>{
    const a=fields(next.goal),b=fields(prior.goal);
    if(a.helperModel!==b.helperModel||a.helperReasoning!==b.helperReasoning||
       a.prompt!==b.prompt||a.objectivePrompt!==b.objectivePrompt||a.loopPrompt!==b.loopPrompt||
       a.automaticApp!==b.automaticApp) retireGoalDrafts(false);
  });
  return snapshot();
}
