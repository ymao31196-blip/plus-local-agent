"""Read-only discovery for the shared Windows Shell interpreter registry."""
from __future__ import annotations

from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from execution.shell_interpreters import discover_shells


def shell_interpreter_descriptors() -> tuple[CapabilityDescriptor, ...]:
    return (
        CapabilityDescriptor(
            id="runtime.shell_catalog",
            provider_id="runtime",
            remote_name="shell_catalog",
            title="Discover Available Host Shells",
            description=(
                "Read actual local interpreter availability, exact executable paths and diagnostics for "
                "powershell (Windows PowerShell 5.1), pwsh (PowerShell 7), cmd, git-bash and registered WSL "
                "distributions. Read-only: does not launch a shell, change PATH, install software, grant permissions "
                "or change the local authorization mode. Shell execution uses the Desktop-selected Reviewed, "
                "Trusted or Unrestricted policy: Reviewed requires per-request approval, Trusted is time-limited "
                "and limits the selectable initial workspace root (not filesystem access), and Unrestricted remains "
                "active until locally disabled. Use "
                "runtime.process_shell_request for a one-shot script, or runtime.host_shell_session_request "
                "followed by runtime.host_shell_session_status and runtime.process_session for an interactive "
                "ConPTY session. MCP cannot grant or change Shell trust. Administrator-token Shell execution "
                "is not supported; PLA Desktop must run unelevated."
            ),
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
            output_schema={"type": "object"},
            risk_level="read",
            requires_confirmation=False,
            tags=("runtime", "shell", "terminal", "powershell", "cmd", "git-bash", "wsl", "diagnostics"),
        ),
    )


def register_shell_interpreter_handlers(broker: CapabilityBroker) -> None:
    broker.register_internal_handler("runtime.shell_catalog", lambda _args: discover_shells())
