"""P20 reviewed-plan and actual component receipt consistency tests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from desktop_runtime.installer import ComponentInstaller, installation_conflict_ids


def _fixture(tmp_path):
    resources = tmp_path / "resources"
    assets = resources / "provider-assets"
    specs = assets / "provider_specs"
    specs.mkdir(parents=True)
    for name in ("office", "office-enhancement", "pdf"):
        (specs / (name + ".txt")).write_text("fastmcp==4.0.3\n", encoding="utf-8")
    relative = "provider_patches/wps-office/one.patch"
    patch = assets / relative
    patch.parent.mkdir(parents=True)
    patch.write_bytes(b"reviewed patch v1")
    spec = {
        "schema_version": 1, "kind": "git_npm",
        "repository_url": "https://github.com/example/reviewed.git",
        "revision": "a" * 40, "package_subdir": "pkg",
        "entrypoint": "dist/index.js", "patches": [relative],
    }
    (specs / "wps-office.source.json").write_text(json.dumps(spec), encoding="utf-8")
    installer = ComponentInstaller(tmp_path / "data", resources)
    root = installer.project.root / ".provider_sources/wps-office"
    entry = root / "pkg/dist/index.js"
    added = root / "pkg/new-file.ts"
    entry.parent.mkdir(parents=True)
    entry.write_bytes(b"compiled")
    added.write_bytes(b"reviewed patch file")
    integrity = [{"path": p.relative_to(root).as_posix(),
                  "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                 for p in (entry, added)]
    return installer, patch, specs, added, integrity


def _record(installer, name, plan=None, **extra):
    plan = installer.plan(name) if plan is None else plan
    receipt = {**plan, "status": "installed", "activated": False, **extra}
    p = installer.project.root / "receipts" / (name + ".json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(receipt), encoding="utf-8")
    return p


def _office_receipts(installer, integrity):
    _record(installer, "wps-office", source_integrity=integrity)
    _record(installer, "office-enhancement")
    _record(installer, "office")


def test_patch_content_change_propagates_to_parent_plan_without_spec_change(tmp_path):
    installer, patch, specs, _, integrity = _fixture(tmp_path)
    _office_receipts(installer, integrity)
    baseline = installer.plan("office")
    spec_before = (specs / "wps-office.source.json").read_bytes()
    assert installer.receipt_status("office")["state"] == "current"
    patch.write_bytes(b"reviewed patch v2")
    changed = installer.plan("office")
    assert spec_before == (specs / "wps-office.source.json").read_bytes()
    assert baseline != changed
    result = installer.receipt_status("office")
    assert result["state"] == "update_required"
    assert "wps-office:patch_content_changed" in result["reasons"]


def test_parent_receipt_cannot_hide_out_of_date_dependency_receipt(tmp_path):
    installer, patch, _, _, integrity = _fixture(tmp_path)
    _office_receipts(installer, integrity)
    patch.write_bytes(b"reviewed patch v2")
    _record(installer, "office")  # Parent snapshot alone looks current.
    result = installer.receipt_status("office")
    assert "wps-office:patch_content_changed" in result["reasons"]
    assert result["update_required"]


def test_legacy_source_receipt_unverified_not_automatically_stale(tmp_path):
    installer, _, _, _, _ = _fixture(tmp_path)
    legacy = installer.plan("wps-office")
    legacy.pop("patch_hashes")
    _record(installer, "wps-office", plan=legacy)
    result = installer.receipt_status("wps-office")
    assert result["state"] == "unverified"
    assert not result["update_required"]
    assert "wps-office:patch_hashes_unrecorded" in result["reasons"]
    assert "wps-office:source_integrity_unrecorded" in result["reasons"]


def test_actual_patched_file_change_detected_even_when_spec_and_receipt_match(tmp_path):
    installer, _, _, added, integrity = _fixture(tmp_path)
    _office_receipts(installer, integrity)
    assert installer.receipt_status("office")["state"] == "current"
    added.write_bytes(b"unexpected old file")
    result = installer.receipt_status("office")
    assert result["update_required"]
    assert "wps-office:source_files_changed" in result["reasons"]


def test_missing_inner_receipt_and_non_source_drift(tmp_path):
    installer, _, specs, _, integrity = _fixture(tmp_path)
    _office_receipts(installer, integrity)
    (installer.project.root / "receipts/wps-office.json").unlink()
    assert "wps-office:receipt_missing" in installer.receipt_status("office")["reasons"]
    _record(installer, "pdf")
    assert installer.receipt_status("pdf")["state"] == "current"
    (specs / "pdf.txt").write_text("fastmcp==4.0.4\n", encoding="utf-8")
    assert installer.receipt_status("pdf")["update_required"]


def test_invalid_receipt_is_bounded_and_bundled_browser_separate(tmp_path):
    installer, _, _, _, _ = _fixture(tmp_path)
    assert installer.receipt_status("pdf")["state"] == "not_recorded"
    path = _record(installer, "pdf")
    path.write_text("{broken", encoding="utf-8")
    assert installer.receipt_status("pdf")["state"] == "unverified"
    assert installer.receipt_status("browser")["state"] == "bundled"


def test_office_parent_child_install_conflict_ids():
    family = {"office", "office-enhancement", "wps-office"}
    for name in family:
        assert installation_conflict_ids(name) == family
    assert family <= installation_conflict_ids("starter-pack")
    assert installation_conflict_ids("pdf") == {"pdf"}


def test_spec_line_ending_does_not_trigger_false_update(tmp_path):
    installer, _, specs, _, _ = _fixture(tmp_path)
    spec = specs / "pdf.txt"
    spec.write_bytes(b"fastmcp==4.0.3\r\n")
    plan = installer.plan("pdf")
    _record(installer, "pdf")
    spec.write_bytes(b"fastmcp==4.0.3\n")
    assert installer.plan("pdf") != plan  # Exact approval digest still changes.
    assert installer.receipt_status("pdf")["state"] == "current"


def test_legacy_missing_entrypoint_detected(tmp_path):
    installer, _, _, _, _ = _fixture(tmp_path)
    legacy = installer.plan("wps-office")
    legacy.pop("patch_hashes")
    _record(installer, "wps-office", plan=legacy)
    (installer.project.root / ".provider_sources/wps-office/pkg/dist/index.js").unlink()
    result = installer.receipt_status("wps-office")
    assert result["update_required"]
    assert "wps-office:entrypoint_missing" in result["reasons"]
