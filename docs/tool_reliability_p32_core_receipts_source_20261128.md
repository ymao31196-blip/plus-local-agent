# P32 — Pre-dispatch receipts for low-frequency native Core writes
Date: 2026-11-28 (source-only; D:\AI_Tools\plus-local-agent)

## Problem and scope
P31 documented an actual successful core.file_operation move with no synchronous receipt. P32 covers precisely eleven additional public broker capabilities, using P31's existing SQLite TaskStore receipt rather than introducing another store or public tool:

| Capability | Retained direct request fields (when provided) |
| --- | --- |
| core.file_operation | operation, source, sources, destination, root, destination_root, overwrite |
| core.git_stage | cwd, root, expected_head, changes[].path, changes[].expected_sha256 |
| core.git_remove | cwd, root, expected_head, paths |
| core.git_commit | cwd, root, expected_head, paths |
| core.project_state_init | project_path, root |
| core.project_state_update | project_path, root, expected_revision, lifecycle |
| core.project_checkpoint | project_path, root, expected_revision |
| core.project_decision_record | project_path, root, expected_revision |
| core.project_evidence_record | project_path, root, expected_revision, kind, status, artifact_sha256 |
| core.project_acceptance_set | project_path, root, expected_state_revision, expected_contract_revision |
| core.project_acceptance_evaluate | project_path, root, expected_state_revision, expected_contract_revision |

P31's six independent native tools and synchronous runtime.execute_actions remain supported. The resulting direct receipt whitelist is 17 native tools. Independent verification, specialized confirmation/permission/destructive/external operations (including Git tag/push, workspace-root changes, artifact cleanup), transactions, and external providers retain their existing semantics; no generic receipt admission based solely on write_local.

## Implementation
- src/runtime/sync_receipt.py: one explicit RECEIPT_LOCAL_FIELDS policy for descriptor exposure, dispatch, TaskStore admission and direct request projection. The original canonical full request SHA-256 continues to distinguish all arguments, including fields omitted from persisted request projection. Direct Git commit message, project objectives, labels, rationale, evidence prose/specification and acceptance checks/bindings are not copied into the retained request; results and observations can still hold user data. Batch persistence stays unchanged.
- src/runtime/task_store.py: shares the explicit native policy, retaining P31 reservation, result retention, dedup, context and restart handling. No new schema table or migration.
- src/capabilities/native_capabilities.py and core_capabilities.py: shared receipt descriptor/handler adapter; production registration publishes optional receipt_id (32 lowercase hexadecimal) only for the intended Core tools and routes through execute_synchronous. Embedded registration without TaskStore keeps existing handlers and schemas. No risk, confirmation, transaction or workspace-permission change. Only runtime process capabilities discard the transport request_id; unknown Core native arguments retain their original rejection behavior.
- Original data payload remains unchanged on normal completion; meta.execution_receipt supplies task_id, task_status, retry_safe=false and read-only runtime.task_result. Explicit client receipt IDs must be chosen before first submission; generated IDs are correlated with broker invocation. Same ID/exact request/conversation never replays; different arguments conflict, including changed fields omitted from persisted requests.

## Failure and recovery boundaries
A receipt proves durable intent, not an atomic or exactly-once side effect, rollback, or business success. Receipt setup failure blocks dispatch. Interrupted parent Git/file/project operation may have taken effect, so the restart record is failed with TaskInterruptedByRestart and no replay, not an assertion that the work did not occur. Native validation failures continue to reach the caller while the receipt preserves the failure. A nested Git execution identity is not the entire Git action's authoritative result: existing run_process-only automatic recovery is unchanged. A pass acceptance evaluation remains unverified; completing its receipt does not promote the project. P31's retention-volume and conversation authorization caveats still apply.

## Validation
- Initial focused run: 45 passed (22 P32 + 23 P31), in 8.16s.
- After reviewing transport control arguments, two more P32 cases were added (Core request_id rejection, real FastMCP public lookup). Four-module focused rerun: 93 passed in 10.56s (P32, P31, native capabilities, Core capabilities).
- Eleven independent SQLite-reader probes verified running task and receipt were committed before native dispatch, exact arguments forwarded without receipt_id, original return data, minimized request projection, duplicate prevention and conflicts on changed omitted data.
- Real isolated move and overwrite guard; abrupt subprocess exit code 37 AFTER actual source-to-target move, restored receipt failed/no-replay, recreated source remains untouched. Synthetic nested Git production identity abrupt exit cannot convert the failed parent into child success.
- Real isolated Git init/stage/commit/remove verified exact SHA/HEAD guards, only one commit, duplicate non-execution, stale HEAD refusal, staged deletion. No writes to production Git index or refs.
- Real isolated project state init/update/checkpoint/decision/evidence/acceptance set/evaluate verified revision guards, append-once logs, pass remains unverified and candidate lifecycle unchanged.
- Injected predispatch DB failure, rejected unsupported tools, exact production descriptor scope, unchanged risk/confirmation/transaction flags, both public task_result paths.
- Exact final P32 test file (including the last production-descriptor and transaction-flag assertions): 24 passed in 7.37s.
- Expanded 60-module regression: 860 passed, 2 skipped, 0 failed in 179.65s, exit 0. This run began before the final transport-control adjustment and two extra P32 cases; the subsequent focused 93-test run and exact final 24-case run cover those changes. No claim that all 60 modules were rerun after the final adjustment.
- AST parse of five implementation/test files and scoped git diff --check passed (informational LF-to-CRLF warning only).

Logs: .test-venv/p32-targeted.log, .test-venv/p32-final-targeted.log, .test-venv/p32-exact-final.log, .test-venv/p32-regression.log, .test-venv/p32-next-risk.log.

No Desktop packaging, installation, production Runtime restart, Git commit/push/tag in the actual repository, or Browser Companion edits. Preserve prior working-tree changes.

## Recommended next phase
P33: independently verify the remaining project acceptance verifier's crash/recovery semantics. The source currently performs multiple evidence checks (including pytest via run_process), writes a verification record, and on success separately atomically updates the frozen project state; a Python exception is handled, but abrupt exit between record and state update requires explicit reconciliation. A child's successful Runner result alone cannot certify the parent verifier or promote lifecycle. Keep confirmation-protected operations and provider-specific recovery independent until their actual boundaries have been audited; avoid blindly applying a universal replay/recovery contract.

Confirmed next-stage risk by isolated subprocess probe using the actual public core.project_verify_acceptance broker route and a real file_sha256 evidence check. Injected os._exit(37) at the state-write boundary after the verification record was fsynced. The persisted verification record claimed verification_status=verified and promoted_state_revision=3, while STATE.yaml remained lifecycle=frozen and revision=2. The public verifier descriptor has no receipt_id. This is a reproducible recovery gap, not a hypothetical failure; no production workspace changes and no verifier repair in P32.

