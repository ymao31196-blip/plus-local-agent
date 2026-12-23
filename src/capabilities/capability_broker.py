"""Capability invocation broker for PLA v0.13.

The broker validates availability, confirmation policy, JSON arguments, and
optional artifact contracts before delegating a single provider call. It never
plans follow-up calls.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
import hashlib
import inspect
import json
from pathlib import Path
import re
from typing import Any, Callable
from uuid import uuid4

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from artifacts.artifact_runtime import ArtifactInvocation
from capabilities.capability_registry import CapabilityRegistry
from capabilities.office_transfer_cache import CACHE_TOOLS, OfficeTransferCache
from runtime.event_runtime import EventStore
from runtime.conversation_activity import current_conversation_number
from runtime.activity_runtime import result_failed, _safe_program_name
from runtime.failure_diagnostics import exception_diagnostic, result_diagnostic
from hooks.observer_hook_runtime import ObserverHookRuntime
from hooks.gate_hook_runtime import GateHookRuntime
from mcp_runtime.mcp_client_manager import (
    MCPClientManager, ProviderBusyError, ProviderInvocationIndeterminate,
    APPROVED_CONTRACT, ProviderContractChanged, contract_fingerprint, check_approved_contract,
)
from runtime.runtime_context import INVOCATION_TRACE, InvocationTrace
from runtime.sync_receipt import SynchronousResult


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json", by_alias=True)
    return repr(value)


_SEMANTIC_FAILURE_STATUSES = {
    "failed", "error", "timeout", "precondition_failed", "blocked",
    "not_ready", "partial", "cancelled", "indeterminate",
}
# These operations observe existing state rather than performing the observed
# work. A terminal failure of that work is not a failed query.
_STATE_OBSERVATION_CAPABILITIES = {
    "runtime.task_result", "runtime.cancel_task",
    "runtime.execution_runner_result", "runtime.restart_status",
    "runtime.desktop_install_status", "windows.service_control_status",
    "core.transaction_get", "core.capability_route",
    "windows.service_control_preflight",
    "runtime.lifecycle_status", "runtime.browser_status",
    # Backend readiness and prior elevation-worker outcomes are observations.
    # Actual install/uninstall invocations still use normal failure semantics.
    "computer.status", "software-migration.elevation_broker_status",
    "software-migration.elevated_install_status",
    "software-migration.elevated_uninstall_status",
}
# Only bounded, recognized state labels are safe to put in audit events.
_OBSERVED_STATE_LABELS = _SEMANTIC_FAILURE_STATUSES | {
    "completed", "ready", "degraded", "queued", "running", "stopped",
    "missing", "external_pending", "pending_external", "pending",
}


def _stable_sha256(value: Any) -> str:
    serialized = json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=repr,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _semantic_result_status(result: dict[str, Any], capability_id: str | None = None) -> str:
    top = result.get("status")
    if isinstance(top, str) and top in _SEMANTIC_FAILURE_STATUSES:
        return top
    if result.get("is_error") is True:
        return "failed"
    data = result.get("data")
    if isinstance(data, dict):
        if (capability_id or result.get("capability_id")) in _STATE_OBSERVATION_CAPABILITIES:
            return "error" if data.get("status") == "error" else str(top or "completed")
        nested = data.get("status")
        if isinstance(nested, str) and nested in _SEMANTIC_FAILURE_STATUSES:
            return nested
        if data.get("timeout") is True:
            return "timeout"
        if data.get("ok") is False or data.get("success") is False:
            return "failed"
        if (capability_id or result.get("capability_id")) in {
            "computer.activate", "computer.click", "computer.focus", "computer.invoke",
            "computer.press", "computer.reveal", "computer.scroll", "computer.set_value",
            "computer.type", "computer.screenshot", "computer.wait",
        } and (nested == "not_matched" or (
            type(data.get("returncode")) is int and data["returncode"] != 0
        )):
            return "failed"
        if isinstance(nested, str) and nested:
            return nested
    return str(top or "completed")


def _semantic_failed(result: dict[str, Any], capability_id: str | None = None) -> bool:
    return _semantic_result_status(result, capability_id) in _SEMANTIC_FAILURE_STATUSES


def _public_artifact(metadata: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "artifact_id",
        "name",
        "mime_type",
        "size",
        "sha256",
        "created_at",
        "expires_at",
        "source_provider",
        "source_capability",
        "parent_artifacts",
        "provenance",
    )
    return {key: metadata.get(key) for key in keys}


from runtime.paths import data_root

PROJECT_ROOT = data_root()
_BROWSER_DOWNLOAD_PROVIDER_ID = "browser"
_BROWSER_DOWNLOAD_REMOTE_NAME = "browser_click"


def _approved_result_path_root(specification: dict[str, Any]) -> Path:
    root = specification.get("root")
    if not isinstance(root, str) or not root:
        raise ValueError("Result path specification is missing a valid root")
    approved_root = (PROJECT_ROOT / root).resolve()
    try:
        approved_root.relative_to(PROJECT_ROOT)
    except ValueError as exc:
        raise ValueError("Result path root escapes PLA project") from exc
    return approved_root


def _provider_invocation_failure(
    descriptor: dict[str, Any], capability_id: str,
    exc: ProviderBusyError | ProviderInvocationIndeterminate,
    *, provider_recovery: dict[str, Any] | None = None,
) -> dict[str, Any]:
    busy = isinstance(exc, ProviderBusyError)
    message = (
        "Provider queue was busy; this request was not submitted."
        if busy else
        "No terminal provider response. The operation may have taken effect; "
        "inspect the target before retrying. No automatic replay was attempted."
    )
    data: dict[str, Any] = {
        "status": "timeout" if busy else "indeterminate",
        "timeout": busy or getattr(exc, "timed_out", False),
        "request_submitted": False if busy else None,
        "execution_complete": False if busy else None,
        "retry_safe": busy,
        "error": {"type": type(exc).__name__, "message": message},
    }
    if provider_recovery is not None:
        data["provider_recovery"] = provider_recovery
        data["artifact_attribution_verified"] = False
        data["recovery_note"] = (
            "Transport recovery does not verify the prior operation or identify its files. "
            "No shared-directory file was imported or removed."
        )
    return {
        "status": data["status"], "provider_id": descriptor["provider_id"],
        "capability_id": capability_id, "remote_name": descriptor["remote_name"],
        "data": data, "content": [{"type": "text", "text": message}],
        "artifacts": [], "is_error": True,
    }


# Source-reviewed legacy Windows Management functions return errors as plain
# strings, not protocol exceptions. Scope matching to those exact tools and
# leading phrases; document/page text from other providers is never parsed.
_WINDOWS_LEGACY_ERROR_PREFIXES = {
    "get_process_details": ("Error: No process found", "Error: Access denied", "Error getting process details:"),
    "get_process_tree": ("Error: No process found", "Error building process tree:"),
    "list_env_vars": ("Error: scope must be", "Error reading environment variables:"),
    "get_gpu_details": ("Error retrieving GPU details:",),
    "get_gpu_usage": ("Error fetching GPU usage:",),
    "list_services": ("Error: psutil.win_service_iter",),
    "analyze_directory_space": ("Error: Directory ", "Error: Permission denied"),
}
_WINDOWS_LEGACY_UNVERIFIED = {
    "get_smart_disk_health": "No disk health data returned.",
    "get_volume_health": "No volume health data returned.",
    "get_windows_update_status": "No Windows Update status returned.",
    "get_security_status": "No security status returned.",
}


def _windows_legacy_outcome(
    capability_id: str, data: Any, content: list[dict[str, Any]],
    arguments: dict[str, Any],
) -> dict[str, Any] | None:
    if not capability_id.startswith("windows-management."):
        return None
    name = capability_id.split(".", 1)[1]
    if isinstance(data, dict) and isinstance(data.get("powershell"), dict):
        if data.get("status") in {"partial", "failed"}:
            return None
    text = data if isinstance(data, str) else None
    if isinstance(data, dict) and isinstance(data.get("result"), str):
        text = data["result"]
    if text is None and len(content) == 1 and content[0].get("type") == "text":
        text = content[0].get("text")
    if not isinstance(text, str):
        if name != "uninstall_software":
            return None
        text = ""
    text = text.strip()
    if any(text.startswith(prefix) for prefix in _WINDOWS_LEGACY_ERROR_PREFIXES.get(name, ())):
        return {"status": "failed", "result": data, "error": {"type": "LegacyProviderError",
                "message": "Provider returned a reviewed failure message; see original content"}}
    if name in _WINDOWS_LEGACY_UNVERIFIED and text == _WINDOWS_LEGACY_UNVERIFIED[name]:
        return {"status": "partial", "result": data, "error": {"type": "LegacyProviderError",
                "message": "Provider returned no verified health data"}}
    if name == "uninstall_software":
        # The upstream Start-Process wrapper neither propagates the child exit
        # code nor verifies registry removal. Its launch message is not proof.
        if text.startswith(("No uninstall entry found", "Query matched ", "No uninstall command is available",
                            "Uninstaller returned exit code ")):
            return {"status": "failed", "result": data, "retry_safe": False,
                    "error": {"type": "LegacyProviderError", "message": "Uninstall was rejected or failed; inspect original content"}}
        if arguments.get("dry_run", True) is False:
            return {"status": "indeterminate", "result": data, "retry_safe": False,
                    "execution_complete": None, "error": {"type": "LegacyProviderError",
                    "message": "Uninstaller outcome was not verified; inspect installed software before retrying"}}
        if not text.startswith("Dry run. Would uninstall "):
            return {"status": "failed", "result": data,
                    "error": {"type": "LegacyProviderError", "message": "Uninstall preview was not confirmed"}}
    return None


def _external_reply_outcome(capability_id: str, content: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Reviewed exact provider reply contracts, never inspect document body text."""
    if capability_id == "qmd-pilot.multi_get":
        # QMD 2.8.3 emits errors and skipped entries as top-level TextContent;
        # retrieved documents are ResourceContent, not these control messages.
        texts = [item.get("text", "") for item in content if item.get("type") == "text"]
        errors = sum(isinstance(t, str) and t.startswith("Errors:\n") for t in texts)
        skipped = sum(isinstance(t, str) and t.startswith("[SKIPPED: ") and t.endswith("]") for t in texts)
        if errors or skipped:
            return {"status": "partial", "complete": False,
                    "retrieved_count": sum(i.get("type") == "resource" for i in content),
                    "error_blocks": errors, "skipped_count": skipped,
                    "error": {"type": "LegacyProviderError",
                              "message": "QMD returned incomplete results; inspect original content"}}
    if capability_id in {
        "drawio-official-mcp.open_drawio_xml", "drawio-official-mcp.open_drawio_csv",
        "drawio-official-mcp.open_drawio_mermaid",
    }:
        # draw.io 1.10.0 creates a URL and launches a detached process; an
        # asynchronous spawn failure is logged, not returned. Keep the URL.
        prefix = "Draw.io Editor URL:\n"
        claim = "\n\nThe diagram has been opened in your default browser."
        for item in content:
            t = item.get("text")
            if item.get("type") != "text" or not isinstance(t, str) or not t.startswith(prefix) or claim not in t:
                continue
            url, _, notes = t[len(prefix):].partition(claim)
            item["text"] = prefix + url + "\n\nBrowser launch requested; actual editor opening/rendering not verified." + notes
            return {"status": "indeterminate", "editor_url": url,
                    "browser_open_verified": False, "retry_safe": False,
                    "execution_complete": None,
                    "error": {"type": "LegacyProviderError",
                              "message": "Editor URL generated; inspect browser before retrying"}}
    return None


class CapabilityBroker:
    def __init__(
        self,
        registry: CapabilityRegistry,
        mcp_clients: MCPClientManager,
        event_store: EventStore | None = None,
        observer_hooks: ObserverHookRuntime | None = None,
        gate_hooks: GateHookRuntime | None = None,
    ) -> None:
        self._registry = registry
        self._mcp_clients = mcp_clients
        self._event_store = event_store
        self._observer_hooks = observer_hooks
        self._gate_hooks = gate_hooks
        self._internal_handlers: dict[str, Callable[[dict[str, Any]], Any]] = {}
        self._office_transfer_cache = OfficeTransferCache()

    def register_internal_handler(
        self,
        capability_id: str,
        handler: Callable[[dict[str, Any]], Any],
    ) -> None:
        if not isinstance(capability_id, str) or not capability_id:
            raise ValueError("capability_id must be a non-empty string")
        if not callable(handler):
            raise TypeError("handler must be callable")
        if capability_id in self._internal_handlers:
            raise ValueError(f"Internal handler already registered: {capability_id}")
        self._internal_handlers[capability_id] = handler

    def _browser_provider_needs_recovery(self, exc: Exception) -> bool:
        if isinstance(exc, (ProviderBusyError, ProviderContractChanged)):
            return False
        try:
            state = self._mcp_clients.provider_status(
                _BROWSER_DOWNLOAD_PROVIDER_ID
            )
        except Exception:
            state = None
        if isinstance(state, dict) and state.get("state") != "ready":
            return True

        message = str(exc).casefold()
        return any(
            marker in message
            for marker in (
                "sse stream ended",
                "targetclosederror",
                "target page, context or browser has been closed",
                "connection closed",
                "connection reset",
                "cannot read properties of undefined (reading 'url')",
            )
        )

    async def _restore_browser_provider_after_failure(self) -> dict[str, Any]:
        try:
            from browser.browser_runtime import start_browser_runtime

            runtime_state = await asyncio.to_thread(start_browser_runtime)
            provider_state = await self._mcp_clients.discover_provider(
                _BROWSER_DOWNLOAD_PROVIDER_ID,
                force=True,
            )
            return {
                "ok": bool(
                    runtime_state.get("ready")
                    and provider_state.get("state") == "ready"
                ),
                "runtime_ready": bool(runtime_state.get("ready")),
                "provider_state": provider_state.get("state"),
            }
        except Exception as exc:
            return {
                "ok": False,
                "error_type": type(exc).__name__,
                "error_message": str(exc)[:500],
            }

    def _validated_descriptor_and_arguments(
        self,
        capability_id: str,
        arguments: dict[str, Any],
        confirmation: str | None,
        transaction_context: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if not isinstance(arguments, dict):
            raise TypeError("arguments must be an object")

        descriptor = deepcopy(self._registry.describe(capability_id))
        if not descriptor["available"]:
            raise ValueError(f"Capability is unavailable: {capability_id}")

        if descriptor["requires_confirmation"] and confirmation != "INVOKE":
            raise PermissionError(
                f"Capability {capability_id} requires confirmation='INVOKE'"
            )
        if descriptor.get("requires_transaction") and not transaction_context:
            raise PermissionError(
                f"Capability {capability_id} requires a transaction context"
            )

        contract = descriptor.get("artifact_contract") or {}
        managed_output_paths = contract.get("output_paths", {})
        if managed_output_paths and not isinstance(managed_output_paths, dict):
            raise ValueError(f"Invalid artifact output path contract: {capability_id}")
        for field in managed_output_paths:
            if field in arguments:
                raise ValueError(
                    f"Argument {field!r} for {capability_id} is managed by PLA"
                )

        for field in contract.get("inputs", []):
            if field not in arguments:
                raise ValueError(
                    f"Artifact argument {field!r} is required for {capability_id}"
                )

        validation_schema = deepcopy(descriptor["input_schema"])
        required = validation_schema.get("required")
        if isinstance(required, list) and managed_output_paths:
            validation_schema["required"] = [
                field for field in required if field not in managed_output_paths
            ]

        try:
            validator = Draft202012Validator(validation_schema)
        except SchemaError as exc:
            raise ValueError(
                f"Capability input schema is invalid: {capability_id}"
            ) from exc

        provider_arguments = deepcopy(arguments)
        # Only reviewed, explicitly opted-in public defaults are materialized.
        for name in descriptor.get("materialize_defaults", ()):
            provider_arguments.setdefault(
                name, deepcopy(validation_schema["properties"][name]["default"])
            )
        errors = sorted(
            validator.iter_errors(provider_arguments),
            key=lambda error: tuple(str(part) for part in error.absolute_path),
        )
        if errors:
            first = errors[0]
            location = ".".join(str(part) for part in first.absolute_path) or "<root>"
            raise ValueError(
                f"Invalid arguments for {capability_id} at {location}: {first.message}"
            )
        return descriptor, provider_arguments

    def validate_invocation(
        self,
        capability_id: str,
        arguments: dict[str, Any],
        *,
        confirmation: str | None = None,
        transaction_context: bool = False,
    ) -> dict[str, Any]:
        """Validate one capability call without invoking the provider."""
        descriptor, _ = self._validated_descriptor_and_arguments(
            capability_id,
            arguments,
            confirmation,
            transaction_context,
        )
        return descriptor

    def _emit_runtime_event(
        self,
        event_type: str,
        descriptor: dict[str, Any],
        capability_id: str,
        *,
        correlation_id: str,
        causation_id: str | None,
        transaction_id: str | None,
        payload: dict[str, Any],
    ) -> dict[str, Any] | None:
        if self._event_store is None:
            return None
        control_tags = {"event-control", "hook-control", "gate-control"}
        if control_tags.intersection(set(descriptor.get("tags") or [])):
            return None
        try:
            event_payload = dict(payload)
            conversation_number = current_conversation_number()
            if conversation_number is not None:
                event_payload["conversation_number"] = conversation_number
            event = self._event_store.emit(
                event_type,
                source="capability_broker",
                subject=capability_id,
                correlation_id=correlation_id,
                causation_id=causation_id,
                capability_id=capability_id,
                provider_id=descriptor.get("provider_id"),
                transaction_id=transaction_id,
                payload=event_payload,
            )
        except Exception:
            # The event plane is observability, not the source of capability
            # correctness. Event persistence failures must not alter the
            # selected capability's execution semantics.
            return None

        if self._observer_hooks is not None:
            try:
                self._observer_hooks.dispatch(event)
            except Exception:
                # Observer hooks are fail-open in Phase 2 and can never change
                # the selected capability path.
                pass
        return event

    async def invoke(
        self,
        capability_id: str,
        arguments: dict[str, Any],
        *,
        confirmation: str | None = None,
        transaction_context: bool = False,
        transaction_id: str | None = None,
        expected_contract_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        if transaction_id is not None:
            if not transaction_context:
                raise ValueError("transaction_id requires transaction_context=True")
            if (
                not isinstance(transaction_id, str)
                or not transaction_id.strip()
                or "\x00" in transaction_id
                or len(transaction_id.strip()) > 128
            ):
                raise ValueError("transaction_id must be a bounded non-empty string")
            transaction_id = transaction_id.strip()
        try:
            descriptor, provider_arguments = self._validated_descriptor_and_arguments(
                capability_id,
                arguments,
                confirmation,
                transaction_context,
            )
        except (PermissionError, ValueError, TypeError) as exc:
            # Record only known capabilities; do not persist rejected values.
            try:
                known_descriptor = self._registry.describe(capability_id)
                diagnostic = exception_diagnostic(exc)
                if isinstance(exc, PermissionError):
                    event_type = "capability.policy_denied"
                else:
                    event_type = "capability.failed"
                    diagnostic["failure_stage"] = "preflight"
                    if not known_descriptor["available"]:
                        diagnostic["failure_class"] = "dependency_error"
                        diagnostic["failure_detail"] = "capability_unavailable"
                self._emit_runtime_event(
                    event_type, known_descriptor, capability_id,
                    correlation_id=uuid4().hex, causation_id=None,
                    transaction_id=transaction_id,
                    payload=diagnostic,
                )
            except Exception:
                pass  # Telemetry cannot change enforcement or invocation.
            raise
        approved_fingerprint = contract_fingerprint(descriptor)
        if expected_contract_fingerprint is not None and approved_fingerprint != expected_contract_fingerprint:
            raise ProviderContractChanged()
        correlation_id = uuid4().hex
        arguments_sha256 = _stable_sha256(provider_arguments)
        control_tags = {"event-control", "hook-control", "gate-control"}
        if (
            self._gate_hooks is not None
            and not control_tags.intersection(set(descriptor.get("tags") or []))
        ):
            gate_context = {
                "correlation_id": correlation_id,
                "capability_id": capability_id,
                "provider_id": descriptor.get("provider_id"),
                "risk_level": descriptor.get("risk_level"),
                "tags": list(descriptor.get("tags") or []),
                "requires_confirmation": bool(descriptor.get("requires_confirmation")),
                "confirmation_supplied": confirmation == "INVOKE",
                "requires_transaction": bool(descriptor.get("requires_transaction")),
                "transaction_context": bool(transaction_context),
                "transaction_id": transaction_id,
                "arguments_sha256": arguments_sha256,
                "argument_keys": sorted(provider_arguments),
                "arguments": deepcopy(provider_arguments),
            }
            try:
                gate_result = self._gate_hooks.evaluate(gate_context)
            except Exception:
                gate_result = {
                    "decision": "deny",
                    "deny_hook_ids": ["__gate_runtime__"],
                    "persistence_failed": True,
                    "records": [],
                }

            if gate_result.get("decision") == "deny":
                reason_codes = [
                    item.get("reason_code")
                    for item in gate_result.get("records", [])
                    if isinstance(item, dict)
                    and item.get("decision") == "deny"
                    and item.get("reason_code")
                ]
                if gate_result.get("persistence_failed"):
                    reason_codes.append("gate_decision_persistence_failed")
                self._emit_runtime_event(
                    "capability.gate_denied",
                    descriptor,
                    capability_id,
                    correlation_id=correlation_id,
                    causation_id=None,
                    transaction_id=transaction_id,
                    payload={
                        "arguments_sha256": arguments_sha256,
                        "deny_hook_ids": list(gate_result.get("deny_hook_ids") or []),
                        "reason_codes": reason_codes,
                        "persistence_failed": bool(gate_result.get("persistence_failed")),
                        "failure_class": "policy_denied",
                        "policy_reason": "gate_hook_denied",
                    },
                )
                raise PermissionError(
                    f"Capability {capability_id} denied by Gate Hook policy"
                )

        before = self._emit_runtime_event(
            "capability.before_invoke",
            descriptor,
            capability_id,
            correlation_id=correlation_id,
            causation_id=None,
            transaction_id=transaction_id,
            payload={
                "arguments_sha256": arguments_sha256,
                "argument_keys": sorted(provider_arguments),
                **({"program": label} if capability_id == "runtime.run_process"
                   and (label := _safe_program_name(provider_arguments.get("program"))) else {}),
                "risk_level": descriptor.get("risk_level"),
                "requires_confirmation": bool(
                    descriptor.get("requires_confirmation")
                ),
                "confirmation_supplied": confirmation == "INVOKE",
                "requires_transaction": bool(
                    descriptor.get("requires_transaction")
                ),
                "transaction_context": bool(transaction_context),
            },
        )
        causation_id = before.get("event_id") if before else None

        trace_token = INVOCATION_TRACE.set(
            InvocationTrace(
                correlation_id=correlation_id,
                causation_id=causation_id,
                capability_id=capability_id,
                transaction_id=transaction_id,
            )
        )
        contract_token = APPROVED_CONTRACT.set((
            self._registry, capability_id, descriptor["provider_id"], approved_fingerprint,
        ))
        try:
            check_approved_contract()
            result = await self._invoke_without_events(
                descriptor,
                provider_arguments,
                transaction_context=transaction_context,
            )
        except ProviderContractChanged as exc:
            message = str(exc)
            result = {
                "status": "failed", "provider_id": descriptor["provider_id"],
                "capability_id": capability_id, "remote_name": descriptor["remote_name"],
                "data": {
                    "status": "failed", "request_submitted": False,
                    "execution_complete": False, "retry_safe": False,
                    "retry_after_rediscovery": True,
                    "error": {"type": "ProviderContractChanged", "message": message},
                },
                "content": [{"type": "text", "text": message}], "artifacts": [], "is_error": True,
            }
        except (Exception, asyncio.CancelledError) as exc:
            self._emit_runtime_event(
                "capability.failed",
                descriptor,
                capability_id,
                correlation_id=correlation_id,
                causation_id=causation_id,
                transaction_id=transaction_id,
                payload={
                    "arguments_sha256": arguments_sha256,
                    "exception_type": type(exc).__name__,
                    "message_sha256": hashlib.sha256(
                        str(exc).encode("utf-8", errors="replace")
                    ).hexdigest(),
                    "message_length": len(str(exc)),
                    **exception_diagnostic(exc),
                },
            )
            raise
        finally:
            APPROVED_CONTRACT.reset(contract_token)
            INVOCATION_TRACE.reset(trace_token)

        semantic_status = _semantic_result_status(result, capability_id)
        failed = semantic_status in _SEMANTIC_FAILURE_STATUSES
        # Normalize the public result to match the event, but diagnose the
        # original provider result first to retain its business error category.
        diagnostic = result_diagnostic(result) if failed else {}
        if not failed and capability_id in _STATE_OBSERVATION_CAPABILITIES:
            data = result.get("data")
            observed_status = data.get("status") if isinstance(data, dict) else None
            if isinstance(observed_status, str) and observed_status in _OBSERVED_STATE_LABELS:
                diagnostic["observed_status"] = observed_status
        if semantic_status == "accepted" and capability_id in {
            "runtime.run_process", "runtime.run_powershell", "runtime.execute_actions", "runtime.submit_task",
        }:
            data = result.get("data")
            if isinstance(data, dict) and isinstance(data.get("task_id"), str):
                diagnostic["observed_status"] = "accepted"
                diagnostic["task_id"] = data["task_id"]
        metadata = result.get("meta")
        receipt = metadata.get("execution_receipt") if isinstance(metadata, dict) else None
        if isinstance(receipt, dict) and isinstance(receipt.get("task_id"), str):
            diagnostic["task_id"] = receipt["task_id"]
        if failed:
            result["status"] = "failed"
            result["is_error"] = True
        self._emit_runtime_event(
            "capability.failed" if failed else "capability.succeeded",
            descriptor,
            capability_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            transaction_id=transaction_id,
            payload={
                "arguments_sha256": arguments_sha256,
                "result_sha256": _stable_sha256(result),
                "semantic_status": semantic_status,
                "is_error": bool(result.get("is_error")),
                **diagnostic,
                "artifact_ids": [
                    item.get("artifact_id")
                    for item in result.get("artifacts", [])
                    if isinstance(item, dict) and item.get("artifact_id")
                ],
            },
        )
        return result

    async def _invoke_without_events(
        self,
        descriptor: dict[str, Any],
        provider_arguments: dict[str, Any],
        *,
        transaction_context: bool = False,
    ) -> dict[str, Any]:
        # Use exactly the descriptor and arguments that passed validation and
        # Gate Hooks, never silently revalidate against a newer contract.
        check_approved_contract()
        capability_id = descriptor["id"]
        contract = descriptor.get("artifact_contract") or {}

        if transaction_context and capability_id in {
            "runtime.run_process", "runtime.run_powershell", "runtime.execute_actions",
            "runtime.submit_task",
        }:
            from capabilities.native_capabilities import requires_durable_execution
            if capability_id == "runtime.submit_task" or requires_durable_execution(
                descriptor["remote_name"], provider_arguments,
            ):
                raise ValueError("Background execution cannot complete a transaction step; no task was submitted")

        if capability_id in CACHE_TOOLS and descriptor["provider_id"] == "office":
            if contract:
                raise ValueError("Office transfer cache cannot have an artifact contract")
            if "cache_id" not in descriptor.get("input_schema", {}).get("properties", {}):
                raise ValueError("Office transfer cache requires the updated scoped provider contract")
            data = self._office_transfer_cache.execute(capability_id, provider_arguments)
            return {
                "status": "completed", "provider_id": descriptor["provider_id"],
                "capability_id": capability_id, "remote_name": descriptor["remote_name"],
                "data": data, "content": [], "artifacts": [], "is_error": False,
                "meta": {"runtime_transfer_cache": True},
            }

        if capability_id == "browser.download":
            from browser.browser_download import download_browser_target

            try:
                artifact_metadata, download_data = await download_browser_target(
                    self._mcp_clients,
                    target=provider_arguments["target"],
                    policy=contract.get("policy") or {},
                )
            except (ProviderBusyError, ProviderInvocationIndeterminate) as exc:
                recovery = None
                if self._browser_provider_needs_recovery(exc):
                    recovery = await self._restore_browser_provider_after_failure()
                # Failure here is from the metadata MCP call, before HTTP transfer.
                return _provider_invocation_failure(descriptor, capability_id, exc,
                                                    provider_recovery=recovery)
            except Exception as exc:
                if self._browser_provider_needs_recovery(exc):
                    await self._restore_browser_provider_after_failure()
                raise

            public = _public_artifact(artifact_metadata)
            return {
                "status": "completed",
                "provider_id": descriptor["provider_id"],
                "capability_id": capability_id,
                "remote_name": descriptor["remote_name"],
                "data": download_data,
                "content": [],
                "content_omitted_for_artifact_contract": True,
                "artifacts": [public],
                "artifact_outputs": {"result_1": public["artifact_id"]},
                "meta": {"session_download": True},
                "is_error": False,
            }

        internal_handler = self._internal_handlers.get(capability_id)
        if internal_handler is not None:
            if contract:
                raise ValueError(
                    f"Internal capability cannot declare an artifact contract: {capability_id}"
                )
            # Internal handlers may perform their own nested broker calls.
            # Do not attach the outer approval to independent provider work.
            internal_token = APPROVED_CONTRACT.set(None)
            try:
                value = internal_handler(provider_arguments)
                if inspect.isawaitable(value):
                    value = await value
            finally:
                APPROVED_CONTRACT.reset(internal_token)
            json_data = _jsonable(value)
            native_failed = "native-action" in descriptor.get("tags", ()) and result_failed(json_data)
            if capability_id in {"runtime.task_result", "runtime.cancel_task"}:
                native_failed = isinstance(json_data, dict) and json_data.get("status") == "error"
            accepted = (capability_id in {"runtime.run_process", "runtime.run_powershell",
                                           "runtime.execute_actions"}
                        and isinstance(json_data, dict) and json_data.get("status") == "accepted"
                        and isinstance(json_data.get("task_id"), str))
            return {
                "status": "failed" if native_failed else "accepted" if accepted else "completed",
                "provider_id": descriptor["provider_id"],
                "capability_id": capability_id,
                "remote_name": descriptor["remote_name"],
                "data": json_data,
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            json_data,
                            ensure_ascii=False,
                            default=repr,
                            separators=(",", ":"),
                        ),
                    }
                ],
                "artifacts": [],
                "is_error": native_failed,
                "meta": {"internal": True, **({"execution_receipt": value.receipt}
                         if isinstance(value, SynchronousResult) else {})},
            }

        if not contract:
            try:
                result = await self._mcp_clients.call_tool(
                    descriptor["provider_id"],
                    descriptor["remote_name"],
                    provider_arguments,
                )
            except (ProviderBusyError, ProviderInvocationIndeterminate) as exc:
                return _provider_invocation_failure(descriptor, capability_id, exc)
            return self._normalize_plain_result(descriptor, capability_id, result, provider_arguments)

        transport = contract.get("transport")
        if transport not in {"local_path", "file_uri"}:
            raise ValueError(
                f"Unsupported artifact transport for {capability_id}: "
                f"{transport!r}"
            )

        input_fields = contract.get("inputs", [])
        input_array_fields = contract.get("input_arrays", [])
        output_fields = contract.get("outputs", [])
        output_paths = contract.get("output_paths", {})
        result_path_specs = contract.get("result_paths", [])
        if (
            not isinstance(input_fields, list)
            or not isinstance(input_array_fields, list)
            or not isinstance(output_fields, list)
            or not isinstance(output_paths, dict)
            or not isinstance(result_path_specs, list)
        ):
            raise ValueError(f"Invalid artifact contract for {capability_id}")

        if (any(not isinstance(field, str) or not field for field in output_fields)
            or len(set(output_fields)) != len(output_fields)
            or set(output_fields).intersection(output_paths)):
            raise ValueError(f"Duplicate or invalid output fields for {capability_id}")
        checked_result_paths = []
        for specification in result_path_specs:
            if not isinstance(specification, dict):
                raise ValueError(f"Invalid result path specification for {capability_id}")
            pattern, group = specification.get("pattern"), specification.get("group")
            if not isinstance(pattern, str) or not isinstance(group, str):
                raise ValueError(f"Invalid result path contract for {capability_id}")
            compiled = re.compile(pattern)
            if group not in compiled.groupindex:
                raise ValueError(f"Missing named result path group for {capability_id}")
            checked_result_paths.append((compiled, group, _approved_result_path_root(specification), specification))

        browser_download_invocation = bool(
            descriptor["provider_id"] == _BROWSER_DOWNLOAD_PROVIDER_ID
            and descriptor["remote_name"] == _BROWSER_DOWNLOAD_REMOTE_NAME
        )
        with ArtifactInvocation(
            descriptor["provider_id"],
            capability_id,
            policy=contract.get("policy"),
        ) as invocation:
            for field in input_fields:
                reference = provider_arguments[field]
                if not isinstance(reference, str):
                    raise ValueError(
                        f"Artifact argument {field} for {capability_id} must be a string reference"
                    )
                provider_arguments[field] = invocation.stage_input(
                    reference,
                    field,
                    transport=transport,
                )

            for field in input_array_fields:
                references = provider_arguments.get(field)
                if (
                    not isinstance(references, list)
                    or not references
                    or not all(isinstance(item, str) and item for item in references)
                ):
                    raise ValueError(
                        f"Artifact array argument {field} for {capability_id} "
                        "must be a non-empty array of string references"
                    )
                provider_arguments[field] = [
                    invocation.stage_input(
                        reference,
                        f"{field}_{index}",
                        transport=transport,
                    )
                    for index, reference in enumerate(references)
                ]

            managed_output_locations: dict[str, tuple[str, dict[str, str]]] = {}
            for argument_name, specification in output_paths.items():
                if not isinstance(specification, dict):
                    raise ValueError(
                        f"Invalid managed output specification for {capability_id}"
                    )
                filename = specification.get("filename")
                if not isinstance(filename, str) or not filename:
                    raise ValueError(
                        f"Managed output {argument_name!r} for {capability_id} "
                        "is missing a filename"
                    )
                output_path = invocation.allocate_output(argument_name, filename)
                provider_arguments[argument_name] = output_path
                managed_output_locations[argument_name] = (
                    output_path,
                    specification,
                )

            try:
                result = await self._mcp_clients.call_tool(
                    descriptor["provider_id"],
                    descriptor["remote_name"],
                    provider_arguments,
                )
            except Exception as exc:
                if (
                    browser_download_invocation
                    and self._browser_provider_needs_recovery(exc)
                ):
                    # The shared download directory has no request identity.
                    # Even a complete newly-created file may belong to another
                    # conversation or a manual download. Never infer ownership
                    # or delete/import those files after a lost response.
                    provider_recovery = await self._restore_browser_provider_after_failure()
                    uncertain = (exc if isinstance(exc, ProviderInvocationIndeterminate)
                                 else ProviderInvocationIndeterminate(exc))
                    return _provider_invocation_failure(
                        descriptor, capability_id, uncertain,
                        provider_recovery=provider_recovery,
                    )
                if isinstance(exc, (ProviderBusyError, ProviderInvocationIndeterminate)):
                    return _provider_invocation_failure(descriptor, capability_id, exc)
                raise

            try:
                raw_data = result.data
                if raw_data is None:
                    raw_data = result.structured_content
                json_data = _jsonable(raw_data)
                raw_content = [
                    item.model_dump(mode="json", by_alias=True)
                    if hasattr(item, "model_dump")
                    else _jsonable(item)
                    for item in result.content
                ]

                artifacts: list[dict[str, Any]] = []
                artifact_outputs: dict[str, str] = {}
                failed = _semantic_failed({
                    "is_error": bool(result.is_error), "data": json_data,
                    "status": "completed",
                }, capability_id)

                if not failed and output_fields:
                    if not isinstance(json_data, dict):
                        raise ValueError(
                            f"Artifact-producing capability {capability_id} returned non-object data"
                        )
                    for field in output_fields:
                        path_value = json_data.get(field)
                        if not isinstance(path_value, str) or not path_value:
                            raise ValueError(
                                f"Artifact-producing capability {capability_id} did not return "
                                f"a valid path in field {field!r}"
                            )
                        metadata = invocation.import_output(path_value)
                        public = _public_artifact(metadata)
                        artifacts.append(public)
                        artifact_outputs[field] = public["artifact_id"]

                if not failed:
                    for argument_name, (
                        output_path,
                        specification,
                    ) in managed_output_locations.items():
                        metadata = invocation.import_output(
                            output_path,
                            name=specification.get("filename"),
                            mime_type=specification.get("mime_type"),
                        )
                        public = _public_artifact(metadata)
                        artifacts.append(public)
                        artifact_outputs[argument_name] = public["artifact_id"]

                if not failed and result_path_specs:
                    text_fragments = [
                        item.get("text", "")
                        for item in raw_content
                        if isinstance(item, dict) and isinstance(item.get("text"), str)
                    ]
                    result_text = "\n".join(text_fragments)
                    seen_sources: set[Path] = set()

                    for pattern, group, approved_root, specification in checked_result_paths:
                        for match in pattern.finditer(result_text):
                            raw_path = match.group(group)
                            candidate = Path(raw_path)
                            source_path = (
                                candidate.resolve()
                                if candidate.is_absolute()
                                else (PROJECT_ROOT / candidate).resolve()
                            )
                            if source_path in seen_sources:
                                continue
                            seen_sources.add(source_path)

                            metadata = invocation.import_discovered_output(
                                source_path,
                                approved_root,
                                raw_alias=raw_path,
                                mime_type=specification.get("mime_type"),
                                remove_source=False,
                            )
                            public = _public_artifact(metadata)
                            artifacts.append(public)
                            artifact_outputs[
                                f"result_{len(artifact_outputs) + 1}"
                            ] = public["artifact_id"]

                normalized_data = invocation.sanitize(json_data)
                for field in output_fields:
                    if isinstance(normalized_data, dict) and field in artifact_outputs:
                        normalized_data[field] = artifact_outputs[field]

                produces_managed_artifacts = bool(output_fields or output_paths)
                if produces_managed_artifacts and not failed:
                    normalized_content = []
                    content_omitted = True
                else:
                    normalized_content = invocation.sanitize(_jsonable(raw_content))
                    content_omitted = False

                result_meta = _jsonable(result.meta or {})
                invocation.close()
                if invocation.cleanup_incomplete:
                    result_meta = {**result_meta, "staging_cleanup_incomplete": True}
                return {
                    "status": "failed" if result.is_error else "completed",
                    "provider_id": descriptor["provider_id"],
                    "capability_id": capability_id,
                    "remote_name": descriptor["remote_name"],
                    "data": normalized_data,
                    "content": normalized_content,
                    "content_omitted_for_artifact_contract": content_omitted,
                    "artifacts": artifacts,
                    "artifact_outputs": artifact_outputs,
                    "meta": result_meta,
                    "is_error": bool(result.is_error),
                }
            except Exception as exc:
                rolled_back, unreverted = invocation.rollback_outputs()
                invocation.close()
                return {
                    "status": "failed",
                    "provider_id": descriptor["provider_id"],
                    "capability_id": capability_id,
                    "remote_name": descriptor["remote_name"],
                    "data": {
                        "status": "indeterminate",
                        "provider_response_received": True,
                        "provider_reported_error": bool(result.is_error),
                        "publication_status": "rollback_incomplete" if unreverted else "rolled_back",
                        "rolled_back_count": rolled_back,
                        "unreverted_artifact_ids": unreverted,
                        "staging_cleanup_incomplete": invocation.cleanup_incomplete,
                        "retry_safe": False,
                        "error": {
                            "type": "ArtifactPublicationError",
                            "cause_type": type(exc).__name__,
                            "message": "Provider responded but output publication failed; inspect external effects before retrying",
                        },
                    },
                    "content": [],
                    "artifacts": [],
                    "artifact_outputs": {},
                    "meta": {},
                    "is_error": True,
                }

    @staticmethod
    def _normalize_plain_result(
        descriptor: dict[str, Any],
        capability_id: str,
        result: Any,
        provider_arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        content = [
            item.model_dump(mode="json", by_alias=True)
            if hasattr(item, "model_dump")
            else _jsonable(item)
            for item in result.content
        ]
        data = result.data
        if data is None:
            data = result.structured_content
        legacy_outcome = (None if result.is_error else
                          _windows_legacy_outcome(capability_id, data, content, provider_arguments or {}))
        if legacy_outcome is None and not result.is_error:
            legacy_outcome = _external_reply_outcome(capability_id, content)
        if legacy_outcome is not None:
            data = legacy_outcome
        duplicate = False
        if (capability_id == "skill-library.load" and not result.is_error
                and isinstance(data, dict) and len(content) == 1):
            item = content[0]
            if (isinstance(item, dict) and item.get("type") == "text"
                    and not item.get("annotations") and not item.get("_meta")):
                try:
                    duplicate = json.loads(item["text"]) == _jsonable(data)
                except (ValueError, TypeError, KeyError):
                    pass
        return {
            "status": "failed" if result.is_error else "completed",
            "provider_id": descriptor["provider_id"],
            "capability_id": capability_id,
            "remote_name": descriptor["remote_name"],
            "data": _jsonable(data),
            "content": [] if duplicate else _jsonable(content),
            **({"content_omitted_as_duplicate": True} if duplicate else {}),
            "artifacts": [],
            "meta": _jsonable(result.meta or {}),
            "is_error": bool(result.is_error),
        }
