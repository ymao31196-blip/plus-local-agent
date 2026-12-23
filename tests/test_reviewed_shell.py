"""Source-level checks: remote proposals cannot cause shell execution."""
from pathlib import Path
import os
import time
from threading import Event, Thread
from unittest.mock import Mock

import pytest

from capabilities.reviewed_shell_capabilities import reviewed_shell_descriptors, register_reviewed_shell_handlers
from execution import reviewed_shell as shell
from host.workspace_manager import RootDefinition, RootPolicy


@pytest.fixture
def state(tmp_path):
    storage = tmp_path / "data"
    workspace = storage / "workspace"
    workspace.mkdir(parents=True)
    resources = tmp_path / "resources"
    resources.mkdir()
    return storage, resources, storage / "config" / "workspaces.yaml", RootPolicy({
        "workspace": RootDefinition("workspace", workspace),
        "pla": RootDefinition("pla", resources, write=False, execute=False),
        "readonly": RootDefinition("readonly", resources, execute=False),
    })


def propose(state, **kwargs):
    return shell.propose(storage=state[0], policy=state[3], **kwargs)


def decide(state, record, approve):
    return shell.desktop_decide(*state[:3], request_id=record["request_id"],
                                expected_sha256=record["proposal_sha256"], approve=approve)


def test_propose_never_spawns_and_requires_exact_local_decision(state, monkeypatch):
    run = Mock()
    monkeypatch.setattr(shell, "controlled_run", run)
    launch = Mock()
    monkeypatch.setattr(shell, "Thread", launch)
    result = propose(state, cmd="Write-Output '测试' | Out-String")
    assert result["status"] == "awaiting_local_review"
    record, = shell.list_pending(state[0])
    assert record["proposal"]["cmd"] == "Write-Output '测试' | Out-String"
    assert record["proposal_sha256"] == shell._digest(record["proposal"])
    assert shell.status(result["request_id"], storage=state[0])["status"] == "awaiting_local_review"
    with pytest.raises(ValueError, match="changed after review"):
        shell.desktop_decide(*state[:3], request_id=result["request_id"], expected_sha256="0" * 64, approve=True)
    run.assert_not_called()
    launch.assert_not_called()
    assert decide(state, record, False)["status"] == "rejected"
    with pytest.raises(ValueError, match="no longer pending"):
        decide(state, record, True)
    launch.assert_not_called()


def test_local_approval_claims_once_and_keeps_immutable_command(state, monkeypatch):
    argv = Mock(return_value=["powershell.exe", "encoded-test"])
    launch = Mock()
    monkeypatch.setattr(shell, "_shell_argv", argv)
    monkeypatch.setattr(shell, "Thread", launch)
    result = propose(state, cmd="Write-Output 'test'")
    record, = shell.list_pending(state[0])
    assert decide(state, record, True)["status"] == "running"
    argv.assert_called_once_with("powershell", "Write-Output 'test'")
    launch.return_value.start.assert_called_once()
    assert shell._path(state[0], result["request_id"]).with_suffix(".decided").is_file()
    assert not shell.list_pending(state[0])
    with pytest.raises(ValueError, match="no longer pending"):
        decide(state, record, True)


@pytest.mark.parametrize("mode", ["trusted", "unrestricted"])
def test_policy_auto_authorizes_one_shot_only_through_desktop_dispatch(state, monkeypatch, mode):
    from execution import shell_authorization
    policy = shell_authorization.set_policy(
        state[0], mode=mode, expected_sha256=None,
        **({"duration_seconds": 3600, "allowed_roots": ["workspace"]}
           if mode == "trusted" else {"confirm_unrestricted": True}),
    )
    monkeypatch.setattr(shell, "_desktop_policy", lambda *args: state[3])
    launch = Mock(return_value=["powershell.exe", "encoded-test"])
    worker = Mock()
    monkeypatch.setattr(shell, "_shell_argv", launch)
    monkeypatch.setattr(shell, "Thread", lambda *args, **kwargs: worker)
    proposal = propose(state, cmd="Write-Output 'trusted one-shot'")
    assert proposal["authorization_mode_at_request"] == mode
    result = shell.dispatch_policy_authorized(*state[:3])
    assert result["status"] == "running"
    record = shell._load(shell._path(state[0], proposal["request_id"]))
    claim = __import__("json").loads(shell._path(state[0], proposal["request_id"]).with_suffix(".decided").read_text())
    expected_source = f"desktop_{mode}_policy"
    assert record["authorization"] == expected_source
    assert record["authorization_policy_sha256"] == policy["config_sha256"]
    assert claim["version"] == 2
    assert claim["authorization"] == expected_source
    assert f"desktop_{mode}_policy_authorized" in {event["event"] for event in record["audit_events"]}
    worker.start.assert_called_once()
    context = shell._ACTIVE[(state[0].resolve(), proposal["request_id"])]
    shell_authorization.set_policy(state[0], mode="reviewed", expected_sha256=policy["config_sha256"])
    assert shell.cancel_policy_authorized_active(state[0]) == 1
    assert context.cancelled.is_set()
    shell._ACTIVE.pop((state[0].resolve(), proposal["request_id"]), None)


def test_trusted_policy_does_not_authorize_old_reviewed_one_shot_proposal(state, monkeypatch):
    from execution import shell_authorization
    proposal = propose(state, cmd="Write-Output 'must still be reviewed'")
    assert proposal["authorization_mode_at_request"] == "reviewed"
    shell_authorization.set_policy(
        state[0], mode="unrestricted", expected_sha256=None,
        confirm_unrestricted=True,
    )
    assert shell.dispatch_policy_authorized(*state[:3]) is None
    assert shell.status(proposal["request_id"], storage=state[0])["status"] == "awaiting_local_review"


def test_policy_backed_decision_claim_reports_pending_without_replay(state, monkeypatch):
    import json
    from execution import shell_authorization
    from execution.runner_process_identity import current_process_identity
    policy = shell_authorization.set_policy(
        state[0], mode="unrestricted", expected_sha256=None,
        confirm_unrestricted=True,
    )
    proposal = propose(state, cmd="Write-Output 'claim pending'")
    path = shell._path(state[0], proposal["request_id"])
    record = shell._load(path)
    claim = {
        "version": 2, "proposal_sha256": record["proposal_sha256"],
        "claimed_at": time.time(), "owner": current_process_identity(),
        "authorization": "desktop_unrestricted_policy",
        "policy_sha256": policy["config_sha256"], "grant_id": policy["grant_id"],
    }
    shell._write_exclusive_claim(path.with_suffix(".decided"), claim)
    observed = shell.status(proposal["request_id"], storage=state[0])
    assert observed["status"] == "decision_pending"
    assert observed["retry_safe"] is False


@pytest.mark.parametrize("kwargs", [
    {"root": "pla"}, {"root": "readonly"}, {"cwd": ".."}, {"shell": "fish"},
    {"cmd": "Write-Output 'x'\u202e"}, {"timeout": 0},
])
def test_invalid_proposals_fail_before_review(state, kwargs):
    with pytest.raises(ValueError):
        propose(state, **{"cmd": "Write-Output 'test'", **kwargs})
    assert shell.list_pending(state[0]) == []


def test_expired_and_already_claimed_proposals_are_not_replayed(state, monkeypatch):
    result = propose(state, cmd="Write-Output 'test'")
    record, = shell.list_pending(state[0])
    path = shell._path(state[0], result["request_id"])
    path.with_suffix(".decided").touch()
    with pytest.raises(ValueError, match="already decided"):
        decide(state, record, False)
    assert shell.status(result["request_id"], storage=state[0])["status"] == "uncertain"
    assert not shell.list_pending(state[0])
    result = propose(state, cmd="Write-Output 'another'")
    record, = shell.list_pending(state[0])
    monkeypatch.setattr(shell.time, "time", lambda: record["created_at"] + shell.REQUEST_TTL + 1)
    assert shell.status(result["request_id"], storage=state[0])["status"] == "expired"
    assert not shell.list_pending(state[0])
    with pytest.raises(ValueError, match="no longer pending"):
        decide(state, record, True)


def test_status_waits_for_inflight_decision_claim_to_publish_receipt(state, monkeypatch):
    proposal = propose(state, cmd="Write-Output 'test'")
    record, = shell.list_pending(state[0])
    path = shell._path(state[0], proposal["request_id"])
    original_save = shell._save
    claim_written = Event()
    allow_publish = Event()
    status_finished = Event()
    observed = {}
    failures = []

    def delayed_save(target, record, create=False):
        if target == path and record.get("status") == "rejected":
            claim_written.set()
            if not allow_publish.wait(5):
                raise TimeoutError("test did not release the decision publication gate")
        return original_save(target, record, create=create)

    monkeypatch.setattr(shell, "_save", delayed_save)

    def reject():
        try:
            shell.desktop_decide(*state[:3], request_id=proposal["request_id"],
                                 expected_sha256=record["proposal_sha256"], approve=False)
        except Exception as exc:  # surface worker-thread failures in the test thread
            failures.append(exc)

    def read_status():
        try:
            observed.update(shell.status(proposal["request_id"], storage=state[0]))
        except Exception as exc:
            failures.append(exc)
        finally:
            status_finished.set()

    decision_thread = Thread(target=reject)
    decision_thread.start()
    assert claim_written.wait(3), {"failures": [repr(item) for item in failures],
                                  "receipt": shell._load(path)}
    status_thread = Thread(target=read_status)
    status_thread.start()
    time.sleep(.05)
    assert not status_finished.is_set(), "status must wait for the in-flight decision transaction"
    allow_publish.set()
    decision_thread.join(3)
    status_thread.join(3)
    assert not decision_thread.is_alive() and not status_thread.is_alive()
    assert not failures, failures
    assert observed["status"] == "rejected"


def test_status_reports_live_desktop_decision_claim_as_pending(state):
    from execution.runner_process_identity import current_process_identity

    proposal = propose(state, cmd="Write-Output 'test'")
    record, = shell.list_pending(state[0])
    claim = shell._path(state[0], proposal["request_id"]).with_suffix(".decided")
    claim.write_text(shell._json({
        "version": 1,
        "proposal_sha256": record["proposal_sha256"],
        "claimed_at": time.time(),
        "owner": current_process_identity(),
    }).decode("utf-8"), encoding="utf-8")

    observed = shell.status(proposal["request_id"], storage=state[0])
    assert observed["status"] == "decision_pending"
    assert "poll" in observed["message"] and "do not resubmit" in observed["message"]


def test_status_keeps_stale_or_unverifiable_decision_claim_uncertain(state):
    proposal = propose(state, cmd="Write-Output 'test'")
    record, = shell.list_pending(state[0])
    claim = shell._path(state[0], proposal["request_id"]).with_suffix(".decided")
    claim.write_text(shell._json({
        "version": 1,
        "proposal_sha256": record["proposal_sha256"],
        "claimed_at": time.time() - shell.DECISION_CLAIM_GRACE_SECONDS - 1,
        "owner": {"process_id": 999_999_999, "creation_time_100ns": 1, "image_path": "missing.exe"},
    }).decode("utf-8"), encoding="utf-8")

    observed = shell.status(proposal["request_id"], storage=state[0])
    assert observed["status"] == "uncertain"
    assert "do not replay" in observed["message"]


def test_only_propose_and_status_are_exposed_to_runtime():
    names = {item.id for item in reviewed_shell_descriptors()}
    assert names == {"runtime.process_shell_request", "runtime.process_shell_status"}
    broker = Mock()
    register_reviewed_shell_handlers(broker)
    assert {call.args[0] for call in broker.register_internal_handler.call_args_list} == names
    project = Path(__file__).resolve().parents[1]
    assert 'command != "reviewed_shell"' in (project / "desktop/src-tauri/src/main.rs").read_text(encoding="utf-8")
    assert 'id="reviewed-shell-refresh"' in (project / "desktop/ui/index.html").read_text(encoding="utf-8")
    ui = (project / "desktop/ui/program-permissions.js").read_text(encoding="utf-8")
    assert "command.textContent = proposal.cmd" in ui
    assert "window.confirm" in ui
    assert "request_id" not in reviewed_shell_descriptors()[0].input_schema["properties"]


def test_receipt_handles_are_generated_and_not_reused(state):
    first = propose(state, cmd="Write-Output 'test'")
    second = propose(state, cmd="Write-Output 'test'")
    assert first["request_id"] != second["request_id"]
    assert len(shell.list_pending(state[0])) == 2
    with pytest.raises(ValueError, match="Invalid reviewed shell request ID"):
        shell.status("../bad", storage=state[0])


def _grant(state, record):
    return shell.grant_exact_rule(*state[:3], request_id=record["request_id"],
        expected_sha256=record["proposal_sha256"], config_sha256=shell.rule_snapshot(state[0])["config_sha256"])


def test_standing_rule_only_dispatches_new_identical_requests(state, monkeypatch):
    launch = Mock()
    monkeypatch.setattr(shell, "Thread", launch)
    monkeypatch.setattr(shell, "_shell_argv", Mock(return_value=["powershell.exe"]))
    original = propose(state, cmd="Write-Output 'fixture'")
    record, = shell.list_pending(state[0])
    rule = _grant(state, record)
    assert len(rule["rules"]) == 1
    assert shell.dispatch_exact_rules(*state[:3]) is None  # Existing request is not retroactively approved.
    time.sleep(.01)
    changed = propose(state, cmd="Write-Output 'fixture' # different")
    timeout_changed = propose(state, cmd="Write-Output 'fixture'", timeout=301)
    shell_changed = propose(state, cmd="Write-Output 'fixture'", shell="cmd")
    (state[0] / "workspace" / "nested").mkdir()
    cwd_changed = propose(state, cmd="Write-Output 'fixture'", cwd="nested")
    new = propose(state, cmd="Write-Output 'fixture'")
    result = shell.dispatch_exact_rules(*state[:3])
    assert result["request_id"] == new["request_id"] and result["authorization"] == "exact_rule"
    assert result["status"] == "running"
    launch.return_value.start.assert_called_once()
    assert shell.dispatch_exact_rules(*state[:3]) is None
    for item in (original, changed, timeout_changed, shell_changed, cwd_changed):
        assert shell.status(item["request_id"], storage=state[0])["status"] == "awaiting_local_review"
    shell._ACTIVE.pop((state[0].resolve(), new["request_id"]))


def test_rule_revoke_cas_and_corruption_fail_closed(state, monkeypatch):
    launch = Mock()
    monkeypatch.setattr(shell, "Thread", launch)
    propose(state, cmd="Write-Output 'fixture'")
    record, = shell.list_pending(state[0])
    with pytest.raises(ValueError, match="changed after review"):
        shell.grant_exact_rule(*state[:3], request_id=record["request_id"],
            expected_sha256="0" * 64, config_sha256=None)
    rule = _grant(state, record)
    time.sleep(.01)
    new = propose(state, cmd="Write-Output 'fixture'")
    with pytest.raises(ValueError, match="permissions changed"):
        shell.revoke_exact_rule(state[0], rule_id=record["proposal_sha256"], config_sha256=None)
    result = shell.revoke_exact_rule(state[0], rule_id=record["proposal_sha256"], config_sha256=rule["config_sha256"])
    assert result["rules"] == [] and shell.dispatch_exact_rules(*state[:3]) is None
    shell._rules_path(state[0]).write_text("corrupt policy", encoding="utf-8")
    assert shell.dispatch_exact_rules(*state[:3]) is None
    assert shell.status(new["request_id"], storage=state[0])["status"] == "awaiting_local_review"
    launch.assert_not_called()


def test_exact_rule_revalidates_current_working_directory(state, monkeypatch):
    nested = state[0] / "workspace" / "nested"
    nested.mkdir()
    propose(state, cmd="Write-Output 'fixture'", cwd="nested")
    record, = shell.list_pending(state[0])
    _grant(state, record)
    time.sleep(.01)
    new = propose(state, cmd="Write-Output 'fixture'", cwd="nested")
    nested.rmdir()
    launch = Mock()
    monkeypatch.setattr(shell, "Thread", launch)
    assert shell.dispatch_exact_rules(*state[:3]) is None
    assert shell.status(new["request_id"], storage=state[0])["status"] == "awaiting_local_review"
    launch.assert_not_called()


@pytest.mark.skipif(os.name != "nt", reason="Windows native shell")
def test_manager_supervisor_runs_preapproved_exact_command(state):
    import ctypes
    from desktop_runtime.manager import Manager
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Reviewed native shell intentionally refuses elevated Desktop")
    storage, resources = state[:2]
    manager = Manager(storage, resources)
    manager.children["runtime"] = Mock(poll=Mock(return_value=None))
    original = propose(state, cmd="Write-Output 'PLA-AUTO-RULE-OK' | ForEach-Object { $_ }")
    record, = shell.list_pending(storage)
    rules = manager.dispatch("reviewed_shell", {"operation": "grant_exact", "request_id": original["request_id"],
        "expected_sha256": record["proposal_sha256"], "config_sha256": None})
    try:
        time.sleep(.01)
        repeated = propose(state, cmd=record["proposal"]["cmd"])
        manager._lifecycle_supervisor.start()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            observed = shell.status(repeated["request_id"], storage=storage)
            if observed["status"] not in {"running", "awaiting_local_review"}:
                break
            time.sleep(0.05)
        assert observed["status"] == "completed", observed
        assert observed["authorization"] == "exact_rule"
        assert observed["result"]["returncode"] == 0
        assert "PLA-AUTO-RULE-OK" in observed["result"]["stdout"]
        manager.dispatch("reviewed_shell", {"operation": "revoke_exact", "rule_id": record["proposal_sha256"],
            "config_sha256": rules["config_sha256"]})
        assert shell.status(original["request_id"], storage=storage)["status"] == "awaiting_local_review"
    finally:
        manager._lifecycle_supervisor.stop()
        shell.cancel_active(storage)


def test_retention_prunes_only_old_terminal_or_unclaimed_records(state, monkeypatch):
    first = propose(state, cmd="Write-Output 'old terminal'")
    record, = shell.list_pending(state[0])
    decide(state, record, False)
    second = propose(state, cmd="Write-Output 'uncertain'")
    shell._path(state[0], second["request_id"]).with_suffix(".decided").touch()
    old_time = time.time()
    monkeypatch.setattr(shell.time, "time", lambda: old_time + shell.RECEIPT_TTL + 60)
    shell._prune_old_receipts(state[0])
    assert not shell._path(state[0], first["request_id"]).exists()
    assert shell._path(state[0], second["request_id"]).exists()


def test_receipt_load_and_replace_retry_transient_windows_sharing_violations(state, monkeypatch):
    from pathlib import Path
    proposal = propose(state, cmd="Write-Output 'sharing fixture'")
    path = shell._path(state[0], proposal["request_id"])
    original_read = Path.read_text
    read_attempts = {"count": 0}

    def flaky_read(self, *args, **kwargs):
        if self == path and read_attempts["count"] < 2:
            read_attempts["count"] += 1
            raise PermissionError("simulated Windows sharing violation")
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", flaky_read)
    assert shell._load(path)["request_id"] == proposal["request_id"]
    assert read_attempts["count"] == 2

    original_replace = shell.os.replace
    replace_attempts = {"count": 0}

    def flaky_replace(source, destination):
        if Path(destination) == path and replace_attempts["count"] < 8:
            replace_attempts["count"] += 1
            raise PermissionError("simulated Windows sharing violation")
        return original_replace(source, destination)

    monkeypatch.setattr(shell.os, "replace", flaky_replace)
    record = shell._load(path)
    record["retry_test"] = True
    shell._save(path, record)
    assert replace_attempts["count"] == 8
    assert original_read(path, encoding="utf-8").find('"retry_test":true') >= 0


@pytest.mark.parametrize("blocked_attempts", [19, 20])
def test_receipt_replace_has_a_finite_budget(state, monkeypatch, blocked_attempts):
    proposal = propose(state, cmd="echo fixture", shell="cmd")
    path = shell._path(state[0], proposal["request_id"])
    original = path.read_bytes()
    record = shell._load(path)
    record["status"] = "rejected"
    replace = os.replace
    attempts = []

    def busy(source, destination):
        assert destination == path
        attempts.append(source)
        if len(attempts) <= blocked_attempts:
            raise PermissionError("busy receipt")
        return replace(source, destination)

    sleeps = []
    monkeypatch.setattr(shell, "time", Mock(wraps=time, sleep=sleeps.append))
    monkeypatch.setattr(shell.os, "replace", busy)
    if blocked_attempts == 20:
        with pytest.raises(PermissionError, match="busy receipt"):
            shell._save(path, record)
        assert path.read_bytes() == original
    else:
        shell._save(path, record)
        assert shell._load(path)["status"] == "rejected"
    assert len(attempts) == 20 and len(set(attempts)) == 1
    assert not attempts[0].exists()
    assert sleeps == pytest.approx([0.025 * i for i in range(1, 20)])
    assert sum(sleeps) < shell.DECISION_CLAIM_GRACE_SECONDS


@pytest.mark.skipif(os.name != "nt", reason="Windows receipt replacement")
@pytest.mark.parametrize("release_during_save", [True, False])
def test_manager_decision_with_open_receipt(state, monkeypatch, release_during_save):
    import ctypes
    from threading import Timer
    from desktop_runtime.manager import Manager

    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Reviewed native shell intentionally refuses elevated Desktop")
    storage, resources = state[:2]
    manager = Manager(storage, resources)
    proposal = propose(state, cmd="echo reviewed-once", shell="cmd", timeout=5)
    path = shell._path(storage, proposal["request_id"])
    claim = path.with_suffix(".decided")
    original = path.read_bytes()
    args = {"operation": "decide", "approve": True, "request_id": proposal["request_id"],
            "expected_sha256": shell._load(path)["proposal_sha256"]}
    workers = Mock(wraps=Thread)
    monkeypatch.setattr(shell, "Thread", workers)
    with path.open("rb") as reader:
        if release_during_save:
            release = Timer(1.95, reader.close)
            release.start()
            try:
                assert manager.dispatch("reviewed_shell", args)["status"] == "running"
                assert reader.closed
            finally:
                release.join()
        else:
            with pytest.raises(PermissionError):
                manager.dispatch("reviewed_shell", args)

    assert claim.is_file() and not shell.list_pending(storage)
    claim_bytes = claim.read_bytes()
    if release_during_save:
        deadline = time.monotonic() + 10
        observed = shell.status(proposal["request_id"], storage=storage)
        while observed["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.05)
            observed = shell.status(proposal["request_id"], storage=storage)
        assert observed["status"] == "completed", observed
        assert observed["result"]["stdout"].strip() == "reviewed-once"
    else:
        assert path.read_bytes() == original
        assert shell.status(proposal["request_id"], storage=storage)["retry_safe"] is False
    with pytest.raises(ValueError, match="no longer pending|already decided"):
        manager.dispatch("reviewed_shell", args)
    assert claim.read_bytes() == claim_bytes
    assert workers.call_count == int(release_during_save)
    assert not list(path.parent.glob(".reviewed-*"))


def test_corrupt_reviewed_shell_receipt_blocks_new_proposals_and_is_visible(state):
    directory = shell._directory(state[0])
    directory.mkdir(parents=True, exist_ok=True)
    corrupt = directory / ("b" * 32 + ".json")
    corrupt.write_text("{broken", encoding="utf-8")
    errors = shell.receipt_errors(state[0])
    assert errors and errors[0]["record"] == corrupt.name
    with pytest.raises(RuntimeError, match="unreadable or corrupt"):
        propose(state, cmd="Write-Output 'must not start'")


def test_desktop_runtime_proposal_and_status_through_real_broker(state, monkeypatch):
    import asyncio
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.capability_registry import CapabilityRegistry
    from capabilities.provider_runtime_capabilities import register_provider_runtime_capabilities
    from mcp_runtime.mcp_client_manager import MCPClientManager
    from tooling import local_tools
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setenv("PLA_DATA_ROOT", str(state[0]))
    monkeypatch.setattr(local_tools, "root_policy", lambda *_: state[3])
    registry = CapabilityRegistry()
    broker = CapabilityBroker(registry, MCPClientManager(registry))
    register_provider_runtime_capabilities(registry, broker, Mock())
    result = asyncio.run(broker.invoke("runtime.process_shell_request", {"cmd": "Write-Output 'fixture'"}))
    assert not result["is_error"], result
    request = result["data"]
    assert request["status"] == "awaiting_local_review"
    observed = asyncio.run(broker.invoke("runtime.process_shell_status", {"request_id": request["request_id"]}))
    assert not observed["is_error"] and observed["data"]["status"] == "awaiting_local_review"
    assert "runtime.process_shell_approve" not in {item["id"] for item in registry.catalog("runtime")["capabilities"]}


@pytest.mark.skipif(os.name != "nt", reason="Windows native shell")
def test_local_review_launches_harmless_exact_powershell_in_temporary_workspace(state):
    import ctypes
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Reviewed native shell intentionally refuses elevated Desktop")
    result = propose(state, cmd="'pla-test-中文' | ForEach-Object { $_ }; (Get-Location).Path")
    record, = shell.list_pending(state[0])
    assert decide(state, record, True)["status"] == "running"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        observed = shell.status(result["request_id"], storage=state[0])
        if observed["status"] != "running":
            break
        time.sleep(0.05)
    assert observed["status"] == "completed", observed
    assert observed["result"]["returncode"] == 0
    assert "pla-test-中文" in observed["result"]["stdout"]
    assert str(state[0] / "workspace") in observed["result"]["stdout"]


@pytest.mark.parametrize("shell_id,command,marker", [
    ("cmd", "echo PLA_CMD_REVIEWED_ONESHOT_OK", "PLA_CMD_REVIEWED_ONESHOT_OK"),
    ("git-bash", "printf 'PLA_GIT_BASH_REVIEWED_ONESHOT_OK\\n'", "PLA_GIT_BASH_REVIEWED_ONESHOT_OK"),
])
@pytest.mark.skipif(os.name != "nt", reason="Windows native shell")
def test_local_review_runs_cmd_and_git_bash_through_shared_shell_layer(state, shell_id, command, marker):
    import ctypes
    from execution.shell_interpreters import resolve_interpreter
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Reviewed native shell intentionally refuses elevated Desktop")
    try:
        resolve_interpreter(shell_id)
    except RuntimeError as exc:
        pytest.skip(str(exc))
    result = propose(state, cmd=command, shell=shell_id, timeout=20)
    record, = shell.list_pending(state[0])
    assert decide(state, record, True)["status"] == "running"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        observed = shell.status(result["request_id"], storage=state[0])
        if observed["status"] != "running":
            break
        time.sleep(0.05)
    assert observed["status"] == "completed", observed
    assert observed["result"]["returncode"] == 0
    assert marker in observed["result"]["stdout"], observed
    assert {item["event"] for item in observed["audit_events"]} >= {
        "request_created", "desktop_approved", "runtime_started", "runtime_finished"
    }


def test_proposal_receipt_owner(state):
    from runtime.ownership import CURRENT_EXECUTION_OWNER
    principal = CURRENT_EXECUTION_OWNER.set(36)
    try:
        result = propose(state, cmd="Write-Output 'owner only'")
        assert shell.status(result["request_id"], storage=state[0])["status"] == "awaiting_local_review"
        for other in (37, None):
            token = CURRENT_EXECUTION_OWNER.set(other)
            try:
                with pytest.raises(PermissionError, match="receipt unavailable"):
                    shell.status(result["request_id"], storage=state[0])
            finally:
                CURRENT_EXECUTION_OWNER.reset(token)
    finally:
        CURRENT_EXECUTION_OWNER.reset(principal)
