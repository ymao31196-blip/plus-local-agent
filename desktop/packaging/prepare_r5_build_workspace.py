"""Copy current reviewed build inputs into a new private R5 build workspace.

No git checkout/worktree/commit, no generated resource reads/copies, no
production data, no build. The source list comes from the current working
tree, including relevant untracked source, not just the last Git commit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import uuid

from prepare_skill_library import SKILL_LIBRARY_SHA256, SKILL_LIBRARY_WHEEL

ROOT = Path(__file__).resolve().parents[2]
MARKER = ".pla-r5-build-workspace.json"
PREFIXES = (
    "src/", "desktop/", "browser_extension/", "provider_manifests/",
    "provider_specs/", "providers/", "discovery_manifests/", "provider_patches/",
)
FILES = {"CHAGENT.md", "LICENSE", "config/skill-library.json", ".gitignore", ".gitattributes"}
GENERATED = {"dist", "build", ".desktop-build", "node_modules", "target", "resources", "gen", "__pycache__", ".provider_envs"}
ARCHIVES = ("python-embed.zip", "tunnel16.zip", "node-22.16.0.zip", "webview2.zip")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def included(name: str) -> bool:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or any(x in GENERATED for x in p.parts[:-1]):
        return False
    if name.startswith("desktop/src-tauri/native/"):
        return False
    if any(x.startswith(".env") for x in p.parts) or ".local." in p.name or p.suffix in {".key", ".pem", ".pfx", ".p12", ".secret"}:
        return False
    return name in FILES or name.startswith(PREFIXES) or (
        name.startswith("docs/desktop-v1") and p.suffix == ".md"
    )


def git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(root), *args])


def source_names(root: Path) -> list[str]:
    # Limit Git traversal itself, not only the result: unrelated untracked
    # test environments may contain deliberately recursive junction fixtures.
    pathspecs = [*PREFIXES, *sorted(FILES), "docs/desktop-v1*.md"]
    names = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
                "--", *pathspecs).decode("utf-8").split("\0")
    return sorted({n for n in names if n and included(n) and (root / n).is_file()})


def safe_read(root: Path, name: str) -> bytes:
    candidate = root / name
    if candidate.resolve() != candidate or root not in candidate.parents or not candidate.is_file():
        raise ValueError(f"Unsafe or vanished source file: {name}")
    return candidate.read_bytes()


def prepare(root: Path, label: str, wheel: Path, *, copy_cache=False) -> Path:
    root = root.resolve(strict=True)
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", label):
        raise ValueError("Expected a fresh labelled local candidate")
    if (root / MARKER).exists():
        raise ValueError("Cannot snapshot an already private build workspace")
    wheel = wheel.resolve(strict=True)
    wheel_bytes = wheel.read_bytes()
    if wheel.name != SKILL_LIBRARY_WHEEL or sha(wheel_bytes) != SKILL_LIBRARY_SHA256:
        raise ValueError("Expected exact reviewed Skill Library wheel")
    revision = git(root, "rev-parse", "HEAD").decode().strip()
    names = source_names(root)
    required = {"desktop/packaging/build.ps1", "desktop/src-tauri/tauri.conf.json",
                "desktop/src-tauri/Cargo.lock", "src/desktop_runtime/entry.py",
                "browser_extension/native/host.py", "browser_extension/cos_mode/verify_mode_ui_delivery.py",
                "browser_extension/cos_mode/test_mode_finish_r5_gate.cjs", "config/skill-library.json"}
    if not required.issubset(names):
        raise ValueError("Incomplete current build source inventory")
    owned_parent = root / ".desktop-build" / "r5-ws"
    if owned_parent.resolve() != owned_parent:
        raise ValueError("Private build root must not be a junction or symlink")
    target = owned_parent / uuid.uuid4().hex[:12]
    target.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for name in names:
        data = safe_read(root, name)
        output = target / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        hashes[name] = sha(data)
    # Reject edits/deletions/additions during the capture. Retain a failed
    # private directory for diagnosis; never delete or change the source.
    if revision != git(root, "rev-parse", "HEAD").decode().strip() or names != source_names(root):
        raise ValueError("Shared source inventory changed during capture; retry with a new workspace")
    for name, digest in hashes.items():
        if sha(safe_read(root, name)) != digest:
            raise ValueError(f"Shared source changed during capture: {name}")
    reviewed = target / "desktop" / "packaging" / "reviewed" / SKILL_LIBRARY_WHEEL
    reviewed.parent.mkdir(parents=True, exist_ok=True)
    if reviewed.exists() and reviewed.read_bytes() != wheel_bytes:
        raise ValueError("Snapshot reviewed wheel differs from selected wheel")
    if not reviewed.exists():
        reviewed.write_bytes(wheel_bytes)
    # Only named download caches, no generated trees or R4 resources. The
    # normal build rechecks each pinned archive before extracting it.
    if copy_cache:
        for name in ARCHIVES:
            source = root / ".desktop-build" / name
            if source.is_file() and source.resolve() == source:
                destination = target / ".desktop-build" / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(source.read_bytes())
    record = {"schema": 1, "source_commit": revision, "source_dirty": True,
              "source_root": str(root), "label": label, "files": hashes,
              "wheel_sha256": SKILL_LIBRARY_SHA256, "publishable": False}
    (target / MARKER).write_text(json.dumps(record, indent=2), encoding="utf-8")
    return target


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--label", required=True)
    p.add_argument("--wheel", required=True, type=Path)
    p.add_argument("--copy-cache", action="store_true")
    a = p.parse_args()
    print(prepare(ROOT, a.label, a.wheel, copy_cache=a.copy_cache))
