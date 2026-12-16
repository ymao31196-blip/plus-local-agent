import asyncio
import hashlib
from dataclasses import replace

import pytest

import server
from capabilities.capability_batch import _CORE_WRITES, batch_descriptor, register_batch_handler
from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from mcp_runtime.mcp_client_manager import MCPClientManager
from tooling import local_tools


def step(sid, cid, args=None, **extra):
    return {"id": sid, "capability_id": cid, "arguments": args or {}, **extra}


def ref(sid, *path):
    return {"step": sid, "path": list(path)}


def invoke(steps, **args):
    return asyncio.run(server.capability_invoke("core.capability_batch", {"steps": steps, **args}))["data"]


def test_read_modify_verify_with_real_native_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "a.txt").write_bytes(b"original\n")
    rid = "a1" * 16
    steps = [step("read", "core.read_text", {"path": "a.txt", "line_numbers": False}, select={"sha": ["data", "sha256"]}),
             step("edit", "core.replace_text", {"path": "a.txt", "old": "original", "new": "updated", "receipt_id": rid},
                  bindings=[{"argument": "expected_sha256", "from": ref("read", "data", "sha256")}], select={}),
             step("skip", "core.read_text", {"path": "missing"}, when={"from": ref("read", "data", "content"), "equals": "wrong"}),
             step("verify", "core.read_paths", {"paths": ["a.txt"], "line_numbers": False}, select={"content": ["data", "results", 0, "content"]})]
    result = invoke(steps)
    assert result["status"] == "completed", result
    assert [x["status"] for x in result["steps"]] == ["completed", "completed", "skipped", "completed"]
    assert result["steps"][0]["result"]["sha"] == hashlib.sha256(b"original\n").hexdigest()
    assert result["steps"][1]["handles"]["execution_receipt"]["task_id"] == rid
    assert result["steps"][3]["result"]["content"] == "updated\n"
    assert server.TASK_STORE.get(rid)["status"] == "completed"


@pytest.mark.parametrize("bad", ["core.capability_batch", "core.workspace_root_upsert", "core.transaction_create",
                                 "runtime.submit_task", "runtime.browser_finish", "core.git_commit"])
def test_preflight_rejects_control_and_transaction_before_first_write(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    with pytest.raises(PermissionError):
        invoke([step("write", "core.write_text", {"path": "a.txt", "content": "x", "receipt_id": "b2" * 16}), step("bad", bad)])
    assert not (tmp_path / "a.txt").exists()


def test_rollback_is_not_claimed_and_failed_read_stops_following_write(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    result = invoke([step("read", "core.read_text", {"path": "missing"}),
                     step("write", "core.write_text", {"path": "a.txt", "content": "x", "receipt_id": "b3" * 16})])
    assert result["status"] == "partial" and result["steps"][1]["status"] == "not_started"
    assert result["retry_safe"] is False and not (tmp_path / "a.txt").exists()


def descriptor(provider, cid, **kw):
    return CapabilityDescriptor(id=f"{provider}.{cid}", provider_id=provider, remote_name=cid, title=cid,
        description="fixture", input_schema={"type": "object"}, output_schema={"type": "object"}, **kw)


def fixture_runtime(*descriptors, gate=None, task_store=None):
    registry = CapabilityRegistry()
    broker = CapabilityBroker(registry, MCPClientManager(registry), gate_hooks=gate)
    registry.register_provider("core", [batch_descriptor()])
    for provider in {d.provider_id for d in descriptors}:
        registry.register_provider(provider, [d for d in descriptors if d.provider_id == provider])
    register_batch_handler(registry, broker, (lambda: task_store) if task_store else None)
    return registry, broker


def fake_invoke(broker, steps, **kw):
    return asyncio.run(broker.invoke("core.capability_batch", {"steps": steps, **kw}))["data"]


def test_cross_provider_binding_and_gate_called_for_each_step():
    calls = []
    class Gate:
        def evaluate(self, context):
            calls.append(context["capability_id"])
            return {"decision": "allow"}
    a, b = descriptor("first", "read"), descriptor("second", "transform", risk_level="write_local")
    _, broker = fixture_runtime(a, b, gate=Gate())
    broker.register_internal_handler(a.id, lambda args: {"value": "artifact-id"})
    broker.register_internal_handler(b.id, lambda args: {"value": args["value"] + "-ok"})
    result = fake_invoke(broker, [step("a", a.id, select={}), step("b", b.id, bindings=[{"argument": "value", "from": ref("a", "data", "value")}], select={"v": ["data", "value"]})])
    assert result["steps"][1]["result"] == {"v": "artifact-id-ok"}
    assert calls == ["core.capability_batch", a.id, b.id]


@pytest.mark.parametrize("kwargs", [{"requires_confirmation": True}, {"requires_transaction": True}, {"risk_level": "privileged"}, {"risk_level": "write_external"}])
def test_separate_policy_not_borrowed_by_parent(kwargs):
    blocked = descriptor("demo", "blocked", **kwargs)
    _, broker = fixture_runtime(blocked)
    with pytest.raises(PermissionError):
        fake_invoke(broker, [step("bad", blocked.id)])


def test_child_gate_denial_stops_and_does_not_dispatch():
    class Gate:
        def evaluate(self, context):
            return {"decision": "deny" if context["capability_id"] == "demo.read" else "allow"}
    d = descriptor("demo", "read")
    _, broker = fixture_runtime(d, gate=Gate())
    def forbidden(args):
        pytest.fail("child should not execute")
    broker.register_internal_handler(d.id, forbidden)
    result = fake_invoke(broker, [step("a", d.id), step("b", d.id)])
    assert result["steps"][1]["status"] == "not_started"


def test_accepted_result_stops_and_keeps_exact_handle():
    d = descriptor("demo", "background")
    _, broker = fixture_runtime(d)
    broker.register_internal_handler(d.id, lambda args: {"status": "accepted", "task_id": "original-task"})
    result = fake_invoke(broker, [step("start", d.id, select={}), step("later", d.id)])
    assert result["stop_reason"] == "child_pending"
    assert result["steps"][0]["handles"]["task_id"] == "original-task"
    assert result["steps"][1]["status"] == "not_started"


def test_contract_change_refuses_future_dispatch():
    d = descriptor("demo", "read")
    registry, broker = fixture_runtime(d)
    calls = []
    def change(args):
        calls.append(args)
        registry.register_provider("demo", [replace(d, description="changed schema contract")])
        return {"value": 1}
    broker.register_internal_handler(d.id, change)
    result = fake_invoke(broker, [step("first", d.id), step("second", d.id)])
    assert len(calls) == 1 and result["steps"][1]["status"] == "failed"


def test_return_budget_does_not_drop_retained_reference():
    a, b = descriptor("demo", "read"), descriptor("demo", "sum")
    _, broker = fixture_runtime(a, b)
    broker.register_internal_handler(a.id, lambda args: {"large": "x" * 2000, "value": 7})
    broker.register_internal_handler(b.id, lambda args: {"value": args["value"] * 2})
    result = fake_invoke(broker, [step("a", a.id), step("b", b.id, bindings=[{"argument": "value", "from": ref("a", "data", "value")}], select={"value": ["data", "value"]})], max_return_bytes=1024)
    assert result["steps"][0]["result_omitted"] == "return_budget"
    assert result["steps"][1]["result"] == {"value": 14}


def test_invalid_forward_ref_preflight():
    with pytest.raises(ValueError, match="earlier step"):
        invoke([step("a", "core.read_text", bindings=[{"argument": "path", "from": ref("b", "data")}]), step("b", "core.read_text", {"path": "x"})])


def test_all_composable_core_mutations_have_native_receipt_contract():
    for cid in _CORE_WRITES:
        assert "receipt_id" in server.CAPABILITY_REGISTRY.describe(cid)["input_schema"]["properties"], cid


@pytest.mark.parametrize("case", ["missing", "duplicate", "bound"])
def test_composition_receipt_preflight_rejects_before_mutation(tmp_path, monkeypatch, case):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    rid = "c1" * 16
    first = step("first", "core.write_text", {"path": "first.txt", "content": "x", "receipt_id": rid})
    second = step("second", "core.write_text", {"path": "second.txt", "content": "y"})
    if case == "duplicate":
        second["arguments"]["receipt_id"] = rid
    elif case == "bound":
        second["bindings"] = [{"argument": "receipt_id", "from": ref("first", "meta", "execution_receipt", "task_id")}]
    with pytest.raises(ValueError, match="receipt_id|identity argument"):
        invoke([first, second])
    assert not (tmp_path / "first.txt").exists()
    assert not (tmp_path / "second.txt").exists()


def test_parallel_reads_join_before_dependent_mutation():
    a, b = descriptor("first", "read"), descriptor("second", "write", risk_level="write_local")
    _, broker = fixture_runtime(a, b)
    seen = []
    async def read(args):
        seen.append(args["value"])
        for _ in range(20):
            if len(seen) == 2:
                return {"value": args["value"]}
            await asyncio.sleep(.01)
        pytest.fail("independent reads did not overlap")
    broker.register_internal_handler(a.id, read)
    broker.register_internal_handler(b.id, lambda args: {"sum": args["a"] + args["b"]})
    result = fake_invoke(broker, [
        step("a", a.id, {"value": 3}, parallel_group="reads"),
        step("b", a.id, {"value": 7}, parallel_group="reads"),
        step("c", b.id, bindings=[{"argument": "a", "from": ref("a", "data", "value")},
                                  {"argument": "b", "from": ref("b", "data", "value")}])])
    assert result["status"] == "completed" and result["steps"][2]["result"]["data"]["sum"] == 10


def test_parallel_write_and_internal_dependency_rejected_without_dispatch():
    a, b = descriptor("first", "read"), descriptor("second", "write", risk_level="write_local")
    _, broker = fixture_runtime(a, b)
    broker.register_internal_handler(a.id, lambda args: pytest.fail("must preflight first"))
    with pytest.raises(PermissionError, match="read capabilities"):
        fake_invoke(broker, [step("a", a.id, parallel_group="g"), step("b", b.id, parallel_group="g")])
    with pytest.raises(ValueError, match="internal dependency"):
        fake_invoke(broker, [step("a", a.id, parallel_group="g"), step("b", a.id, parallel_group="g",
            bindings=[{"argument": "value", "from": ref("a", "data")}])])


@pytest.mark.parametrize("status,continue_expected", [("failed", True), ("indeterminate", False), ("running", False)])
def test_known_failure_branch_but_never_uncertain_or_pending(status, continue_expected):
    a, b = descriptor("first", "read"), descriptor("second", "read")
    _, broker = fixture_runtime(a, b)
    broker.register_internal_handler(a.id, lambda args: {"status": status})
    calls = []
    broker.register_internal_handler(b.id, lambda args: calls.append(args) or {"recovered": True})
    result = fake_invoke(broker, [step("a", a.id, on_error="continue"),
        step("b", b.id, when_status={"step": "a", "equals": "failed"})])
    assert bool(calls) == continue_expected
    assert result["status"] == "partial"


def test_composition_receipt_resume_exact_prefix_and_single_successor(tmp_path, monkeypatch):
    from capabilities import capability_batch
    from runtime.task_store import TaskStore
    from types import SimpleNamespace
    clock = [0]
    monkeypatch.setattr(capability_batch, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    store = TaskStore(db_path=tmp_path / "tasks.sqlite")
    a, b = descriptor("first", "read"), descriptor("second", "write", risk_level="write_local")
    _, broker = fixture_runtime(a, b, task_store=store)
    calls = []
    async def read(args):
        calls.append("read")
        clock[0] += 10
        return {"value": 17}
    broker.register_internal_handler(a.id, read)
    broker.register_internal_handler(b.id, lambda args: calls.append(args["value"]) or {"done": True})
    steps = [step("a", a.id), step("b", b.id, bindings=[{"argument": "value", "from": ref("a", "data", "value")}])]
    first, second = "a7"*16, "b7"*16
    try:
        monkeypatch.setattr(capability_batch, "MAX_DISPATCH_SECONDS", 5)
        result = fake_invoke(broker, steps, receipt_id=first)
        assert result["continuation_possible"] and calls == ["read"]
        assert store.get(first)["batch_checkpoint"]["not_started_indices"] == [1]
        # Re-open the original durable DB under a fresh TaskStore and broker;
        # the prior volatile execution context/retained result is gone.
        store.close()
        store = TaskStore(db_path=tmp_path / "tasks.sqlite")
        _, broker = fixture_runtime(a, b, task_store=store)
        broker.register_internal_handler(a.id, read)
        broker.register_internal_handler(b.id, lambda args: calls.append(args["value"]) or {"done": True})
        monkeypatch.setattr(capability_batch, "MAX_DISPATCH_SECONDS", 5)
        result = fake_invoke(broker, steps, receipt_id=second, resume_from=first)
        assert result["status"] == "completed" and calls == ["read", 17]
        with pytest.raises(ValueError, match="already has a continuation"):
            fake_invoke(broker, steps, receipt_id="c7"*16, resume_from=first)
    finally:
        store.close()


def test_composition_receipt_refuses_started_wave_after_restart(tmp_path):
    from runtime.task_store import TaskStore
    store = TaskStore(db_path=tmp_path / "tasks.sqlite")
    first, digest = "a9"*16, "b0"*32
    try:
        store.reserve_composition(first, digest, 2)
        store._before_action(first, 0)
        store.interrupt_composition(first, "simulated owner loss")
        assert store.get(first)["batch_checkpoint"]["uncertain_indices"] == [0]
        with pytest.raises(ValueError, match="provably unstarted"):
            store.reserve_composition("c9"*16, digest, 2, first)
    finally:
        store.close()


def test_resume_checks_current_gate_and_receipt_owner(tmp_path, monkeypatch):
    from capabilities import capability_batch
    from runtime.task_store import TaskStore
    from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER
    from types import SimpleNamespace
    clock = [0]
    monkeypatch.setattr(capability_batch, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    store = TaskStore(db_path=tmp_path / "tasks.sqlite")
    class Gate:
        denied = False
        def evaluate(self, context):
            return {"decision": "deny" if self.denied and context["capability_id"] == "demo.write" else "allow"}
    gate = Gate()
    a, b = descriptor("demo", "read"), descriptor("demo", "write", risk_level="write_local")
    _, broker = fixture_runtime(a, b, gate=gate, task_store=store)
    async def read(args):
        clock[0] += 10
        return {"value": 1}
    broker.register_internal_handler(a.id, read)
    broker.register_internal_handler(b.id, lambda args: pytest.fail("revoked action must not execute"))
    steps = [step("a", a.id), step("b", b.id)]
    token = CURRENT_CONVERSATION_NUMBER.set(51)
    try:
        monkeypatch.setattr(capability_batch, "MAX_DISPATCH_SECONDS", 5)
        first = "d9"*16
        assert fake_invoke(broker, steps, receipt_id=first)["continuation_possible"]
        other = CURRENT_CONVERSATION_NUMBER.set(52)
        try:
            assert store.get(first)["status"] == "error"
            with pytest.raises(PermissionError):
                fake_invoke(broker, steps, receipt_id="e9"*16, resume_from=first)
        finally:
            CURRENT_CONVERSATION_NUMBER.reset(other)
        monkeypatch.setattr(capability_batch, "MAX_DISPATCH_SECONDS", 5)
        gate.denied = True
        result = fake_invoke(broker, steps, receipt_id="e9"*16, resume_from=first)
        assert result["status"] == "partial" and result["steps"][1]["status"] == "indeterminate"
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)
        store.close()
