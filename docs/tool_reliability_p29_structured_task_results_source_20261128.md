# P29 — Structured durable task result retention
Date: 2026-11-28 (source-only; Windows repo D:\AI_Tools\plus-local-agent)

## Problem reproduced
A synthetic terminal batch of 100 actions (25,000 output characters each, early failure exit 7) serialized to 2,520,638 characters with default JSON formatting. Prior whole-JSON tail retention (~20,098 characters) lost the action list and early execution_request_id. A large execution_started observation similarly lost the recovery ID. No external program or production task was executed in the reproduction.

## Source changes
- src/runtime/task_result_projection.py: bounded compact JSON, structured diagnostics-first summaries, fair per-item quota, bounded result pages/chunks, structured oversized event/request views, explicit omissions.
- src/runtime/task_store.py: additive task_result_pages/task_result_items SQLite tables; atomic terminal state + summary + retained items; legacy inline records remain readable; pagination/chunk lookup never executes actions; event cursor page budget; retained synchronous results publish actual already-executed status. Large request display is compact, stored request remains intact for dedup/recovery.
- src/capabilities/native_capabilities.py: task-result schema/forwarding; route batches of >=8 actions or >16k serialized action characters to durable execution before actions start (existing time/request ID rules also remain); if a small synchronous batch unexpectedly exceeds the inline result ceiling, retain once with true terminal outcome. If retention fails, report partial/actual action_status, retry_safe=false. Never replay.
- src/server.py: only task_result wrapper signature/docs/forwarding; unrelated Browser Companion work not edited.
- tests/test_task_result_paging.py: 22 tests, including genuine TaskStore worker path with fake actions, restart, page/chunk bounds, quota, old records, invalid params, synchronous true status/exit identity, storage failure and rollback, no replay.
- tests/test_durable_runtime.py: follow event cursor continuation instead of assuming stdout and stderr always fit a single page.

## Exact source reproduction after fixes
Input: 2,520,638 chars (default JSON).
Retained per-item JSON: 2,518,550 chars (compact JSON, not a loss of data).
100/100 items via pages; 0 truncated items; first exit 7, exact first execution_request_id, last index 99.
Default summary: 22,938 chars with default JSON formatting.
Large event retained execution_request_id and backend_preference plus payload_projection indicating omissions.
No operation was replayed.

## Query contract
Both task_result and runtime.task_result capability support result_offset/result_limit (default 10; max 20 items); result_item/result_chunk_offset (16,000 raw serialized characters per chunk). Follow next_offset; assemble chunks in order before decoding JSON. Explicit page/chunk modes are mutually exclusive with event cursor. The result page object has a 64,000 serialized-character budget (not a guarantee for the full MCP envelope or byte size).
Small results stay inline and legacy inline records can be paged. Legacy whole-tail records explicitly report legacy_truncated/recoverable=false; missing original data cannot be restored.
Per-item compact JSON quota <=160,000 characters; total item payload <=6,000,000 characters fairly allocated (metadata/database overhead and protocol escaping are additional). Fields too large for quota may be omitted with explicit markers; these omitted bytes cannot be recovered by paging. Single large values aren't silently presented as valid split JSON. Event observation retention remains 256 per task; early events can be evicted. Terminal result retention is not an incremental per-action checkpoint against abrupt restart mid-batch.

## Validation (isolated source, no installer/build/restart)
- Final core regression: 49 modules, 780 passed, 1 skipped, 0 failed in 185.58s; process exit 0. Includes 22 P29 cases.
- Standalone P29: 22 passed in 4.41s. Earlier targeted run before adjustments 233 passed/1 failed because the old test assumed all observations on one page; corrected the test to follow cursor pages, final regression passed.
- MCP source FastMCP Client: actual top-level task_result and brokered runtime.task_result schemas and page/chunk parity verified, 16,000-char chunk. Initial independent smoke harness had temporary SQLite file locks on Windows at cleanup (assertions passed); moved isolated stores into subprocess so OS locks release before temp cleanup; final run exit 0, earlier temp directories removed.
- Python AST parse 6 changed source/test files: pass; scoped git diff --check: exit 0, informational LF->CRLF warning.
- Logs under .test-venv/: p29-repro-20261128.log; p29-repro-fixed-20261128.log; p29-paging-final-20261128.log; p29-core-20261128.log; p29-interface-20261128.log; p29-next-risk-20261128.log.
- Installed runtime remains unchanged; no package/wheel/installer, no production restart, no Git commit/push/tag.

## P30 recommendation — durable recovery identity and action checkpoint
Confirmed separately with synthetic SQLite records: after execution_started and 257 process_output observations, MAX_EVENTS=256 removes the sole execution_started row. Reopening TaskStore finds no recovery identity and marks the synthetic running process failed with TaskInterruptedByRestart. No program actually ran and no production runtime restart was performed. This demonstrates a recovery identity should not live exclusively in a bounded observation ring.
Also, a batch currently publishes action results at terminal _finish only; interruption can leave earlier action effects without a durable per-action checkpoint. Next phase should preserve authoritative recovery identity independently of the observation ring, then consider per-action checkpointing and restart reconciliation. No automatic replay of uncertain actions.
