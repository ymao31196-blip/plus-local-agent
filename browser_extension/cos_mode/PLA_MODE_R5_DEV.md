# PLA R5 workflow development stage

Status: independent source/bundle and offline fixtures. Not installed, not a full
portable release artifact. The R4 resource, Desktop Manager, Runtime, Broker,
Task Store, and existing installed instances remain untouched.

## Reproduction (new paths only)

From the repository root (use fresh output paths if these exist):

```powershell
python browser_extension/cos_mode/stage_mode_status_r5.py --source browser_extension/build/cos-mode-portable-stage-8-ui-r4-final --output browser_extension/build/cos-mode-r5-dev-status
python browser_extension/cos_mode/stage_mode_settings_r5.py --backend browser_extension/build/cos-mode-plan-stage-7-r3 --ui browser_extension/build/cos-mode-r5-dev-status --output browser_extension/build/cos-mode-r5-dev-settings-v2
python browser_extension/cos_mode/stage_mode_rounds_r5.py --source browser_extension/build/cos-mode-r5-dev-settings-v2 --baseline browser_extension/build/cos-mode-plan-stage-7-r3 --output browser_extension/build/cos-mode-r5-dev-final
node browser_extension/cos_mode/test_mode_status_r5.cjs browser_extension/build/cos-mode-r5-dev-final
node browser_extension/cos_mode/test_auto_app_r5.cjs browser_extension/build/cos-mode-r5-dev-final
python browser_extension/cos_mode/test_mode_settings_r5.py --stage browser_extension/build/cos-mode-r5-dev-final --baseline browser_extension/build/cos-mode-plan-stage-7-r3
```

## Behavior

- The existing white PLA strip owns its right-hand disclosure, including the
  empty-tool state; the left-hand connection/monitor control opens the panel.
  Verified calls remain visible through empty scans and brief Fiber loss.
  Explicit conflicts/duplicates and route changes discard the snapshot.
- Native generation prioritizes tools. Between turns the original CoS stage
  projection displays Goal/Loop progress, including the unsent draft and
  terminal distinction. Plan reports the actual preview/admission receipt,
  not fabricated execution or completion. Mode and tool history can be
  inspected together. The old gray card is retained if the PLA strip is not
  mounted and visibly claiming that conversation/stage.
- Settings are read/written through the authenticated mode engine. Only
  workflow prompt/model/effort/stage/round/application fields are accepted.
  A revision check prevents stale panels from clobbering other edits.
  Model changes require an observed catalogue choice. Existing CoS fallback
  when a model is not available is retained.
- Plan uses the editable original planner instruction, with a fixed output
  protocol and enforced stage maximum. Generated continuations default to
  no app mention. The opt-in PLA chip requires the exact previously verified
  PLA app ID in current page system hints; a same name, unknown ID, ambiguous
  label or missing app cannot produce the chip. This is not a connector proof
  or an execution grant. Recovery/worker and ordinary human sends keep their
  existing behavior; decision helpers remain attachment-free.
- The upper bounds on Goal and Loop are independently optional (blank =
  unlimited). The opening objective message is not a follow-up. The budget is
  scoped to the chat and mode activation; the limit can be increased without
  resetting confirmed rounds. An explicit new activation or a changed
  objective starts a new budget. A reservation is durably recorded before
  the authorized native Send. Only the exact native new-user-row/request
  receipt confirms it; a duplicate confirmation is a no-op. Ordinary ACKs
  (including retired/failed drafts) do not count. An unresolved receipt
  blocks further automatic sends: it must not be mistaken for either failure
  or success, nor replayed. If a process crashed before any durable receipt,
  inspect the chat before explicitly starting a new mode. Existing upstream
  reply-expiry and manual-recovery rules remain in place.
- The new round protocol header distinguishes the staged companion from older
  extension builds. Do not mix old extension and new engine. Both should be
  packaged together after coordination, not copied over a running install.
- `humanReply()` and its following original source are unchanged.

## Integration boundary and remaining real-world acceptance

The development manifest inventories the copied sources and extension and
hashes the isolated engine bundle. It is intentionally not the Manager's
portable production manifest. To deliver it to the installed product, merge
these small, guarded staging changes into the shared packaging lineage after
the concurrent branch is ready, generate the release manifest, and verify on a
real account. The test fixture exercises a real isolated Electron sidecar,
real browser-helper queue, synthetic user/assistant events and synthetic
model/receipt results, not a user's live ChatGPT account. Actual model list,
native tool and app chip insertion, cross-window workflow delivery, and
user-facing restart/upgrade still require installed-unit acceptance. PLA
does not expose CoS session_finish, so the original finish-only tool workflow
is not a separate new mode or independently tested here.
