# P10 — Legacy WPS and external Provider reliability (2026-11-27)

Source-only phase. No build, installation, restart, actual Office/document edit, browser launch, WinGet install/search, QMD search/index update/model download, dependency installation, commit or push. Existing working-tree changes retained; installed external dependency packages were read only. Registry search reported revision 18; P9 full inventory (476 tools, 30 components) remains the audit baseline.

## Evidence coverage

P10 reviews 28 rows from P9: 12 legacy WPS built-ins and 16 previously catalogue-only tools. All 28 have a located runtime binding. Of those 16, 14 actual JavaScript/first-party handlers were located; two WinGet tools remain binary-alias-only. Across P9's original 238, 236 implementation/entrypoint/family mapped (99.2%, varying review depth), 2 binary alias only. This is not independent per-tool functional validation. Detailed row classification: \`tool_reliability_p10_legacy_and_external_audit_20261127.csv\` (28 unique IDs; SHA256 589f007cd3abc7dbd6a1f73ecda653ddcbe1c0f8109239574e3c959c41984800).

External installed runtime manifests under io.pla.desktop/components/provider_manifests identified:
- drawio-official-mcp: @drawio/mcp 1.10.0, src/index.js SHA256 7753078f888b4aefb46268fdf5b2e38b9e85de42f3f1df53f7a58cee4a928f5d; all eight handlers reviewed; openBrowser async spawn error only logs.
- qmd / qmd-pilot: @tobilu/qmd 2.8.3, dist/cli/qmd.js SHA256 0dd4fd702adb83f27a69e59725478524ee48d00580ab6e9848dcde933000d99a, five bindings to dist/mcp/server.js reviewed.
- qmd-pilot-control: installed manifest references repository scripts/qmd_pilot_control.mjs. Pilot fixture exists; index.yml hash matches approved 445bbc8838322c7136d414f1a1ac0fe3dab693567a41a89391843c422e76b295; no shadow index.yaml observed. Historical nine provider_error events cannot be assigned an exact root cause from retained diagnostics. No real pilot execution.
- winget: installed WindowsPackageManagerMCPServer.exe WindowsApps execution alias exists; file bytes not readable. Exact two allowlisted names and existing privileged install confirmation reviewed. No claim to have inspected binary implementation.

## Changes

1. Tenth WPS patch \`provider_patches/wps-office/windows-legacy-tool-contract.patch\`, SHA256 e92ccc02ce711cdd2998e5a0025d58df5009e20204f615bd27df0ce6bfbddfc1, registered in source spec and expected patch-stack tests. Changes only src/client/office-target.ts and src/server/mcp-server.ts. Six legacy discovery/cell/text tools acquire request-local targetDocument; active discovery without selector stays explicitly active. Cell operations require exact sheet name, positive integer coordinates; legacy string write returns actual readback and exact equality, mismatching/coerced values are reported indeterminate in tool payload with retry_safe=false (can conservatively fail on intentional numeric coercion). Null cell value valid; missing value failure. Word insert position uses actual bridge cursor/start/end rather than unsupported numeric offset; ACK is not independent text verification. Connection result explicitly says bridge ping only, not application connectivity.
2. Raw wps_execute_method: Windows explicit appType (wps/et/wpp), top/nested app and target selectors conflict-check, 220 audited action labels by app (incl legacy active-workbook and active-presentation discovery), known alias translation, explicit target for non-discovery document actions. Unknown/wrong-app action fails before dispatch; privileged confirmation retained. Uses actual bridge actions; not full per-action typed parameter validation. Prefer dedicated tools. Compatibility changes: numeric Word insertion positions are rejected, implicit raw application/target and unreviewed raw methods rejected. Non-Windows upstream target behavior not validated.
3. Four legacy cache tools published with cache_id; broker intercept after existing availability/confirmation/validation/gate checks, routes exact office cache IDs to new \`src/capabilities/office_transfer_cache.py\`. Direct Windows legacy global cache blocked. Namespace is minted via 256-bit bearer token, not automatically conversation-authenticated. Scope creation without cache_id; all reads/list/clear and subsequent writes use token. 30-min fixed TTL, runtime-memory only, max 32 scopes / 64 entries / 1 MiB each; invalid/over-capacity replacement leaves old value intact. Expired scopes purged on next cache operation; runtime restart invalidates tokens. Cache data not written to disk by this implementation. Sharing token deliberately shares access; keep token confidential. No broad list or purge. Older provider schema fails closed pending updated provider. Manifest explicit write_local clear/cache and read list/get. No claim of non-Windows compatibility or persistence beyond runtime.
4. Exact external reply normalizers in CapabilityBroker: QMD 2.8.3 multi_get top-level Errors and SKIPPED control blocks become incomplete/partial, count retrieved resources, retain raw content; never match embedded document bodies. draw.io 1.10.0 open XML/CSV/Mermaid preserves URL and notes, replaces optimistic opened claim with launch requested, actual rendering unverified; indeterminate, retry_safe=false. No real open or automated retry. Upstream packages not modified. Draw.io URL generation success does not prove editor opened.
5. \`scripts/qmd_pilot_contract.mjs\` and pilot control wrapper: actual QMD config precedence index.yaml > index.yml, reject an unreviewed shadow, validate canonical pilot/config and index storage paths, verified hash, bounded literal query passed after -- end-of-options. Reject inappropriate query on non-search operations. Clear timeout on child startup failure and explicitly report uncertain killed outcome/retry_safe. No hard guarantee against concurrent filesystem changes or descendant process lifetime. No change to approved config hashes or actual pilot data.

## Source validation

Final targeted isolated reports in .test-venv/_p10_legacy_audit_20261127/:

| XML | Passed | Failed | Skipped |
|---|---:|---:|---:|
| p10-final-v2.xml | 32 | 0 | 0 |
| p10-p9-broker.xml | 212 | 0 | 0 |
| p10-wps-final.xml | 88 | 0 | 0 |
| Total distinct | 332 | 0 | 0 |

14 test modules, 21 newly added P10 cases. XML deduplicated by classname/name; initial 19/20 run exposed two missing legacy-only discovery actions in raw map; fixed and retested; intermediate reports not counted. Final test fixture really applies ten patches via isolated Git repo; source materialized for tsc matches fixture after CRLF normalization (PowerShell unchanged byte-for-byte). tsc --noEmit passed with existing dependencies (no build artifacts), full PS AST checked as part of bridge suite, 5 Python AST validations, Node --check for both pilot scripts, tracked targeted git diff --check returned 0. Tests include synthetic WPS handlers/readback, target/alias and negative validation, runtime broker cache dispatch + token isolation/expiry/capacity/clear, QMD response discrimination, drawio response honesty and pilot config/CLI checks. All mocks/isolated fixtures. No real WPS COM, user desktop or user business file changed. New repairs are not installed.

## P11 priorities

1. Multi-output artifact import atomicity/partial-result ownership, and Windows PowerShell nonzero/partial enumerations/results (P9 residual).
2. Review remaining Office Enhancement asset/image, PDF and MarkItDown semantics, and Skill authoring/publication lifecycle. Do not claim all 476 tools have been individually executed.
3. Plan a single consolidated build and nonbusiness-data smoke after source risk stabilization; target real WPS COM variants, cache schema propagation, QMD/doc sources, draw.io editor visibility and safe WinGet read-only diagnostics. No install/uninstall as an audit technique.
