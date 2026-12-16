from pathlib import Path
import os

import server
from provider.provider_manifest import load_provider_manifests
from capabilities.provider_runtime_capabilities import desktop_component_descriptors


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_release_version_and_provider_catalog():
    assert server.mcp.version == "2.0.1"
    manifests = load_provider_manifests(PROJECT_ROOT)
    assert set(manifests) == {
        "browser",
        "computer",
        "markitdown",
        "office",
        "pdf",
        "qmd",
        "skill-library",
        "software-migration",
        "winget",
        "windows-management",
    }
    assert manifests["winget"].runtime_kind == "executable_stdio"
    assert manifests["computer"].runtime_kind == "isolated_python_stdio"
    assert manifests["windows-management"].runtime_kind == "isolated_python_stdio"
    assert manifests["software-migration"].runtime_kind == "isolated_python_stdio"

    runtime_caps = server.CAPABILITY_REGISTRY.search(
        "",
        provider_id="runtime",
        include_unavailable=True,
        limit=100,
    )
    runtime_ids = {item["id"] for item in runtime_caps["capabilities"]}
    base_runtime_ids = {
        "runtime.run_process", "runtime.run_powershell", "runtime.execute_actions",
        "runtime.toolchain_inspect",
        "runtime.shell_catalog",
        "runtime.submit_task", "runtime.task_result", "runtime.cancel_task",
        "runtime.provider_catalog",
        "runtime.capability_catalog",
        "runtime.provider_import",
        "runtime.provider_configure",
        "runtime.provider_status",
        "runtime.provider_setup",
        "runtime.provider_rescan",
        "runtime.provider_reload",
        "runtime.provider_enable",
        "runtime.provider_disable",
        "runtime.observer_status",
        "runtime.observer_rescan",
        "runtime.observer_reload",
        "runtime.observer_enable",
        "runtime.observer_disable",
        "runtime.lifecycle_status",
        "runtime.restart_http",
        "runtime.restart_status",
        "runtime.process_session",
        "runtime.confirmed_session_write",
        "runtime.external_process",
        "runtime.environment_process",
        "runtime.local_mutation_process",
        "runtime.execution_runner_status",
        "runtime.execution_runner_probe",
        "runtime.execution_runner_result",
        "runtime.execution_runner_start",
        "runtime.execution_runner_stop",
        "runtime.browser_status",
        "runtime.browser_diagnostics",
        "runtime.browser_start",
        "runtime.browser_stop",
        "runtime.browser_mode_report",
        "runtime.browser_finish",
    }
    desktop_ids = {item.id for item in desktop_component_descriptors()}
    assert desktop_ids == {
        "runtime.desktop_install_preview",
        "runtime.desktop_install_status",
        "runtime.desktop_package_preview",
        "runtime.desktop_package_commit",
    }
    expected_runtime_ids = base_runtime_ids | (
        desktop_ids | {"runtime.process_shell_request", "runtime.process_shell_status", "runtime.host_shell_session_request", "runtime.host_shell_session_status", "runtime.sandbox_submit", "runtime.sandbox_status", "runtime.sandbox_cancel",
                       "runtime.sandbox_project_open", "runtime.sandbox_project_run", "runtime.sandbox_project_poll", "runtime.sandbox_project_status",
                       "runtime.sandbox_project_close", "runtime.sandbox_project_input", "runtime.sandbox_project_publish", "runtime.sandbox_project_recover"} if os.environ.get("PLA_DESKTOP_RUNTIME") == "1" else set()
    )
    assert runtime_ids == expected_runtime_ids
    assert runtime_caps["match_count"] == len(expected_runtime_ids)

    core_caps = server.CAPABILITY_REGISTRY.search(
        "",
        provider_id="core",
        include_unavailable=True,
        limit=100,
    )
    assert core_caps["match_count"] == 71
    assert {item["id"] for item in core_caps["capabilities"]} == {
        "core.component_search", "core.component_expand", "core.list_directory", "core.read_text", "core.read_paths",
        "core.extract_document_text", "core.write_text", "core.replace_text", "core.search_text",
        "core.git_status", "core.git_diff", "core.apply_patch", "core.apply_changeset",
        "core.capability_route",
        "core.capability_batch",
        "core.routing_audit",
        "core.file_operation",
        "core.http_probe",
        "core.http_download",
        "core.network_diagnose",
        "core.workspace_index_init",
        "core.workspace_index_refresh",
        "core.workspace_index_search",
        "core.workspace_index_status",
        "core.artifact_materialize",
        "core.artifact_metadata",
        "core.artifact_verify",
        "core.artifact_gc_preview",
        "core.artifact_gc",
        "core.artifact_revoke",
        "core.artifact_mutation_receipt_probe",
        "core.file_publication_receipt_probe",
        "core.workspace_roots_get",
        "core.workspace_root_upsert",
        "core.workspace_root_remove",
        "core.workspace_root_receipt_probe",
        "core.transaction_create",
        "core.transaction_get",
        "core.transaction_checkpoint",
        "core.transaction_finalize",
        "core.transaction_invoke",
        "core.transaction_complete_external",
        "core.git_log",
        "core.git_show",
        "core.git_stage",
        "core.git_remove",
        "core.git_commit",
        "core.git_refresh_index",
        "core.maintenance_receipt_probe",
        "core.git_tag",
        "core.git_push",
        "core.git_release_probe",
        "core.project_state_init",
        "core.project_state_get",
        "core.project_state_update",
        "core.project_checkpoint",
        "core.project_decision_record",
        "core.project_decisions_get",
        "core.project_evidence_record",
        "core.project_evidence_get",
        "core.project_acceptance_set",
        "core.project_acceptance_get",
        "core.project_acceptance_evaluate",
        "core.project_acceptance_evaluations_get",
        "core.project_verify_acceptance",
        "core.project_verifications_get",
        "core.event_query",
        "core.hook_status",
        "core.hook_invocation_query",
        "core.gate_status",
        "core.gate_decision_query",
    }
    git_stage = server.CAPABILITY_REGISTRY.describe("core.git_stage")
    assert git_stage["input_schema"]["properties"]["changes"]["maxItems"] == 64
    assert "tracked or unignored new regular files" in git_stage["description"]

    windows_caps = server.CAPABILITY_REGISTRY.search(
        "",
        provider_id="windows",
        include_unavailable=True,
        limit=20,
    )
    assert windows_caps["match_count"] == 6
    assert {item["id"] for item in windows_caps["capabilities"]} == {
        "windows.action_status",
        "windows.flush_dns_cache",
        "windows.service_control_preflight",
        "windows.service_control",
        "windows.service_control_status",
        "windows.elevation_broker_restart",
    }
    service_control = next(
        item
        for item in windows_caps["capabilities"]
        if item["id"] == "windows.service_control"
    )
    assert service_control["requires_confirmation"] is True
    assert service_control["requires_transaction"] is True

    release_caps = server.CAPABILITY_REGISTRY.search(
        "release",
        provider_id="core",
        include_unavailable=True,
        limit=20,
    )
    assert {item["id"] for item in release_caps["capabilities"]} == {
        "core.git_tag",
        "core.git_push",
        "core.git_release_probe",
    }
    assert all(
        item["requires_confirmation"] is True
        for item in release_caps["capabilities"]
        if item["id"] in {"core.git_tag", "core.git_push"}
    )
    probe = next(item for item in release_caps["capabilities"] if item["id"] == "core.git_release_probe")
    assert probe["risk_level"] == "read" and probe["requires_confirmation"] is False


def test_release_entrypoint_documents_exist():
    assert (PROJECT_ROOT / "README.md").is_file()
    assert (PROJECT_ROOT / "README.zh-CN.md").is_file()
    assert (PROJECT_ROOT / "docs" / "v1_overview.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.0.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.1.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.2.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.3.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.4.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.4.1.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.4.2.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.5.0.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.5.1.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.5.3.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.6.0.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.7.0.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v1.8.0.md").is_file()
    assert (PROJECT_ROOT / "docs" / "release_v2.0.0.md").is_file()
    assert (PROJECT_ROOT / "docs" / "v1_2_threat_model.md").is_file()
    assert (PROJECT_ROOT / "CHANGELOG.md").is_file()
    assert (PROJECT_ROOT / "requirements-core.txt").is_file()
    assert (PROJECT_ROOT / "requirements-dev.txt").is_file()


def test_browser_finish_public_broker_registered(tmp_path, monkeypatch):
    import asyncio
    from fastmcp import Client
    from runtime import conversation_activity as conv
    from runtime.browser_finish import CAPABILITY_ID, EVENT
    from runtime.event_runtime import EventStore

    store = EventStore(tmp_path / "finish.sqlite3")
    monkeypatch.setattr(conv, "EVENT_STORE", store)
    args = {"status": "review", "checks": {"passed": 1, "failed": 0, "unverified": 0}, "remaining": 0}

    async def invoke():
        async with Client(server.mcp) as client:
            described = await client.call_tool("capability_describe", {"capability_id": CAPABILITY_ID})
            assert not described.is_error
            assert described.data["input_schema"]["required"] == ["status", "checks", "remaining"]
            result = await client.call_tool("capability_invoke", {"capability_id": CAPABILITY_ID, "arguments": args}, meta={"openai/session": "finish-public-fixture"})
            assert not result.is_error and result.data["data"]["recorded"] is True
            assert result.data["data"]["status"] == "review"
    try:
        asyncio.run(invoke())
        rows = store.query(event_types=[EVENT])["events"]
        assert len(rows) == 1 and rows[0]["payload"]["checks"] == args["checks"]
    finally:
        store.close()


def test_manual_agent_fixture_is_intentionally_broken():
    calculator = (
        PROJECT_ROOT / "workspace" / "agent_test" / "calculator.py"
    ).read_text(encoding="utf-8")
    test_file = (
        PROJECT_ROOT / "workspace" / "agent_test" / "test_calculator.py"
    ).read_text(encoding="utf-8")
    assert "return a - b" in calculator
    assert "assert add(2, 3) == 5" in test_file
