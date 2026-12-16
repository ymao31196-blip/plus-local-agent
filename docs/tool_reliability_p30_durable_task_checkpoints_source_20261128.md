# P30 — Durable recovery identity and batch checkpoints
Date: 2026-11-28 (source-only; D:\AI_Tools\plus-local-agent)

## Problem and scope
P29 synthetic reproduction proved that the 256-observation ring can evict execution_started, causing an otherwise recoverable production Runner task to lose its original execution_request_id. Cancellation used the same vulnerable event lookup. Durable batch results were only published at the terminal _finish; abrupt process exit could lose returned prefix outcomes despite existing side effects.

P30 separates authoritative execution identity from bounded observations, preserves action intent/outcome one at a time for TaskStore-owned batches, and reconciles only durable evidence. No action is automatically replayed after restart; undispatched suffix remains undispatched. This does not yet add pre-dispatch durability to short synchronous calls that bypass TaskStore.

## Source changes
- src/runtime/task_checkpoints.py: additive SQLite task_batch_progress, task_action_checkpoints and task_execution_identities tables, exact validated Runner ID scoped to action index (-1 single), checkpoint sequencing, bounded outcome projection, explicit recovery/progress fields, terminal reconstruction with original P29 omissions intact.
- src/runtime/task_store.py: writes identity in execution_started transaction before backend dispatch, legacy single migration from intact event, cancellation targets current action only, start/return commits before next dispatch; recovery of a running single or active batch run_process queries the original production Runner. Persisted cancel intent forwarded idempotently; confirmed cancel outcomes survive another restart. Terminal transition atomically transfers payload ownership to terminal result and releases duplicated checkpoint payload. Worker lost with terminal write failure returns available checkpoint metadata and no-replay guidance. Legacy interrupted batches without checkpoints report legacy_unavailable; no invented action mapping.
- src/tooling/internal_tool_executor.py: optional before/after hooks around each already-validated action, propagate checkpoint failure without dispatching following actions.
- src/capabilities/native_capabilities.py and src/server.py: narrow task_result description update, no new top-level MCP tool or input parameter; no Browser Companion changes.
- tests/test_task_checkpoints.py: 21 tests, including process exit on second synthetic action, observation eviction, live cancellation/current vs stale ID, recovery query, large truncated checkpoint paging, storage failures/rollback, second restart confirmed cancellation, returned indeterminate distinction, lost terminal write, legacy batch.

## Checkpoint semantics
task_result includes batch_checkpoint: state active/terminal/owner_lost/legacy_unavailable, actions_requested, returned_indices, uncertain_indices, started_unreturned_indices, not_started_indices, confirmed_cancelled_indices, truncated_checkpoint_indices, recovery_queries, retry_safe=false (for new durable batches). Indices are zero-based. Returned means an outcome was recorded, not success or proof of no side effect; an indeterminate returned outcome can also be in uncertain_indices. A started but unreturned action may have been interrupted before or after actual side effects. During active tasks this is an in-flight state. Absence of an intent is proof of no dispatch only for checkpoint-tracked actions, not older batches. A failed query retains recoverable original identity with exact request arguments; use runtime.execution_runner_result, not resubmit.

Large checkpoint payloads use min(160k,6M/requested_count) compact JSON characters per action. A truncated field cannot be reconstructed; omission metadata is preserved by existing result paging. A fresh terminal result can retain more than the intermediate quota if fewer actions ran; truncated_checkpoint_indices describes the checkpoint stage. During execution, checkpoint payloads temporarily occupy SQLite storage; after terminal commit release_payloads sets payload NULL while retaining summary/indices/identity. This is logical release, not a guarantee SQLite file size shrinks. Existing event ring max 256 deliberately remains. The task database must be writable; if both checkpoint and terminal writes fail, there is no guarantee an uncommitted result survives. No checkpoint guarantee for small synchronous batches/direct calls without TaskStore.

## Experiments
- Real abrupt isolated worker process exited code 37 during second fake action. Marker contained actions 0 and 1 only; returned prefix index 0 recovered exactly, index 1 uncertain, index 2 not_started. Resubmitting same task request_id deduplicated without rerunning.
- Single production identity survives 257 extra observations; original Runner query on restart and targeted live cancellation still work. Batch cancellation does not forward stale Runner ID from a previous completed action. Legacy single recovery remains compatible.
- Active batch production runner recovered original index by query alone; unknown runner keeps uncertain index/recovery query, returned prefix remains. Remaining actions never auto-run. Confirmed recovered cancellation and second-restart persisted cancellation preserved.
- 100 fake read actions with 25k content each: 100 calls, 2,510,380 retained compact JSON chars, zero truncated items and zero duplicate checkpoint payloads after terminal commit; 0.875s observed in isolated test environment (not a general performance promise).
- Actual source FastMCP Client: both top-level task_result and runtime.task_result capability show same checkpoint indices [0]/[1]/[2]; failed task query valid read, paged prefix identical.
- Source packaging inspection: desktop/packaging/runtime.spec collects runtime submodules (new module statically imported). No actual freeze/installer performed.

## Validation
- Final core regression: 50 modules, 801 passed, 1 skipped, 0 failed in 186.33s; process exit 0. Includes 21 P30 cases.
- Initial targeted run 7 modules: 148 passed in 24.38s (before four additional cases).
- Final standalone P30 module: 21 passed in 6.14s.
- AST parse 6 source/test files and scoped git diff --check succeeded; informational LF->CRLF warnings.
- Test logs: .test-venv/p30-target-20261128.log; p30-checkpoints-final-20261128.log; p30-core-20261128.log; p30-interface-20261128.log; p30-scale-20261128.log; p30-next-risk-20261128.log.
- No production runtime/build/installer/restart or Git commit/push/tag. No Browser Companion files modified.

## P31 recommendation — pre-dispatch receipts for synchronous calls
Source reproduction in isolated subprocess of 2-action short synchronous runtime.execute_actions: first synthetic effect recorded, subprocess exits 37 before result retention, TaskStore tasks=0 and checkpoint_rows=0. Existing synchronous contract prioritizes low latency and does not allocate task identity before execution; P29 only retained unexpectedly oversized completed results. Consider durable pre-dispatch receipts for mutation/synchronous calls while maintaining normal synchronous result shape, with opt-in stable request identity/dedup and read-only receipt lookup. Preserve policy checks and avoid blindly replaying uncertain actions, especially provider side effects. No claim that all external providers offer idempotent execution.
