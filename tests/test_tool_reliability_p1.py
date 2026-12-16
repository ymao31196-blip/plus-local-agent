"""P1 targeted search and process failure reliability regression."""
import io
import json
import subprocess
from pathlib import Path

import pytest

from execution.execution_runtime import ExecutionRequest
from execution.execution_runner_runtime import (
    RunnerExecutionIndeterminate, RunnerRequestFailed, runner_failure_result,
)
from runtime.failure_diagnostics import result_diagnostic, failure_projection
from tooling import local_tools
from tooling.internal_tool_executor import execute_local_tool, classify_process_outcome

@pytest.fixture
def fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(local_tools.shutil, "which", lambda _: None)
    return tmp_path


def test_search_uses_one_policy_snapshot(fallback, monkeypatch):
    original = local_tools.root_policy
    calls = []
    def policy(root=None):
        calls.append(root)
        return original(root)
    monkeypatch.setattr(local_tools, "root_policy", policy)
    for number in range(25):
        (fallback / f"{number}.txt").write_text("needle\n", encoding="utf-8")
    result = local_tools.search_text("needle")
    assert result["match_count"] == 25
    assert calls == ["workspace"]


def test_search_excludes_generated_recursively_but_honors_opt_in_and_explicit_path(fallback):
    (fallback / "a.txt").write_text("needle\n", encoding="utf-8")
    (fallback / "node_modules").mkdir()
    (fallback / "node_modules" / "generated.txt").write_text("needle\n", encoding="utf-8")
    result = local_tools.search_text("needle")
    assert result["match_count"] == 1 and result["excluded_generated_directories"] == 1
    result = local_tools.search_text("needle", include_generated=True)
    assert result["match_count"] == 2
    result = local_tools.search_text("needle", path="node_modules")
    assert result["match_count"] == 1


def test_search_deadline_returns_partial_not_false_success(fallback, monkeypatch):
    (fallback / "a.txt").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr(local_tools, "SEARCH_TIMEOUT_SECONDS", 0)
    result = local_tools.search_text("needle")
    assert result["status"] == "partial" and result["timeout"] is True
    assert result["truncated"] and result["incomplete_reason"] == "deadline"
    assert result_diagnostic({"status": "failed", "is_error": True, "data": result}) == {
        "failure_class": "timeout", "failure_detail": "search_deadline"}
    outcome = execute_local_tool("search_text", {"query": "needle"})
    assert not outcome.ok and outcome.result["status"] == "partial"


def test_search_scan_budget_preserves_completed_files(fallback, monkeypatch):
    for name in ["a.txt", "b.txt"]:
        (fallback / name).write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr(local_tools, "MAX_SEARCH_FILES", 1)
    result = local_tools.search_text("needle")
    assert result["status"] == "partial" and result["incomplete_reason"] == "scan_budget"
    assert result["match_count"] == 1 and result["truncated"]
    assert result_diagnostic(result) == {
        "failure_class": "execution_error", "failure_detail": "search_budget"}


def test_search_line_limit_is_explicit_and_keeps_other_files(fallback, monkeypatch):
    (fallback / "bad.txt").write_text("needle" + "x" * 100, encoding="utf-8")
    (fallback / "good.txt").write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr(local_tools, "MAX_SEARCH_LINE_BYTES", 32)
    result = local_tools.search_text("needle")
    assert result["status"] == "partial" and result["incomplete_reason"] == "file_limit"
    assert result["matches"] == [{"path": "good.txt", "line": 1, "text": "needle"}]
    assert result["skipped_files"]["examples"][0]["reason"] == "line_size_limit"


def test_search_does_not_expose_binary_file_matches_even_after_match_cap(fallback):
    (fallback / "bad.txt").write_bytes(b"needle\nneedle\n\x00\n")
    result = local_tools.search_text("needle", max_results=1)
    assert result["matches"] == []
    assert result["skipped_files"]["examples"][0]["reason"] == "binary_content"


def test_search_match_excerpt_contains_match_and_is_bounded(fallback, monkeypatch):
    (fallback / "long.txt").write_text("a" * 3000 + "needle" + "b" * 3000, encoding="utf-8")
    result = local_tools.search_text("needle")
    row = result["matches"][0]
    assert row["text_truncated"] and "needle" in row["text"]
    assert len(row["text"]) == local_tools.MAX_SEARCH_MATCH_TEXT


def test_search_output_char_budget_is_bounded(fallback, monkeypatch):
    (fallback / "a.txt").write_text(("needle" + "x"*20 + "\n") * 10, encoding="utf-8")
    monkeypatch.setattr(local_tools, "MAX_SEARCH_OUTPUT_CHARS", 90)
    result = local_tools.search_text("needle")
    assert result["truncated"] and result["match_count"] == 2


@pytest.mark.parametrize("returncode,bad_event", [(2, ""), (0, "invalid\n"), (0, "[]\n"), (0, '{"type":"match"}\n')])
def test_rg_partial_retains_matches_and_drains_stderr(tmp_path, monkeypatch, returncode, bad_event):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    target = tmp_path / "a.txt"
    target.write_text("needle\n", encoding="utf-8")
    monkeypatch.setattr(local_tools.shutil, "which", lambda _: "rg.exe")
    msg = {"type": "match", "data": {"path": {"text": str(target)},
           "line_number": 1, "lines": {"text": "needle\n"}}}
    class FakeProcess:
        def __init__(self, command, **kwargs):
            # A file (not a pipe) drains the possibly large error stream.
            assert kwargs["stderr"] != subprocess.PIPE
            self.stdout = io.StringIO(json.dumps(msg) + "\n" + bad_event)
            self.returncode = returncode
        def poll(self):
            return self.returncode
        def kill(self):
            self.returncode = 1
        def wait(self, timeout):
            return self.returncode
    monkeypatch.setattr(local_tools.subprocess, "Popen", FakeProcess)
    result = local_tools.search_text("needle", include_generated=True)
    assert result["status"] == "partial" and result["incomplete_reason"] == "backend_error"
    assert result["match_count"] == 1


def test_execution_request_preserves_empty_argument_and_rejects_nul(tmp_path):
    assert ExecutionRequest(("python", ""), tmp_path.resolve(), 1).command == ("python", "")
    with pytest.raises(ValueError):
        ExecutionRequest(("python", "bad\x00argument"), tmp_path.resolve(), 1)


def test_frozen_pytest_alias_uses_python_and_explicit_path_is_preserved(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(local_tools.sys, "frozen", True, raising=False)
    seen = []
    def fake(req):
        seen.append(req.command)
        return subprocess.CompletedProcess(req.command, 0, "", "")
    monkeypatch.setattr(local_tools, "run_oneshot", fake)
    assert local_tools.run_process("pytest", ["-q"])["returncode"] == 0
    assert seen[-1] == ("python", "-m", "pytest", "-q")
    executable = str(tmp_path / "pytest.exe")
    local_tools.run_process(executable, ["-q"])
    assert seen[-1] == (executable, "-q")


def test_powershell_decode_failure_is_not_success(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "a.txt").write_text("test", encoding="utf-8")
    monkeypatch.setattr(local_tools, "_powershell_executable", lambda: Path("powershell.exe"))
    monkeypatch.setattr(local_tools, "run_oneshot",
                        lambda req: subprocess.CompletedProcess(req.command, 0, b"not JSON", b""))
    result = local_tools.run_powershell("Get-Content", {"LiteralPath": "a.txt", "Raw": True})
    assert result["returncode"] == 0 and result["status"] == "error"
    assert result["error"]["type"] == "PowerShellOutputDecodeError"
    assert not classify_process_outcome("run_powershell", result).ok
    assert result_diagnostic(result) == {"failure_class": "decode_error", "failure_detail": "powershell_decode"}


def test_wrapped_timeout_classifies_as_timeout():
    assert result_diagnostic({"status": "failed", "is_error": True, "data": {"timeout": True}}) == {
        "failure_class": "timeout"}


def test_runner_indeterminate_includes_recovery_not_replay(monkeypatch):
    request_id = "9" * 32
    calls = []
    def fail(**args):
        calls.append(args)
        raise RunnerExecutionIndeterminate(request_id, "private detail")
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process", fail)
    result = execute_local_tool("run_process", {"program": "python"})
    assert not result.ok and len(calls) == 1
    recovery = result.result
    assert recovery["retry_safe"] is False
    assert recovery["recovery"] == {"capability_id": "runtime.execution_runner_result",
                                     "arguments": {"execution_request_id": request_id}}
    assert result_diagnostic(recovery) == {"failure_class": "execution_error",
                                          "failure_detail": "runner_indeterminate"}
    assert "private detail" not in str(recovery)


def test_runner_explicit_failure_classification():
    exc = RunnerRequestFailed("a"*32, "submit", {"error_type": "FileNotFoundError", "message": "secret path"})
    result = runner_failure_result(exc)
    assert result["retry_safe"] is False and result["runner_phase"] == "submit"
    diagnosis = result_diagnostic({"status": "failed", "is_error": True, "data": result})
    assert diagnosis == {"failure_class": "missing_resource", "failure_detail": "runner_request_failed",
                         "runner_phase": "submit"}
    assert failure_projection({**diagnosis, "message": "secret path"}) == diagnosis
