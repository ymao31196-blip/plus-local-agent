"""Bounded, caller-authored composition through the existing Capability Broker.

No eval, implicit capability selection, permission grant, background scheduler,
or retry of a dispatched action. All child work uses the ordinary broker.
"""
from __future__ import annotations

from copy import deepcopy
import asyncio
import hashlib
import json
import re
import time
from typing import Any

from capabilities.capability_models import CapabilityDescriptor
from mcp_runtime.mcp_client_manager import contract_fingerprint
from runtime.runtime_context import CURRENT, checkpoint, current_trace, TaskCancelled
from runtime.sync_receipt import SynchronousResult
from uuid import uuid4

MAX_STEPS = 16
MAX_ARGUMENT_BYTES = 128 * 1024
MAX_RETAINED_BYTES = 4 * 1024 * 1024
MAX_STEP_BYTES = 1024 * 1024
MAX_RETURN_BYTES = 256 * 1024
MAX_DISPATCH_SECONDS = 45
MAX_PARALLEL = 4
MAX_DURABLE_WAVE_BYTES = 128 * 1024
_ID = {"type": "string", "pattern": "^[a-zA-Z][a-zA-Z0-9_-]{0,31}$"}
_PATH = {"type": "array", "maxItems": 16, "items": {"oneOf": [
    {"type": "string", "maxLength": 256}, {"type": "integer", "minimum": 0, "maximum": 1000000},
]}}
_REF = {"type": "object", "properties": {"step": _ID, "path": _PATH},
        "required": ["step", "path"], "additionalProperties": False}
_BINDING = {"type": "object", "properties": {"argument": {"type": "string", "minLength": 1, "maxLength": 128}, "from": _REF},
            "required": ["argument", "from"], "additionalProperties": False}
_WHEN = {"type": "object", "properties": {"from": _REF, "equals": {"type": ["string", "number", "boolean", "null"]}},
         "required": ["from", "equals"], "additionalProperties": False}
_STEP = {"type": "object", "properties": {
    "id": _ID, "capability_id": {"type": "string", "maxLength": 160},
    "arguments": {"type": "object"}, "bindings": {"type": "array", "maxItems": 16, "items": _BINDING},
    "when": _WHEN, "select": {"type": "object", "maxProperties": 16, "additionalProperties": _PATH},
    "parallel_group": _ID, "on_error": {"enum": ["stop", "continue"]},
    "when_status": {"type": "object", "properties": {"step": _ID, "equals": {"enum": ["completed", "failed", "skipped"]}}, "required": ["step", "equals"], "additionalProperties": False},
}, "required": ["id", "capability_id", "arguments"], "additionalProperties": False}

_BLOCK_PREFIXES = ("core.transaction_", "core.workspace_root_", "core.gate_", "core.hook_", "core.event_",
                   "runtime.provider_", "runtime.observer_", "runtime.desktop_", "runtime.restart_",
                   "runtime.lifecycle_", "runtime.execution_runner_", "runtime.browser_mode_")
_BLOCK_IDS = {"core.capability_batch", "runtime.browser_finish", "runtime.execute_actions", "runtime.submit_task",
              "runtime.cancel_task", "runtime.process_shell_request"}
_CORE_WRITES = {"core.write_text", "core.replace_text", "core.apply_patch", "core.apply_changeset", "core.file_operation"}
_RUNTIME_WRITES = {"runtime.run_process", "runtime.run_powershell"}
_PENDING = {"accepted", "running", "queued", "pending", "external_pending", "pending_external", "review_pending"}
_FAILED = {"failed", "error", "conflict", "blocked", "partial", "cancelled", "timeout", "indeterminate", "not_ready"}


def batch_descriptor():
    return CapabilityDescriptor(
        id="core.capability_batch", provider_id="core", remote_name="capability_batch", title="Compose Registered Capabilities",
        description=("Compose up to 16 explicit capability calls through the ordinary broker. Adjacent independent read-only steps with the same parallel_group run together (max 4). "
                     "Bind a previous step result field into a later top-level argument with bindings [{argument,from:{step,path}}]; "
                     "use when:{from:{step,path},equals} for a conditional step and select:{label:[result,path]} to reduce returned data. "
                     "Paths start at the full broker result (data, artifacts, meta, status). No eval or dynamic capability IDs. "
                     "when_status selects a branch using a prior step status; on_error=continue permits branching after a known returned failure, never after policy denial, pending or uncertain work. "
                     "Supply receipt_id for exact recovery via runtime.task_result; resume_from with a new receipt_id and the identical plan continues only unstarted waves when intact checkpoints prove safety. No automatic replay. "
                     "Approval/transaction/external-write/privileged and control-plane operations must be called separately. "
                     "For normal native mutations include a unique receipt_id when supported; normal processes in a batch require timeout <=15s. "
                     "Each child retains its original permission, gate, artifact and receipt behavior."),
        input_schema={"type": "object", "properties": {"steps": {"type": "array", "minItems": 1, "maxItems": MAX_STEPS, "items": _STEP},
            "max_return_bytes": {"type": "integer", "minimum": 1024, "maximum": MAX_RETURN_BYTES, "default": 131072},
            "receipt_id": {"type": "string", "pattern": "^[0-9a-f]{32}$"},
            "resume_from": {"type": "string", "pattern": "^[0-9a-f]{32}$"}},
            "required": ["steps"], "additionalProperties": False},
        output_schema={"type": "object"}, risk_level="write_local",
        tags=("batch", "compose", "pipeline", "orchestration", "结果引用", "批量调用", "条件执行"),
    )


def _size(value):
    return len(json.dumps(value, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("utf-8"))


def _read_path(value, path):
    for part in path:
        if isinstance(value, dict) and isinstance(part, str) and part in value:
            value = value[part]
        elif isinstance(value, list) and type(part) is int and 0 <= part < len(value):
            value = value[part]
        else:
            raise ValueError("Result reference path does not exist or has the wrong type")
    return value


def _reference(results, ref):
    if ref["step"] not in results:
        raise ValueError("Referenced step was skipped, failed, or has no retained result")
    return _read_path(results[ref["step"]], ref["path"])


def _eligible(descriptor):
    cid = descriptor["id"]
    if (not descriptor["available"] or descriptor["requires_confirmation"] or descriptor.get("requires_transaction")
            or descriptor["risk_level"] not in {"read", "write_local"}
            or cid.startswith(_BLOCK_PREFIXES) or cid in _BLOCK_IDS):
        raise PermissionError(f"Capability must be invoked separately: {cid}")
    if descriptor["risk_level"] == "write_local":
        if (cid.startswith("core.") and cid not in _CORE_WRITES) or (cid.startswith("runtime.") and cid not in _RUNTIME_WRITES):
            raise PermissionError(f"Control-plane or independent mutation must be invoked separately: {cid}")


def _special_arguments(descriptor, args):
    if descriptor["id"] in _RUNTIME_WRITES:
        if type(args.get("timeout")) is not int or not 1 <= args["timeout"] <= 15 or args.get("request_id"):
            raise ValueError("Batch process requires explicit timeout 1..15s and no background request_id; use the direct durable capability otherwise")
    if descriptor["risk_level"] == "write_local" and "receipt_id" in descriptor["input_schema"].get("properties", {}):
        if not isinstance(args.get("receipt_id"), str) or not re.fullmatch(r"[0-9a-f]{32}", args["receipt_id"]):
            raise ValueError("A caller-known receipt_id is required for this batch mutation")


def _preflight(registry, broker, steps):
    if _size(steps) > MAX_ARGUMENT_BYTES:
        raise ValueError("Batch request exceeds argument budget")
    known, fingerprints, receipts = set(), {}, set()
    for step in steps:
        sid, cid, args = step["id"], step["capability_id"], step["arguments"]
        if sid in known:
            raise ValueError("Duplicate step id")
        descriptor = registry.describe(cid)
        _eligible(descriptor)
        bindings = step.get("bindings", [])
        targets = set()
        for bind in bindings:
            target = bind["argument"]
            if target in targets or target in args or target in {"receipt_id", "request_id", "confirmation", "transaction_id"}:
                raise ValueError("Binding target collides with an explicit or identity argument")
            if bind["from"]["step"] not in known:
                raise ValueError("Bindings must reference an earlier step")
            targets.add(target)
        if step.get("when") and step["when"]["from"]["step"] not in known:
            raise ValueError("Condition must reference an earlier step")
        if step.get("when_status") and step["when_status"]["step"] not in known:
            raise ValueError("Status condition must reference an earlier step")
        _special_arguments(descriptor, args)
        receipt = args.get("receipt_id")
        if receipt is not None:
            if receipt in receipts:
                raise ValueError("Duplicate receipt_id in batch")
            receipts.add(receipt)
        if not bindings:
            broker.validate_invocation(cid, args)
        fingerprints[sid] = contract_fingerprint(descriptor)
        known.add(sid)
    return fingerprints


def _waves(registry, steps):
    waves, groups = [], set()
    for step in steps:
        name = step.get("parallel_group")
        if name is None:
            waves.append([step])
            continue
        if registry.describe(step["capability_id"])["risk_level"] != "read":
            raise PermissionError("Parallel groups may contain only read capabilities")
        if waves and waves[-1][0].get("parallel_group") == name:
            wave = waves[-1]
            if len(wave) >= MAX_PARALLEL:
                raise ValueError("Parallel group exceeds four calls")
            siblings = {s["id"] for s in wave}
            refs = [b["from"]["step"] for b in step.get("bindings", [])]
            if step.get("when"):
                refs.append(step["when"]["from"]["step"])
            if step.get("when_status"):
                refs.append(step["when_status"]["step"])
            if siblings.intersection(refs):
                raise ValueError("Parallel group has an internal dependency")
            wave.append(step)
        else:
            if name in groups:
                raise ValueError("Parallel groups must be contiguous")
            groups.add(name)
            waves.append([step])
    return waves


def _identity(result):
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}
    handles = {k: data[k] for k in ("task_id", "execution_request_id", "session_id", "project_id", "request_id", "status")
               if isinstance(data.get(k), str) and len(data[k]) <= 256}
    receipt = meta.get("execution_receipt")
    if isinstance(receipt, dict):
        handles["execution_receipt"] = {k: receipt[k] for k in ("task_id", "task_status", "status") if isinstance(receipt.get(k), str)}
    handles["artifact_ids"] = [x["artifact_id"] for x in result.get("artifacts", []) if isinstance(x, dict) and isinstance(x.get("artifact_id"), str) and len(x["artifact_id"]) <= 256][:32]
    return handles


async def _run_step(registry, broker, step, fingerprints, retained, statuses):
    checkpoint()
    sid, cid = step["id"], step["capability_id"]
    record = {"id": sid, "capability_id": cid}
    dispatched = False
    try:
        cond_status = step.get("when_status")
        if cond_status and statuses.get(cond_status["step"]) != cond_status["equals"]:
            return {"record": {**record, "status": "skipped"}}, None
        condition = step.get("when")
        if condition:
            actual = _reference(retained, condition["from"])
            expected = condition["equals"]
            if type(actual) is not type(expected) or actual != expected:
                return {"record": {**record, "status": "skipped"}}, None
        args = deepcopy(step["arguments"])
        for bind in step.get("bindings", []):
            args[bind["argument"]] = deepcopy(_reference(retained, bind["from"]))
        if _size(args) > MAX_ARGUMENT_BYTES:
            raise ValueError("Resolved arguments exceed byte budget")
        descriptor = registry.describe(cid)
        _eligible(descriptor)
        if step.get("parallel_group") and descriptor["risk_level"] != "read":
            raise PermissionError("Parallel capability is no longer read-only")
        if contract_fingerprint(descriptor) != fingerprints[sid]:
            raise ValueError("Capability contract changed; rediscover before a new invocation")
        _special_arguments(descriptor, args)
        broker.validate_invocation(cid, args)
        if step.get("arguments", {}).get("receipt_id"):
            record["receipt_id"] = args["receipt_id"]
        dispatched = True
        result = await broker.invoke(cid, args, expected_contract_fingerprint=fingerprints[sid])
        handles = _identity(result)
        record["handles"] = handles
        data = result.get("data") if isinstance(result.get("data"), dict) else {}
        labels = [result.get("status"), data.get("status"), data.get("execution_state")]
        if ("indeterminate" in labels or data.get("execution_complete") is False
                or "timeout" in labels or "partial" in labels or
                data.get("retry_safe") is False and data.get("status") in {"error", "blocked"}):
            record["status"], reason = "indeterminate", "child_indeterminate"
        elif any(isinstance(s, str) and s in _PENDING for s in labels):
            record["status"], reason = "pending", "child_pending"
        elif (result.get("is_error") or any(isinstance(s, str) and s in _FAILED for s in labels)
              or data.get("ok") is False or data.get("success") is False):
            record["status"], reason = "failed", "child_failed"
            if step.get("on_error") == "continue" and not any(label in ("blocked", "not_ready", "cancelled") for label in labels):
                reason = None
        else:
            record["status"], reason = "completed", None
        if _size(result) > MAX_STEP_BYTES:
            record["result_omitted"] = "retention_budget"
            return {"record": record}, reason or "retention_budget"
        if "select" in step:
            try:
                for path in step["select"].values():
                    _read_path(result, path)
            except ValueError:
                record["result_omitted"] = "selection_error"
                reason = reason or "selection_error"
        return {"record": record, "raw": result}, reason
    except TaskCancelled:
        raise
    except Exception as exc:
        record.update(status="indeterminate" if dispatched else "failed", error_type=type(exc).__name__, message=str(exc)[:500])
        return {"record": record}, "child_indeterminate" if dispatched else "validation_failed"


async def invoke_batch(registry, broker, steps, max_return_bytes=131072, receipt_id=None, resume_from=None, *, task_store=None):
    fingerprints = _preflight(registry, broker, steps)
    waves = _waves(registry, steps)
    if (receipt_id or resume_from) and task_store is None:
        raise RuntimeError("Durable composition requires TaskStore")
    if resume_from and not receipt_id:
        raise ValueError("Continuation requires a new caller-known receipt_id")
    plan_sha = hashlib.sha256(json.dumps({"steps": steps, "contracts": fingerprints},
                                         ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()
    task_id = receipt_id or uuid4().hex
    if any(s["arguments"].get("receipt_id") == task_id for s in steps):
        raise ValueError("Parent and child receipts must be distinct")
    retained, statuses, outcomes, items = {}, {}, [], []
    retained_bytes, return_bytes = 0, 0
    stop_reason, token = None, None
    if task_store is not None:
        context, items = task_store.reserve_composition(task_id, plan_sha, len(waves), resume_from)
        token = CURRENT.set(context)
    deadline = time.monotonic() + MAX_DISPATCH_SECONDS

    def accept(step, entry):
        nonlocal retained_bytes, return_bytes
        record = dict(entry["record"])
        sid = step["id"]
        statuses[sid] = record["status"]
        raw = entry.get("raw")
        if raw is not None:
            retained_bytes += _size(raw)
            if record["status"] == "completed" or (record["status"] == "failed" and step.get("on_error") == "continue"):
                retained[sid] = raw
            if record.get("result_omitted") != "selection_error":
                selected = raw if "select" not in step else {name: _read_path(raw, path) for name, path in step["select"].items()}
                output_size = _size(selected)
                if output_size + return_bytes <= max_return_bytes:
                    record["result"] = selected
                    return_bytes += output_size
                else:
                    record["result_omitted"] = "return_budget"
        outcomes.append(record)

    try:
        for i, item in enumerate(items):
            for step, entry in zip(waves[i], item["result"]["entries"], strict=True):
                if entry["record"]["id"] != step["id"]:
                    raise ValueError("Retained composition identity mismatch")
                accept(step, entry)
        for index, wave in enumerate(waves[len(items):], start=len(items)):
            checkpoint()
            if time.monotonic() >= deadline:
                stop_reason = "dispatch_deadline"
                break
            if task_store is not None:
                task_store._before_action(task_id, index)
            # A group is checked before any member dispatch and joins before any
            # later mutation. Only independent read contracts may run together.
            if len(wave) == 1:
                returned = [await _run_step(registry, broker, wave[0], fingerprints, retained, statuses)]
            else:
                returned = await asyncio.gather(*(_run_step(registry, broker, step, fingerprints, retained, statuses) for step in wave))
            entries = [entry for entry, _ in returned]
            reasons = [reason for _, reason in returned if reason]
            stop_reason = next((reason for reason in reasons if reason in {"child_indeterminate", "child_pending", "validation_failed"}), None) or (reasons[0] if reasons else None)
            limit = min(MAX_DURABLE_WAVE_BYTES - 4096 if task_store else MAX_RETAINED_BYTES,
                        MAX_RETAINED_BYTES - retained_bytes)
            if _size(entries) > limit:
                for entry in entries:
                    if entry.pop("raw", None) is not None:
                        entry["record"]["result_omitted"] = "retention_budget"
                stop_reason = stop_reason or "retention_budget"
            item = {"index": index, "tool": "capability_batch_wave", "ok": not stop_reason,
                    "result": {"entries": entries, "status": "failed" if stop_reason else "completed",
                               "execution_state": "indeterminate" if stop_reason == "child_indeterminate" else "returned",
                               "stop_reason": stop_reason}, "error": None}
            if task_store is not None:
                task_store._after_action(task_id, index, item)
            items.append(item)
            for step, entry in zip(wave, entries, strict=True):
                accept(step, entry)
            if stop_reason:
                break
        for wave in waves[len(items):]:
            outcomes.extend({"id": step["id"], "capability_id": step["capability_id"], "status": "not_started"} for step in wave)
        status = "partial" if stop_reason or any(s == "failed" for s in statuses.values()) else "completed"
        result = {"status": status, "stop_reason": stop_reason,
                  "steps": outcomes, "steps_requested": len(steps), "returned_result_bytes": return_bytes,
                  "batch_correlation_id": current_trace().get("correlation_id"), "retry_safe": False, "automatic_replay": False}
        if task_store is not None:
            task_status = "completed" if status == "completed" else "failed"
            task_store.finish_composition(task_id, items, len(waves), task_status, stop_reason)
            return SynchronousResult({**result, "composition_receipt_id": task_id,
                                     "continuation_possible": stop_reason == "dispatch_deadline"}, task_id, task_status)
        return result
    except BaseException:
        if task_store is not None:
            task_store.interrupt_composition(task_id, "Composition interrupted; inspect checkpoints; never replay started waves")
        raise
    finally:
        if token is not None:
            CURRENT.reset(token)


def register_batch_handler(registry, broker, task_store_getter=None):
    async def handler(args):
        return await invoke_batch(registry, broker, **args, task_store=task_store_getter() if task_store_getter else None)
    broker.register_internal_handler("core.capability_batch", handler)
