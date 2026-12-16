"""Real Windows AppContainer validation uses disposable data only."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import socket
import time
from unittest.mock import Mock

import pytest

from execution import sandbox_execution as sb
from execution import execution_runner_service as service
from host.workspace_manager import RootDefinition, RootPolicy


@pytest.fixture
def fixture(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    storage = tmp_path / "state"
    storage.mkdir()
    return root, storage, RootPolicy({"workspace": RootDefinition("workspace", root)})


@pytest.mark.parametrize("value", ["../host.txt", "a/../host.txt", "C:abc", "C:/abc", "\\\\host\\share", "a:stream", "NUL", "COM1.txt", "a.", ".pla-sandbox-python/x", "a?x", "/root"])
def test_reject_unsafe_staged_paths(value):
    with pytest.raises(ValueError):
        sb.validate_spec({"cmd": "Write-Output ok", "inputs": [value]})


def test_policy_is_local_opt_in_and_cas(tmp_path):
    assert sb.sandbox_policy(tmp_path) == {"enabled": False, "config_sha256": None}
    first = sb.set_sandbox_policy(tmp_path, enabled=True, expected_sha256=None)
    assert first["enabled"]
    with pytest.raises(ValueError, match="stale"):
        sb.set_sandbox_policy(tmp_path, enabled=False, expected_sha256=None)
    assert not sb.set_sandbox_policy(tmp_path, enabled=False, expected_sha256=first["config_sha256"])["enabled"]
    (tmp_path / "config" / "sandbox_policy.json").write_text("malformed", encoding="utf-8")
    with pytest.raises(ValueError):
        sb.sandbox_policy(tmp_path)


def test_reject_link_and_output_budget(fixture):
    root, _, _ = fixture
    original = root / "source.txt"
    original.write_text("text", encoding="utf-8")
    linked = root / "linked.txt"
    os.link(original, linked)
    with pytest.raises(ValueError, match="unlinked"):
        sb._regular_file(root, Path("linked.txt"))
    (root / "huge.txt").write_bytes(b"x" * (sb.MAX_OUTPUT_BYTES + 1))
    assert sb._outputs(root, ["huge.txt"])[0]["status"] == "size_limit"


def _windows():
    if os.name != "nt":
        pytest.skip("Native Windows AppContainer")
    import ctypes
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Requires non-elevated test host")


def test_real_sandbox_files_network_and_child(fixture):
    _windows()
    root, storage, policy = fixture
    (root / "input.txt").write_text("input-fixture", encoding="utf-8")
    canary = root / "not-staged.txt"
    canary.write_text("untouched-canary", encoding="utf-8")
    quote = str(canary).replace("'", "''")
    with socket.socket() as endpoint:
        endpoint.bind(("127.0.0.1", 0)); endpoint.listen(1); endpoint.settimeout(.1)
        port = endpoint.getsockname()[1]
        cmd = ("Get-Content input.txt; Set-Content -Encoding UTF8 output.txt 'sandbox-result'; "
            f"try {{ [IO.File]::ReadAllText('{quote}'); Write-Output 'BAD-READ' }} catch {{ Write-Output 'READ-DENIED' }}; "
            f"try {{ [IO.File]::WriteAllText('{quote}','BAD'); Write-Output 'BAD-WRITE' }} catch {{ Write-Output 'WRITE-DENIED' }}; "
            "& $env:COMSPEC /c ver; "
            f"$c=New-Object Net.Sockets.TcpClient; try {{ $c.Connect('127.0.0.1',{port}); Write-Output 'BAD-NETWORK' }} catch {{ Write-Output 'NETWORK-DENIED' }} finally {{ $c.Dispose() }}; "
            "Write-Output 'DONE'")
        result = sb.execute_sandbox({"cmd": cmd, "inputs": ["input.txt"], "outputs": ["output.txt"], "timeout": 30}, policy, storage=storage)
        with pytest.raises(socket.timeout):
            endpoint.accept()
    assert result["status"] == "completed", result
    assert result["token_verified"] and not result["host_fallback"]
    out = result["stdout"]["content"]
    assert all(x in out for x in ("input-fixture", "READ-DENIED", "WRITE-DENIED", "NETWORK-DENIED", "DONE")), result
    assert "BAD-" not in out
    assert "Microsoft Windows" in out
    assert result["outputs"][0]["content"].strip() == "sandbox-result"
    assert canary.read_text(encoding="utf-8") == "untouched-canary"
    assert not (root / "output.txt").exists()
    assert not list((storage / "sandbox-jobs").iterdir())


def test_real_sandbox_timeout_and_no_fallback(fixture):
    _windows()
    _, storage, policy = fixture
    result = sb.execute_sandbox({"cmd": "Start-Sleep -Seconds 20", "timeout": 1}, policy, storage=storage)
    assert result["status"] == "timeout" and result["returncode"] is None and not result["host_fallback"], result
    assert not list((storage / "sandbox-jobs").iterdir())


def test_real_sandbox_cancel(fixture):
    _windows()
    _, storage, policy = fixture
    now = time.monotonic()
    result = sb.execute_sandbox({"cmd": "Start-Sleep -Seconds 20", "timeout": 30}, policy,
        storage=storage, cancelled=lambda: time.monotonic() - now > 2)
    assert result["status"] == "cancelled" and not result["host_fallback"], result
    assert not list((storage / "sandbox-jobs").iterdir())


def test_runner_rejects_disabled_and_dispatches_only_sandbox(fixture, monkeypatch):
    root, storage, _ = fixture
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setenv("PLA_DATA_ROOT", str(storage))
    monkeypatch.setattr(service, "WORKSPACE_ROOT", root)
    request = {"op": "submit_sandbox", "conversation_number": 1, "execution_request_id": "a"*32, "sandbox_spec": {"cmd": "Write-Output OK"}}
    ledger = {}
    with ThreadPoolExecutor(1) as executor:
        with pytest.raises(sb.SandboxUnavailable, match="disabled"):
            service._submit_execution(request, {}, executor, ledger)
        sb.set_sandbox_policy(storage, enabled=True, expected_sha256=None)
        fake = Mock(return_value={"status": "completed", "sandbox_mode": "windows_appcontainer"})
        monkeypatch.setattr(sb, "execute_sandbox", fake)
        assert service._submit_execution(request, {}, executor, ledger)["status"] == "accepted"
        ledger["a"*32]["future"].result(timeout=5)
        service._require_sandbox_execution(request, ledger)
        assert service._execution_result(request, {}, ledger)["status"] == "completed"
        with pytest.raises(ValueError, match="different request"):
            service._submit_execution({**request, "sandbox_spec": {"cmd": "different"}}, {}, executor, ledger)
        fake.assert_called_once()


def test_bundled_python_sandbox(fixture):
    _windows()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Standalone PLA Python not supplied")
    root, storage, policy = fixture
    (root / "input.txt").write_text("123", encoding="utf-8")
    result = sb.execute_sandbox({"engine": "python", "cmd": "from pathlib import Path; print(int(Path('input.txt').read_text())+1); Path('output.txt').write_text('python-ok')", "inputs": ["input.txt"], "outputs": ["output.txt"]}, policy, storage=storage)
    assert result["status"] == "completed", result
    assert "124" in result["stdout"]["content"] and result["outputs"][0]["content"] == "python-ok"
