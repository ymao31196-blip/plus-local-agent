"""P28: process output evidence survives decoding, timeout, IPC and recovery."""
from pathlib import Path
import subprocess
import sys

import pytest

from execution import execution_backend, process_controller
from execution import execution_runner_runtime as runner_runtime
from tooling import local_tools
from tooling.internal_tool_executor import classify_process_outcome


@pytest.fixture
def isolated_runner(tmp_path, monkeypatch):
    state = tmp_path / "p28-runner"
    monkeypatch.setattr(runner_runtime, "STATE_DIR", state)
    monkeypatch.setattr(runner_runtime, "STATE_PATH", state / "runtime.json")
    monkeypatch.setattr(runner_runtime, "AUTH_PATH", state / "runner.auth")
    started = runner_runtime.start_execution_runner()
    try:
        yield started["runner"]["runner_instance_id"]
    finally:
        runner_runtime.stop_execution_runner()


@pytest.mark.parametrize("backend", ["default", "in_process"])
def test_mixed_encoding_does_not_discard_either_stream(isolated_runner, backend):
    code = (
        "import sys; "
        "sys.stdout.buffer.write('中文 stdout\\n'.encode('utf-8')); sys.stdout.flush(); "
        "sys.stderr.buffer.write(b'bad \\xff\\xfe\\n'); sys.stderr.flush(); sys.exit(7)"
    )
    result = local_tools.run_process(sys.executable, ["-c", code], root="pla", backend=backend)
    assert result["returncode"] == 7
    assert result["stdout"] == "中文 stdout\n"
    assert result["stderr"] == "bad \ufffd\ufffd\n"
    assert result["output_capture"] == {"status": "complete", "issues": {}, "empty": False}
    assert result["retry_safe"] is False
    if backend == "default":
        assert result["runner"]["runner_instance_id"] == isolated_runner
        raw = runner_runtime.execution_runner_result(result["execution_request_id"])
        assert raw["stdout"]["content"] == result["stdout"]
        assert raw["stderr"]["content"] == result["stderr"]


def test_valid_utf8_with_ascii_stderr(isolated_runner):
    # Exact reproduction of the deployed Runner losing an entirely valid
    # UTF-8 stream when its implicit locale decoder disagrees.
    code = ("import sys; sys.stdout.buffer.write(b'\\xe4\\xb8\\xad\\n');"
            "sys.stdout.flush(); print('VALID STDERR',file=sys.stderr,flush=True);sys.exit(7)")
    result = local_tools.run_process(sys.executable, ["-c", code], root="pla")
    assert result["stdout"] == "中\n"
    assert result["stderr"] == "VALID STDERR\n"
    assert result["returncode"] == 7


def test_durable_failure_preserves_actual_runner_outputs(isolated_runner, tmp_path):
    import time
    from runtime.task_store import TaskStore
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    try:
        assert store.initialize()["status"] == "ready"
        code = ("import sys; sys.stdout.buffer.write(b'\\xe4\\xb8\\xad\\n');sys.stdout.flush();"
                "sys.stderr.buffer.write(b'bad\\xff');sys.stderr.flush();sys.exit(7)")
        submitted = store.submit({"tool": "run_process", "arguments": {
            "program": sys.executable, "args": ["-c", code], "root": "pla", "timeout": 10,
        }})
        task_id = submitted["task_id"]
        deadline = time.monotonic() + 15
        while True:
            record = store.get(task_id, wait_seconds=1)
            if record["status"] in {"completed", "failed", "cancelled"}:
                break
            assert time.monotonic() < deadline
        assert record["status"] == "failed"
        value = record["result"]["result"]
        assert value["stdout"] == "中\n" and value["stderr"] == "bad\ufffd"
        assert value["returncode"] == 7 and value["retry_safe"] is False
        cached = runner_runtime.execution_runner_result(value["execution_request_id"])
        assert cached["stdout"]["content"] == value["stdout"]
        assert cached["stderr"]["content"] == value["stderr"]
    finally:
        store.close()


def test_nested_child_output_through_production_runner(isolated_runner):
    nested = "import sys; print('nested-out'); print('nested-err', file=sys.stderr); sys.exit(7)"
    code = f"import subprocess,sys; sys.exit(subprocess.run([sys.executable,'-c',{nested!r}]).returncode)"
    result = local_tools.run_process(sys.executable, ["-c", code], root="pla")
    assert result["returncode"] == 7
    assert result["stdout"] == "nested-out\n"
    assert result["stderr"] == "nested-err\n"
    assert result["output_capture"]["status"] == "complete"


def test_silent_failure_is_not_fabricated_output(isolated_runner):
    result = local_tools.run_process(sys.executable, ["-c", "raise SystemExit(9)"], root="pla")
    assert result["stdout"] == result["stderr"] == ""
    assert result["output_capture"] == {"status": "complete", "issues": {}, "empty": True}
    outcome = classify_process_outcome("run_process", result)
    assert not outcome.ok and outcome.error["type"] == "ProcessExitError"
    assert "no stdout or stderr captured" in outcome.error["message"]
    assert result["retry_safe"] is False


@pytest.mark.parametrize("backend", ["default", "in_process"])
def test_bounded_unicode_output_and_timeout(isolated_runner, backend):
    code = ("import sys,time; sys.stdout.buffer.write(('界'*25001).encode('utf-8'));"
            "sys.stdout.flush(); sys.stderr.buffer.write(b'bad\\xff'); sys.stderr.flush(); time.sleep(20)")
    result = local_tools.run_process(sys.executable, ["-c", code], root="pla", backend=backend, timeout=2)
    assert result["timeout"] is True
    assert result["stdout"] == "界"*20000 and result["stdout_original_length"] == 25001
    assert result["stdout_truncated"] is True
    assert result["stderr"] == "bad\ufffd"
    assert result["output_capture"]["status"] == "complete"
    assert result["retry_safe"] is False


def test_inherited_pipe_never_eof_preserves_partial_output(tmp_path, monkeypatch):
    # Simulate a descendant keeping a write handle open after the direct child
    # exits, without leaving an actual orphan process in the test environment.
    original = process_controller._read_available
    def never_eof(pipe):
        result = original(pipe)
        return None if result == b"" else result
    monkeypatch.setattr(process_controller, "_read_available", never_eof)
    result = process_controller.controlled_run(
        [sys.executable, "-c", "print('partial',flush=True)"],
        cwd=tmp_path, timeout=5, text=True,
    )
    assert result.returncode == 0 and result.stdout == "partial\n"
    info = process_controller.output_capture_info(result.stdout, result.stderr)
    assert info["status"] == "incomplete"
    assert info["issues"]["stdout"] == "pipe_eof_not_observed"
    outcome = classify_process_outcome("run_process", {"returncode": 0, "output_capture": info})
    assert outcome.error["type"] == "ProcessOutputIncomplete"


def test_incomplete_runner_record_propagates_on_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    record = {"status": "completed", "returncode": 0, "runner": {"runner_instance_id": "test"},
              "stdout": {"content": "already read", "original_length": 12,
                         "capture_issue": "pipe_eof_not_observed"}}
    result = local_tools.recover_run_process_result(
        {"program": sys.executable, "args": [], "root": "workspace"}, record,
        task_id="task", execution_request_id="a"*32,
    )
    assert result["stdout"] == "already read"
    assert result["output_capture"]["issues"] == {
        "stdout": "pipe_eof_not_observed", "stderr": "missing_stream_record",
    }
    assert result["retry_safe"] is False
    assert not classify_process_outcome("run_process", result).ok


def test_invalid_stream_record_retains_valid_text_and_marks_incomplete():
    out = execution_backend.runner_output_text({"content": "evidence", "original_length": -1})
    err = execution_backend.runner_output_text({"content": None})
    assert out == "evidence" and out.original_length == 8
    assert process_controller.output_capture_info(out, err)["issues"] == {
        "stdout": "invalid_stream_length", "stderr": "invalid_stream_record",
    }


def test_capture_diagnostics_remain_fixed_vocabulary():
    from runtime.failure_diagnostics import result_diagnostic, failure_projection
    for status, expected in [("complete", "process_no_output"), ("incomplete", "process_output_incomplete")]:
        value = {"returncode": 7, "output_capture": {
            "status": status, "empty": True, "issues": {"stderr": "sensitive data"},
        }}
        diagnostic = result_diagnostic(value)
        assert diagnostic == {"failure_class": "process_exit", "exit_code": 7, "failure_detail": expected}
        assert failure_projection(diagnostic) == diagnostic


def test_cancelled_runner_failure_retains_output_and_request_id():
    record = {"runner": {"runner_instance_id": "test"},
              "stdout": {"content": "prior output", "original_length": 100},
              "stderr": {"content": "", "original_length": 0}}
    exc = runner_runtime.RunnerExecutionCancelled("b"*32, record)
    result = runner_runtime.runner_failure_result(exc)
    assert result["status"] == "cancelled"
    assert result["execution_request_id"] == "b"*32
    assert result["stdout"] == "prior output"
    assert result["stdout_truncated"] is True
    assert result["retry_safe"] is False
