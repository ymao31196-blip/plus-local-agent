from __future__ import annotations

import argparse
import os
from contextlib import asynccontextmanager
from pathlib import Path
from importlib.metadata import version
from typing import Annotated, Literal

import mcp_types
from fastmcp import Context, FastMCP
from pydantic import Field

from diagnostics.e2e_debug import E2EDebugTrace, protocol_mode
from tooling.internal_tool_executor import ActionRequest, execute_actions_request
from tooling.local_tools import (
    AcceptanceBindingRequest,
    AcceptanceCheckRequest,
    GitStageRequest,
    VerificationSpec,
    ALLOWED_PROGRAMS,
    WORKSPACE,
    available_roots,
    apply_patch as internal_apply_patch,
    git_commit as internal_git_commit,
    git_diff as internal_git_diff,
    git_log as internal_git_log,
    git_show as internal_git_show,
    git_stage as internal_git_stage,
    git_status as internal_git_status,
    git_tag as internal_git_tag,
    git_push as internal_git_push,
    project_acceptance_evaluate as internal_project_acceptance_evaluate,
    project_acceptance_evaluations_get as internal_project_acceptance_evaluations_get,
    project_acceptance_get as internal_project_acceptance_get,
    project_acceptance_set as internal_project_acceptance_set,
    project_checkpoint as internal_project_checkpoint,
    project_decision_record as internal_project_decision_record,
    project_decisions_get as internal_project_decisions_get,
    project_evidence_get as internal_project_evidence_get,
    project_evidence_record as internal_project_evidence_record,
    project_state_get as internal_project_state_get,
    project_state_init as internal_project_state_init,
    project_state_update as internal_project_state_update,
    project_verifications_get as internal_project_verifications_get,
    project_verify_acceptance as internal_project_verify_acceptance,
    list_directory as internal_list_directory,
    read_text as internal_read_text,
    file_operation as internal_file_operation,
    extract_document_text as internal_extract_document_text,
    replace_text as internal_replace_text,
    run_process as internal_run_process,
    run_powershell as internal_run_powershell,
    safe_path,
    search_text as internal_search_text,
    write_text as internal_write_text,
)
from runtime.task_store import TASK_STORE
from capabilities.native_capabilities import submit_task_request
from runtime.session_runtime import SESSION_STORE
from transactions.transaction_runtime import TRANSACTION_STORE
from transactions.transaction_action_envelope import invoke_capability_in_transaction
from project.changeset_manager import ChangeRequest, apply_changeset as internal_apply_changeset
from artifacts.artifact_bridge import (
    artifact_gc as internal_artifact_gc,
    artifact_metadata as internal_artifact_metadata,
    export_artifact as internal_export_artifact,
    prepare_chunked_artifact as internal_prepare_chunked_artifact,
    read_artifact_bytes as internal_read_artifact_bytes,
    read_artifact_chunk as internal_read_artifact_chunk,
    revoke_artifact as internal_revoke_artifact,
    verify_artifact_provenance as internal_verify_artifact_provenance,
)
from capabilities.capability_registry import CapabilityRegistry
from routing.agent_guide import live_route_advice
from runtime.event_runtime import EVENT_STORE
from runtime.activity_runtime import record_native_activity
from runtime.conversation_activity import session_diagnostic
from runtime.conversation_middleware import AutoConversationMiddleware
from runtime.browser_pairing import TOOL_META, WIDGET_HTML, WIDGET_URI, widget_enabled
from runtime.browser_modes import READY_EVENT as BROWSER_MODE_READY, SOURCE as BROWSER_MODE_SOURCE
from hooks.observer_hook_runtime import OBSERVER_HOOK_RUNTIME
from host.computer_use_indicator import computer_use_indicator_observer
from hooks.gate_hook_runtime import GATE_HOOK_RUNTIME
from mcp_runtime.mcp_client_manager import MCPClientManager
from capabilities.capability_broker import CapabilityBroker
from browser.browser_download import register_browser_download_extension
from capabilities.core_capabilities import register_core_transaction_capabilities
from provider.external_provider_runtime import ExternalProviderRuntime
from hooks.external_observer_runtime import ExternalObserverRuntime
from capabilities.provider_runtime_capabilities import register_provider_runtime_capabilities
from capabilities.windows_action_capabilities import register_windows_action_capabilities
from provider.provider_doctor import provider_doctor as run_provider_doctor


CAPABILITY_REGISTRY = CapabilityRegistry()
MCP_CLIENT_MANAGER = MCPClientManager(CAPABILITY_REGISTRY)
register_browser_download_extension(MCP_CLIENT_MANAGER)
CAPABILITY_BROKER = CapabilityBroker(
    CAPABILITY_REGISTRY,
    MCP_CLIENT_MANAGER,
    EVENT_STORE,
    OBSERVER_HOOK_RUNTIME,
    GATE_HOOK_RUNTIME,
)
register_core_transaction_capabilities(
    CAPABILITY_REGISTRY,
    CAPABILITY_BROKER,
    TRANSACTION_STORE,
    EVENT_STORE,
    OBSERVER_HOOK_RUNTIME,
    GATE_HOOK_RUNTIME,
    task_store_getter=lambda: TASK_STORE,
)
EXTERNAL_PROVIDER_RUNTIME = ExternalProviderRuntime(
    MCP_CLIENT_MANAGER,
    Path(os.environ.get("PLA_RESOURCE_ROOT", Path(__file__).resolve().parents[1])),
    manifest_dir=Path(os.environ["PLA_DESKTOP_MANIFEST_DIR"]) if os.environ.get("PLA_DESKTOP_MANIFEST_DIR") else None,
)
EXTERNAL_PROVIDER_CONFIG = EXTERNAL_PROVIDER_RUNTIME.configure_initial()
EXTERNAL_OBSERVER_RUNTIME = ExternalObserverRuntime(
    OBSERVER_HOOK_RUNTIME,
    Path(__file__).resolve().parents[1],
)
EXTERNAL_OBSERVER_CONFIG = EXTERNAL_OBSERVER_RUNTIME.configure_initial()
register_provider_runtime_capabilities(
    CAPABILITY_REGISTRY,
    CAPABILITY_BROKER,
    EXTERNAL_PROVIDER_RUNTIME,
    EXTERNAL_OBSERVER_RUNTIME,
    task_store_getter=lambda: TASK_STORE,
)
register_windows_action_capabilities(
    CAPABILITY_REGISTRY,
    CAPABILITY_BROKER,
)


@asynccontextmanager
async def _runtime_lifespan(_server):
    # Desktop Manager owns the Runner independently of this HTTP lifespan.
    host_shell_supervisor = None
    try:
        if os.environ.get("PLA_DESKTOP_RUNTIME") == "1":
            from execution.host_shell_session import HostShellSessionSupervisor
            host_shell_supervisor = HostShellSessionSupervisor(
                Path(os.environ["PLA_DATA_ROOT"]),
                Path(os.environ["AGENT_PLA_ROOT"]),
                Path(os.environ["AGENT_WORKSPACES_CONFIG"]),
            )
            host_shell_supervisor.start()
        try:
            await MCP_CLIENT_MANAGER.discover_all()
            EVENT_STORE.emit(BROWSER_MODE_READY, source=BROWSER_MODE_SOURCE, subject="protocol_v1")
        except Exception:
            # Optional provider discovery must not prevent core Runtime startup.
            pass
        yield
    finally:
        if host_shell_supervisor is not None:
            host_shell_supervisor.stop()
        SESSION_STORE.close_all()
        await MCP_CLIENT_MANAGER.close_all_persistent_sessions()


mcp = FastMCP(
    "Local Agent Tools",
    version="2.0.1",
    instructions=(
        "For known basic tools use basic_tool_schemas then capability_invoke. Otherwise use capability_search with the task description. "
        "Select related components and Skills from summaries; component_expand lists tools. "
        "Use capability_describe for exact schemas, capability_invoke to execute. "
        "routing_advice is optional guidance, not authorization. "
        "Generic file, Git and process tools are component capabilities. "
        "Skills are advisory; load relevant exact refs only. "
        "Honor user tool choice and permissions."
    ),
    lifespan=_runtime_lifespan,
)
BROWSER_PAIRING_ENABLED = widget_enabled()
BROWSER_PAIRING_TOOL_META = TOOL_META if BROWSER_PAIRING_ENABLED else None
mcp.add_middleware(AutoConversationMiddleware(browser_receipts=BROWSER_PAIRING_ENABLED))


@mcp.tool
async def capability_search(
    query: str,
    limit: Annotated[int, Field(ge=1, le=100)] = 5,
    offset: Annotated[int, Field(ge=0)] = 0,
    include_unavailable: bool = False,
    expected_revision: int | None = None,
    expected_skill_revision: str | None = None,
    include_skills: bool = True,
) -> dict:
    """For tasks beyond known basic tools: search logical components and independent skill_discovery.skills. Expand only needed business components, describe exact capabilities, then invoke. For a relevant Skill, directly describe skill_discovery.load_capability and invoke its exact ref; no Skill Library expansion or second search needed. Empty query browses; use next_offset and revisions for continuation."""
    args = {"query": query, "limit": limit, "offset": offset,
            "include_unavailable": include_unavailable,
            "expected_revision": expected_revision,
            "expected_skill_revision": expected_skill_revision, "include_skills": include_skills}
    envelope = await CAPABILITY_BROKER.invoke("core.component_search", args)
    if envelope.get("is_error"):
        raise RuntimeError("Component discovery failed")
    result = envelope["data"]
    guidance = live_route_advice(query, CAPABILITY_REGISTRY, component_only=True)
    if guidance is not None:
        if guidance.get("preferred_provider") == "skill-library" and result.get("skill_discovery", {}).get("skills"):
            guidance["guidance"] = ("Use relevant skill_discovery.skills directly: describe the load capability "
                                    "and invoke the selected exact ref. Expand only necessary business components; "
                                    "no Skill Library expansion or repeat search is needed.")
        result["routing_advice"] = guidance
    return result


@mcp.tool
async def component_expand(
    component_id: str,
    query: str = "",
    offset: Annotated[int, Field(ge=0)] = 0,
    limit: Annotated[int, Field(ge=1, le=100)] = 100,
    include_unavailable: bool = False,
    expected_revision: int | None = None,
    include_schemas: bool = False,
) -> dict:
    """List summaries in one logical component; optionally filter and rank its tools by task query. Empty query preserves browse and pagination order. For continuation use next_offset and the returned registry_revision as expected_revision. Initial expansion (offset=0) may refresh an older revision for an exact available component, marked revision_rebased; stale continuations must restart at offset=0. Skill metadata remains an independent result lane. Set include_schemas=true and limit<=8 to obtain bounded exact contracts without separate describe calls."""
    envelope = await CAPABILITY_BROKER.invoke("core.component_expand", {
        "component_id": component_id, "query": query, "offset": offset, "limit": limit,
        "include_unavailable": include_unavailable, "expected_revision": expected_revision,
        "include_schemas": include_schemas,
    })
    if envelope.get("is_error"):
        raise RuntimeError("Component expansion failed")
    return envelope["data"]


_BASIC_TOOLS = {
    name: f"core.{name}" for name in (
        "list_directory", "search_text", "read_text", "write_text", "replace_text",
        "apply_patch", "apply_changeset", "git_status", "git_diff", "extract_document_text",
    )
}
_BASIC_TOOLS.update({name: f"runtime.{name}" for name in (
    "run_process", "run_powershell", "shell_catalog", "process_shell_request", "process_shell_status",
)})


@mcp.tool(annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False})
@record_native_activity
def basic_tool_schemas(
    names: Annotated[list[str], Field(min_length=1, max_length=8)] | None = None,
) -> dict:
    """Read live input schemas without execution. Default: list_directory, search_text, read_text.
    Also accepts write_text, replace_text, apply_patch, apply_changeset, git_status, git_diff,
    extract_document_text, run_process, run_powershell, shell_catalog, process_shell_request,
    process_shell_status. Use short names or exact IDs. Invoke available IDs via capability_invoke.
    """
    requested = names if names is not None else ["list_directory", "search_text", "read_text"]
    revision = CAPABILITY_REGISTRY.revision
    rows, unavailable, unsupported = [], [], []
    seen = set()
    for name in dict.fromkeys(requested):
        cid = _BASIC_TOOLS.get(name, name)
        if cid not in _BASIC_TOOLS.values():
            unsupported.append(name)
            continue
        if cid in seen:
            continue
        seen.add(cid)
        try:
            detail = CAPABILITY_REGISTRY.describe(cid)
        except ValueError:
            unavailable.append(cid)
            continue
        if not detail["available"]:
            unavailable.append(cid)
            continue
        rows.append({k: detail[k] for k in (
            "id", "description", "input_schema", "risk_level", "requires_confirmation", "available"
        ) if k in detail})
    if revision != CAPABILITY_REGISTRY.revision:
        raise RuntimeError("Registry changed during schema lookup. Retry the request.")
    return {"registry_revision": revision, "capabilities": rows, "unavailable": unavailable,
            "unsupported": unsupported, "supported_names": list(_BASIC_TOOLS)}


@mcp.tool
@record_native_activity
def capability_describe(capability_id: str) -> dict:
    """Return the full descriptor and schemas for one registered capability."""
    return CAPABILITY_REGISTRY.describe(capability_id)


def capability_catalog(provider_id: str | None = None) -> dict:
    """Read the complete registry with schemas, policy and real availability."""
    return CAPABILITY_REGISTRY.catalog(provider_id)


@mcp.tool(meta=BROWSER_PAIRING_TOOL_META)
async def capability_invoke(
    capability_id: str,
    arguments: dict,
    confirmation: Literal["INVOKE"] | None = None,
) -> dict:
    """Invoke one registered capability after availability, policy, and schema checks."""
    result = await CAPABILITY_BROKER.invoke(
        capability_id,
        arguments,
        confirmation=confirmation,
    )
    if capability_id == "core.read_paths" and arguments.get("media_mode") in ("content", "artifact") and result.get("status") == "completed":
        from fastmcp.tools.base import ToolResult
        from tooling.media_read import media_blocks
        import json
        blocks = media_blocks(result)
        if blocks:
            return ToolResult(content=[mcp_types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False)), *blocks],
                              structured_content=result)
    return result


@mcp.tool
async def provider_doctor(
    provider_id: str | None = None,
    live_probe: bool = False,
    force: bool = False,
) -> dict:
    """Inspect provider lifecycle, isolated environment, pinned versions, and optional live MCP health."""
    return await run_provider_doctor(
        MCP_CLIENT_MANAGER,
        Path(os.environ.get("PLA_RESOURCE_ROOT", Path(__file__).resolve().parents[1])),
        provider_id=provider_id,
        live_probe=live_probe,
        force=force,
    )


# Experimental v0.9 Phase 0B transport probe only. This deliberately avoids
# introducing the Artifact Manager before the current ChatGPT host proves that
# MCP ResourceLink outputs are usable as host-managed artifacts.
TRANSPORT_PROBE_URI = "artifact://transport-probe/phase0b"
TRANSPORT_PROBE_PATH = "transport_probe/phase0b.txt"


@mcp.resource(
    TRANSPORT_PROBE_URI,
    name="PLA v0.9 Phase 0B transport probe",
    mime_type="text/plain",
)
def transport_probe_resource() -> bytes:
    target = safe_path(TRANSPORT_PROBE_PATH, "workspace")
    if not target.is_file():
        raise ValueError("Transport probe artifact is missing")
    return target.read_bytes()


def probe_artifact_resource_link() -> mcp_types.ResourceLink:
    """Experimental: return a ResourceLink for the v0.9 Phase 0B host handoff probe."""
    target = safe_path(TRANSPORT_PROBE_PATH, "workspace")
    if not target.is_file():
        raise ValueError("Transport probe artifact is missing")
    return mcp_types.ResourceLink(
        name=target.name, uri=TRANSPORT_PROBE_URI, mimeType="text/plain",
        size=target.stat().st_size,
    )


@mcp.resource(
    "artifact://bridge/{artifact_id}",
    name="PLA exported artifact",
    mime_type="application/octet-stream",
)
def artifact_bridge_resource(artifact_id: str) -> bytes:
    """Read a live immutable artifact snapshot after TTL and integrity checks."""
    return internal_read_artifact_bytes(artifact_id)


@mcp.resource(
    "artifact://bridge/{artifact_id}/chunk/{part_index}",
    name="PLA exported artifact chunk",
    mime_type="application/octet-stream",
)
def artifact_bridge_chunk_resource(artifact_id: str, part_index: int) -> bytes:
    """Read one bounded chunk from a live immutable artifact snapshot."""
    return internal_read_artifact_chunk(artifact_id, part_index)


@mcp.tool
def export_artifact_chunks(
    path: str,
    root: str = "workspace",
    mime_type: str | None = None,
    ttl_seconds: Annotated[int, Field(ge=1, le=3600)] = 600,
    chunk_bytes: Annotated[int, Field(ge=1, le=6_500_000)] = 6_000_000,
) -> list[mcp_types.ResourceLink]:
    """Experimental: export a large file as bounded ordered chunks for host-side reassembly."""
    metadata = internal_prepare_chunked_artifact(
        path, root, mime_type, ttl_seconds, chunk_bytes,
    )
    part_count = metadata["part_count"]
    stem = metadata["name"]
    return [
        mcp_types.ResourceLink(
            name=f"{stem}.part{index + 1:03d}of{part_count:03d}",
            uri=f'artifact://bridge/{metadata["artifact_id"]}/chunk/{index}',
            description=(
                f'chunk {index + 1}/{part_count}; full SHA-256 {metadata["sha256"]}; '
                f'expires {metadata["expires_at"]}'
            ),
            mimeType="application/octet-stream",
            size=min(
                metadata["chunk_bytes"],
                metadata["size"] - index * metadata["chunk_bytes"],
            ),
        )
        for index in range(part_count)
    ]


@mcp.tool
def export_artifact(
    path: str,
    root: str = "workspace",
    mime_type: str | None = None,
    ttl_seconds: Annotated[int, Field(ge=1, le=3600)] = 600,
) -> mcp_types.ResourceLink:
    """Export a local file as an immutable short-lived MCP ResourceLink for host/plugin handoff."""
    metadata = internal_export_artifact(path, root, mime_type, ttl_seconds)
    return mcp_types.ResourceLink(
        name=metadata["name"],
        uri=f'artifact://bridge/{metadata["artifact_id"]}',
        description=(
            f'SHA-256 {metadata["sha256"]}; expires {metadata["expires_at"]}'
        ),
        mimeType=metadata["mime_type"],
        size=metadata["size"],
    )


def artifact_metadata(artifact_id: str) -> dict:
    """Return metadata for a live exported artifact without returning its bytes."""
    return internal_artifact_metadata(artifact_id)


def artifact_verify(
    artifact_id: str,
    recursive: bool = True,
) -> dict:
    """Verify artifact payload integrity and recorded provenance without returning bytes."""
    return internal_verify_artifact_provenance(
        artifact_id,
        recursive=recursive,
    )


def artifact_gc(
    dry_run: bool = True,
    confirmation: Literal["GC"] | None = None,
    recover_interrupted: bool = False,
) -> dict:
    """Inspect expired artifact GC candidates; deletion requires dry_run=false and exact GC confirmation."""
    if not dry_run and confirmation != "GC":
        raise PermissionError(
            "artifact_gc deletion requires confirmation='GC'"
        )
    return internal_artifact_gc(dry_run=dry_run, recover_interrupted=recover_interrupted)


def revoke_artifact(artifact_id: str) -> dict:
    """Revoke an exported artifact and delete its immutable snapshot."""
    return internal_revoke_artifact(artifact_id)


@record_native_activity
def list_directory(path: str = ".", root: str = "workspace") -> list[str]:
    """列出指定受控 root 内的文件和子目录。"""
    return internal_list_directory(path, root)


@record_native_activity
def file_operation(
    operation: Literal["mkdir", "copy", "move", "rename", "archive_create", "archive_extract"],
    destination: str, source: str | None = None, sources: list[str] | None = None,
    root: str = "workspace", destination_root: str | None = None,
    overwrite: bool = False,
) -> dict:
    """受控文件创建、复制、移动、重命名、ZIP压缩与解压；可在execute_actions内批量调用。"""
    return internal_file_operation(
        operation, destination, source, sources, root, destination_root, overwrite,
    )


@record_native_activity
def read_text(
    path: str, start_line: int = 1, end_line: int = 400,
    root: str = "workspace", line_numbers: bool = True,
) -> dict:
    """读取受控 root 内 UTF-8 文本文件的指定行；line_numbers=false 返回精确原文。"""
    return internal_read_text(path, start_line, end_line, root, line_numbers)


@record_native_activity
def extract_document_text(
    path: str,
    start: int = 1,
    end: int | None = None,
    max_chars: int = 20_000,
    root: str = "workspace",
) -> dict:
    """按文件类型提取本地文档文本；PDF按页、DOCX按段落、UTF-8文本按行读取，并返回结构化元数据。"""
    return internal_extract_document_text(path, start, end, max_chars, root)


@record_native_activity
def write_text(
    path: str, content: str, expected_sha256: str | None = None,
    root: str = "workspace",
) -> dict:
    """创建或覆盖单个文本文件；同一逻辑修改涉及 2 个及以上已有文件时优先使用 apply_changeset。"""
    return internal_write_text(path, content, expected_sha256, root)


@record_native_activity
def replace_text(
    path: str,
    old: str,
    new: str,
    count: int = 1,
    expected_sha256: str | None = None,
    root: str = "workspace",
) -> dict:
    """精确替换单个已有文本文件；同一逻辑修改涉及 2 个及以上已有文件时优先使用 apply_changeset。"""
    return internal_replace_text(path, old, new, count, expected_sha256, root)


@record_native_activity
def search_text(
    query: str,
    path: str = ".",
    glob: str | None = None,
    case_sensitive: bool = False,
    max_results: int = 100,
    root: str = "workspace",
    include_generated: bool = False,
) -> dict:
    """在指定受控 root 内搜索有限数量的文本匹配；部分结果显式标注。"""
    return internal_search_text(query, path, glob, case_sensitive, max_results, root, include_generated)


@record_native_activity
def git_status(cwd: str = ".", root: str = "workspace") -> dict:
    """返回受控 root 内 Git 仓库的结构化只读状态。"""
    return internal_git_status(cwd, root)


@record_native_activity
def git_diff(
    cwd: str = ".", staged: bool = False, path: str | None = None,
    root: str = "workspace",
) -> dict:
    """返回受控 root 内 Git 仓库的只读 diff；禁用 external diff 与 textconv。"""
    return internal_git_diff(cwd, staged, path, root)


def git_log(
    cwd: str = ".", limit: Annotated[int, Field(ge=1, le=100)] = 20, path: str | None = None,
    root: str = "workspace",
) -> dict:
    """返回受控 root 内 Git 仓库的结构化提交历史，最多 100 条。"""
    return internal_git_log(cwd, limit, path, root)


def git_show(
    revision: str = "HEAD", cwd: str = ".", path: str | None = None,
    root: str = "workspace",
) -> dict:
    """返回一个已验证 commit 的元数据和受限 patch；禁用 external diff 与 textconv。"""
    return internal_git_show(revision, cwd, path, root)

def git_stage(
    changes: list[GitStageRequest],
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict:
    """仅stage显式普通文件（已跟踪或未忽略的新文件）的已校验当前字节；要求expected_head和文件SHA匹配，不运行clean filters。"""
    return internal_git_stage(changes, expected_head, cwd, root)


def git_commit(
    message: str,
    paths: list[str],
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict:
    """仅提交显式且已精确staged的普通文件新增/修改；要求expected_head匹配，不自动stage、不运行hooks、不amend、不push。"""
    return internal_git_commit(message, paths, expected_head, cwd, root)


def git_tag(
    tag: str,
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict:
    """在clean仓库的精确expected HEAD上原子创建一个lightweight tag；拒绝覆盖已有tag。"""
    return internal_git_tag(tag, expected_head, cwd, root)


def git_push(
    remote: str,
    branch: str,
    expected_head: str,
    tags: list[str] | None = None,
    confirmation: Literal["PUSH"] | None = None,
    cwd: str = ".",
    root: str = "workspace",
) -> dict:
    """原子推送当前精确branch与显式tags到已配置remote；禁force并要求confirmation='PUSH'。"""
    return internal_git_push(
        remote, branch, expected_head, tags, confirmation, cwd, root
    )


def project_state_init(
    project_path: str = ".",
    project_name: str | None = None,
    objective: str = "",
    root: str = "workspace",
) -> dict:
    """为已有项目目录初始化 .project-agent 持久状态；不会把任何状态标记为 verified。"""
    return internal_project_state_init(project_path, project_name, objective, root)


def project_state_get(
    project_path: str = ".", root: str = "workspace",
) -> dict:
    """读取项目持久状态和最近 checkpoint 名称，不修改项目。"""
    return internal_project_state_get(project_path, root)


def project_state_update(
    expected_revision: Annotated[int, Field(ge=1)],
    project_path: str = ".",
    objective: str | None = None,
    lifecycle: str | None = None,
    current_phase: str | None = None,
    next_action: str | None = None,
    blockers: list[str] | None = None,
    root: str = "workspace",
) -> dict:
    """按expected_revision更新明确项目状态字段；普通更新不能直接设置verified，且会重新打开已verified状态。"""
    return internal_project_state_update(
        expected_revision, project_path, objective, lifecycle,
        current_phase, next_action, blockers, root,
    )


def project_checkpoint(
    label: str,
    summary: str,
    expected_revision: Annotated[int, Field(ge=1)],
    project_path: str = ".",
    checks: list[str] | None = None,
    root: str = "workspace",
) -> dict:
    """为当前revision创建不可覆盖的unverified项目状态快照。"""
    return internal_project_checkpoint(label, summary, expected_revision, project_path, checks, root)


def project_decision_record(
    title: str, decision: str, rationale: str,
    expected_revision: Annotated[int, Field(ge=1)],
    project_path: str = ".", root: str = "workspace",
) -> dict:
    """追加与expected_revision绑定的持久决策记录；决策日志本身不是验证证据。"""
    return internal_project_decision_record(title, decision, rationale, expected_revision, project_path, root)


def project_decisions_get(
    project_path: str = ".",
    max_chars: Annotated[int, Field(ge=1, le=20000)] = 20000,
    root: str = "workspace",
) -> dict:
    """读取DECISIONS.md的有界尾部，不修改项目状态。"""
    return internal_project_decisions_get(project_path, max_chars, root)


def project_evidence_record(
    kind: Literal["test", "command", "artifact", "metric", "observation", "manual"],
    status: Literal["pass", "fail", "info"],
    summary: str, source: str,
    expected_revision: Annotated[int, Field(ge=1)],
    project_path: str = ".", details: str = "",
    artifact_sha256: str | None = None,
    verification: VerificationSpec | None = None,
    root: str = "workspace",
) -> dict:
    """追加与expected_revision绑定的结构化unverified证据；verification可声明file_sha256或pytest独立重算方式。"""
    return internal_project_evidence_record(
        kind, status, summary, source, expected_revision,
        project_path, details, artifact_sha256, verification, root,
    )


def project_evidence_get(
    project_path: str = ".",
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
    kind: Literal["test", "command", "artifact", "metric", "observation", "manual"] | None = None,
    status: Literal["pass", "fail", "info"] | None = None,
    root: str = "workspace",
) -> dict:
    """读取最近结构化证据，可按kind/status过滤；记录仍为unverified。"""
    return internal_project_evidence_get(project_path, limit, kind, status, root)


def project_acceptance_set(
    title: str,
    checks: list[AcceptanceCheckRequest],
    expected_state_revision: Annotated[int, Field(ge=1)],
    expected_contract_revision: Annotated[int, Field(ge=0)] = 0,
    project_path: str = ".",
    root: str = "workspace",
) -> dict:
    """创建或CAS修订Acceptance Contract；定义完成条件本身不代表项目已通过。"""
    return internal_project_acceptance_set(
        title, checks, expected_state_revision, expected_contract_revision,
        project_path, root,
    )


def project_acceptance_get(
    project_path: str = ".", root: str = "workspace",
) -> dict:
    """读取当前Acceptance Contract，不修改项目。"""
    return internal_project_acceptance_get(project_path, root)


def project_acceptance_evaluate(
    bindings: list[AcceptanceBindingRequest],
    expected_state_revision: Annotated[int, Field(ge=1)],
    expected_contract_revision: Annotated[int, Field(ge=1)],
    project_path: str = ".",
    root: str = "workspace",
) -> dict:
    """根据当前state绑定的evidence IDs确定性计算pass/fail/incomplete；结果仍为unverified。"""
    return internal_project_acceptance_evaluate(
        bindings, expected_state_revision, expected_contract_revision,
        project_path, root,
    )


def project_acceptance_evaluations_get(
    project_path: str = ".",
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
    root: str = "workspace",
) -> dict:
    """读取最近Acceptance评估摘要；pass并不等于verified。"""
    return internal_project_acceptance_evaluations_get(project_path, limit, root)



def project_verify_acceptance(
    evaluation_id: str,
    expected_evaluation_sha256: str,
    expected_state_revision: Annotated[int, Field(ge=1)],
    expected_contract_revision: Annotated[int, Field(ge=1)],
    project_path: str = ".",
    root: str = "workspace",
) -> dict:
    """独立重算Acceptance所用的file SHA或pytest证据；仅成功Verifier可将frozen状态晋级为verified。"""
    return internal_project_verify_acceptance(
        evaluation_id, expected_evaluation_sha256,
        expected_state_revision, expected_contract_revision,
        project_path, root,
    )


def project_verifications_get(
    project_path: str = ".",
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
    root: str = "workspace",
) -> dict:
    """读取最近独立验证记录。"""
    return internal_project_verifications_get(project_path, limit, root)


@record_native_activity
def run_process(
    program: str,
    args: list[str] | None = None,
    cwd: str = ".",
    timeout: int = 120,
    workdir: str | None = None,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    root: str = "workspace",
    backend: str = "default",
) -> dict:
    """从指定受控 root 运行受允许的程序；可显式选择候选独立 Runner。"""
    return internal_run_process(
        program, args, cwd, timeout, workdir, env, stdin, root, backend
    )


@record_native_activity
def run_powershell(
    command: str,
    parameters: dict | None = None,
    workdir: str = ".",
    timeout: int = 30,
    root: str = "workspace",
) -> dict:
    """运行单个 allow-listed PowerShell cmdlet；不接受脚本文本。"""
    return internal_run_powershell(command, parameters, workdir, timeout, root)


@record_native_activity
def apply_patch(
    path: str, patch: str | None = None, expected_sha256: str | None = None,
    root: str = "workspace", edits: list[dict] | None = None,
) -> dict:
    """原子应用单文件精确替换或 unified text diff；多文件使用 apply_changeset。"""
    return internal_apply_patch(path, patch, expected_sha256, root, edits)


@record_native_activity
def apply_changeset(
    changes: list[ChangeRequest], root: str = "workspace",
) -> dict:
    """Preferred transaction for one logical edit spanning 2+ existing UTF-8 files; requires hashes and rolls back replaced files on failure."""
    return internal_apply_changeset(changes, root)


@mcp.tool
def cancel_task(task_id: str) -> dict:
    """Request cancellation of this runtime's task; no PID input is accepted."""
    return TASK_STORE.cancel(task_id)


def transaction_create(
    goal: str,
    steps: list[dict],
    metadata: dict | None = None,
) -> dict:
    """Create a durable multi-step transaction plan without executing any action."""
    return TRANSACTION_STORE.create(goal, steps, metadata)


def transaction_get(transaction_id: str) -> dict:
    """Read one durable action transaction with its bounded event history."""
    return TRANSACTION_STORE.get(transaction_id)


def transaction_checkpoint(
    transaction_id: str,
    expected_revision: int,
    step_id: str,
    outcome: Literal[
        "started", "succeeded", "failed", "verified", "rolled_back", "skipped"
    ],
    summary: str,
    evidence: dict | None = None,
) -> dict:
    """Record one transaction step outcome using optimistic revision concurrency."""
    return TRANSACTION_STORE.checkpoint(
        transaction_id,
        expected_revision,
        step_id,
        outcome,
        summary,
        evidence,
    )


def transaction_finalize(
    transaction_id: str,
    expected_revision: int,
    decision: Literal["commit", "abort", "rolled_back"],
    summary: str,
) -> dict:
    """Commit, abort, or close a fully rolled-back transaction after state checks."""
    return TRANSACTION_STORE.finalize(
        transaction_id,
        expected_revision,
        decision,
        summary,
    )


async def transaction_invoke_capability(
    transaction_id: str,
    expected_revision: int,
    step_id: str,
    capability_id: str,
    arguments: dict,
    confirmation: Literal["INVOKE"] | None = None,
) -> dict:
    """Invoke one caller-selected capability and bind its outcome to one transaction step."""
    return await invoke_capability_in_transaction(
        TRANSACTION_STORE,
        CAPABILITY_BROKER,
        transaction_id=transaction_id,
        expected_revision=expected_revision,
        step_id=step_id,
        capability_id=capability_id,
        arguments=arguments,
        confirmation=confirmation,
    )


def execute_actions(
    actions: list[ActionRequest], stop_on_error: bool = True,
) -> dict:
    """顺序执行一组明确的本地 Action；默认遇到失败即停止。"""
    return execute_actions_request(actions, stop_on_error)


def submit_task(
    actions: list[ActionRequest] | None = None,
    tool: str | None = None,
    arguments: dict | None = None,
    stop_on_error: bool = True,
    request_id: str | None = None,
) -> dict:
    """提交结构化任务到持久化 Task Store，由本地后台 worker 执行。"""
    return submit_task_request(TASK_STORE, actions, tool, arguments, stop_on_error, request_id)


@mcp.tool
def task_result(
    task_id: str, cursor: int | None = None, wait_seconds: float = 0.0,
    result_offset: int | None = None, result_limit: int = 10,
    result_item: int | None = None, result_chunk_offset: int = 0,
) -> dict:
    """Read task or synchronous receipt state by task_id, and durable batch_checkpoint returned/uncertain/not-started indices. Use cursor for events, result_offset for pages, result_item/result_chunk_offset for chunks. Follow next_offset or original recovery query; never replay uncertain actions or omitted results."""
    return TASK_STORE.get(task_id, cursor, wait_seconds, result_offset=result_offset,
                          result_limit=result_limit, result_item=result_item,
                          result_chunk_offset=result_chunk_offset)


def browser_pairing_widget() -> str:
    """Render the optional local-only Browser Companion identity receipt."""
    return WIDGET_HTML


if BROWSER_PAIRING_ENABLED:
    mcp.resource(
        WIDGET_URI, name="PLA Browser Companion pairing",
        mime_type="text/html;profile=mcp-app",
        meta={"ui": {"prefersBorder": False, "csp": {"connectDomains": [], "resourceDomains": []}}},
    )(browser_pairing_widget)


@mcp.tool(meta=BROWSER_PAIRING_TOOL_META)
async def diagnose_client(ctx: Context) -> dict:
    """Return read-only MCP protocol and local runtime diagnostics."""
    trace = E2EDebugTrace.start(ctx, "diagnose_client")
    result = {
        "fastmcp_version": version("fastmcp"),
        "mcp_version": version("mcp"),
        "protocol_mode": protocol_mode(ctx),
        "conversation_session": session_diagnostic(ctx),
        "mainline": "chatgpt_native_agent_loop",
        "available_roots": available_roots(),
    }
    trace.emit("final_status", status="completed")
    return result


# Register the process-wide observer only after module initialization succeeds.
# A failed first import must not poison a subsequent pytest import with a
# duplicate hook, and duplicate registration still remains a hard error.
OBSERVER_HOOK_RUNTIME.register(
    "computer-use-indicator",
    (
        "capability.before_invoke",
        "capability.succeeded",
        "capability.failed",
    ),
    computer_use_indicator_observer,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Agent MCP server")
    parser.add_argument("--http", action="store_true", help="Use Streamable HTTP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--path", default="/mcp")
    parser.add_argument(
        "--web-api", action="store_true",
        help="Opt in to the authenticated local browser API on the same HTTP listener",
    )
    args = parser.parse_args()
    if args.web_api:
        if not args.http or args.host != "127.0.0.1":
            parser.error("--web-api requires --http --host 127.0.0.1")
        from runtime.web_api import names_from_env, register_web_api

        register_web_api(
            mcp,
            TASK_STORE,
            token=os.environ.get("PLA_WEB_API_TOKEN", ""),
            host_port=args.port,
            allowed_tools=names_from_env(
                os.environ.get("PLA_WEB_ALLOWED_TOOLS"),
                frozenset({"list_directory", "read_text", "search_text"}),
            ),
            allowed_origins=names_from_env(
                os.environ.get("PLA_WEB_ALLOWED_ORIGINS"),
                frozenset({f"http://127.0.0.1:{args.port}"}),
            ),
            allowed_roots=names_from_env(
                os.environ.get("PLA_WEB_ALLOWED_ROOTS"),
                frozenset({"workspace"}),
            ),
        )
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    # Recovery workers start during TaskStore initialization. The Desktop-owned
    # sibling Runner must already be reachable before they look up old requests.
    if os.environ.get("PLA_DESKTOP_RUNTIME") == "1":
        from execution.execution_runner_runtime import execution_runner_status
        if not execution_runner_status().get("production_ready"):
            raise RuntimeError("Desktop-owned Execution Runner is not ready; start Runtime from Desktop Manager")
    # Storage failure remains available as structured task-tool errors; other
    # local capabilities can still start. Recovery never replays old requests.
    TASK_STORE.initialize()
    if args.http:
        mcp.run(transport="http", host=args.host, port=args.port, path=args.path)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
