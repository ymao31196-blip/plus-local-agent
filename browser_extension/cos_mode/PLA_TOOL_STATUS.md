# PLA Desktop 1.3.0 — UI R4 / pla-ui-4

## Display-only correction

The tool activity list belongs to the current visible ChatGPT document, not
to a manually selected local Runtime conversation. The existing PLA composer
status strip displays the latest observed PLA or CoS tool, a return-evidence
label, and a disclosure for the current conversation's call records.

* The left PLA connection control still opens the PLA panel.
* The right control toggles the activity disclosure when verified current-page
  calls exist; otherwise it opens the original runtime panel.
* Runtime pairing is not required to read or display tool activity. It remains
  authoritative for backend task control, and pairing diagnostics remain in
  the side panel.
* Requests and returns retain the R3 pinned Fiber source/identity association.
  `answered` means a verified return was observed, not that execution succeeded.
* A fresh or unresolved route, a conflicting identity, a duplicated call ID,
  or a missing source must not borrow activity from another conversation.
* Only ordinary ChatGPT conversations with an identifiable route are shown;
  temporary, judge, and unresolved conversations fail closed.
* No raw argument or return payload is exposed by the display projection.
  Original CoS disclosure rendering is reused; no tool blocks are appended to
  native chat history.

## Acceptance

`node browser_extension/cos_mode/test_tool_status.cjs <resource-directory>`
uses actual staged source and renderer with isolated synthetic DOM evidence.
It must pass before an R4 installer can be published as a local candidate.
The installer remains local-test-only, with normal packaging/security gates.

On installed R4, reload the existing PLA extension. Create two ordinary
independent test chats; execute a safe read-only PLA call in one and a safe
read-only CoS call in the other. Verify the right-hand composer strip shows
each chat's own source/name and only the return status supported by evidence.
Open and collapse details, switch chats, refresh, check dark/light and narrow
viewport, and verify the native draft stays intact. The left-hand button must
still open the PLA side panel. With no matched local Runtime session, the
tools should still appear as soon as valid Fiber evidence is available.

Real authenticated-page visual and mode acceptance is separate from the
isolated regression and packaging test results.
