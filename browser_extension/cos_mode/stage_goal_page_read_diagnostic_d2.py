"""D1 -> D2: classify the exact existing shell rejection branch, without new page access."""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from stage_goal_page_read_diagnostic import HERE, BUILD, inventory, sha, edit, CHANGED

PARENT = BUILD / "goal-page-read-diagnostic-v8-d1"
PIN = "ee9cd0eef2f369435c980a42b30d6d2f029778c13611747fada08b964cf31df9"
TARGET = BUILD / "goal-page-read-diagnostic-v8-d2"
COUNTERS = ("shellNoEntry", "shellNoTurnId", "shellIdMismatch", "shellItemLimit",
            "shellDuplicateMessage", "shellUserIdMismatch", "shellWorkLimit",
            "shellDuplicateSpare", "shellDuplicateExec", "shellDuplicateCall",
            "shellMediaCollision")


def fiber(s):
    s = edit(s, "function shellTurnSource(fiber, section, turnId) {",
        """function shellTurnSource(fiber, section, turnId, readStats) {
    const reject = key => { readStats[key]++; return null; };""")
    s = edit(s, "    if (!entry || !turnId || entry.id !== turnId || entry.turn.items.length > MAX_TURN_ITEMS) return null;",
        """    if (!entry) return reject('shellNoEntry');
    if (!turnId) return reject('shellNoTurnId');
    if (entry.id !== turnId) return reject('shellIdMismatch');
    if (entry.turn.items.length > MAX_TURN_ITEMS) return reject('shellItemLimit');""")
    s = edit(s, "        if (!remember(id) || (user && item.serverMessageId && item.messageId && item.serverMessageId !== item.messageId)) return null;",
        """        if (!remember(id)) return reject('shellDuplicateMessage');
        if (user && item.serverMessageId && item.messageId && item.serverMessageId !== item.messageId) return reject('shellUserIdMismatch');""")
    s = edit(s, "            if (work > MAX_TURN_ITEMS) return null;",
        "            if (work > MAX_TURN_ITEMS) return reject('shellWorkLimit');")
    s = edit(s, "            if (spare && !remember(spare)) return null;",
        "            if (spare && !remember(spare)) return reject('shellDuplicateSpare');")
    s = edit(s, "            if (!remember(id)) return null; // a repeated identity is never trusted",
        "            if (!remember(id)) return reject('shellDuplicateExec'); // a repeated identity is never trusted")
    s = edit(s, "          if (!remember(id)) return null;\n          if (calls.length",
        "          if (!remember(id)) return reject('shellDuplicateCall');\n          if (calls.length")
    s = edit(s, "    if ([...images.keys()].some(item => seen.has(item.chatGptMessageId))) return null;",
        "    if ([...images.keys()].some(item => seen.has(item.chatGptMessageId))) return reject('shellMediaCollision');")
    s = edit(s, "shellTurnSource(fiber, section, group.turnId) : null;",
        "shellTurnSource(fiber, section, group.turnId, readStats) : null;")
    s = edit(s, "helperBuild:801,sections:0,selected:0,missingFiber:0,missingShell:0,",
        "helperBuild:802,sections:0,selected:0,missingFiber:0,missingShell:0,\n      " +
        ",".join(k+":0" for k in COUNTERS)+",")
    return s


def marked(s):
    if "V8-D1" not in s:
        raise ValueError("Missing D1 build mark")
    return s.replace("V8-D1", "V8-D2")


def content(s):
    return edit(marked(s), "'sectionQueryErrors','coreErrors','displayErrors','noEvidence'])",
        "'sectionQueryErrors','coreErrors','displayErrors','noEvidence',\n          "+
        ",".join(repr(k) for k in COUNTERS)+"])")


def panel(s):
    return edit(marked(s), "'sectionQueryErrors','coreErrors','displayErrors','noEvidence','rawTurns','validatedTurns',",
        "'sectionQueryErrors','coreErrors','displayErrors','noEvidence',\n    "+
        ",".join(repr(k) for k in COUNTERS)+",\n    'rawTurns','validatedTurns',")


def main():
    manifest_path=PARENT/"DIAGNOSTIC_ONLY.json"
    if sha(manifest_path)!=PIN:
        raise RuntimeError("D1 manifest mismatch")
    parent=json.loads(manifest_path.read_text(encoding="utf-8"))
    base=PARENT/"extension"
    before=inventory(base)
    assert before==parent["extension_sha256"]
    assert parent["pair_protocol"]==16
    if TARGET.exists():
        raise FileExistsError(f"Refuse to overwrite {TARGET}")
    with tempfile.TemporaryDirectory(prefix="goal-diagnostic-d2-",dir=BUILD) as name:
        temp=Path(name)
        dest=temp/"extension"
        shutil.copytree(base,dest)
        for fname,patch in {"fiber.js":fiber,"content.js":content,"panel.js":panel,
                            "panel.html":marked,"manifest.json":marked}.items():
            p=dest/fname
            p.write_text(patch(p.read_text(encoding="utf-8")),encoding="utf-8",newline="\n")
        after=inventory(dest)
        assert before.keys()==after.keys()
        changed={k for k in before if before[k]!=after[k]}
        assert changed==CHANGED
        ma=json.loads((base/"manifest.json").read_text(encoding="utf-8"))
        mb=json.loads((dest/"manifest.json").read_text(encoding="utf-8"))
        assert {k:v for k,v in ma.items() if k!="version_name"}=={k:v for k,v in mb.items() if k!="version_name"}
        for f in ("fiber.js","content.js","panel.js"):
            subprocess.run(["node","--check",str(dest/f)],check=True)
        subprocess.run(["node",str(HERE/"test_goal_page_read_diagnostic_d2.cjs"),str(base),str(dest)],check=True)
        meta={**parent,"build":"V8-D2","diagnostic_parent_manifest_sha256":PIN,
              "changed_files":sorted(changed),"extension_sha256":after,"shell_rejection_counters":list(COUNTERS)}
        (temp/"DIAGNOSTIC_ONLY.json").write_text(json.dumps(meta,indent=2)+"\n",encoding="utf-8")
        TARGET.mkdir()
        shutil.move(str(dest),str(TARGET/"extension"))
        shutil.move(str(temp/"DIAGNOSTIC_ONLY.json"),str(TARGET/"DIAGNOSTIC_ONLY.json"))
    print("PASS D2 exact pinned extension delta, permissions/key/protocol unchanged")
    print(TARGET/"extension")


if __name__=="__main__":
    main()

