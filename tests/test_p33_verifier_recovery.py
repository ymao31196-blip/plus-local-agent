"""P33: actual verifier promotion crash windows and receipt reconciliation."""
import asyncio
from hashlib import sha256
import json
import os
import sqlite3
import subprocess
import sys

import pytest
import yaml

from project import independent_verifier as verifier
from project import verification_promotion as promotion
from runtime.task_store import TaskStore
from tooling import local_tools

RID = "a" * 32


@pytest.fixture
def work(tmp_path, monkeypatch):
    workspace = tmp_path / "work"
    workspace.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", workspace)
    return workspace


def prepare(work, *, kind="artifact"):
    local_tools.project_state_init(project_name="P33")
    local_tools.project_state_update(1, lifecycle="frozen")
    if kind == "artifact":
        artifact = work / "artifact.bin"
        artifact.write_bytes(b"proof")
        evidence = local_tools.project_evidence_record(
            "artifact", "pass", "artifact", "artifact.bin", 2,
            artifact_sha256=sha256(artifact.read_bytes()).hexdigest(),
            verification={"type": "file_sha256", "path": "artifact.bin"})["evidence"]
    else:
        (work / "test_check.py").write_text("def test_ok():\n    assert True\n")
        evidence = local_tools.project_evidence_record(
            "test", "pass", "test", "pytest", 2,
            verification={"type": "pytest", "args": ["-q", "test_check.py"], "cwd": ".", "timeout": 20})["evidence"]
    local_tools.project_acceptance_set("P33", [{"id": "check", "description": "verify", "evidence_kinds": [kind]}], 2, 0)
    evaluation = local_tools.project_acceptance_evaluate(
        [{"check_id": "check", "evidence_ids": [evidence["evidence_id"]]}], 2, 1)
    return {"evaluation_id": evaluation["evaluation"]["evaluation_id"],
            "expected_evaluation_sha256": evaluation["sha256"],
            "expected_state_revision": 2, "expected_contract_revision": 1}


def call(args, rid=RID):
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke(
        "core.project_verify_acceptance", {**args, "receipt_id": rid}))


def request(args):
    return {"tool": "project_verify_acceptance", "arguments": args}


def records(work):
    return work / ".project-agent" / "VERIFICATIONS"


def snapshot(work):
    return yaml.safe_load((work / ".project-agent" / "STATE.yaml").read_text(encoding="utf8"))


CHILD = r'''
import asyncio, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'src'))
from tooling import local_tools
from project import verification_promotion as promotion
from runtime.task_store import TaskStore
from runtime.runtime_context import observe
import server
local_tools.WORKSPACE = Path(sys.argv[1]).resolve()
server.TASK_STORE = TaskStore(db_path=sys.argv[2])
args, point = json.loads(sys.argv[3]), sys.argv[4]
real = promotion.atomic_text
def crash(path, text):
    if point == 'before_journal' and path.name == promotion.PENDING:
        os._exit(37)
    if point == 'before_state' and path.name == 'STATE.yaml':
        os._exit(37)
    if point == 'after_state' and path.name == 'STATE.yaml':
        real(path, text)
        os._exit(37)
    if point == 'after_publish' and path.name.endswith('.yaml') and path.name != 'STATE.yaml':
        real(path, text)
        os._exit(37)
    real(path, text)
promotion.atomic_text = crash
if point == 'nested_runner':
    def fake(*a, **kw):
        observe('execution_started', backend_preference='production_runner', execution_request_id='b'*32)
        os._exit(37)
    local_tools.run_process = fake
if point == 'before_receipt_finish':
    server.TASK_STORE._finish = lambda *a, **kw: os._exit(37)
asyncio.run(server.CAPABILITY_BROKER.invoke('core.project_verify_acceptance',
    {**args, 'receipt_id':'a'*32}))
'''


def crash(work, db, args, point):
    env = dict(os.environ, AGENT_WORKSPACE=str(work), AGENT_TASK_DB=str(db))
    out = subprocess.run([sys.executable, "-c", CHILD, str(work), str(db),
                          json.dumps(args), point], env=env, timeout=30)
    assert out.returncode == 37


def test_broker_receipt_before_evidence_and_no_duplicate(work, tmp_path, monkeypatch):
    import server
    args = prepare(work)
    old = verifier._verify_file
    calls = []
    def checked(*a, **kw):
        with sqlite3.connect(tmp_path / "server-state" / "tasks.sqlite3") as db:
            assert db.execute("SELECT status FROM tasks WHERE task_id=?", (RID,)).fetchone() == ("running",)
            assert db.execute("SELECT COUNT(*) FROM task_sync_receipts WHERE task_id=?", (RID,)).fetchone() == (1,)
        calls.append(1)
        return old(*a, **kw)
    monkeypatch.setattr(verifier, "_verify_file", checked)
    out = call(args)
    assert not out["is_error"], out
    assert out["data"]["verification_status"] == "verified"
    assert out["data"]["verification"]["task_id"] == RID
    assert out["data"]["verification"]["promotion_target_sha256"] == out["data"]["state_sha256"]
    assert out["meta"]["execution_receipt"]["task_id"] == RID
    result = server.TASK_STORE.get(RID)
    assert result["status"] == "completed" and result["result"]["result"] == out["data"]
    assert result["request"]["arguments"] == args
    assert call(args)["data"]["deduplicated"] and calls == [1]
    assert not (records(work) / promotion.PENDING).exists()
    assert len(list(records(work).glob("*.yaml"))) == 1


@pytest.mark.parametrize("point,revision,outcome,final_status", [
    ("before_journal", 2, "no_retained_record", None),
    ("before_state", 2, "not_committed", "interrupted"),
    ("after_state", 3, "state_committed", "verified"),
    ("after_publish", 3, "state_committed", "verified"),
    ("before_receipt_finish", 3, "state_committed", "verified"),
])
def test_abrupt_exit_at_every_promotion_boundary(work, tmp_path, monkeypatch,
                                                    point, revision, outcome, final_status):
    args = prepare(work)
    db = tmp_path / "tasks.db"
    crash(work, db, args, point)
    state = snapshot(work)
    assert state["revision"] == revision
    assert state["lifecycle"] == ("frozen" if revision == 2 else "verified")
    directory = records(work)
    journal = directory / promotion.PENDING
    if point in {"before_state", "after_state"}:
        raw = yaml.safe_load(journal.read_text(encoding="utf8"))
        assert raw["verification_status"] == "pending_promotion"
        assert raw["promoted_state_revision"] is None
        assert list(directory.glob("*.yaml")) == []
    if point == "after_publish":
        assert journal.exists() and len(list(directory.glob("*.yaml"))) == 1
    if point == "before_receipt_finish":
        assert not journal.exists() and len(list(directory.glob("*.yaml"))) == 1
    monkeypatch.setattr(verifier, "_verify_evidence", lambda *a, **kw: pytest.fail("replayed evidence"))
    store = TaskStore(db_path=db)
    try:
        before = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
        restored = store.get(RID)
        assert restored["status"] == "failed" and restored["error"]["type"] == "TaskInterruptedByRestart"
        assert "execution_recovery" not in restored
        recovery = restored["verification_recovery"]
        assert recovery["retry_safe"] is False
        if final_status is None:
            assert recovery["outcome"] == outcome
        else:
            assert recovery["outcome"] == "record_retained"
            assert recovery["promotion_state"] == outcome
            assert recovery["task_id"] == RID
        history = local_tools.project_verifications_get()
        assert history["total_count"] == int(final_status is not None)
        if point in {"before_state", "after_state"}:
            h = history["verifications"][0]
            assert h["verification_status"] == "pending_promotion" and h["promotion_state"] == outcome
        elif point in {"after_publish", "before_receipt_finish"}:
            assert history["verifications"][0]["verification_status"] == "verified"
        assert {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()} == before
        duplicate = store.execute_synchronous(request(args), RID)
        assert duplicate["deduplicated"]
        # Ordinary state update settles prior evidence, without executing any verification.
        local_tools.project_state_update(revision, current_phase="continue")
        assert not journal.exists()
        assert snapshot(work)["revision"] == revision + 1
        history = local_tools.project_verifications_get()
        assert history["total_count"] == int(final_status is not None)
        if final_status:
            assert history["verifications"][0]["verification_status"] == final_status
            assert store.get(RID)["verification_recovery"]["verification_status"] == final_status
    finally:
        store.close()


def test_nested_runner_identity_cannot_recover_parent_verifier(work, tmp_path, monkeypatch):
    from execution import execution_runner_runtime as runner
    args = prepare(work, kind="test")
    db = tmp_path / "tasks.db"
    crash(work, db, args, "nested_runner")
    monkeypatch.setattr(runner, "execution_runner_result", lambda *a: pytest.fail("child recovery asserted parent"))
    monkeypatch.setattr(verifier, "_verify_evidence", lambda *a: pytest.fail("replayed"))
    store = TaskStore(db_path=db)
    try:
        state = store.get(RID)
        assert state["status"] == "failed"
        assert "execution_recovery" not in state
        assert state["verification_recovery"]["outcome"] == "no_retained_record"
        assert snapshot(work)["lifecycle"] == "frozen"
        assert store.execute_synchronous(request(args), RID)["deduplicated"]
    finally:
        store.close()


@pytest.mark.parametrize("outcome", [
    {"returncode": 0, "timeout": True},
    {"returncode": 0, "status": "cancelled"},
    {"returncode": 0, "execution_state": "indeterminate"},
    {"returncode": 0, "execution_state": "failed"},
    {"returncode": 0, "output_capture": {"status": "incomplete"}},
    {"returncode": 0, "status": "blocked"},
    {"returncode": None},
])
def test_unconfirmed_pytest_result_cannot_promote(work, monkeypatch, outcome):
    import server
    args = prepare(work, kind="test")
    monkeypatch.setattr(local_tools, "run_process", lambda *a, **kw: outcome)
    out = call(args)
    assert out["data"]["verification_status"] == "failed"
    assert snapshot(work)["lifecycle"] == "frozen"
    assert server.TASK_STORE.get(RID)["status"] == "completed"
    assert (records(work) / promotion.PENDING).exists() is False


def test_legacy_record_disagreeing_with_state_is_not_advertised_verified(work):
    args = prepare(work)
    state_path = work / ".project-agent" / "STATE.yaml"
    original = state_path.read_bytes()
    out = local_tools.project_verify_acceptance(**args)
    path = work / out["verification_path"]
    old = dict(out["verification"])
    old["schema_version"] = 1
    for key in ("task_id", "promotion_target_revision", "promotion_target_sha256", "promotion_state"):
        old.pop(key, None)
    path.write_text(yaml.safe_dump(old), encoding="utf8")
    state_path.write_bytes(original)
    before = path.read_bytes()
    history = local_tools.project_verifications_get()
    assert history["verifications"][0]["verification_status"] == "interrupted"
    assert history["verifications"][0]["promotion_state"] == "record_state_conflict"
    assert path.read_bytes() == before


def test_receipt_never_blindly_trusts_changed_state_hash(work, tmp_path):
    args = prepare(work)
    db = tmp_path / "tasks.db"
    crash(work, db, args, "after_state")
    path = work / ".project-agent" / "STATE.yaml"
    state = snapshot(work)
    state["objective"] = "external change"
    path.write_text(yaml.safe_dump(state), encoding="utf8")
    store = TaskStore(db_path=db)
    try:
        assert store.get(RID)["verification_recovery"]["promotion_state"] == "indeterminate"
        h = local_tools.project_verifications_get()["verifications"][0]
        assert h["verification_status"] == "pending_promotion" and h["promotion_state"] == "indeterminate"
        local_tools.project_state_update(3, next_action="reopen after conflict")
        h = local_tools.project_verifications_get()["verifications"][0]
        assert h["verification_status"] == "interrupted" and h["promotion_state"] == "indeterminate"
    finally:
        store.close()


def test_malformed_pending_stops_before_evidence_and_state_write(work, monkeypatch):
    args = prepare(work, kind="test")
    directory = records(work)
    directory.mkdir()
    journal = directory / promotion.PENDING
    journal.write_text("broken: true")
    monkeypatch.setattr(verifier, "_verify_evidence", lambda *a: pytest.fail("dispatched with corrupt journal"))
    with pytest.raises(ValueError):
        call(args)
    with pytest.raises(ValueError):
        local_tools.project_state_update(2, next_action="no write")
    assert snapshot(work)["revision"] == 2
    assert journal.read_text() == "broken: true"


def test_predispatch_failure_never_calls_verifier(work, monkeypatch):
    import server
    args = prepare(work)
    monkeypatch.setattr(server.TASK_STORE, "_ensure",
                        lambda: (_ for _ in ()).throw(OSError("injected")))
    monkeypatch.setattr(verifier, "_verify_evidence", lambda *a: pytest.fail("dispatched"))
    out = call(args)
    assert out["is_error"] and out["data"]["request_submitted"] is False
    assert snapshot(work)["revision"] == 2


def test_public_mcp_receipt_and_history_queries(work):
    import server
    from fastmcp import Client
    args = prepare(work)
    async def run():
        async with Client(server.mcp) as client:
            async def invoke(name, arguments):
                result = await client.call_tool(name, arguments, meta={"openai/session":"test_p33_verifier_recovery.py-owner"})
                assert not result.is_error, result
                return result.data
            desc = await invoke("capability_describe", {"capability_id": "core.project_verify_acceptance"})
            assert "receipt_id" in desc["input_schema"]["properties"]
            result = await invoke("capability_invoke", {"capability_id": "core.project_verify_acceptance",
                "arguments": {**args, "receipt_id": RID}})
            assert result["data"]["verification_status"] == "verified"
            top = await invoke("task_result", {"task_id": RID})
            routed = await invoke("capability_invoke", {"capability_id": "runtime.task_result",
                   "arguments": {"task_id": RID}})
            assert top == routed["data"]
            history = await invoke("capability_invoke", {"capability_id": "core.project_verifications_get", "arguments": {}})
            assert history["data"]["verifications"][0]["task_id"] == RID
    asyncio.run(run())


def test_real_pytest_runner_inside_parent_receipt(work, tmp_path, monkeypatch):
    """The public verifier runs a real isolated Runner without recovering it as the parent."""
    import server
    from execution import execution_runner_runtime as runner
    args = prepare(work, kind="test")
    state_dir = tmp_path / "verification-runner"
    monkeypatch.setenv("AGENT_WORKSPACE", str(work))
    monkeypatch.setattr(runner, "STATE_DIR", state_dir)
    monkeypatch.setattr(runner, "STATE_PATH", state_dir / "runtime.json")
    monkeypatch.setattr(runner, "AUTH_PATH", state_dir / "runner.auth")
    runner.start_execution_runner()
    try:
        out = call(args)
        assert not out["is_error"], out
        assert out["data"]["verification_status"] == "verified"
        attempt = out["data"]["verification"]["checks"][0]["attempts"][0]
        assert attempt["returncode"] == 0 and attempt["verification_type"] == "pytest"
        assert server.TASK_STORE.get(RID)["status"] == "completed"
        assert out["meta"]["execution_receipt"]["task_id"] == RID
    finally:
        runner.stop_execution_runner()


def test_failed_publication_is_reconciled_before_next_state_write(work, monkeypatch):
    import server
    args = prepare(work)
    original = promotion.atomic_text
    def fail(path, text):
        if path.name.endswith(".yaml") and path.name != "STATE.yaml":
            raise OSError("injected publication failure")
        return original(path, text)
    monkeypatch.setattr(promotion, "atomic_text", fail)
    with pytest.raises(OSError, match="injected publication"):
        call(args)
    assert snapshot(work)["lifecycle"] == "verified"
    receipt = server.TASK_STORE.get(RID)
    assert receipt["status"] == "failed" and receipt["verification_recovery"]["promotion_state"] == "state_committed"
    with pytest.raises(OSError):
        local_tools.project_state_update(3, next_action="blocked while publication fails")
    assert snapshot(work)["revision"] == 3
    assert (records(work) / promotion.PENDING).exists()
    monkeypatch.setattr(promotion, "atomic_text", original)
    local_tools.project_state_update(3, next_action="publish and reopen")
    assert snapshot(work)["revision"] == 4
    assert not (records(work) / promotion.PENDING).exists()
    assert server.TASK_STORE.get(RID)["verification_recovery"]["verification_status"] == "verified"


def test_fresh_verification_archives_uncommitted_attempt_without_replay(work, tmp_path):
    args = prepare(work)
    db = tmp_path / "tasks.db"
    crash(work, db, args, "before_state")
    store = TaskStore(db_path=db)
    try:
        assert store.execute_synchronous(request(args), RID)["deduplicated"]
        fresh = store.execute_synchronous(request(args), "b"*32)
        assert fresh["verification_status"] == "verified"
        history = local_tools.project_verifications_get()
        assert history["total_count"] == 2
        by_id = {r["task_id"]: r for r in history["verifications"]}
        assert by_id[RID]["verification_status"] == "interrupted"
        assert by_id["b"*32]["verification_status"] == "verified"
    finally:
        store.close()

