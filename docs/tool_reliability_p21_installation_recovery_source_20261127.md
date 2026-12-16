# P21 — Component installation interruption recovery and lifecycle interlock (2026-11-27)

## Scope and non-goals

Source-only follow-up to P20. The currently installed PLA Desktop and its running
Runtime/Runner were not stopped, restarted, rebuilt, replaced or reconfigured.
All fault injection uses pytest temporary directories and local Git fixtures.
No Browser Companion files, user documents, Git push or release tag were changed.

## Changes

- `src/provider/source_provider_setup.py`: publish a versioned, fsynced
  promotion journal before the first directory rename. On the next source setup,
  recover an unfinished swap before inspecting/building the checkout. Validate
  journal names as direct private siblings, reject symlinks/unsafe paths and
  ambiguous/missing previous state. Remove the journal before disposing of the
  old backup only after the new entrypoint is validated. Recovery is idempotent.
- `src/desktop_runtime/installer.py`: detect pending recovery before accepting
  receipt evidence. Report `source_recovery_pending` as update-required for the
  affected provider and the Office/WPS/enhancement family, even without a receipt.
- `src/desktop_runtime/component_lock.py`: add exception-safe context ownership.
- `src/desktop_runtime/broker_component.py`: acquire the shared OS lock before
  taking the live enabled-provider snapshot and before any logging/spawn work;
  release on all pre-spawn failures. Expose a lifecycle gate that reaps a finished
  local installer's lock when appropriate.
- `src/provider/external_provider_runtime.py`: serialize managed enable, reload,
  and rescan with installation ownership; preserve source-mode behavior. Block
  enable/reload of a pending-source provider, and skip such providers at startup
  or rescan. Disable remains possible. Pass a fresh enabled-state callback to
  installation rather than a pre-lock snapshot.
- `src/desktop_runtime/manager.py`: check live provider state again under the
  shared install gate for local/bundle/repository operations, including Office
  siblings. Move repository receipt deletion inside the gate. Refuse runtime
  startup or supervised restart while installation holds ownership; reap
  finished local installer locks on subsequent guarded operations.

## Verification

- New `tests/test_component_install_recovery.py` (14 collected cases): real
  subprocess hard exits at four journal/swap states; dangerous journal paths;
  missing previous checkout; enable, reload and rescan exclusion; pending Office
  family evidence; broker and GUI post-lock enabled checks; cross-process lock
  exclusion and OS release after abrupt exit; GUI startup exclusion.
- Added one local-Git integration case to
  `tests/test_source_provider_staged_updates.py`: simulate interrupted WPS swap,
  verify pending status, fail the next build after recovery, confirm the previous
  entrypoint and receipt survive, then retry successfully.
- Initial seven-module regression: **60 passed in 15.06 s**.
- Expanded 24-module regression: **185 passed, 1 deselected in 23.79 s**,
  native exit code 0. Task ID d834f7e3945c4eacb25cba28a719fbdf.
  Deselected `test_real_mcp_plugin_import_enable_reload_disable_without_runtime_restart`
  because its real runner/HTTP ownership conflicts with the live installed
  Desktop; it is not a passing test.
- AST parse: six changed production modules plus two test modules OK.
  `git -c core.whitespace=cr-at-eol diff --check` passed for changed tracked
  files. New/upcoming test files were also parsed and executed.

## Residual risks and P22 candidates

1. The journal covers the per-provider source directory swap, not one atomic
   transaction across source checkout and receipt. A crash after the journal
   commit point but before receipt publication can leave mismatched evidence;
   P20 receipt/source-integrity checks can flag detectable differences. Extend
   the journal with receipt commit evidence and fault-injection at receipt
   publication.
2. The shared lock is still held by a launcher/controller for worker lifetime.
   If the controller dies while a child installer survives, the controller's
   lock releases. Add worker-owned exclusion/handshake and test orphan workers;
   direct/manual CLI invocation is not covered by managed launcher checks.
3. Whole Office Python + child source + child package + parent receipt remains
   multi-stage, not a single rollback transaction. Generic in-place environment
   installs and unjournaled staging-directory remnants need further hardening.
4. GUI-held locks from a finished child are reaped on GUI polling or its next
   guarded operation. MCP cannot reap GUI-owned lock directly; event-driven
   cross-process completion is a candidate improvement.
5. This is source validation, not installation-package acceptance; these fixes
   have not been deployed into the user's running installed build.
