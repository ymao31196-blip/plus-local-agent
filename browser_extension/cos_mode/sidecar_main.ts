/* PLA-owned bootstrap; the imported mode, input, bridge and durable code is
 * pinned CoS source. No CoS desktop window, MCP server, tunnel or tool server. */
import { app } from 'electron';
import path from 'node:path';
import { initConfigPath, loadConfig, saveConfig, getConfig } from './config.js';
import { initLogFile, flushLogBeforeExit } from './logger.js';
import { initSecretsPath, secureStorageStatus } from './secrets.js';
import { initSessionStore, flushSessions, setRecordingStorageLimit } from './session/store.js';
import { initDurableStore, readDurable, flushDurable } from './durable.js';
import { restoreGoalObjectives, restoreGoalSwitches, restoreGoalOutcomes, restoreGoalReplies,
  GOAL_OBJECTIVES_STATE, GOAL_SWITCHES_STATE, GOAL_OUTCOMES_STATE, GOAL_REPLIES_STATE,
  type GoalObjectivesSnapshot, type GoalSwitchesSnapshot, type GoalOutcomesSnapshot, type GoalRepliesSnapshot } from './goal.js';
import { GOAL_HELPER_SIZE_STATE, restoreGoalHelperSize } from './goal-helper-size.js';
import { restoreRequestCorrelations } from './session/correlation.js';
import { restoreBlockedChats } from './session/blocked-chats.js';
import { restoreTrustedChats } from './session/trusted-chats.js';
import { CONTINUATIONS_STATE, restoreContinuations, type ContinuationSnapshot } from './session/continuation.js';
import { restoreChatModels } from './chat-models.js';
import { initConnectorProofPath, loadConnectorProof } from './connector-proof.js';
import { initBrowserProofPath, loadBrowserProof } from './browser-proof.js';
import { initWorkerArchivePath, loadWorkerArchive } from './worker-archive.js';
import { loadConnectorIdentity } from './connector-identity.js';
import { startBridge, shutdownBridge } from './bridge.js';
import { DEFAULT_RECORDING_STORAGE_GIB } from '../shared/session.js';

let stopping: Promise<void> | null = null;
let initialized = false;
export async function startModeEngine() {
  const data = app.getPath('userData');
  initLogFile(path.join(data, 'engine.log'));
  initConfigPath(data); initSecretsPath(data); initSessionStore(data); initDurableStore(data);
  initConnectorProofPath(data); initBrowserProofPath(data); initWorkerArchivePath(data);
  initialized = true;
  // Independent data and no CoS tool execution. Mode actions use ChatGPT's
  // original browser helper; no provider API key is required or imported.
  const before = await loadConfig();
  await saveConfig({...before, roots:[], readOnly:true,
    capabilities: Object.fromEntries(Object.keys(before.capabilities).map(k=>[k,false])) as typeof before.capabilities,
    multiAgent:{...before.multiAgent,enabled:false,allowUnattributedCalls:false,recoverAgentTabs:false,autoWorktrees:false,archiveWorkerChats:false},
    controlApi:{...before.controlApi,enabled:false,allowActions:false},
    compaction:{...before.compaction,auto:false},
    ui:{...before.ui,chatBrowser:'chrome',autoConnect:false,autoRefreshPlugins:false,startAtLogin:false,autoContinue:false,localAppUsage:false,turnNotifications:false},
    goal:{...before.goal,enabled:false,backend:'chatgpt',loopBackend:'chatgpt'}
  });
  setRecordingStorageLimit(getConfig().sessions.storageLimitGiB ?? DEFAULT_RECORDING_STORAGE_GIB);
  await loadConnectorIdentity(); await loadConnectorProof(); await loadBrowserProof(); await loadWorkerArchive();
  await restoreChatModels();
  restoreGoalObjectives(await readDurable<GoalObjectivesSnapshot>(GOAL_OBJECTIVES_STATE));
  restoreGoalSwitches(await readDurable<GoalSwitchesSnapshot>(GOAL_SWITCHES_STATE));
  restoreGoalOutcomes(await readDurable<GoalOutcomesSnapshot>(GOAL_OUTCOMES_STATE));
  restoreGoalReplies(await readDurable<GoalRepliesSnapshot>(GOAL_REPLIES_STATE));
  restoreGoalHelperSize(await readDurable(GOAL_HELPER_SIZE_STATE));
  await restoreRequestCorrelations(); await restoreBlockedChats(); await restoreTrustedChats();
  await restoreContinuations(await readDurable<ContinuationSnapshot>(CONTINUATIONS_STATE));
  const storage=await secureStorageStatus();
  if(!storage.available) throw new Error('secure_storage_unavailable');
  const port=await startBridge();
  if(!port) throw new Error('mode_bridge_unavailable');
  return {port,secureStorage:true,goalBackend:getConfig().goal.backend,loopBackend:getConfig().goal.loopBackend};
}

export function stopModeEngine() {
  if (!stopping) stopping=(async()=>{
    if (!initialized) return;
    await shutdownBridge();
    await flushSessions(); await flushDurable(); await flushLogBeforeExit();
  })();
  return stopping;
}
