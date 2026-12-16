# PLA Browser Companion UI R2 — local delivery and acceptance

The accepted runtime baseline is the portable stage-7-r3 mode engine from CoS 2.1.56, upstream commit `ebbf2ba70da9ff79e6e98af772acf7556b36f907`. The R2 presentation builder verifies the original complete inventory and only permits changes to the explicit UI allowlist. It does not alter the engine, bridge workers, recorder, native send logic, extension identity or browser permissions. Upstream notices remain bundled.

## Build inputs

- `browser_extension/cos_mode/pla_mode_ui.css` — PLA design tokens and responsive UI.
- `browser_extension/cos_mode/pla_mode_dialog.js` — trusted modal review and cancellation, native draft/focus protection.
- `browser_extension/cos_mode/restyle_mode_engine.py` — deterministic verified presentation-resource generator.
- `browser_extension/build/cos-mode-portable-stage-8-ui-r2` — 6,148 verified resources; 26 UI-only changed paths relative to stage-7-r3.
- `desktop/src-tauri/resources/mode-engine` — generated R2 staging target. The former generated R3 target is preserved at `.desktop-build/mode-engine-before-pla-ui-r2-20261130`.

The active installed resources are not changed by the generator or builder. The local unsigned candidate is deliberately isolated from `dist/desktop-v1` and is not release-publishable.

## Rebuild (PowerShell, from repository root)

```powershell
.\desktop\packaging\build.ps1 `
  -ModeEngineResource (Resolve-Path 'browser_extension\build\cos-mode-portable-stage-8-ui-r2').Path `
  -SkillLibraryWheel (Resolve-Path 'desktop\packaging\reviewed\chatgpt_skill_library-0.5.1-py3-none-any.whl').Path `
  -LocalModeCandidate -CargoJobs 2
```

Use the normal development Python executable (the embedded installed runtime is not a build Python). Do not use `-SkipAcceptance` or `-SkipRuntime`. A successful run writes `dist/desktop-local-mode-candidate/`, containing the NSIS installer, SHA256SUMS, build and mode manifests, and packaged acceptance evidence. The mode-resource staging script refuses a different previously staged resource; move only that generated resource to a new backup folder before changing versions. Never move the active installed directory as part of a build.

## Automated verification

1. `test_backend_sidecar.py --artifact <R2> --chromium`: exact mode functions, isolated real Electron sidecar, protected Chat draft, Goal/Loop mode and stop, refused premature turn, accepted durable turn. No production account or sends.
2. `test_plan_backend.py --artifact <R2> --chromium`: original planner helper fixture, review, explicit admission, cancellation.
3. R2 UI-specific checks: 390px composer, panel/popup at 320px, theme preference and native page theme, modal remaining open across layout polling, focus restored, native Enter/input protected, no native sends. Screenshots in `browser_extension/build/pla-ui-stage-8-r2-preview/`.
4. `desktop/verification/packaged_mcp.py --resources desktop/src-tauri/resources --browser`: the normal blocking packaged acceptance checks. All 22 checks passed with both the previous and the newly frozen Runtime.
5. `node browser_extension/tests/runtime_restart_e2e.cjs --ui-candidate`: copies actual R2 extension to a fresh profile, uses uniquely named temporary Native Host registrations, rejects wrong origin, receives a real isolated task receipt and switches panel theme. It disables the production mode port in the isolated copy. Both standalone and final-builder checks passed.
6. `test_public_chatgpt_layout.cjs`: separate logged-out browser; does not sign in, send a prompt, or connect to production. The public site did not expose a composer on this machine, so authenticated page acceptance remains manual.

## Manual acceptance after building

Wait for any active Goal/Plan/Loop to finish. Exit PLA Desktop cleanly. Preserve the previous installer and keep its generated R3 resource backup. Run the local NSIS installer and choose the existing PLA installation path. Start PLA Desktop. In `chrome://extensions`, reload the existing PLA Browser Companion (do not install CoS or a second PLA extension). Refresh a new, idle ChatGPT conversation. Do not reload an active workflow.

1. Desktop Runtime and mode engine are ready; the Chrome extension retains the same ID and connection. The diagnostic page must show the embedded mode engine reachable; the side panel can show the global Runtime state and a matched conversation when a tool receipt is received.
2. Mode bar must occupy a safe composer row. Check wide and narrow window, normal and expanded composer, attachments, native ChatGPT dark/light themes, PLA explicit theme and system/page preference. Native controls must remain clickable and the draft must stay unchanged on cancel. An incompatible or covered native surface must hide the companion rather than overlay native controls.
3. Start a fresh Goal conversation. Use a three-stage calculation with explicit one-stage-per-turn, and stop after final independent verification. Observe automatic follow-up, correct result, then no additional turn. Repeat with an intentionally cancelled goal; verify no start on cancel. Manual stop prevents future automatic continuation rather than aborting a currently generating native reply.
4. In a separate new conversation, Plan must preview before adding anything to the execution queue; cancel first, then confirm a small task and observe the queue. Loop must require confirmation and stop future continuation when stopped. Keep tests short and low-risk.
5. Verify the delivered installer against `SHA256SUMS.txt` before using it. After installation, run the read-only verifier below; it requires all 6,148 installed resources and the metadata to match the candidate. If the upgrade fails, stop PLA properly and reinstall the previous working R3 installer from `dist/desktop-v1`; do not erase personal configuration or runtime data.

```powershell
.\.desktop-build\venv\Scripts\python.exe .\browser_extension\cos_mode\verify_mode_ui_delivery.py --resource 'D:\PLA Desktop\resources\mode-engine'
```

Automated fixture checks and manual authenticated ChatGPT acceptance are separate. The candidate is not a signed public release.
