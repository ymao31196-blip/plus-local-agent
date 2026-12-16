# Phase 7: original CoS Plan and self-contained mode-engine candidate

Current development source build: `browser_extension/build/cos-mode-plan-stage-7-r3`.
Relocatable candidate resource: `browser_extension/build/cos-mode-portable-stage-7-r3`.
Neither artifact has been installed, published, or loaded into a production profile.

## Plan implementation boundary

The upstream pin remains CoS 2.1.56, `ebbf2ba70da9ff79e6e98af772acf7556b36f907` (MIT). The actual planner is `draftTaskPlan` → `runTaskRequest` → the original ChatGPT temporary-planner helper and the original durable `enqueueInput`/`materializeStages`/browser authorization/acknowledgement. No independent helper, stage progression, timer-to-send or alternative scheduling logic exists. PLA's adapter owns only the scoped, ephemeral user-preview request. Completed stage previews cannot admit anything without explicit confirmation; the outbox owns admitted plans.

* The existing PLA Plan button opens a preview in an already-recorded, idle, ordinary conversation with Goal/Loop off and an empty input queue. It uses the original planner prompt, retry policy, JSON validation and helper transport. A user reviews the complete plan and confirms admission. Navigating away never commits a preview. A new explicit draft in the same browser may replace an abandoned preview, not an admitted plan. Another browser cannot take over its request.
* For idle admission, the upstream first-send preparation includes the entire original request and complete plan. After exact native send acknowledgement, the original outbox materializes later stages. As PLA has no CoS `session_finish` MCP tool, the explicit `afterTurn` selection is carried to generated checkpoints; the original after-turn boundary and authorization gates remain authoritative. The integration hook removes the uninstalled tool name from the first-message instruction. A final admission fence rejects a changed or busy conversation; no tool-injection route is used for a PLA plan.
* Plan is a preview/queue operation, not a persistent Goal/Loop toggle. Pressing Plan when its queue is not empty displays pending entries and offers cancellation with explicit confirmation. It does not withdraw a message already sent. Individual stage editing and individual reorder/cancel UI are not yet implemented. Fresh chats without a canonical id and plans submitted while another turn runs are deliberately not enabled in this candidate.
* The extension continues to require one paired PLA browser origin and exact current document. CoS source changes are recorded as boundary hashes for `bridge.ts` and `session/input.ts`; the original planner, request retries, durable store, session recorder, browser ownership, and send authorizations are unchanged.

## Build

From the repository root, using new output paths if an artifact already exists:

```powershell
python browser_extension/cos_mode/stage_cos_backend.py --checkout browser_extension/build/cos-upstream-v2.1.56-delta --single browser_extension/build/cos-mode-single-stage-5-v2156 --output browser_extension/build/cos-mode-plan-stage-7-r3 --plan
python browser_extension/cos_mode/package_mode_engine.py --stage browser_extension/build/cos-mode-plan-stage-7-r3 --output browser_extension/build/cos-mode-portable-stage-7-r3
```

The portable resource contains the complete Electron 44.3.0 Windows x64 distribution, 157 installed production package directories selected from the pinned lockfile, app code, one extension, CoS source license, Electron/Chromium licenses and package notices. 6,145 hashed files, approximately 604 MB before installer compression. It has relative runtime/dependency paths and no junction or dependency on an existing CoS installation. Missing platform-specific optional packages are explicitly recorded, not downloaded. The archived original source and hash provenance remain in the separate source build. This is not a minimal-size runtime; dependencies from unused upstream modules are retained for reproducibility. The optional MCP code-mode module still emits the known inactive `import.meta` CJS warning.

The installer build now accepts an explicit candidate option:

```powershell
.\desktop\packaging\build.ps1 -ModeEngineResource (Resolve-Path browser_extension/build/cos-mode-portable-stage-7-r3).Path
```

The source wheel is built with the locked desktop build virtual environment,
including `setuptools==79.0.1`, rather than the ambient Python. To reuse the
identical reviewed wheel instead of rebuilding it, pass
`-SkillLibraryWheel (Resolve-Path desktop/packaging/reviewed/chatgpt_skill_library-0.5.1-py3-none-any.whl).Path`.

No full Tauri installer build/install has been performed in this phase. This flag packages the verified resource under `resources/mode-engine`. The desktop Manager selects that bundled portable resource; if absent, the existing default build remains mode-engine disabled. The packaging helper verifies both source and copied file inventory and hashes, refuses overlapping paths or an unexpected preexisting generated directory, and does not silently replace an earlier artifact. A previously staged candidate must be explicitly selected or moved out of the generated resources before a normal build. Do not use `-SkipRuntime` with the candidate. This option does not itself load or install the single browser extension.

## Acceptance commands

```powershell
$env:PYTHONPATH=(Resolve-Path src).Path
python desktop/packaging/prepare_mode_engine_resource.py --source browser_extension/build/cos-mode-portable-stage-7-r3 --output browser_extension/build/pla-mode-resource-fixture-7-r3/mode-engine
$artifact='browser_extension/build/pla-mode-resource-fixture-7-r3/mode-engine'
python browser_extension/cos_mode/test_plan_backend.py --artifact $artifact
python browser_extension/cos_mode/test_plan_backend.py --artifact $artifact --chromium
python browser_extension/cos_mode/test_backend_sidecar.py --artifact $artifact
python browser_extension/cos_mode/test_backend_sidecar.py --artifact $artifact --chromium
python -m pytest tests/test_desktop_mode_engine.py tests/test_desktop_management.py tests/test_desktop_lifecycle_supervisor.py -q
```

The actual isolated Electron planner, temporary helper fixtures and original outbox confirmed correct plan review/admission, full first message, exact browser claims, completion-gated checkpoint release, restart persistence, cross-chat/browser rejection, duplicate admission protection and cancellation. Additional negative tests confirmed that invalid stages, cancelled previews, active Goal and busy turns do not admit plans. The actual Chromium control fixture confirmed the single extension's Plan preview/confirm/cancel transport. The r2 portable resource was copied to a different directory using the installer resource helper, and all four real-process/browser fixture runs (Plan and Goal/Loop) succeeded against that independent copy. The r3 resource changes only the diagnostic `extension/panel.html` wording: the SHA-256 inventories of all other 6,144 files are identical. All 30 selected desktop tests passed. The UI tests deliberately disable the real page recorder in their synthetic fixture, and helper answers/events are synthetic. No actual logged-in ChatGPT sends occurred. Real native message delivery, full installer creation, final release cutover and removal of old mode code remain gated on live acceptance.
