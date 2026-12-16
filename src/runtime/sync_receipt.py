"""Response metadata for inline execution; the action's data stays unchanged."""
from __future__ import annotations
from hashlib import sha256
import json


# The explicit local receipt policy is the single source for descriptor
# exposure, dispatch, TaskStore admission and bounded request projection.
# Do not admit arbitrary write_local capabilities: transactions and providers
# require their own recovery semantics. The verifier has its own promotion journal.
_EDIT = {"path", "root", "expected_sha256", "encoding"}
_PROJECT = {"project_path", "root"}
_PROJECT_REV = _PROJECT | {"expected_revision"}
_CONTRACT_REV = _PROJECT | {"expected_state_revision", "expected_contract_revision"}
_GIT = {"cwd", "root", "expected_head"}
RECEIPT_LOCAL_FIELDS = {
    "run_process": {"program", "args", "cwd", "workdir", "timeout", "root", "backend"},
    "run_powershell": {"command", "workdir", "timeout", "root"},
    "write_text": _EDIT,
    "replace_text": _EDIT,
    "apply_patch": _EDIT,
    "apply_changeset": _EDIT | {"changes"},
    "file_operation": {"operation", "destination", "source", "sources", "root", "destination_root", "overwrite"},
    "git_stage": _GIT | {"changes"},
    "git_remove": _GIT | {"paths"},
    "git_commit": _GIT | {"paths"},
    "project_state_init": _PROJECT,
    "project_state_update": _PROJECT_REV | {"lifecycle"},
    "project_checkpoint": _PROJECT_REV,
    "project_decision_record": _PROJECT_REV,
    "project_evidence_record": _PROJECT_REV | {"kind", "status", "artifact_sha256"},
    "project_acceptance_set": _CONTRACT_REV,
    "project_acceptance_evaluate": _CONTRACT_REV,
    "project_verify_acceptance": _CONTRACT_REV | {"evaluation_id", "expected_evaluation_sha256"},
}


def supports_local_receipt(tool: str, risk: str = "write_local") -> bool:
    return risk == "write_local" and tool in RECEIPT_LOCAL_FIELDS


# Confirmation-protected fixed-root adapters have a separate admission path.
RELEASE_RECEIPT_FIELDS = {
    "git_tag": _GIT | {"tag"},
    "git_push": _GIT | {"remote", "branch", "tags"},
}

# Workspace authorization changes are separately confirmed. Paths are
# deliberately omitted: exact request equality still uses the full digest.
WORKSPACE_RECEIPT_FIELDS = {
    "workspace_root_upsert": {"name", "read", "write", "execute", "expected_sha256"},
    "workspace_root_remove": {"name", "expected_sha256"},
}

# Destructive artifact operations are admitted only by their confirmed adapters.
ARTIFACT_RECEIPT_FIELDS = {
    "artifact_gc": {"recover_interrupted"},
    "artifact_revoke": {"artifact_id"},
}

# Separate publication adapters; the raw URL and raw destination are not kept.
FILE_PUBLICATION_FIELDS = {
    "artifact_materialize": {"artifact_id", "root", "overwrite", "expected_sha256"},
    "http_download": {"root", "overwrite", "timeout", "max_bytes", "max_redirects", "transport"},
}

MAINTENANCE_RECEIPT_FIELDS = {
    "git_refresh_index": {"root", "expected_head"},
    "workspace_index_init": {"root"},
    "workspace_index_refresh": {"root"},
}


def persisted_request(request: dict) -> tuple[str, str]:
    """Hash exact arguments for dedup; retain only explicitly approved fields.

    Batches retain the existing TaskStore contract, specifically the original
    action arguments needed by P30 restart recovery and paged results.
    """
    canonical = json.dumps(request, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    digest = sha256(canonical.encode("ascii")).hexdigest()
    if "actions" in request:
        projected = request
    else:
        tool = request["tool"]
        arguments = request["arguments"]
        fields = (RELEASE_RECEIPT_FIELDS.get(tool) or WORKSPACE_RECEIPT_FIELDS.get(tool)
                  or ARTIFACT_RECEIPT_FIELDS.get(tool)
                  or FILE_PUBLICATION_FIELDS.get(tool)
                  or MAINTENANCE_RECEIPT_FIELDS.get(tool)
                  or RECEIPT_LOCAL_FIELDS[tool])
        kept = {k: v for k, v in arguments.items() if k in fields and k != "changes"}
        if "changes" in fields and isinstance(arguments.get("changes"), list):
            kept["changes"] = [{k: change[k] for k in ("path", "expected_sha256", "operation", "encoding") if k in change}
                               for change in arguments["changes"] if isinstance(change, dict)]
        projected = {"tool": tool, "arguments": kept}
        if kept != arguments:
            projected["arguments_redacted"] = True
    return json.dumps(projected, ensure_ascii=True, sort_keys=True, separators=(",", ":")), digest


def receipt_metadata(task_id: str, task_status: str) -> dict:
    return {
        "task_id": task_id, "task_status": task_status, "retry_safe": False,
        "next": {"capability_id": "runtime.task_result", "arguments": {"task_id": task_id}},
    }


class SynchronousResult(dict):
    """Keep the original native dict layout; broker copies receipt into meta."""

    def __init__(self, data: dict, task_id: str, task_status: str):
        super().__init__(data)
        self.receipt = receipt_metadata(task_id, task_status)
