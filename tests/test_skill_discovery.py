"""P3: bounded metadata discovery, with independent Skill lifecycle revision."""
import asyncio
import importlib.util
from pathlib import Path

import pytest

from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import ComponentIndex
from capabilities.skill_discovery import SkillDiscovery

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pla_skill_metadata", ROOT / "providers" / "skill_metadata.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
catalog = module.skill_metadata_catalog


def row(name, description, source="demo", **kwargs):
    return {"name": name, "description": description, "ref": f"{source}:{name}",
            "source_id": source, "commit_sha": "1"*40, "sha256": "2"*64,
            "metadata": {"tags": "science", "secret": "never expose"}, "priority": 0,
            "content": "NEVER LOAD ME", "resources": ["private.txt"], **kwargs}


class Manager:
    def __init__(self):
        self.rows = [row("spectral-analysis", "Raman spectroscopy and spectral analysis 拉曼光谱分析"),
                     row("academic-writing", "学术论文语言优化 academic writing"),
                     row("spectral-analysis", "Raman spectroscopy", source="another")]
        self.calls = 0

    def list_skills(self):
        self.calls += 1
        return {"skills": self.rows}

    def skill_read(self, *args):
        raise AssertionError("SKILL.md must not be read")


def test_catalog_metadata_only_and_single_read():
    manager = Manager()
    result = catalog(manager, "拉曼光谱分析")
    assert manager.calls == 1
    assert result["skills"][0]["ref"] == "demo:spectral-analysis"
    item = result["skills"][0]
    assert "content" not in item and "resources" not in item and "metadata" not in item
    assert item["kind"] == "skill"
    assert "never expose" not in str(result)
    assert catalog(manager, "Raman spectroscopy")["match_count"] == 2


def test_versioned_pagination_and_dynamic_removal():
    manager = Manager()
    first = catalog(manager, limit=1)
    assert first["next_offset"] == 1 and first["enabled_count"] == 3
    second = catalog(manager, limit=1, offset=1, expected_revision=first["revision"])
    assert second["skills"][0]["ref"] != first["skills"][0]["ref"]
    manager.rows.pop()
    with pytest.raises(ValueError, match="changed"):
        catalog(manager, expected_revision=first["revision"])
    assert catalog(manager)["enabled_count"] == 2


def test_content_limits_and_input_validation():
    manager = Manager()
    manager.rows = [row("long", "a"*4000)]
    result = catalog(manager)
    assert len(result["skills"][0]["description"]) == 1024
    assert result["skills"][0]["description_truncated"]
    for kwargs in ({"limit": 21}, {"offset": -1}, {"query": "x"*4097}):
        with pytest.raises(ValueError):
            catalog(manager, **kwargs)


def setup():
    registry = CapabilityRegistry()
    for provider, names in (("skill-library", ("metadata", "load", "find")), ("office", ("wps_word_read",))):
        registry.register_provider(provider, [
            CapabilityDescriptor(id=f"{provider}.{name}", provider_id=provider, remote_name=name,
                                 title=name, description=name, input_schema={})
            for name in names])
    manager = Manager()

    class Broker:
        def __init__(self):
            self.calls = []
            self.failed = False

        async def invoke(self, capability, args):
            self.calls.append((capability, args))
            if self.failed:
                raise RuntimeError("metadata transport failed")
            assert capability == "skill-library.metadata"
            return {"status": "completed", "is_error": False, "data": catalog(manager, **args)}

    broker = Broker()
    return registry, manager, broker, SkillDiscovery(registry, broker, ComponentIndex(registry))


def test_new_skill_discovery_without_static_alias():
    registry, manager, broker, discovery = setup()
    result = asyncio.run(discovery.search("Raman spectroscopy"))
    assert len(broker.calls) == 1
    assert result["components"] == []
    skills = result["skill_discovery"]
    assert len(skills["skills"]) == 2
    assert skills["load_capability"] == "skill-library.load"
    assert "permission" in skills["trust"]
    assert skills["enabled_count"] == 3


def test_search_intent_and_independent_component_pagination():
    registry, manager, broker, discovery = setup()
    manager.rows = [
        row("academic-writing", "Academic writing for scholarly prose", metadata={"tags": "学术,论文,技术写作"}),
        row("humanize-writing", "Remove formulaic writing", metadata={"tags": "去AI化,润色"}),
        row("scientific-diagram-composer", "科研论文、技术报告、系统流程和架构图", metadata={"tags": "科研绘图,架构图"}),
        row("document-asset-retrieval", "Find images in documents", metadata={"tags": "文档,Word,PDF,素材检索,图片筛选"}),
        row("github-markdown-authoring", "GitHub Markdown formula formatting", metadata={"tags": "github,markdown,readme,公式"}),

    ]
    # Deliberate generic vocabulary shared across unrelated skills.
    assert catalog(manager, "查看当前 Windows CPU 内存使用率和系统信息")["skills"] == []
    assert catalog(manager, "普通文件读取")["skills"] == []
    result = asyncio.run(discovery.search("检查本地 Word docx 论文文档语言，学术论文润色", limit=1))
    assert result["components"][0]["component_id"] == "office.word"
    assert {x["name"] for x in result["skill_discovery"]["skills"]} == {"academic-writing", "humanize-writing"}
    assert result["returned_count"] == 1
    assert catalog(manager, "demo:scientific-diagram-composer")["skills"][0]["score"] == 100
    assert catalog(manager, "绘制架构图")["skills"][0]["name"] == "scientific-diagram-composer"
    assert {x["name"] for x in catalog(manager, "消除文章AI痕迹")["skills"]} == {"humanize-writing"}
    assert {x["name"] for x in catalog(manager, "整理论文中的图片")["skills"]} == {"document-asset-retrieval"}
    assert {x["name"] for x in catalog(manager, "修复README公式")["skills"]} == {"github-markdown-authoring"}
    assert catalog(manager, "给Word插入图片")["skills"] == []
    assert catalog(manager, "查询磁盘空间")["skills"] == []

@pytest.mark.parametrize(("query", "expected"), [
    ("优化论文语言", {"academic-writing"}),
    ("论文润色", {"academic-writing", "humanize-writing"}),
    ("去除AI式表达", {"humanize-writing"}),
    ("把这段话改得更像人写的", {"humanize-writing"}),
    ("帮我优化一下论文的语言表达，去除AI味", {"academic-writing", "humanize-writing"}),
    ("从论文中找几张能用于PPT的图", {"document-asset-retrieval"}),
    ("从文献里挑选适合汇报的插图", {"document-asset-retrieval"}),
    ("优化ＡＩ式表达", {"humanize-writing"}),
])
def test_natural_chinese_intent_alias_recall(query, expected):
    manager = Manager()
    manager.rows = [
        row("academic-writing", "Academic writing for scholarly prose", metadata={
            "tags": "academic,writing,paper,thesis,abstract,report,methods,results,discussion,学术,论文,摘要,技术写作",
        }),
        row("humanize-writing", "Remove formulaic writing and make prose natural", metadata={
            "tags": "humanize,writing,revision,去AI化,润色,改写,自然表达",
        }),
        row("document-asset-retrieval", "Find and retrieve figures from documents", metadata={
            "tags": "document-assets,image-retrieval,figure-search,Word,PDF,PowerPoint,素材检索,查图,图片筛选",
        }),
    ]
    result = catalog(manager, query)
    assert {item["name"] for item in result["skills"]} == expected

def test_intent_aliases_reject_unrelated_queries():
    manager = Manager()
    manager.rows = [
        row("academic-writing", "Academic writing for scholarly prose", metadata={
            "tags": "academic,writing,paper,thesis,学术,论文",
        }),
        row("humanize-writing", "Remove formulaic writing", metadata={
            "tags": "humanize,revision,去AI化,润色,自然表达",
        }),
        row("document-asset-retrieval", "Find images in documents", metadata={
            "tags": "document-assets,image-retrieval,figure-search,素材检索,图片筛选",
        }),
    ]
    assert catalog(manager, "分析AI模型表达风场变化")["skills"] == []
    assert catalog(manager, "查询论文中的储能容量结果")["skills"] == []
    assert catalog(manager, "绘制论文技术路线图")["skills"] == []
    assert catalog(manager, "找论文中的图论资料")["skills"] == []


def test_skill_load_dedup_preserves_nonduplicate_content():
    import json
    from types import SimpleNamespace
    from capabilities.capability_broker import CapabilityBroker

    descriptor = {"provider_id": "skill-library", "remote_name": "skill_read"}
    data = {"ref": "demo:example", "content": "# Example"}
    duplicate = {"type": "text", "text": json.dumps(data), "annotations": None, "_meta": None}
    result = SimpleNamespace(content=[duplicate], data=data, meta={}, is_error=False)
    normalized = CapabilityBroker._normalize_plain_result(descriptor, "skill-library.load", result)
    assert normalized["data"] == data and normalized["content"] == []
    assert normalized["content_omitted_as_duplicate"] is True
    result.content = [{**duplicate, "text": "distinct warning"}]
    normalized = CapabilityBroker._normalize_plain_result(descriptor, "skill-library.load", result)
    assert normalized["content"] == result.content
    result.content = [duplicate]
    normalized = CapabilityBroker._normalize_plain_result(descriptor, "skill-library.find", result)
    assert normalized["content"] == result.content
    result.is_error = True
    normalized = CapabilityBroker._normalize_plain_result(descriptor, "skill-library.load", result)
    assert normalized["content"] == result.content


def test_empty_browse_then_expand():
    registry, manager, broker, discovery = setup()
    result = asyncio.run(discovery.search(""))
    assert broker.calls == []
    expanded = asyncio.run(discovery.expand("skill-library.library"))
    assert len(broker.calls) == 1
    assert len(expanded["skill_discovery"]["skills"]) == 3
    assert all("input_schema" not in x for x in expanded["capabilities"])
    asyncio.run(discovery.expand("office.word"))
    assert len(broker.calls) == 1


def test_skill_component_expand_forwards_query_to_metadata_lane():
    registry, manager, broker, discovery = setup()
    expanded = asyncio.run(discovery.expand(
        "skill-library.library", query="Raman spectroscopy"
    ))
    assert broker.calls[0][1]["query"] == "Raman spectroscopy"
    assert len(expanded["skill_discovery"]["skills"]) == 2


def test_no_stale_metadata_after_failure_or_disable():
    registry, manager, broker, discovery = setup()
    first = asyncio.run(discovery.search("Raman spectroscopy"))
    manager.rows.clear()
    second = asyncio.run(discovery.search("Raman spectroscopy"))
    assert second["components"] == []
    assert second["skill_discovery"]["fallback"] == "skill-library.find"
    assert second["skill_discovery"]["fallback_reason"] == "no_metadata_match"
    with pytest.raises(ValueError, match="changed"):
        asyncio.run(discovery.search("Raman spectroscopy", expected_skill_revision=first["skill_discovery"]["revision"]))
    broker.failed = True
    result = asyncio.run(discovery.search("Word"))
    assert result["skill_discovery"]["status"] == "metadata_unavailable"
    assert result["components"][0]["component_id"] == "office.word"
    registry.set_provider_enabled("skill-library", False)
    calls = len(broker.calls)
    result = asyncio.run(discovery.search("论文", include_unavailable=True))
    assert result["skill_discovery"]["status"] == "unavailable"
    assert len(broker.calls) == calls
    assert not any(x.get("skills") for x in result["components"])


def test_legacy_provider_fallback():
    registry, manager, broker, discovery = setup()
    registry.register_provider("skill-library", [
        CapabilityDescriptor(id="skill-library.load", provider_id="skill-library", remote_name="load",
                             title="load", description="load", input_schema={})])
    result = asyncio.run(discovery.search("论文润色"))
    assert result["skill_discovery"]["status"] == "metadata_endpoint_unavailable"
    assert result["skill_discovery"]["fallback"] == "skill-library.find"
    assert broker.calls == []


@pytest.mark.parametrize("persistent_session", [False, True])
def test_real_skill_provider_lifecycle(tmp_path, monkeypatch, persistent_session):
    """Optional reviewed package checkout: real stdio, not a mocked broker."""
    import json
    import os
    import shutil
    import sys
    from fastmcp.client.transports import StdioTransport
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.core_capabilities import register_core_transaction_capabilities
    from mcp_runtime.mcp_client_manager import MCPClientManager
    from transactions.transaction_runtime import ActionTransactionStore

    package = ROOT / "workspace/skill-library/src/skill_library"
    if not package.is_dir():
        pytest.skip("Reviewed Skill Library source checkout is optional")
    (tmp_path / "providers").mkdir()
    for name in ("skill_library_provider.py", "skill_metadata.py"):
        shutil.copy2(ROOT / "providers" / name, tmp_path / "providers" / name)
    shutil.copytree(package, tmp_path / "workspace/skill-library/src/skill_library",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "config").mkdir()
    data_dir = "state/skill-library"
    if os.name == "nt":
        # Exercise the actual Windows long-path boundary, regardless of tmp root.
        shortest_snapshot = tmp_path / data_dir / "managed/demo/snapshots" / ("0" * 40) / "skills/spectral-analysis/SKILL.md"
        data_dir += "/" + "p" * max(1, 271 - len(str(shortest_snapshot)))
    (tmp_path / "config/skill-library.json").write_text(json.dumps({
        "data_dir": data_dir, "local_roots": ["source"],
        "writable_roots": [],
    }), encoding="utf-8")
    source = tmp_path / "source/skills/spectral-analysis"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(
        "---\nname: spectral-analysis\ndescription: Raman spectroscopy and spectral analysis\n"
        "---\n# Example\nUnique body sentinel.\n", encoding="utf-8")
    (source / "references").mkdir()
    (source / "references/details.md").write_text("Unique resource sentinel.\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PLA_", "AGENT_", "SKILL_LIBRARY_", "PYTHON"))}
    transport = StdioTransport(command=sys.executable,
        args=["-E", str(tmp_path / "providers/skill_library_provider.py")],
        env=env, cwd=str(tmp_path))
    manifest = json.loads((ROOT / "provider_manifests/skill-library.json").read_text(encoding="utf-8"))

    async def run():
        registry = CapabilityRegistry()
        manager = MCPClientManager(registry)
        broker = CapabilityBroker(registry, manager)
        tx = ActionTransactionStore()
        manager.add_provider("skill-library", transport,
            tool_allowlist=manifest["tool_allowlist"], tool_overrides=manifest["tool_overrides"],
            persistent_session=persistent_session)
        register_core_transaction_capabilities(registry, broker, tx)
        try:
            state = await manager.discover_provider("skill-library")
            assert state["state"] == "ready" and state["tool_count"] == 18
            async def invoke(name, args):
                result = await broker.invoke(name, args)
                assert not result.get("is_error"), result
                return result["data"]

            await invoke("skill-library.manage", {"action": "add", "source_id": "demo",
                         "kind": "local", "location": str(tmp_path / "source")})
            await invoke("skill-library.sync", {"source_id": "demo"})
            first = await invoke("core.component_search", {"query": "Raman spectroscopy"})
            skill = first["skill_discovery"]["skills"][0]
            assert skill["ref"] == "demo:spectral-analysis"
            assert "Unique body sentinel" not in str(first)
            loaded = await invoke("skill-library.load", {"name": skill["ref"]})
            assert "Unique body sentinel" in loaded["content"]
            resource = await invoke("skill-library.resource", {"name": skill["ref"],
                                    "path": "references/details.md"})
            assert "Unique resource sentinel" in resource["content"]
            if os.name == "nt":
                actual_snapshot = tmp_path / data_dir / "managed/demo/snapshots" / loaded["commit_sha"] / "skills/spectral-analysis/SKILL.md"
                assert len(str(actual_snapshot)) > 260
            await invoke("skill-library.toggle", {"source_id": "demo", "name": "spectral-analysis",
                         "enabled": False})
            disabled = await invoke("core.component_search", {"query": "Raman spectroscopy"})
            assert disabled["skill_discovery"]["enabled_count"] == 0
            assert not disabled["components"]
            try:
                result = await broker.invoke("skill-library.load", {"name": skill["ref"]})
            except Exception as exc:
                assert "disabled" in str(exc).lower()
            else:
                assert result.get("is_error"), result
            await invoke("skill-library.toggle", {"source_id": "demo", "name": "spectral-analysis",
                         "enabled": True})
            restored = await invoke("core.component_search", {"query": "Raman spectroscopy"})
            assert restored["skill_discovery"]["skills"][0]["ref"] == skill["ref"]
            await invoke("skill-library.manage", {"action": "update", "source_id": "demo",
                         "enabled": False})
            source_disabled = await invoke("core.component_search", {"query": "Raman spectroscopy"})
            assert source_disabled["skill_discovery"]["enabled_count"] == 0
            await invoke("skill-library.manage", {"action": "remove", "source_id": "demo"})
            assert not (tmp_path / data_dir / "managed/demo").exists()
        finally:
            await manager.close_all_persistent_sessions()
            tx.close()

    asyncio.run(run())
