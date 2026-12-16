# PLA Host Interactive Shell — source implementation record

## Scope

Add a persistent Windows Host Shell session for tasks that genuinely require the current user's installed tools, environment, network access, or files outside an isolated project snapshot. The interpreter registry is shared with one-shot reviewed commands. Keep this path distinct from ordinary allowlisted `runtime.process_session` opens and from the AppContainer project sandbox.

## Request and approval flow

1. The proposing conversation can call `runtime.shell_catalog` to inspect actual interpreter availability, then calls `runtime.host_shell_session_request` with a fixed shell choice (`powershell`, `pwsh`, `cmd`, `git-bash`, or `wsl`), an authorized workspace root, an initial working directory, and an exact WSL distribution when required.
2. Runtime writes a durable proposal containing the conversation owner, resolved working directory, and SHA-256 digest. The request does not start a process.
3. PLA Desktop displays the interpreter name/path, WSL distribution when relevant, resolved directory, 15-minute limit, and explicit warning that the session has the current non-elevated Windows user's actual privileges. The Desktop-local policy can be Reviewed, Trusted or Unrestricted. Reviewed requires approval of this request; Trusted can auto-authorize a request created within the active time-limited grant and its configured-root scope; Unrestricted can auto-authorize requests until the user switches modes locally. Elevated Desktop is refused; administrator-token Shell execution is unsupported and no UAC elevation is attempted.
4. Desktop writes a one-shot decision claim to the durable request record. Policy-backed decisions include the exact local policy digest and grant ID. A supervisor running inside the Runtime process revalidates the active policy and decision owner before starting the session. Keeping the process in Runtime is required because `runtime.process_session` owns the live process handles and conversation binding.
5. `runtime.host_shell_session_status` returns the session ID only to the conversation that proposed it. That conversation uses `runtime.process_session` for incremental output, stdin, and close/terminate operations.
6. Desktop can request termination by request ID. The Runtime supervisor terminates the session and its Job Object process tree. Runtime shutdown also closes all sessions.

## Enforced limits

- Only discovered Windows PowerShell 5.1, PowerShell 7, CMD, Git Bash, or a registered WSL distribution can be selected; no arbitrary executable path.
- ConPTY only; `shell=False` and explicit argument arrays. WSL uses a fixed `wsl.exe` invocation, an explicit Linux working directory, and a dedicated `setsid` process group.
- One active Host Shell session at a time, regardless of authorization mode.
- Hard maximum lifetime: 900 seconds. The session store closes the process tree at expiry.
- PLA/Tunnel control-plane environment variables are not forwarded to the child process. Git Bash receives only the minimal MSYS environment it needs.
- The process is refused when Desktop is elevated. It runs under the current non-elevated Windows user.
- Windows Job Objects use kill-on-close without breakaway permission. Runtime calls `TerminateJobObject` and verifies the kernel's active-process count reaches zero before reporting cleanup success. WSL Linux process-group cleanup is verified separately from the Windows Job Object.
- Session IDs remain bound to the conversation owner recorded at proposal time. A different conversation receives the same generic unavailable response used for other private sessions.
- Reviewed approval is one-shot. Trusted/Unrestricted policy decisions are one-shot claims bound to the policy digest and grant ID. A `.starting` claim prevents duplicate launch; ambiguous claims, changed/expired policies and Runtime restarts are treated as uncertain and are never automatically replayed.
- Existing `SESSION_ALLOWED_PROGRAMS` and ordinary `process_session` open policy are unchanged. A model cannot open PowerShell through the ordinary `action=open` path.

## Security boundary

This is a high-trust local execution session, not an OS sandbox. Trusted limits which configured root may be selected as the initial working directory; that root is still not a filesystem boundary. Commands in every mode can access resources and network services available to the current Windows account. Unrestricted removes the local per-request approval and initial-root trust restriction, but does not elevate the process. Because the child uses the same Windows user token, a Trusted/Unrestricted command can also read or modify user-accessible PLA configuration and establish OS-level persistence. Changing modes requests cancellation of active policy-authorized Shell work, but cannot undo side effects already committed outside the process tree. The Desktop UI states these boundaries before changing modes. The AppContainer project sandbox remains the preferred route when work can be performed in a staged project snapshot without Host privileges.

## Current verification

- Source tests cover inert proposal creation, owner-bound status, digest validation, one-time local approval, policy-backed Trusted/Unrestricted decisions, policy expiry/revocation, no retroactive authorization, Runtime-process revalidation, Desktop termination, uncertain launch non-replay, corrupt-receipt fail-closed admission, verified Job Object cleanup, absence of an MCP policy/approval mutator, and durable interaction audit.
- Real Windows ConPTY roundtrips exercise PowerShell 5.1, CMD and Git Bash; one-shot execution tests exercise the same three interpreters.
- The packaged MCP acceptance script dynamically exercises every interpreter the build machine reports as installed, using the private Desktop Manager decision entrypoint and the Runtime-owned session. It checks composite commands, output paging, cross-conversation isolation, child-process cleanup and Desktop force termination. WSL is tested only if a registered Linux distribution exists. This does not count as a human click in the Desktop UI.
- Previous source baseline: **190 targeted regressions passed**, including **44 interpreter-specific tests**. Current authorization-mode and integration-sensitive regression selection: **111 passed**. Python compilation and JavaScript syntax checks passed.
- Separate AppContainer sandbox regression: **36 passed, 12 skipped, 1 failed**. The single failure requires `PLA_EXECUTION_PYTHON`, which is not configured in the current source-test environment; it is not a Host Shell test.
- No installer was built, installed, or published as part of this source implementation. Real ChatGPT→Tunnel→installed PLA verification remains a separate gate.
