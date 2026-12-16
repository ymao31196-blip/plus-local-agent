# Tool reliability P2 handoff — 2026-11-27

Follow P0 and P1 handoffs. This phase audited the full deployed registry and hardened the shared invocation paths. Source changes only: no packaging/install, Git write, permissions, live Provider enable/disable, service changes or Tunnel changes.

## Full current catalog audit

- Registry revision 16; 30 logical components, 16 providers, 476 unique capabilities. All 476 catalog IDs match the complete component expansion, all reported available at this snapshot (availability is not functional acceptance).
- Validated every input and output schema with Draft202012Validator.check_schema: 952/952 valid. Checked required fields and artifact input contracts. Three managed output argument fields intentionally absent from public input schemas; broker injects these and rejects callers supplying them. All nine destructive capabilities require confirmation. Risk distribution: 125 read, 79 write_local, 12 write_external, 9 destructive, 251 privileged. 281 require confirmation, 6 require transaction.
- Routing audit: 10 conservative overlap candidates; 7 covered, 3 reviewed parallel, 0 uncovered; catalog healthy.
- Detailed one-row-per-capability CSV: `docs/tool_reliability_p2_inventory_20261127.csv`. The CSV captures deployed IDs, component, policies, schema validity, visible historical record counts, read-only probe status, and explicit event-control exemptions. It does not claim individual execution acceptance for all tools.

## Historical evidence

Historical capability.failed (and queried legacy rejected/blocked/denied types): 261 records across 45 capability IDs, earliest 2026-10-10T04:41:21Z through 2026-11-27T04:56:43Z, cursor 495789, including deliberate tests and user/caller/policy errors. 18 failures concern 4 retired legacy office capability IDs; 243 concern 41 current IDs. A separate query returned 7 pre-invocation confirmation denials. This is observed log evidence, not infrastructure failure rates. Some control tools intentionally do not emit invocation events; old failures have incomplete classification. Success histories were queried by provider/capability; runtime.provider_catalog has a lower-bound count of 200, not an exact count because of high-frequency health polling. Query windows were collected during this audit, so counts are snapshots and not atomic.

Current IDs: 141 have at least one recorded success; 146 have any success, failure or explicit policy-denial evidence; 330 have no visible history (not proof of no usage or failure). Office contributes 225/330 no-evidence IDs, a priority for fixture-based acceptance.

| Provider | Registered | Recorded success IDs | Failure IDs | No visible history IDs |
|---|---:|---:|---:|---:|
| browser | 15 | 9 | 3 | 4 |
| computer | 18 | 15 | 5 | 3 |
| core | 64 | 29 | 18 | 33 |
| drawio-official-mcp | 8 | 6 | 0 | 2 |
| markitdown | 1 | 0 | 0 | 1 |
| office | 260 | 35 | 2 | 225 |
| pdf | 1 | 0 | 0 | 1 |
| qmd-pilot-control | 1 | 1 | 1 | 0 |
| qmd-pilot | 4 | 1 | 0 | 3 |
| qmd | 1 | 0 | 0 | 1 |
| runtime | 42 | 25 | 8 | 17 |
| skill-library | 18 | 9 | 4 | 8 |
| software-migration | 11 | 0 | 0 | 11 |
| windows-management | 24 | 11 | 0 | 13 |
| windows | 6 | 0 | 0 | 6 |
| winget | 2 | 0 | 0 | 2 |

High frequency historic problems: runtime.run_process (60 including child exit 42 and policy/validation), runtime.provider_enable (19), core.apply_changeset (17), core.apply_patch (13), core.search_text (10), qmd-pilot-control.pilot_run (9), core.http_download (8), runtime.run_powershell (8). Earlier P0/P1 changes address file/search/process categories; P2 treats cross-cutting provider and observation errors. Do not infer unrecorded tools are healthy.

## Implemented (7 source files)

1. `src/capabilities/capability_broker.py`: normalize existing structured semantic failure to public failed/is_error=true consistently with event diagnostics. Handle explicit negative envelopes, partial/timeout/cancelled outcomes. Never import managed artifacts from a semantic failure, preserve error content. Explicitly distinguish state observation capabilities (task/Runner/restart/desktop installer/service/transaction/routing/preflight/lifecycle/browser status) from the work being observed; a failed job or blocked preflight is not a failed read. Genuine query error remains error. Known-capability validation/availability preflight failures emit one redacted failure, without provider execution; policy denial preserved. Async cancellation emits a terminal cancellation event.
2. `src/mcp_runtime/mcp_client_manager.py`: retain MCP protocol is_error/content instead of raising and losing the structured result. Transport failure still degrades provider; business rejection does not. Serialize persistent session calls through queue, invocation and cleanup; a queue timeout is a typed ProviderBusyError before submission and must not drop the active transport or mark the provider offline. Bounded queue wait separate from invocation timeout. No automatic replay.
3. `src/runtime/failure_diagnostics.py`: fixed vocabulary for preflight stage, unavailable capability and provider queue timeout; no arguments/output/paths or arbitrary provider messages in public telemetry.
4. `src/browser/browser_download.py`: stop before parsing metadata on a protocol error.
5. `src/runtime/task_store.py`: cancellation intent is not terminal proof. Preserve P1 recovery payload if execution indeterminate; confirmed completed Runner result remains completed even if cancel requested late (including recovery after restart). Existing cancellation of queued/actual cancelled tasks remains.
6. `src/tooling/local_tools.py`: distinguish bounded captured JSON tail from actual PowerShell decode failure. Successful over-limit stdout returns data_truncated=true, data=null, correct stdout truncation metadata; complete malformed JSON still a failure. This fixed a P1 regression discovered by expanded durable-task coverage.
7. `src/runtime/runtime_lifecycle.py`: malformed/naive/future broker timestamp is stale, not a ready signal or exception.

Tests updated for deliberately changed contracts (preflight event, structured remote failure, cancellation late result, P0 edit schema) and inherited test port isolation. New tests: test_tool_reliability_p2.py (28 cases). All edits applied with SHA-256 checked transactions; no automatic retries of side-effecting work.

## Verification

Final disjoint groups (source .test-venv Python, existing isolated test-only P0 settings, no live deployment config changes):
- Group B final: 102 passed (P2, broker, native, transaction action envelope, gate/observer/event).
- Group A/C final: 153 passed (manager, diagnostics, production recovery, external provider, hotplug, doctor, manifest, component index, route audit, public surface).
- Group D/E/F final: 361 passed, 1 skipped (durable tasks, runner cancellation, sessions, P1, browser, artifact/cross-provider, Office, network, workspace index, skills, Windows, migration, computer, lifecycle).
- **617 unique tests collected across 42 files; 616 passed, 1 skipped, 0 final failures.** Targeted broad regression, not entire repository suite.
- Installed baseline read-only smoke: office.pptx_inspect returned 1 slide, 1 shape and expected text from synthetic `.test-venv/_p2_pptx_probe.pptx`; runtime.provider_status, runtime.execution_runner_status, runtime.browser_status, core.artifact_gc_preview, skill-library.find completed. Full catalog and routing audit completed. That baseline is NOT post-deployment P2 validation.

Test files:
- tests/test_tool_reliability_p2.py
- tests/test_mcp_client_manager.py
- tests/test_failure_diagnostics.py
- tests/test_production_task_recovery.py
- tests/test_capability_broker.py
- tests/test_native_capabilities.py
- tests/test_transaction_action_envelope.py
- tests/test_gate_hook_runtime.py
- tests/test_observer_hook_runtime.py
- tests/test_event_runtime.py
- tests/test_external_provider_runtime.py
- tests/test_provider_hotplug_runtime.py
- tests/test_provider_doctor.py
- tests/test_provider_manifest.py
- tests/test_component_index.py
- tests/test_routing_audit.py
- tests/test_public_component_surface.py
- tests/test_durable_runtime.py
- tests/test_task_conversation_attribution.py
- tests/test_production_runner_cancellation.py
- tests/test_process_session.py
- tests/test_session_runtime.py
- tests/test_session_runtime_capability.py
- tests/test_tool_reliability_p1.py
- tests/test_browser_download.py
- tests/test_browser_runtime.py
- tests/test_artifact_bridge.py
- tests/test_artifact_runtime.py
- tests/test_artifact_policy_runtime.py
- tests/test_cross_capability_pipeline.py
- tests/test_office_unified_provider.py
- tests/test_office_enhancement_provider.py
- tests/test_office_preview.py
- tests/test_network_operations.py
- tests/test_network_proxy_fakeip.py
- tests/test_network_reliability.py
- tests/test_workspace_index.py
- tests/test_skill_discovery.py
- tests/test_windows_action_capabilities.py
- tests/test_software_migration_provider.py
- tests/test_computer_winapp_server.py
- tests/test_runtime_lifecycle.py

## Next phase

1. Rebuild and install the Desktop package (P0/P1/P2 source changes have not yet been deployed). Preserve current config and secure Tunnel. Validate native read/write actions on disposable fixtures, full catalog revision/schema contracts, shared broker failure outcome and audit classification. Confirm real native rg backend if installed; fallback remains primary.
2. Risk-ranked acceptance across 330 capabilities without visible invocation evidence, with special attention to 225 Office capabilities. Use isolated fixture documents and controlled mocks; distinguish unsupported/dependency/state/permission errors; avoid destructive actions, real accounts, or provider mutations without deliberate authorization. Registry/schema correctness alone is not execution correctness.
3. Compare post-install failure categories and rate with comparable workloads, separating business exits, user/caller validation, expected gates, pre-submit busy, transport/backend failures, and indeterminate execution. Do not automatically replay mutating requests.
