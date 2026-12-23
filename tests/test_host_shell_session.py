"""Host Shell proposals require Desktop approval and Runtime-owned sessions."""
import os
import json
from pathlib import Path
import multiprocessing
from threading import Thread
import time
from unittest.mock import Mock

import pytest

from execution import host_shell_session as host
from host.workspace_manager import RootDefinition, RootPolicy
from runtime.ownership import CURRENT_EXECUTION_OWNER


@pytest.fixture
def state(tmp_path, monkeypatch):
    storage = tmp_path / "data"
    workspace = storage / "workspace"
    workspace.mkdir(parents=True)
    resources = tmp_path / "resources"
    resources.mkdir()
    workspace_config = storage / "config" / "workspaces.yaml"
    policy = RootPolicy({
        "workspace": RootDefinition("workspace", workspace),
        "pla": RootDefinition("pla", resources, write=False, execute=False),
    })
    from tooling import local_tools
    monkeypatch.setattr(local_tools, "root_policy", lambda *_: policy)
    monkeypatch.setattr(local_tools, "_relative_path", lambda target, root="workspace": ".")
    return storage, resources, workspace_config, policy


@pytest.fixture
def owner():
    token = CURRENT_EXECUTION_OWNER.set(41)
    try:
        yield 41
    finally:
        CURRENT_EXECUTION_OWNER.reset(token)


def _propose(state, **kwargs):
    return host.propose(storage=state[0], policy=state[3], **kwargs)


def _approve(state, proposal):
    return host.desktop_decide(
        state[0], state[1], state[2], request_id=proposal["request_id"],
        expected_sha256=host._load(host._path(state[0], proposal["request_id"]))["proposal_sha256"],
        approve=True,
    )


def _hold_cross_process_lock(path, ready, release):
    with host._record_lock(Path(path)):
        ready.set()
        release.wait(5)


def test_proposal_is_inert_and_desktop_decision_does_not_spawn_in_manager(state, owner, monkeypatch):
    from runtime.session_runtime import SESSION_STORE
    launch = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", launch)
    proposal = _propose(state, shell="powershell", cwd=".")
    assert proposal["status"] == "awaiting_local_review"
    assert host.status(proposal["request_id"], storage=state[0])["status"] == "awaiting_local_review"
    pending, = host.list_pending(state[0])
    assert pending["proposal"]["resolved_cwd"] == str(state[0] / "workspace")

    approved = _approve(state, proposal)
    assert approved["status"] == "approved"
    assert "session_id" not in approved
    launch.assert_not_called()
    listing = host.desktop_list(state[0])
    assert listing["pending"] == []
    assert listing["active"][0]["status"] == "approved"


def test_proposal_digest_owner_and_one_time_local_approval(state, owner, monkeypatch):
    from execution import reviewed_shell
    from runtime.session_runtime import SESSION_STORE
    monkeypatch.setattr(reviewed_shell, "_desktop_policy", lambda *args: state[3])
    launch = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", launch)
    proposal = _propose(state)
    record = host._load(host._path(state[0], proposal["request_id"]))
    with pytest.raises(ValueError, match="changed after review"):
        host.desktop_decide(state[0], state[1], state[2], request_id=proposal["request_id"],
                            expected_sha256="0" * 64, approve=True)
    approved = host.desktop_decide(state[0], state[1], state[2], request_id=proposal["request_id"],
                                   expected_sha256=record["proposal_sha256"], approve=True)
    assert approved["status"] == "approved"
    with pytest.raises(ValueError, match="no longer pending"):
        host.desktop_decide(state[0], state[1], state[2], request_id=proposal["request_id"],
                            expected_sha256=record["proposal_sha256"], approve=True)
    launch.assert_not_called()


@pytest.mark.parametrize("mode", ["trusted", "unrestricted"])
def test_policy_auto_authorizes_only_requests_created_under_current_desktop_grant(state, owner, monkeypatch, mode):
    from execution import reviewed_shell, shell_authorization
    from runtime.session_runtime import SESSION_STORE
    monkeypatch.setattr(reviewed_shell, "_desktop_policy", lambda *args: state[3])
    policy = shell_authorization.set_policy(
        state[0], mode=mode, expected_sha256=None,
        **({"duration_seconds": 900, "allowed_roots": ["workspace"]}
           if mode == "trusted" else {"confirm_unrestricted": True}),
    )
    proposal = _propose(state, shell="powershell", cwd=".")
    assert proposal["authorization_mode_at_request"] == mode
    assert proposal["status"] == "awaiting_local_review"
    launch = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", launch)
    result = host.dispatch_policy_authorized(state[0], state[1], state[2])
    assert result["status"] == "approved"
    record = host._load(host._path(state[0], proposal["request_id"]))
    claim = json.loads(host._path(state[0], proposal["request_id"]).with_suffix(".decided").read_text())
    expected_source = f"desktop_{mode}_policy"
    assert record["approval_source"] == expected_source
    assert record["authorization_policy_sha256"] == policy["config_sha256"]
    assert claim["version"] == 2
    assert claim["authorization"] == expected_source
    assert claim["policy_sha256"] == policy["config_sha256"]
    assert f"desktop_{mode}_policy_authorized" in {event["event"] for event in record["audit_events"]}
    launch.assert_not_called()


def test_policy_change_does_not_retroactively_auto_authorize_reviewed_host_request(state, owner):
    from execution import shell_authorization
    proposal = _propose(state, shell="powershell", cwd=".")
    assert proposal["authorization_mode_at_request"] == "reviewed"
    shell_authorization.set_policy(
        state[0], mode="unrestricted", expected_sha256=None,
        confirm_unrestricted=True,
    )
    assert host.dispatch_policy_authorized(state[0], state[1], state[2]) is None
    assert host.status(proposal["request_id"], storage=state[0])["status"] == "awaiting_local_review"


def test_host_auto_decision_claim_reports_decision_pending_while_desktop_commits(state, owner):
    from execution import shell_authorization
    from execution.runner_process_identity import current_process_identity
    policy = shell_authorization.set_policy(
        state[0], mode="unrestricted", expected_sha256=None,
        confirm_unrestricted=True,
    )
    proposal = _propose(state, shell="powershell", cwd=".")
    path = host._path(state[0], proposal["request_id"])
    record = host._load(path)
    decision = {
        "version": 2, "proposal_sha256": record["proposal_sha256"],
        "claimed_at": time.time(), "owner": current_process_identity(),
        "authorization": "desktop_unrestricted_policy",
        "policy_sha256": policy["config_sha256"], "grant_id": policy["grant_id"],
    }
    host._write_exclusive_claim(path.with_suffix(".decided"), decision)
    observed = host.status(proposal["request_id"], storage=state[0])
    assert observed["status"] == "decision_pending"
    assert observed["retry_safe"] is False


def test_runtime_refuses_trusted_host_launch_after_desktop_revokes_policy(state, owner, monkeypatch):
    from execution import shell_authorization
    from execution.runner_process_identity import current_process_identity
    from runtime.session_runtime import SESSION_STORE
    policy = shell_authorization.set_policy(
        state[0], mode="trusted", expected_sha256=None,
        duration_seconds=900, allowed_roots=["workspace"],
    )
    proposal = _propose(state, shell="powershell", cwd=".")
    path = host._path(state[0], proposal["request_id"])
    record = host._load(path)
    now = time.time()
    record.update(
        status="approved", approved_at=now,
        approval_source="desktop_trusted_policy",
        authorization_policy_sha256=policy["config_sha256"],
        authorization_grant_id=policy["grant_id"],
    )
    host._save(path, record)
    host._write_exclusive_claim(path.with_suffix(".decided"), {
        "version": 2, "proposal_sha256": record["proposal_sha256"],
        "claimed_at": now, "owner": current_process_identity(),
        "authorization": "desktop_trusted_policy",
        "policy_sha256": policy["config_sha256"], "grant_id": policy["grant_id"],
    })
    shell_authorization.set_policy(state[0], mode="reviewed", expected_sha256=policy["config_sha256"])
    monkeypatch.setattr(SESSION_STORE, "find_reviewed_host_shell", lambda *_: None)
    launch = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", launch)
    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2])
    supervisor.started_at = 0
    supervisor._start_approved(path)
    observed = host._load(path)
    assert observed["status"] == "failed"
    assert "policy changed or expired" in observed["result"]["message"]
    launch.assert_not_called()

    other = CURRENT_EXECUTION_OWNER.set(42)
    try:
        with pytest.raises(PermissionError, match="receipt unavailable"):
            host.status(proposal["request_id"], storage=state[0])
    finally:
        CURRENT_EXECUTION_OWNER.reset(other)


@pytest.mark.parametrize(
    ("cleanup_verified", "audit_complete", "expected_status"),
    [(True, True, "exited"), (False, True, "uncertain"), (True, False, "uncertain")],
)
def test_status_commits_runtime_terminal_state_before_allowing_next_shell(
    state, owner, monkeypatch, cleanup_verified, audit_complete, expected_status,
):
    from runtime.session_runtime import SESSION_STORE

    proposal = _propose(state, shell="powershell", cwd=".")
    path = host._path(state[0], proposal["request_id"])
    record = host._load(path)
    record.update(status="running", session_id="session-terminal-1")
    host._save(path, record)
    session = {
        "session_id": "session-terminal-1", "status": "exited", "returncode": 0,
        "cleanup_verified": cleanup_verified, "audit_complete": audit_complete,
        "shell": "powershell", "distribution": None, "interpreter_path": "powershell.exe",
        "process_group_id": None,
    }
    monkeypatch.setattr(SESSION_STORE, "find_reviewed_host_shell", lambda *_: session)

    observed = host.status(proposal["request_id"], storage=state[0])
    persisted = host._load(path)
    assert observed["status"] == expected_status
    assert persisted["status"] == expected_status
    assert persisted["result"]["returncode"] == 0
    assert persisted["result"]["cleanup_verified"] is cleanup_verified
    assert persisted["result"]["audit_complete"] is audit_complete
    assert any(event.get("event") == "runtime_terminal" for event in persisted["audit_events"])
    if expected_status == "exited":
        assert host._active_records(state[0]) == []
    else:
        assert host._active_records(state[0])


def test_status_reports_live_desktop_decision_claim_as_pending(state, owner):
    from execution.runner_process_identity import current_process_identity

    proposal = _propose(state)
    record = host._load(host._path(state[0], proposal["request_id"]))
    claim = host._path(state[0], proposal["request_id"]).with_suffix(".decided")
    claim.write_text(host._json({
        "version": 1,
        "proposal_sha256": record["proposal_sha256"],
        "claimed_at": time.time(),
        "owner": current_process_identity(),
    }).decode("utf-8"), encoding="utf-8")

    observed = host.status(proposal["request_id"], storage=state[0])
    assert observed["status"] == "decision_pending"
    assert "poll" in observed["message"] and "do not resubmit" in observed["message"]


def test_status_keeps_stale_or_unverifiable_decision_claim_uncertain(state, owner):
    proposal = _propose(state)
    record = host._load(host._path(state[0], proposal["request_id"]))
    claim = host._path(state[0], proposal["request_id"]).with_suffix(".decided")
    claim.write_text(host._json({
        "version": 1,
        "proposal_sha256": record["proposal_sha256"],
        "claimed_at": time.time() - host.DECISION_CLAIM_GRACE_SECONDS - 1,
        "owner": {"process_id": 999_999_999, "creation_time_100ns": 1, "image_path": "missing.exe"},
    }).decode("utf-8"), encoding="utf-8")

    observed = host.status(proposal["request_id"], storage=state[0])
    assert observed["status"] == "uncertain"
    assert "do not replay" in observed["message"]


def test_host_shell_receipt_replace_retries_extended_windows_sharing_window(state, owner, monkeypatch):
    proposal = _propose(state)
    path = host._path(state[0], proposal["request_id"])
    original_replace = host.os.replace
    attempts = {"count": 0}

    def flaky_replace(source, destination):
        if Path(destination) == path and attempts["count"] < 8:
            attempts["count"] += 1
            raise PermissionError("simulated delayed Windows sharing violation")
        return original_replace(source, destination)

    monkeypatch.setattr(host.os, "replace", flaky_replace)
    record = host._load(path)
    record["retry_test"] = True
    host._save(path, record)
    assert attempts["count"] == 8
    assert host._load(path)["retry_test"] is True


def test_only_one_host_shell_request_can_be_approved_or_active(state, owner):
    first = _propose(state)
    second = _propose(state)
    _approve(state, first)
    second_record = host._load(host._path(state[0], second["request_id"]))
    with pytest.raises(ValueError, match="Another Host Shell request or session is active"):
        host.desktop_decide(
            state[0], state[1], state[2], request_id=second["request_id"],
            expected_sha256=second_record["proposal_sha256"], approve=True,
        )
    with pytest.raises(RuntimeError, match="already active"):
        _propose(state)


def test_supervisor_starts_only_after_local_approval_and_terminates_in_runtime(state, owner, monkeypatch):
    from execution import reviewed_shell
    from runtime.session_runtime import SESSION_STORE
    from tooling import local_tools
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setattr(reviewed_shell, "_desktop_policy", lambda *args: state[3])
    monkeypatch.setattr(local_tools, "_relative_path", lambda target, root="workspace": ".")
    opened = Mock(return_value={
        "session_id": "b" * 32, "status": "running", "terminal_mode": "conpty",
        "command_name": "powershell.exe", "expires_at": "2099-01-01T00:15:00+00:00",
    })
    terminated = Mock(return_value={"session_id": "b" * 32, "status": "closed"})
    observed = {"session_id": "b" * 32, "status": "running", "expires_at": "2099-01-01T00:15:00+00:00",
                "command_name": "powershell.exe"}
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", opened)
    monkeypatch.setattr(SESSION_STORE, "find_reviewed_host_shell", Mock(return_value=observed))
    monkeypatch.setattr(SESSION_STORE, "desktop_terminate_reviewed_host_shell", terminated)

    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2], poll_seconds=0.05)
    proposal = _propose(state)
    supervisor.start()
    try:
        time.sleep(0.15)
        opened.assert_not_called()
        approved = _approve(state, proposal)
        assert approved["status"] == "approved"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            record = host._load(host._path(state[0], proposal["request_id"]))
            if record["status"] == "running":
                break
            time.sleep(0.05)
        assert record["status"] == "running", record
        opened.assert_called_once()
        opened.assert_called_with(
            request_id=proposal["request_id"], shell="powershell", target=state[0] / "workspace",
            root="workspace", cwd_relative=".", conversation_number=owner,
            distribution=None, expected_executable=proposal["interpreter_path"],
            receipt_path=str(host._path(state[0], proposal["request_id"])),
        )
        assert host.status(proposal["request_id"], storage=state[0])["session_id"] == "b" * 32

        result = host.desktop_terminate(proposal["request_id"], storage=state[0])
        assert result["status"] == "termination_requested"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            record = host._load(host._path(state[0], proposal["request_id"]))
            if record["status"] == "closed":
                break
            time.sleep(0.05)
        assert record["status"] == "closed", record
        terminated.assert_called_once_with("b" * 32)
    finally:
        supervisor.stop()


def test_start_claim_is_never_replayed_after_uncertain_runtime_restart(state, owner, monkeypatch):
    from execution import reviewed_shell
    from runtime.session_runtime import SESSION_STORE
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setattr(reviewed_shell, "_desktop_policy", lambda *args: state[3])
    proposal = _propose(state)
    _approve(state, proposal)
    path = host._path(state[0], proposal["request_id"])
    claim = path.with_suffix(".starting")
    claim.write_text("claimed", encoding="utf-8")
    old = time.time() - 120
    os.utime(claim, (old, old))
    opened = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", opened)
    monkeypatch.setattr(SESSION_STORE, "find_reviewed_host_shell", Mock(return_value=None))
    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2])
    supervisor.started_at = host._load(path)["approved_at"] - 1
    supervisor._start_approved(path)
    record = host._load(path)
    assert record["status"] == "uncertain"
    opened.assert_not_called()


def test_approval_from_previous_runtime_is_not_replayed(state, owner, monkeypatch):
    from execution import reviewed_shell
    from runtime.session_runtime import SESSION_STORE
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setattr(reviewed_shell, "_desktop_policy", lambda *args: state[3])
    proposal = _propose(state)
    _approve(state, proposal)
    path = host._path(state[0], proposal["request_id"])
    opened = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", opened)
    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2])
    supervisor.started_at = host._load(path)["approved_at"] + 1
    supervisor._start_approved(path)
    record = host._load(path)
    assert record["status"] == "uncertain"
    assert "predates this Runtime" in record["result"]["message"]
    opened.assert_not_called()


def test_termination_before_launch_cancels_without_starting_process(state, owner, monkeypatch):
    from runtime.session_runtime import SESSION_STORE
    opened = Mock()
    monkeypatch.setattr(SESSION_STORE, "open_reviewed_host_shell", opened)
    proposal = _propose(state)
    _approve(state, proposal)
    host.desktop_terminate(proposal["request_id"], storage=state[0])
    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2])
    supervisor._terminate_requested(host._path(state[0], proposal["request_id"]))
    record = host._load(host._path(state[0], proposal["request_id"]))
    assert record["status"] == "cancelled"
    opened.assert_not_called()


def test_runtime_shutdown_closes_verified_host_shell_and_receipt(state, owner, monkeypatch):
    from runtime.session_runtime import SESSION_STORE
    proposal = _propose(state)
    _approve(state, proposal)
    path = host._path(state[0], proposal["request_id"])
    record = host._load(path)
    record.update(status="running", session_id="e" * 32, expires_at="2099-01-01T00:15:00+00:00")
    host._save(path, record)
    found = {"session_id": "e" * 32, "status": "running", "expires_at": record["expires_at"],
             "command_name": "powershell.exe"}
    monkeypatch.setattr(SESSION_STORE, "find_reviewed_host_shell", Mock(return_value=found))
    terminate = Mock(return_value={"session_id": "e" * 32, "status": "closed"})
    monkeypatch.setattr(SESSION_STORE, "desktop_terminate_reviewed_host_shell", terminate)
    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2])
    supervisor.stop()
    assert terminate.call_args_list[0].args == ("e" * 32,)
    assert host._load(path)["status"] == "closed"


@pytest.mark.skipif(os.name != "nt", reason="Windows PLA Desktop Runtime")
def test_supervisor_real_shell_session_persists_complete_lifecycle_audit(state, owner, monkeypatch):
    import ctypes
    from execution import reviewed_shell
    from runtime.session_runtime import SESSION_STORE
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Host Shell intentionally refuses elevated Desktop")
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setattr(reviewed_shell, "_desktop_policy", lambda *args: state[3])
    supervisor = host.HostShellSessionSupervisor(state[0], state[1], state[2], poll_seconds=.05)
    proposal = _propose(state, shell="powershell")
    supervisor.start()
    session_id = None
    try:
        approved = _approve(state, proposal)
        assert approved["status"] == "approved"
        deadline = time.monotonic() + 8
        observed = None
        while time.monotonic() < deadline:
            observed = host.status(proposal["request_id"], storage=state[0])
            if observed.get("session_id"):
                break
            time.sleep(.05)
        assert observed and observed["status"] == "running", observed
        session_id = observed["session_id"]
        command = "Write-Output 'PLA_DURABLE_HOST_AUDIT_OK'"
        SESSION_STORE.write(session_id, command + "\r")
        cursor, output = 0, ""
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and "PLA_DURABLE_HOST_AUDIT_OK" not in output:
            page = SESSION_STORE.read(session_id, cursor=cursor, wait_seconds=.25)
            cursor = page["next_cursor"]
            output += "".join(event["data"].get("content", "") for event in page["events"] if event["type"] == "output")
        assert "PLA_DURABLE_HOST_AUDIT_OK" in output, output
        SESSION_STORE.write(session_id, "exit\r")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            observed = host.status(proposal["request_id"], storage=state[0])
            if observed.get("session_status") in {"exited", "closed"} and observed.get("returncode") is not None:
                break
            time.sleep(.05)
        assert observed.get("returncode") == 0, observed
        assert observed.get("cleanup_verified") is True, observed
        closed = SESSION_STORE.desktop_terminate_reviewed_host_shell(session_id)
        assert closed["status"] == "closed"
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if host._load(host._path(state[0], proposal["request_id"]))["status"] in {"exited", "closed"}:
                break
            time.sleep(.05)
        record = host._load(host._path(state[0], proposal["request_id"]))
        events = record["audit_events"]
        names = [item["event"] for item in events]
        for required in ("request_created", "desktop_approved", "runtime_launch_claimed",
                         "runtime_session_started", "runtime_session_attached", "session_interaction",
                         "session_output_read", "process_exit", "process_tree_cleanup"):
            assert required in names, names
        input_events = [item for item in events if item["event"] == "session_interaction" and item.get("action") == "write"]
        assert input_events and input_events[0]["input_sha256"]
        assert command not in json.dumps(events, ensure_ascii=False)
        recent = host.desktop_list(state[0])["recent"]
        assert recent and recent[0]["request_id"] == proposal["request_id"]
        assert len(recent[0]["audit_events"]) >= len(events)
    finally:
        if session_id:
            try:
                SESSION_STORE.desktop_terminate_reviewed_host_shell(session_id)
            except Exception:
                pass
        supervisor.stop()


def test_descriptors_have_no_remote_approval_or_launch_mutator():
    from capabilities.host_shell_session_capabilities import (
        host_shell_session_descriptors, register_host_shell_session_handlers,
    )
    descriptors = host_shell_session_descriptors()
    assert {item.id for item in descriptors} == {
        "runtime.host_shell_session_request", "runtime.host_shell_session_status"
    }
    broker = Mock()
    register_host_shell_session_handlers(broker)
    assert {call.args[0] for call in broker.register_internal_handler.call_args_list} == {
        "runtime.host_shell_session_request", "runtime.host_shell_session_status"
    }


def test_host_shell_request_and_status_are_invokable_through_real_broker(state, owner, monkeypatch):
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

    result = asyncio.run(broker.invoke("runtime.host_shell_session_request", {
        "shell": "powershell", "cwd": ".", "root": "workspace",
    }))
    assert not result["is_error"], result
    proposal = result["data"]
    assert proposal["status"] == "awaiting_local_review"
    assert proposal["shell"] == "powershell"

    observed = asyncio.run(broker.invoke("runtime.host_shell_session_status", {
        "request_id": proposal["request_id"],
    }))
    assert not observed["is_error"] and observed["data"]["status"] == "awaiting_local_review"
    ids = {item["id"] for item in registry.catalog("runtime")["capabilities"]}
    assert "runtime.host_shell_session_approve" not in ids


def test_desktop_manager_exposes_only_private_host_shell_controls(state):
    from desktop_runtime.manager import Manager
    manager = Manager(state[0], state[1])
    result = manager.dispatch("host_shell_session", {"operation": "list"})
    # The UI uses the same proposal review deadline as the Runtime.
    assert host.REQUEST_TTL == 15 * 60
    assert result == {"pending": [], "active": [], "recent": [],
                      "review_ttl_seconds": host.REQUEST_TTL}
    source = Path(__file__).resolve().parents[1] / "desktop" / "src-tauri" / "src" / "main.rs"
    assert 'command != "host_shell_session"' in source.read_text(encoding="utf-8")


def test_corrupt_host_shell_receipt_fails_closed_and_is_visible_in_desktop(state, owner):
    directory = host._directory(state[0])
    directory.mkdir(parents=True, exist_ok=True)
    corrupt = directory / ("a" * 32 + ".json")
    corrupt.write_text("{not valid json", encoding="utf-8")
    listing = host.desktop_list(state[0])
    assert listing["errors"] and listing["errors"][0]["record"] == corrupt.name
    with pytest.raises(RuntimeError, match="unreadable or corrupt"):
        _propose(state)


def test_windows_job_cleanup_requires_zero_active_processes(monkeypatch):
    import ctypes
    from ctypes import wintypes
    from runtime.session_runtime import _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION, _WindowsKillOnCloseJob

    class FakeKernel:
        def __init__(self, active):
            self.active = active
            self.closed = False

        def TerminateJobObject(self, handle, code):
            return 1

        def QueryInformationJobObject(self, handle, info_class, buffer, size, returned):
            info = ctypes.cast(buffer, ctypes.POINTER(_JOBOBJECT_BASIC_ACCOUNTING_INFORMATION)).contents
            info.ActiveProcesses = self.active
            return 1

        def CloseHandle(self, handle):
            self.closed = True
            return 1

    for active, expected in ((0, True), (1, False)):
        job = _WindowsKillOnCloseJob.__new__(_WindowsKillOnCloseJob)
        job._kernel32 = FakeKernel(active)
        job._handle = wintypes.HANDLE(123)
        job._closed = False
        job._verified = False
        job._cleanup_error = None
        assert job.terminate_and_verify(timeout=.1) is expected
        assert job._closed and job._kernel32.closed


def test_record_lock_serializes_desktop_and_runtime_processes(tmp_path):
    context = multiprocessing.get_context("spawn")
    path = tmp_path / "request.json"
    ready = context.Event()
    release = context.Event()
    process = context.Process(target=_hold_cross_process_lock, args=(str(path), ready, release))
    process.start()
    try:
        assert ready.wait(5), "child process did not acquire the request lock"
        releaser = Thread(target=lambda: (time.sleep(.4), release.set()), daemon=True)
        releaser.start()
        started = time.monotonic()
        with host._record_lock(path):
            waited = time.monotonic() - started
        assert waited >= .25, f"cross-process lock was not exclusive: {waited:.3f}s"
        releaser.join(timeout=2)
    finally:
        release.set()
        process.join(timeout=5)
        if process.is_alive():
            process.terminate()
            process.join(timeout=2)
    assert process.exitcode == 0


def test_runtime_lifespan_owns_supervisor_start_and_shutdown(state, monkeypatch):
    import asyncio
    import server

    events = []

    class FakeSupervisor:
        def __init__(self, storage, resources, workspace_config):
            assert storage == state[0]
            assert resources == state[1]
            assert workspace_config == state[2]

        def start(self):
            events.append("supervisor_start")

        def stop(self):
            events.append("supervisor_stop")

    async def discover():
        events.append("discover")

    async def close_persistent():
        events.append("close_persistent")

    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    monkeypatch.setenv("PLA_DATA_ROOT", str(state[0]))
    monkeypatch.setenv("AGENT_PLA_ROOT", str(state[1]))
    monkeypatch.setenv("AGENT_WORKSPACES_CONFIG", str(state[2]))
    monkeypatch.setattr(host, "HostShellSessionSupervisor", FakeSupervisor, raising=False)
    monkeypatch.setattr(server.MCP_CLIENT_MANAGER, "discover_all", discover)
    monkeypatch.setattr(server.MCP_CLIENT_MANAGER, "close_all_persistent_sessions", close_persistent)
    monkeypatch.setattr(server.SESSION_STORE, "close_all", lambda: events.append("close_sessions"))
    monkeypatch.setattr(server.EVENT_STORE, "emit", lambda *args, **kwargs: None)

    async def run_lifespan():
        async with server._runtime_lifespan(None):
            events.append("runtime_active")

    asyncio.run(run_lifespan())
    assert events == ["supervisor_start", "discover", "runtime_active", "supervisor_stop",
                      "close_sessions", "close_persistent"]


@pytest.mark.skipif(os.name != "nt", reason="Windows native PowerShell and ConPTY")
def test_real_reviewed_host_shell_session_conpty_roundtrip(state, monkeypatch):
    import ctypes
    from runtime.session_runtime import InteractiveSessionStore
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Host Shell intentionally refuses elevated Desktop")
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    store = InteractiveSessionStore(max_sessions=2)
    token = CURRENT_EXECUTION_OWNER.set(41)
    opened = None
    try:
        opened = store.open_reviewed_host_shell(
            request_id="c" * 32, shell="powershell", target=state[0] / "workspace",
            root="workspace", cwd_relative=".", conversation_number=41,
        )
        assert opened["status"] == "running"
        assert opened["terminal_mode"] == "conpty"
        assert opened["session_kind"] == "reviewed_host_shell"
        assert opened["expires_at"]
        policy = store.input_policy(opened["session_id"], b"Write-Output 'ok'\r")
        assert policy["requires_confirmation"] is False
        assert policy["effect_class"] == "arbitrary_code"
        with pytest.raises(RuntimeError, match="Only one reviewed host shell"):
            store.open_reviewed_host_shell(
                request_id="d" * 32, shell="powershell", target=state[0] / "workspace",
                root="workspace", cwd_relative=".", conversation_number=41,
            )
        session_id = opened["session_id"]
        cursor = 0
        seen = ""
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and "PLA_HOST_SHELL_ROUNDTRIP_OK" not in seen:
            if "PS " in seen:
                break
            result = store.read(session_id, cursor=cursor, wait_seconds=0.25)
            cursor = result["next_cursor"]
            seen += "".join(event["data"].get("content", "") for event in result["events"] if event["type"] == "output")
        store.write(session_id, "Write-Output 'PLA_HOST_SHELL_ROUNDTRIP_OK'\r")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and "PLA_HOST_SHELL_ROUNDTRIP_OK" not in seen:
            result = store.read(session_id, cursor=cursor, wait_seconds=0.25)
            cursor = result["next_cursor"]
            seen += "".join(event["data"].get("content", "") for event in result["events"] if event["type"] == "output")
        assert "PLA_HOST_SHELL_ROUNDTRIP_OK" in seen, seen
        other = CURRENT_EXECUTION_OWNER.set(42)
        try:
            with pytest.raises(PermissionError, match="Process session unavailable"):
                store.read(session_id)
        finally:
            CURRENT_EXECUTION_OWNER.reset(other)
        assert store.desktop_terminate_reviewed_host_shell(session_id)["status"] == "closed"
    finally:
        if opened is not None:
            try:
                store.desktop_terminate_reviewed_host_shell(opened["session_id"])
            except Exception:
                pass
        store.close_all()
        CURRENT_EXECUTION_OWNER.reset(token)


@pytest.mark.parametrize("shell_id,command,marker", [
    ("cmd", "echo PLA_CMD_INTERACTIVE_OK", "PLA_CMD_INTERACTIVE_OK"),
    ("git-bash", "printf 'PLA_GIT_BASH_INTERACTIVE_OK\\n'", "PLA_GIT_BASH_INTERACTIVE_OK"),
])
@pytest.mark.skipif(os.name != "nt", reason="Windows native ConPTY")
def test_real_cmd_and_git_bash_conpty_roundtrip(state, monkeypatch, shell_id, command, marker):
    import ctypes
    from execution.shell_interpreters import build_interactive_launch
    from runtime.session_runtime import InteractiveSessionStore
    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("Host Shell intentionally refuses elevated Desktop")
    try:
        launch = build_interactive_launch(shell_id, state[0] / "workspace")
    except RuntimeError as exc:
        pytest.skip(str(exc))
    monkeypatch.setenv("PLA_DESKTOP_RUNTIME", "1")
    store = InteractiveSessionStore(max_sessions=2)
    token = CURRENT_EXECUTION_OWNER.set(51)
    opened = None
    try:
        opened = store.open_reviewed_host_shell(
            request_id="f" * 32, shell=shell_id, target=state[0] / "workspace",
            root="workspace", cwd_relative=".", conversation_number=51,
            expected_executable=str(launch.interpreter.executable),
        )
        assert opened["status"] == "running"
        assert opened["terminal_mode"] == "conpty"
        assert opened["shell"] == shell_id
        policy = store.input_policy(opened["session_id"], command.encode("utf-8"))
        assert policy["requires_confirmation"] is False
        store.write(opened["session_id"], command + "\r")
        cursor = 0
        seen = ""
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and marker not in seen:
            page = store.read(opened["session_id"], cursor=cursor, wait_seconds=.25)
            cursor = page["next_cursor"]
            seen += "".join(event["data"].get("content", "") for event in page["events"] if event["type"] == "output")
        assert marker in seen, seen
        other = CURRENT_EXECUTION_OWNER.set(52)
        try:
            with pytest.raises(PermissionError, match="Process session unavailable"):
                store.read(opened["session_id"])
        finally:
            CURRENT_EXECUTION_OWNER.reset(other)
        store.write(opened["session_id"], "exit\r")
        session = store._sessions[opened["session_id"]]
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and session.status == "running":
            time.sleep(.05)
        assert session.status == "exited", (session.status, session.returncode)
        assert session.returncode == 0
        assert store.desktop_terminate_reviewed_host_shell(opened["session_id"])["status"] == "closed"
    finally:
        if opened is not None:
            try:
                store.desktop_terminate_reviewed_host_shell(opened["session_id"])
            except Exception:
                pass
        store.close_all()
        CURRENT_EXECUTION_OWNER.reset(token)
