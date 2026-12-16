"""Public proposal/status capabilities for Desktop-reviewed Host Shell sessions."""
from __future__ import annotations

from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from execution.host_shell_session import propose, status
from execution.shell_interpreters import SHELLS


def host_shell_session_descriptors() -> tuple[CapabilityDescriptor, ...]:
    return (
        CapabilityDescriptor(
            id="runtime.host_shell_session_request",
            provider_id="runtime",
            remote_name="host_shell_session_request",
            title="Request Desktop-reviewed Host Shell Session",
            description=(
                "Interactive Host Shell workflow: first call runtime.shell_catalog; then call this capability once "
                "with shell=powershell (Windows PowerShell 5.1), pwsh (PowerShell 7), cmd, git-bash, or wsl plus "
                "an exact registered distribution. This creates a proposal only. PLA Desktop's local Shell mode "
                "decides whether the request needs per-request review: Reviewed requires approval here; Trusted "
                "and Unrestricted may auto-authorize only when the request was created under the current active "
                "local grant. MCP and ChatGPT cannot change the mode, grant trust or approve a request. Poll "
                "runtime.host_shell_session_status until status=running and a session_id is returned. If status is "
                "decision_pending, keep polling the same request_id; do not submit a duplicate request. Then use "
                "runtime.process_session action=write to send commands and action=read to page output with "
                "cursor/next_cursor/has_more. Use action=close for normal teardown; PLA Desktop can force-terminate "
                "the process tree. Do not use process_session action=open for arbitrary Shells. "
                "The session runs with the current non-elevated Windows user's actual privileges; its initial "
                "working directory is not a filesystem sandbox and commands may access files and network resources "
                "available to that user. Reviewed, Trusted and Unrestricted share this same execution layer. "
                "One session at a time, ConPTY, maximum lifetime 15 minutes. "
                "Administrator-token sessions are unsupported; PLA Desktop must run unelevated."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "shell": {"type": "string", "enum": list(SHELLS), "default": "powershell"},
                    "distribution": {"type": ["string", "null"], "maxLength": 128, "default": None,
                                    "description": "Optional exact registered WSL distribution name; only valid for shell=wsl"},
                    "cwd": {"type": "string", "minLength": 1, "maxLength": 1024, "default": "."},
                    "root": {"type": "string", "minLength": 1, "maxLength": 128, "default": "workspace"},
                },
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
            risk_level="write_local",
            requires_confirmation=False,
            tags=("runtime", "shell", "powershell", "pwsh", "cmd", "git-bash", "wsl", "host-shell", "terminal", "interactive", "desktop-review"),
        ),
        CapabilityDescriptor(
            id="runtime.host_shell_session_status",
            provider_id="runtime",
            remote_name="host_shell_session_status",
            title="Read Host Shell Session Request Status",
            description=(
                "Read the owner-bound status of a Desktop-reviewed Host Shell proposal. If status=decision_pending, "
                "the Desktop decision is being durably committed: poll the same request_id and never resubmit. "
                "Returns a session ID only to the proposing conversation. Does not approve, execute, or replay."
            ),
            input_schema={
                "type": "object",
                "properties": {"request_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"}},
                "required": ["request_id"],
                "additionalProperties": False,
            },
            output_schema={"type": "object"},
            risk_level="read",
            requires_confirmation=False,
            tags=("runtime", "shell", "host-shell", "status"),
        ),
    )


def register_host_shell_session_handlers(broker: CapabilityBroker) -> None:
    # CapabilityBroker passes one validated argument mapping to internal
    # handlers. `propose` is keyword-only, so unpack it just like the one-shot
    # reviewed Shell handler; registering it directly exposes a runtime-only
    # positional-argument TypeError that descriptor/unit tests cannot catch.
    broker.register_internal_handler("runtime.host_shell_session_request", lambda args: propose(**args))
    broker.register_internal_handler(
        "runtime.host_shell_session_status",
        lambda args: status(args["request_id"]),
    )
