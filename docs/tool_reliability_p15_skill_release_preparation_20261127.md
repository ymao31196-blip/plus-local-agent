# P15 — Skill Library v0.5.1 release candidate and paired PLA dependency pin

Date: 2026-11-27. Local release preparation; no remote push, tag, public release,
actual PLA rebuild/installation/restart, production Skill source mutation,
permission changes or main-repository commit.

## Exact reviewed inputs

- Independent repository: workspace/skill-library (main).
- Previous v0.5.0 anchor: 13cc22435152d475e72e4cfe1aa0dc4e0657d16f.
- Local v0.5.1 commit: 3075cbd05e855e43321dc9e63330cd352adfd48a.
- Exact 19-file staged set and guarded commit verified via expected HEAD/SHA;
  clean working tree confirmed; no user Skill contents changed or included.
- Wheel: desktop/packaging/reviewed/chatgpt_skill_library-0.5.1-py3-none-any.whl.
- SHA-256: cbaaaeb1cf5146198a386990b7ec895e36abbd92b61a18f2dc0b5649d84333d1.
- Wheel length 46,220 bytes; pure Python; 17 service modules, 23 members.
- Build generator setuptools 79.0.1, fixed SOURCE_DATE_EPOCH 1795737600.
  Explicit LF attributes for service package inputs to stabilize Windows checkout.
  Candidate build copies only service modules, pyproject and LICENSE; final
  builder uses the exact clean committed tracked snapshot.
- Two independent local candidate builds identical. Compared committed Git
  blobs with all candidate inputs; exact source builder reproduced same wheel.
  Prebuilt path reproduced same bytes. Checked ZIP members, metadata,
  license, RECORD hashes and lengths; no skills/ content.
- v0.5.0 wheel retained as historical rollback asset, not selected in new CI or
  build/install defaults. No change to unrelated winapp CLI v0.5.0 references.

## Paired downstream changes

17 current version-bearing PLA text files (builder, CI, Desktop installer/UI,
provider/runtime descriptions, public setup, verification scripts, README,
manual and regression fixtures) aligned to v0.5.1 and the exact commit/hash.
New test_skill_library_release_pin.py includes 5 tests (pinned artifact
agreement, old/tampered inputs fail closed, dirty/wrong revision fails closed,
wrong generator fails early, CI and E2E bundle filename match).
Version mismatch and hash gates retained. Reviewed prebuilt path avoids
requiring a specific setuptools version on the developer machine; source
build fails closed if generator differs. Manual local packages remain
explicitly user-selected and reviewed under existing permission boundaries.

## Validation (isolated)

- Wheel installed using pip --target, --no-index and --no-deps in isolated
  scratch. Verified actual module from target, distribution v0.5.1 and all 21
  standalone MCP tools through FastMCP in-process Client. PLA 18 public Skill
  capabilities, no new IDs.
- Installed-wheel full suite 111 passed, 2 skipped (Windows symlink privilege).
  One harmless pytest import-rewrite warning (anyio already imported for MCP
  smoke). No production provider environment installation.
- PLA downstream 147 passed, 0 failed including five P15 pin tests, source
  layout, API/public install, Skill discovery, installation and rollback,
  release metadata and UI contracts. Total 258 passed, 2 skipped.
- Actual prepare_skill_library.py --source and --wheel to separate isolated
  resources verified exact same SHA. Tampered wheel rejected with no output.
- PowerShell setup_skill_library.ps1 -ValidateOnly passed for both exact source
  and wheel. No actual provider dependency setup. Python AST parsed all
  touched Python files. Original P0-P14 source changes preserved.

## Release boundary and P16

Local dependency freeze is complete. Independent v0.5.1 tag and push are not
performed; remote CI and release not claimed. Obtain explicit approval for
tag/push separately before publishing the main repository/release. Local PLA
build can use the reviewed bundled Wheel now without the remote tag or network
access to the independent repository. Do not bypass hash/commit checks. Existing
main worktree (including P0-P14) remains uncommitted. Build default reviewed
runtime with acceptance; prefer -SkillLibraryWheel pointing at the new reviewed
artifact. Do not request SkipRuntime or SkipAcceptance to hide failures.

After build/install, repair or upgrade Skill Library from reviewed bundled
wheel and Office from the full approved patch stack; verify actual v0.5.1
provider, 18 managed tools, schema catalogue/routing, synthetic action and
readback, no real business documents. Existing installed package is unchanged
by this stage. User-owned configuration and caches must remain.
