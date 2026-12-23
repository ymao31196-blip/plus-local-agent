"""P15 paired independent release and bundled installer pin."""
from pathlib import Path
import hashlib
import shutil

import pytest
from desktop.packaging import prepare_skill_library as pack
from desktop_runtime import installer

ROOT = Path(__file__).resolve().parents[1]
REVIEWED = ROOT / "desktop/packaging/reviewed"


def test_builder_and_installer_accept_identical_reviewed_artifact(tmp_path):
    wheel = REVIEWED / pack.SKILL_LIBRARY_WHEEL
    assert wheel.name == installer.SKILL_LIBRARY_WHEEL_NAME
    assert pack.SKILL_LIBRARY_SHA256 == installer.SKILL_LIBRARY_WHEEL_SHA256
    assert hashlib.sha256(wheel.read_bytes()).hexdigest() == pack.SKILL_LIBRARY_SHA256
    resources = tmp_path / "resources"
    copied = pack.prepare_prebuilt(wheel, resources)
    assert installer.bundled_skill_package(resources) == copied
    assert copied.read_bytes() == wheel.read_bytes()


def test_old_and_changed_wheel_rejected(tmp_path):
    wheel = REVIEWED / pack.SKILL_LIBRARY_WHEEL
    old = tmp_path / "chatgpt_skill_library-0.5.0-py3-none-any.whl"
    old.write_bytes(wheel.read_bytes())
    with pytest.raises(ValueError, match="exact reviewed.*filename"):
        pack.prepare_prebuilt(old, tmp_path / "resource")
    bad = tmp_path / wheel.name
    bad.write_bytes(wheel.read_bytes() + b"tampered")
    with pytest.raises(ValueError, match="hash mismatch"):
        pack.prepare_prebuilt(bad, tmp_path / "resource")
    assert not (tmp_path / "resource").exists()


def test_reviewed_checkout_gate_rejects_dirty_and_wrong_revision(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("[project]")
    class R:
        stdout = ""
    state = {"head": pack.SKILL_LIBRARY_COMMIT, "status": ""}
    def git(cmd, **kwargs):
        r = R()
        r.stdout = state["head"] if "rev-parse" in cmd else state["status"]
        return r
    monkeypatch.setattr(pack.subprocess, "run", git)
    pack.check_source(tmp_path)
    state["status"] = " M pyproject.toml"
    with pytest.raises(ValueError, match="dirty"):
        pack.check_source(tmp_path)
    state.update(head="0"*40, status="")
    with pytest.raises(ValueError, match="source revision differs"):
        pack.check_source(tmp_path)


def test_wrong_generator_fails_before_build(tmp_path, monkeypatch):
    monkeypatch.setattr(pack, "check_source", lambda path: None)
    monkeypatch.setattr(pack, "version", lambda name: "0.0.0")
    with pytest.raises(ValueError, match="setuptools.*prebuilt wheel"):
        pack.prepare(tmp_path, tmp_path / "resources")
    assert not (tmp_path / "resources").exists()


def test_desktop_wheel_uses_locked_build_environment_before_freeze():
    script = (ROOT / "desktop/packaging/build.ps1").read_text(encoding="utf-8")
    lock = (ROOT / "desktop/packaging/requirements-lock.txt").read_text(encoding="utf-8")
    assert f"setuptools=={pack.BUILD_SETUPTOOLS}" in lock.splitlines()
    install = script.index('Invoke-LoggedNative "Pinned dependencies"')
    wheel = script.index('Invoke-LoggedNative "Reviewed Skill Library Wheel"')
    freeze = script.index('Invoke-LoggedNative "Frozen Runtime"')
    assert install < wheel < freeze
    assert '& $packPython (Join-Path $PSScriptRoot "prepare_skill_library.py")' in script[wheel:freeze]


def test_ci_and_verification_use_current_wheel():
    ci = (ROOT / ".github/workflows/desktop-build.yml").read_text(encoding="utf-8")
    e2e = (ROOT / "desktop/verification/chatgpt_skill_bundled_e2e.py").read_text(encoding="utf-8")
    assert pack.SKILL_LIBRARY_WHEEL in ci
    assert pack.SKILL_LIBRARY_WHEEL in e2e
    assert "chatgpt_skill_library-0.5.0-py3-none-any.whl" not in ci + e2e
