# P24 — Installer process containment and Skill Library transaction integration

Date: 2026-11-28
Scope: source-only validation on Windows. No packaged build, redeployment, service restart, browser companion restart, Git push or tag.

## Changes
- Added `installer_process_guard.py`: a dedicated installer CLI worker attaches itself to a named, non-inheritable Windows Job Object before starting child commands. KILL_ON_JOB_CLOSE contains ordinary descendants; creation or assignment failures fail closed.
- Component lock acquisition checks the previous named job after both locks are held, preventing a new installation while an earlier job is still present.
- Installation command timeout with an armed job terminates the job rather than waiting indefinitely on inherited pipes; subprocess output and normal success/failure behavior are preserved.
- Installer and repository-job CLI lifetimes use the guard; provider source setup and lifecycle execution integrate the containment/quiescence boundary. The worker aborts when child processes remain active or quiescence cannot be verified, leaving the transaction journal for recovery.
- Skill Library installs directly into its final environment path using the P23 group environment/receipt transaction. The executable, pinned wheel, and actual import smoke are validated before publishing the receipt. Failures before or after receipt publication restore the previous environment and receipt. User skill sources, permissions and registry are unchanged.
- Transaction completion publishes an external cleanup marker before unlinking the journal. Later cleanup is restricted to matching canonical transaction workspaces with valid ownership/completion markers, age >= 24 hours, and no pending journal. Unmarked, malformed, active, or junction workspaces are retained.

## Verification
- AST parsing: all 9 changed Python files (7 production, 2 test) passed.
- Tracked Git diff whitespace check: passed.
- Windows source probe: dedicated worker self-assignment, normal exit code 0 and named job disappearance.
- First targeted regression: 7 modules; 69 passed in 41.29s.
- Broader regression: 29 modules; 248 passed, 1 deselected in 50.67s; exit code 0.
- New cases: 11, covering real worker/child/grandchild termination, residual-job lock fence, inherited-pipe timeout, orphan after success, normal command result, job assignment refusal, actual source CLI normal success, completion-marker cleanup, protection of pending/unmarked/invalid workspaces, and Skill Library receipt rollback before/after publication.
- Deselected: test_real_mcp_plugin_import_enable_reload_disable_without_runtime_restart, to avoid conflicting with the active installed runtime.

## Residual limits
- Windows same-session ordinary process tree containment is verified; external services or separately launched processes are outside that guarantee. Dependencies requiring job breakaway or an incompatible parent job may fail closed. Non-Windows source-mode uses existing locking/process semantics.
- The transaction covers environment and receipt, not unrelated external caches or global assets. Legacy unmarked residue is deliberately not removed.
- The installed package was not rebuilt or changed and packaged runtime acceptance remains outstanding; source passes do not constitute an all-tools live success-rate measurement.

## Recommended next stage
Return to tool-call reliability as the main objective: inspect actual failure logs and the global dispatch/catalog/error contract, classify recoverable vs nonrecoverable failures, and close source-level acceptance gaps before requesting a new packaged build. Reserve installed-version end-to-end checks for a separately authorized deployment/verification stage.
