"""P1 regression tests for hierarchical discovery (no MCP surface changes)."""
import asyncio
from collections import Counter

import pytest

from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import ComponentIndex


def cap(provider, suffix, *, enabled=True, tags=(), title=None):
    return CapabilityDescriptor(
        id=f"{provider}.{suffix}", provider_id=provider, remote_name=suffix,
        title=title or suffix.replace("_", " "),
        description="Test capability", input_schema={"type": "object"},
        enabled=enabled, tags=tags,
    )


def fixture_registry():
    registry = CapabilityRegistry()
    registry.register_provider("office", [
        cap("office", "wps_word_get_document_text"),
        cap("office", "wps_ppt_create_presentation"),
        cap("office", "wps_ppt_add_shape"),
        cap("office", "wps_ppt_auto_layout"),
        cap("office", "wps_excel_get_cell_value"),
        cap("office", "wps_common_save"),
        cap("office", "pdf_extract_images"),
        cap("office", "wps_get_active_workbook"),
        cap("office", "pptx_inspect"),
    ])
    registry.register_provider("core", [
        cap("core", "read_text"), cap("core", "apply_changeset"),
        cap("core", "git_diff"), cap("core", "event_query"),
    ])
    registry.register_provider("runtime", [
        cap("runtime", "process_session"), cap("runtime", "task_result"),
    ])
    registry.register_provider("drawio-official-mcp", [cap("drawio-official-mcp", "create_diagram")])
    registry.register_provider("skill-library", [cap("skill-library", "find")])
    registry.register_provider("computer", [cap("computer", "desktop_click", title="Desktop click")])
    return registry


def ids(result):
    return {row["component_id"] for row in result["components"]}


@pytest.mark.parametrize(("query", "expected"), [
    ("创建并排版PPT", {"office.ppt", "office.ppt-content"}),
    ("读取并修改Word文档", {"office.word"}),
    ("读取Excel数据并制作PPT", {"office.excel", "office.ppt"}),
    ("执行受控Python计算", {"runtime.process"}),
    ("同时修改多个源代码文件", {"core.files"}),
    ("画一张可编辑的技术流程图", {"drawio-official-mcp.diagrams"}),
    ("查询本地后台任务状态", {"runtime.tasks"}),
    ("优化学术论文语言", {"office.word"}),
    ("create a PowerPoint presentation", {"office.ppt"}),
    ("Git repository status", {"core.git"}),
])
def test_multilingual_task_recall(query, expected):
    assert expected <= ids(ComponentIndex(fixture_registry()).search(query))

def test_nfkc_fullwidth_english_aliases():
    index = ComponentIndex(fixture_registry())
    assert {"office.ppt", "office.ppt-content"} <= ids(index.search("创建ＰＰＴ"))
    assert {"office.word"} <= ids(index.search("读取Ｗｏｒｄ文档"))


def test_partition_preserves_ids_and_physical_provider():
    registry = fixture_registry()
    index = ComponentIndex(registry)
    result = index.search("", limit=100)
    all_members = []
    for group in result["components"]:
        expanded = index.expand(group["component_id"], expected_revision=result["registry_revision"])
        assert expanded["component"]["provider_id"] == group["provider_id"]
        assert expanded["total_count"] == group["tool_count"]
        for item in expanded["capabilities"]:
            assert "input_schema" not in item
            assert "output_schema" not in item
            assert registry.describe(item["id"])["provider_id"] == group["provider_id"]
            all_members.append(item["id"])
    assert Counter(all_members) == Counter(row["id"] for row in registry.snapshot()["capabilities"])
    assert {x["id"] for x in index.expand("office.ppt")["capabilities"]} == {
        "office.wps_ppt_create_presentation", "office.pptx_inspect"
    }
    assert {x["id"] for x in index.expand("office.ppt-content")["capabilities"]} == {
        "office.wps_ppt_add_shape", "office.wps_ppt_auto_layout"
    }


def test_hotplug_and_disabled_state():
    registry = fixture_registry()
    index = ComponentIndex(registry)
    first = index.search("ppt")
    registry.set_provider_enabled("office", False)
    assert not ids(index.search("ppt"))
    assert "office.ppt" in ids(index.search("ppt", include_unavailable=True))
    assert index.expand("office.ppt")["total_count"] == 0
    assert index.expand("office.ppt", include_unavailable=True)["total_count"] == 2
    with pytest.raises(ValueError, match="registry changed"):
        index.expand("office.ppt", expected_revision=first["registry_revision"])
    registry.set_provider_enabled("office", True)
    assert "office.ppt" in ids(index.search("ppt"))
    registry.remove_provider("office")
    assert not ids(index.search("ppt"))
    with pytest.raises(ValueError, match="Unknown component"):
        index.expand("office.ppt")


def test_new_provider_and_individual_tool_status():
    registry = CapabilityRegistry()
    index = ComponentIndex(registry)
    assert index.search("spectroscopy")["match_count"] == 0
    registry.register_provider("laboratory", [
        cap("laboratory", "spectral_analysis", tags=("spectroscopy",)),
        cap("laboratory", "disabled", enabled=False),
    ])
    result = index.search("spectroscopy")
    assert ids(result) == {"laboratory.other"}
    item = result["components"][0]
    assert item["tool_count"] == 2 and item["available_tool_count"] == 1
    assert index.expand("laboratory.other")["total_count"] == 1
    registry.register_provider("laboratory", [cap("laboratory", "replacement", tags=("microscopy",))])
    assert not ids(index.search("spectroscopy"))
    assert ids(index.search("microscopy")) == {"laboratory.other"}


def test_large_registry_bounded_search_and_full_pagination(monkeypatch):
    registry = CapabilityRegistry()
    for i in range(100):
        provider = f"provider-{i:03}"
        registry.register_provider(provider, [
            cap(provider, f"action_{j:03}", tags=(f"domain-{i:03}",))
            for j in range(100)
        ])
    index = ComponentIndex(registry)
    snapshot_calls = 0
    original = registry.snapshot_with_revision

    def counted():
        nonlocal snapshot_calls
        snapshot_calls += 1
        return original()

    monkeypatch.setattr(registry, "snapshot_with_revision", counted)
    first = index.search("domain-042")
    assert ids(first) == {"provider-042.other"}
    assert "capabilities" not in first["components"][0]
    assert first["components"][0]["tool_count"] == 100
    first_page = index.search("", limit=5)
    assert len(first_page["components"]) == 5
    assert first_page["truncated"] and first_page["next_offset"] == 5
    second_page = index.search("", limit=5, offset=5, expected_revision=first_page["registry_revision"])
    assert not ids(first_page) & ids(second_page)
    assert snapshot_calls == 1
    all_ids = []
    cursor = 0
    while cursor is not None:
        page = index.expand("provider-042.other", offset=cursor, limit=17,
                            expected_revision=first["registry_revision"])
        all_ids.extend(row["id"] for row in page["capabilities"])
        cursor = page["next_offset"]
    assert len(set(all_ids)) == len(all_ids) == 100
    assert snapshot_calls == 1
    registry.set_provider_enabled("provider-042", False)
    assert not ids(index.search("domain-042"))
    assert snapshot_calls == 2


def test_component_expand_query_filters_ranks_and_paginates():
    registry = CapabilityRegistry()
    registry.register_provider("demo", [
        CapabilityDescriptor(
            id="demo.word_replace", provider_id="demo", remote_name="word_replace",
            title="Replace Word document text",
            description="Find and replace text in a Word document",
            input_schema={}, tags=("word", "document", "replace", "text"),
        ),
        CapabilityDescriptor(
            id="demo.word_read", provider_id="demo", remote_name="word_read",
            title="Read Word document text",
            description="Extract and read text from a Word document",
            input_schema={}, tags=("word", "document", "read", "text"),
        ),
        CapabilityDescriptor(
            id="demo.excel_chart", provider_id="demo", remote_name="excel_chart",
            title="Create Excel chart",
            description="Create a chart from spreadsheet data",
            input_schema={}, tags=("excel", "chart", "spreadsheet"),
        ),
    ])
    index = ComponentIndex(registry)

    first = index.expand("demo.other", query="replace Word document", limit=1)
    assert first["query"] == "replace Word document"
    assert first["retrieval_method"] == "bm25"
    assert first["capabilities"][0]["id"] == "demo.word_replace"
    assert first["capabilities"][0]["relevance_score"] > 0
    assert first["total_count"] == 2
    assert first["returned_count"] == 1
    assert first["next_offset"] == 1

    second = index.expand(
        "demo.other", query="replace Word document", offset=1, limit=1,
        expected_revision=first["registry_revision"],
    )
    assert second["total_count"] == 2
    assert second["returned_count"] == 1
    assert second["next_offset"] is None
    assert second["capabilities"][0]["id"] == "demo.word_read"
    assert first["capabilities"][0]["id"] != second["capabilities"][0]["id"]

    browse = index.expand("demo.other", limit=2)
    assert "query" not in browse
    assert "retrieval_method" not in browse
    assert browse["total_count"] == 3
    assert browse["returned_count"] == 2
    assert browse["next_offset"] == 2
    with pytest.raises(ValueError, match="registry changed"):
        registry.set_provider_enabled("demo", False)
        index.expand(
            "demo.other", query="replace Word document",
            expected_revision=first["registry_revision"],
        )


def test_no_match_and_input_limits():
    index = ComponentIndex(fixture_registry())
    assert index.search("digital")["match_count"] == 0
    assert index.search("unrelated-zz")["fallback"]
    for value in (0, 101, True):
        with pytest.raises(ValueError):
            index.search("ppt", limit=value)
    with pytest.raises(ValueError):
        index.expand("office.ppt", offset=-1)


def test_broker_discovery_surface_preserves_schema_and_existing_search():
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.core_capabilities import register_core_transaction_capabilities
    from mcp_runtime.mcp_client_manager import MCPClientManager
    from transactions.transaction_runtime import ActionTransactionStore

    registry = fixture_registry()
    broker = CapabilityBroker(registry, MCPClientManager(registry))
    store = ActionTransactionStore()
    try:
        register_core_transaction_capabilities(registry, broker, store)
        result = asyncio.run(broker.invoke("core.component_search", {"query": "PPT"}))
        assert result["status"] == "completed"
        assert "office.ppt" in ids(result["data"])
        revision = result["data"]["registry_revision"]
        expanded = asyncio.run(broker.invoke("core.component_expand", {
            "component_id": "office.ppt", "query": "create presentation",
            "expected_revision": revision,
        }))
        assert expanded["status"] == "completed"
        assert expanded["data"]["query"] == "create presentation"
        assert expanded["data"]["capabilities"][0]["id"] == "office.wps_ppt_create_presentation"
        assert registry.search("wps_ppt_create_presentation")["match_count"] == 1
        assert registry.describe("office.wps_ppt_create_presentation")["input_schema"] == {"type": "object"}
    finally:
        store.close()


def test_bm25_recovers_english_academic_document_request():
    result = ComponentIndex(fixture_registry()).search(
        "Rewrite a thesis chapter in concise academic English"
    )
    assert result["components"][0]["component_id"] == "office.word"
    assert result["components"][0]["retrieval_method"] == "bm25"


def test_bm25_recovers_natural_language_data_plotting_request():
    result = ComponentIndex(fixture_registry()).search(
        "将CSV中的风速时间序列绘制为折线图并保存PNG"
    )
    assert "runtime.process" in ids(result)


def test_text_only_transformation_stays_in_skill_discovery_lane():
    result = ComponentIndex(fixture_registry()).search(
        "去除这段文字的AI腔，但不要改变事实和作者原意"
    )
    assert result["components"] == []
    assert "Skill discovery" in result["fallback"]


def test_explicit_no_local_tool_request_suppresses_component_results():
    result = ComponentIndex(fixture_registry()).search(
        "请解释RRF是什么，不需要搜索文件或运行本地工具"
    )
    assert result["components"] == []
    assert "excludes local-tool work" in result["fallback"]


def test_general_explanation_without_artifact_does_not_route_to_local_tools():
    result = ComponentIndex(fixture_registry()).search("请解释RRF是什么")
    assert result["components"] == []


def test_negative_desktop_ui_instruction_excludes_computer_component():
    result = ComponentIndex(fixture_registry()).search(
        "批量重命名桌面文件，但不要操作桌面窗口"
    )
    assert "core.files" in ids(result)
    assert "computer.desktop" not in ids(result)

@pytest.mark.parametrize(("query", "expected"), [
    ("截取网页截图", "browser.screenshot"),
    ("截图", "browser.screenshot"),
    ("修改指定单元格的数值", "office.set_cell_value"),
    ("查看Windows服务运行状态", "windows-management.list_services"),
])
def test_capability_bilingual_intent_from_registered_metadata(query, expected):
    registry = CapabilityRegistry()
    provider = expected.split(".", 1)[0]
    suffixes = {
        "browser": ["screenshot", "inspect", "navigate"],
        "office": ["set_cell_value", "get_cell_value", "set_cell_data_validation"],
        "windows-management": ["get_windows_update_status", "list_services", "restart_service"],
    }[provider]
    registry.register_provider(provider, [cap(provider, suffix) for suffix in suffixes])
    index = ComponentIndex(registry)
    component = next(
        row["component_id"] for row in index.search("", limit=100)["components"]
        if row["provider_id"] == provider
        and any(item["id"] == expected for item in index.expand(row["component_id"])["capabilities"])
    )
    result = index.expand(component, query=query)
    assert result["capabilities"][0]["id"] == expected
    assert "semantic_identity" in result["capabilities"][0]["matched_fields"]
    assert result["retrieval_method"] == "bm25"


def test_capability_index_refresh_and_visibility(monkeypatch):
    import capabilities.component_index as module

    registry = CapabilityRegistry()
    registry.register_provider("demo", [
        cap("demo", "screenshot"),
        cap("demo", "read_file", enabled=False),
    ])
    index = ComponentIndex(registry)
    assert index.expand("demo.other", query="截图")["capabilities"][0]["id"] == "demo.screenshot"
    assert index.expand("demo.other", query="读取文件")["total_count"] == 0
    assert index.expand("demo.other", query="读取文件", include_unavailable=True)["capabilities"][0]["id"] == "demo.read_file"
    original = module._CapabilitySearchIndex.__init__
    builds = []
    def counted(self, rows):
        builds.append(len(rows))
        original(self, rows)
    monkeypatch.setattr(module._CapabilitySearchIndex, "__init__", counted)
    index.expand("demo.other", query="截图")
    index.expand("demo.other", query="screenshot", include_unavailable=True)
    assert not builds
    registry.register_provider("other", [cap("other", "create_image")])
    assert index.expand("demo.other", query="截图")["capabilities"][0]["id"] == "demo.screenshot"
    assert builds == [1]  # only the newly registered component
    assert index.expand("other.other", query="创建图片")["total_count"] == 1
    assert builds == [1]
    builds.clear()
    registry.register_provider("demo", [cap("demo", "export_image")])
    assert index.expand("demo.other", query="截图")["total_count"] == 0
    assert index.expand("demo.other", query="截图")["fallback"]
    assert index.expand("demo.other", query="导出图片")["capabilities"][0]["id"] == "demo.export_image"
    assert builds == [1]
    registry.set_provider_enabled("demo", False)
    assert index.expand("demo.other", query="导出图片")["total_count"] == 0
    assert index.expand("demo.other", query="导出图片", include_unavailable=True)["total_count"] == 1
    registry.remove_provider("demo")
    with pytest.raises(ValueError, match="Unknown component"):
        index.expand("demo.other", query="导出图片")


def test_first_level_ranks_same_tool_action_and_target_not_domain_alone():
    registry = CapabilityRegistry()
    def register(provider, suffix, title, description, *, enabled=True, tags=()):
        registry.register_provider(provider, [CapabilityDescriptor(
            id=f"{provider}.{suffix}", provider_id=provider, remote_name=suffix,
            title=title, description=description, tags=tags, input_schema={},
            enabled=enabled,
        )])
    registry.register_provider("core", [
        CapabilityDescriptor(
            id="core.extract_document_text", provider_id="core",
            remote_name="extract_document_text", title="Extract Document Text",
            description="Extract bounded text from PDF pages, DOCX paragraphs, or UTF-8 lines.",
            tags=("document", "pdf", "docx"), input_schema={},
        ),
        CapabilityDescriptor(
            id="core.read_text", provider_id="core", remote_name="read_text",
            title="Read Text", description="Read selected lines from a UTF-8 text file.",
            tags=("file", "text", "read", "文本"), input_schema={},
        ),
    ])
    register("office", "pdf_extract_images", "Extract PDF Images",
             "Extract embedded raster images from selected PDF pages.")
    register("pdf", "add_text_watermark_direct", "Add Text Watermark to PDF Artifact",
             "Create a new watermarked PDF artifact.")
    register("markitdown", "convert_to_markdown", "Convert Artifact to Markdown",
             "Convert PDF and other files to Markdown.", tags=("pdf", "markdown"))
    index = ComponentIndex(registry)
    for query in ("PDF提取正文并统计页数", "读取PDF正文并统计页数", "Extract PDF text and pages"):
        result = index.search(query)
        assert result["components"][0]["component_id"] == "core.files"
        assert result["components"][0]["capability_fit"] > 0.7
        assert "capability_intent" in result["components"][0]["matched_fields"]
        expanded = index.expand("core.files", query=query, limit=3)
        assert expanded["capabilities"][0]["id"] == "core.extract_document_text"
    assert index.search("PDF提取图片")["components"][0]["component_id"] == "office.pdf-assets"
    assert index.search("给PDF添加水印")["components"][0]["component_id"] == "pdf.documents"
    assert index.search("PDF转Markdown")["components"][0]["component_id"] == "markitdown.conversion"
    assert index.search("office.pdf-assets")["components"][0]["component_id"] == "office.pdf-assets"
    registry.set_provider_enabled("core", False)
    assert "core.files" not in ids(index.search("PDF提取正文并统计页数"))
    assert index.search("PDF提取正文并统计页数", include_unavailable=True)["components"][0]["available"]


def test_first_level_intent_evidence_is_bounded_and_not_aggregated_across_tools(tmp_path):
    registry = CapabilityRegistry()
    registry.register_provider("split", [
        cap("split", "extract_images"),
        *[cap("split", f"read_text_page_{i}") for i in range(200)],
    ])
    registry.register_provider("coherent", [
        cap("coherent", "extract_text_page"),
    ])
    index = ComponentIndex(registry, manifest_dir=tmp_path)
    result = index.search("提取正文和页面", limit=100)
    assert result["components"][0]["component_id"] == "coherent.other"
    assert result["components"][0]["capability_fit"] == 1.0
    assert dict((row["component_id"], row["capability_fit"])
                for row in result["components"]).get("split.other", 0.0) == 0.0
    assert all("capabilities" not in row and "input_schema" not in row
               for row in result["components"])
    registry.register_provider("coherent", [cap("coherent", "render_images")])
    assert "coherent.other" not in ids(index.search("提取正文和页面"))


def test_explicit_output_format_must_be_supported_by_named_tool():
    from capabilities.component_index import _task_intent, _tool_task_fit
    from capabilities.component_index import _semantic_features
    intent = _task_intent("导出PPT为PDF")
    wrong = _tool_task_fit(intent, _semantic_features("Export PPT slide as image"),
                           _semantic_features("Avoid PDF intermediate conversion"))
    correct = _tool_task_fit(intent, _semantic_features("Convert to PDF"),
                             _semantic_features("Supports PPT documents"))
    assert wrong == 0.0
    assert correct > 0.7


