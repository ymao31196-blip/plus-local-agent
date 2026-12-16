# P4 installed acceptance — 2026-11-27

- New installed Runner PID 8552, instance 5ab16e6a8caa41d89971416afef47933, executable D:\PLA Desktop\resources\runtime\pla-runtime.exe. HTTP PID 8904 / 18766; Tunnel 18082 listening; lifecycle broker 19092 ready.
- Registry 476/476 available; 13/13 external Providers ready, zero consecutive failures after tests.
- P4 state observation fix verified: software-migration.elevation_broker_status read not_ready/missing. Event 500118 capability.succeeded, semantic_status=completed, observed_status=not_ready. No dependency failure.
- Packaged provider-assets/provider_specs/wps-office.source.json contains the third reviewed windows-excel-readback.patch; packaged patch SHA-256 54e4317ae168fd496cfd4ce7e5742788c0341ff488100db39526d4ee40e68800, matches P4 source.
- **Office dependency refresh required**: running Office backend still reproduces old bugs in the synthetic two-sheet fixture:
  - sheet list shows 2,3 rather than 1,2 and no active flag (event 500244 succeeded).
  - selection sheet,row,column undefined (event 500252 succeeded).
  - nonexistent sheet returns null success (event 500260 succeeded).
  - Cross-sheet further checks deferred because old behavior confirmed. The valid package is not proof that existing WPS source checkout was rebuilt.
- User can use Desktop component card Office -> advanced operations -> 检查 / 修复依赖 -> 安装 / 修复 (review and confirm plan). The normal ComponentInstaller.install('office') path stages bundled assets and invokes pinned WPS git/npm setup with the new patch list. No Desktop rebuild needed; confirm Office enabled/connected and retest.
- Test workbook D:\AI_Tools\plus-local-agent\.test-venv\_p4_acceptance_20261127\PLA_P4R_two_sheet_20261127.xlsx, distinct sheets PLA_P4R_FIRST/SECOND with A2 values 11/42 and B2 formulas =A2*2 / =A2*3. SHA-256 f74f1a157b0cefbd00dc4b325e07a31f546dd448a92848433ee23d0a2cb5bea6 unchanged after read-only probes. A preexisting workbook was not read or modified; opened only explicit test fixture and verified active identity. Fixture may remain open; can close it without editing. No Git write, permission changes, component reinstall or service restart performed by agent.
- Remaining gate: actual WPS repaired-component E2E. P4 core accepted; Office pending.
