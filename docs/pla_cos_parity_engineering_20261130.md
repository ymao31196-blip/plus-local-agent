# PLA / CoS engineering parity — source handoff, 2026-11-30

## Scope

This increment preserves the ten top-level MCP tools, the dynamic professional
component registry, Capability Broker, TaskStore, Execution Runner, workspace
root policy, existing Changeset, Artifact Bridge and publication receipts.
It is not a replacement CoS runtime. No real workspace permissions or user
preauthorization rules were changed. The final Runtime and installer build
are intentionally operator-owned; no installation, release or source commit.

## Implemented and source-tested

* `core.capability_batch`: prior-result binding, conditions and status branches,
  independent read-only waves of up to four, known-failure handling, exact
  parent receipt, and continuation of only provably unstarted waves. Persist
  bounded wave outcomes in TaskStore's existing checkpoints. No replay of
  uncertain children; confirmation, transactions, external/privileged writes
  and asynchronous project jobs remain explicit separate invocations.
* AppContainer project runner: staged official Java/JDK, Go, .NET and Rust GNU
  SDK subtrees (trusted host installation or explicit operator configuration),
  bounded staging and file-count limits, disposable dependencies/settings,
  offline build/test/execute, and original hash guarded artifact publication.
  SDK-specific environment is admitted only from the Desktop process, never
  from model-specified host paths. ACLs apply only to the disposable workspace.
* Strict round-trip original encoding preservation for read, write, replace,
  patch and multi-file changesets; UTF-8, BOM UTF-16 LE/BE, explicit BOM-less
  UTF-16 and GB18030. Existing hash checks and rollback remain unchanged.
* `core.read_paths(media_mode=content|artifact)`: bounded immutable artifact
  snapshots with native MCP ImageContent / PCM WAV AudioContent and ResourceLink.
  Video and other binary files are transferable as ResourceLinks. Default
  metadata behavior and top-level export APIs remain available.
* Project PowerShell/CMD script execution, explicit fixed pwsh selection,
  owner-bound project and process-session access, byte cursors with UTF-8,
  CP936 and base64, and latest verified terminal output retained with its
  sha256 in the private project manifest. Live output remains bounded; a
  crashed in-progress script is never replayed.
* Actual cross-component source E2E: AppContainer Python creates a PPTX
  fixture, existing snapshot publication verifies its bytes, a real Office
  OpenXML professional provider is discovered and called over stdio MCP,
  parallel native hash/file read and professional inspection join, then
  a bound result updates a native text file with child and parent receipts.

## Source verification record before the full gate

| Gate | Observed result |
|---|---|
| Composition related regression | 186 passed / 1 failed initially; deterministic deadline fix; 75 affected tests passed |
| Encoding, file, artifact and native MCP | 278 passed, 1 skipped |
| Actual multi-language AppContainer | Go and Rust passed; Java and .NET compatibility failures isolated and corrected; Java and .NET passed on subsequent targeted real executions |
| CMD, cursor, project/session ownership, actual Runner loss/replacement and .NET | 6 passed |
| Desktop environment, composition DB reopen, read/media | 79 passed, 1 skipped |
| Project/Runner/session/source-layout aggregate | 178 passed, 4 failed (fixture root alias, environmental SDK assumptions, module inventory); corrections followed by 11 passed, 67 deselected |

Final full source gate (2026-11-30): `.\.test-venv\Scripts\python.exe -m pytest -q --tb=short` with the four SDK homes and bundled Python/Node explicitly configured. **2512 passed, 5 skipped, 5 subtests passed in 985.64s (16:25), exit code 0.** This includes the real AppContainer project, isolation and professional-component integration tests. Frozen Runtime and Desktop packaging validation remain operator-owned and have not been executed.

## Technical limits (do not claim full unrestricted CoS parity)

* No AppContainer network capabilities or automatic host fallback. Use
  vendored/offline dependency inputs within the authorized snapshot.
  Java Maven/Gradle online builds, Go CGO, MSVC-backed Rust and .NET workloads
  have not been validated; the current Rust profile is Windows GNU. SDK
  presence is not execution evidence. SDKs are not bundled in the installer.
* Java JDK 21.0.13.1+2 `jar --file` and stdout mode both failed actual
  AppContainer tests in temporary-file creation / volume-root access;
  a Java source packager using standard `JarOutputStream` built and ran the
  resulting JAR. No drive-root ACL grant. .NET 8.0.428 initially failed
  with a long-path quota scan, workload resolver and NuGet configuration
  errors. Host quota uses extended paths; offline workload resolution is
  disabled; environment paths for NuGet machine settings refer to an empty
  disposable directory. The normal offline console project restore/build/run
  then succeeded. See NuGet's official source:
  https://github.com/NuGet/NuGet.Client/blob/dev/src/NuGet.Core/NuGet.Common/PathUtil/NuGetEnvironment.cs
* AppContainer interaction remains pipe-backed, not a screen/ConPTY
  terminal. Existing separately governed host ConPTY is unchanged. pwsh
  was not installed on the validation machine; absence is rejected without
  fallback, not evidence of successful PowerShell 7 isolation. WSL/bash
  have not been enabled or validated.
* Read-mode media preview is bounded, header-validated, not full compressed
  image decoding; native audio is PCM WAV, video and other audio codecs
  are original artifact delivery. Native blocks appear on a direct MCP
  invocation; composition results carry metadata and immutable handles.
* Explicit composition is not arbitrary JavaScript: 16 steps, four
  independent read-only calls per wave, 45-second dispatch budget, per-wave
  durable checkpoint size bound. Pending/uncertain work stops orchestration;
  resume only a proven unstarted prefix remainder with current Broker gates.
* Owner binding applies when the host supplies exact conversation attribution.
  Unattributed records use opaque IDs; known attributed records cannot be
  adopted by a different/unattributed conversation. Legacy snapshots without
  owner remain unattributed; no automatic ownership transfer.
* Latest terminal project output retained up to 8 MiB across two streams,
  with cursor/loss evidence. Active output uses a 256 KiB ring per stream.
  A subsequent verified run supersedes terminal output. Interrupted work is
  discarded on explicit recovery.

## Operator build handoff — do not run automatically

The existing build script creates a labelled **local test only** candidate
with full packaged acceptance. The script now also exercises mixed encoding,
native media, parallel/conditional composition, CMD and output retention; if
explicit SDK variables are present, it builds and publishes a small project
using each selected SDK inside the frozen Runner. No `-SkipRuntime` or
`-SkipAcceptance` should be supplied.

```powershell
Set-Location 'D:\AI_Tools\plus-local-agent'
$env:PLA_SANDBOX_JAVA_HOME = (Resolve-Path '.desktop-build\parity-sdks\java\jdk-21.0.13.1+2').Path
$env:PLA_SANDBOX_GO_HOME = (Resolve-Path '.desktop-build\parity-sdks\go\go').Path
$env:PLA_SANDBOX_DOTNET_HOME = (Resolve-Path '.desktop-build\parity-sdks\dotnet').Path
$env:PLA_SANDBOX_RUST_HOME = 'C:\Users\<user>\.rustup\toolchains\1.90.0-x86_64-pc-windows-gnu'
& .\desktop\packaging\build.ps1 -LocalModeCandidate `
  -ModeEngineResource 'D:\PLA Desktop\resources\mode-engine' `
  -SkillLibraryWheel 'D:\AI_Tools\plus-local-agent\desktop\src-tauri\resources\provider-assets\packages\chatgpt_skill_library-0.5.1-py3-none-any.whl' `
  -LocalCandidateLabel 'cos-parity-engineering-20261130' -CargoJobs 2
```

Expected output (not yet generated):
`D:\AI_Tools\plus-local-agent\dist\desktop-local-cos-parity-engineering-20261130\PLA.Desktop_1.3.0_x64-setup.exe`.
After successful manual build compare `Get-FileHash -Algorithm SHA256` with
`SHA256SUMS.txt`, inspect `build-manifest.json` and `packaged-mcp-report.json`
(including `explicitly_provisioned_sdk_results`). Use a unique label if that
directory is already present. To exercise the optional SDKs in the installed
Desktop later, launch it from a process inheriting the same four operator-only
environment variables or use standard SDK installation locations. These
variables do not enable any sandbox permission.

No new installer or SHA-256 claim is made until the operator builds it.
