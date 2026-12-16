# PLA execution and local editing expansion — source and acceptance record

## Objective and boundary

Expand everyday local execution/editing without replacing component-first discovery, introducing another MCP frontend, or changing its ten top-level tools. Keep the existing program policy, Runner, transaction/receipt mechanisms and specialized Providers. This is a local candidate, not a published release.

Full-script PowerShell is a separate Desktop-reviewed capability. A structured allowlisted cmdlet is still available with `runtime.run_powershell`; the reviewed route is for scripts, pipelines and compound commands where that interface is insufficient. It uses the current non-elevated Windows user's actual privileges. A working directory and Windows Job Object are **not** an OS filesystem or network sandbox. An MCP request alone cannot approve, start or replay a reviewed script. Do not describe this as autonomous unrestricted CoS parity or expose an approval mutator through MCP. Interactive Host Shell access, when enabled in the later Host Shell candidate, uses a separate one-time Desktop approval and bounded Runtime-owned session; it is not part of ordinary process-session allowlisting.

## Implemented

| Area | Change |
| --- | --- |
| Runtime process | `runtime.process_shell_request` submits one immutable exact PowerShell 5.1/7 script; `runtime.process_shell_status` observes the result through a server-generated opaque handle. Desktop-only private review compares the proposal digest and revalidates the executable root. The local decision is claimed once; unknown outcomes are never replayed automatically. |
| Interactive Host Shell | `runtime.host_shell_session_request` creates an owner-bound proposal; only the private Desktop management channel can approve or reject it. A Runtime-process supervisor starts one fixed PowerShell 5.1/7 ConPTY session after approval. `runtime.host_shell_session_status` returns the session ID only to the proposing conversation; `runtime.process_session` handles input/output/close. Sessions are limited to one at a time and 15 minutes, are terminated on Runtime shutdown, and never inherit PLA/Tunnel control-plane environment variables. This is current-user Host execution, not a filesystem/network sandbox; no ordinary program allowlist was relaxed. |
| Desktop | The About page displays the command, resolved working directory, shell, timeout and digest as plain text and requires a local decision. The manager owns its worker context, invokes a known shell executable, uses bounded output, and cancels owned work on stop. |
| Sessions | Keep pipe/ConPTY and existing session input policy. Publish partial-line prompts promptly, reserve session slots before slow concurrent spawn, and allow complete-event output pagination without advancing past omitted bytes. |
| Files | `core.read_paths` reads up to 32 explicit paths in one call, returns per-path errors/metadata and SHA-256, supports individual line ranges and UTF-8 byte budgets. It inherits the existing named-root policy. Large and binary files are metadata-only; glob discovery and document-specific extraction remain separate. |
| Changesets | Existing patch/edit variants remain compatible. Explicit `operation=create` requires a null expected hash and an absent target; `operation=delete` requires the current exact SHA-256 and an existing UTF-8 file. Creates and deletes participate in the existing staging and best-effort rollback, without claiming OS-level multi-file atomicity. |
| Routing | Existing `core.files` and `runtime.process` manifests expose these abilities via component search/expand/describe/invoke. No top-level MCP tool was added. |
| Packaging | `-LocalCandidateLabel` chooses a new isolated local candidate delivery directory and refuses to overwrite a previous candidate. Frozen MCP acceptance exercises batch read, mixed create/delete changesets and harmless exact-script review in a temporary manager only. |

## Stage source verification

- Stage 1: 43 passing targeted checks (proposal/review, existing permission and output/input governance).
- Stage 2: 25 passing session checks.
- Stage 3: 119 passing file/discovery/source-layout checks after including the newly introduced modules.
- Stage 4: 133 passing changeset, receipt, core contract and reviewed-shell checks, including an actual harmless PowerShell pipeline in a temporary workspace.
- Stage 5: 76 passing Desktop/lifecycle/discovery/session checks; additional checks cover the expanded frozen contract, retention and unique local build output.

These are overlapping regression selections, not a summed unique-test count. Full repository source regression and installer acceptance are separate gates. No live installed Desktop configuration or installer is modified or launched by these source checks. Existing dirty-tree Browser Companion and receipt work is retained; do not publish a combined local candidate as a clean stable release.

## Full source and frozen payload acceptance

- Full source run: 2,386 passed, 4 skipped, 3 obsolete contract assertions failed, 5 subtests passed, 718.48 seconds.
- The three failures were the wrapped native build-step count, changeset variant schema and release capability inventory. Corrected contracts now pass; final exact three-test rerun: 3 passed in 5.47 seconds. Supplemental selection: 21 passed.
- Frozen runtime build completed. `packaged-mcp-report.json` reported 24 PASS, including exact 10-tool top-level surface, multi-path read with create/delete, and isolated reviewed PowerShell pipeline output.
- Mode-engine resource validation and required mode UI bridge / tool status acceptance passed; native Tauri release compilation completed with one non-fatal unused-import warning. NSIS packaging is a separate final gate. Live ChatGPT, tunnel E2E and clean Windows installation are not covered by those results.

## Final local candidate — build verified; manual installation pending

- Full Tauri/NSIS build completed with exit code 0.
- Installer: `dist/desktop-local-execution-expansion-20261130/PLA.Desktop_1.3.0_x64-setup.exe`
- Size: 241,936,469 bytes (230.73 MiB).
- SHA-256: `a8ec9541b9914288bb8e6c4afe1afca17e4a6e38d2cb516fc36fc2d1084cc654`.
- Independently recomputed installer SHA-256 matches both `build-manifest.json` and `SHA256SUMS.txt`; packaged report retains 24 PASS. The manifest identifies `local-test-only`, `publishable=false`, `source_dirty=true`, source base `a5c70a61d61e0934ae7dc78c3284022b57adeac2`.
- No install, update, publication or live connection was initiated. Manual installation, real ChatGPT routing and live CoS/PLA comparison remain pending. This candidate includes the previously present Browser Companion and receipt source work; it is not a clean stable release.
