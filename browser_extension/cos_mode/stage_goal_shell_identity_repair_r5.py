"""V8-F1 experimental exact identity compatibility, staged separately from production.

Fix only the live-observed shellIdMismatch rejection, using identities already used
by the existing DOM and typed model readers. Never use position as ownership,
relax final/receipt gates, or introduce page access. The actual page variant has
not been proven until the human-run D2/F1 comparison.
"""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from stage_goal_page_read_diagnostic import HERE, BUILD, inventory, sha, edit, CHANGED

PARENT=BUILD/"goal-page-read-diagnostic-v8-d2"
PIN="41db512ac6c4e3ef1db6816ed86627a4a2c930b3205c44aec5c1255ac7a0de02"
TARGET=BUILD/"goal-shell-identity-repair-v8-f1"
COUNTERS=("shellOuterIdentity","shellUserIdentity","shellSearchPositional",
          "shellOuterNotUnique","shellNoStableOuter","shellAlternateUnproven")

IDENTITY=r'''
  // A search index key can be positional; it is not transcript identity.
  // Keep the previous exact entry path. Only recover a mismatched search key
  // using a unique, real UUID on this very section and an exact mounted model
  // identity. A user-anchor alias requires the first typed user, list membership
  // and no contradictory IDs; it is not inferred from neighboring turns.
  function shellIdentity(entry, searchKey, outerKey, outerUnique, readStats) {
    if (entry.id === searchKey) return searchKey;
    const positional = /^fallback-turn-\d+$/.test(searchKey);
    if (positional) readStats.shellSearchPositional++;
    if (!outerUnique) { readStats.shellOuterNotUnique++; return null; }
    if (typeof outerKey !== 'string' ||
        !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(outerKey)) {
      readStats.shellNoStableOuter++; return null;
    }
    if (entry.id === outerKey) { readStats.shellOuterIdentity++; return outerKey; }
    if (positional && typeof entry.id === 'string' && entry.id &&
        Array.isArray(entry.turn.messageIds) && entry.turn.messageIds.includes(outerKey)) {
      const users = entry.turn.items.filter(item => item?.type === 'user-message');
      const first = users[0];
      const userId = str(first?.messageId) || str(first?.serverMessageId);
      const contradictory = first?.messageId && first?.serverMessageId &&
        first.messageId !== first.serverMessageId;
      const exact = users.filter(item =>
        item.messageId === outerKey || item.serverMessageId === outerKey);
      if (userId === outerKey && !contradictory && exact.length === 1) {
        readStats.shellUserIdentity++;
        return outerKey;
      }
    }
    readStats.shellAlternateUnproven++;
    return null;
  }
'''


def fiber(s):
    s=edit(s,"  function shellTurnSource(fiber, section, turnId, readStats) {",
        IDENTITY+"\n  function shellTurnSource(fiber, section, turnId, readStats, outerKey = null, outerUnique = false) {")
    s=edit(s,"""    if (entry.id !== turnId) return reject('shellIdMismatch');
    if (entry.turn.items.length > MAX_TURN_ITEMS) return reject('shellItemLimit');""",
        """    if (entry.turn.items.length > MAX_TURN_ITEMS) return reject('shellItemLimit');
    const pageTurnId = shellIdentity(entry, turnId, outerKey, outerUnique, readStats);
    if (!pageTurnId) return reject('shellIdMismatch');""")
    s=edit(s,"    return { entry, place, messages, calls, slots, callSources, executionIds, images,",
        "    return { entry, place, pageTurnId, messages, calls, slots, callSources, executionIds, images,")
    s=edit(s,"""    const groups = [];
    for (let at = 0; at < sections.length; at++) {""",
        """    const groups = [];
    const shellOuterCounts = new Map();
    for (let at = 0; at < sections.length; at++) {""")
    s=edit(s,"""      const id = section.matches?.(SHELL_TURN) ? str(section.querySelector('[data-content-search-turn-key]')?.getAttribute('data-content-search-turn-key')) : str(section.getAttribute('data-turn-id'));""",
        """      const isShell = section.matches?.(SHELL_TURN);
      const outerKey = isShell ? str(section.getAttribute('data-turn-key')) : null;
      if (outerKey) shellOuterCounts.set(outerKey, (shellOuterCounts.get(outerKey) || 0) + 1);
      const id = isShell ? str(section.querySelector('[data-content-search-turn-key]')?.getAttribute('data-content-search-turn-key')) : str(section.getAttribute('data-turn-id'));""")
    s=edit(s,"""        const shell = section.matches?.(SHELL_TURN) ? shellTurnSource(fiber, section, group.turnId, readStats) : null;""",
        """        const outerKey = section.matches?.(SHELL_TURN) ? str(section.getAttribute('data-turn-key')) : null;
        const shell = section.matches?.(SHELL_TURN) ? shellTurnSource(fiber, section, group.turnId, readStats,
          outerKey, group.sections.length === 1 && shellOuterCounts.get(outerKey) === 1) : null;""")
    s=edit(s,"          turnId: group.turnId,","          turnId: shell?.pageTurnId || group.turnId,")
    s=edit(s,"helperBuild:802,sections:0,selected:0,missingFiber:0,missingShell:0,",
        "helperBuild:811,sections:0,selected:0,missingFiber:0,missingShell:0,\n      "+
        ",".join(k+":0" for k in COUNTERS)+",")
    return s


def marked(s):
    if "V8-D2" not in s: raise ValueError("Missing D2 mark")
    return s.replace("V8-D2","V8-F1")


def content(s):
    return edit(marked(s), "'shellMediaCollision'])",
        "'shellMediaCollision',"+",".join(repr(k) for k in COUNTERS)+"])")


def panel(s):
    return edit(marked(s), "'shellMediaCollision',\n    'rawTurns'",
        "'shellMediaCollision',"+",".join(repr(k) for k in COUNTERS)+",\n    'rawTurns'")


def main():
    m=PARENT/"DIAGNOSTIC_ONLY.json"
    if sha(m)!=PIN: raise RuntimeError("D2 manifest mismatch")
    parent=json.loads(m.read_text(encoding="utf-8"))
    base=PARENT/"extension"
    before=inventory(base)
    assert before==parent["extension_sha256"] and parent["pair_protocol"]==16
    if TARGET.exists(): raise FileExistsError(f"Refuse overwrite {TARGET}")
    with tempfile.TemporaryDirectory(prefix="goal-shell-identity-f1-",dir=BUILD) as name:
        temp=Path(name)
        dest=temp/"extension"
        shutil.copytree(base,dest)
        for f,fn in {"fiber.js":fiber,"content.js":content,"panel.js":panel,
                     "panel.html":marked,"manifest.json":marked}.items():
            p=dest/f
            p.write_text(fn(p.read_text(encoding="utf-8")),encoding="utf-8",newline="\n")
        after=inventory(dest)
        assert before.keys()==after.keys()
        changed={k for k in before if before[k]!=after[k]}
        assert changed==CHANGED
        ma=json.loads((base/"manifest.json").read_text(encoding="utf-8"))
        mb=json.loads((dest/"manifest.json").read_text(encoding="utf-8"))
        assert {k:v for k,v in ma.items() if k!="version_name"}=={k:v for k,v in mb.items() if k!="version_name"}
        for f in ("fiber.js","content.js","panel.js"):
            subprocess.run(["node","--check",str(dest/f)],check=True)
        subprocess.run(["node",str(HERE/"test_goal_shell_identity_repair_r5.cjs"),str(base),str(dest)],check=True)
        meta={**parent,"build":"V8-F1","status":"experimental_repair_not_for_release",
              "diagnostic_parent_manifest_sha256":PIN,"extension_sha256":after,
              "changed_files":sorted(changed),"identity_recovery_counters":list(COUNTERS),
              "live_acceptance":"pending"}
        (temp/"DIAGNOSTIC_ONLY.json").write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8")
        TARGET.mkdir()
        shutil.move(str(dest),str(TARGET/"extension"))
        shutil.move(str(temp/"DIAGNOSTIC_ONLY.json"),str(TARGET/"DIAGNOSTIC_ONLY.json"))
    print("PASS F1 exact pinned source change; extension permissions, key and protocol unchanged")
    print(TARGET/"extension")


if __name__=="__main__":
    main()

