# Tool reliability P4 — state observation and Office fixture sweep (2026-11-27)

## Scope
- Follow-up to P3 installed-runtime acceptance; 476 advertised capabilities at revision 16, P2 baseline inventory preserved (330 lacked visible history; 225 Office).
- Installed PLA remains the P3 version during these probes; source changes below have not been packaged or deployed.
- Tests use `.test-venv/_p4_acceptance_20261127` synthetic base/overlay PPTX, a raster PDF, PNG, and XLSX. No business document modified, no Git commit/push, service/tunnel change, privilege escalation, permission change, or reinstall. The synthetic XLSX remains open in WPS; it was not edited or saved. SHA-256 unchanged.
- P4 inventory `docs/tool_reliability_p4_inventory_20261127.csv`: all 476 live IDs match the P2 inventory. 20 Office tools individually invoked against fixtures or safe status reads, 12 of them had no P2 visible call history. Three output defects live-reproduced; two additional explicit-sheet defects source-confirmed. 4 separate status-query IDs validated at source level. 452 rows not individually executed in P4 (some have P2/P3/historical evidence). The 330 baseline unseen tools comprised 60 read, 45 write_local, 213 privileged, 9 destructive, 3 write_external. No claims of E2E coverage for all 476.

## A. Semantic observation repair
- Changed `src/capabilities/capability_broker.py`: explicit allowlist adds computer.status, software-migration.elevation_broker_status, software-migration.elevated_install_status, software-migration.elevated_uninstall_status.
- A successful status observation query may return nested failed/timeout/not_ready without being a failed query; nested observed state is preserved. Actual call protocol errors, explicit data.status=error, actual execution/dependency-dependent actions remain failures. Event payload `observed_status` uses only a bounded recognized label set; no arbitrary provider message/state is recorded. Transaction completion gates still inspect nested status, including failed/timeout.
- `tests/test_tool_reliability_p2.py`: local and mocked external MCP regression cases, true failures preserved, custom state not logged. `tests/test_transaction_action_envelope.py`: successful query envelope with failed/timeout underlying action must fail transaction verification.

## B. Installed Office smoke evidence
| Capability | Evidence |
| --- | --- |
| office_enhancement_status | PyMuPDF, lxml, pywin32, Node and PowerPoint/WPS COM registrations visible; optional artifact-tool unavailable (intentionally hidden) |
| pptx_inspect | 2 slides, 1 master, 11 layouts |
| pptx_merge_overlay | 2 added elements, 1 media; independent PPTX parse: page 1 base + overlay text, image; page 2 unchanged; ZIP valid and source SHA-256 unchanged |
| pdf_extract_images | 1 embedded raster; verified 240x180 JPEG |
| pdf_render_region | 400x300 output PNG at 120dpi |
| office_preview_image | actual image/png MCP content returned |
| powerpoint_inspect | PowerPoint COM read 2 slides with actual text metrics, 3/1 shapes |
| powerpoint_render_slide | actual 800x600 PNG independently verified |
| powerpoint_render_pdf | actual 2-page PDF, expected text independently verified |
| wps_check_connection / wps_common_ping | connected=true / pong |
| wps_excel_get_open_workbooks | 0 workbooks before test; verified empty immediately before open |
| wps_excel_open_workbook / wps_get_active_workbook | exact synthetic workbook opened and verified |
| wps_excel_get_sheet_list | **defect**: 1 worksheet displayed ordinal 2, no active marker (event 499104 succeeded) |
| wps_excel_get_cell_value | B2=11 success; **defect**: nonexistent sheet returned null as success (event 499192 succeeded) |
| wps_excel_get_cell_info / wps_excel_get_formula | positive fixture correct (B2=11, C2==B2*2); **source defect**: explicit sheet parameter was ignored by COM branch |
| wps_excel_read_range | exact 3x3 expected rows, formula results 22 and 33; guarded invalid targets in source |
| wps_excel_get_selection | **defect**: returned range $A$1 with sheet, rows, cols undefined (event 499136 succeeded) |

Provider state after probes: 13/13 external providers ready, zero consecutive failures, no provider error type. A separate structured PowerShell process query attempt was rejected for an unsupported ErrorAction parameter, safe alternate process-count query used; no program changes.

## C. Reviewed WPS source patch
- New `provider_patches/wps-office/windows-excel-readback.patch`, added as third patch in `provider_specs/wps-office.source.json`, after existing COM and PPT patches. Upstream commit unchanged.
- `getSheetList`: COM 1-based index converted to zero-based for TS handler (which adds 1); active boolean supplied.
- `getSelection`: exact TS contract fields sheet, rowCount, columnCount, with legacy rows/columns retained. Invalid/nonrange selection returns failure.
- `getCellValue`, `getRangeData`, `getFormula`, `getCellInfo`: resolve explicit target sheet, no fallback on missing explicit sheet; guard COM lookup/method failures with Stop + catch and structured success=false. Single-cell operations validate bounds/type or single-cell cardinality. The upstream TypeScript tool server maps handler success=false to isError=true.
- Updated reviewed-source list assertions in `tests/test_office_unified_provider.py` and `tests/test_opensource_release_metadata.py`. New `tests/test_wps_excel_readback_patch.py` uses offline mock PowerShell COM objects (two distinct sheets, invalid sheet, bad indices, selection/list contract), and read-only git apply --check against the existing pinned checkout. No changes made to the installed Office provider checkout.
- Note: existing write-operation COM handlers also require risk-ranked fixture testing and potentially target/error guards; not altered here.

## D. Regression
- First core suite: 193 passed. Office suite: 45 passed after setting PLA_DESKTOP_RUNTIME=0 in subprocess to select source imports. Installed runtime environment initially loaded packaged policy-only host modules, causing collection/setup errors; no missing repo file. Corrected for source test run only.
- Final combined source suite after all edits: **240 passed in 54.60s**, 16 test files, 0 skipped/failures. Includes Broker, tool reliability, diagnostics, transactions, migration, Windows actions, winapp, WPS patch, Office provider/enhancement/preview, provider setup, release metadata and Desktop staging.
- No installation or package verification performed yet. Source tests do not constitute proof of actual patched WPS COM behavior.

## E. Deployment and next gate
Full rebuild (do not use SkipRuntime/SkipAcceptance), then install the Desktop build. Desktop stage copies new provider specs and patches, but existing WPS source checkout may retain prior implementation until the Office component installer/update path runs; `ComponentInstaller.install('office')` invokes the internal wps-office source installer with the pinned source + patch spec. Verify installed WPS bridge markers before declaring complete; use the normal Office component install/update flow if still old. Avoid user-modified custom provider changes or permission changes.
- Re-run broker not_ready query and inspect successful audit with observed_status=not_ready.
- Re-run targeted WPS tests for invalid sheet (must is_error true), non-active explicitly selected sheet, first sheet ordinal and active marker, valid selection dimensions. Retest NO user file modifications. Use a synthetic two-sheet workbook for cross-sheet verification.
- Continue risk-ranked P4 sweep on 476 inventory: first remaining safe read/isolated file transformations, then mock/explicitly authorized guarded operations. Scope-based failure rate only after comparable real usage samples (P5).
