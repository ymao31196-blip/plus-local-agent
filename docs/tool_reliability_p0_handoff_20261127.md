# Tool reliability P0 handoff — 2026-11-27

## Scope
Continues the all-tool reliability audit (6205 terminal events, 36 capabilities, 111/1699 non-poll failures). P0 addresses file-edit reliability first; P1 search and process failure recovery remain open. No release, Git write, Desktop install, routing, workspace permissions, or Tunnel change in this round.

## Implementation
- `src/tooling/local_tools.py`: exact old/new matching treats CRLF, LF and CR as logical newlines, keeps unchanged text byte-for-byte, retains existing local line-ending style when replacing, reports actual replacement count (including negative/all and zero counts). Structured edits enforce non-empty old text, bounded input/output, exact expected match count (default 1). `apply_patch` accepts either legacy unified diff or `edits`; structured mode requires expected_sha256.
- `src/project/changeset_manager.py`: each entry may contain exactly one of patch or edits, always with path and expected_sha256. Sequential edits are evaluated in preflight; all existing files remain untouched on preflight failure. Existing stage, hash recheck, commit, rollback and recovery behavior retained. Mixed patch/edits across files supported. Total output bounded.
- Internal and native capability schemas and legacy server adapter updated without changing top-level discovery surface. No fallback from failed patch to an inferred edit.
- `src/runtime/failure_diagnostics.py`: privacy-safe fixed failure_detail values patch_format, patch_context_mismatch, hash_conflict, text_not_found, text_match_count, edit_validation, write_failed; failed_phase preflight/stage/commit when applicable. Provider errors no longer hide recognized changeset errors. No raw error content persisted by this logic.
- New tests in test_changeset.py and test_native_capabilities.py. Updated the stale mock in test_desktop_activity.py for Runner readiness, because the activity-boundary test explicitly uses fake children. Production lifecycle unchanged.

## Examples (new build only)
Single-file:
```json
{"path":"src/demo.py","expected_sha256":"<64 hexadecimal characters from current read>","edits":[{"old":"return a - b","new":"return a + b"}]}
```
Multi-file: `{"changes":[{"path":"a.py","expected_sha256":"...","edits":[{"old":"x = 1","new":"x = 2"}]},{"path":"b.py","expected_sha256":"...","patch":"@@ -1 +1 @@\n-old\n+new\n"}]}`. Each edit applies sequentially within a file; expected_matches optionally declares the exact number of occurrences to replace (1–128). If actual count differs, no write.

## Verification
- Before: 49 focused tests passing; after: 72 passing (23 added).
- Foundation tools/failure diagnostics/file operations/multi-root: final per-test outcomes 202 passing, 1 skipped; first attempt mixed installed Desktop environment with development tests, causing 21 root-policy/path failures. All 43 multi-root tests passed with source-only settings.
- Broker/core capabilities/steering/conversation activity/desktop activity/public component surface: 85 distinct tests eventually passing (77 initial, 7 isolated retries, remaining activity-boundary fixture updated and reverified).
- Desktop activity plus lifecycle supervisor: 26 passed (overlaps previous group; do not double-count).
- 359 distinct passing across the first three test groups and one skip; the additional lifecycle-supervisor tests are included in the separate 26-pass report. All explicitly observed failed group members were reverified. This is not a full repository suite; the initial single large batch timed out before terminal results.
- Test interpreter: repository .test-venv/Scripts/python.exe. The installed Python runtime has no pytest. Source-only test subprocess settings were used when needed: PLA_DESKTOP_RUNTIME=0, AGENT_PLA_ROOT=the source repository, AGENT_WORKSPACES_CONFIG=isolated absent test config, PLA_DESKTOP_MANIFEST_DIR=isolated absent test manifest location, PLA_EXTERNAL_PROVIDERS empty. These are subprocess-only test settings, never edits to the installed runtime or user Root permissions.

## Remaining
- Installed PLA Desktop still uses the previously installed runtime; rebuild/install and refresh MCP session before testing new schema/real ChatGPT calls. Compare pre/post invocation success on comparable tasks, not just unit-test pass counts.
- P1: analyze search_text timeouts (fallback/exclusions/bounds), run_process and run_powershell nonzero exit vs policy/validation vs execution fault; improve structured diagnostics and recovery. Re-audit every active capability, separate expected protective rejections from defects, and add controlled fixtures for common failure modes.
