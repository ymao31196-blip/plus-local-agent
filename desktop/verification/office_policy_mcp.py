"""Actual Office MCP calls using only staged provider assets and an isolated root."""
import base64
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import zipfile

from fastmcp import Client
from fastmcp.client.transports import StdioTransport
from mcp.types import ImageContent

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9GB5AAAAAASUVORK5CYII=")


async def exercise_office_policy(resources: Path):
    assets = resources / "provider-assets"
    with tempfile.TemporaryDirectory(prefix="pla-office-policy-") as temp:
        data = Path(temp)
        workspace = data / "workspace"
        workspace.mkdir()
        cfg = data / "workspaces.yaml"
        cfg.write_text("version: 1\nroots: {}\n", encoding="utf-8")
        env = {"PLA_DESKTOP_RUNTIME": "1", "PLA_INSTALL_RESOURCES": str(resources),
               "AGENT_PLA_ROOT": str(resources), "AGENT_WORKSPACE": str(workspace),
               "AGENT_WORKSPACES_CONFIG": str(cfg), "PLA_DATA_ROOT": str(data)}
        (workspace / "preview.png").write_bytes(PNG)
        out = data / "outside.png"
        out.write_bytes(PNG)
        deck = workspace / "fixture.pptx"
        with zipfile.ZipFile(deck, "w") as z:
            z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            z.writestr("ppt/slides/slide1.xml", '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:sp><a:t>PLA_OFFICE_POLICY_OK</a:t></p:sp></p:sld>')
        before = hashlib.sha256(deck.read_bytes()).hexdigest()
        def client(filename):
            return Client(StdioTransport(command=sys.executable, args=[str(assets / "providers" / filename)],
                                         cwd=str(assets), env=env), timeout=20)
        async with client("office_enhancement_server.py") as c:
            assert "pptx_inspect" in {t.name for t in await c.list_tools()}
            result = await c.call_tool("pptx_inspect", {"root": "workspace", "input_path": "fixture.pptx"})
            assert not result.is_error and result.data["slide_count"] == 1, result
            assert result.data["slides"][0]["text_preview"] == "PLA_OFFICE_POLICY_OK"
            denied = await c.call_tool("pptx_inspect", {"root": "unapproved", "input_path": "fixture.pptx"}, raise_on_error=False)
            assert denied.is_error, denied
            denied = await c.call_tool("pptx_inspect", {"root": "workspace", "input_path": "../outside.png"}, raise_on_error=False)
            assert denied.is_error, denied
        async with client("office_server.py") as c:
            assert "office_preview_image" in {t.name for t in await c.list_tools()}
            result = await c.call_tool("office_preview_image", {"root": "workspace", "path": "preview.png"})
            assert not result.is_error and len(result.content) == 1
            assert isinstance(result.content[0], ImageContent)
            assert base64.b64decode(result.content[0].data) == PNG
            for path in ("../outside.png", str(out)):
                denied = await c.call_tool("office_preview_image", {"root": "workspace", "path": path}, raise_on_error=False)
                assert denied.is_error, denied
        assert hashlib.sha256(deck.read_bytes()).hexdigest() == before
        return {"test": "staged Office provider MCP initialize, PPTX inspect, native image preview and root denial",
                "status": "PASS", "pptx_sha256": before, "preview_sha256": hashlib.sha256(PNG).hexdigest()}
