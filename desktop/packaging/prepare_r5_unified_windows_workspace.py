"""Prepare an independent, pinned R5 delivery build with NTFS identity fixes.

Only named files in a newly captured private workspace are changed.
Use the reviewed Guard V3 lineage, the stronger parallel handle comparison,
and for V4 a native Windows ChangeTime helper; never replace or edit the
shared Runtime or an existing workspace.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from prepare_r5_build_workspace import ROOT, MARKER, prepare, safe_read, sha

CANDIDATE = "browser_extension/build/cos-mode-r5-human-pause-delivery-v2"
MANIFEST = "PLA_COS_BACKEND_STAGE.json"
PIN = "61e0d23fb48adee7a182e5290fe73ce385d53bff82fa236848bb3ae10f65864f"
REPAIR_CANDIDATE = "browser_extension/build/cos-mode-r5-human-pause-receipt-repair-v2"
REPAIR_PIN = "385c9b669a4314bf786de4478b351bb4f69741850281e19774fc682a9df1bb62"
DISPLAY_CANDIDATE = "browser_extension/build/cos-mode-r5-display-ownership-v4"
DISPLAY_PIN = "aa241fc645d39f0e63e5f80a8c98ae0ae4da1de18d97d666c4a136e4cba6fab6"
PAGE_ISOLATION_CANDIDATE = "browser_extension/build/cos-mode-r5-page-isolation-v5"
PAGE_ISOLATION_PIN = "77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42"
OBSERVER_LIFECYCLE_CANDIDATE = "browser_extension/build/cos-mode-r5-observer-delivery-v7"
OBSERVER_LIFECYCLE_PIN = "e937d7fe92d5b5e2623c158110f5a279f82b484e5a35d1dd55b8d7187d9e76a9"
RECEIPT_ISOLATION_CANDIDATE = "browser_extension/build/cos-mode-r5-receipt-isolation-v8"
RECEIPT_ISOLATION_PIN = "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228"
SANDBOX = "src/execution/sandbox_project.py"
CHECKPOINT = "src/runtime/file_publication_checkpoints.py"
HANDLE_SOURCE = "desktop/packaging/r5_windows_handle_stat.py"
HANDLE_TARGET = "src/runtime/windows_file_identity.py"
BASELINE = {
    SANDBOX: "af1ebedf47920b5b96a65cdc795291ae649fd74883c0d1b101911d16ad9cba09",
    CHECKPOINT: "4d43868928692a6e53233b00e9601d1be3de4dbE98aa311441e60a07c97e261d".lower(),
}
GUARD = {
    SANDBOX: "c6a8440fc475d334ba6b7d11845078dbd487156c9f0f1e74638dd117556043b7",
    CHECKPOINT: "24ed2d8c5af02345d38e1fd6364605d8963d9845492fba5d370012454f617864",
}
PARALLEL_SANDBOX = "fb6b465d48eb108cfb2ca78b31f19f7e23b8f9aec5c0bb4c76f225b46cc0671d"
GUARD_ROOT = ".desktop-build/r5-ws/69014fd93754"
PARALLEL_ROOT = ".desktop-build/r5-ws/e9baeee7b363"


def checked(root: Path, name: str, digest: str) -> bytes:
    root = root.resolve(strict=True)
    data = safe_read(root, name)
    if sha(data) != digest:
        raise ValueError(f"Reviewed input changed: {root / name}; coordinate source ownership first")
    return data


def patch_checkpoint(raw: bytes) -> bytes:
    """Retain full handle ctime and byte hashing; compare only stable path IDs
    against a handle where Windows lstat change-time metadata can be stale."""
    s = raw.decode("utf-8")
    nl = "\r\n" if "\r\n" in s else "\n"
    if nl == "\r\n":
        s = s.replace("\r\n", "\n")

    def edit(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise ValueError("Checkpoint source anchor drift")
        s = s.replace(old, new, 1)

    edit('''def file_evidence(path: Path):
    """Fail closed on non-ordinary files, changing reads or inaccessible paths."""''',
         '''def _file_snapshot_stat(path, before):
    """Validate an ordinary pathname against a fresh handle on Windows.

    Compare stable path identity around opening; use full fstat change times
    for all before/during/after content checks (including same-size rewrites).
    """
    if not _ordinary(before, stat.S_ISREG):
        raise ValueError("Destination is not an ordinary file")
    if os.name != "nt":
        return before

    def path_identity(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns,
                getattr(st, "st_birthtime_ns", None))

    with path.open("rb") as handle:
        actual = os.fstat(handle.fileno())
        after = path.lstat()
        if (not _ordinary(actual, stat.S_ISREG) or not _ordinary(after, stat.S_ISREG)
                or path_identity(before) != path_identity(actual)
                or path_identity(after) != path_identity(actual)):
            raise RuntimeError("Destination changed while opening")
        return actual


def file_evidence(path: Path):
    """Fail closed on non-ordinary files, changing reads or inaccessible paths."""''')
    edit('''    if not _ordinary(before, stat.S_ISREG):
        raise ValueError("Destination is not an ordinary file")
    digest = hashlib.sha256()''',
         '''    before = _file_snapshot_stat(path, before)
    digest = hashlib.sha256()''')
    edit('''        if _fingerprint(os.fstat(handle.fileno())) != _fingerprint(before):
            raise RuntimeError("Destination changed while opening")''',
         '''        opened = os.fstat(handle.fileno())
        if not _ordinary(opened, stat.S_ISREG) or _fingerprint(opened) != _fingerprint(before):
            raise RuntimeError("Destination changed while opening")''')
    edit('''        if _fingerprint(os.fstat(handle.fileno())) != _fingerprint(before):
            raise RuntimeError("Destination changed while reading")
    after = path.lstat()''',
         '''        observed = os.fstat(handle.fileno())
        if not _ordinary(observed, stat.S_ISREG) or _fingerprint(observed) != _fingerprint(before):
            raise RuntimeError("Destination changed while reading")
    after = _file_snapshot_stat(path, path.lstat())''')
    return s.replace("\n", nl).encode("utf-8")


def patch_native_change_time(raw: bytes, name: str) -> bytes:
    """Upgrade only V4's existing private identity overlay."""
    s = raw.decode("utf-8")
    nl = "\r\n" if "\r\n" in s else "\n"
    s = s.replace("\r\n", "\n")
    def edit(old, new, count=1):
        nonlocal s
        if s.count(old) != count:
            raise ValueError(f"Unexpected native handle anchor in {name}: {old}")
        s = s.replace(old, new)

    edit("from __future__ import annotations\n", "from __future__ import annotations\n\nfrom runtime.windows_file_identity import handle_stat\n")
    if name == SANDBOX:
        edit("os.fstat(handle.fileno())", "handle_stat(handle)")
        edit("os.fstat(src.fileno())", "handle_stat(src)", 2)
    elif name == CHECKPOINT:
        edit("os.fstat(handle.fileno())", "handle_stat(handle)", 3)
    else:
        raise ValueError("Unexpected native handle overlay target")
    return s.replace("\n", nl).encode("utf-8")


def create(root: Path, label: str, wheel: Path, *, copy_cache=True, receipt_repair=False, display_delivery=False, page_isolation=False, observer_lifecycle=False, receipt_isolation=False) -> Path:
    root = root.resolve(strict=True)
    if sha((root / CANDIDATE / MANIFEST).read_bytes()) != PIN:
        raise ValueError("Unified R5 candidate manifest changed")
    if sum((receipt_repair, display_delivery, page_isolation, observer_lifecycle, receipt_isolation)) > 1:
        raise ValueError("Select only one pinned candidate")
    if receipt_isolation:
        candidate_pin, candidate = RECEIPT_ISOLATION_PIN, RECEIPT_ISOLATION_CANDIDATE
        display_delivery = True
    elif observer_lifecycle:
        candidate_pin, candidate = OBSERVER_LIFECYCLE_PIN, OBSERVER_LIFECYCLE_CANDIDATE
        display_delivery = True
    elif page_isolation:
        candidate_pin, candidate = PAGE_ISOLATION_PIN, PAGE_ISOLATION_CANDIDATE
        # Preserve every V4 private Windows identity / Guard V3 check.
        display_delivery = True
    elif display_delivery:
        candidate_pin, candidate = DISPLAY_PIN, DISPLAY_CANDIDATE
    elif receipt_repair:
        candidate_pin, candidate = REPAIR_PIN, REPAIR_CANDIDATE
    else:
        candidate_pin, candidate = PIN, CANDIDATE
    if sha((root / candidate / MANIFEST).read_bytes()) != candidate_pin:
        raise ValueError("Pinned R5 receipt repair candidate manifest changed")
    shared = {name: checked(root, name, digest) for name, digest in BASELINE.items()}
    for name, digest in GUARD.items():
        checked(root / GUARD_ROOT, name, digest)
    sandbox = checked(root / PARALLEL_ROOT, SANDBOX, PARALLEL_SANDBOX)
    checkpoint = patch_checkpoint(shared[CHECKPOINT])
    target = prepare(root, label, wheel, copy_cache=copy_cache)
    marker = target / MARKER
    record = json.loads(marker.read_text(encoding="utf-8"))
    if target.parent != (root / ".desktop-build/r5-ws") or target.resolve() != target:
        raise ValueError("Unexpected private build workspace")
    updates = {SANDBOX: sandbox, CHECKPOINT: checkpoint}
    if display_delivery:
        updates = {name: patch_native_change_time(data, name) for name, data in updates.items()}
    for name, data in updates.items():
        checked(target, name, BASELINE[name])
        checked(root, name, BASELINE[name])
        (target / name).write_bytes(data)
        checked(target, name, sha(data))
        record["files"][name] = sha(data)
    if display_delivery:
        helper = safe_read(root, HANDLE_SOURCE)
        checked(target, HANDLE_SOURCE, sha(helper))
        if (root / HANDLE_TARGET).exists() or (target / HANDLE_TARGET).exists():
            raise ValueError("Native identity helper target already exists")
        with (target / HANDLE_TARGET).open("xb") as f:
            f.write(helper)
        checked(target, HANDLE_TARGET, sha(helper))
        record["files"][HANDLE_TARGET] = sha(helper)
        updates[HANDLE_TARGET] = helper
    record["r5_windows_identity"] = {
        "version": 2 if display_delivery else 1,
        "scope": "private-snapshot-only",
        "candidate_manifest_sha256": candidate_pin,
        "source_baseline_sha256": BASELINE,
        "guard_v3_reviewed_sha256": GUARD,
        "parallel_sandbox_sha256": PARALLEL_SANDBOX,
        "resolved_sha256": {name: sha(data) for name, data in updates.items()},
        "method": ("ordinary-path identity + full native Windows ChangeTime handle fingerprint + byte hash"
                   if display_delivery else "ordinary-path identity + full same-source handle fingerprint + byte hash"),
        "builder_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }
    marker.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return target


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--label", required=True)
    p.add_argument("--wheel", required=True, type=Path)
    p.add_argument("--no-cache", action="store_true")
    candidate = p.add_mutually_exclusive_group()
    candidate.add_argument("--receipt-repair", action="store_true")
    candidate.add_argument("--display-delivery", action="store_true")
    candidate.add_argument("--page-isolation", action="store_true")
    candidate.add_argument("--observer-lifecycle", action="store_true")
    candidate.add_argument("--receipt-isolation", action="store_true")
    args = p.parse_args()
    print(create(ROOT, args.label, args.wheel, copy_cache=not args.no_cache,
                 receipt_repair=args.receipt_repair, display_delivery=args.display_delivery, page_isolation=args.page_isolation,
                 observer_lifecycle=args.observer_lifecycle, receipt_isolation=args.receipt_isolation))
