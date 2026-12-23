"""Project sandbox: bounded snapshots and real Windows execution."""
from pathlib import Path
import os
import time
from concurrent.futures import ThreadPoolExecutor
import pytest

from execution import sandbox_project as p
from execution.sandbox_execution import set_sandbox_policy
from host.workspace_manager import RootPolicy, RootDefinition

@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    storage = tmp_path / "private"
    storage.mkdir()
    monkeypatch.setenv("PLA_DATA_ROOT", str(storage))
    set_sandbox_policy(storage, enabled=True, expected_sha256=None)
    policy = RootPolicy({"test": RootDefinition("test", root)})
    loader = lambda name: policy
    return root, storage, loader

def _open(project):
    root, storage, loader = project
    return p.open_project({"root": "test", "cwd": "."}, loader, "a"*32, storage=storage)

def _run(project, cmd, **kwargs):
    _, storage, loader = project
    spec = p.validate_project_spec({"action":"run", "project_id":"a"*32, "cmd":cmd, **kwargs})
    from uuid import uuid4
    meta = p._read_meta(p._project("a"*32, storage))
    return p.run_project(spec, loader, uuid4().hex if meta.get("last_execution") else "b"*32, storage=storage)

def _native():
    if os.name != "nt":
        pytest.skip("Windows required")
    import ctypes
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Non-elevated execution required")

def test_snapshot_and_exclusions(project):
    root, storage, loader = project
    (root / "folder").mkdir()
    (root / "folder" / "data.txt").write_text("original")
    (root / ".env").write_text("secret")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("not copied")
    opened = _open(project)
    assert opened["files"] == 1
    meta = p._read_meta(p._project("a"*32, storage))
    assert set(meta["original"]) == {"folder/data.txt"}
    assert (p._project("a"*32, storage)/meta["generation"]/"folder"/"data.txt").read_text() == "original"
    assert p.project_status("a"*32, loader, storage=storage)["change_count"] == 0

def test_snapshot_rejects_hardlink(project):
    root, _, _ = project
    (root/"file").write_text("test")
    os.link(root/"file", root/"alias")
    with pytest.raises(ValueError, match="unlinked"):
        _open(project)


def test_project_control_plane_audit_uses_existing_event_store(project, monkeypatch):
    from execution import execution_runner_runtime as runtime
    from runtime import event_runtime
    import hashlib
    events = event_runtime.EventStore(":memory:")
    monkeypatch.setattr(event_runtime, "EVENT_STORE", events)
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setattr(runtime, "_sandbox_submit_validated", lambda spec, op, request_id=None: {
        "execution_request_id":request_id, "status":"accepted"})
    try:
        result = runtime.sandbox_project_submit({"action":"run", "project_id":"a"*32, "cmd":"Write-Output private-script", "stdin":"private-stdin", "request_id":"b"*32})
        assert result["event_id"]
        recorded = events.query(event_types=["sandbox.project_submitted"])["events"]
        assert len(recorded) == 1 and recorded[0]["subject"] == "b"*32
        assert recorded[0]["payload"]["command_sha256"] == hashlib.sha256(b"Write-Output private-script").hexdigest()
        assert "private-script" not in str(recorded) and "private-stdin" not in str(recorded)
    finally:
        events.close()

def test_real_multistage_project(project):
    _native()
    root, storage, loader = project
    (root/"app.txt").write_text("original")
    _open(project)
    first = _run(project, "Set-Content -Encoding UTF8 app.txt 'changed'; New-Item -ItemType Directory nested | Out-Null; Set-Content -Encoding UTF8 nested/new.txt 'new'; Write-Output 'FIRST'", toolchains=[])
    assert first["status"] == "completed" and first["snapshot_promoted"], first["stderr"]["content"]
    second = _run(project, "Get-Content app.txt; Get-Content nested/new.txt; python -c \"from pathlib import Path; Path('nested/new.txt').unlink()\"; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Write-Output 'SECOND'", toolchains=["python"])
    assert second["status"] == "completed" and second["snapshot_promoted"], second["stderr"]["content"]
    assert "changed" in second["stdout"]["content"] and "new" in second["stdout"]["content"], second
    assert (root/"app.txt").read_text() == "original" and not (root/"nested").exists()
    status = p.project_status("a"*32, loader, storage=storage)
    assert status["change_count"] == 1 and status["changes"][0]["path"] == "app.txt"

def test_real_toolchains(project):
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON") or not os.environ.get("PLA_EXECUTION_NODE"):
        pytest.skip("Bundled Python and Node required")
    root, _, _ = project
    (root/"vendor").mkdir()
    (root/"vendor/helper.py").write_text("VALUE='python-ok'\n")
    (root/"a.py").write_text("from pathlib import Path\nfrom helper import VALUE\nPath('py.out').write_text(VALUE)\n")
    (root/"a.js").write_text("require('fs').writeFileSync('node.out', 'node-ok');\n")
    _open(project)
    result = _run(project, "python a.py; if ($LASTEXITCODE) {exit $LASTEXITCODE}; node a.js; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Get-Content py.out; Get-Content node.out", toolchains=["python","node"], timeout=60)
    assert result["status"] == "completed" and result["snapshot_promoted"], result["stderr"]["content"]
    assert "python-ok" in result["stdout"]["content"] and "node-ok" in result["stdout"]["content"], result


def test_python_project_tests_and_zipapp(project):
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Bundled Python unavailable")
    root, storage, loader = project
    (root/"app").mkdir()
    (root/"app/__main__.py").write_text("print('python-project-built')\n")
    (root/"app/mathutil.py").write_text("def double(n): return n * 2\n")
    (root/"test_mathutil.py").write_text("import unittest\nfrom app.mathutil import double\nclass MathTests(unittest.TestCase):\n    def test_double(self): self.assertEqual(double(7), 14)\n")
    _open(project)
    result = _run(project, "python -m unittest discover -v; if ($LASTEXITCODE) {exit $LASTEXITCODE}; python -m zipapp app -o application.pyz; if ($LASTEXITCODE) {exit $LASTEXITCODE}; python application.pyz; exit $LASTEXITCODE", timeout=60)
    assert result["status"] == "completed" and "python-project-built" in result["stdout"]["content"], result
    assert "OK" in result["stderr"]["content"], result
    status = p.project_status("a"*32, loader, storage=storage)
    artifact = next(change for change in status["changes"] if change["path"] == "application.pyz")
    assert artifact["after"]["size"] > 0 and not (root/"application.pyz").exists()


def test_real_long_powershell_script(project):
    _native()
    _open(project)
    script = ("#" + ("x" * 16000) + "\n" +
              "function Convert-Value($n) { return $n * 2 }; $sum = 0; "
              "foreach ($n in 1..9) { $sum += (Convert-Value $n) }; "
              "if ($sum -ne 90) { throw 'wrong sum' }; "
              "Set-Content -Encoding UTF8 long.txt $sum; Write-Output ('LONG:' + $sum)")
    result = _run(project, script, toolchains=[], timeout=30)
    assert result["status"] == "completed" and result["snapshot_promoted"], result
    assert "LONG:90" in result["stdout"]["content"], result


def test_real_project_network_and_escape(project):
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Bundled Python unavailable")
    import socket
    root, storage, _ = project
    outside = storage / "outside.txt"
    outside.write_text("unchanged")
    (root/"escape.py").write_text("""from pathlib import Path
import os, socket, subprocess, sys
try:
    socket.create_connection(('127.0.0.1', int(sys.argv[1])), timeout=2)
except OSError:
    print('NETWORK-DENIED')
else:
    raise RuntimeError('unexpected network access')
try:
    Path(sys.argv[2]).write_text('escaped')
except OSError:
    print('FILE-DENIED')
else:
    raise RuntimeError('unexpected private write')
try:
    os.link(sys.argv[2], 'hardlink-escape')
except OSError:
    print('HARDLINK-DENIED')
else:
    raise RuntimeError('unexpected private hardlink')
try:
    child = subprocess.Popen(['cmd.exe', '/c', 'ver'], creationflags=0x01000000)
except OSError:
    print('BREAKAWAY-DENIED')
else:
    child.wait(timeout=5)
    raise RuntimeError('unexpected Job breakaway')
subprocess.run(['cmd.exe', '/c', 'ver'], check=True)
""")
    _open(project)
    with socket.socket() as server:
        server.bind(('127.0.0.1', 0)); server.listen(1); server.settimeout(.1)
        result = _run(project, f"python escape.py {server.getsockname()[1]} '{outside}'; exit $LASTEXITCODE", timeout=30)
        with pytest.raises(socket.timeout):
            server.accept()
    assert result["status"] == "completed" and result["process_tree"] == "job_confirmed_empty", result
    assert all(word in result["stdout"]["content"] for word in ("NETWORK-DENIED","FILE-DENIED","HARDLINK-DENIED","BREAKAWAY-DENIED","Microsoft Windows")), result
    assert outside.read_text() == "unchanged"

def test_real_git(project):
    _native()
    root, _, _ = project
    (root/"file.txt").write_text("hello")
    _open(project)
    result = _run(project, "git -c core.longpaths=true --git-dir=.git --work-tree=. init --quiet; if ($LASTEXITCODE) {exit $LASTEXITCODE}; git --git-dir=.git --work-tree=. add file.txt; if ($LASTEXITCODE) {exit $LASTEXITCODE}; git --git-dir=.git --work-tree=. -c user.name=PLA -c user.email=pla@example.invalid commit -qm fixture; if ($LASTEXITCODE) {exit $LASTEXITCODE}; git --git-dir=.git --work-tree=. status --short; git --git-dir=.git --work-tree=. log -1 --oneline", toolchains=["git"], timeout=60)
    if "cannot lock ref 'HEAD'" in result["stderr"]["content"]:
        pytest.xfail("Native Git resolves forbidden ancestor metadata; no host ACL relaxation")
    assert result["status"] == "completed" and result["snapshot_promoted"], result["stderr"]["content"]
    assert "fixture" in result["stdout"]["content"], result
    assert not (root/".git").exists()

def test_git_hash_and_diff(project):
    _native()
    root, _, _ = project
    (root/"file.txt").write_text("hello")
    (root/"other.txt").write_text("world")
    _open(project)
    result = _run(project, "git --version; git hash-object file.txt; if ($LASTEXITCODE) {exit $LASTEXITCODE}; git diff --no-index -- file.txt other.txt; if ($LASTEXITCODE -eq 1) {exit 0}; exit $LASTEXITCODE", toolchains=["git"], timeout=30)
    assert result["status"] == "completed", result["stderr"]["content"]
    assert "git version" in result["stdout"]["content"] and "hello" in result["stdout"]["content"]


def test_git_seeded_repository(project):
    _native()
    root, _, _ = project
    (root/"file.txt").write_text("hello")
    _open(project)
    result = _run(project, "git status --short; if ($LASTEXITCODE) {exit $LASTEXITCODE}; git add file.txt; if ($LASTEXITCODE) {exit $LASTEXITCODE}; git -c user.name=PLA -c user.email=pla@example.invalid commit -qm fixture; exit $LASTEXITCODE", toolchains=["git"], timeout=60)
    assert result["status"] == "completed", result
    second = _run(project, "git log -1 --oneline; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Set-Content file.txt 'new'; git diff -- file.txt; exit $LASTEXITCODE", toolchains=["git"], timeout=30)
    assert second["status"] == "completed" and "fixture" in second["stdout"]["content"] and "new" in second["stdout"]["content"], second
    assert not (root/".git").exists() and (root/"file.txt").read_text() == "hello"

def test_real_interactive_output(project):
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Bundled Python unavailable")
    from queue import Queue
    from threading import Event
    root, storage, loader = project
    _open(project)
    spec = p.validate_project_spec({"action":"run", "project_id":"a"*32, "cmd":"python -u -c \"print('READY', flush=True); print('GOT:'+input(), flush=True)\"; exit $LASTEXITCODE", "interactive":True, "timeout":30})
    q = Queue(16)
    ready = Event()
    received = []
    def progress(channel, raw):
        received.append(raw)
        if b"READY" in b"".join(received):
            ready.set()
    with ThreadPoolExecutor(1) as executor:
        future = executor.submit(p.run_project, spec, loader, "b"*32, storage=storage, input_queue=q, progress=progress)
        assert ready.wait(20), received
        q.put(b"answer\n")
        q.put(None)
        result = future.result(timeout=30)
    assert result["status"] == "completed", result
    assert b"GOT:answer" in b"".join(received)


def test_cmd_project_and_terminal_output_recovery(project):
    _native()
    root, storage, loader = project
    _open(project)
    result = _run(project, "echo CMD-OK\r\necho changed>new.txt\r\nexit /b 0", toolchains=[], shell="cmd")
    assert result["status"] == "completed" and result["token_verified"] and result["snapshot_promoted"], result
    assert "CMD-OK" in result["stdout"]["content"]
    assert not (root/"new.txt").exists()
    recovered = p.read_project_execution("b"*32, loader, {}, storage=storage)
    assert recovered["retained_terminal_output"] and "CMD-OK" in recovered["incremental_output"]["stdout"]["content"]
    import base64
    encoded = p.read_project_execution("b"*32, loader, {"output_encoding":"base64"}, storage=storage)
    assert b"CMD-OK" in base64.b64decode(encoded["incremental_output"]["stdout"]["content"])


def test_missing_pwsh_does_not_fallback(project):
    if os.name != "nt":
        pytest.skip("Windows required")
    executable = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PowerShell" / "7" / "pwsh.exe"
    if executable.is_file():
        pytest.skip("PowerShell 7 installed; missing-shell boundary not applicable")
    _open(project)
    with pytest.raises(ValueError, match="not installed"):
        _run(project, "Write-Output NOT-RUNNING", shell="pwsh", toolchains=[])
    _, storage, loader = project
    assert not p.project_status("a"*32, loader, storage=storage)["last_execution"]


def test_output_page_preserves_split_multibyte_cursor():
    raw = "abc中文".encode("utf-8")
    first = p.output_page(raw[:5], 0, 0, 5, False, "utf-8")
    assert first["content"] == "abc" and first["cursor"] == 3
    second = p.output_page(raw[3:], 3, 0, len(raw), True, "utf-8")
    assert second["content"] == "中文" and second["cursor"] == len(raw)


def test_project_owner_controls_operations(project):
    root, storage, loader = project
    (root/"source.txt").write_text("original")
    p.open_project({"root":"test","cwd":"."}, loader, "a"*32, storage=storage, owner=42)
    assert p.project_status("a"*32, loader, storage=storage, owner=42)["status"] == "completed"
    for owner in (None, 43):
        with pytest.raises(PermissionError):
            p.project_status("a"*32, loader, storage=storage, owner=owner)
        with pytest.raises(PermissionError):
            p.close_project("a"*32, loader, storage=storage, owner=owner)
        with pytest.raises(PermissionError):
            p.run_project(p.validate_project_spec({"action":"run","project_id":"a"*32,"cmd":"echo denied"}), loader,
                          "b"*32, storage=storage, owner=owner)
    assert p.close_project("a"*32, loader, storage=storage, owner=42)["closed"]

def test_revocation_and_no_promotion(project):
    _native()
    root, storage, loader = project
    (root/"file.txt").write_text("before")
    _open(project)
    started = time.monotonic()
    spec = p.validate_project_spec({"action":"run", "project_id":"a"*32, "cmd":"Set-Content file.txt after; Start-Sleep -Seconds 30", "toolchains":[], "timeout":60})
    result = p.run_project(spec, loader, "b"*32, storage=storage, cancelled=lambda: time.monotonic()-started>3)
    assert result["status"] == "cancelled" and not result["snapshot_promoted"], result
    assert p.project_status("a"*32, loader, storage=storage)["change_count"] == 0


def _publish(project, paths, monkeypatch):
    from tooling import local_tools
    _, storage, loader = project
    monkeypatch.setattr(local_tools, "root_policy", loader)
    meta = p._read_meta(p._project("a"*32, storage))
    spec = p.validate_project_spec({"action":"publish", "project_id":"a"*32, "generation":meta["generation"], "paths":paths})
    return p.publish_project(spec, loader, "c"*32, storage=storage)


def test_real_project_publication_binary_and_conflict(project, monkeypatch):
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Bundled Python unavailable")
    root, storage, loader = project
    (root/"a.txt").write_text("a")
    (root/"b.txt").write_text("b")
    _open(project)
    result = _run(project, "Set-Content -Encoding UTF8 a.txt 'updated-a'; Set-Content -Encoding UTF8 b.txt 'updated-b'; python -c \"from pathlib import Path; Path('dist').mkdir(); Path('dist/artifact.bin').write_bytes(bytes([0,1,255,2]))\"; exit $LASTEXITCODE")
    assert result["status"] == "completed", result
    (root/"b.txt").write_text("external-edit")
    rejected = _publish(project, ["a.txt", "b.txt", "dist/artifact.bin"], monkeypatch)
    assert rejected["status"] == "conflict"
    assert (root/"a.txt").read_text() == "a" and not (root/"dist").exists()
    (root/"b.txt").write_text("b")
    receipt = _publish(project, ["a.txt", "b.txt", "dist/artifact.bin"], monkeypatch)
    assert receipt["status"] == "completed", receipt
    assert receipt["receipt"]["status"] == "destination_verified"
    assert (root/"dist/artifact.bin").read_bytes() == bytes([0,1,255,2])
    assert p.project_status("a"*32, loader, storage=storage)["change_count"] == 0


def test_snapshot_publication_rolls_back(project, monkeypatch):
    _native()
    root, _, _ = project
    (root/"a.txt").write_text("a")
    (root/"b.txt").write_text("b")
    _open(project)
    result = _run(project, "Set-Content a.txt 'new-a'; Set-Content b.txt 'new-b'", toolchains=[])
    assert result["status"] == "completed", result
    original_replace = os.replace
    def fail_second(src, dst):
        if Path(dst) == root/"b.txt":
            raise OSError("fixture injected publication failure")
        return original_replace(src, dst)
    monkeypatch.setattr(os, "replace", fail_second)
    receipt = _publish(project, ["a.txt", "b.txt"], monkeypatch)
    assert receipt["status"] == "failed", receipt
    transaction = receipt["receipt"]["transaction"]
    assert transaction["rolled_back"] and transaction["files_applied"] == 0, transaction
    assert (root/"a.txt").read_text() == "a" and (root/"b.txt").read_text() == "b"


def test_recover_interrupted_receipt(project, monkeypatch):
    _native()
    root, storage, loader = project
    (root/"a.txt").write_text("original")
    opened = _open(project)
    def lost(*args, **kwargs):
        raise RuntimeError("fixture Runner interrupted before result")
    monkeypatch.setattr(p, "launch_appcontainer", lost)
    with pytest.raises(RuntimeError, match="interrupted"):
        _run(project, "Write-Output 'not-replayed'", toolchains=[])
    status = p.project_status("a"*32, loader, storage=storage)
    assert status["pending_execution"]["execution_request_id"] == "b"*32
    with pytest.raises(ValueError, match="interrupted"):
        _run(project, "Write-Output 'retry'", toolchains=[])
    recovered = p.recover_project("a"*32, "b"*32, loader, storage=storage)
    assert recovered["generation"] == opened["generation"] and not recovered["replayed"]


def test_actual_runner_crash_and_project_recovery(project, monkeypatch):
    _native()
    import signal
    from execution.runner_transport import (RunnerSpikeClient, make_pipe_address, write_auth_file,
        start_detached_runner, wait_for_runner_state, SPIKE_PROTOCOL_VERSION)
    from execution.runner_process_identity import matches_spawned_runner, query_process_identity, identity_matches
    from runtime.runtime_context import terminate_owned_process_tree
    root, storage, _ = project
    (root/"a.txt").write_text("original")
    monkeypatch.setenv("AGENT_WORKSPACE", str(root))
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    private = storage / "state" / "execution_runner"
    private.mkdir(parents=True)
    auth_file, state_file = private/"auth", private/"runtime.json"
    process = None
    def start():
        nonlocal process
        state_file.unlink(missing_ok=True)
        auth = write_auth_file(auth_file)
        address = make_pipe_address()
        process = start_detached_runner(address=address, auth_file=auth_file, state_file=state_file)
        state = wait_for_runner_state(state_file)
        assert matches_spawned_runner(process, state)
        client = RunnerSpikeClient(address, auth)
        assert client.ping()["runner"]["runner_instance_id"] == state["runner_instance_id"]
        return state, client
    def request(client, op, **args):
        args.setdefault("conversation_number", 42)
        return client.request({"op":op, "protocol_version":SPIKE_PROTOCOL_VERSION, **args})
    def await_result(client, request_id):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            result = request(client, "sandbox_project_poll", execution_request_id=request_id)
            if result["status"] != "running":
                return result
            time.sleep(.1)
        raise AssertionError("Runner test result timed out")
    try:
        state, client = start()
        opened = request(client, "submit_sandbox_project", execution_request_id="a"*32,
                         sandbox_spec={"action":"open", "root":"workspace", "cwd":"."})
        assert opened["status"] == "accepted", opened
        opened = await_result(client, "a"*32)
        assert opened["status"] == "completed", opened
        denied = request(client, "sandbox_project_status", project_id="a"*32, conversation_number=43)
        assert denied["status"] == "error" and denied["error_type"] == "PermissionError", denied
        live = request(client, "submit_sandbox_project", execution_request_id="b"*32,
                       sandbox_spec={"action":"run", "project_id":"a"*32, "toolchains":[], "timeout":120,
                         "cmd":"Set-Content a.txt 'interrupted'; Write-Output ('LIVE:'+$PID); Start-Sleep -Seconds 90"})
        assert live["status"] == "accepted", live
        import re
        deadline = time.monotonic() + 20
        child_pid = None
        while time.monotonic() < deadline:
            live = request(client, "sandbox_project_poll", execution_request_id="b"*32)
            hit = re.search(r"LIVE:(\d+)", live["incremental_output"]["stdout"]["content"])
            if hit:
                child_pid = int(hit.group(1)); break
            assert live["status"] == "running", live
            time.sleep(.2)
        assert child_pid and child_pid != state["process_id"]
        denied = request(client, "sandbox_cancel", execution_request_id="b"*32, conversation_number=43)
        assert denied["status"] == "error" and denied["error_type"] == "PermissionError", denied
        assert query_process_identity(child_pid)
        # Kill ONLY the verified isolated Runner spawned by this fixture, not
        # a host/installed Runner or a model-provided arbitrary process ID.
        assert matches_spawned_runner(process, state) and identity_matches(state, query_process_identity(state["process_id"]))
        os.kill(state["process_id"], signal.SIGTERM)
        process.wait(timeout=10)
        deadline = time.monotonic() + 8
        while query_process_identity(child_pid) and time.monotonic() < deadline:
            time.sleep(.1)
        assert query_process_identity(child_pid) is None, "Contained process remained after Runner death"
        replacement, client = start()
        assert replacement["runner_instance_id"] != state["runner_instance_id"]
        status = request(client, "sandbox_project_status", project_id="a"*32)
        assert status["pending_execution"]["execution_request_id"] == "b"*32, status
        recovered = request(client, "sandbox_project_recover", project_id="a"*32, execution_request_id="b"*32)
        assert recovered["status"] == "completed" and recovered["generation"] == opened["generation"] and not recovered["replayed"], recovered
        assert (root/"a.txt").read_text() == "original"
        status = request(client, "sandbox_project_status", project_id="a"*32)
        assert status["change_count"] == 0 and not status["pending_execution"], status
        next_run = request(client, "submit_sandbox_project", execution_request_id="c"*32,
                           sandbox_spec={"action":"run","project_id":"a"*32,"toolchains":[],
                                         "cmd":"Write-Output 'RETAINED-OUTPUT'"})
        assert next_run["status"] == "accepted", next_run
        terminal = await_result(client, "c"*32)
        assert terminal["status"] == "completed" and terminal["retained_terminal_output"], terminal
        assert client.shutdown()["status"] == "stopping"
        process.wait(timeout=10)
        _, client = start()
        replay = request(client, "sandbox_project_poll", execution_request_id="c"*32)
        assert replay["retained_terminal_output"] and "RETAINED-OUTPUT" in replay["incremental_output"]["stdout"]["content"], replay
        denied = request(client, "sandbox_project_poll", execution_request_id="c"*32, conversation_number=43)
        assert denied["status"] == "error" and denied["error_type"] == "PermissionError", denied
        assert request(client, "sandbox_project_close", project_id="a"*32)["closed"]
        assert client.shutdown()["status"] == "stopping"
        process.wait(timeout=10)
    finally:
        if process is not None and process.poll() is None:
            terminate_owned_process_tree(process)


def test_real_policy_revocation(project):
    _native()
    from execution.sandbox_execution import sandbox_policy
    from threading import Event
    root, storage, loader = project
    (root/"a.txt").write_text("original")
    _open(project)
    spec = p.validate_project_spec({"action":"run", "project_id":"a"*32, "cmd":"Set-Content a.txt 'modified'; Write-Output READY; Start-Sleep -Seconds 30", "toolchains":[], "timeout":60})
    ready = Event()
    with ThreadPoolExecutor(1) as executor:
        future = executor.submit(p.run_project, spec, loader, "b"*32, storage=storage,
                                 progress=lambda channel, raw: ready.set() if b"READY" in raw else None)
        assert ready.wait(20)
        set_sandbox_policy(storage, enabled=False, expected_sha256=sandbox_policy(storage)["config_sha256"])
        result = future.result(timeout=20)
    assert result["status"] == "cancelled" and not result["snapshot_promoted"], result
    assert (root/"a.txt").read_text() == "original"
    with pytest.raises(Exception, match="disabled"):
        _run(project, "Write-Output blocked", toolchains=[])


def test_real_concurrent_private_isolation(project):
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Bundled Python unavailable")
    root, storage, loader = project
    private_canary = storage / "private-secret.txt"
    private_canary.write_text("private-value")
    (root/"main.txt").write_text("initial")
    (root/"probe.py").write_text("""from pathlib import Path
import sys
for label, name in zip(('PRIVATE', 'OTHER'), sys.argv[1:3]):
    try:
        Path(name).read_bytes()
    except OSError:
        print(label + '-DENIED')
    else:
        raise RuntimeError(label + ' unexpectedly readable')
    try:
        Path(name).write_bytes(b'escape')
    except OSError:
        print(label + '-WRITE-DENIED')
    else:
        raise RuntimeError(label + ' unexpectedly writable')
Path('main.txt').write_text(sys.argv[3])
""")
    start_a = _open(project)
    p.open_project({"root":"test", "cwd":"."}, loader, "d"*32, storage=storage)
    private_other = p._project("a"*32, storage)/start_a["generation"]/"main.txt"
    def make(project_id, marker):
        script = f"python probe.py '{private_canary}' '{private_other}' '{marker}'; exit $LASTEXITCODE"
        return p.validate_project_spec({"action":"run", "project_id":project_id, "cmd":script,"timeout":30})
    with ThreadPoolExecutor(2) as executor:
        a = executor.submit(p.run_project, make("a"*32,"A"), loader,"b"*32,storage=storage)
        b = executor.submit(p.run_project, make("d"*32,"B"), loader,"e"*32,storage=storage)
        results = [a.result(timeout=45),b.result(timeout=45)]
    for result in results:
        assert result["status"] == "completed" and result["token_verified"], result
        assert "PRIVATE-DENIED" in result["stdout"]["content"] and "OTHER-DENIED" in result["stdout"]["content"], result
        assert "PRIVATE-WRITE-DENIED" in result["stdout"]["content"] and "OTHER-WRITE-DENIED" in result["stdout"]["content"], result
    assert (root/"main.txt").read_text() == "initial"
    assert private_canary.read_text() == "private-value"


def test_sandbox_node_compile_cache_disabled_without_inheriting_host_settings(tmp_path, monkeypatch):
    bundled = tmp_path / "bundled"
    bundled.mkdir()
    source = bundled / "node.exe"
    source.write_bytes(b"fixture-node")
    npm_bin = bundled / "node-runtime/node_modules/npm/bin"
    npm_bin.mkdir(parents=True)
    (npm_bin / "npm-cli.js").write_text("fixture npm", encoding="utf-8")
    (npm_bin / "npx-cli.js").write_text("fixture npx", encoding="utf-8")
    monkeypatch.setenv("PLA_EXECUTION_NODE", str(source))
    host = {
        "NODE_DISABLE_COMPILE_CACHE": "host-sentinel",
        "NODE_OPTIONS": "--host-sentinel",
        "npm_config_cache": str(tmp_path / "host-cache"),
        "npm_config_userconfig": str(tmp_path / "host-user-config"),
        "npm_config_globalconfig": str(tmp_path / "host-global-config"),
        "NPM_TOKEN": "fixture-host-token",
    }
    for name, value in host.items():
        monkeypatch.setenv(name, value)
    work = tmp_path / "node-job"
    work.mkdir()
    paths, env, staged_sdk = p._toolchains(work, ["node"])
    target = work / ".pla-sandbox-node"
    assert paths == [str(target), str(target / "runtime")]
    assert staged_sdk == (0, 0)
    assert env["NODE_DISABLE_COMPILE_CACHE"] == "1"
    assert env["NODE_OPTIONS"] == "--preserve-symlinks --preserve-symlinks-main"
    assert env["npm_config_offline"] == "true"
    assert env["npm_config_cache"] == str(work / ".pla-sandbox-npm-cache")
    assert set(env) == {
        "NODE_DISABLE_COMPILE_CACHE", "NODE_OPTIONS", "PLA_SANDBOX_NODE_EXE",
        "PLA_SANDBOX_NPM_CLI", "PLA_SANDBOX_NPX_CLI",
        "npm_config_offline", "npm_config_cache", "npm_config_userconfig",
        "npm_config_globalconfig",
    }
    assert Path(env["PLA_SANDBOX_NODE_EXE"]).read_bytes() == source.read_bytes()
    assert Path(env["PLA_SANDBOX_NPM_CLI"]).read_text(encoding="utf-8") == "fixture npm"
    assert Path(env["PLA_SANDBOX_NPX_CLI"]).read_text(encoding="utf-8") == "fixture npx"
    assert Path(env["npm_config_userconfig"]) == work / ".pla-sandbox-npmrc-user"
    assert Path(env["npm_config_globalconfig"]) == work / ".pla-sandbox-npmrc-global"
    assert Path(env["npm_config_userconfig"]).read_bytes() == b""
    assert Path(env["npm_config_globalconfig"]).read_bytes() == b""
    non_node = tmp_path / "non-node-job"
    non_node.mkdir()
    # A selected non-Node toolchain must not get the Node-only environment.
    monkeypatch.setattr(p, "_stage_python", lambda work: work / "python.exe")
    assert p._toolchains(non_node, ["python"]) == ([str(non_node)], {}, (0, 0))
    assert {name: os.environ[name] for name in host} == host


def test_node_npm_offline_build(project):
    _native()
    if not os.environ.get("PLA_EXECUTION_NODE"):
        pytest.skip("Bundled Node unavailable")
    root, _, _ = project
    (root/"package.json").write_text('{"name":"pla-fixture","version":"1.0.0","scripts":{"build":"node build.js"}}')
    (root/"node_modules").mkdir()
    (root/"node_modules/localdep").mkdir()
    (root/"node_modules/localdep/index.js").write_text("module.exports='vendor-ok';")
    (root/"build.js").write_text("require('fs').writeFileSync('dist.out', require('localdep')); console.log('BUILT')")
    _open(project)
    result = _run(project, "npm run build --offline; if ($LASTEXITCODE) {exit $LASTEXITCODE}; npx --version; exit $LASTEXITCODE", toolchains=["node"], timeout=60)
    assert result["status"] == "completed", result["stderr"]["content"]
    assert "BUILT" in result["stdout"]["content"]


@pytest.mark.parametrize("sdk", ["java", "go", "dotnet", "rust"])
def test_real_multilanguage_project_build_and_publish(project, monkeypatch, sdk):
    _native()
    if p.sdk_home(sdk) is None:
        pytest.skip(f"Local official {sdk} SDK not provisioned")
    root, storage, loader = project
    if sdk == "java":
        (root/"Main.java").write_text('public class Main { public static void main(String[] args) { if (Helper.twice(21) != 42) throw new AssertionError(); System.out.println("JAVA-OK"); } }')
        (root/"Helper.java").write_text("class Helper { static int twice(int n) { return n*2; } }")
        # jar CLI (also stdout mode) creates a temporary file and probes the
        # inaccessible drive root. Use the standard JDK JarOutputStream in the
        # real contained build; no host packaging or ACL workaround.
        (root/"PackageJar.java").write_text("""import java.nio.file.*;
import java.util.jar.*;
public class PackageJar {
  public static void main(String[] args) throws Exception {
    Manifest m = new Manifest();
    m.getMainAttributes().putValue("Manifest-Version", "1.0");
    m.getMainAttributes().putValue("Main-Class", "Main");
    try (var out = new JarOutputStream(Files.newOutputStream(Path.of("artifact.jar")), m)) {
      for (String name : new String[]{"Main.class","Helper.class"}) {
        out.putNextEntry(new JarEntry(name));
        Files.copy(Path.of("classes",name),out);
        out.closeEntry();
      }
    }
  }
}""")
        script = "New-Item -ItemType Directory classes,packager | Out-Null; javac -d classes Main.java Helper.java; if ($LASTEXITCODE) {exit $LASTEXITCODE}; javac -d packager PackageJar.java; if ($LASTEXITCODE) {exit $LASTEXITCODE}; java -cp packager PackageJar; if ($LASTEXITCODE) {exit $LASTEXITCODE}; java -jar artifact.jar; exit $LASTEXITCODE"
        marker, artifact = "JAVA-OK", "artifact.jar"
    elif sdk == "go":
        (root/"go.mod").write_text("module example.invalid/fixture\n\ngo 1.22\n")
        (root/"main.go").write_text('package main\nimport "fmt"\nfunc main(){fmt.Println("GO-OK",twice(21))}\n')
        (root/"helper.go").write_text("package main\nfunc twice(n int) int{return 2*n}\n")
        (root/"helper_test.go").write_text('package main\nimport "testing"\nfunc TestTwice(t *testing.T){if twice(21)!=42 {t.Fatal("wrong")}}\n')
        script = "go test -p 2 ./...; if ($LASTEXITCODE) {exit $LASTEXITCODE}; go build -p 2 -o artifact.exe .; if ($LASTEXITCODE) {exit $LASTEXITCODE}; & .\\artifact.exe; exit $LASTEXITCODE"
        marker, artifact = "GO-OK 42", "artifact.exe"
    elif sdk == "dotnet":
        (root/"Fixture.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework><UseAppHost>false</UseAppHost><NuGetAudit>false</NuGetAudit></PropertyGroup></Project>')
        (root/"Program.cs").write_text('using System; if (Helper.Twice(21)!=42) throw new Exception(); Console.WriteLine("DOTNET-OK");')
        (root/"Helper.cs").write_text('static class Helper { public static int Twice(int n) => n * 2; }')
        script = "dotnet restore Fixture.csproj --configfile $env:PLA_SANDBOX_NUGET_CONFIG --disable-parallel; if ($LASTEXITCODE) {exit $LASTEXITCODE}; dotnet build Fixture.csproj --no-restore -m:1 -p:UseSharedCompilation=false; if ($LASTEXITCODE) {exit $LASTEXITCODE}; dotnet bin/Debug/net8.0/Fixture.dll; exit $LASTEXITCODE"
        marker, artifact = "DOTNET-OK", "bin/Debug/net8.0/Fixture.dll"
    else:
        (root/"src").mkdir()
        (root/"Cargo.toml").write_text('[package]\nname="fixture"\nversion="0.1.0"\nedition="2021"\n')
        (root/"src/main.rs").write_text('mod helper; fn main(){assert_eq!(helper::twice(21),42); println!("RUST-OK");}')
        (root/"src/helper.rs").write_text('pub fn twice(n:i32)->i32 {n*2}\n#[test] fn test_twice(){assert_eq!(twice(21),42);}')
        script = "cargo test --offline -j1; if ($LASTEXITCODE) {exit $LASTEXITCODE}; cargo build --offline -j1; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Copy-Item -LiteralPath (Join-Path $env:CARGO_TARGET_DIR 'debug/fixture.exe') artifact.exe; & .\\artifact.exe; exit $LASTEXITCODE"
        marker, artifact = "RUST-OK", "artifact.exe"
    _open(project)
    result = _run(project, script, toolchains=[sdk], timeout=180)
    assert result["status"] == "completed" and result["token_verified"] and result["process_tree"] == "job_confirmed_empty", result
    assert marker in result["stdout"]["content"], result
    assert not (root/artifact).exists()
    changes = p.project_status("a"*32, loader, storage=storage)["changes"]
    expected = next(row["after"] for row in changes if row["path"] == artifact)
    receipt = _publish(project, [artifact], monkeypatch)
    assert receipt["status"] == "completed", receipt
    import hashlib
    assert hashlib.sha256((root/artifact).read_bytes()).hexdigest() == expected["sha256"]


def test_sdk_configuration_is_not_caller_controlled(project):
    with pytest.raises(ValueError, match="Unexpected"):
        p.validate_project_spec({"action": "run", "project_id":"a"*32, "cmd":"echo x",
                                 "toolchains":["java"], "java_home":"C:/Users"})


def test_real_sandbox_artifact_to_professional_provider_composition(project, monkeypatch):
    """No simulated provider response: build in AppContainer, publish, inspect
    through the real Office OpenXML provider, and bind its output to a native
    receipt-backed text mutation in a single Broker composition."""
    _native()
    if not os.environ.get("PLA_EXECUTION_PYTHON"):
        pytest.skip("Bundled Python unavailable")
    import asyncio
    import json
    import sys
    from fastmcp.client.transports import PythonStdioTransport
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.capability_registry import CapabilityRegistry
    from capabilities.capability_batch import batch_descriptor, register_batch_handler
    from capabilities.batch_read_capabilities import batch_read_descriptor, register_batch_read_handler
    from capabilities.native_capabilities import native_core_descriptors, register_native_core_handlers
    from runtime.task_store import TaskStore
    from mcp_runtime.mcp_client_manager import MCPClientManager
    root, storage, _ = project
    (root/"build.py").write_text("""import zipfile
with zipfile.ZipFile('report.pptx', 'w') as z:
    z.writestr('[Content_Types].xml', '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
    z.writestr('ppt/slides/slide1.xml', '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:sp><a:t>Contained report</a:t></p:sp></p:sld>')
""")
    _open(project)
    result = _run(project, "python build.py; exit $LASTEXITCODE", toolchains=["python"])
    assert result["snapshot_promoted"] and result["status"] == "completed", result
    published = _publish(project, ["report.pptx"], monkeypatch)
    assert published["status"] == "completed", published
    from tooling import batch_read
    monkeypatch.setattr(batch_read, "root_policy", project[2])

    repo = Path(__file__).resolve().parents[1]
    registry = CapabilityRegistry()
    manager = MCPClientManager(registry, discovery_timeout=20, invoke_timeout=20)
    broker = CapabilityBroker(registry, manager)
    store = TaskStore(db_path=storage/"composition.sqlite")
    registry.register_provider("core", [batch_descriptor(), batch_read_descriptor(), *native_core_descriptors(receipts=True)])
    register_batch_handler(registry, broker, lambda: store)
    register_batch_read_handler(broker)
    register_native_core_handlers(broker, lambda: store)
    manifest = json.loads((repo/"provider_manifests/office.json").read_text(encoding="utf-8"))
    manager.add_provider("office", PythonStdioTransport(repo/"providers/office_enhancement_server.py",
        python_cmd=sys.executable, cwd=str(repo), env={"AGENT_WORKSPACE":str(root), "PLA_DATA_ROOT":str(storage),
        "PLA_DESKTOP_RUNTIME":"0"}, keep_alive=False),
        tool_allowlist=["pptx_inspect"], tool_overrides=manifest["tool_overrides"])
    async def scenario():
        await manager.discover_provider("office")
        return await broker.invoke("core.capability_batch", {"receipt_id":"d"*32, "steps":[
            {"id":"hash","capability_id":"core.read_paths","arguments":{"root":"test","paths":["report.pptx"],"metadata_only":True},
             "parallel_group":"readers","select":{"sha":["data","results",0,"sha256"]}},
            {"id":"inspect","capability_id":"office.pptx_inspect","arguments":{"root":"workspace","input_path":"report.pptx"},
             "parallel_group":"readers","select":{"count":["data","slide_count"]}},
            {"id":"write","capability_id":"core.write_text","arguments":{"root":"test","path":"summary.txt","receipt_id":"e"*32},
             "bindings":[{"argument":"content","from":{"step":"inspect","path":["data","slides",0,"text_preview"]}}],
             "when":{"from":{"step":"inspect","path":["data","slide_count"]},"equals":1}},
            {"id":"verify","capability_id":"core.read_text","arguments":{"root":"test","path":"summary.txt","line_numbers":False},
             "select":{"text":["data","content"]}}
        ]})
    try:
        outcome = asyncio.run(scenario())["data"]
        assert outcome["status"] == "completed", json.dumps(outcome, ensure_ascii=False)
        assert outcome["steps"][-1]["result"]["text"] == "Contained report"
        assert outcome["steps"][2]["handles"]["execution_receipt"]["task_id"] == "e"*32
        assert store.get("d"*32)["status"] == "completed"
    finally:
        store.close()

