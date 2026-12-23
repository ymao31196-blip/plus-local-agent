"""Current Desktop version consistency and v1.2.0 upgrade compatibility contracts."""
from __future__ import annotations

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def test_desktop_release_version_consistent():
    desktop = ROOT / "desktop"
    version = "2.0.0"
    assert json.loads((desktop / "package.json").read_text(encoding="utf-8"))["version"] == version
    lock = json.loads((desktop / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["version"] == version
    assert lock["packages"][""]["version"] == version
    config = json.loads((desktop / "src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
    assert config["version"] == version
    cargo = (desktop / "src-tauri/Cargo.toml").read_text(encoding="utf-8")
    assert re.search(rf'(?m)^version = "{re.escape(version)}"$', cargo)
    cargo_lock = (desktop / "src-tauri/Cargo.lock").read_text(encoding="utf-8")
    assert re.search(rf'(?m)^name = "pla-desktop"\nversion = "{re.escape(version)}"$', cargo_lock)


def test_release_docs_point_to_current_release_and_preserve_historical_signature_evidence():
    # The public stable Desktop asset is independent of the local source package version.
    tag = "desktop-v1.4.0"
    installer = "PLA.Desktop_1.4.0_x64-setup.exe"
    notes = ROOT / "docs/desktop-v1.3.0-release-notes.md"
    assert notes.is_file()
    for name in ("README.md", "README.zh-CN.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        # Check the graphical download / installation section, not an arbitrary line cutoff.
        intro = re.split(r"(?m)^### (?:3\.|第三步)", text, maxsplit=1)[0]
        base = "https://github.com/ymao31196-blip/plus-local-agent/releases/"
        assert base + "tag/" + tag in intro
        assert base + "download/" + tag + "/" + installer in intro
        assert base + "download/" + tag + "/SHA256SUMS.txt" in intro
        assert "Get-FileHash -Algorithm SHA256" in intro and "Authenticode" in intro
    content = notes.read_text(encoding="utf-8")
    assert "PLA.Desktop_1.3.0_x64-setup.exe" in content and "Authenticode" in content
    historical = (ROOT / "docs/desktop-v1.2.0-release-notes.md").read_text(encoding="utf-8")
    assert "desktop-v1.2.0" in historical and "PLA.Desktop_1.2.0_x64-setup.exe" in historical
    assert "source_dirty=false" in historical
    assert "updater_signature=true" in historical


def test_office_inplace_upgrade_hook_and_backend_preservation():
    nsis = (ROOT / "desktop/packaging/installer-hooks.nsh").read_text(encoding="utf-8")
    assert "NSIS_HOOK_POSTINSTALL" in nsis
    for retired in ("wps-office", "office-enhancement"):
        assert "provider_manifests\\" + retired + ".json" in nsis
    assert "provider_specs\\wps-office" not in nsis
    assert (ROOT / "provider_specs/wps-office.source.json").is_file()
    assert (ROOT / "provider_specs/office-enhancement.txt").is_file()
    assert (ROOT / "provider_manifests/office.json").is_file()
    assert not (ROOT / "provider_manifests/wps-office.json").exists()
    assert not (ROOT / "provider_manifests/office-enhancement.json").exists()
