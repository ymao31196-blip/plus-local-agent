# Changelog

All notable PLA release changes are recorded here.

## Desktop 2.0.0 - 2026-12-24 (Windows x64 release source)

- Consolidates the Desktop audit, Manager slow-start recovery, and the 1.4 Windows handle-identity safety checks. Desktop has its own release version; Runtime/MCP version and Browser Companion release remain independent.
- Disable Node compile cache only for disposable Node sandbox job processes to avoid npm initialization failures in deep AppContainer paths.
- Desktop and corresponding source are the release scope; the previous Browser Companion source remains available but no browser extension asset is part of this release. See [2.0 release notes](docs/desktop-v2.0.0-release-notes.md) and the verification evidence accompanying the actual published assets.

## Desktop 1.4.0 - 2026-12-16 (stable release)

- See the historical [1.4.0 release notes](docs/desktop-v1.4.0-release-notes.md).

## Desktop 1.3.0 - 2026-11-18 (stable release)

- Assign a persistent local conversation number to each recognized host-provided `openai/session` identity. The registry stores only the SHA-256 fingerprint and local number; the same conversation keeps its number across tool calls and Runtime restarts. Labels use a two-digit minimum and grow without a fixed maximum.
- Prefix attributed local tool activity with its conversation number in Desktop and Agent Pet. Show sessions as active for 60 seconds, recently stopped for the next 60 seconds, then hide them. This reflects observed PLA activity and does not claim to detect closed ChatGPT tabs.
- Add an opt-in Web Invocation API to the Desktop-managed Runtime. It shares the existing loopback HTTP listener and TaskStore, requires an ephemeral per-Runtime bearer token, and restricts browser Origins, tools and workspace Roots. The bounded image artifact endpoint supports local web workflows. The API is disabled by default and adds no MCP tools.
- Refresh the Desktop application icon and add build preflight checks for the required icon assets. Clean Tauri's native bundle resources before packaging so an incremental build cannot silently retain an older icon.
- Extend frozen-runtime acceptance to exercise Web API discovery, rejected credentials and Origins, real task submission/polling, image artifact retrieval and token rotation.
- Source regression: **1,269 passed, 4 skipped, 5 subtests passed** across four isolated batches. Desktop Runtime release-freeze checks: **3 passed**.
- The signed NSIS build and packaged frozen-runtime acceptance passed. The release manifest binds the installer to the clean source commit and its SHA-256; this release does not claim clean-machine installation or real ChatGPT/Tunnel E2E validation.

## Desktop 1.0.0 - 2026-10-25 (Windows x64 stable release)

- Prepared the first stable-release candidate with an explicit core stability scope: Desktop setup and lifecycle, Secure MCP Tunnel, MCP Runtime/Runner, workspace/program permission controls, diagnostics and basic file/process execution. Optional Providers remain separately supported extensions.
- Added user-managed Windows executable grants by exact full path, including immediate disable and revoke for new requests; tested against the packaged PLA-TEST execution Runner.
- Adopted Apache-2.0 for PLA-owned source and the independent Skill Library; preserved WPS upstream MIT attribution and refreshed the reviewed Skill Library Wheel and pinned digest.
- Preserved unsigned/manual-update disclosure and documented that workspace/program policies are not an operating-system sandbox.
- The exact source commit `ce6b9b1b135aa907660f10df56b0cdcc50ed5f5f` passed 991 local Python tests, packaged MCP checks, real ChatGPT/Tunnel E2E and [Windows CI](https://github.com/ymao31196-blip/plus-local-agent/actions/runs/40173118669).
- [Stable release](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.0.0) published with installer SHA-256 `ccb99f92eebdcebf111a1c98bb8ca4df7668201c682a94f73dce94b7e8f6fb80`. Independent clean-Windows install and full reboot/GUI permission persistence acceptance were waived by the owner; neither is claimed as tested.

## Desktop 1.0.0-rc.18 - 2026-10-22 (Windows x64 pre-release)

- Published an unsigned Windows NSIS installer with SHA-256 checksums and a source-commit build manifest: [RC18 release](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.0.0-rc.18).
- Shipped the optional Runtime-linked desktop companion introduced during the RC17 candidate, plus the wide-screen layout and component/Skill management refinements.
- Batched dense subprocess output events while retaining bounded output capture and timely sparse-line updates.
- Repaired clean Windows CI dependency ordering and preserved LF bytes for SHA-256-pinned supplementary license files.
- The [Windows candidate workflow](https://github.com/ymao31196-blip/plus-local-agent/actions/runs/39755241063) passed 972 Python tests, Desktop UI smoke, frozen Runtime checks and NSIS packaging for source commit `e68aa9dd003059cfec2ab651f6174df71c5ac6d7`.
- Distribution remains experimental, unsigned and manually updated. Build success does not certify fresh-machine installation or end-to-end Tunnel connections on every host.

## Desktop 1.0.0-rc.17 - 2026-10-22 (unreleased candidate)

- Publication blocked by clean GitHub CI source regression (missing optional WinGet MCP executable and cascading duplicate Observer registration); Release remains an incomplete draft. See the validation record. Public downloads remain RC16.

- Added an opt-in Agent Pet tied to Runtime lifecycle, with local read-only tool activity and user-supplied PNG frames. No third-party character artwork is distributed; Tkinter is bundled.
- Preserved component/source and Skill management; improved wide-window layout beside the fixed sidebar.
- Retired the independent DOCX MCP manifest and dependency spec. WPS Office, PDF, MarkItDown and general DOCX text extraction remain available.
- Recreate generated provider assets to prevent retired components from leaking into incremental installer builds; bundle the pinned PDF text-reading dependency.
- Isolate damaged pet preferences from Runtime startup/status and allow explicit restart after manually closing the pet.
- See [RC17 release notes](docs/desktop-v1-rc17-release-notes.md) and [validation](docs/desktop-v1-rc17-validation.md) for evidence and limitations. Core Runtime remains v2.0.1.

## 2.0.0 - 2026-10-06

### Added

- Production out-of-process Execution Runner for default generic one-shot `run_process` execution, using authenticated Windows Named Pipes and stable Runner identity.
- Exact `execution_request_id` ledger with idempotent resubmission, retained results, HTTP-restart recovery and request-ID-scoped cancellation of Runner-owned child trees.
- Persistent process sessions with pipe and native Windows ConPTY backends, bounded incremental output, stdin/EOF, resize, terminate and close operations.
- Interactive session input governance and confirmed `runtime.confirmed_session_write` for executable Python REPL input.
- Unified semantic execution policy for external writes, Python environment mutations and high-risk local Git operations.
- Runtime trace correlation across Task, Capability, execution, Runner and session identities.
- Shadow/canary execution validation paths with bounded hash-based parity telemetry for deterministic safe reads.
- Office补强 (`office-enhancement`) Provider combining structured `@oai/artifact-tool` editable PPT overlays, `zipfile+lxml` OOXML merge, Microsoft PowerPoint COM rendering/overflow inspection, and PyMuPDF PDF image/region extraction.
- Reviewed isolated Office补强 dependencies: `lxml==6.1.3`, `PyMuPDF==1.28.2`, and `pywin32==312`.
- Dedicated [Office补强 architecture and usage guide](docs/office_enhancement.md).
- Complete Simplified Chinese project documentation in [README.zh-CN.md](README.zh-CN.md).

### Changed

- `run_process(backend="default")` now resolves to the independent production Execution Runner; explicit `backend="in_process"` remains available for diagnostics/emergency rollback.
- PLA HTTP Control Plane can restart while accepted one-shot work continues in the Runner; the new TaskStore owner reattaches by exact request ID instead of replaying the command.
- Runner protocol advances to v4 with process-identity validation, PLA-root mutex ownership, asynchronous request ledger and request-scoped cancellation.
- Execution Permission metadata records semantic policy provenance and explicitly reports the current wrapper boundary as `sandbox_mode=none`.
- Capability Steering now enforces governed routes for specialized Git mutations, external writes, environment changes and high-risk local Git mutations before backend selection.
- WPS remains the primary Office automation surface for routine edits; Office补强 is routed as the specialist path for surgical PPTX work, real PowerPoint QA, editable technical overlays, and PDF figure extraction.
- The artifact-tool integration resolves the installed Codex runtime package dynamically and never exposes arbitrary JavaScript or generic Node execution.
- OOXML overlay merge now copies only relationships actually referenced by merged objects, avoiding unrelated notes/master relationships while preserving the target deck's existing package structure.
- Release documentation now describes 23 stable top-level MCP tools, 412 live dynamic capabilities and 10 active external Providers at the v2.0.0 validation point.

### Security

- The production Runner independently revalidates workspace/root execution policy, program allowlist, protected environment overrides and semantic command policy before child creation.
- Post-submit indeterminate failures do not blindly fall back for arbitrary code or write operations; accepted requests are recovered by the same request ID to avoid duplicate side effects.
- Production cancellation is request-ID-scoped and only terminates the child tree owned by that Runner request; callers cannot provide arbitrary PIDs.
- Confirmation-gated `pip install`/environment changes and governed PLA-source Git push remain outside generic Runner authority.
- PLA does not claim an OS sandbox: workspace path checks remain wrapper policy and runtime metadata records `sandbox_mode=none`.

### Verified

- Phase-S focused production Runner/recovery/cancellation suite: **65 / 65 passed**.
- Final full repository regression: **762 / 762 passed in 117.71 s**.
- Live default one-shot execution used production Runner protocol v4 in an independent process.
- Live HTTP replacement recovered the same running Task and exact request ID from the unchanged Runner without command replay.
- Live `cancel_task` forwarded the exact production request ID and the cancelled child never produced its post-sleep marker.
- Live routing checks confirmed `pip install` still requires `runtime.environment_process + INVOKE` and PLA-source `git push` still requires `core.git_push`.
- Live runtime exposes **412 dynamic capabilities** across **10 active external Providers**; WPS exposes 250 capabilities and Skill Library exposes four.
- Live Office补强 E2E: artifact-tool editable overlay -> OOXML merge into a PowerPoint-authored base deck -> Microsoft PowerPoint COM overflow inspection/render -> PDF export -> PyMuPDF image extraction and region rendering.

## 1.8.0 - 2026-09-29

### Added

- Source-backed Git/npm Provider installation with exact Git commit pinning, repository-owned compatibility patches, fixed build entrypoints, and fresh-install support through `setup_providers.ps1`.
- Reviewed WPS Office Provider based on `lc2panda/wps-skills`, exposing 250 Office capabilities through PLA's Capability Registry.
- Skill Library Provider for advisory reusable `SKILL.md` experience with cache-first search/read and Git-backed refresh.
- Governed WSL execution plus allow-listed `latexmk` and `xelatex`.
- Dynamic `core.git_remove` for staging explicit tracked-file deletions under expected-HEAD and clean-index preconditions.

### Changed

- The top-level MCP surface is reduced from 55 tools to 23 hot-path tools; specialized Git, Project, Transaction, Artifact-management and Provider capabilities are discovered dynamically.
- The live Capability Registry contains 393 dynamic capabilities at the v1.8.0 release point.
- WPS Office is the primary Office automation surface; the legacy standalone DOCX Provider remains in source form but no longer autostarts.
- Common WPS spreadsheet reads are classified as `read`; ordinary spreadsheet writes, formatting, navigation and saves are `write_local`, while destructive worksheet/row/column operations and raw method execution remain confirmation-gated.
- Artifact cleanup and revocation are dynamic destructive capabilities with explicit confirmation; cleanup preview remains read-only.
- PLA applies a tracked Windows COM compatibility patch to WPS Skills before build, fixing active-sheet fallback for omitted sheet arguments and restoring high-level cell-format operations.
- Git steering now routes stage/remove/commit/tag/push operations to governed `core.git_*` capabilities while retaining top-level `git_status` and `git_diff` as recovery-friendly read paths.

### Removed

- MCP Sampling is retired from the runtime. `probe_sampling`, `run_agent_task`, the Sampling backend and Sampling-specific tests have been removed.
- The server-side model loop is no longer part of PLA; ChatGPT remains the Agent Brain.

### Verified

- Full PLA regression: **658 / 658 passed**.
- Live runtime exposes **23 top-level MCP tools** and **393 dynamic capabilities**.
- Nine external Providers are active; WPS exposes 250 capabilities and Skill Library exposes four.
- Live WPS E2E: create workbook -> write range -> format header -> set formula -> save -> read back. The saved workbook returned the expected data and `SUM(B2:B4)=9`.
- Python compilation checks passed for the modified runtime, Git, Provider and routing modules.

## 1.7.0 - 2026-09-21

### Added

- Governed `browser.download` for authenticated downloads through the managed Browser session, with Artifact Plane output.
- Capability Steering for generic PLA-source Git and Windows service write paths.
- Dynamic read-only `core.capability_route` and `core.routing_audit` capabilities.
- Declarative Provider routing metadata with `preferred_over`, `fallback_for`, `supersedes`, argument conditions, and routing authority.
- Complete Capability Registry snapshots for routing audit and hot-plug routing decisions.

### Changed

- Browser-over-Computer routing is now declared in `browser-playwright.json` instead of hard-coded in the steering registry.
- Routing resolves from the live Capability Registry, so provider add/change/enable/disable/remove operations update routing after hot-rescan without restarting the routing layer.
- Routing Audit distinguishes active coverage, reviewed parallel capabilities, and genuinely uncovered overlaps.
- Browser download handling reuses managed-session headers/cookies and returns governed artifacts instead of arbitrary output paths.

### Security

- External Provider manifests are limited to `recommendation` or `preferred` routing authority; only PLA built-in policy may enforce routing.
- A third-party `supersedes` declaration is capped by its Provider authority and cannot self-promote to `specialized_enforced`.
- Browser downloads reject loopback/private targets and enforce bounded size and content-integrity checks.
- Steering rejects governed generic paths with structured suggestions rather than silently executing a replacement.

### Verified

- Full v1.7.0 split regression: **665 / 665 passed**.
- Python compilation checks passed for modified routing, Provider, browser, artifact, runtime, and server modules.
- Loaded runtime exposed 116 capabilities across 11 providers with eight external Providers ready.
- Routing Audit reported two built-in static rules, seven manifest-declared Browser relations, three reviewed parallel overlaps, and zero uncovered candidates.
- Hot-plug regression verified routing declaration add/change/disable/enable/remove behavior without Routing-layer restart.

## 1.6.0 - 2026-09-20

### Added

- Structured read-only Windows diagnostics for TCP/UDP endpoints, adapters, IP/DNS/route/interface state, services, bounded event logs, scheduled tasks, Authenticode signatures, and ACLs.
- Governed `windows.*` action domain with DNS cache flush, service-control preflight/control/status, and controlled Elevation Broker restart.
- Deployment-local `config/windows_actions.local.json` policy with tracked empty example configuration.
- `core.transaction_complete_external` and persisted completion contracts for external-pending transaction actions.

### Changed

- Reviewed PowerShell commands now return structured JSON observations and normalized CLIXML errors.
- Runtime cancellation/timeout terminates the runtime-owned process tree instead of only the direct child.
- Windows service actions are rechecked before queueing and again inside the Elevation Broker before UAC.
- Elevated software-migration install/uninstall flows use the shared External Completion Gate.
- Completion-gated running actions survive PLA HTTP restart as resumable running steps; ordinary unknown running actions remain interrupted and blocked.
- README documents the existing persistent Browser Provider profile and the v1.6.0 Windows action boundary.

### Security

- Generic PowerShell remains non-arbitrary; system writes are isolated behind reviewed `windows.*` capabilities.
- Service control requires explicit confirmation, transaction context, and an exact machine-local service/operation authorization.
- Completion verifiers are validated immediately and must be read-only with no confirmation or transaction requirement.
- External-pending steps cannot be manually checkpointed as succeeded when a completion contract is present.
- Elevation Broker restart verifies process identity and refuses to replace a broker handling an active elevated action.

### Verified

- Full v1.6.0 split regression: **602 / 602 passed**.
- Python compilation checks passed for the modified runtime and provider modules.
- Loaded-runtime E2E verified the six `windows.*` capabilities, six core transaction capabilities, structured service preflight, HTTP lifecycle restart, Elevation Broker replacement, and software-migration rediscovery.
- No DNS flush, Windows service state change, software installation, or software uninstallation was performed during release validation.

## 1.5.3 - 2026-09-15

### Added

- GitHub CLI `gh` / `gh.exe` is included in the reviewed local `run_process` allowlist.

### Changed

- Computer Use returns to the v1.4.2 behavior boundary, retaining verified window activation and the Windows foreground-lock fallback.
- The v1.5.0 durable explicit Human Takeover control plane and the v1.5.2 automatic physical-input detector are not included in v1.5.3.

### Security

- GitHub CLI runs through the existing bounded `run_process` policy; arbitrary shell execution remains unavailable.
- The Computer Use activity indicator remains observation-only and does not implement ownership or takeover state.

### Verified

- Release-freeze coverage verifies the v1.5.3 version and release document.
- Foundation coverage verifies that both Windows and command-name GitHub CLI forms are allowlisted.
- Computer Provider, activity-indicator source, and activity-indicator tests match the v1.4.2 release boundary.
- Release-freeze, Computer Use, and foundation target regression: **100 passed in 26.89 s**.
- GitHub CLI E2E verified `gh 2.96.0` through controlled `run_process`.
- Full v1.5.3 regression: **544 passed in 89.43 s**.

## 1.5.1 - 2026-09-15

### Added

- Machine-local Workspace Registry backed by Git-ignored `config/workspaces.local.yaml`, with tracked `config/workspaces.example.yaml`.
- Stable `core.workspace_roots_get`, `core.workspace_root_upsert`, and `core.workspace_root_remove` capabilities.
- Optimistic config SHA matching and atomic validated writes for workspace authorization changes.

### Changed

- Customer workspace roots are now runtime deployment configuration instead of hard-coded source constants.
- Internal local-tool root schemas accept dynamic root names and defer authorization to `RootPolicy`.
- Built-in `pla` and `workspace` roots remain available even when the local workspace registry is malformed, preserving recovery access.
- Configured customer roots may not overlap or contain the PLA source tree.
- `core.git_tag` and `core.git_push` are now permanently bound to the `pla` source root; user-project Git remains available through ordinary Git tools inside authorized roots.

### Security

- `config/workspaces.local.yaml` is protected from ordinary `pla` root file access.
- Workspace registry mutations require explicit `INVOKE` confirmation and CAS-style config SHA preconditions.
- Runtime workspace changes no longer dirty the PLA source repository.

### Verified

- Workspace Registry dynamic loading, CAS mutation, source-tree overlap rejection, dynamic schema, Broker confirmation gates, and release-root isolation are covered by automated tests.
- Full v1.5.1 regression: **561 passed in 92.66 s**.
- Loaded-runtime E2E after HTTP restart verified live Registry availability, hot add/use/remove of a temporary customer root without another restart, unchanged PLA source Git status, and clean test-directory removal.

## 1.5.0 - 2026-09-15

### Added

- Durable Human Takeover state for Browser/Computer ownership with explicit `agent`, `human`, and `resync_required` phases.
- Stable `core.human_takeover_begin/status/resume` capabilities plus top-level compatibility tools.
- Gate/Observer enforcement that blocks model observation during manual takeover and requires successful fresh observation before AI control resumes.
- User-visible takeover/resynchronization/error states in the existing Windows Computer Use overlay; normal takeover/resync notices auto-hide after 15 seconds while the safety lock remains active.

### Changed

- Interactive ownership now survives PLA HTTP restart instead of being an implicit property of one capability call.
- Multi-provider handoffs resynchronize and release Browser/Computer independently.
- Corrupt Human Takeover state fails closed for interactive providers and is surfaced visibly to the local user.
- Both Registry and top-level compatibility resume paths require explicit `INVOKE` confirmation.

### Verified

- Human Takeover unit, real Broker-path, Gate/Observer, overlay, core Registry, and release-freeze tests pass.
- Real Win32 overlay E2E verified visible takeover notice -> 15-second auto-hide while persisted state remained `human`.
- Final loaded-runtime E2E after HTTP restart verified active-takeover observation denial, resync control denial, and trusted observation release back to `agent`.
- Full v1.5.0 regression: **554 passed in 89.82 s**.

## 1.4.2 - 2026-09-15

### Added

- Customer-oriented Windows `install.ps1` bootstrap for repository-local Python 3.11, pinned runtime dependencies, reviewed Provider setup, regression validation, and optional Secure MCP Tunnel startup.
- Customer deployment contract and secret-free Tunnel example configuration.
- `computer.activate` as a separate top-level window activation primitive that verifies Windows foreground ownership before reporting success, with a DPI-aware semantic taskbar fallback for Windows foreground-lock cases such as SearchHost.

### Changed

- Tunnel startup now accepts an explicit `PLA_TUNNEL_CONFIG` or Git-ignored `config/tunnel.local.yaml`; it no longer automatically falls back to the tracked Tunnel config.
- The tracked `config/tunnel.yaml` is now a credential-free customer template rather than a deployment-specific Tunnel identity.
- Python discovery treats missing or incompatible `py.exe` runtimes as probe misses instead of terminating the installer under strict PowerShell error handling.
- The default local workspace is now resolved relative to the active PLA repository instead of a developer-machine absolute path, while `AGENT_WORKSPACE` can still override it.
- Provider setup and the installer now evaluate nested Python/pip/npm/PowerShell subprocesses by their real exit codes, merging ordinary native stderr into stdout so diagnostic output cannot surface as a fatal `NativeCommandError` under Windows PowerShell strict error handling.
- Reviewed Node Provider specs are validated as real line-oriented package lists; the Browser Provider spec now uses actual line breaks so `@playwright/mcp` is installed during customer bootstrap.

## 1.4.1 - 2026-09-13

### Added

- User-visible Windows Computer Use activity indicator driven by the existing
  Event/Observer plane rather than the Computer Provider itself.
- The non-activating, click-through top banner distinguishes desktop observation
  from desktop control and lingers briefly after an action so local users can
  tell when PLA has been using the desktop.
- Indicator windows are filtered from Computer Provider observations so the
  user-visible self-UI does not become an Agent interaction target.

## 1.4.0 - 2026-09-13

### Added

- Reviewed Windows Computer Provider backed by provider-scoped Microsoft winapp CLI `0.5.0`.
- 17 controlled desktop capabilities covering UIA observation, semantic interaction, target-window screenshots, and restricted selector-targeted input fallbacks.
- `runtime.provider_setup` for confirmation-gated installation of already-reviewed pinned Provider dependencies through the fixed repository setup entrypoint.
- Computer screenshot integration with the Artifact Plane; caller-selected filesystem paths are not accepted.

### Changed

- `setup_providers.ps1` supports targeted `-Provider` installation and providers with both Python and Node dependency specs.
- Computer interaction is semantic-first and requires post-action observation; selector-targeted `send-input` is used internally only where application behavior requires real input.
- Literal text fallback is capped at 4096 characters and chunked; arbitrary coordinates, caller-selected input transports, system shortcuts, touch/pen, recording, and full-screen capture remain outside the public surface.
- Desktop UI observations are treated as `untrusted-ui-content` and Computer capability calls enter the existing Event Plane.

### Verified

- Real Windows Search UIA inspection found the stable `SearchTextBox` AutomationId and demonstrated why successful UIA value changes do not guarantee application business behavior.
- Controlled desktop Coding-Agent E2E passed: the GUI began `BROKEN`, PLA changed local source, post-action verification detected an ineffective UIA InvokePattern, the selector-targeted click fallback reached `VERIFIED`, and the final screenshot was captured as an Artifact.
- Event Plane records bounded Computer invocation metadata/hashes and screenshot Artifact IDs rather than raw UI content.
- Provider Doctor live probe: **8/8 healthy**.
- Final v1.4.0 regression: **513 passed in 106.80 s**; after a controlled PLA HTTP restart, Computer auto-recovered on the pinned `0.5.0` backend and Provider Doctor remained **8/8 healthy**.

## 1.3.0 - 2026-09-13

### Added

- Browser Provider backed by reviewed Playwright MCP `0.0.80` with semantic accessibility inspection and ref-based interaction.
- Independent Browser Runtime on loopback HTTP with persistent MCP session keeping browser state alive across PLA HTTP restarts.
- Browser screenshot/download/upload integration with the Artifact Plane.
- Browser runtime lifecycle/diagnostics capabilities and provider-scoped timeout/session controls.
- Provider-scoped Node installation for Playwright MCP with runtime package-version validation and no release-path npx fallback.
- Compact browser observation through `find`, plus console and bounded network metadata inspection.

### Changed

- Provider manifests support loopback-only `streamable_http`, provider-specific timeouts, public capability names, and optional persistent sessions.
- Browser uses a dedicated PLA-managed profile and treats web observations as `untrusted-web-content`.
- Raw network request detail is not exposed in v1.3 to avoid leaking Cookie/Authorization/body secrets.
- Artifact upload requires explicit confirmation.

### Verified

- Phase 0 semantic `navigate -> inspect -> type -> find -> click` E2E passed.
- Browser tab/page/ref state survived PLA HTTP restart while the independent Browser Runtime remained alive.
- Screenshot, download-to-Artifact, and Artifact-to-upload bridges passed real E2E checks.
- Coding Agent E2E passed: local frontend bug observed through Browser, source fixed, page refreshed, console returned zero errors, interaction reached `VERIFIED`, and final screenshot was captured as an Artifact.
- Final cold stop/start E2E rebuilt Elevation Broker, Lifecycle Broker, Browser Runtime, PLA HTTP, and Secure MCP Tunnel; Browser resumed from `.provider_envs/browser` with `launch_source=provider_env`.
- Provider Doctor live probe: **7/7 healthy**.
- Final v1.3.0 regression: **493 passed in 106.56 s**.

## 1.2.0 - 2026-09-13

### Added

- Global append-only Event Plane with bounded metadata/hashes, correlation and
  causation ids, cursor queries, and transaction-id correlation.
- Fail-open Observer Hook runtime with durable Hook invocation records and a
  built-in Audit Observer.
- Fail-closed Gate Hook runtime with deterministic deny-overrides policy and
  durable decision records.
- Manifest-backed External Observer plugins with isolated Python runtimes,
  bounded JSON stdio, hot-plug lifecycle controls, and no Capability-trigger API.
- Runtime Lifecycle Plane with an independent broker, durable restart requests,
  exact-current-HTTP PID verification, and stable
  `runtime.lifecycle_status/restart_http/restart_status` capabilities.
- v1.2 threat model and release-readiness documentation.

### Changed

- EventStore can filter by `transaction_id`; transaction-bound target
  Capability events now retain the real transaction id supplied internally by
  the Transaction Envelope.
- `start_all.ps1` and `stop_all.ps1` now manage the Runtime Lifecycle Broker
  in addition to HTTP, Tunnel, and the Interactive Elevation Broker.
- `restart_pla.ps1` accepts an exact expected HTTP PID and structured JSON mode
  for the Lifecycle Broker.
- Runtime governance remains behind the stable
  `capability_search / capability_describe / capability_invoke` surface.

### Verified

- Provider Doctor live probe: **6/6 healthy**, no detected pinned-version drift.
- Phase 3 Gate HTTP/Tunnel E2E passed.
- Phase 4 External Observer enable/disable/reload/remove hot-plug E2E passed
  without HTTP restart.
- Phase 5 native Runtime Lifecycle self-restart E2E passed while the Secure MCP
  Tunnel remained online.
- Consolidation Transaction/Event persistence E2E retained a committed
  transaction and transaction-correlated Event facts across an HTTP restart.
- Full cold stop/start E2E restored Elevation Broker, Lifecycle Broker, HTTP, and
  Secure MCP Tunnel, followed by a healthy 6/6 Provider Doctor live probe.
- Final v1.2.0 regression: **474 passed in 105.21 s**; main and all five isolated
  Python provider environments pass `pip check`.

## 1.1.0 - 2026-09-12

### Added

- Built-in `core.transaction_*` capability gateway over the durable Action
  Transaction Runtime.
- Transaction-gated capability policy with argument/result audit hashes and
  restart recovery.
- Interactive Elevation Broker for user-session Windows UAC mediation.
- Reviewed Software Migration provider with assessment, snapshot planning,
  registered uninstall, elevated WinGet installation, status, verification,
  and rollback-oriented orchestration.
- Reviewed Microsoft WinGet and Windows Management providers.
- Generic provider runtime support for isolated Python stdio and reviewed native
  executable stdio providers.
- Provider hot-plug control plane through `runtime.provider_status/rescan/reload/enable/disable`,
  allowing validated manifest-backed providers to be added, refreshed, hidden,
  restored, or removed without restarting PLA HTTP.
- Concurrent external provider discovery.
- Structured Git staging support for explicit non-ignored new regular files.
- Controlled release Git operations: atomic lightweight `git_tag` and confirmation-gated, non-force, atomic `git_push` with remote ref verification.
- Stable `core.git_tag` / `core.git_push` Capability Broker gateways for release actions when the ChatGPT host has cached an older top-level MCP schema.

### Changed

- High-risk provider actions can require both explicit confirmation and an
  active transaction.
- New governance capabilities are available through the stable
  `capability_search / capability_describe / capability_invoke` surface,
  reducing dependence on ChatGPT host schema refreshes.
- `start_all.ps1` / `stop_all.ps1` manage the Interactive Elevation Broker
  alongside HTTP and the Secure MCP Tunnel.
- Architecture and provider documentation now describe the current capability,
  transaction, elevation, and migration planes.

### Verified

- Real Zotero C-drive to `D:\Apps\Zotero` migration completed and committed
  with install-location and user-data integrity verification.
- Provider Doctor reports all six reviewed providers healthy with no pinned
  Python dependency drift.
- Live hot-plug E2E added a temporary read-only WinGet-backed provider, disabled
  and re-enabled it, reloaded a changed manifest, removed the manifest, and
  rescanned the provider away while the PLA HTTP PID remained unchanged.

## 1.0.0 - 2026-09-11

- First frozen v1 release of the ChatGPT-native local capability runtime.
- Stable capability broker, Artifact Plane, reviewed document providers, durable
  task runtime, controlled local execution, and Secure MCP Tunnel integration.
