# PLA Desktop 1.3.0 / CoS parity - convergence source handoff (2026-11-30)

## Scope and evidence boundary

This cycle follows the actual production cross-conversation defect (A=36,
B=37, task b901b6553f5442c39a318c50d87f6592, cross-owner cancellation
reached terminal cancelled). It is a source repair, not a new installation
acceptance. No production Desktop, Runner, Tunnel, user permissions, CoS
source or other active Browser Companion work was changed deliberately.
No frozen Runtime, installer, release, signing or commit was executed.

Evidence directory: `C:/Users/<user>/Desktop/PLA_parity_live_20261130_0657/source-convergence-20261130/`.
The original live acceptance report remains historical evidence, not evidence
for a new binary. `stage-evidence.json` records measured calls, hashes,
Office composition and child receipts, and targeted test outcomes.

## P0: execution ownership

* `runtime/ownership.py`: explicit execution principal, separate from
  observability. ChatGPT owner comes from transport-supplied openai/session,
  stable private conversation registry; no model parameter can assign it.
  Unbound embedded Python callers use a separate local principal; missing
  real MCP metadata is bound to None and cannot inherit that principal.
  Desktop management telemetry marker is not an administrative override.
* TaskStore ordinary/background tasks, composition checkpoints, synchronous
  receipts (including confirmed mutations), read/poll/pagination/cancel and
  recovery all check the stored principal before revealing private metadata.
  Legacy NULL owner is denied; no automatic adoption or replay. Authenticated
  local operator maintenance is separate from remote result access.
* Runner private authenticated named pipe protocol 5 carries the trusted
  principal for submit, result, cancel, sandbox/project operations and input.
  A mismatched protocol fails closed. Session and reviewed-shell proposal
  receipts also enforce ownership. Web API uses a separate principal derived
  from the already verified bearer and origin; token rotation is a new owner.
* Normal same-owner reads and explicit operator-authorized project file
  publication remain available. RootPolicy-authorized project files are
  intentionally shared workspace resources, not a per-conversation filesystem.
* Scope: host-controlled metadata is trusted at the MCP boundary, not a
  cryptographic signature of a browser window. Do not expose the raw local
  listener to untrusted arbitrary MCP clients. Keep the conversation registry,
  TaskStore and Runner state together in the same persistent Desktop data root;
  selectively deleting/resetting the registry is unsupported. Raw owner IDs
  are never accepted as model tool arguments. A local stdio agent invocation
  gets its own client-generated metadata, not from the model. New invocations
  do not silently take over prior ones.
* Required frozen check: two real MCP clients in the isolated packaged
  Runtime; A submits, B and no-ID read/poll/cancel denied, A succeeds. Required
  post-install check: two actual independent ChatGPT conversations, with
  different host-provided session identities, plus direct Runner result and
  synchronous/composition receipt denial. Do not use a real user workload.

## Office Enhancement packaging

The previous installed provider failed to import runtime.runtime_context
when host/workspace_manager.py imported CURRENT/checkpoint/observe. A single
reviewed source manifest in `desktop/packaging/stage_provider_policy.py`
stages host/__init__.py, host/workspace_manager.py, runtime/__init__.py and
runtime/runtime_context.py. No source tree or local secrets are redistributed;
RootPolicy and checkpoints remain unchanged. lxml is pinned for packaged
business verification. The stage contract test actually starts isolated
Office Enhancement stdio MCP and Office unified preview, verifies PPTX
text and native PNG bytes, rejects unapproved root, traversal and absolute
outside path, and checks the original deck SHA-256. A separate real
Office Enhancement stdio -> Broker -> Code Mode -> native write -> read
regression completed with composition receipt 4bb37470690d41598fd30f8de090e227
and child receipt 6921e890c8e8456cb278a10e7a995065; output OFFICE_CODE_MODE_OK.
This is staged source-layout validation, not a fresh installed optional
Office environment or actual COM automation. The packaged test script runs
business acceptance from the staged assets, with the packaging Python.
Office/PDF-family consumers of the same policy closure are protected;
standalone PDF's previous production watermark pass is not repeated.

## Idempotence and recovery

TaskStore already commits identity and request before dispatch; keep using
caller-known request_id or receipt_id and query task_result on lost reply.
Runner now persists reservation (owner, identifier, operation, stable request
fingerprint, origin Runner) in its own existing state directory before dispatch,
and terminal response on completion independent of caller polling. The live
ledger stays the single dispatcher. Retained terminal output can be read after
an independent Runner restart and a duplicate returns the retained response,
not a repeated command. Retain at most 256 terminal payloads and 100000 identity
tombstones; expiry means output unavailable, not permission to replay. If
crash occurs after reservation and before terminal evidence, report
indeterminate/retry_safe=false. Unknown/foreign requests reveal no result.
Historic pre-protocol-5 Runner requests cannot be reconstructed by this
journal. No automatic replay of uncertain historical requests. Task and Broker
correlation identifiers/trace, Runner execution_request_id, origin/current
Runner identity tie the evidence together. Source-level protocol tests include
real isolated Windows named pipe execution, restart, cross-owner duplicate,
missing identity and durable-reservation fault injection.

The historical MCP timeout overlaps Desktop/Runner/Tunnel restart; original
transport trace is incomplete. This change strengthens submission/recovery
classification but does not prove the old timeout was a Tunnel bug. A
TaskNotFound or opaque Runner-unavailable response is not by itself proof of
no effects. Reuse an exact caller-known ID only within the same owner and
same request; never create a fresh ID just because polling failed.

## Discovery, composition, and SDK preparation

* Keep ten top-level MCP tools. `capability_search(include_skills=false)` skips
  optional skill discovery; `component_expand(include_schemas=true)` returns
  bounded exact contracts (max 8, 64 KiB) and checks registry generation.
  Default summaries unchanged. No blind cached authorization.
* Sandbox operations accept a caller-known 32-lowercase-hex request_id;
  status/project poll supports bounded wait_seconds up to 10. No silent
  Host Runner fallback and no relaxation of AppContainer or transaction gates.
* Real FastMCP local two-file task: 10 calls / 0.3144 s vs 5 calls / 0.1593 s;
  both SHA-256 match. This is same-workflow baseline vs optimized source
  path, not a live model/COS benchmark; no claims about model preference,
  full project initialization or Tunnel time. The real Office composition
  above additionally demonstrates professional component integration.
* DesktopConfig `sandbox_sdk_homes` persists exactly java/go/dotnet/rust
  operator-configured ordinary absolute local paths, rejecting unknown keys,
  relative/UNC/NUL paths; Manager restores them at launch. Per-SDK staging
  still validates and copies approved SDK layouts to disposable sandbox.
  Settings are not a capability, not model-writable, and do not enable
  execution or root permissions. Use existing operator-only local configure
  or edit config/desktop.json while Desktop is fully exited; back up settings.
  Existing production Java/Go/.NET/Rust builds were not repeated; verify
  discovery after future normal launch with the persistent values.

## Remaining limits

No full screen/ConPTY terminal inside AppContainer, no demonstrated
PowerShell 7 / WSL / Bash in this environment, Go CGO and Rust MSVC toolchain
not established, .NET Workloads offline boundary remains, and limited native
media decode. These are not new passes, and missing software is not proof
of impossibility. The native host shell remains independently authorized.
No change to AppContainer network/process/file isolation, transaction system,
10 tools, dynamic Broker, existing TaskStore or permission model.

## Manual packaging only

Use existing `desktop/packaging/build.ps1` with `-LocalModeCandidate`, explicit
Mode Engine and Skill Library wheel, four SDK env variables and the unique
label `cos-parity-convergence-20261130`. Consult the final handoff below / chat
for exact command. No `-SkipRuntime`, `-SkipAcceptance`, signing or publishing.
Expected output (not generated by this cycle):
`dist/desktop-local-cos-parity-convergence-20261130/PLA.Desktop_1.3.0_x64-setup.exe`.
Inspect actual build log and report, SHA256SUMS, calculate installer SHA256.
Do not claim candidate installed or accepted until the user performs those
operations. Full source verification status: see evidence log and final
update below.

## Final source validation result

One full source run finished in 1292.01 s (21:32): **2517 passed, 5 skipped,
4 initial failures, 5 subtests passed**, exit 1. The four failures were corrected
and individually reverified, without rerunning unaffected full suite:

- Generic CLI stdio: real client-owned session metadata and isolated Event DB;
  5 passed (`generic-agent-regression-final.log`).
- Process session eviction: uniform denial rather than revealing unknown
  versus foreign; 18 passed (`process-session-regression.log`).
- Sandbox audit mock: caller-known ID propagated, script/stdin redaction
  retained; 2 passed (`sandbox-control-regression.log`).
- Live schema: optional discovery params and default compatibility,
  10 top-level tools; 1 passed (`tool-schema-regression.log`).

Two newly collected independent tests (after the full run started) also
passed: staged real Office Code Mode (1), real MCP -> Runner owner chain (1).
Reconciled coverage is **2523 distinct passing source tests, 5 skipped, 5
subtests passed** across the initial full run and focused corrections/additions.
This is NOT the result of a second all-green full run; the original failed
summary and diagnostic logs are preserved.

Actual source AppContainer artifacts (not installer hashes):

| SDK | Artifact | SHA-256 |
| --- | --- | --- |
| java | artifact.jar | `8333efdca0381e2035195f86dce773d02bcd69d96e24c330eba09b6c6e365838` |
| go | artifact.exe | `1f15559beaf0a51b76d3fbece8427779d591cd8ac39ab3271111b7beea74d162` |
| dotnet | bin/Debug/net8.0/Fixture.dll | `03ec39b6f707dc88cddd97baf8f41fd673fc017dd493c7f643210f267da0e373` |
| rust | artifact.exe | `5b7f9970b7d640a590be023a5c2a537c211db688666c721ae11cdc8a9e8b57c6` |

Manual build script: `C:\Users\<user>\Desktop\PLA_parity_live_20261130_0657\source-convergence-20261130\manual-build-verify.ps1`. Production acceptance remains pending.
