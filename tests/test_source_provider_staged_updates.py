"""P20 isolated source update regression: real Git, local origin, stub npm.

No GitHub/network access, Desktop runtime, installed component or user documents.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from desktop_runtime.installer import ComponentInstaller
from provider import source_provider_setup as source

URL = "https://github.com/example/reviewed-fixture.git"
PROVIDER = "wps-office"
PATCH = "provider_patches/wps-office/add-file.patch"


def _git(git, cwd, *args):
    result = subprocess.run([git, *args], cwd=cwd, check=True,
                            capture_output=True, text=True, encoding="utf-8")
    return result.stdout.strip()


def _patch(path, value):
    path.write_bytes(
        ("--- /dev/null\n+++ b/pkg/added.txt\n@@ -0,0 +1 @@\n+" + value + "\n").encode()
    )


@pytest.fixture
def setup(tmp_path, monkeypatch):
    git = shutil.which("git.exe") or shutil.which("git")
    if not git:
        pytest.skip("Git is required for isolated reinstall regression")
    upstream = tmp_path / "origin"
    upstream.mkdir()
    _git(git, upstream, "init")
    _git(git, upstream, "config", "user.name", "P20 Fixture")
    _git(git, upstream, "config", "user.email", "fixture@example.invalid")
    pkg = upstream / "pkg"
    pkg.mkdir()
    for name in ("package.json", "package-lock.json"):
        (pkg / name).write_text("{}\n", encoding="utf-8")
    (upstream / ".gitignore").write_text("dist/\nnode_modules/\n", encoding="utf-8")
    _git(git, upstream, "add", ".")
    _git(git, upstream, "commit", "-m", "fixture")
    revision = _git(git, upstream, "rev-parse", "HEAD")

    resources = tmp_path / "res"
    assets = resources / "provider-assets"
    specs = assets / "provider_specs"
    specs.mkdir(parents=True)
    (specs / (PROVIDER + ".source.json")).write_text(json.dumps({
        "schema_version": 1, "kind": "git_npm", "repository_url": URL,
        "revision": revision, "package_subdir": "pkg",
        "entrypoint": "dist/index.js", "patches": [PATCH],
    }), encoding="utf-8")
    patch = assets / PATCH
    patch.parent.mkdir(parents=True)
    _patch(patch, "first")
    node = resources / "node.exe"
    node.write_bytes(b"fixture")
    npm = resources / "node-runtime/node_modules/npm/bin/npm-cli.js"
    npm.parent.mkdir(parents=True)
    npm.write_bytes(b"fixture")
    installer = ComponentInstaller(tmp_path / "private", resources)
    controls = {"fail_build": False, "clones": 0}
    real = source._run_checked

    def runner(argv, **kwargs):
        if argv[0] == str(node.resolve()):
            if argv[-1] == "--version":
                return SimpleNamespace(stdout="v24.0.0\n"), "v24.0.0\n", ""
            if "build" in argv:
                if controls["fail_build"]:
                    raise RuntimeError("fixture build failed")
                cwd = kwargs["cwd"]
                (cwd / "dist").mkdir(exist_ok=True)
                (cwd / "dist/index.js").write_bytes((cwd / "added.txt").read_bytes())
            return SimpleNamespace(stdout=""), "", ""
        if argv[1] == "clone" or (len(argv) > 3 and argv[3] == "fetch"):
            # Rewrite only the clone/fetch invocation. Origin remains the
            # reviewed URL; remote validation is actual Git, without rewriting.
            if argv[1] == "clone":
                controls["clones"] += 1
            argv = [argv[0], "-c", f"url.{upstream.as_uri()}.insteadOf={URL}", *argv[1:]]
        return real(argv, **kwargs)

    monkeypatch.setattr(source, "_run_checked", runner)
    return installer, patch, controls


def _entry(installer):
    return installer.project.root / ".provider_sources" / PROVIDER / "pkg/dist/index.js"


def test_reinstall_legacy_untracked_patch_file_and_retry(setup):
    installer, patch, controls = setup
    first = installer.install(PROVIDER)
    assert _entry(installer).read_text().strip() == "first"
    assert any(f["path"] == "pkg/added.txt" for f in first["source_integrity"])
    assert installer.receipt_status(PROVIDER)["state"] == "current"
    # The old installer left this patch-created file untracked. Reinstalling
    # with exactly the same patch must succeed rather than "already exists".
    assert _entry(installer).parent.parent.joinpath("added.txt").is_file()
    second = installer.install(PROVIDER)
    assert second["source_integrity"] == first["source_integrity"]
    assert controls["clones"] == 2
    assert installer.receipt_status(PROVIDER)["state"] == "current"
    _patch(patch, "second")
    assert installer.receipt_status(PROVIDER)["update_required"]
    third = installer.install(PROVIDER)
    assert _entry(installer).read_text().strip() == "second"
    assert third["patch_hashes"] != second["patch_hashes"]
    assert installer.receipt_status(PROVIDER)["state"] == "current"
    assert not list((_entry(installer).parents[3]).glob('.wps-office.*'))


def test_failed_build_preserves_last_good_checkout_and_receipt(setup):
    installer, patch, controls = setup
    first = installer.install(PROVIDER)
    path = _entry(installer)
    old = path.read_bytes()
    record = installer.project.root / "receipts" / (PROVIDER + ".json")
    before = record.read_bytes()
    _patch(patch, "second")
    controls["fail_build"] = True
    with pytest.raises(RuntimeError, match="fixture build failed"):
        installer.install(PROVIDER)
    assert path.read_bytes() == old
    assert record.read_bytes() == before
    assert not list(path.parents[3].glob('.wps-office.*'))
    assert (path.parent.parent / "added.txt").read_text().strip() == "first"
    assert installer.receipt_status(PROVIDER)["update_required"]
    controls["fail_build"] = False
    installer.install(PROVIDER)
    assert path.read_text().strip() == "second"
    assert installer.receipt_status(PROVIDER)["state"] == "current"


def test_changed_patch_invalidates_review_without_clone(setup):
    installer, patch, controls = setup
    plan = installer.plan(PROVIDER)
    _patch(patch, "second")
    with pytest.raises(ValueError, match="changed after review"):
        installer.install(PROVIDER, expected_plan=plan)
    assert controls["clones"] == 0
    assert not _entry(installer).exists()


def test_invalid_patch_preserves_old_checkout(setup):
    installer, patch, _ = setup
    installer.install(PROVIDER)
    old = _entry(installer).read_bytes()
    patch.write_bytes(b"not a patch")
    with pytest.raises(RuntimeError):
        installer.install(PROVIDER)
    assert _entry(installer).read_bytes() == old
    assert not list(_entry(installer).parents[3].glob('.wps-office.*'))


def test_private_patch_snapshot_cannot_change_mid_apply(setup, monkeypatch):
    installer, _, _ = setup
    old_runner = source._run_checked
    changed = False
    def mutate(argv, **kwargs):
        nonlocal changed
        if "apply" in argv and "--check" in argv and not changed:
            _patch(installer.project.root / PATCH, "unexpected mutation")
            changed = True
        return old_runner(argv, **kwargs)
    monkeypatch.setattr(source, "_run_checked", mutate)
    installer.install(PROVIDER)
    assert changed
    assert _entry(installer).read_text().strip() == "first"


def test_promotion_failure_restores_previous_tree(tmp_path, monkeypatch):
    target, stage, backup = [tmp_path / name for name in ("old", "new", "backup")]
    (target / "dist").mkdir(parents=True)
    (stage / "dist").mkdir(parents=True)
    (target / "dist/index.js").write_bytes(b"old")
    (stage / "dist/index.js").write_bytes(b"new")
    real = source.os.replace
    def fail_once(src, dst):
        if Path(src) == stage and Path(dst) == target:
            raise OSError("simulated promotion failure")
        return real(src, dst)
    monkeypatch.setattr(source.os, "replace", fail_once)
    with pytest.raises(OSError, match="simulated promotion"):
        source._promote_source(stage, target, backup, {
            "package_subdir": ".", "entrypoint": "dist/index.js"})
    assert (target / "dist/index.js").read_bytes() == b"old"
    assert (stage / "dist/index.js").read_bytes() == b"new"
    assert not backup.exists()


def test_interrupted_swap_is_recovered_before_retry_even_if_new_build_fails(setup):
    installer, patch, controls = setup
    installer.install(PROVIDER)
    entry = _entry(installer)
    target = entry.parents[2]
    stage = target.parent / ".wps-office.stage-interrupted"
    backup = target.parent / (".wps-office.backup-" + "b" * 32)
    receipt = installer.project.root / "receipts" / (PROVIDER + ".json")
    old_receipt = receipt.read_bytes()
    (stage / "pkg/dist").mkdir(parents=True)
    (stage / "pkg/dist/index.js").write_bytes(b"interrupted")
    journal = source._source_promotion_journal(target)
    source._write_promotion_journal(journal, stage, target, backup)
    source.os.replace(target, backup)
    source.os.replace(stage, target)
    assert installer.receipt_status(PROVIDER)["reasons"] == ["wps-office:source_recovery_pending"]
    _patch(patch, "second")
    controls["fail_build"] = True
    with pytest.raises(RuntimeError, match="fixture build failed"):
        installer.install(PROVIDER)
    assert entry.read_text().strip() == "first"
    assert receipt.read_bytes() == old_receipt
    assert not journal.exists()
    assert not backup.exists() and not stage.exists()
    controls["fail_build"] = False
    installer.install(PROVIDER)
    assert entry.read_text().strip() == "second"
    assert installer.receipt_status(PROVIDER)["state"] == "current"


@pytest.mark.parametrize("after_publication", [False, True])
def test_source_receipt_write_failure_has_consistent_recovery(setup, monkeypatch, after_publication):
    from desktop_runtime import installer as installer_module
    installer, patch, _ = setup
    installer.install(PROVIDER)
    entry = _entry(installer)
    receipt = installer.project.root / "receipts" / (PROVIDER + ".json")
    old_receipt = receipt.read_bytes()
    _patch(patch, "second")
    real = installer_module.atomic_write
    def fail_receipt(path, content):
        if path == receipt:
            if after_publication:
                real(path, content)
            raise OSError("injected receipt write failure")
        return real(path, content)
    monkeypatch.setattr(installer_module, "atomic_write", fail_receipt)
    with pytest.raises(OSError, match="injected receipt"):
        installer.install(PROVIDER)
    assert not list(entry.parents[3].glob(".wps-office.*"))
    if after_publication:
        assert entry.read_text().strip() == "second"
        assert receipt.read_bytes() != old_receipt
        assert installer.receipt_status(PROVIDER)["state"] == "current"
    else:
        assert entry.read_text().strip() == "first"
        assert receipt.read_bytes() == old_receipt
        assert installer.receipt_status(PROVIDER)["update_required"]


@pytest.fixture
def office_setup(setup, monkeypatch):
    installer, patch, controls = setup
    specs = installer.resources / "provider-assets/provider_specs"
    for provider in ("office", "office-enhancement", "pdf"):
        (specs / (provider + ".txt")).write_text("fixture==1.0\n", encoding="utf-8")
    monkeypatch.setattr(installer, "ensure_uv", lambda: None)
    controls["fail_python"] = None
    def fake_uv(cmd):
        if cmd[1] == "venv":
            env = Path(cmd[-1])
            assert not env.exists(), "must install at a clean final environment path"
            (env / "Scripts").mkdir(parents=True)
            (env / "Scripts/python.exe").write_bytes(b"fixture python")
        elif cmd[1:3] == ["pip", "install"]:
            python = Path(cmd[cmd.index("--python") + 1])
            env = python.parent.parent
            assert env == installer.project.root / ".provider_envs" / env.name
            spec = Path(cmd[cmd.index("-r") + 1])
            (env / "installed.txt").write_bytes(spec.read_bytes())
            if controls["fail_python"] == env.name:
                raise RuntimeError("fixture Python install failed: " + env.name)
        else:
            pytest.fail("Unexpected isolated uv command")
    monkeypatch.setattr(installer, "run", fake_uv)
    return installer, patch, controls, specs


def _office_artifacts(installer):
    root = installer.project.root
    return [
        root / ".provider_envs/office/installed.txt",
        root / ".provider_envs/office-enhancement/installed.txt",
        _entry(installer),
        *[root / "receipts" / (provider + ".json")
          for provider in ("office", "office-enhancement", "wps-office")],
    ]


def test_office_final_python_failure_restores_every_prior_child(office_setup):
    installer, patch, controls, specs = office_setup
    installer.install("office")
    artifacts = _office_artifacts(installer)
    old = [path.read_bytes() for path in artifacts]
    _patch(patch, "second")
    for provider in ("office", "office-enhancement"):
        (specs / (provider + ".txt")).write_text("fixture==2.0\n", encoding="utf-8")
    controls["fail_python"] = "office"
    with pytest.raises(RuntimeError, match="fixture Python install failed: office"):
        installer.install("office")
    assert [path.read_bytes() for path in artifacts] == old
    assert not installer.pending_environment_recovery("office")
    assert not installer.pending_source_recovery("office")
    controls["fail_python"] = None
    installer.install("office")
    assert artifacts[0].read_text().strip() == "fixture==2.0"
    assert artifacts[1].read_text().strip() == "fixture==2.0"
    assert artifacts[2].read_text().strip() == "second"
    assert installer.receipt_status("office")["state"] == "current"


def test_office_first_install_failed_wps_build_removes_partial_children(office_setup):
    installer, _, controls, _ = office_setup
    controls["fail_build"] = True
    with pytest.raises(RuntimeError, match="fixture build failed"):
        installer.install("office")
    assert not any(path.exists() for path in _office_artifacts(installer))
    assert not (installer.project.root / ".provider_envs/office-enhancement").exists()
    assert not installer.pending_environment_recovery("office")


def test_office_parent_receipt_error_rolls_back_even_after_publication(office_setup, monkeypatch):
    from desktop_runtime import installer as installer_module
    installer, patch, _, _ = office_setup
    installer.install("office")
    artifacts = _office_artifacts(installer)
    old = [path.read_bytes() for path in artifacts]
    _patch(patch, "second")
    real = installer_module.atomic_write
    def fail_parent(path, content):
        real(path, content)
        if path == artifacts[3]:
            raise OSError("parent receipt publication interrupted")
    monkeypatch.setattr(installer_module, "atomic_write", fail_parent)
    with pytest.raises(OSError, match="parent receipt publication"):
        installer.install("office")
    assert [path.read_bytes() for path in artifacts] == old
    assert not installer.pending_environment_recovery("office")


def test_standard_python_install_failure_restores_old_environment(office_setup):
    installer, _, controls, specs = office_setup
    installer.install("pdf")
    root = installer.project.root
    env = root / ".provider_envs/pdf"
    receipt = root / "receipts/pdf.json"
    old = receipt.read_bytes()
    (env / "legacy_marker.txt").write_text("preserve")
    (specs / "pdf.txt").write_text("fixture==2.0\n", encoding="utf-8")
    controls["fail_python"] = "pdf"
    with pytest.raises(RuntimeError, match="fixture Python install failed: pdf"):
        installer.install("pdf")
    assert receipt.read_bytes() == old
    assert (env / "legacy_marker.txt").read_text() == "preserve"
    assert (env / "installed.txt").read_text().strip() == "fixture==1.0"
    controls["fail_python"] = None
    installer.install("pdf")
    assert not (env / "legacy_marker.txt").exists()
    assert (env / "installed.txt").read_text().strip() == "fixture==2.0"
    assert installer.receipt_status("pdf")["state"] == "current"


def test_standard_npm_install_failure_restores_old_environment(office_setup, monkeypatch):
    installer, _, _, specs = office_setup
    spec = specs / "node-fixture.npm.txt"
    spec.write_text("fixture@1.0.0\n", encoding="utf-8")
    fail = False
    def fake_npm(cmd):
        target = Path(cmd[cmd.index("--prefix") + 1])
        assert target == installer.project.root / ".provider_envs/node-fixture"
        assert not target.exists()
        (target / "node_modules").mkdir(parents=True)
        (target / "node_modules/installed.txt").write_text(cmd[-1], encoding="utf-8")
        if fail:
            raise RuntimeError("fixture npm install failed")
    monkeypatch.setattr(installer, "run", fake_npm)
    installer.install("node-fixture")
    target = installer.project.root / ".provider_envs/node-fixture"
    receipt = installer.project.root / "receipts/node-fixture.json"
    old = receipt.read_bytes()
    spec.write_text("fixture@2.0.0\n", encoding="utf-8")
    fail = True
    with pytest.raises(RuntimeError, match="fixture npm install failed"):
        installer.install("node-fixture")
    assert (target / "node_modules/installed.txt").read_text() == "fixture@1.0.0"
    assert receipt.read_bytes() == old
    fail = False
    installer.install("node-fixture")
    assert (target / "node_modules/installed.txt").read_text() == "fixture@2.0.0"
    assert installer.receipt_status("node-fixture")["state"] == "current"
