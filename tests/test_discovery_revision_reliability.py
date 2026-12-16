"""P25: discovery revision stability, fresh initial expansion and strict paging."""
import asyncio
from dataclasses import replace

import pytest

from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.component_index import ComponentIndex
from capabilities.capability_broker import CapabilityBroker
from capabilities.core_capabilities import register_core_transaction_capabilities
from mcp_runtime.mcp_client_manager import MCPClientManager
from runtime.event_runtime import EventStore
from runtime.failure_diagnostics import exception_diagnostic, failure_projection
from transactions.transaction_runtime import ActionTransactionStore


def cap(provider, suffix, **kwargs):
    return CapabilityDescriptor(
        id=f"{provider}.{suffix}", provider_id=provider, remote_name=suffix,
        title=suffix, description="Discovery fixture",
        input_schema={"type": "object"}, **kwargs,
    )


def fixture():
    registry = CapabilityRegistry()
    registry.register_provider("demo", [cap("demo", "first"), cap("demo", "second")])
    return registry, ComponentIndex(registry)


def test_identical_catalog_refresh_preserves_revision_and_paging():
    registry, index = fixture()
    page = index.expand("demo.other", limit=1)
    registry.register_provider("demo", [cap("demo", "second"), cap("demo", "first")])
    assert registry.revision == page["registry_revision"]
    next_page = index.expand("demo.other", limit=1, offset=page["next_offset"],
                             expected_revision=page["registry_revision"])
    assert next_page["capabilities"][0]["id"] != page["capabilities"][0]["id"]
    assert "revision_rebased" not in next_page


@pytest.mark.parametrize("change", [
    {"description": "new content"},
    {"input_schema": {"type": "object", "properties": {"flag": {"const": 1}}}},
    {"requires_confirmation": True},
    {"enabled": False},
])
def test_real_descriptor_changes_increment_revision(change):
    registry = CapabilityRegistry()
    original = replace(cap("demo", "first"), input_schema={
        "type": "object", "properties": {"flag": {"const": True}}
    })
    registry.register_provider("demo", [original])
    revision = registry.revision
    registry.register_provider("demo", [replace(original, **change)])
    assert registry.revision == revision + 1
    for key, expected in change.items():
        assert registry.describe("demo.first")[key] == expected


def test_provider_availability_change_increments_revision():
    registry, _ = fixture()
    revision = registry.revision
    registry.register_provider("demo", [cap("demo", "first"), cap("demo", "second")], enabled=False)
    assert registry.revision == revision + 1
    assert not registry.describe("demo.first")["available"]


def test_initial_expansion_rebases_for_unrelated_registration():
    registry, index = fixture()
    search = index.search("")
    registry.register_provider("other", [cap("other", "third")])
    page = index.expand("demo.other", limit=1, expected_revision=search["registry_revision"])
    assert page["revision_rebased"] is True
    assert page["requested_registry_revision"] == search["registry_revision"]
    assert page["registry_revision"] == registry.revision
    next_page = index.expand("demo.other", limit=1, offset=page["next_offset"],
                             expected_revision=page["registry_revision"])
    assert next_page["capabilities"][0]["id"] != page["capabilities"][0]["id"]
    assert "revision_rebased" not in next_page


def test_initial_expansion_uses_new_members_and_never_mixes_old_page():
    registry, index = fixture()
    old = index.expand("demo.other", limit=1)
    registry.register_provider("demo", [cap("demo", "second"), cap("demo", "third")])
    with pytest.raises(ValueError, match="registry changed"):
        index.expand("demo.other", offset=old["next_offset"], limit=1,
                     expected_revision=old["registry_revision"])
    new = index.expand("demo.other", expected_revision=old["registry_revision"])
    assert new["revision_rebased"] is True
    assert {x["id"] for x in new["capabilities"]} == {"demo.second", "demo.third"}


@pytest.mark.parametrize("remove", [False, True])
def test_initial_expansion_does_not_resurrect_unavailable_component(remove):
    registry, index = fixture()
    old = index.search("")
    if remove:
        registry.remove_provider("demo")
    else:
        registry.set_provider_enabled("demo", False)
    with pytest.raises(ValueError, match="registry changed"):
        index.expand("demo.other", expected_revision=old["registry_revision"])
    if not remove:
        new = index.expand("demo.other", include_unavailable=True, expected_revision=old["registry_revision"])
        assert new["revision_rebased"] is True
        assert not new["component"]["available"]
        assert all(not row["available"] for row in new["capabilities"])


def test_broker_expansion_rebases_and_retains_paging_conflict_telemetry():
    registry, _ = fixture()
    events = EventStore()
    broker = CapabilityBroker(registry, MCPClientManager(registry), event_store=events)
    tx = ActionTransactionStore()
    try:
        register_core_transaction_capabilities(registry, broker, tx, event_store=events)
        first = asyncio.run(broker.invoke("core.component_search", {"query": "", "limit": 100}))
        revision = first["data"]["registry_revision"]
        registry.register_provider("other", [cap("other", "third")])
        result = asyncio.run(broker.invoke("core.component_expand", {
            "component_id": "demo.other", "expected_revision": revision, "limit": 1,
        }))
        assert result["status"] == "completed"
        assert result["data"]["revision_rebased"] is True
        with pytest.raises(ValueError, match="registry changed"):
            asyncio.run(broker.invoke("core.component_expand", {
                "component_id": "demo.other", "expected_revision": revision, "offset": 1,
            }))
        failed = events.query(event_types=["capability.failed"])["events"]
        assert len(failed) == 1
        assert failed[0]["payload"]["failure_detail"] == "discovery_revision_conflict"
    finally:
        events.close()
        tx.close()


@pytest.mark.parametrize("message,detail", [
    ("Component registry changed; repeat discovery before paging", "discovery_revision_conflict"),
    ("Component registry changed; repeat discovery before expanding", "discovery_revision_conflict"),
    ("Skill catalog changed or unavailable; repeat discovery", "skill_catalog_revision_conflict"),
])
def test_discovery_conflicts_have_fixed_public_diagnostics(message, detail):
    expected = {"failure_class": "validation_error", "failure_detail": detail}
    assert exception_diagnostic(ValueError(message)) == expected
    assert failure_projection({**expected, "message": "PRIVATE"}) == expected
