# PLA UI R3 — dual-source tool activity

R3 derives from the verified `pla-ui-2` CoS 2.1.56 resource and only changes the
extension's `fiber.js`, `content.js`, and `overlay.css`. The manifest, backend,
Bridge, mode port, Goal/Plan/Loop algorithms and executable resources remain
byte-identical. The existing installed R2 and R2 installer are not replaced.

## Implementation and scope

- The original bounded Fiber reader keeps its original default/recorder path.
  A separate optional display projection reuses its classic request/result
  matching and typed turn reading for PLA and CoS. Source identifiers are
  disclosure-only; they do not grant permission, broaden mode ownership,
  signal a completed Goal, or confirm execution.
- Actual tool names and whether a response is observed are rendered with the
  original CoS stream row and adjacent-call disclosure functions. PLA's existing
  theme tokens style an additive per-turn activity section, with counts by source.
- The display requires an exact concrete conversation and mounted turn descriptor,
  rejects conflicting or duplicate identities, and leaves native messages and
  composer intact. Helper/temporary routes and unproven turns are not shown.
- A response is not necessarily success. Unmatched calls remain unconfirmed;
  no argument values or result content are copied from Fiber, and no execution
  duration or result is invented. Rich local task details remain in the existing
  PLA diagnostic/side panel. No independent CoS service is contacted for details.
- Presentation errors clear the optional overlay rather than failing the mode
  loop. The paired Fiber protocol revision was raised from 22 to 23 to prevent
  stale content/helper pairs after extension reload.

## Reproduce and check

Generate a new independent resource using the verified R2 candidate:

```powershell
.\.desktop-build\venv\Scripts\python.exe .\browser_extension\cos_mode\stage_tool_activity.py --source .\browser_extension\build\cos-mode-portable-stage-8-ui-r2 --output .\browser_extension\build\cos-mode-portable-stage-8-ui-r3-final
node .\browser_extension\cos_mode\test_tool_activity.cjs .\browser_extension\build\cos-mode-portable-stage-8-ui-r3-final
```

The local mode candidate builder runs the existing acceptance gates plus
`packaged-tool-activity.log` for R3. R3 uses the distinct release directory
`dist/desktop-local-mode-candidate-ui-r3`. Never overwrite or reload a live mode
task merely to run this test.

## Real signed-in acceptance (pending)

After the independent R3 installer is successfully built and checked, wait for
any current mode task to finish, exit Desktop, install to the existing PLA
directory, launch Desktop, reload the existing extension in Chrome and open a
new independent chat. Use one harmless PLA read-only diagnostic and one harmless
CoS read-only tool call in that chat, including two repeated calls to verify
distinct rows. Check source, tool name, group expansion, returned/unconfirmed
status, light/dark palette and narrow layout. Switch chat and confirm no leaked
activity, native draft unchanged, and original controls remain available.
Repeat the Goal three-stage, Plan confirm/cancel, and Loop stop acceptance from
the R2 delivery instructions. The isolation test does not establish real account
compatibility or Goal completion.
