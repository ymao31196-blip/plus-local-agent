# P2 native tool migration handoff — 2026-11-24

## Scope
Development checkout only. Existing public MCP tools preserved: AST comparison against HEAD confirms 25 source-declared top-level tools and unchanged function signatures/return annotations (the installed ChatGPT connector had exposed 23 in P0). No rebuild, deployment, restart, reconnect, commit or push.

## Changes
- New src/capabilities/native_capabilities.py supplies 16 native-to-capability adapters. Core: list_directory, read_text, extract_document_text, write_text, replace_text, search_text, git_status, git_diff, apply_patch, apply_changeset. Runtime: run_process, run_powershell, execute_actions, submit_task, task_result, cancel_task.
- Core and Runtime register the adapters with the existing broker, keeping original local action implementations, workspace boundaries, process/cmdlet allowlists, execution backend selection, steering, hash preconditions, and TaskStore persistence/cancellation.
- Native submit_task and the adapter share submit_task_request; runtime task handlers use a store getter so native and brokered routes use the same active store. Batch and task schema restrict local action names to existing allowlists (invalid names rejected earlier); do not accept arbitrary capability IDs.
- Broker reports native process nonzero exit, blocked operations, failed changesets and partial batches as is_error=true while retaining original result data. Reading a failed/cancelled task remains a successful observation; unknown task ID remains an error.
- Git steering now recommends core.git_status and core.git_diff; original native wrappers remain present until P4. Updated affected tests.
- Artifact ResourceLink exporters, provider_doctor, diagnose_client and public discovery/invoke surfaces remain unchanged. P4 must decide final retained surface and validate typed artifact transport.

## Verification
- New tests/test_native_capabilities.py: 9 tests covering registration/grouping, real temporary file operations and SHA checks, schema/path/program/cmdlet denials, Git/service steering, nonzero process results, failed changeset, batch allowlist/stop-on-error, shared persistent task store and failed-task observations.
- Initial expanded regression had environment-related failures due to inherited desktop runtime variables and subprocess pytest availability. Repeated using an isolated source-test process, temporary state, existing Python 3.11 build venv and existing pytest packages; no production config changes.
- Final unified regression: 333 passed, 1 skipped in 91.56s (18 test modules, including P1, P2, core, registry, steering, execution, file ops, changeset, broker, provider hotplug, MCP manager, task recovery, tool schema and attribution).
- AST public interface comparison: old 25, new 25, all signatures identical.
- Installed PLA-test is not yet updated; real ChatGPT E2E pending P4/P5. Full repository regression remains a later release gate.

## Next P3
Implement dynamic enabled Skill metadata discovery. Existing skill-library.states lacks descriptions; find rejects empty query. Prefer bounded read-only metadata snapshot API, with revision and invalidation on source/skill lifecycle changes; integrate typed Skill summaries into component search or expansion without full SKILL.md loading. Preserve explicit load, advisory trust boundary, and availability checks. Avoid per-Skill RPC fanout and new top-level MCP tools.
