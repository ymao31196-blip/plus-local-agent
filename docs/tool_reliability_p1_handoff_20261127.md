# Tool reliability P1 handoff — 2026-11-27

## Scope and baseline

Follow P0 (`docs/tool_reliability_p0_handoff_20261127.md`); this phase targets text search and process/Runner failure reliability, not a complete inventory of every capability. No permission, tunnel, routing, packaging or Git history changes.

Audit sample since event sequence 463024: core.search_text 69 terminal calls (62 success, 5 timeout, 1 missing resource, 1 policy denied); runtime.run_process 153 (127 success, 19 process exit, 2 validation, 1 policy denied, 4 execution error); runtime.run_powershell 4 success. These include deliberate negative tests. Nonzero child exit (e.g. pytest failure) is not infrastructure failure. Current deployed runtime cannot locate rg, so fallback search is the main path.

## Implemented

- `src/tooling/local_tools.py`: one Root policy snapshot per search, resolved-path checks remain in place; fallback directory pruning (node_modules, __pycache__, site-packages), explicit include_generated opt-in; explicitly selected generated targets remain searchable. Deadline checkpoints during traversal and line scanning; fallback budgets 10,000 files, 128 MiB aggregate, 16 MiB/file, 1 MiB/line. Bound match excerpts and total returned text. Binary/invalid UTF-8 file matches withheld until validated. Deadline/budget/backend errors preserve verified earlier matches and return status=partial with reason, truncation and recovery suggestion. Result limit is a normal completed truncated response. rg stderr drained to a temporary file, bounded JSON line parsing and malformed event handling. Native rg is not installed in the deployed environment; mocked coverage only. rg has a deadline and output limit; fallback scan budgets are specifically fallback limits.
- `src/tooling/internal_tool_executor.py`, `src/server.py`, `src/capabilities/native_capabilities.py`: expose search option, propagate partial outcome as failure with structured data; handle Runner submission/result exceptions without replay. PowerShell structured JSON decode error no longer reports success even on returncode=0.
- `src/execution/execution_runtime.py`, `src/execution/execution_runner_service.py`: allow legitimate empty argument strings; executable must be nonempty; NUL rejected. Frozen pytest alias invokes Python rather than relaunching the packaged Runtime. Explicit program path preserved.
- `src/execution/execution_runner_runtime.py`: typed submit/result failures and indeterminate responses. Preserve execution_request_id, retry_safe=false and recovery capability runtime.execution_runner_result for indeterminate execution. No blind retry of potentially side-effecting commands; pre-submit fallback and already-permitted repeatable-read fallback preserved.
- `src/runtime/failure_diagnostics.py`: wrapped timeout and safe bounded failure details for search, Runner and PowerShell; no raw output/message added to the diagnostic projection.

## Verification

Source tests using repository .test-venv/Scripts/python.exe and isolated test-only environment (PLA_DESKTOP_RUNTIME=0, AGENT_PLA_ROOT=D:\\AI_Tools\\plus-local-agent, AGENT_WORKSPACES_CONFIG and PLA_DESKTOP_MANIFEST_DIR point to existing .test-venv/_p0_isolated_* fixtures, PLA_EXTERNAL_PROVIDERS empty).

- 81 passed: test_tool_reliability_p1.py, test_native_capabilities.py, test_failure_diagnostics.py, test_production_runner_backend.py, test_production_task_recovery.py, test_runner_request_ledger.py (final retest after malformed-rg and real Runner empty-argument coverage).
- 134 passed: test_native_capabilities.py, test_foundation_tools.py, test_execution_runtime.py.
- 108 passed: test_tool_schema.py, test_changeset.py, test_multi_root.py, test_runtime_parity.py, test_server_run_process_backend.py.
- 310 unique test cases collected across the above suites, all passed in their groups (13 overlapping native tests). No skipped tests in P1 groups. These are targeted regressions, not a full repository test suite.
- Edits applied via SHA-256 checked changesets; new targeted regression file plus added broker and Runner tests.

## Pending

The current installed Desktop package predates these source changes. Do not claim live tool error rates have improved until rebuilt/reinstalled and post-install read-only smoke tests plus audit measurement. Native rg real executable path remains unverified. Next phase: full capability inventory and risk-ranked audit of remaining tool groups, especially task cancellation/recovery, external providers and lifecycle/network failures; distinguish caller/expected policy failures from infrastructure, check schemas and semantics in read-only/non-destructive probes, then rebuild/acceptance with user consent as necessary. No automatic retries for unclear mutating requests.
