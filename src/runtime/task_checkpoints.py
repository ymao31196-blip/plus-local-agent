"""Durable execution identities and bounded per-action checkpoints.

The observation ring is not authoritative for recovery. These records are
written under TaskStore's lock in its SQLite transaction. No replay here.
"""
from __future__ import annotations

import json
import re
from runtime.task_result_projection import (
    INLINE_RESULT_CHARS, MAX_ITEM_CHARS, MAX_TASK_ITEM_CHARS, dumps, project_item,
)

_SINGLE = -1
_ID = re.compile(r"[0-9a-fA-F]{32}")


def initialize(db) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS task_batch_progress (task_id TEXT PRIMARY KEY, requested INTEGER NOT NULL)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS task_action_checkpoints ("
        "task_id TEXT NOT NULL, action_index INTEGER NOT NULL, state TEXT NOT NULL, "
        "started_at TEXT NOT NULL, returned_at TEXT, payload TEXT, summary TEXT, "
        "original_length INTEGER, payload_truncated INTEGER, omitted_fields TEXT, "
        "PRIMARY KEY(task_id,action_index))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS task_execution_identities ("
        "task_id TEXT NOT NULL, action_index INTEGER NOT NULL, execution_request_id TEXT NOT NULL, "
        "backend_preference TEXT NOT NULL, recorded_at TEXT NOT NULL, "
        "PRIMARY KEY(task_id,action_index))"
    )


def register_batch(db, task_id: str, requested: int) -> None:
    db.execute("INSERT INTO task_batch_progress VALUES (?,?)", (task_id, requested))


def requested_count(db, task_id: str) -> int | None:
    row = db.execute("SELECT requested FROM task_batch_progress WHERE task_id=?", (task_id,)).fetchone()
    return row["requested"] if row else None


def active_index(db, task_id: str) -> int | None:
    row = db.execute(
        "SELECT action_index FROM task_action_checkpoints WHERE task_id=? AND state='started'",
        (task_id,),
    ).fetchone()
    return row["action_index"] if row else None


def record_execution_start(db, task_id: str, data: dict, now: str) -> None:
    """Record the exact most recent execution identity BEFORE backend dispatch."""
    candidate = data.get("execution_request_id")
    backend = data.get("backend_preference")
    if not isinstance(candidate, str) or not _ID.fullmatch(candidate) or not isinstance(backend, str):
        return
    index = active_index(db, task_id) if requested_count(db, task_id) is not None else _SINGLE
    if index is None:
        # A tracked batch has no executing action between checkpoints.
        return
    db.execute(
        "INSERT INTO task_execution_identities VALUES (?,?,?,?,?) "
        "ON CONFLICT(task_id,action_index) DO UPDATE SET "
        "execution_request_id=excluded.execution_request_id,backend_preference=excluded.backend_preference,"
        "recorded_at=excluded.recorded_at",
        (task_id, index, candidate, backend[:80], now),
    )


def _identity(db, task_id: str, index: int):
    return db.execute(
        "SELECT execution_request_id,backend_preference FROM task_execution_identities "
        "WHERE task_id=? AND action_index=?", (task_id, index),
    ).fetchone()


def active_production_identity(db, task_id: str, request: dict, now: str) -> tuple[int | None, str] | None:
    """Only the CURRENT action may be recovered/cancelled. Legacy singles
    can migrate an intact execution_started observation once; legacy batches
    cannot safely associate a historic process with a particular action.
    """
    count = requested_count(db, task_id)
    if count is not None:
        index = active_index(db, task_id)
        if index is None:
            return None
        actions = request.get("actions")
        if not isinstance(actions, list) or not 0 <= index < len(actions):
            return None
        action = actions[index]
        if not isinstance(action, dict) or action.get("tool") != "run_process":
            return None
    else:
        if request.get("tool") != "run_process":
            return None
        index = _SINGLE
    identity = _identity(db, task_id, index)
    if identity is None and index == _SINGLE:
        event = db.execute(
            "SELECT data FROM events WHERE task_id=? AND kind='execution_started' ORDER BY seq DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        if event:
            try:
                data = json.loads(event["data"])
            except (TypeError, json.JSONDecodeError):
                data = None
            if isinstance(data, dict):
                record_execution_start(db, task_id, data, now)
                identity = _identity(db, task_id, index)
    if identity is None or identity["backend_preference"] != "production_runner":
        return None
    candidate = identity["execution_request_id"]
    if not _ID.fullmatch(candidate):
        return None
    return (None if index == _SINGLE else index, candidate)


def single_recovery_query(db, task_id: str, request: dict) -> dict | None:
    """Read-only; legacy migration is confined to startup/cancellation."""
    if request.get("tool") != "run_process":
        return None
    identity = _identity(db, task_id, _SINGLE)
    if identity is None or identity["backend_preference"] != "production_runner":
        return None
    candidate = identity["execution_request_id"]
    if not _ID.fullmatch(candidate):
        return None
    return {"capability_id": "runtime.execution_runner_result",
            "arguments": {"execution_request_id": candidate}, "retry_safe": False}


def begin_action(db, task_id: str, index: int, now: str) -> None:
    count = requested_count(db, task_id)
    previous = db.execute(
        "SELECT COUNT(*) AS n FROM task_action_checkpoints WHERE task_id=? AND state='returned'",
        (task_id,),
    ).fetchone()["n"]
    if count is None or not 0 <= index < count or previous != index or active_index(db, task_id) is not None:
        raise RuntimeError("Invalid action checkpoint sequence; no action dispatched")
    db.execute(
        "INSERT INTO task_action_checkpoints(task_id,action_index,state,started_at) VALUES (?,?,'started',?)",
        (task_id, index, now),
    )


def return_action(db, task_id: str, index: int, item: dict, now: str) -> None:
    count = requested_count(db, task_id)
    if count is None or active_index(db, task_id) != index or item.get("index") != index:
        raise RuntimeError("Invalid action checkpoint return; no further action dispatched")
    budget = min(MAX_ITEM_CHARS, MAX_TASK_ITEM_CHARS // count)
    payload, summary, truncated, omitted = project_item(item, index, budget)
    summary["payload_truncated"] = truncated
    changed = db.execute(
        "UPDATE task_action_checkpoints SET state='returned',returned_at=?,payload=?,summary=?,"
        "original_length=?,payload_truncated=?,omitted_fields=? "
        "WHERE task_id=? AND action_index=? AND state='started'",
        (now, payload, dumps(summary), len(dumps(item)), int(truncated), dumps(omitted), task_id, index),
    ).rowcount
    if changed != 1:
        raise RuntimeError("Action checkpoint transition failed; no further action dispatched")


def progress(db, task_id: str) -> dict | None:
    count = requested_count(db, task_id)
    if count is None:
        return None
    returned, uncertain, unreturned, truncated, recoveries, cancelled = [], [], [], [], [], []
    rows = db.execute(
        "SELECT action_index,state,summary,payload_truncated FROM task_action_checkpoints "
        "WHERE task_id=? ORDER BY action_index", (task_id,),
    ).fetchall()
    seen = set()
    for row in rows:
        index = row["action_index"]
        seen.add(index)
        if row["state"] == "returned":
            returned.append(index)
            summary = json.loads(row["summary"])
            if row["payload_truncated"]:
                truncated.append(index)
            state = summary.get("result", {}).get("execution_state")
            if state == "indeterminate":
                uncertain.append(index)
            elif state == "cancelled":
                cancelled.append(index)
        elif row["state"] == "started":
            uncertain.append(index)
            unreturned.append(index)
        if index in uncertain:
            identity = _identity(db, task_id, index)
            if identity and identity["backend_preference"] == "production_runner":
                recoveries.append({
                    "index": index, "capability_id": "runtime.execution_runner_result",
                    "arguments": {"execution_request_id": identity["execution_request_id"]},
                })
    not_started = [index for index in range(count) if index not in seen]
    return {
        "actions_requested": count, "returned_indices": returned,
        "uncertain_indices": uncertain, "started_unreturned_indices": unreturned,
        "not_started_indices": not_started,
        "truncated_checkpoint_indices": truncated, "confirmed_cancelled_indices": cancelled,
        "recovery_queries": recoveries,
        "retry_safe": False,
    }


def retained_batch(db, task_id: str, requested: int) -> tuple[str, dict | None, list[dict]]:
    """Reconstruct a terminal result using committed prefix only; preserve
    original omission metadata rather than treating projections as originals.
    """
    rows = []
    for row in db.execute(
        "SELECT * FROM task_action_checkpoints WHERE task_id=? AND state='returned' ORDER BY action_index",
        (task_id,),
    ):
        if row["payload"] is None:
            raise RuntimeError("Checkpoint payload unavailable before terminal commit")
        rows.append({
            "item_index": row["action_index"], "payload": row["payload"],
            "summary": json.loads(row["summary"]), "original_length": row["original_length"],
            "payload_truncated": bool(row["payload_truncated"]),
            "omitted_fields": json.loads(row["omitted_fields"]),
        })
    if [row["item_index"] for row in rows] != list(range(len(rows))):
        raise RuntimeError("Non-contiguous action checkpoints; no replay")
    successes = sum(row["summary"].get("ok") is True for row in rows)
    status = "completed" if successes == requested else "partial" if successes else "error"
    base = {"status": status, "actions_requested": requested, "actions_executed": len(rows)}
    if not any(row["payload_truncated"] for row in rows):
        inline = dumps({**base, "results": [json.loads(row["payload"]) for row in rows]})
        if len(inline) <= INLINE_RESULT_CHARS:
            return inline, None, []
    meta = {
        "mode": "paged", "kind": "batch", "item_count": len(rows),
        "original_length": len(dumps({**base, "results": []})) + sum(row["original_length"] for row in rows) + max(0, len(rows)-1),
        "retained_length": sum(len(row["payload"]) for row in rows),
        "truncated_items": sum(row["payload_truncated"] for row in rows),
    }
    return dumps({**base, "results": [row["summary"] for row in rows]}), meta, rows


def release_payloads(db, task_id: str) -> None:
    """Terminal result now owns payloads. Keep small evidence and identities."""
    db.execute("UPDATE task_action_checkpoints SET payload=NULL WHERE task_id=?", (task_id,))
