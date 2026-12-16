# P22 — Worker-owned installation exclusion and receipt transaction (2026-11-27)

## Scope

Source-only continuation of P21. No Desktop installer was rebuilt or installed;
the running PLA Desktop, Runtime, Runner and Browser Companion were not stopped,
reconfigured or modified. Fault injection used isolated pytest directories and
local Git fixtures, not installed provider environments. No commit, push or
release tag was created.

## Changes

- `src/desktop_runtime/component_lock.py`: two OS locks (controller and worker).
  A managed controller acquires both, checks lifecycle, publishes a single-use
  handoff ticket, and releases only the worker lock. The installer child acquires
  the worker lock before any private project mutation and consumes the ticket.
  A competing lifecycle or direct CLI operation acquires both locks and
  invalidates stale tickets only after both are acquired. If the controller
  terminates while its child still runs, the worker lock remains effective.
- `src/desktop_runtime/manager.py` and `src/desktop_runtime/broker_component.py`:
  propagate handoff tickets into managed installer commands, and independently
  reap controller ownership upon process exit. Identity checks prevent a stale
  watcher from releasing a newer job; status polling remains a fallback.
- `src/desktop_runtime/installer.py` and `src/desktop_runtime/repository_jobs.py`:
  hold worker ownership around the actual component/bundle or repository CLI
  operations. CLI invocation without a ticket takes both locks.
- `src/provider/source_provider_setup.py`: add backwards-compatible v2
  promotion journal containing pre/post receipt SHA-256. For Desktop source
  installs the receipt bytes are calculated from the built source-integrity
  result before directory promotion and atomically published only after entrypoint
  validation. Keep the backup until the receipt commit is verified. Recovery
  uses directory and receipt evidence, not exception timing: old receipt restores
  old checkout, newly published distinct receipt preserves new checkout, and
  third-party/unexpected receipt content fails closed. Identical receipts cannot
  prove publication; conservatively restore the previous checkout after an
  interrupted swap. Preserve recovery artifacts if rollback cannot complete.
- Non-Desktop source setup still supports v1 journals and source-only commit.
  Python/npm in-place environment changes and the parent Office transaction are
  not part of the v2 checkout/receipt transaction.

## Verification

- New `tests/test_component_install_transactions.py` (13 collected cases):
  real orphan worker after launcher hard exit; real GUI and broker child exit
  without status polling; delayed invalidated ticket; single-use handoff/direct
  exclusion; six hard exits around first-install and upgrade receipt commit;
  unpredictable and identical receipt evidence.
- Two additional local Git integration cases in
  `tests/test_source_provider_staged_updates.py`: deliberately fail the atomic
  receipt writer before/after publication and verify the matching old/new
  checkout and receipt. Updated the managed npm fixture to exercise the receipt
  writer contract.
- Initial seven-module regression: 64 passed in 24.21 s.
- Expanded 27-module regression: **223 passed, 1 deselected in 29.37 s**.
  Native exit code 0; task ID 820a763c51b34f1693f4bf2accc21cce.
  The same real MCP plugin import/reload test was not run because of live
  ownership conflicts with installed Desktop. It is not counted as a pass.
- AST parse: all six changed production modules and three test modules passed.
  Git tracked diff whitespace check passed (`core.whitespace=cr-at-eol`).

## Remaining limitations and P23

1. Whole Office (Python environment, WPS checkout, enhancement environment,
   children and parent receipts) is still a sequence of transactions. A child
   can commit before the next child fails. Design a bounded group-level rollback
   and failure-injection strategy; generic Python/npm environments are still
   modified in place, and safe restoration must account for absolute venv paths.
2. Worker ownership protects the running installer process after its controller
   dies; a separately surviving grandchild dependency builder after the worker
   itself is killed is not guaranteed to hold the lock. Investigate owned process
   tree cancellation/OS job semantics and avoid claiming power-loss atomicity.
3. Direct CLI invocation participates in both locks but does not query an already
   enabled provider's live state; managed launcher checks remain required for
   production updates. Direct Python library calls are not CLI lock entry points.
4. If an exception occurs after publication, the worker can report failure even
   though the newly published checkout/receipt pair is consistent. Read
   installation evidence separately from native process exit status.
5. Abrupt termination before promotion can leave an unjournaled staging tree.
   Existing recovery requires the next installation attempt; automated startup
   recovery and safe orphan cleanup are separate design choices.
6. The source changes have not yet been packaged or deployed. Full installed
   runtime acceptance is still pending the user's next build/install cycle.
