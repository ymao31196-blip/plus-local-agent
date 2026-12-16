"""P27: compact, purpose-first discovery with dynamic, provider-neutral recall."""
import asyncio
import json
from dataclasses import replace

import pytest

from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import (
    ComponentIndex, MAX_GENERATED_CASE_CHARS, MAX_PREVIEW_DESCRIPTION_CHARS,
    MAX_PREVIEW_TITLE_CHARS, _semantic_features,
)


def cap(provider, suffix, title, description, tags=(), enabled=True):
    return CapabilityDescriptor(
        id=f"{provider}.{suffix}", provider_id=provider, remote_name=suffix,
        title=title, description=description, tags=tuple(tags), enabled=enabled,
        input_schema={"type": "object"}, output_schema={"type": "object"},
    )


def guide():
    return (
        "Search a knowledge base with one or more typed subqueries."
        "\n\n## Query modes\nBM25 keyword search and semantic retrieval.\n"
        "\n## Usage examples\n"
        + "event query failure telemetry; database error logs; audit failures. " * 30
        + "\n\n```json\n{\"example\": \"fencedonlymarker\"}\n```\n"
        + "| example | tableonlymarker |\n"
    )


def fixture(tmp_path):
    registry = CapabilityRegistry()
    registry.register_provider("search-pilot", [
        cap("search-pilot", "get", "Get Document", "Retrieve a document by path."),
        cap("search-pilot", "query", "Query", guide()),
        cap("search-pilot", "status", "Index Status", "Read the index health and document count."),
    ])
    registry.register_provider("audit-provider", [
        cap("audit-provider", "event_query", "Query Runtime Events",
            "Read append-only runtime events with fixed failure telemetry.", ("audit", "event", "logs")),
        cap("audit-provider", "gate_status", "Gate Status", "Read gate status."),
    ])
    return registry, ComponentIndex(registry, manifest_dir=tmp_path)


def test_long_manual_does_not_dominate_discovery_or_summary(tmp_path):
    registry, index = fixture(tmp_path)
    result = index.search("event query failure telemetry")
    assert result["components"][0]["component_id"] == "audit-provider.other"
    search = index.expand("search-pilot.other")["component"]
    assert search["metadata_source"] == "generated"
    assert max(map(len, search["use_cases"])) <= MAX_GENERATED_CASE_CHARS
    assert "Usage examples" not in json.dumps(search)
    assert "failure telemetry" not in json.dumps(search)
    doc = index._search_documents["search-pilot.other"]
    assert doc["use_cases"] == doc["examples"] == doc["tags"] == ()
    assert "search a knowledge base" in " ".join(doc["capability_descriptions"])
    assert "failure telemetry" not in " ".join(doc["capability_descriptions"])
    assert index.search("search knowledge base")["components"][0]["component_id"] == "search-pilot.other"
    assert index.search("查阅运行时事件日志")["components"][0]["component_id"] == "audit-provider.other"
    assert registry.describe("search-pilot.query")["description"] == guide()


def test_runtime_noun_is_not_a_run_action():
    assert "object:runtime" in _semantic_features("查阅运行时事件")
    assert "action:run" not in _semantic_features("查阅运行时事件")
    assert "action:run" in _semantic_features("运行脚本并检查运行时事件")


def test_expand_returns_bounded_preview_and_describe_is_lossless(tmp_path):
    registry, index = fixture(tmp_path)
    expanded = index.expand("search-pilot.other")
    tool = next(row for row in expanded["capabilities"] if row["id"] == "search-pilot.query")
    assert tool["description"] == "Search a knowledge base with one or more typed subqueries."
    assert tool["description_truncated"] is True
    assert len(tool["description"]) <= MAX_PREVIEW_DESCRIPTION_CHARS
    assert "input_schema" not in tool
    detail = registry.describe("search-pilot.query")
    assert detail["description"] == guide()
    assert detail["input_schema"] == {"type": "object"}
    short = next(row for row in expanded["capabilities"] if row["id"] == "search-pilot.get")
    assert "description_truncated" not in short


def test_detail_only_recall_is_explicit_and_never_above_primary(tmp_path):
    registry, index = fixture(tmp_path)
    result = index.search("BM25")
    assert result["components"][0]["component_id"] == "search-pilot.other"
    assert result["components"][0]["matched_fields"] == ["description_detail_fallback"]
    expanded = index.expand("search-pilot.other", query="BM25")
    assert expanded["capabilities"][0]["id"] == "search-pilot.query"
    assert expanded["capabilities"][0]["matched_fields"] == ["description_detail_fallback"]
    registry.register_provider("specialized", [
        cap("specialized", "bm25", "BM25", "Run BM25 retrieval."),
    ])
    found = index.search("BM25")["components"]
    assert found[0]["component_id"] == "specialized.other"
    assert not any(row["component_id"] == "search-pilot.other" for row in found)


@pytest.mark.parametrize("query", ["fencedonlymarker", "tableonlymarker"])
def test_code_and_table_examples_are_not_discovery_evidence(tmp_path, query):
    _, index = fixture(tmp_path)
    assert index.search(query)["match_count"] == 0
    assert not index.expand("search-pilot.other", query=query)["capabilities"]


def test_dynamic_provider_and_tool_name_without_curated_manifest(tmp_path):
    registry = CapabilityRegistry()
    index = ComponentIndex(registry, manifest_dir=tmp_path)
    assert not index.search("mass spectrometry")["components"]
    generic = cap("new-lab", "mass_spectrometry", "Analyze", "Process instrument readings.")
    registry.register_provider("new-lab", [generic])
    result = index.search("mass spectrometry")
    assert result["components"][0]["component_id"] == "new-lab.other"
    assert result["components"][0]["identity_fit"] == 1
    assert index.expand("new-lab.other", query="mass spectrometry")["capabilities"][0]["id"] == generic.id
    registry.register_provider("new-lab", [generic, cap("new-lab", "raman_spectrum", "Analyze spectrum", "Estimate Raman peaks.")])
    assert index.search("raman")["components"][0]["component_id"] == "new-lab.other"
    assert index.expand("new-lab.other", query="raman")["capabilities"][0]["id"] == "new-lab.raman_spectrum"
    registry.register_provider("new-lab", [cap("new-lab", "microscopy", "Microscopy", "Process microscopy images.")])
    assert not index.search("mass spectrometry")["components"]
    assert index.search("microscopy")["components"][0]["component_id"] == "new-lab.other"


def test_long_unbroken_metadata_and_duplicate_preview_are_bounded(tmp_path):
    registry = CapabilityRegistry()
    long_title = "Analyzer " + "x" * 5000
    long_description = "Analyze instrument readings " + "z" * 9000
    registry.register_provider("huge-pilot", [
        cap("huge-pilot", f"mode_{i}", long_title, long_description) for i in range(12)
    ])
    index = ComponentIndex(registry, manifest_dir=tmp_path)
    page = index.search("")["components"][0]
    assert len(page["use_cases"]) == len(page["examples"]) == 1
    assert len(page["use_cases"][0]) <= MAX_GENERATED_CASE_CHARS
    expanded = index.expand("huge-pilot.other", limit=3)
    assert expanded["total_count"] == 12 and expanded["next_offset"] == 3
    for row in expanded["capabilities"]:
        assert len(row["description"]) <= MAX_PREVIEW_DESCRIPTION_CHARS
        assert len(row["title"]) <= MAX_PREVIEW_TITLE_CHARS
        assert row["description_truncated"] and row["title_truncated"]
    assert registry.describe("huge-pilot.mode_0")["description"] == long_description


def test_disabled_tool_metadata_does_not_leak_into_active_discovery(tmp_path):
    registry = CapabilityRegistry()
    live = cap("mixed", "inspect_data", "Inspect data", "Inspect measurements.")
    disabled = cap("mixed", "neutron_reflectometry", "Neutron reflectometry", "Analyze neutron reflectometry.", enabled=False)
    registry.register_provider("mixed", [live, disabled])
    index = ComponentIndex(registry, manifest_dir=tmp_path)
    assert not index.search("neutron reflectometry")["components"]
    full = index.search("neutron reflectometry", include_unavailable=True)
    assert full["components"][0]["component_id"] == "mixed.other"
    assert any("neutron" in text.lower() for text in full["components"][0]["use_cases"])
    active = index.expand("mixed.other")
    assert active["total_count"] == 1
    assert not any("neutron" in text.lower() for text in active["component"]["use_cases"])
    assert index.expand("mixed.other", query="neutron reflectometry")["total_count"] == 0
    assert index.expand("mixed.other", query="neutron_reflectometry")["total_count"] == 0
    assert index.search("neutron_reflectometry")["match_count"] == 0
    assert index.expand("mixed.other", query="neutron_reflectometry", include_unavailable=True)["total_count"] == 1
    registry.register_provider("mixed", [live, replace(disabled, enabled=True)])
    assert index.search("neutron reflectometry")["components"][0]["component_id"] == "mixed.other"


def test_purpose_only_unknown_domain_recalls_single_tool(tmp_path):
    registry = CapabilityRegistry()
    registry.register_provider("lab", [cap("lab", "analyze", "Analyze", "Evaluate magnetostriction measurements.")])
    index = ComponentIndex(registry, manifest_dir=tmp_path)
    assert index.search("magnetostriction")["components"][0]["component_id"] == "lab.other"
    assert index.expand("lab.other", query="magnetostriction")["capabilities"][0]["id"] == "lab.analyze"


def test_skill_discovery_rejects_invalid_request_before_provider_io(tmp_path, monkeypatch):
    from capabilities.skill_discovery import SkillDiscovery
    registry, index = fixture(tmp_path)
    discovery = SkillDiscovery(registry, None, index)
    async def forbidden(*args, **kwargs):
        raise AssertionError("invalid discovery must not contact Skill provider")
    monkeypatch.setattr(discovery, "_catalog", forbidden)
    with pytest.raises(ValueError, match="4096"):
        asyncio.run(discovery.search("x" * 4097))
    with pytest.raises(ValueError, match="limit"):
        asyncio.run(discovery.search("read", limit=101))


def test_query_bound_applies_to_search_and_expand(tmp_path):
    _, index = fixture(tmp_path)
    for call in (lambda: index.search("a"*4097), lambda: index.expand("search-pilot.other", query="a"*4097)):
        with pytest.raises(ValueError, match="4096"):
            call()
