"""Fail-closed Desktop 2.0.0 pre-signing evidence. Never signs or publishes."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import tomllib
import zipfile

try:
    from .stage_desktop_only_mode_engine import (MANIFEST, ordinary, safe_name,
                                                  verify as verify_mode)
    from .verify_desktop_only_nsis import verify_desktop_only_nsis
    from .prepare_skill_library import SKILL_LIBRARY_WHEEL, SKILL_LIBRARY_SHA256
except ImportError:
    from stage_desktop_only_mode_engine import (MANIFEST, ordinary, safe_name,
                                                verify as verify_mode)
    from verify_desktop_only_nsis import verify_desktop_only_nsis
    from prepare_skill_library import SKILL_LIBRARY_WHEEL, SKILL_LIBRARY_SHA256

VERSION = "2.0.0"
MODE_PIN = "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228"
DLL_PIN = "3a7a6170ea840bf2a2a76d05b687b946fcdc8d0cfedfe159012b38f1e8959a7c"
PUBLIC_KEY_PIN = "a82541dd64fd111f19eb3423d3ad6a72d2ce0253c376b006829c755633cf16ca"
ARCHIVES = {
    "python-embed.zip": "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b",
    "tunnel16.zip": "02346814ccd0a9a7a4e6d3d494e225c2befb095ede0c46cbe8d71a8d952acfcc",
    "node-22.16.0.zip": "21c2d9735c80b8f86dab19305aa6a9f6f59bbc808f68de3eef09d5832e3bfbbd",
    "webview2.zip": "56c9f26bdd07916a2d1949fb58a5c7e434dfa1173577dca879206050c4e718db",
}
NODE_PIN = "c5ff4c736112dd483c750fd4149d30c8a116db1a49b8b3ec88be4b65e6c86c19"
RESOURCE_MAP = {"resources/": "resources/", "native/WebView2Loader.dll": "WebView2Loader.dll",
                "icons/icon.ico": "pla-desktop.ico"}
ENDPOINT = "https://github.com/ymao31196-blip/plus-local-agent/releases/latest/download/latest.json"
PREP = ".desktop-build/desktop-stable-preparation"
PROJECT_TEST = "frozen project snapshot, PowerShell/CMD/Python/Git/npm, interactive polling and verified binary publication"
MCP_TESTS = {
    "frozen bundled mode engine starts on isolated port",
    "frozen Desktop Manager starts the packaged Lifecycle Supervisor",
    "frozen component-internal BM25 query retrieval",
    "frozen component-first MCP discovery",
    "frozen file read/create/modify",
    "frozen MCP file creation/read/modification in explicitly authorized external directory",
    "bundled Python controlled process",
    "frozen named-pipe execution runner",
    "frozen transactional two-file changeset",
    "frozen multi-path read and create/delete changeset",
    "frozen capability composition with child receipt and toolchain inspection",
    "frozen glob read, UTF-16 and binary SHA-256 metadata",
    "frozen mixed-encoding atomic edit and native image ResourceLink",
    "packaged browser Provider navigate and semantic inspection",
    "frozen traversal/program/private-path rejection",
    "frozen MCP workspace registration rejects private data even with confirmation",
    "frozen two-client task ownership and missing identity rejection",
    "staged Office provider MCP initialize, PPTX inspect, native image preview and root denial",
    "frozen reviewed Shell one-shot pipelines, redirection, environment, cwd, stdout/stderr, nonzero exit, timeout and exact-rule revocation",
    "frozen shared Shell registry; interactive composite commands, output paging, conversation isolation, Windows Job Object child cleanup, WSL process-group cleanup and Desktop force-termination",
    "packaged Reviewed/Trusted/Unrestricted Desktop Shell authorization across one-shot and interactive execution",
    "frozen AppContainer Runner, PowerShell/Python staged input/output, host write denied, local authorization",
    PROJECT_TEST,
    "packaged Web API authenticated discovery and exact allow-list",
    "packaged Web API rejects missing credentials and unapproved origins",
    "packaged Web API submits and tracks a real local process task",
    "packaged Web API returns a bounded PNG artifact",
    "frozen PDF text extraction with bundled pypdf",
    "frozen bundled mode engine stops with Desktop Manager",
    "frozen Lifecycle Supervisor shuts down cleanly with Desktop Manager",
    "frozen bundled mode engine restarts on isolated port",
    "frozen stop/restart, persistent configuration and Web API token rotation",
    "frozen HTTP restart through Desktop Lifecycle Supervisor",
}
FORBIDDEN = {"pla-browser-host.exe", "native-host.json", "host-config.json"}


def sha(path: Path) -> str:
    ordinary(path)
    before = path.stat()
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    ordinary(path)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino):
        raise ValueError("File changed while hashing")
    return h.hexdigest()


def tree_digest(files: dict) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode()).hexdigest()


def forbidden(name: str) -> bool:
    parts = name.casefold().split("/")
    return ("browser_extension" in parts or any(p in FORBIDDEN for p in parts)
            or any(parts[i:i + 2] == ["mode-engine", "extension"]
                   for i in range(len(parts) - 1)))


def inventory(root: Path, *, desktop_only=False) -> dict:
    if root.resolve(strict=True) != root.absolute():
        raise ValueError("Resource/evidence root traverses a link")
    ordinary(root, directory=True)
    files, seen = {}, set()

    def walk(directory):
        with os.scandir(directory) as it:
            entries = list(it)
        for entry in entries:
            path = Path(entry.path)
            name = path.relative_to(root).as_posix()
            safe_name(name)
            folded = name.casefold()
            if folded in seen or (desktop_only and forbidden(name)):
                raise ValueError("Ambiguous or forbidden Desktop resource: " + name)
            seen.add(folded)
            st = path.lstat()
            if stat.S_ISDIR(st.st_mode):
                ordinary(path, directory=True)
                walk(path)
            else:
                ordinary(path)
                files[name] = {"size": st.st_size, "sha256": sha(path)}
    walk(root)
    return dict(sorted(files.items()))


def pinned(path, expected):
    if sha(path) != expected:
        raise ValueError("Pinned artifact hash mismatch: " + path.name)


def read_json(path):
    ordinary(path)
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_new(path, value):
    # Never overwrite prior evidence. No public paths or secrets in stdout.
    path = Path(path)
    ordinary(path.parent, directory=True)
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.write("\n")


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], timeout=60)


def stable_versions(root):
    desktop = root / "desktop"
    package = read_json(desktop / "package.json")
    lock = read_json(desktop / "package-lock.json")
    config = read_json(desktop / "src-tauri/tauri.conf.json")
    cargo = tomllib.loads((desktop / "src-tauri/Cargo.toml").read_text(encoding="utf-8"))
    cargo_lock = tomllib.loads((desktop / "src-tauri/Cargo.lock").read_text(encoding="utf-8"))
    own = [k["version"] for k in cargo_lock["package"] if k["name"] == "pla-desktop"]
    runtime = re.search(r'^VERSION = "([^"]+)"$', (root / "src/desktop_runtime/config.py").read_text(
        encoding="utf-8"), re.M)
    versions = [package["version"], lock["version"], lock["packages"][""]["version"],
                config["version"], cargo["package"]["version"], *own, runtime.group(1)]
    if len(versions) != 7 or set(versions) != {VERSION}:
        raise ValueError("Expected seven consistent stable Desktop 2.0.0 versions")
    if (config["identifier"] != "io.pla.desktop" or config["bundle"]["targets"] != ["nsis"]
            or config["bundle"]["resources"] != RESOURCE_MAP
            or config["bundle"]["windows"]["nsis"]["installMode"] != "currentUser"
            or package["devDependencies"]["@tauri-apps/cli"] != "2.12.2"
            or lock["packages"]["node_modules/@tauri-apps/cli"]["version"] != "2.12.2"):
        raise ValueError("Stable Desktop packaging contract changed")
    overlay = read_json(desktop / "src-tauri/tauri.updater.conf.json")
    if (overlay["bundle"]["createUpdaterArtifacts"] is not True
            or overlay["plugins"]["updater"]["pubkey"] != ""
            or overlay["plugins"]["updater"]["endpoints"] != [ENDPOINT]):
        raise ValueError("Stable updater template changed")


def source_state(root, expected):
    if root.resolve(strict=True) != root.absolute():
        raise ValueError("Source root traverses a link")
    ordinary(root, directory=True)
    for name in (".pla-r5-build-workspace.json", "DO_NOT_PUBLISH.txt"):
        if (root / name).exists():
            raise ValueError("Private/local-only workspaces cannot become stable candidates")
    if not re.fullmatch("[0-9a-f]{40}", expected):
        raise ValueError("An exact expected source commit is required")
    if (git(root, "rev-parse", "HEAD").decode().strip() != expected
            or git(root, "status", "--porcelain", "--untracked-files=all").strip()):
        raise ValueError("Stable source commit mismatch or dirty worktree")
    stable_versions(root)
    names = git(root, "ls-files", "-z").decode("utf-8").strip("\0").split("\0")
    files, seen = {}, set()
    for name in sorted(names):
        safe_name(name)
        if name.casefold() in seen:
            raise ValueError("Case-colliding source files")
        seen.add(name.casefold())
        path = root / name
        if path.resolve(strict=True) != path:
            raise ValueError("Linked tracked source file: " + name)
        files[name] = sha(path)
    if (git(root, "rev-parse", "HEAD").decode().strip() != expected
            or git(root, "status", "--porcelain", "--untracked-files=all").strip()):
        raise ValueError("Source changed during hash capture")
    return {"version": VERSION, "source_commit": expected,
            "git_tree": git(root, "rev-parse", "HEAD^{tree}").decode().strip(),
            "tracked_files": files, "tracked_sha256": tree_digest(files)}


def snapshot(root, expected, evidence):
    record = source_state(root, expected)
    record.update(created_ns=time.time_ns(), publishable=False)
    write_new(evidence, record)
    return record


def check_source(root, path):
    value = read_json(path)
    actual = source_state(root, value["source_commit"])
    if any(value.get(key) != item for key, item in actual.items()) or value.get("publishable") is not False:
        raise ValueError("Source snapshot changed")
    return value


def validate_mcp(report, resources):
    if Path(report["payload"]).resolve() != resources.resolve():
        raise ValueError("MCP report names different resources")
    rows = report["tests"]
    names = [r["test"] for r in rows]
    if len(names) != len(set(names)) or set(names) != MCP_TESTS or any(r["status"] != "PASS" for r in rows):
        raise ValueError("Full named packaged MCP gate not passed")
    project = next(r for r in rows if r["test"] == PROJECT_TEST)
    d = project["node_project_diagnostics"]
    # Repeat the observed long-path failure regime, not merely a short-path pass.
    if (d["compile_cache_disabled"] is not True or d["command_timeout_seconds"] != 75
            or d["node_exe_path_chars"] < 192 or d["npm_cli_path_chars"] < 223
            or d["cwd_path_chars"] < 173):
        raise ValueError("Long-path npm frozen acceptance evidence incomplete")
    if any(r.get("status") != "PASS" for r in project.get("explicitly_provisioned_sdk_results", [])):
        raise ValueError("Explicitly provisioned SDK acceptance failed")
    return {"passed_tests": sorted(names), "node_project_diagnostics": d}


def verify_full_mode(source, destination):
    raw = read_json(source / MANIFEST)
    pinned(source / MANIFEST, MODE_PIN)
    actual = inventory(source)
    if {p: d["sha256"] for p, d in actual.items() if p != MANIFEST} != raw["packaged_files_sha256"]:
        raise ValueError("Pinned full Mode Engine pair differs from reviewed inventory")
    return verify_mode(source, MODE_PIN, destination)


def verify_archive_member(archive, member, target):
    with zipfile.ZipFile(archive) as z:
        with z.open(member) as f:
            h = hashlib.sha256()
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
    pinned(target, h.hexdigest())


def archive_projection(archive, mapper):
    """Hash pinned ordinary ZIP members with their exact staged relative names."""
    selected = {}
    seen = set()
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            safe_name(info.filename)
            target = mapper(info.filename)
            safe_name(target)
            if target.casefold() in seen:
                raise ValueError("Ambiguous vendor ZIP projection")
            seen.add(target.casefold())
            h = hashlib.sha256()
            with z.open(info) as f:
                for block in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(block)
            selected[target] = {"size": info.file_size, "sha256": h.hexdigest()}
    return selected


def verify_vendor_projection(archive_root, files):
    """Pinned archives must be the actual staged Python, Tunnel and Node bytes."""
    def node_target(name):
        prefix = "node-v22.16.0-win-x64/"
        if not name.startswith(prefix):
            raise ValueError("Unexpected Node archive layout")
        relative = name[len(prefix):]
        return "node.exe" if relative == "node.exe" else "node-runtime/" + relative

    def tunnel_target(name):
        return "tunnel/" + ("tunnel-client.exe" if name == "tunnel-client-runtime-cloudflared.exe" else name)

    expected = {}
    expected.update(archive_projection(archive_root / "python-embed.zip", lambda n: "python/" + n))
    expected.update(archive_projection(archive_root / "tunnel16.zip", tunnel_target))
    expected.update(archive_projection(archive_root / "node-22.16.0.zip", node_target))
    actual = {n: row for n, row in files.items()
              if n == "node.exe" or n.startswith(("python/", "tunnel/", "node-runtime/"))}
    if expected != actual:
        raise ValueError("Actual vendor ZIP projection differs from staged resources")


def resource_state(root):
    tauri = root / "desktop/src-tauri"
    res = tauri / "resources"
    files = inventory(res, desktop_only=True)
    if not files:
        raise ValueError("Empty staged resources")
    pinned(res / "runtime/_internal/python313.dll", DLL_PIN)
    if any(p.startswith("runtime/") and Path(p).name.lower() in {"python311.dll", "python314.dll"} for p in files):
        raise ValueError("Wrong Python DLL included in frozen Runtime")
    pinned(res / "node.exe", NODE_PIN)
    pinned(res / "provider-assets/packages" / SKILL_LIBRARY_WHEEL, SKILL_LIBRARY_SHA256)
    return {"resources": files, "resources_sha256": tree_digest(files),
            "runtime_sha256": sha(res / "runtime/pla-runtime.exe"),
            "webview_sha256": sha(tauri / "native/WebView2Loader.dll"),
            "icon_sha256": sha(tauri / "icons/icon.ico")}


def resources_phase(root, source_snapshot, archive_root, mode_source, report, evidence, frozen,
                    expected_runtime_python_dll_sha256):
    source = check_source(root, source_snapshot)
    if expected_runtime_python_dll_sha256.lower() != DLL_PIN:
        raise ValueError("Unreviewed Runtime Python DLL baseline")
    res = root / "desktop/src-tauri/resources"
    for name, digest in ARCHIVES.items():
        pinned(archive_root / name, digest)
    verify_archive_member(archive_root / "webview2.zip", "build/native/x64/WebView2Loader.dll",
                          root / "desktop/src-tauri/native/WebView2Loader.dll")
    mode = verify_full_mode(mode_source, res / "mode-engine")
    if (frozen / "pla-runtime.exe").stat().st_mtime_ns < source["created_ns"]:
        raise ValueError("Frozen Runtime predates the fresh source snapshot")
    if inventory(frozen) != inventory(res / "runtime"):
        raise ValueError("Staged Runtime differs from fresh frozen output")
    if report.stat().st_mtime_ns < source["created_ns"]:
        raise ValueError("MCP report predates fresh source snapshot")
    mcp = validate_mcp(read_json(report), res)
    state = resource_state(root)
    verify_vendor_projection(archive_root, state["resources"])
    verify_archive_member(archive_root / "webview2.zip", "LICENSE.txt", res / "licenses/MICROSOFT-WEBVIEW2-LICENSE.txt")
    verify_archive_member(archive_root / "webview2.zip", "NOTICE.txt", res / "licenses/MICROSOFT-WEBVIEW2-NOTICE.txt")
    record = {"version": VERSION, "source_commit": source["source_commit"],
              "source_snapshot_sha256": sha(source_snapshot), "source_tracked_sha256": source["tracked_sha256"],
              "pinned_archives": ARCHIVES, "mode": mode, "report_sha256": sha(report),
              "mcp": mcp, "publishable": False, **state}
    write_new(evidence, record)
    return record


def public_key(path):
    ordinary(path)
    value = path.read_text(encoding="utf-8-sig").strip()
    if hashlib.sha256(value.encode()).hexdigest() != PUBLIC_KEY_PIN:
        raise ValueError("Updater public key is not the reviewed 1.4 key")
    decoded = base64.b64decode(value, validate=True).decode()
    if not decoded.startswith("untrusted comment: minisign public key"):
        raise ValueError("Invalid Tauri public key")
    return value


def check_prebuild(root, source_snapshot, resource_evidence, report, key_path):
    source = check_source(root, source_snapshot)
    value = read_json(resource_evidence)
    if (value["source_commit"] != source["source_commit"] or value["publishable"] is not False
            or value["source_snapshot_sha256"] != sha(source_snapshot)
            or value["source_tracked_sha256"] != source["tracked_sha256"]
            or value["report_sha256"] != sha(report) or value["pinned_archives"] != ARCHIVES):
        raise ValueError("Prepared build evidence does not match locked source/report")
    if validate_mcp(read_json(report), root / "desktop/src-tauri/resources") != value["mcp"]:
        raise ValueError("Packaged acceptance changed")
    if any(value.get(k) != v for k, v in resource_state(root).items()):
        raise ValueError("Resource tree changed after frozen acceptance")
    public_key(key_path)
    return source, value


def verify_unpacked(extracted, expected):
    files = inventory(extracted, desktop_only=True)
    # Actual extraction must carry every resource byte and no extra resource.
    inner = {name[len("resources/"):]: row for name, row in files.items() if name.startswith("resources/")}
    if inner != expected["resources"]:
        raise ValueError("Extracted NSIS resource inventory or content mismatch")
    for name, digest in (("WebView2Loader.dll", expected["webview_sha256"]),
                         ("pla-desktop.ico", expected["icon_sha256"])):
        if files.get(name, {}).get("sha256") != digest:
            raise ValueError("Extracted NSIS mapped resource mismatch: " + name)
    return files


def verify_mapped_sources(text, expected):
    """NSIS may carry two loader mappings; both must have identical bytes."""
    pattern = re.compile(r'^\s*File\s+/a\s+"/oname=(WebView2Loader\.dll|pla-desktop\.ico)"\s+"([^"]+)"\s*$',
                         re.IGNORECASE | re.MULTILINE)
    found = {"webview2loader.dll": [], "pla-desktop.ico": []}
    wanted = {"webview2loader.dll": expected["webview_sha256"],
              "pla-desktop.ico": expected["icon_sha256"]}
    for name, source in pattern.findall(text):
        folded = name.casefold()
        pinned(Path(source), wanted[folded])
        found[folded].append(source)
    if not all(found.values()):
        raise ValueError("Generated NSIS lacks explicit mapped resource sources")


def verify_nsis_listing(output):
    """Inspect all paths listed by 7-Zip before writing the extracted tree."""
    if "----------" not in output:
        raise ValueError("Unable to parse NSIS archive listing")
    paths = [line.removeprefix("Path = ").replace("\\", "/")
             for line in output.split("----------", 1)[1].splitlines() if line.startswith("Path = ")]
    if not paths:
        raise ValueError("Empty NSIS archive listing")
    for name in paths:
        safe_name(name)
        if forbidden(name):
            raise ValueError("Forbidden browser payload in NSIS archive listing")
    return len(paths)


def installer_phase(root, source_snapshot, resource_evidence, report, key_path, installer,
                    nsi, seven_zip, build_log, evidence):
    source, expected = check_prebuild(root, source_snapshot, resource_evidence, report, key_path)
    ordinary(installer)
    if installer.name != f"PLA.Desktop_{VERSION}_x64-setup.exe" or installer.stat().st_size < 1:
        raise ValueError("Unexpected stable installer name")
    if (installer.with_name(installer.name + ".sig").exists() or
            (installer.parent / "latest.json").exists() or (installer.parent / "DO_NOT_PUBLISH.txt").exists()):
        raise ValueError("Pre-signing stage cannot contain signed or private legacy artifacts")
    nsi_text = nsi.read_text(encoding="utf-8-sig")
    verify_desktop_only_nsis(nsi_text, nsi.resolve())
    verify_mapped_sources(nsi_text, expected)
    if "__TAURI_BUNDLE_TYPE variable not found in binary" in build_log.read_text(encoding="utf-8-sig", errors="replace"):
        raise ValueError("Tauri updater bundle marker missing")
    before = sha(installer)
    extracted = evidence.parent / "unpacked-stable-installer"
    if extracted.exists() or extracted.is_symlink():
        raise ValueError("Extraction evidence already exists; never overwrite")
    listing = subprocess.run([str(seven_zip), "l", "-slt", "-sccUTF-8", str(installer)],
                             check=True, timeout=120, capture_output=True, encoding="utf-8").stdout
    listing_count = verify_nsis_listing(listing)
    extracted.mkdir()
    subprocess.run([str(seven_zip), "x", "-y", "-o" + str(extracted), str(installer)],
                   check=True, timeout=600, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    files = verify_unpacked(extracted, expected)
    # Compile-time updater key must really be embedded in the extracted app.
    exe = extracted / "pla-desktop.exe"
    if not exe.exists():
        exe = extracted / "PLA Desktop.exe"
    ordinary(exe)
    if public_key(key_path).encode() not in exe.read_bytes():
        raise ValueError("Reviewed updater public key absent from actual Desktop binary")
    check_prebuild(root, source_snapshot, resource_evidence, report, key_path)
    if sha(installer) != before:
        raise ValueError("Installer changed during extraction")
    record = {"version": VERSION, "source_commit": source["source_commit"],
              "source_tracked_sha256": source["tracked_sha256"],
              "source_snapshot_sha256": sha(source_snapshot), "resource_evidence_sha256": sha(resource_evidence),
              "mcp_report_sha256": sha(report), "resources_sha256": expected["resources_sha256"],
              "installer": installer.name, "sha256": before, "size_bytes": installer.stat().st_size,
              "unpacked_files_sha256": tree_digest(files), "nsis_sha256": sha(nsi),
              "nsis_listed_paths": listing_count,
              "public_key_sha256": PUBLIC_KEY_PIN, "release_channel": "stable-pre-signing",
              "publishable": False, "updater_signature": False,
              "pending": ["cryptographic signature", "approved real installation/upgrade/rollback",
                          "release authorization and final publication gate"]}
    write_new(evidence, record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("snapshot", "resources", "prebuild", "installer"))
    parser.add_argument("--root", type=Path, required=True)
    for name in ("expected-source-commit", "expected-runtime-python-dll-sha256"):
        parser.add_argument("--" + name)
    for name in ("source-snapshot", "archive-root", "mode-source", "report", "evidence",
                 "frozen", "resource-evidence", "public-key", "installer", "nsi", "seven-zip", "build-log"):
        parser.add_argument("--" + name, type=Path)
    a = parser.parse_args()
    root = a.root.absolute()
    for name in ("source_snapshot", "archive_root", "mode_source", "report", "evidence", "frozen",
                 "resource_evidence", "public_key", "installer", "nsi", "seven_zip", "build_log"):
        if getattr(a, name) is not None:
            setattr(a, name, getattr(a, name).absolute())
    if a.action == "snapshot":
        result = snapshot(root, a.expected_source_commit, a.evidence)
    elif a.action == "resources":
        result = resources_phase(root, a.source_snapshot, a.archive_root, a.mode_source, a.report,
                                 a.evidence, a.frozen, a.expected_runtime_python_dll_sha256)
    elif a.action == "prebuild":
        source, value = check_prebuild(root, a.source_snapshot, a.resource_evidence, a.report, a.public_key)
        result = {"source_commit": source["source_commit"], "resources_sha256": value["resources_sha256"],
                  "publishable": False}
    else:
        result = installer_phase(root, a.source_snapshot, a.resource_evidence, a.report, a.public_key,
                                 a.installer, a.nsi, a.seven_zip, a.build_log, a.evidence)
    print(json.dumps({k: result[k] for k in ("source_commit", "publishable")
                      if k in result}, ensure_ascii=False))


if __name__ == "__main__":
    main()
