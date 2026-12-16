"""Stage a user-operated V8 diagnostic extension only (no production modifications).
Only already-existing page-reader aggregate counts are made visible in the side panel.
No new permissions, host access, endpoints, requests to the provider, or control decisions.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "build"
PARENT = BUILD / "cos-mode-r5-receipt-isolation-v8"
PIN = "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228"
TARGET = BUILD / "goal-page-read-diagnostic-v8-d1"
MARK = "V8-D1"
CHANGED = {"fiber.js", "content.js", "panel.js", "panel.html", "manifest.json"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(directory):
    return {p.relative_to(directory).as_posix(): sha(p)
            for p in directory.rglob("*") if p.is_file()}


def edit(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f"Anchor expected exactly once: {old[:140]!r}")
    return s.replace(old, new, 1)


def fiber(s):
    return edit(s, "const readStats={sections:0,selected:0,missingFiber:0,missingShell:0,",
                "const readStats={helperBuild:801,sections:0,selected:0,missingFiber:0,missingShell:0,")


def content(s):
    s = edit(s, "    pageRead: null,", """    pageRead: null,
    pageReadVersion: 'V8-D1',
    pageReadAt: 0,
    pageReadState: 'no_scan',""")
    s = edit(s, """    fiberScanToken = null;
    fiberPresent = null;
  }""", """    fiberScanToken = null;
    fiberPresent = null;
    observed.pageRead = null;
    observed.pageReadAt = 0;
    observed.pageReadState = 'no_scan';
  }""")
    s = edit(s, "for (const key of ['sections','selected','missingFiber','missingShell',",
                "for (const key of ['helperBuild','sections','selected','missingFiber','missingShell',")
    s = edit(s, """        if (!Array.isArray(data.rows)) return finish({ rows: new Map(), turns, scanToken: data.scanToken, readStats });""",
                """        readStats.rawTurns = Array.isArray(data.turns) ? Math.min(data.turns.length, FIBER_MAX_TURNS) : 0;
        readStats.validatedTurns = turns.length;
        readStats.invalidTurns = readStats.rawTurns - readStats.validatedTurns;
        if (!Array.isArray(data.rows)) return finish({ rows: new Map(), turns, scanToken: data.scanToken, readStats });""")
    s = edit(s, """          fiberScanToken = null;
        }
        return false;
      }
    }
    if (epoch !== askedEpoch || conversationId !== askedConversation) return false;""",
                """          fiberScanToken = null;
        }
        observed.pageRead = null;
        observed.pageReadAt = Date.now();
        observed.pageReadState = 'no_reply';
        return false;
      }
    }
    if (epoch !== askedEpoch || conversationId !== askedConversation) return false;""")
    s = edit(s, """    if (askedConversation) {
      // Validate ownership per Fiber object, not per scan.""",
                """    let diagnosticConflicts = 0, diagnosticForeign = 0;
    if (askedConversation) {
      // Validate ownership per Fiber object, not per scan.""")
    s = edit(s, """          if (turn?.conversationConflict === true && turn !== ownedPageTurn) return false;
          const pageConversation = concreteConversation(turn.conversationId);
          return !pageConversation || pageConversation === askedConversation || turn === ownedPageTurn;""",
                """          if (turn?.conversationConflict === true && turn !== ownedPageTurn) { diagnosticConflicts++; return false; }
          const pageConversation = concreteConversation(turn.conversationId);
          const allowed = !pageConversation || pageConversation === askedConversation || turn === ownedPageTurn;
          if (!allowed) diagnosticForeign++;
          return allowed;""")
    s = edit(s, "    observed.pageRead = {...answer.readStats, accepted:fiberTurns.size};",
                """    observed.pageRead = {...answer.readStats,
      ownershipConflict:diagnosticConflicts, ownershipMismatch:diagnosticForeign,
      afterOwnership:answer.turns.length, duplicateRejected:answer.turns.length-fiberTurns.size,
      accepted:fiberTurns.size};
    observed.pageReadAt = Date.now();
    observed.pageReadState = readableScan ? 'ok' : 'empty';""")
    return s


PANEL_CODE = r'''
// Diagnostic-only, explicit user action, using the existing extension status route.
// Never render the status response wholesale: it contains other unrelated fields.
function pageReadDiagnosticReport(info, now = Date.now()) {
  const report = { panelBuild: 'V8-D1', contentBuild: null, state: 'not_attached' };
  const page = info?.page;
  if (page?.ok !== true) return report;
  report.contentBuild = page.pageReadVersion === 'V8-D1' ? 'V8-D1' : 'other';
  if (report.contentBuild !== 'V8-D1') { report.state = 'wrong_build'; return report; }
  const allowed = ['no_scan','no_reply','empty','ok'];
  report.state = allowed.includes(page.pageReadState) ? page.pageReadState : 'unknown';
  const stamp = page.pageReadAt;
  if (Number.isSafeInteger(stamp) && stamp > 0 && stamp <= now) report.ageMs = now-stamp;
  const counts = page.pageRead;
  if (!counts || typeof counts !== 'object') return report;
  for (const key of ['helperBuild','sections','selected','missingFiber','missingShell',
    'sectionQueryErrors','coreErrors','displayErrors','noEvidence','rawTurns','validatedTurns',
    'invalidTurns','ownershipConflict','ownershipMismatch','afterOwnership','duplicateRejected','accepted']) {
    const value = counts[key];
    if (Number.isSafeInteger(value) && value >= 0 && value <= 1000000) report[key] = value;
  }
  return report;
}

el("goal-read-diagnostic").addEventListener("click",async()=>{
  const run=el("goal-read-diagnostic"), text=el("goal-read-report"), copy=el("copy-goal-read"),
    status=el("goal-read-message");
  run.disabled=true;text.hidden=true;copy.hidden=true;text.value="";
  status.textContent="Reading V8-D1 local diagnostic counters...";
  try {
    const info=await chrome.runtime.sendMessage({type:"tabStatus"});
    const report=pageReadDiagnosticReport(info);
    text.value=JSON.stringify(report,null,2);text.hidden=false;copy.hidden=false;
    status.textContent="Copy the anonymous counters below after the test response finishes.";
  } catch {
    status.textContent="No extension status. Keep the test tab active and retry.";
  } finally {run.disabled=false;}
});
el("copy-goal-read").addEventListener("click",async()=>{
  const text=el("goal-read-report"),status=el("goal-read-message");
  try {await navigator.clipboard.writeText(text.value);status.textContent="Copied.";}
  catch {text.focus();text.select();status.textContent="Press Ctrl+C to copy.";}
});
'''

PANEL_HTML = """    <details class="layout-help" open><summary>Goal diagnostic V8-D1 (experiment only)</summary>
      <p>Counts from the existing page reader only; no conversation text, IDs, tool arguments, results or account details in this report.</p>
      <button id="goal-read-diagnostic" type="button">Read Goal diagnostic</button>
      <button id="copy-goal-read" type="button" hidden>Copy diagnostic</button>
      <textarea id="goal-read-report" aria-label="Goal diagnostic" readonly hidden></textarea>
      <div id="goal-read-message" role="status" class="muted"></div>
    </details>
"""


def panel(s):
    return edit(s, 'el("layout-diagnostic").addEventListener("click",async()=>{',
                PANEL_CODE + '\nel("layout-diagnostic").addEventListener("click",async()=>{')


def html(s):
    return edit(s, '    <details class="layout-help"><summary>内置模式引擎</summary>',
                PANEL_HTML + '    <details class="layout-help"><summary>内置模式引擎</summary>')


def manifest(s):
    return edit(s, '"version_name": "PLA Browser Companion / Mode engine 2.1.56"',
                '"version_name": "PLA Browser Companion / Goal diagnostic V8-D1 (local only)"')


def main():
    manifest_path = PARENT / "PLA_COS_BACKEND_STAGE.json"
    if sha(manifest_path) != PIN:
        raise RuntimeError("V8 source manifest does not match")
    parent_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert parent_manifest["r5_pair_protocol"] == 16
    base = PARENT / "extension"
    original = inventory(base)
    if original != parent_manifest["extension_sha256"]:
        raise RuntimeError("V8 extension inventory mismatch")
    if TARGET.exists():
        raise FileExistsError(f"Refuse to overwrite {TARGET}")
    with tempfile.TemporaryDirectory(prefix="goal-diagnostic-", dir=BUILD) as name:
        temp = Path(name)
        dest = temp / "extension"
        shutil.copytree(base, dest)
        for filename, patch in {
            "fiber.js":fiber, "content.js":content, "panel.js":panel,
            "panel.html":html, "manifest.json":manifest}.items():
            path = dest / filename
            source = path.read_text(encoding="utf-8")
            path.write_text(patch(source), encoding="utf-8", newline="\n")
        result = inventory(dest)
        assert original.keys() == result.keys()
        actual = {p for p in original if original[p] != result[p]}
        assert actual == CHANGED, actual
        a = json.loads((base/"manifest.json").read_text(encoding="utf-8"))
        b = json.loads((dest/"manifest.json").read_text(encoding="utf-8"))
        assert {k:v for k,v in a.items() if k!="version_name"} == {k:v for k,v in b.items() if k!="version_name"}
        for filename in ["fiber.js","content.js","panel.js"]:
            subprocess.run(["node","--check", str(dest/filename)], check=True)
        subprocess.run(["node",str(HERE/"test_goal_page_read_diagnostic.cjs"),str(base),str(dest)],check=True)
        meta = {"status":"diagnostic_only_not_for_release","build":MARK,"parent_manifest_sha256":PIN,
                "changed_files":sorted(actual),"extension_sha256":result,
                "permissions_changed":False,"pair_protocol":16,"live_acceptance":"pending"}
        (temp/"DIAGNOSTIC_ONLY.json").write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8")
        # Same-volume, no overwrite; independent extension directory only.
        TARGET.mkdir()
        shutil.move(str(dest), str(TARGET/"extension"))
        shutil.move(str(temp/"DIAGNOSTIC_ONLY.json"), str(TARGET/"DIAGNOSTIC_ONLY.json"))
    print(f"PASS pinned inventory ({len(original)} files), exact five-file delta, permissions/key/protocol unchanged")
    print(TARGET/"extension")


if __name__ == "__main__":
    main()

