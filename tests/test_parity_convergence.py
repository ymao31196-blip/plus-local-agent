"""Same-workflow call-cost comparison and persistent operator SDK config."""
import asyncio
import hashlib
import json
from pathlib import Path
import time

import pytest
from fastmcp import Client


def test_operator_sdk_configuration_survives_manager_startup(tmp_path, monkeypatch):
    from desktop_runtime.config import DesktopConfig
    from desktop_runtime.manager import Manager
    root, resources = tmp_path / "data", tmp_path / "resources"
    homes = {sdk: str(tmp_path / sdk) for sdk in ("java", "go", "dotnet", "rust")}
    config = DesktopConfig(root)
    config.save({"sandbox_sdk_homes": homes})
    for name in homes:
        monkeypatch.delenv("PLA_SANDBOX_" + name.upper() + "_HOME", raising=False)
    assert DesktopConfig(root).value["sandbox_sdk_homes"] == homes
    env = Manager(root, resources)._environment()
    for name, path in homes.items():
        assert env["PLA_SANDBOX_" + name.upper() + "_HOME"] == path
    before = config.path.read_bytes()
    for bad in ({"java":"relative"}, {"go":"//server/share"}, {"powershell":str(tmp_path)},
                {"dotnet":str(tmp_path) + "\0bad"}):
        with pytest.raises(ValueError):
            config.save({"sandbox_sdk_homes":bad})
        assert config.path.read_bytes() == before


def test_real_mcp_discovery_and_code_mode_call_cost(tmp_path, monkeypatch):
    import server
    from tooling import local_tools
    from runtime import conversation_activity as conv
    from runtime.event_runtime import EventStore
    events = EventStore(tmp_path / "convergence-events.sqlite3")
    monkeypatch.setattr(conv, "EVENT_STORE", events)
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    fixtures = {"release.ini": "version=1\n", "manifest.txt": "release=old\n"}
    for variant in ("ordered", "composed"):
        folder = tmp_path / variant
        folder.mkdir()
        for name, text in fixtures.items():
            (folder / name).write_text(text, encoding="utf-8")
    meta = {"openai/session":"call-cost-owner"}
    async def trial():
        async with Client(server.mcp) as c:
            async def measure(variant, composed):
                calls = []
                async def call(name, args):
                    calls.append(name)
                    r = await c.call_tool(name, args, meta=meta)
                    assert not r.is_error, r
                    return r.data
                async def invoke(cid, args):
                    envelope = await call("capability_invoke", {"capability_id":cid, "arguments":args})
                    assert not envelope["is_error"], envelope
                    return envelope["data"]
                started = time.perf_counter()
                search = await call("capability_search", {"query":"local files","include_skills":False})
                assert search["skill_discovery"]["status"] == "not_requested"
                if not composed:
                    await call("component_expand", {"component_id":"core.files"})
                    for cid in ("core.read_text","core.replace_text"):
                        assert "input_schema" in await call("capability_describe", {"capability_id":cid})
                    for name, old in fixtures.items():
                        path = variant + "/" + name
                        initial = await invoke("core.read_text", {"path":path,"line_numbers":False})
                        await invoke("core.replace_text", {"path":path,"old":old,"new":old.replace("1","2").replace("old","new"),
                                                           "expected_sha256":initial["sha256"]})
                        await invoke("core.read_text", {"path":path,"line_numbers":False})
                else:
                    for cid in ("core.read_text","core.replace_text"):
                        expanded = await call("component_expand", {"component_id":"core.files","query":cid,
                                                                  "limit":3,"include_schemas":True})
                        assert any(row["id"]==cid and "input_schema" in row["contract"] for row in expanded["capabilities"])
                    await call("capability_describe", {"capability_id":"core.capability_batch"})
                    steps = []
                    for index, (name, old) in enumerate(fixtures.items()):
                        path = variant + "/" + name
                        steps.append({"id":f"read{index}","capability_id":"core.read_text","arguments":{"path":path,"line_numbers":False},
                                      "parallel_group":"reads","select":{}})
                    for index, (name, old) in enumerate(fixtures.items()):
                        path = variant + "/" + name
                        steps.append({"id":f"edit{index}","capability_id":"core.replace_text",
                                      "arguments":{"path":path,"old":old,"new":old.replace("1","2").replace("old","new"),"receipt_id":__import__("uuid").uuid4().hex},
                                      "bindings":[{"argument":"expected_sha256","from":{"step":f"read{index}","path":["data","sha256"]}}],
                                      "when_status":{"step":f"read{index}","equals":"completed"},"select":{}})
                    for index, name in enumerate(fixtures):
                        steps.append({"id":f"verify{index}","capability_id":"core.read_text","arguments":{"path":variant+"/"+name,"line_numbers":False},
                                      "parallel_group":"verify","select":{"text":["data","content"]}})
                    result = await invoke("core.capability_batch", {"steps":steps,"receipt_id":__import__("uuid").uuid4().hex})
                    assert result["status"] == "completed", result
                elapsed = time.perf_counter() - started
                hashes = {p:hashlib.sha256((tmp_path/variant/p).read_bytes()).hexdigest() for p in fixtures}
                return {"external_calls":len(calls),"elapsed_seconds":round(elapsed,4),"sha256":hashes,"calls":calls}
            before = await measure("ordered", False)
            after = await measure("composed", True)
            assert before["sha256"] == after["sha256"]
            assert before["external_calls"] == 10 and after["external_calls"] == 5
            print("CALL_COST_EVIDENCE", json.dumps({"baseline":before,"optimized":after}, sort_keys=True))
    try:
        asyncio.run(trial())
    finally:
        events.close()


def test_bounded_observation_returns_at_first_increment(monkeypatch):
    from execution import execution_runner_runtime as runtime
    state = {"status":"ready", "runner_instance_id":"a"}
    monkeypatch.setattr(runtime, "_read_state", lambda:state)
    monkeypatch.setattr(runtime, "_runner_state_matches", lambda a,b:True)
    monkeypatch.setattr(runtime, "_validate_response_identity", lambda *args:None)
    replies = iter([{"status":"running"}, {"status":"running","incremental":True}])
    class Client:
        def request(self, request):
            return next(replies)
    monkeypatch.setattr(runtime, "_client_from_state", lambda _:Client())
    result = runtime._bounded_observe(state, {"op":"test"}, wait_seconds=2, has_output=lambda x:x.get("incremental"))
    assert result["incremental"]
    with pytest.raises(ValueError):
        runtime._bounded_observe(state, {}, wait_seconds=30)
