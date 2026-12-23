import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from fastmcp import Client


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _free_loopback_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def _wait_for_listener(port: int) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            probe.settimeout(0.2)
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.05)
    raise AssertionError("HTTP MCP server did not start")


async def _discover(url: str) -> list[str]:
    async with Client(url) as client:
        return [tool.name for tool in await client.list_tools()]


def test_streamable_http_endpoint_serves_tool_catalog():
    port = _free_loopback_port()
    process = subprocess.Popen(
        [
            sys.executable,
            str(PROJECT_ROOT / "src" / "server.py"),
            "--http",
            "--host", "127.0.0.1",
            "--port", str(port),
            "--path", "/mcp",
        ],
        cwd=PROJECT_ROOT,
        env={**os.environ, "PLA_EXTERNAL_PROVIDERS": ""},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_listener(port)
        names = asyncio.run(_discover(f"http://127.0.0.1:{port}/mcp"))
    finally:
        process.terminate()
        process.wait(timeout=10)

    assert set(names) == {
        "basic_tool_schemas", "capability_search", "component_expand", "capability_describe", "capability_invoke",
        "provider_doctor", "export_artifact", "export_artifact_chunks",
        "task_result", "cancel_task", "diagnose_client",
    }
    assert {
        "probe_artifact_resource_link",
        "probe_sampling", "run_agent_task",
        "artifact_metadata", "artifact_verify", "artifact_gc", "revoke_artifact",
        "git_log", "git_show", "git_stage", "git_remove", "git_commit", "git_tag", "git_push",
        "project_state_init", "project_state_get", "project_state_update", "project_checkpoint",
        "project_decision_record", "project_decisions_get", "project_evidence_record", "project_evidence_get",
        "project_acceptance_set", "project_acceptance_get", "project_acceptance_evaluate",
        "project_acceptance_evaluations_get", "project_verify_acceptance", "project_verifications_get",
        "transaction_create", "transaction_get",
        "transaction_checkpoint", "transaction_finalize",
        "transaction_invoke_capability",
    }.isdisjoint(names)


def test_tunnel_config_targets_dedicated_loopback_http_endpoint():
    config = (PROJECT_ROOT / "config" / "tunnel.yaml").read_text(encoding="utf-8")
    assert 'listen_addr: "127.0.0.1:18081"' in config
    assert 'url: "http://127.0.0.1:8766/mcp"' in config
    assert "engineering-bridge" not in config.lower()
    assert 'tunnel_id: "REPLACE_WITH_CUSTOMER_TUNNEL_ID"' in config
    assert "api_key:" not in config
    assert "credential" not in config.lower()
