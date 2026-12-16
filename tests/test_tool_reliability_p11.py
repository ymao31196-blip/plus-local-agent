"""P11 fault injection: no real browser, PowerShell, or business documents."""
import asyncio
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from artifacts import artifact_bridge, artifact_runtime
from capabilities import capability_broker as broker_module
from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from providers import windows_management_provider as windows
from tooling import local_tools
from runtime.failure_diagnostics import result_diagnostic


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", root)
    monkeypatch.setattr(broker_module, "PROJECT_ROOT", tmp_path.resolve())
    return root


def _reply(data, content=()):
    return SimpleNamespace(data=data, structured_content=None, content=content,
                           meta={}, is_error=False)


def _invoke(contract, call):
    registry = CapabilityRegistry()
    descriptor = CapabilityDescriptor(
        id="fixture.batch", provider_id="fixture", remote_name="batch",
        title="Fixture batch", description="isolated",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        risk_level="read", requires_confirmation=False, artifact_outputs=True,
        artifact_contract={"transport":"local_path", **contract},
    )
    registry.register_provider("fixture", [descriptor], enabled=True)
    async def fake(*args):
        return call(args[-1])
    return asyncio.run(CapabilityBroker(registry, SimpleNamespace(call_tool=fake)).invoke("fixture.batch", {}))


def _store_ids(workspace):
    root = workspace / ".artifact_bridge"
    return {p.name for p in root.iterdir()} if root.exists() else set()


def _assert_no_staging(workspace):
    root = workspace / ".capability_io"
    assert not root.exists() or not list(root.iterdir())


@pytest.mark.parametrize("failure", ["missing", "wrong_pdf", "truncated_pdf", "too_large"])
def test_multi_output_failure_rolls_back_only_own_artifacts(workspace, failure):
    (workspace / "unrelated.txt").write_text("unrelated", encoding="utf-8")
    keep = artifact_bridge.export_artifact("unrelated.txt")["artifact_id"]
    contract = {"output_paths": {
        "one": {"filename":"one.txt", "mime_type":"text/plain"},
        "two": {"filename":"two.pdf", "mime_type":"application/pdf"},
    }, "policy": {"max_output_bytes": 32}}
    def call(args):
        Path(args["one"]).write_text("first", encoding="utf-8")
        if failure != "missing":
            Path(args["two"]).write_bytes({
                "wrong_pdf": b"invalid",
                "truncated_pdf": b"%PDF-1.4\npartial",
                "too_large": b"%PDF-1.4\n" + b"x"*33 + b"%%EOF",
            }[failure])
        return _reply({"success":True})
    r = _invoke(contract, call)
    assert r["status"] == "failed" and r["is_error"]
    assert r["data"]["status"] == "indeterminate"
    assert r["data"]["provider_response_received"] is True
    assert r["data"]["retry_safe"] is False
    assert r["data"]["publication_status"] == "rolled_back"
    assert r["data"]["rolled_back_count"] == 1
    assert r["data"]["unreverted_artifact_ids"] == []
    assert not r["artifact_outputs"] and not r["artifacts"]
    assert _store_ids(workspace) == {keep}
    assert artifact_bridge.read_artifact_bytes(keep) == b"unrelated"
    assert result_diagnostic(r)["failure_detail"] == "artifact_publication"
    _assert_no_staging(workspace)


def test_rollback_failure_is_explicit(workspace, monkeypatch):
    def denied(_):
        raise OSError("private path")
    monkeypatch.setattr(artifact_runtime, "revoke_artifact", denied)
    contract = {"output_paths": {
        "one":{"filename":"one.txt"}, "two":{"filename":"two.txt"}}}
    def call(args):
        Path(args["one"]).write_text("first", encoding="utf-8")
        return _reply({})
    r = _invoke(contract, call)
    assert r["data"]["publication_status"] == "rollback_incomplete"
    assert set(r["data"]["unreverted_artifact_ids"]) == _store_ids(workspace)
    assert len(r["data"]["unreverted_artifact_ids"]) == 1
    assert "private path" not in str(r)
    assert not r["artifacts"]
    _assert_no_staging(workspace)


@pytest.mark.parametrize("missing_second", [False, True])
def test_discovered_sources_never_removed(workspace, missing_second):
    shared = workspace.parent / "shared"
    shared.mkdir()
    first = shared / "one.txt"
    second = shared / "two.txt"
    first.write_text("first", encoding="utf-8")
    if not missing_second:
        second.write_text("second", encoding="utf-8")
    contract = {"result_paths": [{"pattern": r'FILE "(?P<path>[^"]+)"',
        "group":"path", "root":"shared", "remove_source":True}]}
    r = _invoke(contract, lambda _: _reply({}, [
        {"type":"text","text":f'FILE "{first}"\nFILE "{second}"'}]))
    assert first.read_text(encoding="utf-8") == "first"
    if missing_second:
        assert r["status"] == "failed" and not _store_ids(workspace)
        assert r["data"]["rolled_back_count"] == 1
    else:
        assert r["status"] == "completed" and len(r["artifacts"]) == 2
        assert second.read_text(encoding="utf-8") == "second"
        assert str(first) not in str(r["content"])
    _assert_no_staging(workspace)


def test_metadata_is_written_once_and_fault_does_not_leave_artifact(workspace, monkeypatch):
    source = workspace / "source.txt"
    source.write_text("data", encoding="utf-8")
    writes = []
    def fail(metadata):
        writes.append(metadata.copy())
        raise OSError("fault")
    monkeypatch.setattr(artifact_bridge, "_write_metadata", fail)
    with pytest.raises(OSError, match="fault"):
        artifact_bridge.import_internal_artifact(source, source_provider="fixture")
    assert len(writes) == 1 and writes[0]["provenance"]["source_provider"] == "fixture"
    assert not _store_ids(workspace)


def test_copy_byte_budget_cleans_temporary_file(workspace):
    source = workspace / "source.txt"
    source.write_bytes(b"12345")
    with pytest.raises(ValueError, match="byte budget"):
        artifact_bridge._atomic_copy(source, workspace / "copy.txt", max_bytes=4)
    assert list(workspace.iterdir()) == [source]


def test_duplicate_and_staged_input_rejected(workspace):
    (workspace / "source.txt").write_text("existing", encoding="utf-8")
    source = artifact_bridge.export_artifact("source.txt")["artifact_id"]
    with artifact_runtime.ArtifactInvocation("fixture","fixture.batch") as invocation:
        staged = invocation.stage_input(source, "input")
        with pytest.raises(ValueError, match="duplicates"):
            invocation.import_output(staged)
        output = Path(invocation.allocate_output("output","new.txt"))
        output.write_text("new", encoding="utf-8")
        published = invocation.import_output(str(output))
        with pytest.raises(ValueError, match="duplicates"):
            invocation.import_output(str(output))
        assert artifact_bridge.read_artifact_bytes(published["artifact_id"]) == b"new"


def test_output_mutation_during_import_revokes_snapshot(workspace, monkeypatch):
    real_import = artifact_runtime.import_internal_artifact
    def changing(path, **kwargs):
        item = real_import(path, **kwargs)
        path.write_text("changed", encoding="utf-8")
        return item
    monkeypatch.setattr(artifact_runtime, "import_internal_artifact", changing)
    with artifact_runtime.ArtifactInvocation("fixture","fixture.batch") as invocation:
        output = Path(invocation.allocate_output("output","new.txt"))
        output.write_text("new", encoding="utf-8")
        with pytest.raises(ValueError, match="changed during"):
            invocation.import_output(str(output))
        assert not _store_ids(workspace)


@pytest.mark.parametrize("rc,stdout,stderr,expected", [
    (0, "data", "", "completed"),
    (1, "", "denied", "failed"),
    (1, "data", "denied", "partial"),
    (0, "data", "warning/error", "partial"),
    (0, "", "", "failed"),
    (3, "data", "", "partial"),
])
def test_windows_shell_propagates_exit_and_streams(rc, stdout, stderr, expected):
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, rc, stdout, stderr)
    proxy = windows._ReadShellProxy("disk_health", SimpleNamespace(run=run))
    def legacy():
        result = proxy.run(["powershell","-NoProfile","-Command","Get-Volume"],
                           capture_output=True, text=True)
        return result.stderr if result.returncode else result.stdout
    r = windows._checked(legacy, "disk_health")()
    assert r["status"] == expected and r["complete"] == (expected == "completed")
    assert r["powershell"]["returncode"] == rc
    args, kw = calls[0]
    assert "-NonInteractive" in args and "$Error.Count" in args[-1]
    assert "Get-Volume" in args[-1] and kw["timeout"] == 60 and kw["encoding"] == "utf-8"
    if expected != "completed":
        assert result_diagnostic(r)["failure_detail"] == "windows_powershell_inspection"


def test_windows_timeout_and_unscoped_calls_remain_distinct():
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        if kwargs.get("timeout"):
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        return subprocess.CompletedProcess(args, 0, "ordinary", "")
    proxy = windows._ReadShellProxy("disk_health", SimpleNamespace(run=run))
    def legacy():
        return proxy.run(["powershell","-NoProfile","-Command","Get-Volume"],
                         capture_output=True, text=True).stdout
    r = windows._checked(legacy, "disk_health")()
    assert r["status"] == "failed" and r["powershell"]["timed_out"]
    assert result_diagnostic(r)["failure_class"] == "timeout"
    assert proxy.run(["ordinary"]).stdout == "ordinary"
    assert calls[-1] == (["ordinary"], {})

@pytest.mark.parametrize("contract", [
    {"outputs":["one","one"]},
    {"outputs":["one"],"output_paths":{"one":{"filename":"one.txt"}}},
    {"result_paths":[{"pattern":"(","group":"path","root":"shared"}]},
    {"result_paths":[{"pattern":"(abc)","group":"path","root":"shared"}]},
    {"result_paths":[{"pattern":"(?P<path>abc)","group":"path","root":"../"}]},
])
def test_invalid_output_contract_rejected_before_dispatch(workspace, contract):
    def forbidden(_):
        pytest.fail("provider must not be invoked")
    with pytest.raises((ValueError, __import__("re").error)):
        _invoke(contract, forbidden)
    assert not _store_ids(workspace)


@pytest.mark.parametrize("output", ["missing", "truncated", "valid", "exception"])
def test_office_pdf_render_does_not_trust_stale_destination(workspace, monkeypatch, output):
    from providers import office_enhancement_server as office
    source = workspace / "source.pptx"
    source.write_bytes(b"fixture")
    target = workspace / "target.pdf"
    target.write_bytes(b"previous")
    monkeypatch.setattr(office, "_resolve", lambda root, name, mode: workspace / name)
    def save(path, format):
        assert Path(path) != target and format == 32
        if output == "truncated":
            Path(path).write_bytes(b"%PDF-1.4")
        if output == "valid":
            Path(path).write_bytes(b"%PDF-1.4\n%%EOF\n")
        if output == "exception":
            Path(path).write_bytes(b"partial")
            raise OSError("engine failure")
    monkeypatch.setattr(office, "_open_powerpoint",
                        lambda _: (None, None, SimpleNamespace(SaveAs=save)))
    monkeypatch.setattr(office, "_close_powerpoint", lambda *_: None)
    if output == "valid":
        result = office.powerpoint_render_pdf("workspace", source.name, target.name)
        assert result["status"] == "completed"
        assert target.read_bytes() == b"%PDF-1.4\n%%EOF\n"
    else:
        with pytest.raises((RuntimeError, OSError)):
            office.powerpoint_render_pdf("workspace", source.name, target.name)
        assert target.read_bytes() == b"previous"
    assert not list(workspace.glob(".pla-office-*"))


def test_office_png_validation_preserves_destination(workspace):
    from providers import office_enhancement_server as office
    import base64
    target = workspace / "output.png"
    target.write_bytes(b"previous")
    with pytest.raises(RuntimeError, match="truncated"):
        with office._staged_output(target) as staged:
            staged.write_bytes(bytes.fromhex("89504e470d0a1a0a"))
    assert target.read_bytes() == b"previous"
    payload = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/Z1sAAAAASUVORK5CYII=")
    with office._staged_output(target) as staged:
        staged.write_bytes(payload)
    assert target.read_bytes() == payload
    assert not list(workspace.glob(".pla-office-*"))


@pytest.mark.parametrize("pages,invalid",[([1,3],True),([],False)])
def test_office_extract_prevalidates_all_pages(workspace, monkeypatch, pages, invalid):
    from providers import office_enhancement_server as office
    source=workspace / "source.pdf"
    source.write_bytes(b"fixture")
    monkeypatch.setattr(office, "_resolve", lambda root, name, mode: workspace / name)
    closed=[]
    def forbidden(*_):
        pytest.fail("must not load or extract any page")
    fake=SimpleNamespace(page_count=2, load_page=forbidden, close=lambda:closed.append(True))
    monkeypatch.setattr(office, "_fitz", lambda:SimpleNamespace(open=lambda _:fake))
    if invalid:
        with pytest.raises(ValueError, match="invalid page number"):
            office.pdf_extract_images("workspace",source.name,"images",page_numbers=pages)
    else:
        result=office.pdf_extract_images("workspace",source.name,"images",page_numbers=pages)
        assert result["image_count"]==0
    assert closed and not list((workspace/"images").iterdir())
