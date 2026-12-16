"""Exercise the exact minimal provider policy staging used by build.ps1."""
import asyncio
from pathlib import Path
import shutil
import sys

import pytest

from desktop.packaging.stage_provider_policy import POLICY_FILES, stage_policy
from desktop.verification.office_policy_mcp import exercise_office_policy


@pytest.mark.skipif(sys.platform != "win32", reason="Office Enhancement imports winreg")
def test_staged_office_mcp_business_and_root_policy(tmp_path):
    project = Path(__file__).resolve().parents[1]
    resources = tmp_path / "resources"
    policy = stage_policy(project, resources)
    assert {p.relative_to(policy).as_posix() for p in policy.rglob("*.py")} == set(POLICY_FILES)
    providers = resources / "provider-assets" / "providers"
    providers.mkdir()
    for name in ("office_server.py", "office_enhancement_server.py", "office_batch_recovery.py"):
        shutil.copyfile(project / "providers" / name, providers / name)
    outcome = asyncio.run(exercise_office_policy(resources))
    assert outcome["status"] == "PASS"


@pytest.mark.skipif(sys.platform != "win32", reason="Office Enhancement imports winreg")
def test_staged_office_code_mode_real_broker(tmp_path, monkeypatch):
    import json
    import zipfile
    from uuid import uuid4
    from fastmcp.client.transports import StdioTransport
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.capability_registry import CapabilityRegistry
    from capabilities.capability_batch import batch_descriptor, register_batch_handler
    from capabilities.native_capabilities import native_core_descriptors, register_native_core_handlers
    from mcp_runtime.mcp_client_manager import MCPClientManager
    from runtime.task_store import TaskStore
    from tooling import local_tools
    project = Path(__file__).resolve().parents[1]
    resources, root = tmp_path / "resources", tmp_path / "workspace"
    root.mkdir()
    stage_policy(project, resources)
    assets = resources / "provider-assets"
    providers = assets / "providers"
    providers.mkdir()
    for name in ("office_enhancement_server.py", "office_batch_recovery.py"):
        shutil.copyfile(project / "providers" / name, providers / name)
    cfg = tmp_path / "workspaces.yaml"
    cfg.write_text("version: 1\nroots: {}\n", encoding="utf-8")
    env = {"PLA_DESKTOP_RUNTIME":"1", "PLA_INSTALL_RESOURCES":str(resources), "AGENT_PLA_ROOT":str(resources),
           "AGENT_WORKSPACE":str(root), "AGENT_WORKSPACES_CONFIG":str(cfg), "PLA_DATA_ROOT":str(tmp_path)}
    with zipfile.ZipFile(root / "input.pptx", "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("ppt/slides/slide1.xml", '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:sp><a:t>OFFICE_CODE_MODE_OK</a:t></p:sp></p:sld>')
    monkeypatch.setattr(local_tools, "WORKSPACE", root.resolve())
    policy = json.loads((project / "provider_manifests/office.json").read_text(encoding="utf-8"))
    store = TaskStore(db_path=tmp_path / "code-mode.sqlite3")
    async def scenario():
        registry = CapabilityRegistry()
        manager = MCPClientManager(registry, discovery_timeout=20, invoke_timeout=20)
        manager.add_provider("office", StdioTransport(command=sys.executable, args=[str(providers / "office_enhancement_server.py")], cwd=str(assets), env=env),
                             tool_overrides=policy["tool_overrides"], tool_allowlist=["pptx_inspect"], routing_authority=policy["routing_authority"])
        await manager.discover_provider("office")
        assert registry.describe("office.pptx_inspect")["available"]
        registry.register_provider("core", [*native_core_descriptors(receipts=True), batch_descriptor()])
        broker = CapabilityBroker(registry, manager)
        register_native_core_handlers(broker, lambda: store)
        register_batch_handler(registry, broker, lambda: store)
        receipt = uuid4().hex
        result = await broker.invoke("core.capability_batch", {"receipt_id":uuid4().hex, "steps":[
            {"id":"inspect","capability_id":"office.pptx_inspect","arguments":{"root":"workspace","input_path":"input.pptx"},"select":{}},
            {"id":"write","capability_id":"core.write_text","arguments":{"path":"office-result.txt","receipt_id":receipt},
             "when_status":{"step":"inspect","equals":"completed"},
             "bindings":[{"argument":"content","from":{"step":"inspect","path":["data","slides",0,"text_preview"]}}],"select":{}},
            {"id":"verify","capability_id":"core.read_text","arguments":{"path":"office-result.txt","line_numbers":False},"select":{"text":["data","content"]}}
        ]})
        assert not result["is_error"] and result["data"]["status"] == "completed", result
        assert result["data"]["steps"][2]["result"]["text"] == "OFFICE_CODE_MODE_OK", result
        assert store.get(receipt)["status"] == "completed"
        print("OFFICE_CODE_MODE_EVIDENCE", json.dumps({"composition_receipt_id": result["data"]["composition_receipt_id"], "child_receipt_id":receipt, "text":"OFFICE_CODE_MODE_OK"}))
        await manager.close_all_persistent_sessions()
    try:
        asyncio.run(scenario())
    finally:
        store.close()
