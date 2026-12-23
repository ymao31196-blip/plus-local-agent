"""Release gates reject stale/missing evidence and unexpected payload bytes."""
import hashlib
import json
from pathlib import Path
import subprocess

import pytest

from desktop.packaging import verify_desktop_stable_candidate as gate
from desktop.packaging.stage_desktop_only_mode_engine import stage


def put(root, name, data=b"fixture"):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def report(root):
    return {
        "payload": str(root),
        "tests": [
            {"test": name, "status": "PASS",
             **({"node_project_diagnostics": {
                 "node_exe_path_chars": 192, "npm_cli_path_chars": 223,
                 "cwd_path_chars": 173, "compile_cache_disabled": True,
                 "command_timeout_seconds": 75}} if name == gate.PROJECT_TEST else {})}
            for name in sorted(gate.MCP_TESTS)
        ],
    }


def test_mcp_gate_requires_all_33_unique_named_passes_and_long_path(tmp_path):
    value = report(tmp_path)
    assert len(gate.validate_mcp(value, tmp_path)["passed_tests"]) == 33
    for modify in (
        lambda v: v["tests"].pop(),
        lambda v: v["tests"].append(v["tests"][0]),
        lambda v: v["tests"][0].update(status="FAIL"),
        lambda v: v.update(payload=str(tmp_path / "other")),
    ):
        wrong = report(tmp_path)
        modify(wrong)
        with pytest.raises(ValueError):
            gate.validate_mcp(wrong, tmp_path)
    for field, val in (("cwd_path_chars", 5), ("node_exe_path_chars", 191),
                       ("npm_cli_path_chars", 222), ("compile_cache_disabled", False),
                       ("command_timeout_seconds", 180)):
        wrong = report(tmp_path)
        next(r for r in wrong["tests"] if r["test"] == gate.PROJECT_TEST)["node_project_diagnostics"][field] = val
        with pytest.raises(ValueError, match="Long-path"):
            gate.validate_mcp(wrong, tmp_path)


def test_unpacked_resource_gate_rejects_content_and_extra_files(tmp_path):
    staged, unpacked = tmp_path / "staged", tmp_path / "unpacked"
    put(staged, "runtime/pla-runtime.exe", b"frozen")
    put(staged, "mode-engine/backend.bin", b"mode")
    put(unpacked, "resources/runtime/pla-runtime.exe", b"frozen")
    put(unpacked, "resources/mode-engine/backend.bin", b"mode")
    web = put(unpacked, "WebView2Loader.dll", b"web")
    icon = put(unpacked, "pla-desktop.ico", b"icon")
    expected = {"resources": gate.inventory(staged, desktop_only=True),
                "webview_sha256": gate.sha(web), "icon_sha256": gate.sha(icon)}
    assert gate.verify_unpacked(unpacked, expected)
    target = unpacked / "resources/mode-engine/backend.bin"
    target.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="inventory"):
        gate.verify_unpacked(unpacked, expected)
    target.write_bytes(b"mode")
    extra = put(unpacked, "resources/extra.txt")
    with pytest.raises(ValueError, match="inventory"):
        gate.verify_unpacked(unpacked, expected)
    extra.unlink()
    icon.write_bytes(b"new")
    with pytest.raises(ValueError, match="mapped"):
        gate.verify_unpacked(unpacked, expected)


@pytest.mark.parametrize("name", [
    "resources/mode-engine/extension/manifest.json",
    "resources/browser_extension/foo.js",
    "resources/native-host.json",
    "elsewhere/PLA-BROWSER-HOST.EXE",
])
def test_desktop_only_inventory_rejects_browser_payload_anywhere(tmp_path, name):
    put(tmp_path, name)
    with pytest.raises(ValueError, match="forbidden"):
        gate.inventory(tmp_path, desktop_only=True)


def test_source_snapshot_refuses_private_dirty_and_changed_worktree(tmp_path, monkeypatch):
    root = tmp_path / "git"
    root.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args])

    git("init", "-q")
    fixture = put(root, "fixture.txt", b"source")
    git("add", "fixture.txt")
    git("-c", "user.name=PLA", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture")
    head = git("rev-parse", "HEAD").decode().strip()
    # Separate tests verify actual 2.0 version consistency; fixture covers Git identity.
    monkeypatch.setattr(gate, "stable_versions", lambda root: None)
    evidence = tmp_path / "snapshot.json"
    value = gate.snapshot(root.absolute(), head, evidence)
    assert value["publishable"] is False and set(value["tracked_files"]) == {"fixture.txt"}
    assert gate.check_source(root.absolute(), evidence) == value
    with pytest.raises(FileExistsError):
        gate.snapshot(root.absolute(), head, evidence)
    with pytest.raises(ValueError, match="mismatch"):
        gate.source_state(root.absolute(), "0" * 40)
    fixture.write_bytes(b"changed")
    with pytest.raises(ValueError, match="dirty"):
        gate.check_source(root.absolute(), evidence)
    fixture.write_bytes(b"source")
    marker = put(root, ".pla-r5-build-workspace.json")
    with pytest.raises(ValueError, match="Private/local-only"):
        gate.source_state(root.absolute(), head)
    marker.unlink()


def test_full_mode_gate_checks_omitted_extension_hash_too(tmp_path, monkeypatch):
    full = tmp_path / "full"
    put(full, "backend.bin", b"backend")
    ext = put(full, "extension/manifest.json", b"old manifest")
    meta = {"ui_revision": "pla-ui-5", "r5_pair_protocol": 16, "r5_finish_receipt_gate": 1,
            "packaged_files_sha256": {"backend.bin": gate.sha(full / "backend.bin"),
                                      "extension/manifest.json": gate.sha(ext)}}
    manifest = put(full, gate.MANIFEST, json.dumps(meta).encode())
    pin = gate.sha(manifest)
    monkeypatch.setattr(gate, "MODE_PIN", pin)
    backend = tmp_path / "backend"
    stage(full.absolute(), pin, backend.absolute())
    assert gate.verify_full_mode(full.absolute(), backend.absolute())["extension_files"] == 0
    ext.write_bytes(b"modified")
    with pytest.raises(ValueError, match="full Mode"):
        gate.verify_full_mode(full.absolute(), backend.absolute())


def test_pin_mismatch_rejected_without_overwriting(tmp_path):
    item = put(tmp_path, "pinned.zip", b"bytes")
    with pytest.raises(ValueError, match="checksum|hash mismatch"):
        gate.pinned(item, "0" * 64)
    assert item.read_bytes() == b"bytes"


def test_nsis_listing_rejects_traversal_and_hidden_browser_paths():
    prefix = "Path = installer.exe\nType = Nsis\n----------\n"
    assert gate.verify_nsis_listing(prefix+"Path = resources\\runtime\\pla-runtime.exe\n") == 1
    for name in ("../escape", "C:\\escape", "resources\\mode-engine\\extension\\manifest.json"):
        with pytest.raises(ValueError):
            gate.verify_nsis_listing(prefix+"Path = "+name+"\n")


def test_duplicate_loader_mapping_requires_identical_bytes(tmp_path):
    a = put(tmp_path, "tauri-loader.dll", b"same")
    b = put(tmp_path, "explicit-loader.dll", b"same")
    icon = put(tmp_path, "icon.ico", b"icon")
    nsi = (f'    File /a "/oname=WebView2Loader.dll" "{a}"\n'
           f'    File /a "/oname=pla-desktop.ico" "{icon}"\n'
           f'    File /a "/oname=WebView2Loader.dll" "{b}"\n')
    expected = {"webview_sha256": gate.sha(a), "icon_sha256": gate.sha(icon)}
    gate.verify_mapped_sources(nsi, expected)
    b.write_bytes(b"different")
    with pytest.raises(ValueError, match="hash mismatch"):
        gate.verify_mapped_sources(nsi, expected)


def test_vendor_zip_projection_requires_actual_staged_archive_bytes(tmp_path):
    import zipfile
    archive = tmp_path / "cache"
    archive.mkdir()
    src = tmp_path / "staged"
    inputs = {
        "python-embed.zip": {"python.exe": b"py"},
        "tunnel16.zip": {"tunnel-client-runtime-cloudflared.exe": b"tunnel"},
        "node-22.16.0.zip": {"node-v22.16.0-win-x64/node.exe": b"node",
                             "node-v22.16.0-win-x64/npm.cmd": b"npm"},
    }
    for name, members in inputs.items():
        with zipfile.ZipFile(archive / name, "w") as z:
            for path, data in members.items():
                z.writestr(path, data)
    for name, data in {"python/python.exe": b"py", "tunnel/tunnel-client.exe": b"tunnel",
                       "node.exe": b"node", "node-runtime/npm.cmd": b"npm"}.items():
        put(src, name, data)
    assert gate.verify_vendor_projection(archive, gate.inventory(src)) is None
    (src / "node-runtime/npm.cmd").write_bytes(b"stale")
    with pytest.raises(ValueError, match="vendor ZIP"):
        gate.verify_vendor_projection(archive, gate.inventory(src))
