# P19 Installed Runtime acceptance — 2026-11-27

## Scope
- Verify the installed Desktop/runtime against P18, actual live MCP, rather than treating source regressions as installation acceptance.
- No full rebuild, no remote push/tag, no edits to Browser Companion, no live user document mutations. PDF uses synthetic test fixtures.

## Passed
- Installed runtime: D:\PLA Desktop\resources\runtime\pla-runtime.exe; identical SHA-256 to desktop/src-tauri/resources/runtime/pla-runtime.exe: 4ae4ec194579c425cb946f5919123f8becdd805a2e565ae18aab47864ef9b1e9.
- Registry search: 476/476 capabilities, 16 providers, no truncation. Office ready with 260 tools. Readiness alone is not deployment version verification.
- Real PDF watermark MCP calls: omitted layout => 1 watermark, explicit single => 1, tile => 12, independently counted with PyMuPDF; source input remained free of watermark; exported artifact hashes checked. Descriptor materializes layout default single.
- P18 source regression baseline: 192 passed (separate suites, prior phase; not a live acceptance result).

## Blocked: WPS component deployment drift
- Bundled and synchronized private provider_specs/wps-office.source.json SHA-256 313a41a6dece8f6597845f6760131d06a0cbafe189a11b95198222cfa223f6db; 11 patches, last windows-pivot-creation-contract.patch.
- Bundled and synced patch SHA-256 081db32dc6688b564ddf876b8fa6465047cef2fc01833e8ac3a3d4e5d5ea5b08.
- Both installed office and wps-office receipts retain old WPS spec SHA-256 f3fa97b3951ac0c6af54267ffc6ac3d7afcb29441201656d691978e02846a158; 10 patches, last windows-legacy-tool-contract.patch.
- Actual private .provider_sources/wps-office/wps-office-mcp/scripts/wps-com.ps1 SHA-256 098708810e38cbc6747cad84caedb41158548146f97b4d457c5b2a0b262a8757. None of the P18 markers COM Range is enumerable, Office input [worksheet_not_found], frozenRows is present. Actual freeze descriptor also remains legacy.
- Reviewed wps-office install plan SHA-256 7b3d42e8a6d0fd26eb685d489d519b0f34c34930ea4a467db0d256d92ba87f2a; direct reviewed setup returned INVALID_ARGUMENT, event sequence 505902 validation_error. The exact validation message is not exposed by this result. No installation completion claimed.
- Source inspection: src/desktop_runtime/broker_component.py install_start checks plan digest and prevents updates for enabled providers. src/provider/source_provider_setup.py setup_git_npm_source explicitly resets pinned revision, applies patches and builds when invoked. Office currently enabled; no disable/update/re-enable attempted, as other documents are open.
- The parent Office preview includes wps-office dependency and updated spec. Parent reviewed plan SHA-256 5f1db0282a9853cdd9b05534a1c85b0d67ec4e0a54179741d878819b663e70ca (snapshot; re-preview before use).
- Live pivot creation, freeze/unfreeze semantics and missing worksheet error classification remain pending; no pass recorded based on source or stale provider.

## Next phase recommendation
1. Add receipt/current-plan comparison to Desktop component status with explicit stale/update_required state for installed sources, including dependencies and content hashes of patches (not only filenames).
2. Ensure upgrade workflow offers reviewed controlled component refresh, safely blocks active provider replacement, preserves prior working component on failure, and verifies patch/receipt/actual MCP contract after restart. Do not silently overwrite active components or claim readiness implies latest.
3. Add source regression tests for app upgrade with pre-existing old receipt, changed patch content without spec filename change, nested Office dependency drift, failure recovery, and same-plan idempotency.
4. When Office can be safely updated, disable Office provider only, preview current Office plan, review digest, run supported install, check completion receipt, activate and verify actual bridge markers and live synthetic worksheet pivot/freeze/missing-resource classification.
5. Re-test complete discovery and representative cross-provider capability families. No full build required for source verification.

## P19 re-acceptance after manual Office component installation
- Manual reinstallation originally failed with `error: wps-office-mcp/src/client/office-target.ts: already exists in working directory`. The legacy patch-created file was untracked; git reset --hard does not remove such files. User installed again after the targeted backup workaround, then connected Office.
- Both Office and WPS receipts now contain the 11-patch spec SHA-256 313a41a6dece8f6597845f6760131d06a0cbafe189a11b95198222cfa223f6db. Actual wps-com.ps1 SHA-256 79e18b78360449a2eed2f78d3b82ca04f2a39a885b7e53bd8b5d38909632c6e6; all three P18 markers present. Updated freeze and pivot descriptors visible. Office ready/enabled, 260 tools.
- Fixture clone p19_reaccept_240f67fbe1.xlsx (original SHA-256 699f797f81e44c161b5d3a3c21133ef2b6a0b04847a3fc68ecb8a6418c7e149e), exact targetDocument used for every operation after opening.
- Pivot real MCP create P19Pivot from Data!A1:B5 to Control!J1:K4; reported actual range 4x2. Read range confirmed A=40, B=60, total=100; independent WPS COM verified pivot count 1, name and values.
- Freeze row=2,column=2 returned frozenRows=1,frozenColumns=1. A1 anchor correctly rejected; independent COM confirmed FreezePanes=true, SplitRow=1, SplitColumn=1 after rejection. Unfreeze returned 0/0; COM verified false,0,0.
- Writing missing worksheet rejected; event 506174 failure_class=missing_resource and failure_detail=office_worksheet_not_found (prior event 504989 provider_error). Independent COM verified no missing sheet created and source data intact, Control A1=999, pivot count=1.
- Close called with save=false, returned closed without saving. Subsequent ZIP inspection shows pivot records had already been persisted by preceding operations; test clone SHA-256 9158ec64b4e60aeff083e394e1f45d57dcf07f3a71dce2d2e6c1296103489e4e. Original fixture SHA-256 unchanged. Only synthetic copy modified; no user document mutations.
- P19 originally blocked live acceptance items now PASS. This does not mean every one of 476 discovered capabilities was exercised. P20 source work remains: component drift detection, idempotent patch application/reinstallation including old untracked patch-created files, restoration of last-known-working version if installation fails, explicit plan/receipt validation and cross-component coverage.
