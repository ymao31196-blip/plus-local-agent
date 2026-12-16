# Live acceptance: CoS 2.1.56 / PLA presentation

**Superseded development procedure.** The two-extension peer experiment below
is retained only to reproduce phase 4. Do not install both extensions for the
current project. See `BACKEND_INTEGRATION.md` for the phase 6 build and limits.

This is a manual, opt-in development acceptance procedure, not a release.
The isolated backend test has passed. No real ChatGPT account has been
operated by the test, and the live desktop has only been identified using
its public /hello route.

## Do not run during an active production Goal or Loop

The source-based CoS fork preserves upstream permissions, automatic pairing,
session recording, browser recovery, and the app's selected-browser policy.
It can take real actions. Loading it is a decision to activate the existing
CoS feature set, not merely to install a cosmetic PLA control. Never run two
CoS recorders in the same profile/document or open the same test conversation
in different drivers.

1. Finish or deliberately stop other active tasks. Prefer a separate browser
   profile for the acceptance test and keep the existing installation intact.
   Do not copy cookie databases, session tokens, or pairing credentials.
   From the repository root, run the phase 5 launcher in PowerShell:

   ```powershell
   powershell.exe -NoProfile -File browser_extension/cos_mode/launch_live_acceptance.ps1
   ```

   This checks the exact staged file hashes, manifest identity and public CoS
   bridge version. Add `-Launch` to open the dedicated Chrome extensions page.
   The launcher does not install, pair, log in or submit any chat messages.
   It reuses `%LOCALAPPDATA%\PLA-CoS-Live-Acceptance\Chrome-2.1.56` and never
   deletes that profile; any later manual login remains in that profile until
   the user removes it. No remote debugging is enabled. If execution policy
   blocks the script, review the file before choosing a process-local policy.
2. From the user-controlled browser's extensions management page in that
   profile, load the unpacked directories under the already built
   `browser_extension/build/cos-mode-peer-stage-4-v2156/`:
   `cos-extension` and `pla-extension`. Do not load these on top of an old
   PLA extension with the same ID or an original CoS extension in that profile.
3. Allow CoS to connect through its own normal workflow. Confirm its popup
   reports connection to the intended 2.1.56 desktop. Login to ChatGPT
   manually if needed. If CoS has chosen a different browser, do not override
   this policy merely to make the test green; review the configured browser
   and decide when other tasks are idle.
4. In the fork's popup, enable the explicit PLA authorization and copy the
   displayed CoS extension ID. In PLA's side panel, select the CoS mode
   engine and save that ID. Neither action transfers a bridge credential.
5. Open **a new disposable ordinary conversation** in this profile. Send one
   harmless question manually and wait for a final response. Do not use the
   current development conversation or one with active local tools.
6. Verify PLA reports the current CoS state. Use a short, bounded goal
   (e.g., first manually send `Reply READY only.` and wait for a final reply;
   then set the goal to output STEP-1 and STEP-2 in separate replies, stop
   when both are present, and use no tools, files or internet). The genuine
   CoS configured provider may consume
   credits or usage. If it is not configured, stop at the unavailable state.
7. Observe the actual lifecycle: goal saved, one durable decision, one
   continuation if needed, final completion and no extra send after stop.
   A provisional objective ID may be refused with `chat_still_working`;
   verify the real durable completed turn is subsequently picked up, not
   that the same invalid ID is retried indefinitely. Check for no duplicate
   messages, no cross-chat writes, and clear recovery after a navigation.
8. Stop the mode explicitly, verify the current chat is off in CoS, then
   revoke PLA authorization. Revoking the peer alone does not stop an
   already active CoS run. Remove only the test-profile unpacked extensions
   after confirming no test task is still running. Keep the original
   production profile and desktop unchanged.

Record each result as actual behavior, not just UI selection. A loaded peer
port or successful localhost handshake does not prove native send success.
The original CoS UI is retained during this acceptance so the user can
inspect the source engine and use its stop controls. After live acceptance,
remove duplicate mode-only presentation without suppressing native safety
controls. Plan must use the actual CoS desktop planning/queue path.
