# P4 round 2 — Excel writeback reliability, source handoff
Date: 2026-11-27
Scope: P4 risk-ranked fixture validation, not an assertion that all 476 capabilities work.

## Installed baseline / fixture isolation
P4 round 1 was already repaired and installed. Opened a dedicated synthetic workbook
`.test-venv/_p4_acceptance_20261127/PLA_P4W_write_fixture_20261127.xlsx` with two worksheets
PLA_P4W_FIRST and PLA_P4W_SECOND. First active, A2=11 and second A2=42.
Verified active workbook before mutation batches. No business document or installed provider source modified.
Original fixture SHA-256 remained
`6b367051857ad67d6ce6a2cf0743633c1c9acd7d891a6a688f8eaa80779b6a49`.
Two separately named SaveAs outputs in the same fixture directory:
`PLA_P4W_observed_before_fix_20261127.xlsx` and `PLA_P4W_navigation_before_fix_20261127.xlsx`.
Parsed the saved workbook independently via openpyxl. The synthetic navigation copy was last verified active; no close/save of any other workbook.

## Real installed evidence (old write bridge)
| Capability | Event sequence | Observed behavior |
|---|---|---|
| wps_excel_set_cell_value | 500642, 500682 | second B2 marker written; missing worksheet returned completed/is_error=false without action |
| wps_excel_write_range | 500650, 500686 | second B3:C4 correct 2x2 matrix; missing worksheet falsely completed |
| wps_excel_set_formula | 500654, 500690 | second C2 =A2*3; independent cached value 126; result text undefined; missing sheet falsely completed |
| wps_excel_set_cell_format | 500658, 500694 | second A2 bold/size16/background set; missing sheet falsely completed |
| wps_excel_set_number_format | 500662 | requested second, persisted FIRST A2 0.000; second General |
| wps_excel_set_column_width | 500698 | requested second B:C width19, FIRST columns width19.625 persisted; second unchanged |
| wps_excel_set_row_height | 500702 | requested second row5 height30, FIRST changed |
| wps_excel_merge_cells | 500706 | requested second F2:G2, FIRST merged |
| wps_excel_unmerge_cells | 500730 | requested second, FIRST merge removed |
| wps_excel_switch_sheet | 500734, 500738 | success but active sheet still FIRST |
| wps_excel_freeze_panes | 500742, 500746 | freeze true failed with extra True before JSON; freeze false falsely completed, old bridge always assigned true |
| wps_excel_create_sheet | 500750, 500754 | name undefined/position NaN; THIRD inserted first not requested last |
| wps_common_save_as | 500714, 500762 | both explicit synthetic copies saved/independently parsed; original unchanged |

All 12 write/control tools had at least one observed defect; SaveAs passed this fixture.
32 Office succeeded/failed events in 500630–500762 inclusive, 31 succeeded and 1 failed.
These broker event counts are **not** a correctness rate: false successes were independently identified.
After the tests: all 13 external providers ready, no consecutive failures; Office 260 tools ready.

## Reviewed source changes
- `provider_patches/wps-office/windows-excel-writeback.patch` is the fourth pinned source patch, after the reviewed COM, PPT, Excel readback patches. Upstream revision unchanged.
- All 12 affected branches set ErrorActionPreference=Stop and return a single structured failure on exceptions; explicit sheet resolution via the prior readback helper avoids unintended active-sheet fallback on nonexistent named sheets.
- Validate row/column coordinates, nonempty rectangular matrix and dimensions/bounds, formula prefix, formatting inputs, row/column sizes, and sheet name/position. Range write failure reports possible partial writes; no rollback guarantee.
- Number/row/column formats, merge/unmerge resolve requested sheet; B:C used as a single proper column-range address, not B:C:B:C. Formula returns actual single-cell formula/value or bounded multi-cell metadata.
- switchSheet consumes name, verifies active sheet, returns activatedSheet. createSheet consumes zero-based position, defaults append, prevalidates duplicate/invalid name and position, verifies name/index and warns of potential partial creation on failure. freezePanes respects freeze=false, suppresses boolean COM output and returns checked frozen state; row/column are selection-anchor coordinates per existing bridge behavior, including one-sided selection.
- `provider_specs/wps-office.source.json`, reviewed patch-list assertions in `tests/test_office_unified_provider.py` and `tests/test_opensource_release_metadata.py` updated.
- New `tests/test_wps_excel_writeback_patch.py`: offline PowerShell COM doubles, patch stack applied/check in isolated temporary copy; positive target/missing sheet, invalid input, formula data, range address, JSON purity, activation, sheet insertion at 0/middle/end, freeze/unfreeze. No changes to installed bridge or shared upstream checkout.

## Source regression
Targeted: **43 passed in 21.80s**, zero failures/skips.
Combined: **311 passed in 72.67s**, zero failures/skips, 20 test files.
Source subprocess used PLA_DESKTOP_RUNTIME=0 to test repository modules.
Combined suite: capability broker, winapp, Desktop Office consolidation/staging, failure diagnostics, elevation broker, Office enhancements/migration/preview/unified provider, source release metadata, provider setup, software migration, P1/P2 reliability, transaction action envelope/runtime, Windows actions, WPS readback/writeback.
Important: mocked COM tests validate the source control flow and patch application, not the installed WPS implementation. Real COM compatibility of optional Sheets.Add arguments, freeze split geometry and persisted data must still be verified after deployment.

## Inventory
`docs/tool_reliability_p4_inventory_20261127.csv`: all 476 rows retained, 13 newly validated/updated. All 12 write/control tools had no visible history in original baseline, SaveAs previously recorded success. 37 rows now have P4-specific validation or source evidence; 439 still not individually executed in P4. Baseline historical categories preserved; do not treat these numbers as overall real-world success rates.

## Deployment gate
Full Desktop rebuild, without SkipRuntime/SkipAcceptance:
```powershell
Set-Location "D:\AI_Tools\plus-local-agent"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\desktop\packaging\build.ps1"
```
Install the new Desktop build, then use Office component Check/Repair dependencies -> Install/Repair to apply the new source patch. Do not assume Desktop reinstall alone updates the existing WPS checkout.
Verify installed bridge marker, test all 12 tools on a new synthetic two-sheet workbook, check negative calls have is_error=true and no unintended mutations, inspect exact independent persisted values/format/dimensions/merge, compare sheet order and active state, verify freeze/unfreeze. Recheck provider health and event log; report actual release acceptance separately. Continue risk-ranked coverage of remaining tools after this gate. No Git commit/push, package build or installation performed during this round.
