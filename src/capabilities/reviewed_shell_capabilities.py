"""Public proposal and read-only status; never expose local approval as MCP."""
from capabilities.capability_models import CapabilityDescriptor
from execution.reviewed_shell import MAX_COMMAND, MAX_TIMEOUT, propose, status
from execution.shell_interpreters import SHELLS


def reviewed_shell_descriptors():
    return (
        CapabilityDescriptor(
            id="runtime.process_shell_request", provider_id="runtime",
            remote_name="process_shell_request", title="Request Desktop-reviewed Shell Command",
            description="One-shot Shell workflow: call runtime.shell_catalog to inspect installed interpreters, then submit the exact script, shell ID, authorized root/cwd and timeout here. Reviewed mode requires local Desktop review (unless a separate exact byte-identical rule was granted); Trusted and Unrestricted modes may auto-authorize only requests created under the current active Desktop-local grant. MCP and ChatGPT cannot change the mode, grant trust or approve requests. Poll runtime.process_shell_status for completed/failed/timeout/uncertain and read bounded stdout, stderr, returncode and cleanup evidence. Supports powershell (Windows PowerShell 5.1), pwsh (PowerShell 7), cmd, git-bash and wsl with an exact registered distribution. Runs with the current non-elevated Windows user's actual privileges, not in a sandbox. No silent elevation or replay.",
            input_schema={"type": "object", "properties": {
                "cmd": {"type": "string", "minLength": 1, "maxLength": MAX_COMMAND},
                "shell": {"type": "string", "enum": list(SHELLS), "default": "powershell"},
                "distribution": {"type": ["string", "null"], "maxLength": 128, "default": None},
                "cwd": {"type": "string", "default": "."},
                "root": {"type": "string", "default": "workspace"},
                "timeout": {"type": "integer", "minimum": 1, "maximum": MAX_TIMEOUT, "default": 300}
            }, "required": ["cmd"], "additionalProperties": False},
            output_schema={"type": "object"}, risk_level="write_local",
            tags=("powershell", "pwsh", "cmd", "git-bash", "wsl", "shell", "terminal", "desktop-review", "one-shot", "命令"),
        ),
        CapabilityDescriptor(
            id="runtime.process_shell_status", provider_id="runtime",
            remote_name="process_shell_status", title="Read Reviewed Shell Status",
            description="Read status and retained bounded result of an exact Desktop-reviewed shell request. If status=decision_pending, poll the same request_id and do not resubmit; uncertain means the decision outcome cannot be verified and must never be replayed. Never executes or approves anything.",
            input_schema={"type": "object", "properties": {
                "request_id": {"type": "string", "pattern": "^[a-f0-9]{32}$"}
            }, "required": ["request_id"], "additionalProperties": False},
            output_schema={"type": "object"}, risk_level="read",
            tags=("shell", "terminal", "status"),
        ),
    )


def register_reviewed_shell_handlers(broker):
    broker.register_internal_handler("runtime.process_shell_request", lambda args: propose(**args))
    broker.register_internal_handler("runtime.process_shell_status", lambda args: status(**args))
