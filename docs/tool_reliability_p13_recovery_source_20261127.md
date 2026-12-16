# P13 - durable interrupted-operation recovery (source validation, 2026-11-27)

## Scope and safety

Follow-up to P12. Source changes and isolated tests only; no desktop build,
installation, production restart, provider reload, access to real business
documents, production GC/recovery, real repository commit/push, or newly
packaged wheel. Two child-process interruptions are synthetic temporary
fixtures, not termination of production services. Main and separately checked
out Skill Library working trees remain dirty.

## Main repository

- New artifacts/recovery_journal.py records a randomly identified invocation,
  process-held byte-range lease, reserved artifact IDs and matching ownership
  marker in each private store directory. JSON replacement and file fsync precede
  publication steps. Committed/aborted records are preserved if cleanup failed.
- Artifact runtime passes the receipt to import; broker commits only after result
  processing. Rollback failures retain records. GC adds bounded
  interrupted_recovery inspection; default dry-run, and existing explicit
  destructive confirmation still applies. recover_interrupted=true with
  dry_run=false is required for interrupted private artifact removal. Lease
  failure, invalid receipt/marker, reparse point, and live descendants are
  conservative exclusions. Original expiry GC is separate and unchanged.
  Interrupted invocation staging is reported, not automatically removed.
- Office batch staging adds per-output-parent lease and batch.json, a shared
  batch ID, expected output basenames and digests. Prepared receipt is saved
  before linking the first output; committed receipt follows successful
  publication. Incomplete in-process rollback retains evidence. The existing
  office_enhancement_status accepts optional recovery_directory and approved
  root and returns read-only inspection (owned_matching, absent,
  changed_or_foreign, invalid). The manifest documents this optional parameter.
  No automatic interrupted final-output deletion or overwrite. Scan and hash
  budgets bound inspection.

## Independent Skill Library source checkout

- New mutation_recovery.py persists recovery receipts under data_dir after
  verified local mutations, before source_sync. Lifecycle delete/rename/restore
  and publication record expected present/absent names, source identity,
  entry/cache SHA-256, masked flags, and intended final flags. Authoring and
  overlapping mutations refuse pending names.
- source_sync reconciles a receipt only after successful cache refresh and
  verification of current approved local source identity, entry/cache digest
  or absence, and compatible masked/final state. It does not replay filesystem
  operations. State conflicts, changed files, invalid records, or persistence
  failures leave receipts pending and surface partial status.
- Restarted manager tests confirm rename (initially enabled and disabled),
  publication and restore recover without replay; drift, reappearance of an
  old name, flag conflicts, invalid receipt and write failure fail closed.

## Verification

Isolated .test-venv/_p13_recovery_20261127 (separate runtime env directories):
- main.xml: 135 passed, including 9 P13 interruption/ownership and Office tests.
- surface.xml: 133 passed (tool schema, public component surface, native
  capabilities, skill provider/discovery and selected P9 regression).
- skill-final.xml: 105 passed, 2 skipped, including 9 new P13 recovery tests.
- Total: 373 passed, 2 skipped, 18 new passed, zero failing in final runs.
- Python AST for all touched Python modules/tests and Office manifest JSON
  parsed successfully. Targeted changed-file git diff --check and nested
  git diff --check clean. Full main git diff --check still reports pre-existing
  whitespace in CHAGENT.md, desktop UI, docs and previous-stage tests; not
  normalized in P13.

## Residual risks and release gate

- This is process-interruption recovery, not a full power-loss transactional
  guarantee. No directory-fsync guarantee on Windows. Staging/lease creation
  before a complete receipt may leave unknown residue; conservatively retain.
- Artifact ownership is local advisory metadata, not a security boundary
  against a hostile same-user writer. Existing normal TTL GC remains separate;
  concurrent creation of descendants after the GC snapshot is not globally
  serialized. A successful commit before the caller receives the response is
  preserved (delivery ambiguity must not cause deletion).
- Office cross-directory publication is not one atomic filesystem transaction;
  receipts can represent different phases and must be compared by batch ID.
  Inspecting is point-in-time; bounded hashing can report invalid/unknown.
  Committed files and externally modified files are preserved. No blindly
  retried Office side-effecting operation.
- Skill receipts begin after verified local mutation. A crash between state
  masking and verified readback/receipt creation may still require manual
  inspection. Receipts identify SKILL.md hashes and cache state, not a full
  cryptographic proof of every ancillary asset; external mutation races and
  separate concurrent manager processes are not globally serialized.
- Existing independent Skill Library packaging checks require clean pinned
  checkout and matching wheel hash; P12/P13 modified this checkout without
  publishing a version. Do not bypass the integrity check. Review and release
  the independent project, update the main package pin and hash only with
  authorization, then build/installed acceptance when requested.
- P14 suggestion: aggregate cross-stage source validation and failure-mode
  inventory; address outstanding pre-receipt interruption and cross-process
  concurrency risks before packaging. No claim of testing every existing
  capability against real external applications.
