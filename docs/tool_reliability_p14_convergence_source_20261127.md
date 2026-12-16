# P14 - cross-stage reliability convergence (source only)
Date: 2026-11-27. Main repository D:/AI_Tools/plus-local-agent and independent
Skill Library checkout workspace/skill-library. No Desktop build/install,
production restart, provider reload, actual user/business document, production
GC, permissions changes, actual repository commit/push or wheel publication.

## Consolidated capability evidence

tool_reliability_p14_consolidated_inventory_20261127.csv joins P4's 476-row
registry (revision 16), P4/P6 WPS action mapping (238 unique IDs), P9 other
bindings (238 disjoint IDs, revision 18), and P10 follow-up 28 rows. All sets
align; no unmapped catalog ID. Review strength differs: 237 WPS action mapping,
one local TS handler; other 238 = 112 native binding families, 83 entrypoint
mappings, 14 pinned dependency bindings, 1 first-party extension, 13 installed
JavaScript handlers, 12 source contract reviews, one directly reviewed first-
party source and two binary-only aliases. The last two have no source proof.

Historical records: 141 capabilities recorded success, 5 failure/denial only,
330 no visible history. P4 installed evidence: 8 fixture/repaired-install
passes, 12 defects reproduced before writeback fix, 14 not retested, 3 source
regression only, 439 not individually exercised in P4. These are prior
observations, not P14 installed outcomes. The CSV preserves each earlier
classification, exact source locator, risk and confirmation/transaction
requirements, and next acceptance gate. 14 rows are prioritized release
gates (12 earlier reproduced defects, two binary alias only), 365 controlled
fixture/mock and 97 readonly smoke. Prior schemas were 952/952 valid; no
assertion that all 476 tools have been individually exercised or fixed.
No installed runtime switching during this phase; revision 18 was observed in
read-only component discovery, not a new complete live schema audit.

## P14 implemented

Skill Library:
- mutation_lock.py uses a stable OS byte lock and same-thread nested lease
  keyed by resolved data directory. All current managed server mutation
  entrypoints (source_manage/source_sync/skill_toggle, author.apply,
  lifecycle.apply/restore, publication.apply) exclude overlapping cooperating
  processes/threads. Busy returns before entering that operation; no blind
  auto-retry. Locks release after process exit. Registry/cache/state mutations
  through a shared configured data directory are serialized.
- Before lifecycle state masking or publication rename, persist operation
  intent (source identity, plan ID, action, affected names, prior masks,
  expected local result and intended flags). Failure to write intent prevents
  modification. A definitely clean rollback discards intent. After verified
  local tree readback, atomically promote the same receipt to verified and
  execute P13 sync/reconcile. An unverified intent is never automatically
  applied or unmasked; even failed or disabled source sync reports pending
  evidence. Overlapping new writes, manual skill toggles and source removal
  are blocked until resolution. Authoring is serialized; its existing single
  file optimistic hash and readback contract remains unchanged (no intent).
- Actual synthetic child exits after mask and after rename test persistence
  and lock release. Concurrent manager and cross-process contention test
  no write before lease. Receipt-write failure and clean rollback tests.

Artifact:
- Stable cross-process store lease serializes all cooperating exports,
  imports (including parent verification before new metadata), expiry and
  interruption GC, and revocation. GC uses the invocation-specific nonblocking
  lease while holding the store lock; no lock-order wait cycle. Store root
  reparse/symlink rejected. Active invocation recovery still excludes active
  journal. Child and thread tests prove blocked GC/import/revoke, dependency
  protection and lock release on process exit.
- Existing direct revocation/TTL semantics unchanged. Reads are not globally
  leased and a long-running staged input may still expire; no claim of global
  transaction semantics for all local filesystem actors.

Release contract:
- Source layout exact module whitelist now contains office_transfer_cache.py
  and recovery_journal.py. Verified packaging dynamic submodule collection and
  provider asset staging patterns, not a packaged executable build. Independent
  Skill release pin/wheel remain unchanged.

## Failure-mode convergence

Pre-execution validation/policy/hash or lease conflict: no write-start guarantee
only when emitted by that explicit preflight, not a general transport error.
Nonzero process exits retain exit diagnostics rather than business-success.
Timeout, disconnect, cancellation and unknown external response do not prove
zero side effects. Query known task IDs and exact external state instead of
replaying. Partial local results use readback and recovery evidence.
P13/P14 recovery differentiates verified and uncertain outcomes; Office
interrupted final output inspection is read-only. Provider transport/queue
failures and actual dependency/application errors remain distinct. Real WPS
COM, browser state, third-party response and program permissions require
installed acceptance. Common broker/registry, runtime, task recovery, safety
and catalog tests are evidence of shared paths, not one test per capability.

## Remaining risks and release gates

1. Independently review and release Skill Library; exact reviewed commit,
   expected wheel file/version and SHA-256 in prepare_skill_library.py must be
   updated together. Current dirty checkout deliberately fails integrity check.
   No bypass or release without separate user authorization.
2. Combined build once after the separate pin is ready. Refresh Office's
   pinned upstream provider with full approved patch stack, validate packaged
   modules and expected catalog/schema revision, and refresh ChatGPT MCP.
3. Safe real application fixture acceptance: WPS selected exact-target
   multi-doc/sheet, preserving zero/false/formulas and chart/image/pivot write
   readback; Office new-output batches/inspection; artifacts with real broker;
   Skill independent package discovery and mutation; runtime async task
   receipt and cancellation. Do not use real business files or blind software
   install/uninstall. Binary-only Winget aliases tested by readonly health
   and authorized harmless fixtures only.
4. Manual uncertain intent review is still required: inspect existing plan,
   affected local paths and original/prior flags, compare full tree hashes.
   Do not delete the receipt merely to unblock tool use. No user-facing
   confirm/resolve API yet; explicit reviewed remediation is a later decision.
   Same-state-dir leases cannot coordinate old-version processes or external
   editors/clients using another data dir. They do not make Office COM or
   external provider actions globally atomic. Authoring no pre-mutation
   intent; abrupt power loss may still leave incomplete filesystem metadata.
5. Full WPS all-in-one synchronous rerun exceeded installed MCP duration;
   distinct targeted reports are used, earlier full P8 results stay historical.
   Measure real comparable failure rates only after deployed acceptance.

## Final isolated regression results

JUnit XML in .test-venv/_p14_convergence_20261127:

| Group | Passed | Skipped | Failed |
|---|---:|---:|---:|
| reliability-final | 265 | 0 | 0 |
| runtime | 403 | 0 | 0 |
| broker | 281 | 1 | 0 |
| skill-final | 111 | 2 | 0 |
| release-final | 96 | 0 | 0 |
| office-targeted | 58 | 0 | 0 |
| office-writeback | 63 | 0 | 0 |
| Unique total | 1277 | 3 | 0 |

9 new P14 cases passed. All final report case keys are distinct. Earlier failing verification runs (Skill sync failure evidence, source-layout stale whitelist) and the timed-out Office all-in-one run are excluded, not counted as passed. Python AST for 12 affected modules/tests and targeted diff whitespace check passed. Skip reasons are recorded in XML. Full repository suite and actual installed applications are not claimed.
