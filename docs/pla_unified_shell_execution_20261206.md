# PLA Unified Host Shell Execution

## Execution model

`execution.shell_interpreters` is the single interpreter registry and launch-construction layer for both one-shot reviewed commands and persistent interactive sessions. It discovers installed interpreters, records exact executable paths, validates WSL distributions, builds child environments, translates WSL working directories, and creates fixed argument vectors with `shell=False`.

The two lifecycle backends remain the existing PLA primitives: `reviewed_shell` uses `process_controller.controlled_run` for one-shot commands; `host_shell_session` uses `InteractiveSessionStore` and Windows ConPTY for persistent sessions. Both use the same interpreter resolver and launch contract. Ordinary `runtime.process_session(action=open)` allowlists are unchanged.

## Supported interpreter IDs

| ID | Interpreter | Discovery behavior |
|---|---|---|
| `powershell` | Windows PowerShell 5.1 | Fixed Windows system executable |
| `pwsh` | PowerShell 7 | Standard Program Files, per-user installation and PATH locations |
| `cmd` | Windows Command Prompt | Fixed Windows system executable |
| `git-bash` | Git Bash | Git installation roots and the location of discovered `git.exe` |
| `wsl` | Windows Subsystem for Linux | Requires at least one registered distribution; multiple distributions require an explicit exact name |

The `runtime.shell_catalog` capability is read-only. It returns actual availability, executable path, WSL distribution names, current Desktop elevation state, and a diagnostic for unavailable interpreters. It does not install software, modify PATH, launch a shell, or approve a request.

## MCP surface

- `runtime.shell_catalog`: discover installed interpreters and WSL distributions.
- `runtime.process_shell_request` / `runtime.process_shell_status`: one-shot script proposal and result polling.
- `runtime.host_shell_session_request` / `runtime.host_shell_session_status`: interactive session proposal and owner-bound session lookup.
- `runtime.process_session`: write stdin, page output, resize, close stdin, terminate or close the session.
- Private PLA Desktop management channel `host_shell_session`: list pending/active/recent sessions, approve/reject one Reviewed proposal, and request force termination. It is not an MCP capability.
- Private PLA Desktop management channel `host_shell_authorization`: read or change Reviewed, Trusted and Unrestricted policy, including a bounded Trusted duration and explicit Unrestricted confirmation. It is not an MCP capability and is not included in Runtime discovery manifests.

The MCP surface has no approval, trust-grant or policy-change operation. A model cannot approve a Reviewed request, create a standing Host Shell permission, or change the selected mode. Reviewed requires per-request Desktop review except for separately granted byte-identical one-shot command rules. Trusted and Unrestricted auto-authorize only requests created under the current local policy digest and grant ID. Enabling or revoking either mode is a Desktop-local action.

## Authorization and process lifecycle

Host Shell sessions use the current non-elevated Windows user's token. Elevated PLA Desktop processes are refused so an ordinary request cannot accidentally inherit an administrator token. Administrator-token Shell execution is intentionally unsupported; no UAC prompt or implicit elevation is attempted. `runtime.shell_catalog` reports this boundary explicitly.

The initial working directory is a launch context, not a filesystem sandbox. Shell commands can access files, credentials, processes, and network resources available to the current Windows account. Use the AppContainer project sandbox when that narrower boundary is suitable.

Each interactive and one-shot proposal is bound to the proposing conversation and an immutable SHA-256 proposal digest. The Desktop-local policy is stored separately from the public MCP configuration. Reviewed decisions use a one-shot local claim; Trusted/Unrestricted decisions use a one-shot claim bound to the exact policy SHA-256 and grant ID. Runtime rechecks the current policy immediately before launch. Requests created under an older policy are never retroactively auto-authorized, and expired or revoked Trusted grants fall back to Reviewed for new requests. Trusted is valid for 15 minutes, 1 hour or 8 hours and limits the selectable initial root to roots configured when the grant was issued. This root selection is not a filesystem sandbox. Unrestricted remains active until changed locally and permits any configured initial root. Both run as the current non-elevated Windows user. A cross-process file lock serializes Desktop decisions and Runtime state transitions. A durable launch claim prevents replay after an ambiguous start or Runtime restart. Only one active or uncertain Host Shell request/session is admitted at a time. Sessions use ConPTY and a maximum 900-second lifetime.

Switching modes requests cancellation of active Trusted/Unrestricted one-shot commands and termination of interactive sessions launched under the previous policy. Runtime still has to verify process cleanup; uncertain receipts remain visible and block unsafe replay. This cannot undo files changed, credentials exposed, scheduled tasks/services created, or other persistence already established by a command. Because Host Shell deliberately runs with the same Windows user token, a command in Trusted/Unrestricted can also read or modify user-accessible PLA configuration, including the local policy file; the modes are not a security boundary against malicious commands. If the policy file is corrupt or unreadable, automatic execution fails closed; Desktop can explicitly repair it to Reviewed.

Windows Shell processes are assigned to a Job Object with kill-on-close and no breakaway permission. On close/termination Runtime calls `TerminateJobObject`, polls `QueryInformationJobObject` until `ActiveProcesses` reaches zero, and only then reports verified process-tree cleanup. If the query fails or active members remain, the Job handle is still closed as a kill-on-close fallback but the receipt is marked `uncertain`. WSL sessions create a dedicated Linux process group using `setsid`; Runtime captures the group ID before returning the session and verifies group absence after TERM/KILL, then separately verifies the Windows Job Object. If either cleanup cannot be verified, the receipt becomes `uncertain`, blocks new Host Shell admission, and remains visible for local inspection. Detached daemons that deliberately leave the process group are outside this cleanup guarantee and are called out in Desktop UI.

## Durable audit

One-shot receipts record proposal creation, Desktop approval/rejection, interpreter path, execution start, completion status, return code, and output hashes.

Interactive Host Shell receipts additionally record Runtime launch claims, session attachment, session start, input byte counts and SHA-256 hashes (not raw command text), output-read cursor ranges and hashes, resize/close/terminate interactions, process exit code, process-tree cleanup verification, and terminal state. Audit events are bounded per receipt; reaching the capacity blocks further input and marks the audit incomplete. Desktop exposes active sessions and recent completed receipts, including their audit event records.

## Current machine inventory

The development machine used for this implementation reported:

- Windows PowerShell 5.1: available.
- PowerShell 7: not installed.
- CMD: available.
- Git Bash 5.3.15: available.
- WSL executable: installed, but no Linux distribution registered.
- PLA process: non-elevated.

Consequently, this machine can perform real execution tests for PowerShell 5.1, CMD, and Git Bash. WSL and PowerShell 7 are reported as unavailable and are not represented as tested.

## Verification and delivery boundary

Source-level tests cover interpreter discovery, exact WSL distribution selection, WSL bootstrap/cleanup command construction, one-shot CMD and Git Bash execution, PowerShell 5.1 execution, interactive PowerShell/CMD/Git Bash ConPTY roundtrips, Reviewed/Trusted/Unrestricted policy switching, Trusted expiry and scope, Unrestricted persistence, no retroactive authorization, Runtime policy revalidation, owner isolation, Desktop approval, termination, corrupt-policy fail-closed repair, corrupt-receipt fail-closed admission, verified Job Object cleanup, audit persistence, and non-replay behavior. The packaged MCP acceptance script exercises every interpreter that the build machine reports as installed, including composite commands, environment variables, working directories, pipelines, redirection, stdout/stderr, nonzero exits, timeouts, cursor-paged output, cross-conversation isolation, child-process cleanup and Desktop force termination.

The packaged test calls the private Desktop Manager decision entrypoint inside an isolated acceptance fixture. It exercises the same local decision handler as the UI but does not simulate a human click; actual Desktop UI approval and real ChatGPT-page use remain separate acceptance gates.

Source tests are not equivalent to a packaged candidate test. A packaged candidate test is not equivalent to a real logged-in ChatGPT page test. The final release record must report those three gates separately.
