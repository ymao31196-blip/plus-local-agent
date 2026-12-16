"""P12 batch output fault injection; never launches Office, Node or PDF engine."""
import base64
import os
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from providers import office_enhancement_server as office
from runtime.failure_diagnostics import result_diagnostic
from capabilities.capability_broker import _semantic_result_status


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/Z1sAAAAASUVORK5CYII=")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    def resolve(root, name, mode):
        path = tmp_path / name
        if mode == "write":
            path.parent.mkdir(parents=True, exist_ok=True)
        return path
    monkeypatch.setattr(office, "_resolve", resolve)
    (tmp_path / "source.pdf").write_bytes(b"fixture")
    return tmp_path


def _pptx(path):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "fixture")
        archive.writestr("ppt/presentation.xml", "fixture")


def _overlay(monkeypatch, mode):
    monkeypatch.setattr(office, "_artifact_tool_info", lambda: {"available": True, "root": "fake", "version": "test"})
    monkeypatch.setattr(office, "_normalize_overlay_spec", lambda *_: {"elements": []})
    monkeypatch.setattr(office, "_node_executable", lambda: "mock-node")
    calls = []
    def run(argv, **kw):
        calls.append(argv)
        output, preview = map(Path, argv[-2:])
        assert ".pla-office-batch-" in str(output)
        if mode != "missing_pptx":
            _pptx(output)
        if mode == "valid":
            preview.write_bytes(PNG)
        elif mode == "invalid_png":
            preview.write_bytes(b"bad")
        return subprocess.CompletedProcess(argv, 1 if mode == "exit" else 0, "fixture", "")
    monkeypatch.setattr(office.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("mode", ["missing_png", "invalid_png", "missing_pptx", "exit"])
def test_overlay_stages_both_before_publish(workspace, monkeypatch, mode):
    calls = _overlay(monkeypatch, mode)
    with pytest.raises((RuntimeError, ValueError)):
        office.artifact_build_overlay("workspace", "overlay.pptx", {}, "preview.png")
    assert len(calls) == 1
    assert not (workspace / "overlay.pptx").exists()
    assert not (workspace / "preview.png").exists()
    assert not list(workspace.glob(".pla-office-batch-*"))


def test_overlay_valid_batch_and_conflict(workspace, monkeypatch):
    calls = _overlay(monkeypatch, "valid")
    result = office.artifact_build_overlay("workspace", "overlay.pptx", {}, "preview.png")
    assert result["status"] == "completed" and result["publication_status"] == "published"
    assert result["preview_path"] == "preview.png"
    assert (workspace / "preview.png").read_bytes() == PNG
    assert (workspace / "overlay.pptx").is_file()
    old = (workspace / "overlay.pptx").read_bytes()
    with pytest.raises(FileExistsError):
        office.artifact_build_overlay("workspace", "overlay.pptx", {}, "other.png")
    assert len(calls) == 1 and (workspace / "overlay.pptx").read_bytes() == old
    assert not (workspace / "other.png").exists()
    assert not list(workspace.glob(".pla-office-batch-*"))


def _pdf(monkeypatch, mode):
    def extract(xref):
        if mode == "extract_error" and xref == 2:
            raise RuntimeError("synthetic later-page failure")
        ext = "../bad" if mode == "extension" and xref == 2 else "jpeg"
        return {"width": 100, "height": 100, "ext": ext, "image": ("img" + str(xref)).encode()}
    def load(page):
        return SimpleNamespace(get_images=lambda full: [(page + 1,)])
    def close():
        if mode == "close_error":
            raise RuntimeError("synthetic close failure")
    doc = SimpleNamespace(page_count=2, load_page=load, extract_image=extract, close=close)
    monkeypatch.setattr(office, "_fitz", lambda: SimpleNamespace(open=lambda _:doc))


@pytest.mark.parametrize("mode", ["extract_error", "extension", "close_error", "conflict", "bytes", "count"])
def test_pdf_later_failure_never_leaves_first_image(workspace, monkeypatch, mode):
    _pdf(monkeypatch, mode)
    out = workspace / "images"
    out.mkdir()
    keep = out / "page_002_image_01_xref_2.jpeg"
    if mode == "conflict":
        keep.write_bytes(b"unrelated")
    if mode == "bytes":
        monkeypatch.setattr(office, "MAX_BATCH_TOTAL_BYTES", 5)
    if mode == "count":
        monkeypatch.setattr(office, "MAX_BATCH_OUTPUTS", 1)
    with pytest.raises((ValueError, RuntimeError, FileExistsError)):
        office.pdf_extract_images("workspace", "source.pdf", "images")
    assert list(out.iterdir()) == ([keep] if mode == "conflict" else [])
    if mode == "conflict":
        assert keep.read_bytes() == b"unrelated"


def test_pdf_successful_batch(workspace, monkeypatch):
    _pdf(monkeypatch, "valid")
    r = office.pdf_extract_images("workspace", "source.pdf", "images")
    assert r["status"] == "completed" and r["image_count"] == 2
    for i, record in enumerate(r["images"], 1):
        assert (workspace / record["path"]).read_bytes() == ("img" + str(i)).encode()


@pytest.mark.parametrize("mode", ["link_failure", "concurrent_create", "changed_first", "rollback_denied"])
def test_batch_link_failure_has_explicit_rollback(workspace, monkeypatch, mode):
    batch = office._OfficeOutputBatch()
    first, second = workspace / "first.dat", workspace / "second.dat"
    batch.stage_bytes(first, "first.dat", b"one")
    batch.stage_bytes(second, "second.dat", b"two")
    actual_link = os.link
    actual_unlink = Path.unlink
    def link(source, target):
        if target == second:
            if mode == "concurrent_create":
                second.write_bytes(b"other-process")
            if mode == "changed_first":
                first.write_bytes(b"new content")
            raise OSError("synthetic")
        actual_link(source, target)
    def unlink(path, *args, **kwargs):
        if mode == "rollback_denied" and path == first:
            raise PermissionError("synthetic")
        return actual_unlink(path, *args, **kwargs)
    monkeypatch.setattr(office.os, "link", link)
    monkeypatch.setattr(Path, "unlink", unlink)
    r = batch.publish()
    batch.finish(r)
    assert r["retry_safe"] is False
    assert result_diagnostic(r)["failure_detail"] == "office_batch_publication"
    assert _semantic_result_status({"status":"completed", "data":r}) in {"failed", "indeterminate"}
    if mode in {"changed_first", "rollback_denied"}:
        assert r["status"] == "indeterminate"
        assert r["unreverted_paths"] == ["first.dat"] and first.exists()
    else:
        assert r["status"] == "failed" and r["rolled_back_paths"] == ["first.dat"]
        assert not first.exists()
    if mode == "concurrent_create":
        assert second.read_bytes() == b"other-process"
    else:
        assert not second.exists()
    if mode in {"changed_first", "rollback_denied"}:
        assert r["recovery_inspection_required"] is True
        assert list(workspace.glob(".pla-office-batch-*"))
    else:
        assert not list(workspace.glob(".pla-office-batch-*"))
