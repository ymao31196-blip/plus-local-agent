"""Privacy-safe, bounded failure telemetry shared by PLA event producers.

No raw messages, arguments, file paths or provider-supplied strings are persisted.
Only locally chosen, fixed vocabulary values and bounded integer exit codes.
"""
from __future__ import annotations

from typing import Any


FAILURE_CLASSES = frozenset({
    "policy_denied", "validation_error", "missing_resource", "decode_error",
    "process_exit", "timeout", "cancelled", "dependency_error",
    "provider_error", "execution_error", "unknown_failure",
})
POLICY_REASONS = frozenset({
    "program_not_allowed", "root_access_denied", "protected_path",
    "outside_root", "confirmation_required", "transaction_required",
    "powershell_parameter_denied", "specialized_capability_required",
    "gate_hook_denied", "component_disabled", "policy_denied_other",
})


def _policy_reason(message: str, exception_name: str = "") -> str | None:
    # Only classify known policy messages; never store the message itself.
    m = message.casefold()
    if m.startswith("program not allowed:"):
        return "program_not_allowed"
    if ("permissionerror: skill is disabled" in m
            or "permissionerror: source is disabled" in m
            or m in {"skill is disabled", "source is disabled"}):
        return "component_disabled"
    if m.startswith("root ") and " does not allow " in m and " access" in m:
        return "root_access_denied"
    if m.startswith(("protected path", "path is protected")):
        return "protected_path"
    if m.startswith((
        "path outside ", "unc paths are not allowed",
        "diff path is outside ", "root path outside",
    )):
        return "outside_root"
    if "requires confirmation=" in m:
        return "confirmation_required"
    if "requires a transaction context" in m:
        return "transaction_required"
    if exception_name == "PowerShellValidationError" and (
        "not allowed" in m or "denied" in m
    ):
        return "powershell_parameter_denied"
    return None


def _exit_code(result: dict[str, Any]) -> int | None:
    value = result.get("returncode")
    # Keep only a signed, machine-sized integer; reject bool and supplied strings.
    if type(value) is int and -(2**31) <= value < 2**31:
        return value
    return None

_EDIT_FAILURE_DETAILS = frozenset({
    "office_document_ambiguous", "office_document_missing_or_ambiguous",
    "office_selector_conflict", "office_invalid_layout", "office_worksheet_not_found",
    "patch_format", "patch_context_mismatch", "hash_conflict",
    "text_not_found", "text_match_count", "edit_validation", "write_failed",
    "search_deadline", "search_budget", "search_incomplete",
    "runner_indeterminate", "runner_request_failed", "powershell_decode",
    "process_output_incomplete", "process_no_output",
    "capability_unavailable", "provider_indeterminate", "provider_queue_timeout", "legacy_provider_reply", "artifact_publication", "windows_powershell_inspection", "office_batch_publication", "skill_mutation_incomplete", "skill_index_sync",
    "discovery_revision_conflict", "skill_catalog_revision_conflict", "provider_contract_changed",
})
_CHANGESET_PHASES = frozenset({"preflight", "stage", "commit"})
_RUNNER_PHASES = frozenset({"submit", "result"})
_SEARCH_INCOMPLETE_REASONS = frozenset({
    "deadline", "scan_budget", "file_limit", "unreadable_scope",
    "backend_error", "backend_output_limit",
})


def _edit_exception(name: str, message: str) -> dict[str, Any] | None:
    """Use only fixed diagnostics; never retain the original error message."""
    if name == "ValueError" and message in {
        "Component registry changed; repeat discovery before paging",
        "Component registry changed; repeat discovery before expanding",
    }:
        return {"failure_class": "validation_error", "failure_detail": "discovery_revision_conflict"}
    if name == "ValueError" and message == "Skill catalog changed or unavailable; repeat discovery":
        return {"failure_class": "validation_error", "failure_detail": "skill_catalog_revision_conflict"}
    if name == "ProviderContractChanged":
        return {"failure_class": "validation_error", "failure_detail": "provider_contract_changed"}
    if name == "FileChangedSinceRead":
        return {"failure_class": "validation_error", "failure_detail": "hash_conflict"}
    if name == "PatchApplyError":
        detail = ("patch_context_mismatch" if message.startswith(
            ("patch target content does not match", "old newline marker does not match")
        ) else "patch_format")
        return {"failure_class": "validation_error", "failure_detail": detail}
    if name == "TextMatchError":
        detail = ("text_not_found" if message == "Target text not found"
                  or message.endswith(": Target text not found") else "text_match_count")
        return {"failure_class": "validation_error", "failure_detail": detail}
    return None



def _exception_diagnostic_base(exc: BaseException) -> dict[str, Any]:
    name = type(exc).__name__
    try:
        message = str(exc)
    except Exception:
        message = ""
    reason = _policy_reason(message, name)
    if reason is not None:
        return {"failure_class": "policy_denied", "policy_reason": reason}
    edit = _edit_exception(name, message)
    if edit is not None:
        return edit
    if message.casefold().startswith((
        "path does not exist:", "file does not exist:", "not a file:",
    )):
        return {"failure_class": "missing_resource"}
    if message.casefold().startswith((
        "@oai/artifact-tool is not available",
        "configured mcp tools are missing from provider",
    )):
        return {"failure_class": "dependency_error"}
    if isinstance(exc, PermissionError):
        return {"failure_class": "policy_denied", "policy_reason": "policy_denied_other"}
    if isinstance(exc, UnicodeError):
        return {"failure_class": "decode_error"}
    if isinstance(exc, (FileNotFoundError, NotADirectoryError)):
        return {"failure_class": "missing_resource"}
    if name == "RunnerExecutionIndeterminate":
        return {"failure_class": "execution_error", "failure_detail": "runner_indeterminate"}
    if name == "RunnerRequestFailed":
        return {"failure_class": "execution_error", "failure_detail": "runner_request_failed"}
    if name == "PowerShellValidationError" or isinstance(exc, (ValueError, TypeError, KeyError)):
        return {"failure_class": "validation_error"}
    if name == "ProviderBusyError":
        return {"failure_class": "timeout", "failure_detail": "provider_queue_timeout"}
    if name == "ProviderInvocationIndeterminate":
        return {"failure_class": "timeout" if getattr(exc, "timed_out", False) else "provider_error",
                "failure_detail": "provider_indeterminate"}
    if isinstance(exc, TimeoutError) or name in {"TimeoutExpired", "ProcessTimeout"}:
        return {"failure_class": "timeout"}
    if name in {"TaskCancelled", "CancelledError"}:
        return {"failure_class": "cancelled"}
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return {"failure_class": "dependency_error"}
    if name in {"ToolError", "McpException", "MCPError"}:
        return {"failure_class": "provider_error"}
    return {"failure_class": "execution_error"}

# Fixed vocabulary: never record URLs, hostnames, paths or exception messages.
_NETWORK_STAGES = frozenset({
    "dns", "proxy_connect", "tls_handshake", "response_headers", "body",
})


def exception_diagnostic(exc: BaseException) -> dict[str, Any]:
    output = _exception_diagnostic_base(exc)
    stage = getattr(exc, "network_stage", None)
    if type(stage) is str and stage in _NETWORK_STAGES:
        output["network_stage"] = stage
    return output


# Exact, reviewed pre-write WPS bridge messages. Never persist the text itself.
_OFFICE_INPUT_ERRORS = {
    "document_missing_or_ambiguous": (
        "validation_error", "Office target missing or ambiguous. Use the open-document list and an exact full path.",
    ),
    "selector_conflict": (
        "validation_error", "Conflicting document selectors: targetDocument and legacy name",
    ),
    "invalid_layout": (
        "validation_error", "Blank layout cannot receive title/content placeholders",
    ),
    "worksheet_not_found": (
        "missing_resource", "Worksheet not found or no active worksheet in target workbook",
    ),
}


def _office_input_diagnostic(result: dict[str, Any]) -> dict[str, Any] | None:
    capability_id = result.get("capability_id")
    if (result.get("provider_id") != "office" or not isinstance(capability_id, str)
            or not capability_id.startswith("office.wps_") or result.get("is_error") is not True):
        return None
    data = result.get("data")
    if isinstance(data, dict) and (
        data.get("status") in ("partial", "indeterminate") or data.get("batch") is not None
    ):
        return None
    content = result.get("content")
    if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict):
        return None
    item = content[0]
    message = item.get("text")
    if (item.get("type") != "text" or not isinstance(message, str) or len(message) > 2048
            or "Batch failed at [" in message or "\n" in message or "\r" in message):
        return None
    # The TS handler can prefix its own error label; the reviewed bridge suffix
    # contains no document-controlled data.
    for name, (classification, suffix) in _OFFICE_INPUT_ERRORS.items():
        if message.endswith(f"Office input [{name}]: {suffix}"):
            return {"failure_class": classification, "failure_detail": f"office_{name}"}
    for kind in ("Excel", "Word", "PPT"):
        suffix = (f"Office input [document_ambiguous]: Ambiguous {kind} target: "
                  "multiple documents are open. Specify targetDocument using exact name or full path.")
        if message.endswith(suffix):
            return {"failure_class": "validation_error", "failure_detail": "office_document_ambiguous"}
    return None


def _result_diagnostic_base(result: Any) -> dict[str, Any]:
    """Classify a failed structured tool result without retaining its contents."""
    if not isinstance(result, dict):
        return {"failure_class": "unknown_failure"}

    office = _office_input_diagnostic(result)
    if office is not None:
        return office
    nested = result.get("data") if isinstance(result.get("data"), dict) else result
    status = nested.get("status", result.get("status"))
    error_info = nested.get("error")
    if isinstance(error_info, dict):
        if error_info.get("type") == "OfficeBatchPublicationError":
            return {"failure_class": "execution_error", "failure_detail": "office_batch_publication"}
        if error_info.get("type") == "SkillMutationIncomplete":
            return {"failure_class": "execution_error", "failure_detail": "skill_mutation_incomplete"}
        if error_info.get("type") == "SkillIndexSyncError":
            return {"failure_class": "provider_error", "failure_detail": "skill_index_sync"}
        if error_info.get("type") == "ArtifactPublicationError":
            return {"failure_class": "execution_error", "failure_detail": "artifact_publication"}
        if error_info.get("type") == "WindowsPowerShellInspectionError":
            shell = nested.get("powershell")
            return {"failure_class": "timeout" if isinstance(shell, dict) and shell.get("timed_out") else "provider_error",
                    "failure_detail": "windows_powershell_inspection"}
        if error_info.get("type") == "LegacyProviderError":
            return {"failure_class": "provider_error", "failure_detail": "legacy_provider_reply"}
        if error_info.get("type") == "ProviderContractChanged" and nested.get("request_submitted") is False:
            return {"failure_class": "validation_error", "failure_detail": "provider_contract_changed"}
        if error_info.get("type") == "ProviderBusyError" and nested.get("request_submitted") is False:
            return {"failure_class": "timeout", "failure_detail": "provider_queue_timeout"}
        if error_info.get("type") == "ProviderInvocationIndeterminate" and nested.get("retry_safe") is False:
            return {"failure_class": "timeout" if nested.get("timeout") is True else "provider_error",
                    "failure_detail": "provider_indeterminate"}
    reason = nested.get("incomplete_reason")
    if isinstance(reason, str) and reason in _SEARCH_INCOMPLETE_REASONS:
        detail = ("search_deadline" if reason == "deadline" else
                  "search_budget" if reason in {"scan_budget", "file_limit", "backend_output_limit"}
                  else "search_incomplete")
        return {"failure_class": "timeout" if reason == "deadline" else "execution_error",
                "failure_detail": detail}
    if status == "blocked":
        reason = nested.get("reason", result.get("reason"))
        policy_reason = (
            "specialized_capability_required"
            if reason == "specialized_capability_required"
            else "policy_denied_other"
        )
        return {"failure_class": "policy_denied", "policy_reason": policy_reason}
    if result.get("timeout") is True or nested.get("timeout") is True or status == "timeout":
        return {"failure_class": "timeout"}
    if status == "cancelled":
        return {"failure_class": "cancelled"}

    error = result.get("error")
    if not isinstance(error, dict):
        error = nested.get("error")
    if isinstance(error, dict):
        error_name = error.get("type")
        message = error.get("message", "")
        if isinstance(error_name, str) and isinstance(message, str):
            reason = _policy_reason(message, error_name)
            if reason:
                return {"failure_class": "policy_denied", "policy_reason": reason}
            if error_name == "RunnerExecutionIndeterminate":
                return {"failure_class": "execution_error", "failure_detail": "runner_indeterminate"}
            if error_name == "RunnerRequestFailed":
                remote = error.get("remote_error_type")
                classification = {
                    "FileNotFoundError": "missing_resource", "PermissionError": "policy_denied",
                    "ValueError": "validation_error", "TypeError": "validation_error",
                    "TimeoutError": "timeout", "UnicodeDecodeError": "decode_error",
                }.get(remote if isinstance(remote, str) else "", "execution_error")
                output = {"failure_class": classification, "failure_detail": "runner_request_failed"}
                if classification == "policy_denied":
                    output["policy_reason"] = "policy_denied_other"
                return output
            if error_name == "PowerShellOutputDecodeError":
                return {"failure_class": "decode_error", "failure_detail": "powershell_decode"}
            edit = _edit_exception(error_name, message)
            if edit is not None:
                return edit
            if message.casefold().startswith(("existing file required:", "file does not exist:", "not a file:", "path does not exist:")):
                return {"failure_class": "missing_resource"}
            if error_name in {"ValueError", "TypeError", "KeyError"}:
                detail = {"failure_detail": "edit_validation"} if isinstance(nested.get("failed_phase"), str) and nested["failed_phase"] in _CHANGESET_PHASES else {}
                return {"failure_class": "validation_error", **detail}
            if error_name in {"OSError", "IOError", "FileExistsError"}:
                detail = {"failure_detail": "write_failed"} if isinstance(nested.get("failed_phase"), str) and nested["failed_phase"] in {"stage", "commit"} else {}
                return {"failure_class": "execution_error", **detail}
        known = {
            "UnknownLocalTool": "validation_error",
            "ValidationError": "validation_error",
            "ProcessTimeout": "timeout",
            "TaskCancelled": "cancelled",
            "ProcessExitError": "process_exit",
            "SpecializedCapabilityRequired": "policy_denied",
            "ActionBlocked": "policy_denied",
            "PermissionError": "policy_denied",
            "PowerShellValidationError": "policy_denied",
            "FileNotFoundError": "missing_resource",
            "UnicodeDecodeError": "decode_error",
            "UnicodeError": "decode_error",
        }
        classification = known.get(error_name) if isinstance(error_name, str) else None
        if classification is not None:
            output = {"failure_class": classification}
            if classification == "policy_denied":
                if error_name == "SpecializedCapabilityRequired":
                    output["policy_reason"] = "specialized_capability_required"
                elif error_name == "PowerShellValidationError":
                    output["policy_reason"] = "powershell_parameter_denied"
                else:
                    output["policy_reason"] = "policy_denied_other"
            code = _exit_code(nested) if "returncode" in nested else _exit_code(result)
            if code is not None and classification == "process_exit":
                output["exit_code"] = code
            return output

    code = _exit_code(nested) if "returncode" in nested else _exit_code(result)
    if code is not None and code != 0:
        return {"failure_class": "process_exit", "exit_code": code}
    if status == "not_ready":
        return {"failure_class": "dependency_error"}
    if result.get("is_error") is True:
        return {"failure_class": "provider_error"}
    if status == "precondition_failed":
        return {"failure_class": "validation_error"}
    if (isinstance(status, str) and status in {"failed", "error", "partial", "indeterminate"}
            or nested.get("ok") is False
            or nested.get("success") is False):
        return {"failure_class": "execution_error"}
    return {"failure_class": "unknown_failure"}


def result_diagnostic(result: Any) -> dict[str, Any]:
    output = _result_diagnostic_base(result)
    if isinstance(result, dict):
        nested = result.get("data") if isinstance(result.get("data"), dict) else result
        capture = nested.get("output_capture")
        if isinstance(capture, dict):
            if capture.get("status") == "incomplete":
                output["failure_detail"] = "process_output_incomplete"
            elif (capture.get("status") == "complete" and capture.get("empty") is True
                  and output.get("failure_class") == "process_exit"):
                output["failure_detail"] = "process_no_output"
        phase = nested.get("failed_phase")
        if isinstance(phase, str) and phase in _CHANGESET_PHASES:
            output["failed_phase"] = phase
        runner_phase = nested.get("runner_phase")
        if isinstance(runner_phase, str) and runner_phase in _RUNNER_PHASES:
            output["runner_phase"] = runner_phase
    return output


def failure_projection(payload: Any) -> dict[str, Any]:
    """Whitelist untrusted legacy event payloads for public activity projections."""
    if not isinstance(payload, dict):
        return {}
    failure_class = payload.get("failure_class")
    if not isinstance(failure_class, str) or failure_class not in FAILURE_CLASSES:
        return {}
    output: dict[str, Any] = {"failure_class": failure_class}
    reason = payload.get("policy_reason")
    if failure_class == "policy_denied" and isinstance(reason, str) and reason in POLICY_REASONS:
        output["policy_reason"] = reason
    code = payload.get("exit_code")
    if failure_class == "process_exit" and type(code) is int and -(2**31) <= code < 2**31:
        output["exit_code"] = code
    stage = payload.get("network_stage")
    if type(stage) is str and stage in _NETWORK_STAGES:
        output["network_stage"] = stage
    detail = payload.get("failure_detail")
    if isinstance(detail, str) and detail in _EDIT_FAILURE_DETAILS | {"provider_queue_timeout"}:
        output["failure_detail"] = detail
    if payload.get("failure_stage") == "preflight":
        output["failure_stage"] = "preflight"
    phase = payload.get("failed_phase")
    if isinstance(phase, str) and phase in _CHANGESET_PHASES:
        output["failed_phase"] = phase
    runner_phase = payload.get("runner_phase")
    if isinstance(runner_phase, str) and runner_phase in _RUNNER_PHASES:
        output["runner_phase"] = runner_phase
    return output
