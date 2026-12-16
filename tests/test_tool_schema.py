import asyncio
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from tooling.tool_schema import normalize_mcp_tools

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EXPECTED = {
    "basic_tool_schemas", "capability_search", "component_expand", "capability_describe", "capability_invoke",
    "provider_doctor", "export_artifact", "export_artifact_chunks",
    "task_result", "cancel_task", "diagnose_client",
}


async def discover_tools():
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(PROJECT_ROOT / "src" / "server.py")],
        cwd=str(PROJECT_ROOT),
        env={"AGENT_TASK_DB": os.environ["AGENT_TASK_DB"]},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = normalize_mcp_tools(await session.list_tools())
            found = await session.call_tool("capability_search", {"query": "local files and Python"})
            assert not found.is_error
            result = found.structured_content
            assert "capabilities" not in result
            assert {"core.files", "runtime.process"} <= {x["component_id"] for x in result["components"]}
            expanded = await session.call_tool("component_expand", {
                "component_id": "core.files", "expected_revision": result["registry_revision"],
            })
            assert not expanded.is_error
            rows = expanded.structured_content["capabilities"]
            assert {"core.read_text", "core.write_text", "core.apply_changeset", "core.file_operation"} <= {x["id"] for x in rows}
            assert all("input_schema" not in x for x in rows)
            filtered = await session.call_tool("component_expand", {
                "component_id": "core.files", "query": "read text",
                "expected_revision": result["registry_revision"],
            })
            assert not filtered.is_error
            filtered_rows = filtered.structured_content["capabilities"]
            assert "core.read_text" in {x["id"] for x in filtered_rows}
            assert all(x["retrieval_method"] == "bm25" for x in filtered_rows)
            descriptors = {}
            for name in ("core.read_text", "core.write_text", "core.extract_document_text",
                         "core.list_directory", "core.replace_text", "core.search_text",
                         "core.apply_patch", "core.apply_changeset", "core.git_status",
                         "core.git_diff", "runtime.run_process", "runtime.run_powershell"):
                result = await session.call_tool("capability_describe", {"capability_id": name})
                assert not result.is_error
                descriptors[name] = result.structured_content["input_schema"]
            schema_tool = next(t for t in (await session.list_tools()).tools if t.name == "basic_tool_schemas")
            assert schema_tool.annotations.read_only_hint is True
            basic = (await session.call_tool("basic_tool_schemas", {})).structured_content
            assert [r["id"] for r in basic["capabilities"]] == [
                "core.list_directory", "core.search_text", "core.read_text"]
            for row in basic["capabilities"]:
                assert row["input_schema"] == descriptors[row["id"]]
            names = basic["supported_names"]
            for start in range(0, len(names), 8):
                chunk = names[start:start + 8]
                page = (await session.call_tool("basic_tool_schemas", {"names": chunk})).structured_content
                desktop_only = {"process_shell_request", "process_shell_status"}
                assert not page["unsupported"]
                assert page["unavailable"] == ["runtime." + n for n in chunk if n in desktop_only]
                assert [r["id"].split(".")[-1] for r in page["capabilities"]] == [
                    n for n in chunk if n not in desktop_only]
                for row in page["capabilities"]:
                    full = (await session.call_tool("capability_describe", {"capability_id": row["id"]})).structured_content
                    for key in ("input_schema", "requires_confirmation", "risk_level"):
                        assert row[key] == full[key]
            batch = (await session.call_tool("basic_tool_schemas", {
                "names": ["write_text", "core.write_text", "runtime.run_process", "core.git_push"]
            })).structured_content
            assert batch["unsupported"] == ["core.git_push"]
            assert [r["id"] for r in batch["capabilities"]] == ["core.write_text", "runtime.run_process"]
            assert (await session.call_tool("basic_tool_schemas", {"names": ["read_text"] * 9})).is_error
            retired = await session.call_tool("read_text", {"path": "a.txt"})
            assert retired.is_error
            return tools, descriptors


def test_normalize_mcp_tools_from_live_server():
    tools, descriptors = asyncio.run(discover_tools())
    by_name = {tool["name"]: tool for tool in tools}
    assert set(by_name) == EXPECTED
    assert all(isinstance(tool["input_schema"], dict) for tool in tools)
    search = by_name["capability_search"]["input_schema"]
    assert search["required"] == ["query"]
    assert set(search["properties"]) == {
        "query", "limit", "offset", "include_unavailable", "expected_revision", "expected_skill_revision", "include_skills"
    }
    assert search["properties"]["limit"]["default"] == 5
    assert search["properties"]["include_skills"]["default"] is True
    assert search["properties"]["limit"]["maximum"] == 100
    expand_schema = by_name["component_expand"]["input_schema"]
    assert expand_schema["required"] == ["component_id"]
    assert set(expand_schema["properties"]) == {
        "component_id", "query", "offset", "limit", "include_unavailable", "expected_revision", "include_schemas"
    }
    assert expand_schema["properties"]["query"]["default"] == ""
    assert expand_schema["properties"]["include_schemas"]["default"] is False
    assert by_name["capability_describe"]["input_schema"]["required"] == ["capability_id"]
    invoke = by_name["capability_invoke"]["input_schema"]
    assert set(invoke["required"]) == {"capability_id", "arguments"}
    assert set(invoke["properties"]) == {"capability_id", "arguments", "confirmation"}
    doctor = by_name["provider_doctor"]["input_schema"]
    assert doctor.get("required", []) == []
    assert set(doctor["properties"]) == {"provider_id", "live_probe", "force"}
    assert doctor["properties"]["live_probe"]["default"] is False
    assert doctor["properties"]["force"]["default"] is False
    document = descriptors["core.extract_document_text"]["properties"]
    assert {"path", "start", "end", "max_chars", "root"} <= document.keys()
    assert document["max_chars"]["default"] == 20000
    assert {"workdir", "env", "stdin", "root"} <= descriptors["runtime.run_process"]["properties"].keys()
    assert {"cwd", "staged", "path", "root"} <= descriptors["core.git_diff"]["properties"].keys()
    for descriptor in descriptors.values():
        assert descriptor["properties"]["root"]["default"] == "workspace"
    ps = descriptors["runtime.run_powershell"]
    assert "script" not in ps["properties"]
    assert ps["required"] == ["command"]


def test_basic_schema_omits_disabled_and_missing(monkeypatch):
    import server

    def lookup(cid):
        if cid == "core.read_text":
            return {"available": False, "input_schema": {"hidden": True}}
        raise ValueError("Unknown capability")

    monkeypatch.setattr(server.CAPABILITY_REGISTRY, "describe", lookup)
    result = server.basic_tool_schemas(["read_text", "git_status"])
    assert result["capabilities"] == []
    assert result["unavailable"] == ["core.read_text", "core.git_status"]


def test_basic_schema_desktop_shell(monkeypatch):
    import server
    from capabilities.capability_registry import CapabilityRegistry
    from capabilities.reviewed_shell_capabilities import reviewed_shell_descriptors

    registry = CapabilityRegistry()
    registry.register_provider("runtime", reviewed_shell_descriptors())
    monkeypatch.setattr(server, "CAPABILITY_REGISTRY", registry)
    ids = ["runtime.process_shell_request", "runtime.process_shell_status"]
    result = server.basic_tool_schemas(ids)
    assert [row["id"] for row in result["capabilities"]] == ids
    for row in result["capabilities"]:
        assert row["input_schema"] == registry.describe(row["id"])["input_schema"]
