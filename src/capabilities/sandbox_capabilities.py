"""Component capabilities for the isolated Windows Runner; no top-level tools."""
from capabilities.capability_models import CapabilityDescriptor
from execution.execution_runner_runtime import sandbox_submit, sandbox_observe, sandbox_project_submit, sandbox_project_call
from execution.sandbox_execution import MAX_FILES, MAX_SCRIPT, MAX_TIMEOUT
from execution.sandbox_project import MAX_PROJECT_SCRIPT, MAX_PROJECT_TIMEOUT, PROJECT_TOOLCHAINS, PROJECT_SHELLS


_ID = {"type": "object", "properties": {"execution_request_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"}},
       "required": ["execution_request_id"], "additionalProperties": False}
_PATHS = {"type": "array", "maxItems": MAX_FILES, "items": {"type": "string", "minLength": 1, "maxLength": 240}, "default": []}


def sandbox_descriptors():
    return (
        CapabilityDescriptor(id="runtime.sandbox_submit", provider_id="runtime", remote_name="sandbox_submit",
            title="Run Script in Isolated Windows Sandbox",
            description="Submit a complete PowerShell or bundled Python script to the AppContainer Runner (requires local Desktop sandbox enablement). Explicit inputs are copied from the authorized root/cwd to a disposable workspace; output paths return bounded UTF-8 text or binary metadata. No host file publication, network capabilities, host execution fallback, or per-command review. Poll runtime.sandbox_status; do not resubmit uncertain jobs.",
            input_schema={"type": "object", "properties": {
                "engine": {"type": "string", "enum": ["powershell", "python"], "default": "powershell"},
                "cmd": {"type": "string", "minLength": 1, "maxLength": MAX_SCRIPT},
                "root": {"type": "string", "default": "workspace"}, "cwd": {"type": "string", "default": "."},
                "inputs": _PATHS, "outputs": _PATHS,
                "request_id": {"type":"string", "pattern":"^[0-9a-f]{32}$", "description":"Optional client-known owner-bound idempotency handle; preserve it on transport retry."},
                "timeout": {"type": "integer", "minimum": 1, "maximum": MAX_TIMEOUT, "default": 60}},
                "required": ["cmd"], "additionalProperties": False}, output_schema={"type": "object"},
            risk_level="write_local", tags=("sandbox", "隔离", "powershell", "python", "execution", "脚本")),
        CapabilityDescriptor(id="runtime.sandbox_status", provider_id="runtime", remote_name="sandbox_status",
            title="Read Sandbox Execution Result", description="Read the original Runner-owned sandbox job by exact ID. Does not execute again.",
            input_schema={**_ID, "properties":{**_ID["properties"], "wait_seconds":{"type":"number","minimum":0,"maximum":10,"default":0}}}, output_schema={"type": "object"}, risk_level="read", tags=("sandbox", "status")),
        CapabilityDescriptor(id="runtime.sandbox_cancel", provider_id="runtime", remote_name="sandbox_cancel",
            title="Cancel Sandbox Execution", description="Request cancellation of the exact Runner-owned sandbox job, never a host process or arbitrary PID.",
            input_schema=_ID, output_schema={"type": "object"}, risk_level="write_local", tags=("sandbox", "cancel")),
    ) + project_descriptors()


def project_descriptors():
    identifier = {"type": "string", "pattern": "^[0-9a-f]{32}$"}
    integer = {"type": "integer", "minimum": 0, "default": 0}
    def descriptor(name, title, description, props, required, risk="write_local"):
        return CapabilityDescriptor(id="runtime."+name, provider_id="runtime", remote_name=name,
            title=title, description=description, risk_level=risk, tags=("sandbox", "project", "隔离", "workspace", "execution"),
            input_schema={"type":"object", "properties":props, "required":required, "additionalProperties":False}, output_schema={"type":"object"})
    return (
        descriptor("sandbox_project_open", "Open isolated project snapshot", "Create private bounded project snapshot from an authorized read/execute root. Excludes Git metadata and sensitive paths. Poll execution ID; project ID equals open request ID.",
            {"root":{"type":"string"}, "cwd":{"type":"string", "default":"."}, "request_id":identifier}, ["root"]),
        descriptor("sandbox_project_run", "Execute in isolated project", "Run Windows PowerShell, CMD or explicitly installed PowerShell 7 in a fresh AppContainer copy of the current project generation; missing/incompatible shells fail closed. Offline bundled Python/Node/npm, local Git, and optionally locally provisioned Java/JDK, Go, .NET SDK and Rust GNU SDK copied into the run. No host writes. Poll incremental output; verified completion creates a private generation.",
            {"project_id":identifier, "request_id":identifier, "cmd":{"type":"string", "maxLength":MAX_PROJECT_SCRIPT},
             "timeout":{"type":"integer", "minimum":1, "maximum":MAX_PROJECT_TIMEOUT, "default":300},
             "shell":{"type":"string", "enum":list(PROJECT_SHELLS), "default":"powershell"},
             "toolchains":{"type":"array", "items":{"type":"string", "enum":list(PROJECT_TOOLCHAINS)}, "maxItems":len(PROJECT_TOOLCHAINS), "default":["python"]},
             "stdin":{"type":"string", "maxLength":65536, "default":""}, "interactive":{"type":"boolean", "default":False}}, ["project_id","cmd"]),
        descriptor("sandbox_project_poll", "Observe project execution and incremental output", "Read exact owner-bound execution with independent byte cursors; UTF-8, GBK or base64 output. Latest verified terminal output survives Runner replacement until next completed run or project close. Never replays. Cancel using runtime.sandbox_cancel.",
            {"execution_request_id":identifier, "stdout_cursor":integer, "stderr_cursor":integer,
             "wait_seconds":{"type":"number","minimum":0,"maximum":10,"default":0},
             "output_encoding":{"type":"string", "enum":["utf-8","cp936","base64"], "default":"utf-8"}}, ["execution_request_id"], "read"),
        descriptor("sandbox_project_status", "Inspect durable project generation and changes", "Read snapshot project by exact ID, original/current hash diff and last command receipt; works after Runner restart.",
            {"project_id":identifier, "offset":integer}, ["project_id"], "read"),
        descriptor("sandbox_project_close", "Discard private project snapshot", "Remove the exact idle private snapshot without touching host project files.", {"project_id":identifier}, ["project_id"]),
        descriptor("sandbox_project_recover", "Recover last verified project snapshot", "Discard exact interrupted run after Runner loss, without replaying it. The last verified generation remains intact.", {"project_id":identifier,"execution_request_id":identifier}, ["project_id","execution_request_id"]),
        descriptor("sandbox_project_input", "Send input to contained process", "Send up to 4096 UTF-8 bytes or EOF to a live interactive project execution; never accepts a PID. Pipe-backed, not a PTY.", {"execution_request_id":identifier,"text":{"type":"string","maxLength":4096},"eof":{"type":"boolean","default":False}}, ["execution_request_id"]),
        descriptor("sandbox_project_publish", "Publish selected verified project changes", "Explicitly publish selected changes from exact generation to original authorized writable root. SHA-256 conflict checks, transactional rollback and binary artifacts. Does not execute artifacts. Poll original execution ID.",
            {"project_id":identifier,"generation":identifier,"request_id":identifier,"paths":{"type":"array","minItems":1,"maxItems":32,"items":{"type":"string","maxLength":240}}}, ["project_id","generation","paths"]),
    )


def register_sandbox_handlers(broker):
    broker.register_internal_handler("runtime.sandbox_submit", sandbox_submit)
    broker.register_internal_handler("runtime.sandbox_status", lambda args: sandbox_observe(args["execution_request_id"], wait_seconds=args.get("wait_seconds",0)))
    broker.register_internal_handler("runtime.sandbox_cancel", lambda args: sandbox_observe(args["execution_request_id"], cancel=True))
    broker.register_internal_handler("runtime.sandbox_project_open", lambda args: sandbox_project_submit({**args, "action":"open"}))
    broker.register_internal_handler("runtime.sandbox_project_run", lambda args: sandbox_project_submit({**args, "action":"run"}))
    broker.register_internal_handler("runtime.sandbox_project_publish", lambda args: sandbox_project_submit({**args, "action":"publish"}))
    for op in ("sandbox_project_poll", "sandbox_project_status", "sandbox_project_close", "sandbox_project_input", "sandbox_project_recover"):
        broker.register_internal_handler("runtime."+op, lambda args, op=op: sandbox_project_call(op, args))
