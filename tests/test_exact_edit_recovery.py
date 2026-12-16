"""P25: preserve exact source reads and expose safe edit recovery diagnostics."""
import asyncio
import hashlib

import pytest

from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_registry import CapabilityRegistry
from capabilities.core_capabilities import register_core_transaction_capabilities
from mcp_runtime.mcp_client_manager import MCPClientManager
from runtime.failure_diagnostics import exception_diagnostic, result_diagnostic
from tooling import local_tools
from tooling.internal_tool_executor import execute_local_tool
from transactions.transaction_runtime import ActionTransactionStore


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    return tmp_path


def test_raw_read_preserves_exact_utf8_bom_whitespace_and_mixed_newlines(workspace):
    raw = b"\xef\xbb\xbfhead\r\n  second \rthird\nlast"
    (workspace / "sample.txt").write_bytes(raw)
    numbered = local_tools.read_text("sample.txt", 2, 3)
    assert numbered["content"] == "2:   second \n3: third"
    assert numbered["line_numbers"] is True
    result = local_tools.read_text("sample.txt", 2, 3, line_numbers=False)
    assert result["content"] == "  second \rthird\n"
    assert result["line_numbers"] is False
    assert result["sha256"] == hashlib.sha256(raw).hexdigest()
    assert local_tools.read_text("sample.txt", line_numbers=False)["content"].encode("utf-8") == raw


def test_raw_read_reports_truncation_and_can_narrow_range(workspace):
    (workspace / "sample.txt").write_bytes(b"a" * 21000 + b"\r\nb\r\n")
    large = local_tools.read_text("sample.txt", line_numbers=False)
    assert large["truncated"] and large["original_length"] == 21005
    assert len(large["content"]) == 20000
    small = local_tools.read_text("sample.txt", 2, 2, line_numbers=False)
    assert not small["truncated"] and small["content"] == "b\r\n"


def test_raw_read_and_patch_work_through_real_broker_schema(workspace):
    (workspace / "sample.txt").write_bytes(b"before\r\n  old\r\nafter")
    registry = CapabilityRegistry()
    broker = CapabilityBroker(registry, MCPClientManager(registry))
    tx = ActionTransactionStore()
    try:
        register_core_transaction_capabilities(registry, broker, tx)
        schema = registry.describe("core.read_text")["input_schema"]
        assert schema["properties"]["line_numbers"] == {"type": "boolean", "default": True}
        read = asyncio.run(broker.invoke("core.read_text", {
            "path": "sample.txt", "start_line": 2, "end_line": 2, "line_numbers": False,
        }))
        data = read["data"]
        assert data["content"] == "  old\r\n"
        patch = asyncio.run(broker.invoke("core.apply_patch", {
            "path": "sample.txt", "expected_sha256": data["sha256"],
            "edits": [{"old": data["content"], "new": "  new\r\n"}],
        }))
        assert patch["status"] == "completed"
        assert (workspace / "sample.txt").read_bytes() == b"before\r\n  new\r\nafter"
    finally:
        tx.close()


def test_internal_executor_raw_read_uses_same_schema(workspace):
    (workspace / "sample.txt").write_bytes(b"x\r\ny\n")
    result = execute_local_tool("read_text", {"path": "sample.txt", "line_numbers": False})
    assert result.ok and result.result["content"] == "x\r\ny\n"


@pytest.mark.parametrize("old,found,detail", [
    ("missing", 0, "text_not_found"),
    ("duplicate", 2, "text_match_count"),
])
def test_changeset_reports_exact_failed_edit_without_mutation(workspace, old, found, detail):
    a = b"alpha\n"
    b = b"beta\r\nduplicate\r\nduplicate"
    (workspace / "a.txt").write_bytes(a)
    (workspace / "b.txt").write_bytes(b)
    result = local_tools.apply_changeset([
        {"path": "a.txt", "expected_sha256": hashlib.sha256(a).hexdigest(),
         "edits": [{"old": "alpha", "new": "first"}]},
        {"path": "b.txt", "expected_sha256": hashlib.sha256(b).hexdigest(),
         "edits": [{"old": "beta", "new": "second"}, {"old": old, "new": "replacement"}]},
    ])
    assert result["status"] == "error" and result["failed_phase"] == "preflight"
    assert result["path"] == "b.txt" and result["failed_edit_index"] == 2
    assert result["matches_found"] == found and result["expected_matches"] == 1
    assert result["files_applied"] == 0 and not result["rollback_attempted"]
    assert result_diagnostic(result)["failure_detail"] == detail
    assert (workspace / "a.txt").read_bytes() == a
    assert (workspace / "b.txt").read_bytes() == b


def test_single_patch_reports_failed_edit_and_preserves_bytes(workspace):
    raw = b"old\r\nother\r\n"
    (workspace / "sample.txt").write_bytes(raw)
    with pytest.raises(local_tools.TextMatchError, match="Edit 2: Target text not found") as err:
        local_tools.apply_patch("sample.txt", expected_sha256=hashlib.sha256(raw).hexdigest(),
                                edits=[{"old": "old", "new": "new"}, {"old": "absent", "new": "x"}])
    assert err.value.edit_index == 2
    assert exception_diagnostic(err.value)["failure_detail"] == "text_not_found"
    assert (workspace / "sample.txt").read_bytes() == raw


def test_raw_read_does_not_bypass_hash_precondition(workspace):
    target = workspace / "sample.txt"
    target.write_bytes(b"old\r\n")
    read = local_tools.read_text("sample.txt", line_numbers=False)
    target.write_bytes(b"old\r\nexternal\r\n")
    with pytest.raises(local_tools.FileChangedSinceRead):
        local_tools.apply_patch("sample.txt", expected_sha256=read["sha256"],
                                edits=[{"old": read["content"], "new": "new\r\n"}])
    assert target.read_bytes() == b"old\r\nexternal\r\n"
