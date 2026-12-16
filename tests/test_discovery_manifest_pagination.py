"""P26: manifest-based discovery pagination uses the actual captured catalog."""
import asyncio
import json
import os
from dataclasses import replace

import pytest

from capabilities import discovery_manifest
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import ComponentIndex
from capabilities.skill_discovery import SkillDiscovery


def cap(provider, name):
    return CapabilityDescriptor(
        id=f"{provider}.{name}", provider_id=provider, remote_name=name,
        title=name, description="fixture tool", input_schema={"type": "object"},
    )


def manifest(directory, *, provider="demo", title="Team A", split=False):
    if split:
        components = [
            {"id": "group", "title": title, "description": "Group tools", "capability_prefixes": ["a"]},
            {"id": "other", "title": "Other", "description": "Other tools", "default": True},
        ]
    else:
        components = [{"id": "group" if provider == "demo" else "library",
                       "title": title, "description": "Group tools", "default": True}]
    payload = {"schema_version": 1, "manifest_version": 1, "provider_id": provider, "components": components}
    p = directory / f"{provider}.json"
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p


def fixture(directory):
    registry = CapabilityRegistry()
    registry.register_provider("demo", [cap("demo", "a"), cap("demo", "b")])
    registry.register_provider("unrelated", [cap("unrelated", "x")])
    manifest(directory)
    return registry, ComponentIndex(registry, manifest_dir=directory)


def test_same_size_same_mtime_change_invalidates_search_and_expansion(tmp_path):
    registry, index = fixture(tmp_path)
    search = index.search("", limit=1)
    expand = index.expand("demo.group", limit=1)
    version = search["registry_revision"]
    assert search["next_offset"] == expand["next_offset"] == 1
    path = tmp_path / "demo.json"
    stat = path.stat()
    manifest(tmp_path, title="Team B")
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size
    assert path.stat().st_mtime_ns == stat.st_mtime_ns
    with pytest.raises(ValueError, match="registry changed"):
        index.search("", limit=1, offset=1, expected_revision=version)
    with pytest.raises(ValueError, match="registry changed"):
        index.expand("demo.group", limit=1, offset=1, expected_revision=version)
    fresh = index.expand("demo.group", limit=1, expected_revision=version)
    assert fresh["revision_rebased"] is True
    assert fresh["component"]["title"] == "Team B"
    assert fresh["registry_revision"] > version
    assert fresh["provider_registry_revision"] == registry.revision == search["provider_registry_revision"]
    second = index.expand("demo.group", limit=1, offset=1, expected_revision=fresh["registry_revision"])
    assert second["capabilities"][0]["id"] != fresh["capabilities"][0]["id"]


def test_identical_rewrite_preserves_generation_and_later_provider_change_advances(tmp_path):
    registry, index = fixture(tmp_path)
    original = index.search("")
    manifest(tmp_path)
    assert index.revision == original["registry_revision"]
    manifest(tmp_path, title="Team B")
    changed = index.search("")
    assert changed["registry_revision"] > original["registry_revision"]
    registry.register_provider("unrelated", [cap("unrelated", "y")])
    newer = index.search("")
    assert newer["registry_revision"] > changed["registry_revision"]
    assert newer["provider_registry_revision"] == registry.revision


def test_manifest_regroup_and_removal_never_reuse_old_tokens(tmp_path):
    registry, index = fixture(tmp_path)
    old = index.expand("demo.group", limit=1)
    manifest(tmp_path, split=True)
    with pytest.raises(ValueError, match="registry changed"):
        index.expand("demo.group", offset=1, expected_revision=old["registry_revision"])
    fresh = index.expand("demo.group", expected_revision=old["registry_revision"])
    assert fresh["revision_rebased"] is True
    assert [x["id"] for x in fresh["capabilities"]] == ["demo.a"]
    assert [x["id"] for x in index.expand("demo.other")["capabilities"]] == ["demo.b"]
    (tmp_path / "demo.json").unlink()
    with pytest.raises(ValueError, match="registry changed"):
        index.expand("demo.group", expected_revision=fresh["registry_revision"])
    final = index.expand("demo.other")
    assert {x["id"] for x in final["capabilities"]} == {"demo.a", "demo.b"}
    assert final["registry_revision"] > fresh["registry_revision"]
    assert final["provider_registry_revision"] == registry.revision


def test_catalog_signature_corresponds_to_bytes_parsed_even_if_file_replaced(tmp_path, monkeypatch):
    registry, index = fixture(tmp_path)
    original = discovery_manifest._parse_manifest_bytes
    changed = False
    def replace_before_parse(path, raw):
        nonlocal changed
        if not changed:
            changed = True
            manifest(tmp_path, title="Team B")
        return original(path, raw)
    monkeypatch.setattr(discovery_manifest, "_parse_manifest_bytes", replace_before_parse)
    first = index.search("")
    titles = {row["component_id"]: row["title"] for row in first["components"]}
    assert titles["demo.group"] == "Team A"
    second = index.search("")
    titles = {row["component_id"]: row["title"] for row in second["components"]}
    assert titles["demo.group"] == "Team B"
    assert second["registry_revision"] > first["registry_revision"]
    assert first["provider_registry_revision"] == second["provider_registry_revision"] == registry.revision


def test_skill_expansion_rechecks_manifest_after_await(tmp_path, monkeypatch):
    registry = CapabilityRegistry()
    registry.register_provider("skill-library", [cap("skill-library", "load"), cap("skill-library", "metadata")])
    manifest(tmp_path, provider="skill-library")
    index = ComponentIndex(registry, manifest_dir=tmp_path)
    discovery = SkillDiscovery(registry, None, index)
    version = index.revision
    async def catalog(_query, _limit):
        manifest(tmp_path, provider="skill-library", title="Team B")
        await asyncio.sleep(0)
        return {"status": "ready", "skills": []}
    monkeypatch.setattr(discovery, "_catalog", catalog)
    with pytest.raises(ValueError, match="registry changed"):
        asyncio.run(discovery.expand("skill-library.library", expected_revision=version))
    assert index.revision > version
    assert index.expand("skill-library.library")["provider_registry_revision"] == registry.revision
