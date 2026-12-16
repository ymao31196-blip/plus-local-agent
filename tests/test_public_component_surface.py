"""Default public component-first interface preserves real runtime execution."""
import asyncio

from fastmcp import Client


def test_migrated_process_still_visible_in_desktop_and_pet(tmp_path, monkeypatch):
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.capability_registry import CapabilityRegistry
    from capabilities.native_capabilities import native_runtime_descriptors, register_native_runtime_handlers
    from desktop_runtime.pet_viewer import read_snapshot, describe_call
    from mcp_runtime.mcp_client_manager import MCPClientManager
    from runtime.activity_runtime import recent_activity
    from runtime.event_runtime import EventStore
    from tooling import local_tools

    path = tmp_path / "events.sqlite3"
    store = EventStore(path)
    registry = CapabilityRegistry()
    broker = CapabilityBroker(registry, MCPClientManager(registry), store)
    registry.register_provider("runtime", native_runtime_descriptors(tasks=False))
    register_native_runtime_handlers(broker)
    monkeypatch.setitem(local_tools.LOCAL_TOOL_FUNCTIONS, "run_process",
                        lambda **kwargs: {"returncode": 0, "stdout": "PRIVATE_STDOUT"})
    try:
        result = asyncio.run(broker.invoke("runtime.run_process",
                           {"program": "python", "args": ["PRIVATE_ARGUMENT"]}))
        assert not result["is_error"]
        item = recent_activity(path)["activities"][0]
        assert item["tool"] == "runtime.run_process"
        assert item["program"] == "python"
        assert item["outcome"] == "success"
        assert "PRIVATE_" not in str(store.query()["events"])
        calls = read_snapshot(path).calls
        assert calls[0].name == "runtime.run_process"
        assert calls[0].program == "python"
        assert "python" in describe_call(calls[0])[0]
    finally:
        store.close()


def test_public_component_pipeline_and_artifact_contract(tmp_path, monkeypatch):
    import server
    from tooling import local_tools
    from artifacts import artifact_bridge
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())

    async def run():
        async with Client(server.mcp) as client:
            async def call(name, args):
                result = await client.call_tool(name, args, meta={"openai/session":"test_public_component_surface.py-owner"})
                assert not result.is_error, result
                return result.data

            search = await call("capability_search", {"query": "local files"})
            assert "capabilities" not in search
            expanded = await call("component_expand", {
                "component_id": "core.files", "expected_revision": search["registry_revision"]})
            assert "core.write_text" in {x["id"] for x in expanded["capabilities"]}
            filtered = await call("component_expand", {
                "component_id": "core.files", "query": "read text",
                "expected_revision": search["registry_revision"]})
            filtered_rows = filtered["capabilities"]
            assert "core.read_text" in {x["id"] for x in filtered_rows}
            assert all(x["retrieval_method"] == "bm25" for x in filtered_rows)
            descriptor = await call("capability_describe", {"capability_id": "core.write_text"})
            assert "content" in descriptor["input_schema"]["required"]
            write = await call("capability_invoke", {"capability_id": "core.write_text",
                        "arguments": {"path": "p4-proof.txt", "content": "p4"}})
            assert not write["is_error"]
            read = await call("capability_invoke", {"capability_id": "core.read_text",
                        "arguments": {"path": "p4-proof.txt"}})
            assert read["data"]["content"] == "1: p4"
            links = await client.call_tool_mcp("export_artifact", {"path": "p4-proof.txt"})
            assert not links.is_error
            assert any(getattr(item, "type", None) == "resource_link" for item in links.content)
    asyncio.run(run())
