import json
from pathlib import Path

import pytest

from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import ComponentIndex, SEARCH_FIELD_WEIGHTS
from capabilities.discovery_manifest import (
    load_discovery_manifests,
    parse_discovery_manifest,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def valid_payload(provider_id="demo", components=None):
    return {
        "schema_version": 1,
        "manifest_version": 1,
        "provider_id": provider_id,
        "components": components or [
            {
                "id": "documents",
                "title": "Demo documents",
                "description": "Read and edit demo documents.",
                "aliases": ["document", "report", "文档"],
                "capability_prefixes": ["read_document_", "write_document_"],
                "use_cases": ["Read reports", "Edit document content"],
                "examples": ["Read a report and extract its sections"],
                "tags": ["document", "report"],
                "default": False,
            },
            {
                "id": "other",
                "title": "Other demo capabilities",
                "description": "Remaining capabilities from this Provider.",
                "aliases": ["demo"],
                "capability_prefixes": [],
                "use_cases": [],
                "examples": [],
                "tags": [],
                "default": True,
            },
        ],
    }


def write_manifest(directory: Path, provider_id="demo", payload=None):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{provider_id}.json"
    path.write_text(
        json.dumps(payload or valid_payload(provider_id), ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def make_cap(provider, suffix, *, title=None, description="A capability description", tags=()):
    return CapabilityDescriptor(
        id=f"{provider}.{suffix}",
        provider_id=provider,
        remote_name=suffix,
        title=title or suffix.replace("_", " ").title(),
        description=description,
        input_schema={"type": "object"},
        tags=tuple(tags),
    )


def make_registry():
    registry = CapabilityRegistry()
    registry.register_provider("demo", [
        make_cap("demo", "read_document_text", title="Read Document Text"),
        make_cap("demo", "write_document_text", title="Write Document Text"),
        make_cap(
            "demo", "spectral_analysis", title="Mass Spectrometry Analysis",
            description="Analyze mass spectra for spectroscopy research",
            tags=("spectroscopy", "mass-spectrometry"),
        ),
    ])
    return registry


def test_repository_manifests_are_valid_and_cover_existing_curated_groups():
    directory = PROJECT_ROOT / "discovery_manifests"
    catalog = load_discovery_manifests(directory)

    assert not catalog.errors
    assert len(catalog.manifests) == 13
    assert sum(len(item.components) for item in catalog.manifests.values()) == 28
    assert set(catalog.manifests) == {
        "office", "core", "runtime", "skill-library", "drawio-official-mcp",
        "browser", "computer", "pdf", "markitdown", "windows-management",
        "winget", "software-migration", "qmd",
    }
    assert sum(item.default for item in catalog.manifests["office"].components) == 1


def test_parse_manifest_requires_filename_to_match_provider_id(tmp_path):
    path = tmp_path / "another-name.json"
    path.write_text(json.dumps(valid_payload("demo")), encoding="utf-8")

    with pytest.raises(ValueError, match="filename must match provider_id"):
        parse_discovery_manifest(path)


@pytest.mark.parametrize(
    "update, message",
    [
        ({"unknown": True}, "Unknown discovery manifest fields"),
        ({"schema_version": 2}, "Unsupported discovery manifest schema_version"),
        ({"manifest_version": True}, "positive integer"),
        ({"provider_id": "Bad Provider"}, "Invalid provider_id"),
    ],
)
def test_parse_manifest_rejects_invalid_top_level_fields(tmp_path, update, message):
    payload = valid_payload()
    payload.update(update)
    path = write_manifest(tmp_path, payload=payload)

    with pytest.raises(ValueError, match=message):
        parse_discovery_manifest(path)


def test_parse_manifest_rejects_duplicate_component_ids(tmp_path):
    payload = valid_payload()
    payload["components"][1]["id"] = "documents"
    path = write_manifest(tmp_path, payload=payload)

    with pytest.raises(ValueError, match="Duplicate component id"):
        parse_discovery_manifest(path)


def test_parse_manifest_rejects_duplicate_prefixes_and_multiple_defaults(tmp_path):
    payload = valid_payload()
    payload["components"][1]["capability_prefixes"] = ["read_document_"]
    path = write_manifest(tmp_path, payload=payload)

    with pytest.raises(ValueError, match="Duplicate capability prefix"):
        parse_discovery_manifest(path)

    payload = valid_payload()
    payload["components"][0]["default"] = True
    path = write_manifest(tmp_path, payload=payload)
    with pytest.raises(ValueError, match="at most one default"):
        parse_discovery_manifest(path)


def test_component_requires_prefix_or_default(tmp_path):
    payload = valid_payload()
    payload["components"] = [{
        "id": "empty", "title": "Empty", "description": "No routing match",
        "aliases": [], "capability_prefixes": [], "default": False,
    }]
    path = write_manifest(tmp_path, payload=payload)

    with pytest.raises(ValueError, match="capability_prefixes or default=true"):
        parse_discovery_manifest(path)


def test_invalid_optional_manifest_falls_back_without_blocking_provider(tmp_path):
    path = tmp_path / "demo.json"
    payload = valid_payload()
    payload["unexpected"] = "ignored only after validation"
    path.write_text(json.dumps(payload), encoding="utf-8")

    index = ComponentIndex(make_registry(), manifest_dir=tmp_path)
    result = index.search("spectroscopy")

    assert {row["component_id"] for row in result["components"]} == {"demo.other"}
    assert any("Unknown discovery manifest fields" in item for item in index.manifest_errors)


def test_manifest_change_reloads_without_registry_revision_change(tmp_path):
    registry = make_registry()
    index = ComponentIndex(registry, manifest_dir=tmp_path)

    before = index.search("spectroscopy")
    assert {row["component_id"] for row in before["components"]} == {"demo.other"}
    revision = before["registry_revision"]

    payload = valid_payload("demo", components=[
        {
            "id": "spectroscopy",
            "title": "Spectroscopy analysis",
            "description": "Analyze mass spectra and spectroscopy results.",
            "aliases": ["spectroscopy", "mass spectra"],
            "capability_prefixes": ["spectral_"],
            "use_cases": ["Analyze spectral measurements"],
            "examples": ["Run mass spectrometry analysis"],
            "tags": ["spectroscopy", "mass-spectrometry"],
            "default": False,
        }
    ])
    write_manifest(tmp_path, "demo", payload)

    after = index.search("spectroscopy")
    assert after["registry_revision"] > revision
    assert after["provider_registry_revision"] == before["provider_registry_revision"] == registry.revision
    assert {row["component_id"] for row in after["components"]} == {"demo.spectroscopy"}


def test_partial_manifest_keeps_unmatched_capabilities_in_generated_component(tmp_path):
    payload = valid_payload("demo", components=[
        {
            "id": "documents",
            "title": "Demo documents",
            "description": "Read demo documents.",
            "aliases": ["document"],
            "capability_prefixes": ["read_document_", "write_document_"],
            "use_cases": ["Read document content"],
            "examples": ["Read a document"],
            "tags": ["document"],
            "default": False,
        }
    ])
    write_manifest(tmp_path, "demo", payload)
    index = ComponentIndex(make_registry(), manifest_dir=tmp_path)

    document = index.search("document")
    spectroscopy = index.search("spectroscopy")

    assert "demo.documents" in {row["component_id"] for row in document["components"]}
    assert "demo.other" in {row["component_id"] for row in spectroscopy["components"]}
    assert index.expand("demo.other")["total_count"] == 1


def test_generated_component_uses_registered_titles_descriptions_and_tags():
    registry = CapabilityRegistry()
    registry.register_provider("laboratory-tools", [
        make_cap(
            "laboratory-tools", "spectral_analysis",
            title="Mass Spectrometry Analysis",
            description="Analyze mass spectra for spectroscopy research",
            tags=("spectroscopy", "mass-spectrometry"),
        )
    ])
    index = ComponentIndex(registry, manifest_dir=PROJECT_ROOT / "missing-discovery-manifests")

    result = index.search("spectroscopy")
    component = result["components"][0]

    assert component["component_id"] == "laboratory-tools.other"
    assert "Analyze mass spectra" in component["use_cases"][0]
    assert "Mass Spectrometry Analysis" in component["examples"]
    assert "spectroscopy" in component["tags"]
    document = index._search_documents["laboratory-tools.other"]
    assert "spectroscopy" in document["capability_descriptions"][0]
    assert "mass spectrometry analysis" in document["capability_titles"][0]


def test_search_documents_keep_weighted_fields_separate(tmp_path):
    write_manifest(tmp_path, "demo")
    index = ComponentIndex(make_registry(), manifest_dir=tmp_path)
    index.search("document")
    document = index._search_documents["demo.documents"]

    assert set(document) == set(SEARCH_FIELD_WEIGHTS)
    assert "demo documents" in document["title"]
    assert "document" in document["aliases"]
    assert document["use_cases"]
    assert document["examples"]
    assert document["capability_titles"]
    assert all(isinstance(value, tuple) for value in document.values())


def test_component_index_uses_configured_manifest_directory(tmp_path, monkeypatch):
    write_manifest(tmp_path, "demo")
    monkeypatch.setenv("PLA_DISCOVERY_MANIFEST_DIR", str(tmp_path))

    index = ComponentIndex(make_registry())
    result = index.search("document")

    assert "demo.documents" in {
        row["component_id"] for row in result["components"]
    }


def test_desktop_package_bundles_manifests_and_passes_runtime_directory():
    build = (
        PROJECT_ROOT / "desktop" / "packaging" / "build.ps1"
    ).read_text(encoding="utf-8")
    manager = (
        PROJECT_ROOT / "src" / "desktop_runtime" / "manager.py"
    ).read_text(encoding="utf-8")

    assert '$discoverySource = Join-Path $projectRoot "discovery_manifests"' in build
    assert 'provider-assets\\discovery_manifests' in build
    assert 'Copy-Item -LiteralPath $manifestFile.FullName' in build
    assert (
        'PLA_DISCOVERY_MANIFEST_DIR=str(self.resources / "provider-assets" / "discovery_manifests")'
        in manager
    )
