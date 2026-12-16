# Phase 6: PLA-owned original CoS mode backend (development)

**Superseded by phase 7** for the Plan and portable candidate build. See
`PLAN_AND_PACKAGE.md` for current artifacts and limits.

Current artifact: `browser_extension/build/cos-mode-backend-stage-6-r3`.
Use only its `extension` directory for the single unpacked extension. The
phase 4 peer launch and phase 5 installed-CoS pairing instructions are historical
fixtures, not the current migration path. The installed PLA and CoS apps and
their profiles have not been modified.

## Architecture

* One PLA MV3 extension, preserving PLA's identity and monitor, with original
  CoS recorder, Goal/Loop controls, browser helper and recovery path.
* The PLA Manager owns a separate headless Electron child containing the pinned
  CoS 2.1.56 (commit `ebbf2ba70da9ff79e6e98af772acf7556b36f907`) backend.
  Original goal, input queue, helper, session and durable-store implementation
  remain the mode authority. Source and LICENSE are archived and hashed.
* The integration changes the local bridge identity, exact PLA extension
  pairing origin and dedicated development port (48765). No installed CoS
  program, separate CoS extension, external model API, imported credentials,
  additional MCP server or tunnel is required. CoS tool capabilities are
  disabled; PLA retains its existing execution runtime.
* Data resides in a dedicated, marked private store (Manager: `mode-engine`
  under its data directory). Pairing is encrypted using Windows secure storage;
  the extension has separate credentials from earlier experimental builds.
  The parent owns the child; shutdown drains durable state, with a bounded
  fallback only for that owned process. No existing listener is reused.
* The development Manager accepts an explicit `--mode-engine-artifact` path.
  On MCP readiness it starts the mode engine; repeated starts reuse the live
  owned child, status reports readiness without tokens, and shutdown stops it.
  Failure is reported separately and does not prevent the main MCP runtime.
  The flag is not available in a frozen/installed Manager. Do not pass the
  production data directory to development acceptance tests.

## Reproducible build and isolated validation

From the repository root, using a new destination for each rebuild:

```powershell
python browser_extension/cos_mode/stage_cos_backend.py --checkout browser_extension/build/cos-upstream-v2.1.56-delta --single browser_extension/build/cos-mode-single-stage-5-v2156 --output browser_extension/build/cos-mode-backend-stage-6-r3
$env:PYTHONPATH=(Resolve-Path src).Path
python browser_extension/cos_mode/test_backend_sidecar.py --artifact browser_extension/build/cos-mode-backend-stage-6-r3
python browser_extension/cos_mode/test_backend_sidecar.py --artifact browser_extension/build/cos-mode-backend-stage-6-r3 --chromium
python -m pytest tests/test_desktop_mode_engine.py tests/test_desktop_management.py tests/test_desktop_lifecycle_supervisor.py -q
```

Validated on Windows: actual independent Electron process; DPAPI secure storage;
wrong/missing pairing origin refused; token required; original ChatGPT provider
helper claims, authorization, delivery acknowledgement, answer and stop result;
wrong owner denied; cross-conversation isolation; provisional objective refused
and completed turn accepted; persisted goal and off state across restart;
graceful shutdown. Actual Chromium with the single staged extension also passed
the synthetic two-conversation browser-control and backend connection fixture.
The desktop management/lifecycle regression selection passed 28 tests. The
browser and helper observations are synthetic, not a logged-in account run.
No real native messages were sent to ChatGPT.

## Still required before production cutover

1. Package the pinned Electron runtime and locked runtime dependencies inside
   PLA release resources; the current development artifact uses the isolated
   source checkout's dependency directory via a junction. It is not portable.
   The bundler also emits an `import.meta` warning in an inactive optional MCP
   code-mode module; the mode-only execution path does not exercise it.
2. Wire the original CoS Plan entry to the retained PLA presentation and
   original planning/input flow. The current Plan control remains unavailable
   rather than introducing a second planner driver.
3. Perform explicit, isolated real-account acceptance of native Goal/Loop/Plan,
   recovery, extension restart and desktop shutdown, then switch the release
   build. Keep the previous production install intact until these gates pass.
