# P23 — Office group installation and private environment rollback (2026-11-28)

## Scope and outcome

Source-only continuation of P22 on `D:\AI_Tools\plus-local-agent`.
No production Desktop process, installed provider environment, Browser Companion,
user document, Git commit, push or release tag was changed. The tests use
tmp_path, local Git origins, and simulated uv/npm builds. There was no full build.

## Changes

- New `src/desktop_runtime/installation_transaction.py`: group transaction
  journal with preparing, installing, rolling_back, and committed phases.
  The journal is atomically published before moving any artifact. Old paths
  are moved within the private component volume, without running relocated
  Windows virtual environments. Fresh environments are installed at the final
  absolute paths. The prior environment/source/receipt paths remain recoverable
  until the full reviewed group is committed. Rollback uses same-volume moves,
  has restartable intermediate states, and deletes only transaction-owned
  disposable directories after journal removal.
- Validate journal owner, transaction ID, phase, artifact inventory, path scope,
  actual path type, duplicate entries, backup presence and prior state.
  Refuse ambiguous or missing-backup recovery. No externally supplied file
  path in the journal is used as a move target.
- `src/desktop_runtime/installer.py`: Office is a group covering
  Office and Office Enhancement Python environments, WPS source checkout, and
  all three receipts. Child installations run inside the group rather than
  committing independent top-level transactions. The P22 nested WPS source
  receipt transaction remains intact; on outer failure its committed result
  is discarded and the older group restored. Validate reviewed plans and
  receipts before final group commit.
- Standard Python/npm components also use the group engine with one provider.
  Existing environments are replaced from the reviewed specification, not
  mutated in place. Source-only WPS retains P22; Skill Library retains its
  specialized staged-wheel installer; Browser remains bundled read-only.
- `src/provider/external_provider_runtime.py`: pending group recovery blocks
  enable/reload/autostart/rescan for the relevant provider or whole Office
  family. Catalog receipt evidence reports `environment_recovery_pending`.
  A subsequent reviewed installation recovers the pending group first;
  overlapping pending group journals fail closed.

## Verification

- New `tests/test_component_group_transaction.py`: 9 collected cases,
  including six real subprocess hard exits across preparation, first/reinstall
  partial installation, nested source receipt publication, rollback, and
  committed-before-cleanup; invalid journal path; missing prior backup;
  all Office-family activation blocked during pending recovery.
- Added 5 cases to `tests/test_source_provider_staged_updates.py`: local Git
  WPS update with simulated uv install; failure of Office's final Python
  installation; failed first-install WPS build; parent receipt publication
  error after atomic write; ordinary Python and npm environment failure/retry.
  The six old Office artifacts were compared byte-for-byte.
- Initial six-module regression: **62 passed in 32.20 s**.
- Expanded 28-module regression: **237 passed, 1 deselected in 40.55 s**.
  Exit code 0, task ID e04da6b31db54d51a61a45b31aa2c035.
  Same real MCP plugin import/reload test excluded to avoid conflict with
  the live installed Desktop ownership; it is not a passing test.
- AST parse: three production modules and two test modules passed.
  Tracked Git whitespace diff check passed. New files parsed and executed.

## Residual risks and P24 candidates

1. The Office group covers the six reviewed install artifacts, not global
   resources, manifest/spec staging, user preferences, shared uv/Node/Git
   caches, OS-installed Office/WPS programs, or external modifications. A
   failed operation may leave newly staged reviewed assets; receipt/version
   checks indicate the old environment is not necessarily current.
2. Installer worker ownership from P22 still cannot guarantee containment of
   surviving grandchildren if the worker itself is forcibly killed. Investigate
   Windows job/process-tree ownership, assignment failure conditions, and
   bounded cancellation under local fixture processes before changing production.
3. Specialized Skill Library stages its own venv; its full env+receipt crash
   boundary is not yet covered by the new group transaction.
4. An abrupt exit before journal creation, or failed post-commit backup cleanup,
   may leave owned temporary directories. Need a conservative age/ownership
   driven cleanup policy that never removes active or ambiguous artifacts.
5. Actual package-manager/network installs and installed Desktop acceptance
   remain pending. A successful source-only test does not certify a new
   packaged executable. Power-loss/filesystem failures and external manual
   modification are not fully atomic; ambiguous evidence requires repair.
