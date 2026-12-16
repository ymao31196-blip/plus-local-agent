# CoS mode-engine replacement — source baseline

## Direction

**Current stage: phase 7.** See `PLAN_AND_PACKAGE.md` for the original planner,
independent PLA-owned backend and portable single-extension candidate, all
pinned to CoS 2.1.56.
Earlier stages below are retained as migration history.

The existing PLA browser UI and PLA execution runtime are retained. The old PLA
mode driver is to be retired rather than wrapped around an independently
reconstructed CoS state machine. This directory contains the first isolated
implementation stage of that replacement, not a release.

CoS 2.1.55, exact upstream commit `256e81b952c2ab61dc7884283d9162055fe0bcd2`,
is the authoritative source. It is MIT licensed. The complete committed source
archive retains the original LICENSE and third-party notices. No source in the
reference checkout is edited and no untracked files, local configuration,
credentials or account data are copied. The CoS app is Electron while PLA's
desktop is Tauri; a wholesale rewrite of the CoS backend in Python/Rust would
be another independent mode implementation and would defeat this migration.

## Stage 1 (implemented)

- `stage_cos_engine.py`: materializes the committed upstream tree under the
  ignored build directory, preserving all dependencies of the actual mode
  engine. The only source changes are a small presentation port inside the
  isolated browser content-script scope and its manifest entry. The stage is
  never installed, run, paired, or connected automatically. Original core
  source hashes and both patched file hashes are recorded.
- `mode_port.js`: the PLA presentation-facing interface. It reads current
  state from CoS and delegates Goal/Loop/off to its original `setMode`, and
  explicit objective-and-start to its original `saveObjective`. It has no
  transcript reader, helper driver, retry loop, queue, or independent mode
  state. Unknown state and navigation do not grant permission.
- The tests exercise this adapter plus the actual CoS functions from the
  staged source with an isolated transport fixture. They do not demonstrate
  live service delivery, real ChatGPT or production account compatibility.

## Reproduce (PowerShell from PLA repository)

```powershell
python browser_extension/cos_mode/stage_cos_engine.py --reference 'D:\AI_Tools\chat-on-steroids-reference' --output browser_extension/build/cos-mode-stage-1
node --test browser_extension/cos_mode/test_mode_port.cjs
$env:PLA_COS_STAGE = (Resolve-Path browser_extension/build/cos-mode-stage-1).Path
node --test browser_extension/cos_mode/test_upstream_port.cjs
```

An already existing stage is not overwritten. The generated complete upstream
tree is a developer baseline, not the new PLA extension to load. Its original
manifest and broader upstream features have not yet been reviewed for PLA
release or narrowed for integration. No new browser permission is activated.

## Stage 2 (implemented: presentation integration)

`stage_pla_view.py` generates an isolated presentation extension from the
actual PLA source, retaining its closed-shadow UI styling, mode buttons,
native composer geometry/safe placement, matched-runtime summary and side
panel, and automatic widget receipt matching. The only reused timer code is
the passive native response clock. The old Goal/Loop/Plan workflow, helper
pages, judgment protocol, rendering lease and mode lease handlers are not
loaded in the generated extension. The monitor does not control CoS. The
one-shot inline challenge matching action and old finish notices are not part
of this view stage; existing widget/manual panel pairing remains separate.

`mode_view.js` renders only confirmed mode state from `PLA_COS_MODE_PORT`,
delegates trusted Goal/Loop/off and explicit objective-and-start actions, and
disables unsupported Plan, unknown scope, disconnected state and helper mode.
It never writes or submits a native message. Clicking Mode can rearm CoS's
already-existing task; the objective button explicitly says it may start work.
No port means disabled controls, not a fallback to the legacy driver. UI
teardown does not claim to cancel CoS execution. Native turn timing is a
display-only measurement, not overall CoS task time.

The stage is generated with PLA's original manifest permissions and no
MAIN-world script, localhost pairing or CoS background listener. This is a
presentation contract, not an installable working mode replacement. A live
transport must be integrated separately, after reviewing the required CoS
backend/browser dependencies and permissions. Do not load the generated
development artifact into the user's normal browser profile.

Reproduction (choose unused output paths because staging never overwrites):

```powershell
python browser_extension/cos_mode/stage_cos_engine.py --reference 'D:\AI_Tools\chat-on-steroids-reference' --output browser_extension/build/cos-mode-stage-2-upstream
python browser_extension/cos_mode/stage_pla_view.py --output browser_extension/build/cos-mode-view-stage-2
$env:PLA_COS_STAGE = (Resolve-Path browser_extension/build/cos-mode-stage-2-upstream).Path
$env:PLA_COS_VIEW = (Resolve-Path browser_extension/build/cos-mode-view-stage-2).Path
node --test browser_extension/cos_mode/test_mode_port.cjs browser_extension/cos_mode/test_upstream_port.cjs
node browser_extension/cos_mode/test_pla_view_e2e.cjs
```

The isolated Chromium test executes the original CoS `setSetting`, `setMode`,
and `saveObjective` functions with a synthetic response transport, using real
trusted Chromium clicks into the original PLA closed-shadow layout. It checks
the authoritative state transitions and five exact requests (including the
original objective-start handoff), preservation of a Chinese draft, zero
native submits by the presentation, disabled Plan/disconnected controls, and
hidden helper UI. It uses a temporary profile, intercepted synthetic page,
unregistered Native Host, and no live CoS service or ChatGPT account.

## Stage 3: opt-in cross-extension CoS transport

The PLA mode row is now wired to a real Chromium external-message boundary.
The CoS fork retains its original browser engine, desktop bridge and session
delivery path. The PLA extension retains the original monitor and layout;
its peer port only caches a bounded, current-document mode projection.
There is no legacy PLA mode driver or additional PLA permission.

- `peer_protocol.js`: exact snapshot/mode/objective wire schema, no raw
  backend errors, transcripts, tokens or arbitrary commands.
- `peer_background.js` and `peer_page.js`: default-deny consent, exact PLA
  extension ID, sender tab/frame/document/route checks, dispatch to that
  specific CoS document, scope rechecks, in-flight mutation guards and
  recorder-takeover cleanup. CoS's existing tab-revival injection includes
  the same port dependencies as the static manifest.
- `peer_port.js`: explicitly selected CoS extension ID, read-only polling,
  stale-result rejection and trusted user action for mutations. No retries
  of ambiguous writes. Temporary routes and all query/fragment-bearing
  routes fail closed; helper pages are not eligible.
- `mode_port.js`: a private capability for the authenticated transport,
  plus the upstream `menuBusy` latch to confirm the completion of CoS's
  fire-and-forget `setMode` without a second write.
- Two extension settings provide explicit opt-in and disconnection. Turning
  off the peer interface does not stop a task already owned by CoS.

Build using the verified stage 2 outputs:

```powershell
python browser_extension/cos_mode/stage_cos_peer.py --source browser_extension/build/cos-mode-stage-2-upstream --view browser_extension/build/cos-mode-view-stage-2-final --output browser_extension/build/cos-mode-peer-stage-3-verified
$env:PLA_COS_STAGE=(Resolve-Path browser_extension/build/cos-mode-stage-2-upstream).Path
$env:PLA_COS_PEER=(Resolve-Path browser_extension/build/cos-mode-peer-stage-3-verified).Path
node --test browser_extension/cos_mode/test_mode_port.cjs browser_extension/cos_mode/test_upstream_port.cjs browser_extension/cos_mode/test_peer_protocol.cjs
node browser_extension/cos_mode/test_peer_e2e.cjs
```

The output already exists from the verified development run; use a new output
directory for another build. The archive records source pin, hashes and
permission comparison in `PLA_COS_PEER_STAGE.json`. The two extension
directories are `cos-extension` and `pla-extension`.

Verified: 9 Node tests passed, and the real-Chromium, two-extension fixture
passed default-deny, real trusted clicks, same-document mode updates, objective
start handoff, Goal/Loop/off, rejection of a request originating in the PLA
worker without a page, revocation, offline chat and temporary-route hidden
entry. The fixture recorded five expected original CoS control/dispatch
requests, no native submit and preserved the Chinese draft. The stage 2 CoS
engine source hashes were checked before building. Syntax checks also passed.

**Not a release or a real backend acceptance test.** The Chromium fixture
executes the original CoS controls with a synthetic backend transport. It
does not load the full CoS extension, pair to the desktop, read a login
session or send any real chat message. The full development CoS fork retains
the original upstream permissions and non-mode features, including its
automatic pairing; it must not be loaded simultaneously with the installed
CoS extension. No production extension or pairing configuration was changed.
The original CoS presentation is still present in that fork. Actual backend
acceptance, a deliberate installation/pairing decision, and UI suppression
remain open. Plan is still unavailable rather than simulated.

## Stage 4: matching installed CoS 2.1.56 and isolated backend acceptance

The installed desktop reported version 2.1.56 / bridge protocol 15 via its
read-only `/hello` endpoint. Source tag v2.1.56 was fetched into a new
ignored checkout, pinned to `ebbf2ba70da9ff79e6e98af772acf7556b36f907`.
Its unmodified content, background, DOM adapter and Fiber JS files matched
the installed extension byte for byte. The original reference checkout
and installed applications were not changed.

Builds now support the two explicit known source pins (2.1.55 and 2.1.56).
Stage 4 output:

```text
browser_extension/build/cos-mode-peer-stage-4-v2156/
    cos-extension/
    pla-extension/
    CoS-LICENSE
    PLA_COS_PEER_STAGE.json
```

The peer manifest is still a development build, not the official packaged
extension. It does not copy or fabricate the installed build stamp.
Installed CoS's own rules about selected browser and extension updates remain
in force. For production distribution, a fork-aware update policy is required.

### Real isolated backend integration

`run_peer_backend.ps1` runs a generated test in the isolated CoS checkout.
The original Vitest bridge fixtures start the **actual upstream HTTP server** on
an OS-assigned high port (CLF_BRIDGE_PORTS=0) with temporary session and durable
stores. The Chromium fixture runs the full CoS background service worker,
with only its discovery port constrained to this test server, the original
CoS page controls, and the actual PLA external-message integration. The browser
profile is disposable; real ChatGPT pages, page recording and MAIN-world
instrumentation are not loaded. The provider uses a deterministic mocked
response. No production token or credentials are read, reused or issued.

The first integration exposed a real upstream boundary: `saveObjective`
requests a provisional `objective-*` draft, which the backend returns as
HTTP 409 `chat_still_working` without a corresponding completed final.
An idle conversation with a canonical final receives a durable obligation
from the backend. The original `maybeRecoverDurableGoalTurn` function
then uses the actual turn ID and `terminalRequired:true`; the bridge accepts
it with HTTP 200. The test asserts both results rather than changing any
backend guard or inventing a new ticket. The model mock was invoked, and the
real durable objective and switch records were checked after the browser
was closed. A different recorded chat and the global default stayed off.

Passed: nine PLA/source/protocol tests, the two-extension synthetic fixture,
962 unchanged upstream backend tests (901 across eight Goal, input and
finish integration files, plus 61 Goal-specific bridge cases), and the
independent real HTTP integration (six original-control requests,
including the rejected provisional and accepted durable draft;
no native submits). Actual logged-in ChatGPT delivery, the installed
backend's write path, and the real configured judgment provider remain
unverified. The isolated tests use the lockfile-pinned dependencies; Vitest's
session-input suite downloaded its Electron test binary into the isolated
dependency environment, not the installed CoS application.

Re-run the isolated backend test from the repo root, after the pinned
checkout's locked dependencies are installed:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File browser_extension/cos_mode/run_peer_backend.ps1 -Checkout browser_extension/build/cos-upstream-v2.1.56-delta -SourceStage browser_extension/build/cos-mode-stage-4-upstream -PeerStage browser_extension/build/cos-mode-peer-stage-4-v2156
```

See `LIVE_ACCEPTANCE.md` for the manual real-account acceptance boundary and
rollback steps. The existing CoS UI is intentionally retained for this
test as a diagnostic and stop fallback; Plan remains disabled.

## Next implementation boundaries

1. Review the isolated peer build and test it against a deliberately paired,
   real CoS backend. Keep the original CoS engine the sole mode owner;
   hide/remove CoS presentation without rewriting its task logic. Do not
   load two drivers or silently re-pair an existing service.
2. Preserve the CoS session store, input outbox, goal policy, bridge, helper
   workflow, and settlement/recovery together. Initially validate against a
   deliberately paired CoS backend, with no API key or tool-executor migration.
   A self-contained backend packaging decision is still required; never import
   a user's existing pairing secret implicitly.
3. Plan uses the CoS desktop planning entry and input queue, not the existing
   native-page Goal/Loop control; expose that actual backend entry rather than
   fabricate a native mode toggle. `planAvailable` stays false until implemented.
4. Verify the real login page and repeated native deliveries, with only the
   permissions and data scope explicitly approved for those tests. Keep the
   installed PLA and its current source mode engine untouched until the isolated
   replacement is proven; no shared dirty-worktree reset or broad checkpoint.
5. Switch the release build and retire old mode-only files after integration
   and regression. PLA's unrelated runtime and tool-reliability changes are
   outside this migration.
