"""Independent re-verification of acceptance evidence before verified promotion."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re
from typing import Any
from uuid import uuid4

import yaml

from project import acceptance_contract as ac
from project import project_state as ps
from project import verification_promotion as promotion
from project.verification_spec import normalize_verification_spec
from runtime.runtime_context import CURRENT, checkpoint


VERIFICATIONS_DIR = promotion.DIRECTORY
EVALUATION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}$")
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


def _local():
    from tooling import local_tools
    return local_tools


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _project_target(project: Path, relative: str, root: str, access: str) -> Path:
    local = _local()
    target = (project / relative).resolve()
    try:
        target.relative_to(project.resolve())
    except ValueError as exc:
        raise ValueError("Verification target must stay inside the project directory") from exc
    local.root_policy().resolve(root, str(target), access)
    return target


def _load_evaluation(
    evaluation_id: str,
    expected_sha256: str,
    project_path: str,
    root: str,
) -> tuple[Path, Path, Path, Path, dict[str, Any], dict[str, Any], str]:
    local = _local()
    if not isinstance(evaluation_id, str) or not EVALUATION_ID_PATTERN.fullmatch(evaluation_id):
        raise ValueError("evaluation_id is invalid")
    if not isinstance(expected_sha256, str) or not SHA256_PATTERN.fullmatch(expected_sha256):
        raise ValueError("expected_evaluation_sha256 must be 64 hexadecimal characters")

    project, state_path, evidence_path, acceptance_path, results_dir = ac._paths(
        project_path, root, "read"
    )
    state = ps._load_state(state_path)
    contract = ac._load_contract(acceptance_path)
    target = (results_dir / f"{evaluation_id}.yaml").resolve()
    local.root_policy().resolve(root, str(target), "read")
    if not target.is_file():
        raise ValueError(f"Acceptance evaluation not found: {evaluation_id}")
    actual_sha = local._file_sha256(target)
    if actual_sha.lower() != expected_sha256.lower():
        raise ValueError(
            "Acceptance evaluation changed since inspection: "
            f"expected {expected_sha256.lower()}, current {actual_sha.lower()}"
        )
    try:
        evaluation = yaml.safe_load(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ValueError(f"Could not read acceptance evaluation: {exc}") from exc
    required = {
        "schema_version", "evaluation_id", "created_at", "state_revision",
        "state_sha256", "contract_revision", "contract_sha256",
        "acceptance_status", "verification_status", "results",
    }
    if not isinstance(evaluation, dict) or set(evaluation) != required:
        raise ValueError("Acceptance evaluation has an unexpected schema")
    if evaluation["evaluation_id"] != evaluation_id:
        raise ValueError("Acceptance evaluation id does not match its filename")
    return (
        project, state_path, evidence_path, acceptance_path,
        state, contract, actual_sha, target, evaluation,
    )


def _verify_file(
    project: Path,
    record: dict[str, Any],
    spec: dict[str, Any],
    root: str,
) -> dict[str, Any]:
    local = _local()
    target = _project_target(project, spec["path"], root, "read")
    expected = record.get("artifact_sha256")
    result = {
        "evidence_id": record["evidence_id"],
        "verification_type": "file_sha256",
        "path": spec["path"],
        "expected_sha256": expected,
        "status": "failed",
    }
    if not target.is_file():
        result["reason"] = "artifact_missing"
        return result
    actual = local._file_sha256(target)
    result["actual_sha256"] = actual
    if isinstance(expected, str) and actual.lower() == expected.lower():
        result["status"] = "verified"
    else:
        result["reason"] = "sha256_mismatch"
    return result


def _verify_pytest(
    project: Path,
    record: dict[str, Any],
    spec: dict[str, Any],
    root: str,
) -> dict[str, Any]:
    local = _local()
    cwd_target = _project_target(project, spec["cwd"], root, "execute")
    if not cwd_target.is_dir():
        return {
            "evidence_id": record["evidence_id"],
            "verification_type": "pytest",
            "status": "failed",
            "reason": "cwd_not_directory",
        }
    cwd = local._relative_path(cwd_target, root)
    outcome = local.run_process(
        "pytest",
        list(spec["args"]),
        cwd=cwd,
        timeout=spec["timeout"],
        root=root,
    )
    from tooling.internal_tool_executor import classify_process_outcome
    confirmed = (type(outcome.get("returncode")) is int and outcome["returncode"] == 0
                 and outcome.get("execution_state") in {None, "completed"}
                 and classify_process_outcome("run_process", outcome).ok)
    result = {
        "evidence_id": record["evidence_id"],
        "verification_type": "pytest",
        "program": "pytest",
        "args": list(spec["args"]),
        "cwd": spec["cwd"],
        "timeout_seconds": spec["timeout"],
        "returncode": outcome.get("returncode"),
        "timed_out": bool(outcome.get("timeout", False)),
        "stdout": outcome.get("stdout", ""),
        "stderr": outcome.get("stderr", ""),
        "stdout_truncated": bool(outcome.get("stdout_truncated", False)),
        "stderr_truncated": bool(outcome.get("stderr_truncated", False)),
        "status": "verified" if confirmed else "failed",
    }
    if result["status"] != "verified":
        result["reason"] = ("pytest_result_unconfirmed" if outcome.get("returncode") == 0
                            else "pytest_failed_or_timed_out")
        if "execution_state" in outcome:
            result["execution_state"] = outcome["execution_state"]
    return result


def _verify_evidence(
    project: Path,
    record: dict[str, Any],
    root: str,
) -> dict[str, Any]:
    verification = record.get("verification")
    if verification is None:
        return {
            "evidence_id": record["evidence_id"],
            "status": "unsupported",
            "reason": "no_structured_verification_spec",
        }
    try:
        spec = normalize_verification_spec(
            record.get("kind"),
            record.get("artifact_sha256"),
            verification,
        )
    except (TypeError, ValueError) as exc:
        return {
            "evidence_id": record["evidence_id"],
            "status": "unsupported",
            "reason": f"invalid_verification_spec: {exc}",
        }
    if spec["type"] == "file_sha256":
        return _verify_file(project, record, spec, root)
    if spec["type"] == "pytest":
        return _verify_pytest(project, record, spec, root)
    return {
        "evidence_id": record["evidence_id"],
        "status": "unsupported",
        "reason": "unsupported_verification_type",
    }


def verify_acceptance(
    evaluation_id: str,
    expected_evaluation_sha256: str,
    expected_state_revision: int,
    expected_contract_revision: int,
    project_path: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    local = _local()
    (
        project, state_path, evidence_path, acceptance_path,
        state, contract, evaluation_sha, evaluation_path, evaluation,
    ) = _load_evaluation(
        evaluation_id, expected_evaluation_sha256, project_path, root
    )
    ps._assert_expected_revision(state, expected_state_revision)
    if contract["contract_revision"] != expected_contract_revision:
        raise ValueError(
            "Acceptance contract changed since inspection: "
            f"expected revision {expected_contract_revision}, "
            f"current {contract['contract_revision']}"
        )
    state_sha = local._file_sha256(state_path)
    contract_sha = local._file_sha256(acceptance_path)
    if evaluation["acceptance_status"] != "pass":
        raise ValueError("Only a pass acceptance evaluation can be independently verified")
    if evaluation["verification_status"] != "unverified":
        raise ValueError("Acceptance evaluation is not in unverified state")
    if (
        evaluation["state_revision"] != state["revision"]
        or evaluation["state_sha256"] != state_sha
    ):
        raise ValueError("Acceptance evaluation does not match the current project state")
    if (
        evaluation["contract_revision"] != contract["contract_revision"]
        or evaluation["contract_sha256"] != contract_sha
    ):
        raise ValueError("Acceptance evaluation does not match the current contract")
    if state["lifecycle"] != "frozen":
        raise ValueError("Project state must be frozen before independent verification")

    # Fail before nested execution if the project cannot publish its result.
    with local.WORKSPACE_MUTATION_LOCK:
        checkpoint()
        local.root_policy(root).resolve(root, str(state_path), "write")
        promotion.directory_for(state_path, root, "write")
        if (local._file_sha256(state_path) != state_sha
                or local._file_sha256(acceptance_path) != contract_sha
                or local._file_sha256(evaluation_path) != evaluation_sha):
            raise ValueError("Project or evaluation changed before independent verification")
        promotion.reconcile(state_path, root)

    evidence_by_id = {
        item["evidence_id"]: item for item in ac._load_evidence(evidence_path)
    }
    check_results: list[dict[str, Any]] = []
    for check in evaluation["results"]:
        checkpoint()
        if check.get("status") != "pass":
            raise ValueError("Pass acceptance evaluation contains a non-pass check")
        attempts: list[dict[str, Any]] = []
        for evidence_id in check.get("matching_evidence_ids", []):
            checkpoint()
            record = evidence_by_id.get(evidence_id)
            if record is None:
                raise ValueError(f"Acceptance evidence is missing: {evidence_id}")
            if (
                record.get("state_revision") != state["revision"]
                or record.get("state_sha256") != state_sha
                or record.get("status") != "pass"
            ):
                continue
            attempts.append(_verify_evidence(project, record, root))
        if any(item["status"] == "verified" for item in attempts):
            status = "verified"
        elif any(item["status"] == "failed" for item in attempts):
            status = "failed"
        else:
            status = "incomplete"
        check_results.append({
            "check_id": check.get("check_id"),
            "status": status,
            "attempts": attempts,
        })

    statuses = {item["status"] for item in check_results}
    verification_status = (
        "failed" if "failed" in statuses
        else "verified" if statuses == {"verified"}
        else "incomplete"
    )

    context = CURRENT.get()
    task_id = context.task_id if context and isinstance(context.task_id, str) and re.fullmatch(r"[0-9a-f]{32}", context.task_id) else None
    verification_id = (
        f"v-r{state['revision']:06d}-c{contract['contract_revision']:04d}-"
        f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{task_id or uuid4().hex[:8]}"
    )
    source_revision = state["revision"]
    payload = {
        "schema_version": 1,
        "verification_id": verification_id,
        "created_at": _now(),
        "source_state_revision": source_revision,
        "source_state_sha256": state_sha,
        "contract_revision": contract["contract_revision"],
        "contract_sha256": contract_sha,
        "evaluation_id": evaluation_id,
        "evaluation_sha256": evaluation_sha,
        "verification_status": verification_status,
        "promoted_state_revision": None,
        "checks": check_results,
        "task_id": task_id,
    }

    with local.WORKSPACE_MUTATION_LOCK:
        checkpoint()
        current_state = ps._load_state(state_path)
        ps._assert_expected_revision(current_state, expected_state_revision)
        if local._file_sha256(state_path) != state_sha:
            raise ValueError("Project state changed during independent verification")
        current_contract = ac._load_contract(acceptance_path)
        if (
            current_contract["contract_revision"] != expected_contract_revision
            or local._file_sha256(acceptance_path) != contract_sha
        ):
            raise ValueError("Acceptance contract changed during independent verification")
        if local._file_sha256(evaluation_path) != evaluation_sha:
            raise ValueError("Acceptance evaluation changed during independent verification")
        if current_state["lifecycle"] != "frozen":
            raise ValueError("Project state is no longer frozen")

        promotion.reconcile(state_path, root)
        promoted = None
        if verification_status == "verified":
            promoted = dict(current_state)
            promoted["lifecycle"] = "verified"
            promoted["revision"] += 1
            promoted["updated_at"] = ps._now()
            ps._validate_state(promoted)
        target, payload = promotion.publish_attempt(state_path, root, payload, promoted)
        return {
            "status": "completed",
            "verification_status": verification_status,
            "project_path": local._relative_path(project, root),
            "verification_path": local._relative_path(target, root),
            "verification": payload,
            "state": promoted if promoted is not None else current_state,
            "state_sha256": local._file_sha256(state_path),
        }


def get_verifications(
    project_path: str = ".",
    limit: int = 20,
    root: str = "workspace",
) -> dict[str, Any]:
    local = _local()
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    with local.WORKSPACE_MUTATION_LOCK:
        project, _, state_path, _, _, _ = ps._paths(project_path, root, "read")
        state, digest = promotion.state_snapshot(state_path)
        directory = promotion.directory_for(state_path, root, "read")
        files = []
        pending = None
        if directory.is_dir():
            files = [(item.name, item.name, False) for item in directory.iterdir()
                     if item.is_file() and item.suffix.casefold() in {".yaml", ".yml"}]
            pending = promotion.pending_record(directory, root)
            if pending:
                final_name = pending["verification_id"] + ".yaml"
                if any(name == final_name for name, _, _ in files):
                    target = promotion.checked_path(directory, final_name, root, "read")
                    if not promotion._published_matches(pending, promotion.read_record(target)):
                        raise ValueError("Pending promotion conflicts with published verification")
                else:
                    files.append((final_name, promotion.PENDING, True))
        files.sort(reverse=True)
        records = []
        for _, name, is_pending in files[:limit]:
            path = promotion.checked_path(directory, name, root, "read")
            payload = pending if is_pending else promotion.read_record(path)
            records.append({**promotion.summarize(payload, state, digest, pending=is_pending),
                            "path": local._relative_path(path, root), "sha256": local._file_sha256(path)})
        return {"status": "completed", "project_path": local._relative_path(project, root),
                "state_revision": state["revision"], "total_count": len(files),
                "verifications": records, "truncated": len(files) > limit}
