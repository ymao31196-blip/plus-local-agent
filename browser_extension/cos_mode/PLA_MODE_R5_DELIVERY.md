# PLA R5 delivery convergence — 2026-11-30

## Current final preflight and manual acceptance entry — supersedes all older build commands

Guard V3 remains the selected resource, unchanged (manifest
`0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802`).
No candidate iteration or repeated mode acceptance suite was run.

- The shared R4 generated resource and installed R4 still report the same
  `b9ed4301692002148065ad3d13334429db4dcf125971f2a1dfbd4a32bf789a14` manifest.
  Production Desktop PID 16160 and Mode Engine PID 16252 continued running.
  Shared Git HEAD remained `a5c70a6` with parallel uncommitted work.
- `build.ps1 -IsolatedModeWorkspace` invokes
  `desktop/packaging/prepare_r5_build_workspace.py` to capture the current
  relevant tracked and untracked source, including the parallel window's
  current source, into a fresh `.desktop-build/r5-ws/<unique-id>`.
  The copy rejects source additions/deletions/edits during capture, excludes
  generated resources, dependency environments, local configuration and
  credentials, pins the reviewed wheel, and preserves source hashes. It does
  not use a Git worktree/commit, move R4, or overwrite another build. Normal
  builds retain their previous behavior.
- Actual source-only preflight PASS in
  `.desktop-build/r5-ws/066cf56258d4`: R5 manifest pin, pair protocol 16,
  Finish state 1, receipt gate 1, shared extension source lineage, pinned
  Tauri CLI and wheel. Both private Mode Engine staging and Cargo target
  paths were printed. No generated or excluded runtime assets were copied.
  The existing full resource verifier runs only in the later actual build /
  actual Engine startup; the preflight did not repeat the complete inventory
  verification. PowerShell parser and scoped diff check passed.
- At authorized build time the same wrapper captures fresh source, copies only
  named download caches (checked by existing archive hashes), and runs the
  same Desktop build pipeline within the private tree. Cargo target, npm
  dependencies, frozen Runtime, resources, logs, NSIS output and dist are
  private. The packaged bridge test receives a newly frozen Native Host from
  the captured source and a privately copied locked Playwright installation,
  not the shared stale host. Full pair verification and mandatory packaging
  acceptance gates are retained. The actual build and installation have not
  been executed, so their success is not yet established.
- Actual separate headed Chrome launched using
  `launch_r5_isolated_live.py` + `launch_r5_isolated_live.cjs`, label
  `r5-account-v3-live`, test browser root PID 14404, isolated Electron PID
  1284, loopback port 61660 (production Mode Engine remained on 48765).
  Actual Extensions.loadUnpacked returned the expected ID; the actual panel
  read authenticated mode settings through its MV3 worker and isolated engine,
  verified default app=none, and nativeMessaging was disabled. No model
  catalogue fixture, settings writes, ChatGPT messages or native app calls
  were used. The window is awaiting manual login. The launcher owns only its
  private browser and engine; close all of that profile's windows to stop
  the isolated child. No existing profile was opened.
- Read-only local process/listener inspection found production Runtime and
  Native Host, the isolated Mode Engine and normal CoS, but no verified
  independent authenticated R5 PLA Runtime/native app endpoint. Do not
  choose the real PLA app or enable Native Messaging in the mode-only
  browser; native tool attribution, PLA app ID and actual Finish receipt
  remain blocked until an independently authenticated runtime/app or
  authorized installed acceptance exists.

### Commands

From the repository root (no R4 resource move):

```powershell
$r = (Resolve-Path 'browser_extension/build/cos-mode-r5-delivery-guard-v3').Path
$pin = '0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802'
$wheel = (Resolve-Path 'desktop/packaging/reviewed/chatgpt_skill_library-0.5.1-py3-none-any.whl').Path
.\desktop\packaging\build.ps1 -IsolatedModeWorkspace -ModePreflightOnly -ModeEngineResource $r -ExpectedModeManifestSha256 $pin -LocalModeCandidate -LocalCandidateLabel mode-r5-guard-v3 -SkillLibraryWheel $wheel
# ONLY after authorizing the actual local build:
.\desktop\packaging\build.ps1 -IsolatedModeWorkspace -ModeEngineResource $r -ExpectedModeManifestSha256 $pin -LocalModeCandidate -LocalCandidateLabel mode-r5-guard-v3 -CargoJobs 2 -SkillLibraryWheel $wheel
```

Each invocation prints its own private workspace; the authorized build
installer appears under that workspace's
`dist/desktop-local-mode-r5-guard-v3/PLA.Desktop_1.3.0_x64-setup.exe`.
Review the exact source-snapshot file and blocking acceptance logs; this is
local unsigned nonpublishable output. For subsequent separately authorized
Native Host upgrade, use the same private build workspace's
`browser_extension/install.ps1` (it consumes
`browser_extension/dist/native/pla-browser-host` built in that workspace)
with the actual installed Runtime path and existing approved data root/port.
Disable the old extension and allow the host to release before upgrading;
preserve prior installer, native host/config, and consistent data backup.
Do not load the legacy extension path printed by that script; load/reload
the installed R5 `resources/mode-engine/extension` only. Do not overwrite
the shared developer `browser_extension/dist`.

Use the already opened isolated browser to manually sign in, open only new
disposable conversations, and explicitly activate test modes. If it has
closed, launch a new profile using an unused label:

```powershell
python browser_extension/cos_mode/launch_r5_isolated_live.py --candidate $r --manifest-sha256 $pin --label r5-account-v3-live-2 --launch
```

Real account observations and actual native receipt acceptance are still
pending. Follow the real acceptance criteria and R4 rollback instructions
below; the older move-R4 build commands are historical and must not be used.

---

## Previous guarded R5 candidate convergence — historical evidence

Selected development-only paired resource:
`browser_extension/build/cos-mode-r5-delivery-guard-v3`.
Manifest SHA-256: `0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802`.
6,150 inventoried files, `pla-ui-5`, bridge 16, Finish state 1, Finish receipt gate 1.
Parent: verified `cos-mode-r5-integrated-v2` with manifest
`c165fd04f91b7b3abd4e14e336ca97d3c8948af2f8fb50d462b0516359eb9de8`.
The parent is retained unchanged.

### Actual new integration and acceptance evidence

- `stage_mode_delivery_guard_r5.py` applies only three browser-script changes to v2, checks the exact resource delta and shared-source hashes before and after staging, and preserves the engine and every other inventoried file byte-for-byte. It retains the original CoS `humanReply()` and prior model/round/app/Plan logic without recompilation. No shared ownership, Runtime, Broker, Task Store, or legacy extension entry was edited.
- A verified exact-turn native widget handshake in flight now defers Finish confirmation. The worker requests the fresh verdict in the original document **after** discovery and pairing, again on authentication retry. The stale input ACK's evidence is not trusted; navigation or a not-ready source rejects the confirmation without forwarding. Old page ACK cleanup cannot clear a new page's busy flag. This covers observed, live challenges within the existing receipt validity window; an unobserved, invalidated, or expired challenge is not proof of a clean run. The earlier durable unresolved-evidence ledger remains the engine-side safety boundary.
- `test_mode_finish_r5.py --receipt-gate-only`: PASS with actual portable Electron and exact extracted delivered adapter/content/worker code, a synthetic native receipt and controlled asynchronous transport. Pending challenge denied before network; late blocked report propagated after discovery; wrong owner/document and auth retry fenced; normal confirmed continuation unchanged; stale-page completion cannot clear new busy flag. Actual authenticated /goal/ack returned 409, actual draft held, pending turn remained, zero confirmed sends, other conversation empty. This is not signed-in Chrome or actual model output. The unchanged engine and other unchanged files inherit the prior isolated evidence below.
- The packaging script now has `-ModePreflightOnly`, `-ExpectedModeManifestSha256`, receipt-gate requirement, early refusal of incompatible generated resources, a new blocking late-receipt integration check, final exact pair/source verification immediately before Tauri, and corresponding release logs/protocol metadata. Its PowerShell syntax and own Git diff check passed; the global Git diff check presently reports unrelated trailing whitespace in `desktop/ui/index.html` and `tests/test_release_freeze.py`. Do not clean those parallel changes.
- Actual current HEAD is `a5c70a6` with substantial parallel uncommitted work. Current candidate complete inventory and current ten shared source + Finish parser snapshot passed. Reviewed skill library wheel hash is `cbaaaeb1cf5146198a386990b7ec895e36abbd92b61a18f2dc0b5649d84333d1`; Tauri package and lock both request 2.12.2. An actual invocation of the read-only packaging preflight verified the candidate but correctly stopped at the generated R4 directory; nothing was overwritten, no build started.
- Current generated resource `desktop/src-tauri/resources/mode-engine` **and actual installed** `D:\PLA Desktop\resources\mode-engine` are R4 with manifest SHA-256 `b9ed4301692002148065ad3d13334429db4dcf125971f2a1dfbd4a32bf789a14`. The retained R4 installer directory `dist/desktop-local-mode-candidate-ui-r4` reports the same resource hash; the existing installer itself matched SHA256SUMS, `a3659e17b206162b2374095d76f78ffde50f12233981c444b311614251005268`. Production Desktop and Mode Engine remain running untouched. This is not an R5 installed verification.

### Non-production real-account acceptance preparation

Existing Chrome is the normal user's browser; no verified dedicated logged-in R5 browser is active. Historical CoS Stage5 acceptance profile and launcher target a different pair and must not be reused. No account profile/cookies were read, no normal ChatGPT windows were navigated, and no production native tools invoked.

A separate opt-in manual launcher is available. Its read-only preflight and disposable extension copy checks passed (isolated-only port, native permission removed, no browser profile created). Read-only preflight:

```powershell
$r = (Resolve-Path 'browser_extension/build/cos-mode-r5-delivery-guard-v3').Path
$pin = '0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802'
python browser_extension/cos_mode/launch_r5_isolated_live.py --candidate $r --manifest-sha256 $pin --label r5-account-v3
```

After explicitly electing to start the manual account window, append `--launch` to that command, using an unused label. It creates a fresh profile and private Engine data under `%LOCALAPPDATA%\PLA-R5-Isolated-Acceptance\<label>`, uses an ephemeral loopback port and a disposable copy of the extension, disables Native Messaging and replaces the production Native Host name. It does not open an existing profile or automatically sign in, navigate ChatGPT, submit a prompt, install an app or enable a mode. Manually sign in inside this isolated window, use NEW disposable chats only, turn on modes explicitly, stop modes and close all test windows when done. The launcher stops only its owned child. Its actual account/browser launch has not been executed in this convergence. Do not select/invoke the real PLA app in this mode-only harness: it cannot prove real native PLA receipt or account app identity, and invoking that app could route to production. For those checks use an independently isolated authenticated test PLA app + Runtime/Native Host, or authorized full installed acceptance. Do not distribute the private test profile. A fresh label is required for each launch; live engine restart with retained profile is not covered by this harness.

### Authorized-later unified build, install and rollback

Before build, coordinate the other developer and freeze shared packaging/source edits. The preflight currently stops due to R4; only after agreement preserve generated R4 outside the bundling resources. No action below is required for code review, and none of the move/build/install commands were executed here.

```powershell
$root = (Get-Location).Path # repository root D:\AI_Tools\plus-local-agent
$r = (Resolve-Path 'browser_extension/build/cos-mode-r5-delivery-guard-v3').Path
$pin = '0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802'
$wheel = (Resolve-Path 'desktop/packaging/reviewed/chatgpt_skill_library-0.5.1-py3-none-any.whl').Path
$old = Join-Path $root 'desktop\src-tauri\resources\mode-engine'
$backup = Join-Path $root 'browser_extension\build\desktop-resource-r4-preserved-20261130'
if (Test-Path -LiteralPath $backup) { throw 'Backup target exists; choose a fresh name' }
if ((Get-FileHash -LiteralPath (Join-Path $old 'PLA_COS_BACKEND_STAGE.json')).Hash -ne 'B9ED4301692002148065AD3D13334429DB4DCF125971F2A1DFBD4A32BF789A14') { throw 'Shared generated resource changed; review first' }
# ONLY after coordinating the shared workspace:
Move-Item -LiteralPath $old -Destination $backup
.\desktop\packaging\build.ps1 -ModePreflightOnly -ModeEngineResource $r -ExpectedModeManifestSha256 $pin -LocalModeCandidate -LocalCandidateLabel mode-r5-guard-v3 -SkillLibraryWheel $wheel
# ONLY once authorized for formal local build and preflight PASS:
.\desktop\packaging\build.ps1 -ModeEngineResource $r -ExpectedModeManifestSha256 $pin -LocalModeCandidate -LocalCandidateLabel mode-r5-guard-v3 -CargoJobs 2 -SkillLibraryWheel $wheel
```

Do not use skip flags. Expected output `dist/desktop-local-mode-r5-guard-v3/PLA.Desktop_1.3.0_x64-setup.exe` if the version remains 1.3.0. Check installer hash against SHA256SUMS, the R5 manifest pin and protocol markers, all seven packaged R5 logs and packaged MCP/native bridge acceptance. The build is local unsigned and not publishable. If any source drift or concurrent generated resource change occurs, stop, retain artifacts, reconcile diffs. Never copy the legacy standalone extension over the embedded resource.

Before approved installation, complete or safely pause all active automatic work, record active conversations and ambiguous receipts; preserve current installer, installed resource pair, and a coordinated consistent backup of actual Desktop data (default local app-data directory for `io.pla.desktop`, or explicitly configured `--data-dir`). Record current extension ID/path. Do not snapshot live mutable stores for rollback as if consistent. After approved clean shutdown and installation, verify the exact installed pair:

```powershell
python browser_extension/cos_mode/verify_mode_ui_delivery.py --resource 'D:\PLA Desktop\resources\mode-engine' --expected $r
```

Use actual selected install directory if changed. With the same existing extension ID `idkmjhpfmbbhkopfhijahbigpdbfacea`, reload/load only the installed pair's `extension` from chrome://extensions, not an additional standalone scheduler. Verify bridge 16, settings, one driver, native host pairing, safe restart and actual page acceptance. If failed, stop trial modes, preserve failure evidence and uncertain-send debt, coordinate shutdown, reinstall the known prior matching R4 installer from `dist/desktop-local-mode-candidate-ui-r4/PLA.Desktop_1.3.0_x64-setup.exe`, verify its prior manifest hash, reload its matching extension with same ID. Restore data only from an authorized consistent backup after reconciling send/receipt history; never blindly replay previous messages or replace active task stores. The generated resource backup is for workspace restoration only, not hot production rollback.

**Real acceptance criteria** (not executed): two separate windows with disposable signed-in chats; native light/dark appearance, no duplicated gray mode block, tool activity priority during thinking/output/native tools, retained recent activity, right same-page disclosure and left explicit extension action, no cross-window leakage; all four configured prompts and helper model/effort proven in actual helper selection and request, saved/reloaded; default no app chip, optional only genuinely account-verified PLA chip (never CoS); one-success Goal/Loop budget with exactly one actual new user message, pause not complete, increase budget and resume; Plan preview/admission stage cap and restart recovery; independent Finish review and one sender, exact original-doc confirmation, blocked/late receipt hold, no duplicate/ambiguous send, real tool attribution. Do not count an attempt without a confirmed browser send receipt or assume unavailable model/receipts were used. Record concrete screenshots/observations with sensitive material redacted. Formal build/install and real signed-in acceptance remain pending.

---

## Historical integrated v2 candidate — previous evidence, not current build command

Selected **development-only** portable pair: `browser_extension/build/cos-mode-r5-integrated-v2`.
Manifest SHA-256: `c165fd04f91b7b3abd4e14e336ca97d3c8948af2f8fb50d462b0516359eb9de8`.
6,150 exact inventoried files, `ui_revision=pla-ui-5`, `r5_pair_protocol=16`, `r5_finish_state_version=1`.
The previous delivery and intermediate integration candidate are retained, not selected.

### Integration completed

- `stage_mode_integration_r5.py` reconstructs the exact prior R5 source from its verified development lineage, then applies only the Finish/pairing delta. It refuses drift of the ten shared presentation inputs or the shared Finish receipt parser, verifies the complete resource, and checks that original `humanReply()` and all source following it are unchanged. Only the engine, background/content scripts, manifest, monitor and new pure parser change relative to the prior portable delivery. The latter contains no legacy scheduler.
- The Desktop packaging entry now has an additive R5 preflight and acceptance/log dispatch. It requires explicit `-ModeEngineResource`, `-LocalModeCandidate`, protocol 16 and Finish state v1; verifies the exact resource and current shared source before building; retains the existing packaged MCP/native bridge checks and the other window's `LocalCandidateLabel` implementation. No generated Desktop resources or installer have been changed.
- The embedded Mode Engine and extension use bridge protocol 16, rejecting protocol 15 on pairing and authenticated routes (settings, Plan, drafts and claims). Chrome's extension ID and PLA Native Host protocol remain unchanged. The legacy standalone browser extension build is still a separate path: do not load its `dist/extension` with this engine. The packaged pair contains the sole extension to load. Do not run the independent legacy workflow scheduler in parallel or copy its entry onto the packaged extension.
- Independent Finish review is now an actual second helper request inside the existing Goal draft, using the configured real helper model/effort. First stop is not completion. A second continue runs through the existing single Goal sender, admission and receipt budget; a second stop waits for original owner/token/current turn, idle and no queued user input before completing without a send. A stale owner, blocked/failed/unverified or multiple Finish notices, transport failure or explicit hold policy does not complete. The uninstalled upstream session-finish tool driver is explicitly disabled; upstream Finish-only remains a read-only state and Plan checkpoints are not Finish.
- The Native Host's accepted widget receipt now carries only the exact bounded legacy Finish notice; ordinary status never returns it. The parser is used in the extension and engine, with no legacy ownership mechanism added. Positive notes for an exact turn survive restart in a mode-local durable evidence ledger; missing receipts are not proof that no tools ran. A damaged ledger prevents startup; the fixed 4,096-entry bound refuses new evidence rather than evicting unresolved evidence. This ledger owns no task, conversation or send authority.
- Finish review, awaiting original document and held states appear in the merged white activity strip, with native tool activity priority. Existing Goal/Plan/Loop/settings/app association behavior is retained.

### Latest isolated evidence

- `test_mode_finish_r5.py`: PASS on exact selected portable Electron engine. Protocol-15 pairing/settings/claim denied; separate helper claims observed with selected model and low effort; first stop + second continue yielded one budgeted continuation; first stop + second stop stayed awaiting owner; wrong tab denied; late blocked receipt held with no send; restart without the browser evidence cache retained the same hold; clean independent approval completed after owner confirmation with zero rounds; other conversations remained independent. Synthetic messages, model catalogue and send receipts.
- `test_mode_finish_r5_receipt.cjs`: PASS exact packaged native monitor/parser and source-document check with synthetic native port; widget-only notice accepted, wrong tool/malformed report omitted, ordinary summary does not leak report, navigation denies receipt.
- `test_mode_status_r5.cjs`: PASS new real extracted Finish stages and native activity priority, plus existing synthetic DOM assertions with no actual sends. Exact extension inventory equality between the tested intermediate resource and selected v2 verified.
- `test_mode_delivery_r5.py`: PASS selected pair through real disposable Chrome panel -> worker -> isolated Electron; settings save/reload/non-panel refusal, durable Plan admission/restart and separate conversation. This re-ran only because the new protocol changes the entire bridge admission path.
- Mainline PowerShell parser and `git diff --check` passed. Selected manifest verification with `--check-shared-source` passed. The known esbuild CJS import.meta warning remains; isolated engine startup worked.
- `test_mode_delivery_r5_helpers.py`: PASS selected protocol-16 pair with explicit Goal/Loop prompts and observed model/effort in actual helper claims; wrong round protocol denied and confirmed continuation budgets independent.
- `test_mode_finish_r5.py --fallback-only`: PASS malformed second helper result holds the pending source turn without sending, retiring the debt or marking completion.

### Remaining approved-by-user-later work

Mainline source integration is via the explicit paired resource selection. Runtime, Broker, Task Store, existing ownership, Native Host and shared extension entry files were not overwritten. Other developer source is still dirty/uncommitted. Formal packaged runtime and native host acceptance, installer build/install, production restart and signed-in account/page acceptance remain unexecuted.

When authorized, from the repository root, use a fresh build label and empty generated Desktop mode-engine target (coordinate any existing target; do not delete it):

```powershell
$r = (Resolve-Path 'browser_extension/build/cos-mode-r5-integrated-v2').Path
python browser_extension/cos_mode/verify_mode_ui_delivery.py --resource $r --expected $r --check-shared-source
.\desktop\packaging\build.ps1 -ModeEngineResource $r -LocalModeCandidate -LocalCandidateLabel mode-r5-integrated -CargoJobs 2 -SkillLibraryWheel (Resolve-Path 'desktop/packaging/reviewed/chatgpt_skill_library-0.5.1-py3-none-any.whl').Path
```

The build must verify the current reviewed skill library input, package the complete pair, and pass all R5, packaged MCP and isolated native bridge gates. Do not use skip flags. After approval and coordination, pause ongoing automatic work, preserve prior installer/data, install and reload the same PLA extension ID from the installed resource's `extension`. Verify installed manifest against the exact selected candidate. On the signed-in page, observe real model/effort selection, actual app identity, native widget receipt attribution, tool-to-mode switching, recent activity retention, same-page details, cross-window isolation, real sends and budget recovery, Finish independent review and original-page confirmation. Do not declare actual logged-in acceptance based on a fixture or smoke test.

---

## Historical R5 delivery evidence (previous resource and build proposal)

The material below is preserved for its prior test evidence, not as the current build command or integration status.

## Selected resource (development only)

`browser_extension/build/cos-mode-r5-delivery-final` is the complete paired portable candidate, not an installer. `ui_revision=pla-ui-5`, upstream CoS 2.1.56 at `ebbf2ba70da9ff79e6e98af772acf7556b36f907`, 6,149 manifest-inventoried files. Manifest SHA-256: `c7ea608b3f831574225f8989acc13784f0cf7d249ea2f6daff51e07d943c9c3d`.

The prior `cos-mode-r5-dev-final` and `cos-mode-r5-delivery-candidate` remain intact. R5 source changes are anchored in the stage generators; `stage_mode_delivery_r5.py` checks the source/extension inventories and allowed deltas, preserves original `humanReply()` and the original source following it, verifies all R4 portable files, produces the new engine with the original pinned dependencies, and publishes only a new verified directory. Final changed files relative to R4: `app/engine.cjs`, `extension/background.js`, `content.js`, `mode_view.js`, `panel.css`, `panel.html`, `pla-mode-settings.js`, `pla-view.js`, and `usage.js` (all extension paths relative to `extension/`). No unrelated runtime packages, extension ID, permissions, or Native Host identity changed.

New delivery fixes: read-only durable Plan queue projection carried by `/activity`; Plan limit rechecked at admission; the actual extension settings document (side panel or its own extension tab) can save configuration while all other senders are denied; Plan/Finish projection claims only the actual old stage kind to avoid duplicate gray panels. A Plan checkpoint is not itself a Finish verdict. Genuine upstream Finish-only state can be shown, but the separate legacy PLA finish-review driver/tool is not ported into the embedded CoS engine. Do not label absence of a plan queue as completion.

## Evidence

Existing R5 tests in `PLA_MODE_R5_DEV.md` remain evidence for ordinary Goal, stale setting refusal, invalid catalogue values, max rounds with successful receipts, duplicate/uncertain ACK, increased budget, tool history and exact PLA app identity. These native-send receipts and model catalogues were synthetic, not the user's actual account.

New integration tests this turn:

- `test_mode_delivery_r5.py` on `cos-mode-r5-delivery-candidate`: actual `prepare_mode_engine_resource.prepare` copied and verified the complete resource into a disposable Desktop resources path; `ModeEngineProcess(require_portable=True,port=0)` started the real Electron engine. Exact actual Chrome settings page and service worker read and saved every field, reloaded the document, and refused a non-panel request. The test changed only the fixture's port, browser ID, native host and content-script/host scope to prevent production access. A three-stage preview could not enter the queue after reducing the limit to two. A valid plan remained scoped to A after an actual isolated engine restart; B had no plan. Actual planner claim included the custom prompt, selected model and effort.
- `test_mode_delivery_r5_helpers.py` on `cos-mode-r5-delivery-final`: explicit Goal and Loop helper claims contained the corresponding configured prompts and exact synthetic account-observed model/effort; old round protocol rejected; both modes independently reached a one-confirmed-receipt cap and paused.
- `test_mode_status_r5.cjs` on the final resource: existing R5 UI assertions plus persistent Plan and Finish-only projection, native tool priority and old native wait card ownership; original source excerpts in an offline synthetic DOM, no sends.
- Manifest comparison confirmed that first delivery candidate and final delivery have identical complete inventory except `extension/content.js` and `extension/pla-view.js` (projection fix). The engine, settings panel and service worker whose full transport was tested are exactly byte-identical. Final portable verification PASS (6,149 files).
- Original esbuild CJS `import.meta` warning reproduced; the existing `__filename` branch was retained, with isolated engine startup and shutdown passing. Not a claim of bundled runtime/native host acceptance.

## Shared-worktree and unified build gate

At source convergence, all ten shared presentation inputs in `cos-mode-view-stage-2-final/PLA_COS_VIEW_STAGE.json` matched current `browser_extension/extension` byte-for-byte. This proves zero *new* drift of these retained presentation inputs, not equivalence of the two automation implementations. The legacy `workflow_hub.js`, `window_workflow.js`, `judge_protocol.js`, `browser_modes.py` and `browser_finish.py` contain distinct ownership/Finish review behavior. The embedded resource intentionally excludes the legacy scheduler. Do not stack the two drivers or copy R5 `content.js` / `background.js` over the shared extension. Runtime/Broker/Task Store/ownership are untouched.

The shared `desktop/packaging/build.ps1` changed during this turn (new `LocalCandidateLabel` and output selection). Do not overwrite it. Existing parameter `-ModeEngineResource` and the actual existing prepare/verify functions already accept this complete candidate. Before running a unified installer build, the owner of the shared packaging file should add the R5 acceptance branch next to `pla-ui-4` at the `candidateModeMetadata.ui_revision` dispatch, and log copies next to the later `modeMetadata.ui_revision` dispatch. Exact suggested additive branch:

```powershell
} elseif ($candidateModeMetadata.ui_revision -eq "pla-ui-5") {
    Invoke-LoggedNative "Packaged R5 mode status acceptance" {
        & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_status_r5.cjs") (Join-Path $resources "mode-engine") 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "packaged-r5-status.log") -Encoding utf8 -ErrorAction Stop
    }
    Invoke-LoggedNative "Packaged R5 mode configuration and portable engine acceptance" {
        & $Python (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_delivery_r5.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "packaged-r5-config.log") -Encoding utf8 -ErrorAction Stop
    }
    Invoke-LoggedNative "Packaged R5 helper acceptance" {
        & $Python (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_delivery_r5_helpers.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "packaged-r5-helpers.log") -Encoding utf8 -ErrorAction Stop
    }
```

Copy these three logs to the local candidate release directory at the later R5 dispatch. Preserve the existing `packaged_mcp.py --browser` and isolated `runtime_restart_e2e.cjs --ui-candidate` blocking checks. The current mainline `build.ps1` does not yet dispatch R5-specific tests and must not be represented as fully merged. Require a decision on ownership/legacy Finish compatibility before a replacement install. No shared build, Desktop resources, installer, or production processes modified during this convergence.

## Later approved unified build and acceptance

From the repository root, on confirmation the parallel changes are frozen:

```powershell
$r = (Resolve-Path 'browser_extension/build/cos-mode-r5-delivery-final').Path
python browser_extension/cos_mode/verify_mode_ui_delivery.py --resource $r --expected $r --check-shared-source
# If this fails, reconcile the listed changed inputs; never bypass the check.
# After the R5 build-gate branch is added and reviewed, use an empty generated
# Desktop mode-engine target. The existing staging script rejects a different
# target; preserve it outside the generated resources only after coordination.
.\desktop\packaging\build.ps1 -ModeEngineResource $r -LocalModeCandidate -LocalCandidateLabel mode-r5 -CargoJobs 2 `
  -SkillLibraryWheel (Resolve-Path 'desktop/packaging/reviewed/chatgpt_skill_library-0.5.1-py3-none-any.whl').Path
```

Use a fresh label if it exists. Do not pass `-SkipRuntime` or `-SkipAcceptance`. Build outputs are local and not publishable. Check installer hash against newly generated SHA256SUMS and all reported blocking acceptance results. Do not install while automatic work is active. Preserve the prior installer and personal data; coordinate clean shutdown of production only when authorized, install the complete pair, reload the existing PLA extension with the same ID (not another extension), then run:

```powershell
python browser_extension/cos_mode/verify_mode_ui_delivery.py --resource '<actual installed resources>/mode-engine' --expected $r
```

Signed-in manual acceptance: two distinct disposable ordinary ChatGPT conversations in separate windows, no active developer sessions. Verify native light/dark UI, native composer/draft/attachment preservation, tool progression and retained records, right disclosure vs left panel action; actual Goal, explicit Goal, Loop, Plan status and Finish only when genuinely available. Change each prompt/model/effort; confirm actual assistant helper model picker and reasoning selection, not merely saved labels. If unavailable, verify upstream fallback is clear, never claim the configured model was used. Cap both loops at one, observe exact new user message, no duplicate send, paused rather than done; increase to two and verify same budget resumes. Test default no app chip and optional exact PLA app chip with confirmed account app identity only; ensure no CoS chip in automatic continuations. Confirm Plan review then admission and stage cap, queue/restart recovery, cancel before admission, and cross-window isolation. If an acknowledgement is ambiguous, inspect before explicitly starting a new activation; never retry a potentially delivered message. Keep `humanReply()` original behavior. Stop all trial modes and record the actual evidence. Until these steps run, real account acceptance and installed upgrade remain pending.
