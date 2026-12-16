"""P35: isolated real permission registry writes, interruption and recovery."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from host import workspace_manager as wm
from runtime.task_store import TaskStore
from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER
from tooling import local_tools
from tooling.internal_tool_executor import ACTION_LOCAL_TOOLS, EXECUTABLE_LOCAL_TOOLS

RID = "c" * 32


@pytest.fixture
def registry(tmp_path, monkeypatch):
    import server
    pla = tmp_path / "pla"
    pla.mkdir()
    target = tmp_path / "allowed"
    target.mkdir()
    config = tmp_path / "roots.yaml"
    monkeypatch.setenv("AGENT_WORKSPACES_CONFIG", str(config))
    monkeypatch.setattr(local_tools, "PLA_ROOT", pla)
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(server, "TASK_STORE", store)
    yield config, pla, target, store
    store.close()


def invoke(tool, args, receipt=RID, confirmation="INVOKE"):
    import server
    all_args = dict(args)
    if receipt is not None:
        all_args["receipt_id"] = receipt
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core." + tool, all_args,
        confirmation=confirmation))


def probe(receipt=RID):
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core.workspace_root_receipt_probe",
        {"task_id": receipt}))["data"]


def args_for(tool, config, pla, target):
    if tool == "workspace_root_remove":
        wm.workspace_registry_upsert(config, pla, name="Fixture", path=str(target),
            read=True, write=True, execute=False, expected_sha256=None)
        return {"name": "fixture", "expected_sha256": wm._config_sha256(config)}
    return {"name": "Fixture", "path": str(target), "read": True, "write": True,
            "execute": False, "expected_sha256": None}


def test_actual_permission_write_remove_and_receipt_privacy(registry):
    config, pla, target, store = registry
    args = args_for("workspace_root_upsert", config, pla, target)
    result = invoke("workspace_root_upsert", args)
    assert result["data"]["updated_root"] == "Fixture"
    assert result["data"]["roots"]["Fixture"]["write"] is True
    assert result["meta"]["execution_receipt"]["task_id"] == RID
    assert local_tools.safe_path("file.txt", "fixture", "write") == target / "file.txt"
    with pytest.raises((ValueError, PermissionError)):
        local_tools.safe_path("program.exe", "fixture", "execute")
    state = store.get(RID)
    assert state["status"] == "completed"
    assert state["workspace_registry_recovery"]["state"] == "policy_verified"
    assert state["request"]["arguments_redacted"] is True
    assert "path" not in state["request"]["arguments"]
    assert state["result"]["result"]["roots_withheld"] is True
    assert "roots" not in state["result"]["result"]
    serialized = json.dumps([state, store.get(RID, cursor=0)]).replace("\\\\", "\\").replace("\\", "/").casefold()
    assert str(target).replace("\\", "/").casefold() not in serialized
    assert probe()["matches_target"] is True
    assert invoke("workspace_root_upsert", args)["data"]["deduplicated"]
    assert invoke("workspace_root_upsert", {**args, "path": str(target.parent)})["data"]["error"]["type"] == "TaskRequestConflict"
    removed = invoke("workspace_root_remove", {"name": "fixture", "expected_sha256": result["data"]["config_sha256"]}, receipt="e"*32)
    assert removed["data"]["removed_root"] == "Fixture"
    assert probe("e"*32)["matches_target"] is True
    assert probe()["matches_target"] is False
    with pytest.raises(ValueError, match="Unknown root"):
        local_tools.safe_path("file.txt", "fixture", "read")


@pytest.mark.parametrize("tool", ["workspace_root_upsert", "workspace_root_remove"])
def test_confirmation_and_generic_admission_remain_separate(registry, tool):
    config, pla, target, store = registry
    args = args_for(tool, config, pla, target)
    initial = wm._config_sha256(config)
    with pytest.raises(PermissionError, match="requires confirmation"):
        invoke(tool, args, confirmation=None)
    assert store.get(RID)["error"]["type"] == "TaskNotFound"
    assert tool not in EXECUTABLE_LOCAL_TOOLS and tool not in ACTION_LOCAL_TOOLS
    assert store.execute_synchronous({"tool": tool, "arguments": args}, RID)["error"]["type"] == "ValidationError"
    assert wm._config_sha256(config) == initial


@pytest.mark.parametrize("kind", ["stale", "reserved", "overlap", "no_permissions"])
def test_invalid_preflight_does_not_write(registry, kind):
    config, pla, target, store = registry
    args = args_for("workspace_root_upsert", config, pla, target)
    if kind == "stale":
        args["expected_sha256"] = "0"*64
    elif kind == "reserved":
        args["name"] = "pla"
    elif kind == "overlap":
        args["path"] = str(pla)
    else:
        args.update(read=False, write=False, execute=False)
    result = invoke("workspace_root_upsert", args)
    assert result["data"]["status"] == "error"
    assert result["meta"]["execution_receipt"]["task_status"] == "failed"
    assert store.get(RID)["workspace_registry_recovery"]["state"] == "not_dispatched"
    assert not config.exists()


@pytest.mark.parametrize("tool", ["workspace_root_upsert", "workspace_root_remove"])
def test_receipt_and_dispatch_checkpoint_failure_block_changes(registry, tool, monkeypatch):
    from runtime import workspace_registry_checkpoints as phases
    config, pla, target, store = registry
    args = args_for(tool, config, pla, target)
    original = wm._config_sha256(config)
    with monkeypatch.context() as m:
        def fail():
            raise OSError("receipt unavailable")
        m.setattr(store, "_ensure", fail)
        assert invoke(tool, args)["data"]["request_submitted"] is False
    assert wm._config_sha256(config) == original
    record = phases.record
    def fail_dispatch(db, task_id, data, now):
        if data["phase"] == "dispatch":
            raise OSError("dispatch checkpoint unavailable")
        return record(db, task_id, data, now)
    monkeypatch.setattr(phases, "record", fail_dispatch)
    assert invoke(tool, args)["data"]["status"] == "error"
    assert wm._config_sha256(config) == original
    recovery = store.get(RID)["workspace_registry_recovery"]
    assert recovery["state"] == "not_dispatched"
    assert [x["phase"] for x in recovery["phases"]] == ["preflight"]


CHILD = r'''
import asyncio, json, os, sys, sqlite3
from pathlib import Path
sys.path.insert(0, str(Path.cwd()/"src"))
config, pla, db = map(Path, sys.argv[1:4])
os.environ["AGENT_WORKSPACES_CONFIG"] = str(config)
import server
from tooling import local_tools
from host import workspace_manager as wm
from runtime.task_store import TaskStore
local_tools.PLA_ROOT = pla
server.TASK_STORE = TaskStore(db_path=db)
tool, args, point = sys.argv[4], json.loads(sys.argv[5]), sys.argv[6]
phase_real = wm._registry_phase
def phase(name, **data):
    if point == "before_dispatch" and name == "dispatch":
        os._exit(37)
    phase_real(name, **data)
    if point == "after_replaced" and name == "replaced":
        os._exit(37)
    if point == "after_verified" and name == "verified":
        os._exit(37)
wm._registry_phase = phase
write_real = wm._atomic_write_workspace_config
def atomic(path, content):
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM task_sync_receipts WHERE task_id=?", ("c"*32,)).fetchone()[0] == 1
        assert c.execute("SELECT count(*) FROM task_workspace_registry_phases WHERE task_id=? AND phase='dispatch'", ("c"*32,)).fetchone()[0] == 1
    write_real(path, content)
    if point == "after_replace":
        os._exit(37)
wm._atomic_write_workspace_config = atomic
asyncio.run(server.CAPABILITY_BROKER.invoke("core."+tool, {**args, "receipt_id":"c"*32}, confirmation="INVOKE"))
'''


@pytest.mark.parametrize("tool", ["workspace_root_upsert", "workspace_root_remove"])
@pytest.mark.parametrize("point,state,changed", [
    ("before_dispatch", "not_dispatched", False),
    ("after_replace", "dispatch_uncertain", True),
    ("after_replaced", "replacement_returned_unverified", True),
    ("after_verified", "policy_verified", True),
])
def test_real_abrupt_exit_then_read_only_recovery(registry, tool, point, state, changed, monkeypatch):
    import server
    config, pla, target, original_store = registry
    args = args_for(tool, config, pla, target)
    original = wm._config_sha256(config)
    db = config.parent / "crash.sqlite3"
    out = subprocess.run([sys.executable, "-c", CHILD, str(config), str(pla), str(db),
                          tool, json.dumps(args), point], timeout=45)
    assert out.returncode == 37
    actual = wm._config_sha256(config)
    assert (actual != original) is changed
    store = TaskStore(db_path=db)
    monkeypatch.setattr(server, "TASK_STORE", store)
    try:
        receipt = store.get(RID)
        assert receipt["status"] == "failed"
        assert receipt["workspace_registry_recovery"]["state"] == state
        observation = probe()
        assert observation["matches_original"] is (not changed)
        assert observation["matches_target"] is changed
        assert invoke(tool, args)["data"]["deduplicated"]
        assert wm._config_sha256(config) == actual
        # Read-only evidence does not convert failed historical receipt to success.
        assert store.get(RID)["status"] == "failed"
    finally:
        store.close()


def test_probe_detects_effective_environment_drift_and_changed_registry(registry, monkeypatch):
    config, pla, target, store = registry
    monkeypatch.setenv("PLA_P35_TARGET", str(target))
    args = {**args_for("workspace_root_upsert", config, pla, target), "path": "$PLA_P35_TARGET"}
    assert invoke("workspace_root_upsert", args)["data"]["updated_root"] == "Fixture"
    assert probe()["matches_target"] is True
    monkeypatch.setenv("PLA_P35_TARGET", str(target.parent / "other"))
    observed = probe()
    assert observed["matches_target_bytes"] is True
    assert observed["matches_target_policy"] is False
    assert observed["matches_target"] is False
    monkeypatch.setenv("AGENT_WORKSPACES_CONFIG", str(config.parent / "unrelated.yaml"))
    assert probe()["status"] == "blocked"
    assert not (config.parent / "unrelated.yaml").exists()


def test_probe_conversation_binding_and_no_path_retention(registry):
    config, pla, target, store = registry
    token = CURRENT_CONVERSATION_NUMBER.set(42)
    try:
        assert invoke("workspace_root_upsert", args_for("workspace_root_upsert", config, pla, target))["data"]["updated_root"] == "Fixture"
        assert probe()["matches_target"] is True
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)
    token = CURRENT_CONVERSATION_NUMBER.set(43)
    try:
        assert probe()["error"]["type"] == "TaskNotFound"
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)


def test_same_bytes_noop_has_no_causal_claim(registry):
    config, pla, target, store = registry
    args = args_for("workspace_root_upsert", config, pla, target)
    result = invoke("workspace_root_upsert", args, receipt="e"*32)
    args["expected_sha256"] = result["data"]["config_sha256"]
    assert invoke("workspace_root_upsert", args)["data"]["updated_root"] == "Fixture"
    observed = probe()
    assert observed["matches_original"] and observed["matches_target"]
    assert observed["retry_safe"] is False


def test_effective_policy_change_after_preflight_prevents_dispatch(registry, monkeypatch):
    config, pla, target, store = registry
    monkeypatch.setenv("PLA_P35_TARGET", str(target))
    args = {**args_for("workspace_root_upsert", config, pla, target), "path": "$PLA_P35_TARGET"}
    phase = wm._registry_phase
    def change_after_preflight(name, **data):
        phase(name, **data)
        if name == "preflight":
            monkeypatch.setenv("PLA_P35_TARGET", str(target.parent / "other"))
    monkeypatch.setattr(wm, "_registry_phase", change_after_preflight)
    assert invoke("workspace_root_upsert", args)["data"]["status"] == "error"
    assert not config.exists()
    assert store.get(RID)["workspace_registry_recovery"]["state"] == "not_dispatched"


def test_changed_bytes_after_replacement_are_not_confirmed(registry, monkeypatch):
    config, pla, target, store = registry
    original = wm._atomic_write_workspace_config
    def replace_then_edit(path, content):
        original(path, content)
        with path.open("ab") as handle:
            handle.write(b"# concurrent fixture edit\n")
    monkeypatch.setattr(wm, "_atomic_write_workspace_config", replace_then_edit)
    args = args_for("workspace_root_upsert", config, pla, target)
    result = invoke("workspace_root_upsert", args)
    assert result["data"]["status"] == "error"
    assert store.get(RID)["workspace_registry_recovery"]["state"] == "replacement_returned_unverified"
    observed = probe()
    assert observed["matches_target_bytes"] is False
    assert observed["matches_target_policy"] is True
    assert observed["matches_target"] is False
    before = config.read_bytes()
    assert invoke("workspace_root_upsert", args)["data"]["deduplicated"]
    assert config.read_bytes() == before


def test_phase_history_survives_bounded_observation_eviction(registry):
    config, pla, target, store = registry
    assert invoke("workspace_root_upsert", args_for("workspace_root_upsert", config, pla, target))["data"]["updated_root"] == "Fixture"
    for i in range(270):
        store._observe(RID, "fixture_event", {"i": i})
    assert store.get(RID)["workspace_registry_recovery"]["state"] == "policy_verified"
    assert probe()["matches_target"] is True
