# Phase 5: single PLA extension (development only)

**Historical stage.** The current single-extension artifact and independent
PLA-owned backend are described in `BACKEND_INTEGRATION.md`. The phase 5 artifact
below still targets the original installed CoS backend; do not use it for phase 6.

The phase 4 peer transport was a migration fixture, not the intended product.
The new artifact merges the pinned original CoS extension and the retained
PLA presentation/monitor into one MV3 package with the original PLA key. It
does not install itself or require the separately installed CoS extension.

Build from the verified phase 4 source and phase 2 presentation stages:

```powershell
python browser_extension/cos_mode/stage_cos_single.py --source browser_extension/build/cos-mode-stage-4-upstream --view browser_extension/build/cos-mode-view-stage-2-final --output browser_extension/build/cos-mode-single-stage-5-v2156
```

Use a new output path if the existing development build is present. Load only
the `extension` subdirectory, not the parent and not the former two separate
directories. Do not run simultaneous CoS recorders against one conversation.
This is a development artifact; the currently installed PLA and CoS files are
untouched. The old dual-extension launcher/procedure is superseded.

## Integration boundaries

- One physical extension / one MV3 service worker. PLA native messaging and
  the side panel retain the exact PLA extension identity. CoS uses its original
  HTTP bridge, native control functions and sole recorder. Messages with `op`
  belong to the PLA monitor; messages with `type` belong to CoS. Mixed messages
  are ignored. No peer ID or opt-in transport exists in this package.
- The static and recovery injection sequences load the same dependencies.
  The direct mode port retires with its CoS recorder. It denies stale routes,
  temporary/ambiguous routes, disconnected or blocked sessions, and untrusted
  mode/control events. PLA's original mode engine/judge/hub are not loaded.
- The upstream recorder expects its version in the manifest, so the development
  artifact uses 2.1.56 with a distinct display name. It adds `scripting` and
  `tabGroups` and restricts host access to upstream ChatGPT / loopback routes.
  No arbitrary-host access, cookie permission, session transfer, or unrelated
  CoS browser-control backend is enabled. No actual credentials are copied.
- The old native CoS safety/diagnostic controls remain during verification.
  Native transcript overwrite starts off when preferences are absent. Further
  UI removal must not remove native stop or recovery functionality.

## Tests

```powershell
$env:PLA_COS_SINGLE=(Resolve-Path browser_extension/build/cos-mode-single-stage-5-v2156).Path
node browser_extension/cos_mode/test_single_smoke.cjs
powershell.exe -NoProfile -File browser_extension/cos_mode/run_peer_backend.ps1 -Checkout browser_extension/build/cos-upstream-v2.1.56-delta -SourceStage browser_extension/build/cos-mode-stage-4-upstream -PeerStage browser_extension/build/cos-mode-single-stage-5-v2156 -Single
```

The first test uses the full original recorder and merged worker in a real
Chromium browser with synthetic pages and a refusing isolated HTTP listener.
It checks one PLA entry after reload, recorder ping, offline denial, helper
exclusion and the monitor reply, with zero native sends. The second uses the
real pinned backend in ephemeral isolated test stores with deterministic model
response and the exact CoS UI-control/durable pickup functions on a synthetic
page. It checks Goal, Loop, objective and Off persistence plus cross-chat
isolation and the provisional 409 / durable 200 distinction. Neither test
uses the production native host, credentials or logged-in browser.

## Remaining integration

The installed CoS desktop bridge is still required for this development build.
The next source-integration phase must inventory the upstream backend dependency
graph (goal, session/input/store/finish, bridge, config, safeStorage, model and
planner providers), establish a PLA-owned runtime/lifecycle and isolated stores,
and bring the actual backend in without creating a second scheduler or copying
secrets. Plan still requires the genuine planner/queue path, not a new imitation.
Complete actual logged-in acceptance only after the intended desktop runtime
and permissions are reviewed. This stage is not a claim of live goal completion.
