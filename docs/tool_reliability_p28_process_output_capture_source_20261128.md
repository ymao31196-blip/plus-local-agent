# P28 — Bounded process output capture and diagnostic integrity

Date: 2026-11-28

## Reproduction (installed runtime, no mutation)

P27 task 063f50a0c2094c5886fe71ba60199ebd / execution request 1d5eb606fc274579bc88e3e5d7edf5a5 returned exit code 1, stdout and stderr original lengths 0. The retained Runner response and SQLite task result agreed. This locates the symptom at or before Runner capture, not in downstream task persistence.

Read-only live probes of the installed default Runner:
- ASCII stdout/stderr and nested Python inherited streams were captured.
- Valid UTF-8 U+4E2D followed by newline returned empty stdout while ASCII stderr was retained (execution request c32aebdd01404192be965aa68d871b5e). A UTF-8 Chinese assertion message also disappeared (3eb18d6bea524972bf07ec797457a85e).
- Valid Chinese stdout combined with invalid UTF-8 bytes in stderr returned both streams empty, exit 7 (444c3ab6d7a84983b1df6a5c12b0289a).
- Deliberately silent exit 7 returned genuinely empty streams.

Source inspection: Runner used locale-dependent, strict text-mode subprocess.Popen/communicate. Windows reader-thread decoding failure can discard a stream without preserving already collected diagnostic text. This is a confirmed reproducible defect consistent with P27, not proof that the original P27 command had exactly the same raw bytes.

## Changes

- `src/execution/process_controller.py`: shared bounded pipe draining with incremental UTF-8 replacement decoding, independent stdout/stderr, 20,000-character tails and observed lengths, finite post-exit draining, explicit incomplete capture on read failure or missing EOF. Supports controlled Runner spawn registration and Windows creation flags. Existing runtime-owned process termination/permissions preserved. A completion means EOF was observed, not that invalid bytes have been reversibly decoded.
- `src/execution/execution_runner_service.py`: use the shared controller for one-shot text execution; retain observed lengths in Runner records; preserve partial streams on timeout and cancellation. Probe decoding explicit. No unbounded communicate() after termination.
- `src/execution/execution_backend.py`: use the bounded controller for in-process text mode too; preserve capture issue through IPC. Missing/malformed records are incomplete instead of being indistinguishable from verified empty streams.
- `src/tooling/local_tools.py`, `src/tooling/internal_tool_executor.py`: output_capture status, issues and empty marker; failure on incomplete capture even if exit code is zero; actual nonzero exit retained; retry_safe false for failed/incomplete/timed-out generic processes. Confirmed processes and structured PowerShell expose incomplete capture rather than interpreting compromised outputs as successful structured data. No changes to confirmation/allowlist boundaries.
- `src/execution/execution_runner_runtime.py`, `src/runtime/task_store.py`: cancellation retains original Runner output and exact execution request identity, including recovery; no resubmission.
- `src/runtime/failure_diagnostics.py`: fixed-vocabulary process_no_output / process_output_incomplete diagnostics, without persisting raw additional text in the privacy-safe event projection.
- `tests/test_process_output_reliability.py`: 13 new tests, including valid Chinese/invalid byte reproduction, nested subprocess, direct + IPC, failed durable task, truncation/timeout, mocked inherited pipe without EOF, malformed/missing stream records, no-output diagnostics and cancellation.
- Existing production cancellation/recovery tests augmented with real pre-cancel output and terminal payload assertions.

## Validation

First targeted run: 173 passed, 1 failed; old mocked terminal response omitted both output records, corrected fixture to represent the actual protocol.
Broad regression (46 modules, includes P27): 720 passed, 1 skipped, 1 failed in 180.37 s. The sole failure was a new test incorrectly trying to access the terminal result through a cursor-only progress query. Corrected assertion to fetch the terminal result without a cursor; no source behavior change required.
Final targeted rerun (process output, production cancellation, restart recovery): **25 passed in 19.16 s**, includes the corrected assertion and two subsequently added real UTF-8/durable result cases. Hence 723 distinct cases observed passing across the broad run and final targeted rerun, one skip, no unresolved failure. This is not a claim of a single clean 46-module run after the test-only correction.

AST parse passed for all affected files (new final test additions also executed successfully); selected-path git diff --check exited 0 (LF/CRLF warnings only; untracked tests not included in diff). Source-only isolated temporary configuration, existing Python .test-venv, separate Runner state paths. Installed production Runner not restarted.

Logs:
- .test-venv/p28-target-20261128.log
- .test-venv/p28-core-20261128.log
- .test-venv/p28-final-target-20261128.log
- .test-venv/p28-static-20261128.log

## Boundaries / next

UTF-8 replacement prevents decoder failure from discarding streams, but legacy non-UTF-8 encodings may still need explicit decoding support. No promise of recovering bytes that an application redirected, never flushed, or wrote after the bounded post-exit drain; incomplete EOF is now marked. Both text streams remain bounded; original_length is the observed decoded character count and is a lower bound when capture is incomplete. Private seekable stdin is shared with the prior task controller (non-interactive); sessions are unchanged. No whole-catalog or packaged executable acceptance test in this phase.

A further source-level issue was observed in TaskStore._finish: result records beyond MAX_RECORD_CHARACTERS (2,000,000 chars) are replaced by a raw JSON tail, obscuring individual action statuses, diagnostics and recovery identifiers. The event path likewise truncates oversized serialized events to JSON tails. Candidate P29: structured per-action bounded result projection, preservable diagnostic and recovery fields, explicit paging/omission semantics, and compatibility with existing cursor-based task retrieval. Do not conflate this with P28 capture-layer failure.

No full build, install, restart of installed PLA, Git commit/push/tag or Browser Companion source edits.
