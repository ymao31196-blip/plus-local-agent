# PLA AppContainer sandbox candidate

## Scope and rationale

The original reviewed PowerShell route is a host execution path, not a sandbox. This candidate adds an independent offline AppContainer route instead of turning off review for arbitrary host scripts. Existing program, root, and host-command policies remain in force. The component registry grows by three capabilities; the public MCP tool count remains ten.

## Implementation

- `runtime.sandbox_submit`: full PowerShell 5.1 or standalone bundled Python source, explicit root/cwd, up to 32 input files and 32 output paths, 120-second process timeout. Returns the Runner-owned execution ID; poll `runtime.sandbox_status` or cancel the exact job with `runtime.sandbox_cancel`. No automatic host fallback or replay.
- Local Desktop authorization in About → 隔离脚本执行（实验候选）; default off. The protected configuration is checked by Runtime and Runner, including before native launch. Disabling prevents new admission; cancel an already admitted job separately.
- Input copies are limited to 16 MiB, from a readable/executable root. No live project directory ACL changes. Reparse points, hard links, reserved Windows paths and path traversal are rejected. Output text is bounded to 96 KiB aggregate; other output is metadata only. No automatic promotion to host files.
- Launch a unique AppContainer with no explicit capabilities; verify the suspended child token is non-elevated, has the expected AppContainer SID and has zero capability entries, then assign a Job Object before resume. Inherit only three designated stdio handles. No control-plane environment credentials. Job memory limit 768 MiB and concurrent process limit 12. Termination verifies the job is empty before reading selected output. Temporary workspace size/entry checks are soft quotas, not kernel-backed disk quotas. The AppContainer profile is disposed after each execution.
- A fresh PowerShell PSDrive rooted at the disposable workspace handles Win32 FileSystem-provider path traversal limitations. Python uses a fresh copy of the fixed PLA standalone distribution, not a live user Conda environment.
- Previous exact-command authorization feature remains independently opt-in (no rule is created by default); it applies to the host review path, not this sandbox.

## Evidence and compatibility boundaries

Host tested: Windows 11 Home China x64, build 26200. Native AppContainer process launches correctly. Actual PowerShell input/output and outside canary read/write denial, localhost connection denial, safe child launch, timeout, and standalone Python execution were exercised. The Git native binary can print its version, but `git init` fails in this isolation profile. Full Git/Conda/build-toolchain compatibility, interactive terminals, binary artifact publication, direct live project write access, PowerShell 7, and independent security audit are not part of this candidate. AppContainer may access OS resources Windows grants by default; it is not a VM or an isolation boundary for other existing PLA host routes. No changes to filesystem ACLs outside disposable job directories are required by this design.

Next phase: staged project snapshots and controlled promotion, toolchain-specific compatibility research, multi-process containment regression, and independent review of the sandbox boundary. Never relax the native launch checks merely to admit a failing tool.
