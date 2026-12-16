# P4 Office repaired-component E2E — 2026-11-27

The user completed the normal Office component repair flow after Desktop rebuild. P4 installed acceptance is now complete for the targeted fixes.

Fixture PLA_P4R_two_sheet_20261127.xlsx, isolated under .test-venv/_p4_acceptance_20261127. Active workbook identity verified (event 500434). First sheet active; distinct values/formulas: FIRST A2=11, B2 =A2*2; SECOND A2=42, B2 =A2*3. The fixture SHA-256 f74f1a157b0cefbd00dc4b325e07a31f546dd448a92848433ee23d0a2cb5bea6 is unchanged before/after; no saves or edits, no business workbook access.

- Event 500442: sheet list correct 1. FIRST [active], 2. SECOND.
- Event 500446: selection FIRST, $A$1, row count 1, column count 1; no undefined.
- Event 500450: deliberately missing worksheet returns status=failed, is_error=true, bad index diagnostic; audit capability.failed/provider_error. Prior false-success defect eliminated.
- Event 500454: immediately following valid non-active SECOND read returns value 42.
- Event 500458: explicit SECOND formula =A2*3.
- Event 500462: explicit SECOND A2 information value 42, correct formula representation and format.
- Event 500466: explicit SECOND range A1:B2 returns headers value/computed and 42/126.
- All positive probes logged capability.succeeded. Office and all 13 external Providers remain ready with 0 consecutive failures and no provider error type.
- Earlier P4 runtime repair verified event 500118 succeeded, observed_status=not_ready for elevation broker status. Source regression 240 passed. Other three new observation IDs have source regression evidence only; no actual privileged install/uninstall job was initiated.
- Updated P4 476-row inventory with separate installed-verification and event evidence columns (7 targeted installed passes). Source/historical statuses retained. 452 capabilities not individually executed in P4 (some have P2/P3/historical evidence).

P4 first-round verdict: targeted source and installed acceptance passed; no further rebuild required. Continue risk-ranked remaining tool smoke cases with isolated fixtures and explicit authorization where needed; do not report all 476 executable tests passed. Fixture may remain open and can be closed without saving.
