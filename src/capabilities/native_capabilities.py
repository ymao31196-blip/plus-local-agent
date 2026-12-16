"""Compatibility adapters for the native MCP surface.

Discovery names are separate from execution. Native and brokered paths use the
same local functions, allowlists, steering, and persistent TaskStore.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any

from capabilities.capability_models import CapabilityDescriptor
from tooling.internal_tool_executor import (
    ACTION_LOCAL_TOOLS, EXECUTABLE_LOCAL_TOOLS, INTERNAL_TOOL_SCHEMAS,
)
from tooling.local_tools import LOCAL_TOOL_FUNCTIONS
from runtime.sync_receipt import supports_local_receipt
from runtime.task_result_projection import (
    INLINE_REQUEST_CHARS, DEFAULT_PAGE_ITEMS, MAX_PAGE_ITEMS, dumps,
)

# Reserve margin below the MCP request deadline for Runner polling and cleanup.
SYNC_PROCESS_TIMEOUT_SECONDS = 90
_REQUEST_ID = {"type": ["string", "null"], "pattern": "^[0-9a-f]{32}$", "default": None}
_RECEIPT_ID = deepcopy(_REQUEST_ID)
_RECEIPT_DESCRIPTION = (" Synchronous calls persist a receipt before dispatch. Optional receipt_id "
    "(32 lowercase hex characters) is a client-known task_id for read-only runtime.task_result recovery; "
    "reusing it never runs the action again. "
    "Normal data is unchanged; see meta.execution_receipt.")
_BACKGROUND_RECEIPT_DESCRIPTION = _RECEIPT_DESCRIPTION + " Do not combine with request_id or a background-sized call."


def local_receipt_contract(name, risk, description, schema, *, receipts, background=False):
    """Expose a receipt only for explicitly supported native writes."""
    if not receipts or not supports_local_receipt(name, risk):
        return description, schema
    schema = deepcopy(schema)
    schema["properties"]["receipt_id"] = deepcopy(_RECEIPT_ID)
    return description + (_BACKGROUND_RECEIPT_DESCRIPTION if background else _RECEIPT_DESCRIPTION), schema


def requires_durable_execution(name: str, args: dict) -> bool:
    """Only task-supported native actions may use the background handoff."""
    if name not in {"run_process", "run_powershell", "execute_actions"}:
        return False
    if args.get("request_id") is not None:
        return True
    if name == "execute_actions":
        actions = args.get("actions") or []
        # Large likely results get a durable identity before any action starts.
        # Surprising large results from small batches are retained without replay.
        if len(actions) >= 8 or len(dumps(actions)) > INLINE_REQUEST_CHARS:
            return True
        cost = 0
        for action in actions:
            if not isinstance(action, dict) or action.get("tool") != "run_process":
                continue
            arguments = action.get("arguments")
            if not isinstance(arguments, dict):
                continue
            timeout = arguments.get("timeout", 120)
            if type(timeout) is int:
                cost += max(1, min(timeout, 300)) + 10
        return cost > SYNC_PROCESS_TIMEOUT_SECONDS
    timeout = args.get("timeout", SYNC_PROCESS_TIMEOUT_SECONDS if name == "run_process" else 30)
    return type(timeout) is int and timeout > SYNC_PROCESS_TIMEOUT_SECONDS

_FILE_POLICIES = {
    "list_directory": ("read", ("file", "directory", "目录")),
    "read_text": ("read", ("file", "text", "read", "文本")),
    "extract_document_text": ("read", ("document", "pdf", "docx", "提取文本")),
    "write_text": ("write_local", ("file", "text", "write", "写入")),
    "replace_text": ("write_local", ("file", "text", "edit", "替换")),
    "search_text": ("read", ("file", "text", "search", "搜索")),
    "git_status": ("read", ("git", "status", "仓库状态")),
    "git_diff": ("read", ("git", "diff", "差异")),
    "apply_patch": ("write_local", ("file", "patch", "源码", "补丁")),
    "apply_changeset": ("write_local", ("file", "changeset", "多文件修改", "事务修改")),
}
_PROCESS_POLICIES = {
    "run_process": ("write_local", ("process", "python", "execution", "程序", "计算")),
    "run_powershell": ("write_local", ("powershell", "cmdlet", "系统命令")),
}

_SCHEMA = {row["name"]: row for row in INTERNAL_TOOL_SCHEMAS}
_ROOT = {"type": "string", "minLength": 1, "default": "workspace"}
_NULL_STRING = {"type": ["string", "null"], "default": None}
_ACTION = {
    "type": "object",
    "properties": {"tool": {"type": "string", "enum": sorted(ACTION_LOCAL_TOOLS)},
                   "arguments": {"type": "object"}},
    "required": ["tool", "arguments"], "additionalProperties": False,
}
_ACTIONS = {"type": "array", "minItems": 1, "maxItems": 100, "items": _ACTION}


def _object(properties, required=()):
    return {"type": "object", "properties": properties,
            "required": list(required), "additionalProperties": False}


def _native_schema(name):
    if name == "apply_patch":
        edit_schema = deepcopy(_SCHEMA["apply_changeset"]["input_schema"]["properties"]
                               ["changes"]["items"]["properties"]["edits"])
        return ("Atomically edit a single existing text file preserving encoding and BOM; prefer exact old/new edits with expected SHA-256, or supply a unified diff. Read old text with core.read_text(line_numbers=false); explicitly select legacy encoding and SHA-256. Use apply_changeset for a logical multi-file edit.",
                {**_object({"path": {"type": "string"}, "patch": {"type": "string"},
                           "edits": edit_schema, "expected_sha256": _NULL_STRING, "root": _ROOT,
                           "encoding": deepcopy(_SCHEMA["read_text"]["input_schema"]["properties"]["encoding"])}, ("path",)),
                 "oneOf": [{"required": ["patch"]}, {"required": ["edits", "expected_sha256"]}]})
    if name == "run_powershell":
        return ("Run one allowlisted PowerShell cmdlet with structured parameters; no script text. Timeout above 90s or request_id returns an accepted background task; poll runtime.task_result.",
                _object({"command": {"type": "string"},
                         "parameters": {"type": ["object", "null"], "default": None},
                         "workdir": {"type": "string", "default": "."},
                         "timeout": {"type": "integer", "minimum": 1, "maximum": 300, "default": 30},
                          "request_id": deepcopy(_REQUEST_ID), "root": _ROOT}, ("command",)))
    row = _SCHEMA[name]
    schema = deepcopy(row["input_schema"])
    schema["additionalProperties"] = False
    if name == "run_process":
        schema["properties"]["timeout"] = {
            "type": "integer", "minimum": 1, "maximum": 300,
            "default": SYNC_PROCESS_TIMEOUT_SECONDS,
        }
        schema["properties"]["request_id"] = deepcopy(_REQUEST_ID)
        schema["properties"]["args"] = {"type": ["array", "null"], "items": {"type": "string"}, "default": None}
        schema["properties"]["backend"] = {
            "type": "string", "default": "default",
            "enum": ["default", "in_process", "candidate_runner", "shadow_candidate", "canary_candidate"],
        }
    description = row["description"]
    if name == "run_process":
        description += (" Default synchronous timeout is 90s. Timeout above 90s or a client-generated "
                        "32-character lowercase hexadecimal request_id returns an accepted durable "
                        "task; poll runtime.task_result by task_id. Reuse the same request_id and exact "
                        "arguments only to recover an uncertain submission, never replay blindly.")
    return description, schema


def _descriptor(provider, name, description, schema, risk, tags, *, action=True):
    return CapabilityDescriptor(
        id=f"{provider}.{name}", provider_id=provider, remote_name=name,
        title=name.replace("_", " ").title(), description=description,
        input_schema=deepcopy(schema),
        output_schema={"type": "array", "items": {"type": "string"}} if name == "list_directory" else {"type": "object"},
        risk_level=risk, tags=(*tags, "native-action") if action else tuple(tags),
    )


def _local_descriptors(provider, policies, *, receipts=False):
    result = []
    for name, (risk, tags) in policies.items():
        description, schema = _native_schema(name)
        description, schema = local_receipt_contract(name, risk, description, schema,
                                                    receipts=receipts, background=provider == "runtime")
        result.append(_descriptor(provider, name, description, schema, risk, tags))
    return tuple(result)


def native_core_descriptors(*, receipts=False):
    return _local_descriptors("core", _FILE_POLICIES, receipts=receipts)


def native_runtime_descriptors(*, tasks=True):
    result = list(_local_descriptors("runtime", _PROCESS_POLICIES, receipts=tasks))
    if not tasks:
        return tuple(result)
    result.extend((
        _descriptor("runtime", "execute_actions",
                    "Execute a sequential allowlisted batch of local actions; stops on error by default. Action tool values are native local action names, not capability IDs. Large batches or request_id use durable tasks; unexpectedly large completed results are retained without replay. Poll runtime.task_result, then page results as needed." + _BACKGROUND_RECEIPT_DESCRIPTION,
                    _object({"actions": _ACTIONS, "stop_on_error": {"type": "boolean", "default": True},
                              "request_id": deepcopy(_REQUEST_ID), "receipt_id": deepcopy(_RECEIPT_ID)}, ("actions",)),
                    "write_local", ("task", "batch", "批量执行")),
        _descriptor("runtime", "submit_task",
                    "Submit one local action or a batch to the persistent local TaskStore. Use task_result to poll and cancel_task to cancel. Optional client-generated request_id (32 lowercase hex characters) equals task_id; identical request retries in the same conversation do not execute again. No arbitrary capability IDs.",
                    {**_object({"actions": {"anyOf": [_ACTIONS, {"type": "null"}], "default": None},
                                "tool": {"type": ["string", "null"], "enum": [*sorted(EXECUTABLE_LOCAL_TOOLS), None], "default": None},
                                "arguments": {"type": ["object", "null"], "default": None},
                                "stop_on_error": {"type": "boolean", "default": True},
                                 "request_id": deepcopy(_REQUEST_ID)}),
                     "oneOf": [
                         {"required": ["actions"], "properties": {"actions": _ACTIONS, "tool": {"type": "null"}}},
                         {"required": ["tool", "arguments"], "properties": {"tool": {"type": "string"}, "arguments": {"type": "object"}, "actions": {"type": "null"}}},
                     ]},
                    "write_local", ("task", "background", "后台任务")),
        _descriptor("runtime", "task_result",
                    "Read persistent task or synchronous receipt state by task_id (including client receipt_id), including batch_checkpoint returned/uncertain/not-started indices and recovery queries. Use cursor for events, result_offset for action pages, or result_item/result_chunk_offset for retained JSON chunks; do not combine modes. Follow next_offset. Never replay uncertain actions or omitted payload. A failed task is a valid state read.",
                    _object({"task_id": {"type": "string"}, "cursor": {"type": ["integer", "null"], "default": None},
                             "wait_seconds": {"type": "number", "default": 0.0},
                             "result_offset": {"type": ["integer", "null"], "minimum": 0, "default": None},
                             "result_limit": {"type": "integer", "minimum": 1, "maximum": MAX_PAGE_ITEMS, "default": DEFAULT_PAGE_ITEMS},
                             "result_item": {"type": ["integer", "null"], "minimum": 0, "default": None},
                             "result_chunk_offset": {"type": "integer", "minimum": 0, "default": 0}}, ("task_id",)),
                    "read", ("task", "status", "任务状态"), action=False),
        _descriptor("runtime", "cancel_task", "Request cancellation by persistent task ID; no process ID is accepted.",
                    _object({"task_id": {"type": "string"}}, ("task_id",)),
                    "write_local", ("task", "cancel", "取消任务"), action=False),
    ))
    return tuple(result)


def submit_task_request(store, actions=None, tool=None, arguments=None, stop_on_error=True,
                        request_id=None):
    """Shared native submit validation; worker and persistence remain unchanged."""
    has_actions, has_tool = actions is not None, tool is not None
    if has_actions == has_tool:
        raise ValueError("Provide exactly one of actions or tool")
    if not isinstance(stop_on_error, bool):
        raise TypeError("stop_on_error must be a boolean")
    if has_actions:
        if not isinstance(actions, list):
            raise TypeError("actions must be a list")
        if not actions:
            raise ValueError("actions cannot be empty")
        for index, action in enumerate(actions):
            if not isinstance(action, dict):
                raise TypeError(f"actions[{index}] must be an object")
            if not isinstance(action.get("tool"), str) or not action["tool"]:
                raise ValueError(f"actions[{index}].tool must be a non-empty string")
            if not isinstance(action.get("arguments"), dict):
                raise TypeError(f"actions[{index}].arguments must be an object")
        request = {"actions": actions, "stop_on_error": stop_on_error}
    else:
        if not isinstance(tool, str) or not tool:
            raise ValueError("tool must be a non-empty string")
        if not isinstance(arguments, dict):
            raise TypeError("arguments must be an object")
        request = {"tool": tool, "arguments": arguments}
    return store.submit(request, request_id=request_id) if request_id is not None else store.submit(request)


def _accept_background(store, name, args):
    request_id = args.get("request_id")
    local_args = {key: value for key, value in args.items() if key != "request_id"}
    if name == "execute_actions":
        submitted = submit_task_request(store, **local_args, request_id=request_id)
    else:
        if name == "run_process":
            local_args.setdefault("timeout", SYNC_PROCESS_TIMEOUT_SECONDS)
        submitted = submit_task_request(store, tool=name, arguments=local_args, request_id=request_id)
    if submitted.get("status") == "error":
        return submitted
    task_id = submitted["task_id"]
    task_status = submitted.get("task_status", submitted["status"])
    return {
        "status": "accepted", "task_id": task_id,
        "task_status": task_status,
        "deduplicated": submitted.get("deduplicated", False),
        "execution_complete": task_status in {"completed", "failed", "cancelled"},
        "retry_safe": False,
        "next": {"capability_id": "runtime.task_result",
                 "arguments": {"task_id": task_id, "wait_seconds": 30}},
        "message": "Task accepted, not execution success. Query task_result; do not resubmit the command.",
    }


def register_native_local_handlers(broker, provider, policies, task_store_getter=None):
    for name in policies:
        async def handler(args: dict[str, Any], name=name):
            # Offload blocking I/O while preserving contextvars. The same
            # native callable performs every permission and steering check.
            try:
                if provider == "runtime" and requires_durable_execution(name, args):
                    if args.get("receipt_id") is not None:
                        raise ValueError("receipt_id requires a short synchronous call; use request_id for background execution")
                    if task_store_getter is None:
                        return {"status": "blocked", "reason": "background_task_unavailable",
                                "message": "Durable task storage is required; no command was started."}
                    return await asyncio.to_thread(_accept_background, task_store_getter(), name, args)
                receipt_id = args.get("receipt_id")
                # Only runtime process capabilities own the background request ID.
                # Core tools must keep rejecting unknown native arguments.
                controls = {"receipt_id", "request_id"} if provider == "runtime" else {"receipt_id"}
                args = {key: value for key, value in args.items() if key not in controls}
                if name == "run_process":
                    args.setdefault("timeout", SYNC_PROCESS_TIMEOUT_SECONDS)
                if task_store_getter is not None and supports_local_receipt(name, policies[name][0]):
                    return await asyncio.to_thread(task_store_getter().execute_synchronous,
                        {"tool": name, "arguments": args}, receipt_id)
                if receipt_id is not None:
                    raise ValueError("Synchronous receipt storage unavailable; no action executed")
                return await asyncio.to_thread(LOCAL_TOOL_FUNCTIONS[name], **args)
            except Exception as exc:
                if name == "run_process":
                    from execution.execution_runner_runtime import runner_failure_result
                    result = runner_failure_result(exc)
                    if result is not None:
                        return result
                raise
        broker.register_internal_handler(f"{provider}.{name}", handler)


def register_native_core_handlers(broker, task_store_getter=None):
    register_native_local_handlers(broker, "core", _FILE_POLICIES, task_store_getter)


def register_native_runtime_handlers(broker, task_store_getter=None):
    register_native_local_handlers(broker, "runtime", _PROCESS_POLICIES, task_store_getter)
    if task_store_getter is None:
        return

    async def batch(args):
        if requires_durable_execution("execute_actions", args):
            if args.get("receipt_id") is not None:
                raise ValueError("receipt_id requires a short synchronous call; use request_id for background execution")
            return await asyncio.to_thread(_accept_background, task_store_getter(), "execute_actions", args)
        local_args = {key: value for key, value in args.items() if key not in {"request_id", "receipt_id"}}
        local_args.setdefault("stop_on_error", True)
        return await asyncio.to_thread(task_store_getter().execute_synchronous, local_args, args.get("receipt_id"))

    async def submit(args):
        return await asyncio.to_thread(submit_task_request, task_store_getter(), **args)

    async def result(args):
        return await asyncio.to_thread(task_store_getter().get, **args)

    async def cancel(args):
        return await asyncio.to_thread(task_store_getter().cancel, **args)

    for name, handler in (("execute_actions", batch), ("submit_task", submit),
                          ("task_result", result), ("cancel_task", cancel)):
        broker.register_internal_handler(f"runtime.{name}", handler)
