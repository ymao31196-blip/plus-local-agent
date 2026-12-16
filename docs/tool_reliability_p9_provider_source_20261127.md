# P9 — Remaining tool source audit and Provider reliability (2026-11-27)

## Scope and boundaries

Continue the P0–P8 reliability programme, after P8 WPS remediation. Source-only: no production build, installation, service restart, real desktop or document mutation, dependency installation, commit or push. Tests use mocks or isolated disposable fixtures. Existing working-tree modifications were retained.

Fresh installed-runtime catalogue at registry revision 18: 30 components, 476 unique public tool IDs, all reported available. Set equality with P4 baseline: 0 additions, 0 missing IDs. Availability is a registry observation, not individual functional validation.

Remaining P4 not-individually-executed scope: 238 unique IDs, all listed in \`tool_reliability_p9_other_tools_audit_20261127.csv\`. Review depth:

| Category | Count |
|---|---:|
| Native binding family | 112 |
| Mapped implementation entrypoint | 83 |
| Pinned dependency binding | 14 |
| Generic WPS built-in mapping | 12 |
| First-party extension | 1 |
| Catalogue/manifest only | 16 |
| Total | 238 |

222 are implementation/entrypoint/family mapped at varying depths, not 222 fully individually executed or inspected. Sixteen remaining catalogue-only bindings: drawio-official-mcp (8), qmd-pilot (4), qmd-pilot-control (1), qmd (1), winget (2). Implementation unavailable within inspected source/dependency roots. See CSV for individual IDs and remaining gates. CSV SHA-256: 356c225fe40926bf00c880a2752e22550ca9c6772adba51f8f7f6ef0238afdc3.

## Changes

1. \`src/mcp_runtime/mcp_client_manager.py\`: one provider-specific lock for call/discovery/session lifecycle; separately bounded queue wait (at most min(timeout,15 seconds)); queue timeout does not evict an in-flight session. Concurrent different providers retain independence. Busy add/remove/reconfiguration is rejected rather than mutating a live session; stale waiters check lock identity. Distinguish pre-submission queue timeout from conservatively indeterminate post-attempt transport/runtime exceptions. ToolError remains explicit tool error; cancellation propagates. A potentially submitted mutation is never automatically replayed. This is not a hard end-to-end bound, and close_session can wait for the queue. An external operation may continue after the MCP response is lost.
2. \`src/capabilities/capability_broker.py\`: normalize structured errors, negative success flags, explicit indeterminate outcomes; separate queue failure (not submitted, retry-safe) from lost response (possibly submitted, not retry-safe). No broad lifecycle catch that assumes no side effects. Browser click transport recovery reconnects only: it never repeats the click or scans/claims/removes uncorrelated files from shared download directories. A confirmed successful response retains normal artifact handling. Lost-response files need independent inspection/correlation. Direct browser download behavior remains separately handled.
3. \`providers/computer_winapp_server.py\`: strict nonzero exit and malformed-return handling. Only exact reviewed no-match search contract is normal. Other action failures cannot be reported as completed. Uncertain timeout/malformed success replies do not authorize replay. Segmented typing binds a unique target HWND before the first segment, halts on first failure, and reports acknowledged characters/chunks, not independently verified text. Screenshot output checks file existence/header; not visual correctness. No real desktop action used for this audit.
4. \`src/capabilities/capability_broker.py\`: exact reviewed Windows Management legacy textual response adapters (seven error prefix handlers, four unavailable-health strings, one uninstall outcome). Never pattern-match arbitrary document text as errors. Uninstall launch alone is indeterminate; no software was uninstalled. This is not comprehensive upstream PowerShell exit/stderr handling.
5. \`src/runtime/failure_diagnostics.py\`: diagnostic classes distinguish provider queue timeout, indeterminate invocation and legacy reply without retaining raw secret-bearing error data.
6. \`providers/skill_library_provider.py\`: reproduce real Windows long-path failure: managed snapshot path 271 chars, ordinary path lookup failed despite file present through Win32 extended path. Adapt only the reviewed manager instance's Python-only managed per-source cache path, including staging/read/resource/cleanup; keep source permission and Git mirror paths unchanged (isolated Git extended path test failed). Pinned external package checkout is clean at 13cc22435152d475e72e4cfe1aa0dc4e0657d16f; no pin/wheel change. This relies on reviewed private \`_cache_dir\` integration and should be rechecked when upgrading upstream. Does not claim external source paths or every authoring/publication path support arbitrary length.

## Verification

Final reports in local isolated \`.test-venv/_p9_provider_audit_20261127/\`:

| Report | Passed | Failed | Skipped |
|---|---:|---:|---:|
| provider-broker-final.xml | 212 | 0 | 0 |
| lifecycle-artifacts-verified.xml | 211 | 0 | 0 |
| skill-long-path.xml | 36 | 0 | 0 |

459 passing test executions, **438 distinct test cases** across 25 modules (21 overlap). The 71 cases in \`tests/test_tool_reliability_p9.py\` cover provider queue/disconnect, computer failure/partial actions, browser file ownership and legacy response semantics. Existing tests extended/updated in \`tests/test_mcp_client_manager.py\`, \`tests/test_capability_broker.py\`, \`tests/test_computer_winapp_server.py\`, \`tests/test_skill_discovery.py\`. The lifecycle rerun replaced its earlier 209 pass / 2 fail real skill load results; both session modes now exercise >260-char snapshot paths plus resource read, enable/disable and cache removal with genuine isolated stdio. All 10 P9 Python files AST-parse; targeted git diff --check returned 0 (line-ending warnings only). This is targeted source regression, not a claim that all 476 tools or the whole suite passed, nor evidence that new fixes are installed.

## P10 gates

- Audit 12 legacy generic WPS built-ins for active-app/document identity, explicit session/cache scoping, stale cache, method dispatch and side effects; they are not covered by P6 target wrapper simply because the nine P8 tests were repaired.
- Resolve the 16 catalogue-only implementations from trustworthy local provider source/pin/packaged manifest roots before individual validation. Prioritize qmd-pilot historic failures and drawio/winget external execution semantics.
- Review external Windows PowerShell exit/stderr propagation, partial enumeration and execution verification; no real install/uninstall.
- Review remaining Office asset/image/PDF/markitdown contracts, Skill authoring/publication and multi-output artifact import transaction ownership. Confirmed-response artifact imports may still partially succeed before a later output fails.
- Keep queue/tranport and end-to-end deadline semantics separate; external termination or rollback is not implied by an MCP timeout.
- No complete build or installed-version switch until user authorizes a later phase.
