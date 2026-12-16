"""SQLite task records, bounded observations, and background execution."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import sqlite3
from threading import Condition, RLock
from time import monotonic, sleep
from typing import Any
from uuid import uuid4
from tooling.internal_tool_executor import (
    LocalToolResult, classify_process_outcome, execute_actions_request, execute_local_tool,
)
from runtime.runtime_context import CURRENT, ExecutionContext, current_trace
from runtime import task_checkpoints as checkpoints
from runtime import git_release_checkpoints as release_checkpoints
from runtime import workspace_registry_checkpoints as registry_checkpoints
from runtime import artifact_mutation_checkpoints as artifact_checkpoints
from runtime import file_publication_checkpoints as publication_checkpoints
from runtime import maintenance_checkpoints as maintenance
from runtime.sync_receipt import RELEASE_RECEIPT_FIELDS, WORKSPACE_RECEIPT_FIELDS, ARTIFACT_RECEIPT_FIELDS, FILE_PUBLICATION_FIELDS, MAINTENANCE_RECEIPT_FIELDS
from runtime.sync_receipt import SynchronousResult, persisted_request, receipt_metadata, supports_local_receipt
from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER
from runtime.ownership import (CURRENT_EXECUTION_OWNER, current_execution_owner,
                               require_execution_owner, owner_matches, valid_owner)
from runtime.task_result_projection import (
    INLINE_RESULT_CHARS, INLINE_REQUEST_CHARS, DEFAULT_PAGE_ITEMS, MAX_PAGE_ITEMS,
    MAX_PAGE_CHARS, compact_request, dumps, item_record, prepare_result,
    project_event, result_chunk, result_page, split_items,
)

TERMINAL = {"completed", "failed", "cancelled"}
MAX_EVENTS = 256


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _error(kind: str, message: str, task_id: str | None = None) -> dict:
    return {"task_id": task_id, "status": "error",
            "error": {"type": kind, "message": message[:20_000]}}


class TaskStore:
    """One owner per database; in-memory default for embedded/test callers.

    Server explicitly supplies state/tasks.sqlite3. Lazy initialization maps
    corrupt/unavailable storage to structured tool errors instead of import failure.
    """
    def __init__(self, max_workers: int = 4, db_path: str | Path = ":memory:",
                 require_outside_workspace: bool = False) -> None:
        self.db_path = str(db_path)
        self.require_outside_workspace = require_outside_workspace
        self._lock = RLock()
        self._condition = Condition(self._lock)
        self._db = None
        self._owner_file = None
        self._closed = False
        self._contexts: dict[str, ExecutionContext] = {}
        self._workers = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="local-task")

    def _ensure(self) -> sqlite3.Connection:
        if self._closed:
            raise RuntimeError("TaskStore is closed")
        if self._db is not None:
            return self._db
        db = None
        try:
            if self.db_path != ":memory:":
                path = Path(self.db_path).resolve()
                if self.require_outside_workspace:
                    from tooling.local_tools import WORKSPACE
                    if path.is_relative_to(WORKSPACE):
                        raise ValueError("Task database must be outside the user workspace")
                path.parent.mkdir(parents=True, exist_ok=True)
                owner = open(str(path) + ".lock", "a+b")
                self._owner_file = owner
                owner.seek(0)
                if os.name == "nt":
                    import msvcrt
                    if os.fstat(owner.fileno()).st_size == 0:
                        owner.write(b"0")
                        owner.flush()
                    owner.seek(0)
                    msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            db = sqlite3.connect(self.db_path, timeout=5, check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, request TEXT NOT NULL, result TEXT, error TEXT, cancel_requested INTEGER NOT NULL DEFAULT 0, dropped_cursor INTEGER NOT NULL DEFAULT 0, conversation_number INTEGER)")
            if not any(col["name"] == "conversation_number" for col in db.execute("PRAGMA table_info(tasks)")):
                db.execute("ALTER TABLE tasks ADD COLUMN conversation_number INTEGER")
            db.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS events_by_task ON events(task_id, seq)")
            # Additive schema: existing inline/legacy terminal records remain readable.
            db.execute("CREATE TABLE IF NOT EXISTS task_result_pages (task_id TEXT PRIMARY KEY, metadata TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS task_result_items (task_id TEXT NOT NULL, item_index INTEGER NOT NULL, payload TEXT NOT NULL, summary TEXT NOT NULL, original_length INTEGER NOT NULL, payload_truncated INTEGER NOT NULL, omitted_fields TEXT NOT NULL, PRIMARY KEY(task_id, item_index))")
            checkpoints.initialize(db)
            release_checkpoints.initialize(db)
            registry_checkpoints.initialize(db)
            artifact_checkpoints.initialize(db)
            publication_checkpoints.initialize(db)
            maintenance.initialize(db)
            db.execute("CREATE TABLE IF NOT EXISTS task_sync_receipts (task_id TEXT PRIMARY KEY, request_sha256 TEXT NOT NULL)")
            self._db = db
            recoveries: list[tuple[str, dict[str, Any], str, int | None, int | None]] = []
            with db:
                pending = db.execute(
                    "SELECT task_id,status,request,conversation_number,cancel_requested FROM tasks WHERE status IN ('queued', 'running')"
                ).fetchall()
                for row in pending:
                    task_id = row["task_id"]
                    if row["status"] == "queued" and row["cancel_requested"]:
                        error = {"type": "TaskCancelled", "message": "Cancelled before execution"}
                        db.execute(
                            "UPDATE tasks SET status='cancelled', finished_at=?, error=? WHERE task_id=?",
                            (_now(), json.dumps(error), task_id),
                        )
                        self._event(task_id, "task_cancelled", {"error": error})
                        continue
                    request = json.loads(row["request"])
                    recovery = None
                    if row["status"] == "running" and isinstance(request, dict):
                        recovery = checkpoints.active_production_identity(db, task_id, request, _now())
                        if recovery is not None:
                            action_index, recovery_request_id = recovery
                            action = request if action_index is None else request["actions"][action_index]
                            if not isinstance(action.get("arguments"), dict):
                                recovery = None
                    if recovery is not None and valid_owner(row["conversation_number"]):
                        self._contexts[task_id] = ExecutionContext(
                            lambda kind, data, task_id=task_id: self._observe(task_id, kind, data),
                            task_id=task_id,
                        )
                        recoveries.append((task_id, request, recovery_request_id, row["conversation_number"], action_index))
                        self._event(
                            task_id,
                            "task_recovery_queued",
                            {"execution_request_id": recovery_request_id, "action_index": action_index},
                        )
                        continue
                    error = {
                        "type": "TaskInterruptedByRestart",
                        "message": "Previous runtime stopped; no replay; prior side effects may exist",
                    }
                    if checkpoints.requested_count(db, task_id) is not None:
                        self._finish_checkpoint_batch(task_id, request, error)
                    else:
                        db.execute(
                            "UPDATE tasks SET status='failed', finished_at=?, error=? WHERE task_id=?",
                            (_now(), json.dumps(error), task_id),
                        )
                        self._event(task_id, "task_failed", {"error": error})
            for task_id, request, request_id, conversation_number, action_index in recoveries:
                try:
                    self._workers.submit(
                        self._recover_production_task,
                        task_id,
                        request,
                        request_id,
                        conversation_number,
                        action_index,
                    )
                except Exception as exc:
                    self._contexts.pop(task_id, None)
                    error = {"type": type(exc).__name__, "message": str(exc)[:20_000]}
                    with db:
                        if action_index is not None:
                            self._finish_checkpoint_batch(task_id, request, error)
                        else:
                            db.execute(
                                "UPDATE tasks SET status='failed', finished_at=?, error=? WHERE task_id=?",
                                (_now(), json.dumps(error), task_id),
                            )
                            self._event(task_id, "task_failed", {"error": error})
            return db
        except Exception:
            self._db = None
            if db is not None:
                db.close()
            if self._owner_file:
                self._owner_file.close()
                self._owner_file = None
            raise

    def _event(self, task_id: str, kind: str, data: dict) -> None:
        # Called under the store lock inside a database transaction.
        now = _now()
        if kind == "execution_started":
            # Persist identity before dispatch, independently of observation size/eviction.
            checkpoints.record_execution_start(self._db, task_id, data, now)
        if kind == "git_release_checkpoint":
            release_checkpoints.record(self._db, task_id, data, now)
        if kind == "workspace_registry_checkpoint":
            registry_checkpoints.record(self._db, task_id, data, now)
        if kind == "artifact_mutation_checkpoint":
            artifact_checkpoints.record(self._db, task_id, data, now)
            if data["phase"] == "preflight":
                data = {**{k: v for k, v in data.items() if k != "targets"},
                        "planned_targets": len(data["targets"])}
        if kind == "file_publication_checkpoint":
            publication_checkpoints.record(self._db, task_id, data, now)
        if kind == "maintenance_checkpoint":
            maintenance.record(self._db, task_id, data, now)
        serialized = project_event(data)
        self._db.execute("INSERT INTO events(task_id, kind, created_at, data) VALUES (?, ?, ?, ?)",
                         (task_id, kind, now, serialized))
        cutoff = self._db.execute("SELECT seq FROM events WHERE task_id=? ORDER BY seq DESC LIMIT 1 OFFSET ?", (task_id, MAX_EVENTS)).fetchone()
        if cutoff:
            self._db.execute("UPDATE tasks SET dropped_cursor=? WHERE task_id=?", (cutoff[0], task_id))
            self._db.execute("DELETE FROM events WHERE task_id=? AND seq<=?", (task_id, cutoff[0]))
        self._condition.notify_all()

    def _observe(self, task_id: str, kind: str, data: dict) -> None:
        with self._lock, self._ensure():
            self._event(task_id, kind, data)

    def submit(self, request: dict[str, Any], request_id: str | None = None) -> dict:
        with self._lock:
            try:
                db = self._ensure()
                if not isinstance(request, dict):
                    raise ValueError("request must be an object")
                if "actions" in request and (not isinstance(request["actions"], list) or not 1 <= len(request["actions"]) <= 100):
                    raise ValueError("actions must contain 1–100 entries")
                serialized = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                if len(serialized) > 1_000_000:
                    raise ValueError("Task request exceeds 1,000,000 characters")
                number = require_execution_owner()
                if request_id is not None:
                    if not isinstance(request_id, str) or re.fullmatch(r"[0-9a-f]{32}", request_id) is None:
                        return _error("ValidationError", "request_id must be 32 lowercase hexadecimal characters")
                    previous = db.execute(
                        "SELECT request,status,conversation_number FROM tasks WHERE task_id=?", (request_id,)
                    ).fetchone()
                    if previous is not None:
                        if not owner_matches(previous["conversation_number"], number):
                            return _error("TaskRequestConflict", "request_id unavailable")
                        if db.execute("SELECT 1 FROM task_sync_receipts WHERE task_id=?", (request_id,)).fetchone():
                            return _error("TaskRequestConflict", "request_id already belongs to a synchronous receipt; query task_result")
                        previous_request = json.dumps(json.loads(previous["request"]), ensure_ascii=False,
                                                      sort_keys=True, separators=(",", ":"))
                        if previous_request != serialized or not owner_matches(previous["conversation_number"], number):
                            return _error("TaskRequestConflict", "request_id already belongs to another request or conversation")
                        return {"task_id": request_id, "status": "accepted",
                                "task_status": previous["status"], "deduplicated": True}
                if len(self._contexts) >= 256:
                    return _error("TaskQueueFull", "At most 256 active tasks are allowed")
                task_id = request_id if request_id is not None else uuid4().hex
                with db:
                    db.execute(
                        "INSERT INTO tasks(task_id,status,created_at,request,conversation_number) "
                        "VALUES (?, 'queued', ?, ?, ?)",
                        (task_id, _now(), serialized, number),
                    )
                    if "actions" in request:
                        checkpoints.register_batch(db, task_id, len(request["actions"]))
                    trace = current_trace()
                    self._event(task_id, "task_queued", {"submission_trace": trace} if trace else {})
                self._contexts[task_id] = ExecutionContext(
                    lambda kind, data: self._observe(task_id, kind, data),
                    task_id=task_id,
                )
                try:
                    self._workers.submit(self._run, task_id)
                except Exception as exc:
                    self._contexts.pop(task_id, None)
                    self._finish(task_id, "failed", None, {"type": type(exc).__name__, "message": str(exc)})
                    return _error("TaskWorkerUnavailable", "Task recorded but worker could not start", task_id)
                return {"task_id": task_id, "status": "queued"}
            except Exception as exc:
                return _error("TaskStoreError", str(exc))

    def _finish(self, task_id: str, status: str, result: Any, error: Any, *,
                prepared: tuple[str, dict | None, list[dict]] | None = None) -> tuple[str, dict | None]:
        serialized, meta, items = prepared if prepared is not None else prepare_result(result)
        # Summary, retained item rows and terminal transition commit together.
        # A paging/storage failure must not publish an apparently complete result.
        with self._db:
            self._db.execute("DELETE FROM task_result_items WHERE task_id=?", (task_id,))
            self._db.execute("DELETE FROM task_result_pages WHERE task_id=?", (task_id,))
            if meta is not None:
                self._db.execute("INSERT INTO task_result_pages(task_id,metadata) VALUES (?,?)",
                                 (task_id, dumps(meta)))
                self._db.executemany(
                    "INSERT INTO task_result_items(task_id,item_index,payload,summary,original_length,payload_truncated,omitted_fields) VALUES (?,?,?,?,?,?,?)",
                    [(task_id, item["item_index"], item["payload"], dumps(item["summary"]),
                      item["original_length"], int(item["payload_truncated"]), dumps(item["omitted_fields"]))
                     for item in items],
                )
            self._db.execute("UPDATE tasks SET status=?,result=?,error=?,finished_at=? WHERE task_id=?",
                             (status, serialized, json.dumps(error), _now(), task_id))
            # Terminal retention now owns the contents; keep checkpoint state and
            # recovery identities without duplicating potentially multi-MB payloads.
            checkpoints.release_payloads(self._db, task_id)
            self._event(task_id, "task_" + status, {"error": error})
        return serialized, meta

    def _before_action(self, task_id: str, index: int) -> None:
        with self._lock, self._ensure():
            checkpoints.begin_action(self._db, task_id, index, _now())
            self._event(task_id, "action_checkpoint_started", {"index": index})

    def _after_action(self, task_id: str, index: int, item: dict) -> None:
        with self._lock, self._ensure():
            checkpoints.return_action(self._db, task_id, index, item, _now())
            self._event(task_id, "action_checkpoint_returned", {"index": index, "ok": item["ok"]})

    def reserve_composition(self, task_id: str, plan_sha256: str, wave_count: int, resume_from=None):
        """Reserve a broker composition in the existing receipt/checkpoint store.

        A wave is one exclusive write or an explicitly independent read group.
        Retain only plan identity and bounded broker results; never replay a
        started wave after owner loss. A continuation claims its predecessor
        exactly once in the same SQLite transaction as the new receipt.
        """
        with self._lock:
            db = self._ensure()
            if not re.fullmatch(r"[0-9a-f]{32}", task_id) or not 1 <= wave_count <= 16:
                raise ValueError("Invalid composition receipt or wave count")
            number = require_execution_owner()
            if db.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
                raise ValueError("Composition receipt already exists; query task_result; no replay")
            if len(self._contexts) >= 256:
                raise RuntimeError("Task queue full")
            prior = []
            if resume_from is not None:
                old = db.execute("SELECT * FROM tasks WHERE task_id=?", (resume_from,)).fetchone()
                if old is None or not owner_matches(old["conversation_number"], number) or old["cancel_requested"] or old["status"] not in {"failed", "completed"}:
                    raise PermissionError("Continuation requires an exact terminal receipt owned by this conversation")
                old_request = json.loads(old["request"])
                if old_request.get("composition_sha256") != plan_sha256:
                    raise ValueError("Continuation plan or capability contracts changed")
                progress = checkpoints.progress(db, resume_from)
                if (progress is None or progress["actions_requested"] != wave_count or
                        progress["uncertain_indices"] or progress["truncated_checkpoint_indices"] or
                        not progress["not_started_indices"] or
                        progress["returned_indices"] != list(range(len(progress["returned_indices"])) )):
                    raise ValueError("No provably unstarted continuation, or previous results unavailable")
                if db.execute("SELECT 1 FROM tasks WHERE json_extract(request, '$.composition_resume_from')=?", (resume_from,)).fetchone():
                    raise ValueError("This receipt already has a continuation; inspect its successor")
                count = len(progress["returned_indices"])
                if db.execute("SELECT 1 FROM task_result_pages WHERE task_id=?", (resume_from,)).fetchone():
                    rows = db.execute("SELECT payload,payload_truncated FROM task_result_items WHERE task_id=? ORDER BY item_index", (resume_from,)).fetchall()
                    if any(row["payload_truncated"] for row in rows):
                        raise ValueError("Continuation requires intact retained results")
                    prior = [json.loads(row["payload"]) for row in rows]
                else:
                    prior = (json.loads(old["result"]) if old["result"] else {}).get("results", [])
                if len(prior) != count or any(item.get("index") != i or item.get("ok") is not True for i, item in enumerate(prior)):
                    raise ValueError("Continuation blocked by unsuccessful or incomplete prior wave")
            request = {"composition_sha256": plan_sha256,
                       "actions": [{"tool": "capability_batch_wave", "arguments": {}} for _ in range(wave_count)],
                       "composition_resume_from": resume_from}
            serialized, digest = persisted_request(request)
            now = _now()
            context = ExecutionContext(lambda kind, data: self._observe(task_id, kind, data), task_id=task_id)
            with db:
                db.execute("INSERT INTO tasks(task_id,status,created_at,started_at,request,conversation_number) VALUES (?, 'running', ?, ?, ?, ?)",
                           (task_id, now, now, serialized, number))
                db.execute("INSERT INTO task_sync_receipts VALUES (?,?)", (task_id, digest))
                checkpoints.register_batch(db, task_id, wave_count)
                for i, item in enumerate(prior):
                    checkpoints.begin_action(db, task_id, i, now)
                    checkpoints.return_action(db, task_id, i, item, now)
                self._event(task_id, "synchronous_receipt_started", {"submission_trace": current_trace(), "resumed_from": resume_from})
            self._contexts[task_id] = context
            return context, prior

    def finish_composition(self, task_id, items, wave_count, status, reason):
        with self._lock:
            try:
                self._finish(task_id, status, {"status": "completed" if status == "completed" else "partial",
                    "actions_requested": wave_count, "actions_executed": len(items), "results": items},
                    None if status == "completed" else {"type": "CompositionStopped", "message": reason or status})
            finally:
                self._contexts.pop(task_id, None)
                self._condition.notify_all()

    def interrupt_composition(self, task_id, reason):
        with self._lock:
            try:
                row = self._db.execute("SELECT request FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                self._finish_checkpoint_batch(task_id, json.loads(row["request"]), {"type": "CompositionInterrupted", "message": reason})
            finally:
                self._contexts.pop(task_id, None)
                self._condition.notify_all()

    def _finish_checkpoint_batch(self, task_id: str, request: dict, reason: dict,
                                 *, recovered_cancel: bool = False) -> None:
        """Reconcile only committed outcomes. Never launch remaining actions."""
        progress = checkpoints.progress(self._db, task_id)
        prepared = checkpoints.retained_batch(self._db, task_id, progress["actions_requested"])
        result = json.loads(prepared[0])
        results = result["results"]
        # Cancellation itself may have been committed before a second crash.
        latest_cancelled = (not progress["started_unreturned_indices"] and results
                            and results[-1]["index"] in progress["confirmed_cancelled_indices"])
        if recovered_cancel or latest_cancelled:
            status, error = "cancelled", {
                "type": "TaskCancelled", "message": "Runner confirmed cancellation; inspect returned actions and prior side effects",
            }
        elif progress["uncertain_indices"]:
            status, error = "failed", reason
        elif not progress["not_started_indices"]:
            status = "completed" if result["status"] == "completed" else "failed"
            error = None if status == "completed" else {
                "type": "TaskExecutionError", "message": "One or more local actions failed",
            }
        elif request.get("stop_on_error", True) and results and results[-1].get("ok") is False:
            status, error = "failed", {
                "type": "TaskExecutionError", "message": "Batch stopped on a returned failure; remaining actions were not started",
            }
        else:
            status, error = "failed", reason
        self._finish(task_id, status, None, error, prepared=prepared)

    def retain_completed_batch(self, request: dict, result: dict) -> dict:
        """Persist an already executed synchronous batch, without replaying it."""
        with self._lock:
            db = self._ensure()
            task_id = uuid4().hex
            now = _now()
            status = "completed" if result.get("status") == "completed" else "failed"
            error = None if status == "completed" else {
                "type": "TaskExecutionError", "message": "One or more local actions failed",
            }
            with db:
                db.execute(
                    "INSERT INTO tasks(task_id,status,created_at,started_at,request,conversation_number) VALUES (?,?,?,?,?,?)",
                    (task_id, "running", now, now, dumps(request), require_execution_owner()),
                )
                self._event(task_id, "task_retained_after_execution", {"submission_trace": current_trace()})
                serialized, meta = self._finish(task_id, status, result, error)
            # Keep the actual synchronous outcome, including partial/error
            # (transaction callers must not mistake it for a queued action).
            return {
                **json.loads(serialized), "task_id": task_id, "task_status": status,
                "execution_complete": True, "retry_safe": False,
                "result_paging": meta,
                "next": {"capability_id": "runtime.task_result",
                         "arguments": {"task_id": task_id, "result_offset": 0}},
                "message": "Batch already executed. Result retained for paging; do not resubmit.",
            }

    def execute_confirmed_release(self, request: dict, receipt_id: str | None = None) -> dict:
        """Called only by the broker's confirmation-gated release adapters."""
        args = request.get("arguments", {})
        if (request.get("tool") not in RELEASE_RECEIPT_FIELDS or "actions" in request
                or args.get("root") != "pla"
                or (request.get("tool") == "git_push" and args.get("confirmation") != "PUSH")):
            return _error("ValidationError", "Invalid confirmed release request")
        return self.execute_synchronous(request, receipt_id, _confirmed_release=True)

    def probe_git_release(self, task_id: str) -> dict:
        """Explicit read-only Git observation; never changes the receipt or refs."""
        with self._lock:
            db = self._ensure()
            row = db.execute("SELECT tasks.request, tasks.status, tasks.conversation_number FROM tasks JOIN task_sync_receipts USING(task_id) WHERE task_id=?", (task_id,)).fetchone()
            if row is None or not owner_matches(row["conversation_number"], current_execution_owner()):
                return _error("TaskNotFound", "Release receipt unavailable in this conversation", task_id)
            request = json.loads(row["request"])
            recovery = release_checkpoints.inspect(db, task_id)
            if request.get("tool") not in RELEASE_RECEIPT_FIELDS or not recovery["phases"]:
                return _error("ValidationError", "No retained release preflight", task_id)
            if row["status"] not in TERMINAL and task_id in self._contexts:
                return _error("ValidationError", "Release action still active; query task_result first", task_id)
        from tooling.local_tools import inspect_git_release
        return {"task_id": task_id, "historical_state": recovery["state"],
                **inspect_git_release(request, recovery["phases"][0])}

    def execute_confirmed_workspace(self, request: dict, receipt_id: str | None = None) -> dict:
        """Reserved for the broker's confirmation-gated permission adapters."""
        if request.get("tool") not in WORKSPACE_RECEIPT_FIELDS or "actions" in request:
            return _error("ValidationError", "Invalid confirmed workspace registry request")
        return self.execute_synchronous(request, receipt_id, _confirmed_workspace=True)

    def probe_workspace_registry(self, task_id: str) -> dict:
        with self._lock:
            db = self._ensure()
            row = db.execute("SELECT tasks.request, tasks.status, tasks.conversation_number FROM tasks JOIN task_sync_receipts USING(task_id) WHERE task_id=?", (task_id,)).fetchone()
            if row is None or not owner_matches(row["conversation_number"], current_execution_owner()):
                return _error("TaskNotFound", "Workspace registry receipt unavailable in this conversation", task_id)
            request = json.loads(row["request"])
            recovery = registry_checkpoints.inspect(db, task_id)
            if request.get("tool") not in WORKSPACE_RECEIPT_FIELDS or not recovery["phases"]:
                return _error("ValidationError", "No retained workspace registry preflight", task_id)
            if row["status"] not in TERMINAL and task_id in self._contexts:
                return _error("ValidationError", "Workspace change still active; query task_result first", task_id)
        # Never acquire the registry mutation lock while holding TaskStore's
        # lock: permission writes publish durable phases in the opposite order.
        from tooling import local_tools
        from host.workspace_manager import inspect_registry_receipt
        return {"task_id": task_id, "historical_state": recovery["state"],
                **inspect_registry_receipt(local_tools.workspace_config_path(), local_tools.PLA_ROOT, recovery["phases"][0])}

    def execute_confirmed_artifact(self, request: dict, receipt_id: str | None = None) -> dict:
        """Reserved for the confirmation-gated destructive artifact adapters."""
        tool, args = request.get("tool"), request.get("arguments")
        if (tool not in ARTIFACT_RECEIPT_FIELDS or "actions" in request or not isinstance(args, dict)
                or set(args) != ARTIFACT_RECEIPT_FIELDS[tool]
                or (tool == "artifact_gc" and type(args["recover_interrupted"]) is not bool)
                or (tool == "artifact_revoke" and (not isinstance(args["artifact_id"], str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,255}", args["artifact_id"])))):
            return _error("ValidationError", "Invalid confirmed artifact mutation request")
        return self.execute_synchronous(request, receipt_id, _confirmed_artifact=True)

    def probe_artifact_mutation(self, task_id: str, target_offset: int = 0, target_limit: int = 100) -> dict:
        if (type(target_offset) is not int or not 0 <= target_offset <= 2**63-1
                or type(target_limit) is not int or not 1 <= target_limit <= 100):
            return _error("ValidationError", "Invalid target paging", task_id)
        with self._lock:
            db = self._ensure()
            row = db.execute("SELECT tasks.request, tasks.status, tasks.conversation_number FROM tasks JOIN task_sync_receipts USING(task_id) WHERE task_id=?", (task_id,)).fetchone()
            if row is None or not owner_matches(row["conversation_number"], current_execution_owner()):
                return _error("TaskNotFound", "Artifact mutation receipt unavailable in this conversation", task_id)
            if json.loads(row["request"]).get("tool") not in ARTIFACT_RECEIPT_FIELDS:
                return _error("ValidationError", "Not an artifact mutation receipt", task_id)
            if row["status"] not in TERMINAL and task_id in self._contexts:
                return _error("ValidationError", "Artifact mutation still active; query task_result first", task_id)
            recovery = artifact_checkpoints.inspect(db, task_id, target_offset, target_limit)
            if not recovery["preflight"]:
                return _error("ValidationError", "No retained artifact mutation preflight", task_id)
        # The filesystem lease is never acquired under the TaskStore lock.
        from artifacts.artifact_bridge import inspect_artifact_mutation
        return {"task_id": task_id, "historical_state": recovery["state"],
                "total_targets": recovery["total_targets"], "target_offset": target_offset,
                "next_target_offset": recovery["next_target_offset"],
                **inspect_artifact_mutation(recovery["preflight"], recovery["targets"])}

    def execute_file_publication(self, request: dict, receipt_id: str | None = None) -> dict:
        """Dedicated broker adapters; download retains its original confirmation."""
        tool, args = request.get("tool"), request.get("arguments")
        if tool not in FILE_PUBLICATION_FIELDS or "actions" in request or not isinstance(args, dict):
            return _error("ValidationError", "Invalid file publication request")
        extra = {"destination_path"} if tool == "artifact_materialize" else {"url", "destination"}
        if (set(args) != FILE_PUBLICATION_FIELDS[tool] | extra
                or not isinstance(args["root"], str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", args["root"])
                or type(args["overwrite"]) is not bool):
            return _error("ValidationError", "Invalid file publication arguments")
        if tool == "artifact_materialize" and (
                not isinstance(args["artifact_id"], str) or not re.fullmatch(r"(?:artifact://bridge/)?[A-Za-z0-9_-]{1,255}", args["artifact_id"])
                or (args["expected_sha256"] is not None and
                    (not isinstance(args["expected_sha256"], str) or not re.fullmatch(r"[0-9a-fA-F]{64}", args["expected_sha256"])))):
            return _error("ValidationError", "Invalid materialization reference or expected digest")
        return self.execute_synchronous(request, receipt_id, _file_publication=True)

    def probe_file_publication(self, task_id: str) -> dict:
        with self._lock:
            db = self._ensure()
            row = db.execute("SELECT tasks.request, tasks.status, tasks.conversation_number FROM tasks JOIN task_sync_receipts USING(task_id) WHERE task_id=?", (task_id,)).fetchone()
            if row is None or not owner_matches(row["conversation_number"], current_execution_owner()):
                return _error("TaskNotFound", "File publication receipt unavailable in this conversation", task_id)
            if json.loads(row["request"]).get("tool") not in FILE_PUBLICATION_FIELDS:
                return _error("ValidationError", "Not a file publication receipt", task_id)
            if row["status"] not in TERMINAL and task_id in self._contexts:
                return _error("ValidationError", "File publication still active; query task_result first", task_id)
            recovery = publication_checkpoints.inspect(db, task_id)
            if not recovery["phases"]:
                return _error("ValidationError", "No retained file publication preflight", task_id)
        return {"task_id": task_id, "historical_state": recovery["state"],
                **publication_checkpoints.observe(recovery["phases"])}

    def execute_confirmed_maintenance(self, request: dict, receipt_id: str | None = None) -> dict:
        tool, args = request.get("tool"), request.get("arguments")
        if tool not in MAINTENANCE_RECEIPT_FIELDS or "actions" in request or not isinstance(args,dict):
            return _error("ValidationError","Invalid maintenance request")
        if tool == "git_refresh_index":
            if (set(args)!={"root","cwd","changes","expected_head"} or args["root"]!="pla"
                    or not isinstance(args["expected_head"],str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}",args["expected_head"])):
                return _error("ValidationError","Invalid fixed-root Git refresh")
        elif (set(args)!={"root","directory"} or not isinstance(args["root"],str)
              or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}",args["root"])):
            return _error("ValidationError","Invalid workspace index request")
        return self.execute_synchronous(request,receipt_id,_confirmed_maintenance=True)

    def probe_maintenance(self,task_id: str) -> dict:
        with self._lock:
            db=self._ensure()
            row=db.execute("SELECT tasks.request,tasks.status,tasks.conversation_number FROM tasks JOIN task_sync_receipts USING(task_id) WHERE task_id=?",(task_id,)).fetchone()
            if row is None or not owner_matches(row["conversation_number"],current_execution_owner()):
                return _error("TaskNotFound","Maintenance receipt unavailable in this conversation",task_id)
            if json.loads(row["request"]).get("tool") not in MAINTENANCE_RECEIPT_FIELDS:
                return _error("ValidationError","Not a maintenance receipt",task_id)
            if row["status"] not in TERMINAL and task_id in self._contexts:
                return _error("ValidationError","Maintenance still active; query task_result first",task_id)
            recovery=maintenance.inspect(db,task_id)
            if not recovery["phases"]:
                return _error("ValidationError","No retained maintenance preflight",task_id)
        return {"task_id":task_id,"historical_state":recovery["state"],**maintenance.observe(recovery)}

    def execute_synchronous(self, request: dict, receipt_id: str | None = None, *, _confirmed_release=False, _confirmed_workspace=False, _confirmed_artifact=False, _file_publication=False, _confirmed_maintenance=False) -> dict:
        """Reserve and commit identity before dispatch; run inline, never enqueue.

        Explicit receipt IDs are recovery handles, not permission to replay.
        A duplicate (even a completed one) must use the read-only result path.
        """
        trace = current_trace()
        task_id = receipt_id if receipt_id is not None else trace.get("correlation_id") or uuid4().hex
        with self._lock:
            try:
                if not isinstance(task_id, str) or not re.fullmatch(r"[0-9a-f]{32}", task_id):
                    return _error("ValidationError", "receipt_id must be 32 lowercase hexadecimal characters")
                db = self._ensure()
                is_batch = "actions" in request
                if not is_batch and not (supports_local_receipt(request.get("tool")) or
                        (_confirmed_release and request.get("tool") in RELEASE_RECEIPT_FIELDS) or
                        (_confirmed_workspace and request.get("tool") in WORKSPACE_RECEIPT_FIELDS) or
                        (_confirmed_artifact and request.get("tool") in ARTIFACT_RECEIPT_FIELDS) or
                        (_file_publication and request.get("tool") in FILE_PUBLICATION_FIELDS) or
                        (_confirmed_maintenance and request.get("tool") in MAINTENANCE_RECEIPT_FIELDS)):
                    return _error("ValidationError", "Tool is not supported by synchronous receipts")
                serialized, digest = persisted_request(request)
                if len(serialized) > 1_000_000:
                    raise ValueError("Synchronous receipt request exceeds 1,000,000 characters")
                if is_batch and (not isinstance(request["actions"], list) or not 1 <= len(request["actions"]) <= 100):
                    raise ValueError("actions must contain 1–100 entries")
                number = require_execution_owner()
                previous = db.execute("SELECT request,status,conversation_number FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if previous is not None:
                    receipt = db.execute("SELECT request_sha256 FROM task_sync_receipts WHERE task_id=?", (task_id,)).fetchone()
                    if not receipt or receipt["request_sha256"] != digest or not owner_matches(previous["conversation_number"], number):
                        return _error("TaskRequestConflict", "receipt_id already belongs to another request or conversation")
                    return SynchronousResult({"status": "blocked", "reason": "receipt_already_exists",
                        **receipt_metadata(task_id, previous["status"]),
                        "deduplicated": True, "message": "Receipt already exists; no action was replayed. Query task_result."},
                        task_id, previous["status"])
                if len(self._contexts) >= 256:
                    return _error("TaskQueueFull", "At most 256 active tasks are allowed")
                now = _now()
                context = ExecutionContext(lambda kind, data: self._observe(task_id, kind, data), task_id=task_id)
                with db:
                    db.execute("INSERT INTO tasks(task_id,status,created_at,started_at,request,conversation_number) VALUES (?, 'running', ?, ?, ?, ?)",
                               (task_id, now, now, serialized, number))
                    db.execute("INSERT INTO task_sync_receipts VALUES (?,?)", (task_id, digest))
                    if is_batch:
                        checkpoints.register_batch(db, task_id, len(request["actions"]))
                    self._event(task_id, "synchronous_receipt_started", {"submission_trace": trace})
                self._contexts[task_id] = context
            except Exception as exc:
                return {**_error("TaskReceiptUnavailable", str(exc)), "request_submitted": False,
                        "message": "Execution receipt could not be committed; no action was dispatched."}

        token = CURRENT.set(context)
        result = None
        try:
            context.check()
            if is_batch:
                result = execute_actions_request(request["actions"], request.get("stop_on_error", True),
                    before_action=lambda index: self._before_action(task_id, index),
                    after_action=lambda index, item: self._after_action(task_id, index, item))
                value = result
                failed = result["status"] != "completed"
                items = result["results"]
            else:
                # Keep direct native exceptions and data semantics; do not go
                # through the batch adapter, which catches those exceptions.
                from tooling.local_tools import LOCAL_TOOL_FUNCTIONS
                from runtime.activity_runtime import result_failed
                tool = request["tool"]
                try:
                    if _confirmed_workspace:
                        # Keep these permission-changing functions out of the
                        # generic execution mapping and batch allowlist.
                        from tooling.local_tools import workspace_root_upsert, workspace_root_remove
                        function = {"workspace_root_upsert": workspace_root_upsert,
                                    "workspace_root_remove": workspace_root_remove}[tool]
                    elif _confirmed_artifact:
                        from artifacts.artifact_bridge import artifact_gc, revoke_artifact
                        function = (lambda **args: artifact_gc(dry_run=False, _receipt=True, **args)) if tool == "artifact_gc" else (
                            lambda **args: revoke_artifact(_receipt=True, **args))
                    elif _file_publication:
                        from artifacts.artifact_bridge import materialize_artifact
                        from tooling.network_operations import http_download
                        publication = {"artifact_materialize": materialize_artifact, "http_download": http_download}[tool]
                        function = lambda **args: publication(_receipt=True, **args)
                    elif _confirmed_maintenance:
                        from tooling.local_tools import git_refresh_index
                        from tooling.workspace_index import index_init,index_refresh
                        maintenance_function={"git_refresh_index":git_refresh_index,
                            "workspace_index_init":index_init,"workspace_index_refresh":index_refresh}[tool]
                        function=lambda **args: maintenance_function(_receipt=True,**args)
                    else:
                        function = LOCAL_TOOL_FUNCTIONS[tool]
                    value = function(**request["arguments"])
                except Exception as exc:
                    if tool != "run_process":
                        raise
                    from execution.execution_runner_runtime import runner_failure_result
                    value = runner_failure_result(exc)
                    if value is None:
                        raise
                if tool in {"run_process", "run_powershell"} and isinstance(value, dict):
                    outcome = classify_process_outcome(tool, value)
                else:
                    failed = result_failed(value)
                    retained = value
                    if _confirmed_workspace:
                        # Normal direct response still returns registry status;
                        # durable history stores only operation evidence.
                        retained = {key: val for key, val in value.items() if key in
                                    {"config_exists", "config_sha256", "updated_root", "removed_root"}}
                        retained["roots_withheld"] = True
                    elif _confirmed_artifact:
                        retained = {key: val for key, val in value.items() if key in
                                    {"status", "artifact_id", "revoked", "dry_run", "artifact_count",
                                     "live_count", "expired_count", "protected_ancestor_count",
                                     "candidate_count", "reclaimable_bytes", "removed_count"}}
                        if tool == "artifact_gc":
                            retained["interrupted_recovery"] = {
                                key: value["interrupted_recovery"][key] for key in ("removed_count", "truncated")}
                            retained["details_withheld"] = True
                    elif _file_publication:
                        retained = {key: val for key, val in value.items() if key in
                                    {"artifact_id", "root", "sha256", "size", "overwritten",
                                     "previous_sha256", "bytes_downloaded", "http_status", "transport"}}
                        retained["details_withheld"] = True
                    elif _confirmed_maintenance:
                        retained={key:val for key,val in value.items() if key in
                                  {"status","head","tree_unchanged","index_only","operation","root","engine","indexed_files_preflight"}}
                        retained["details_withheld"]=True
                    outcome = LocalToolResult(tool, not failed, retained,
                        {"type": "TaskExecutionError", "message": "Native action returned failure"} if failed else None)
                result = outcome.to_dict()
                failed = not outcome.ok
                items = [result]
            indeterminate = any(isinstance(item.get("result"), dict) and
                                item["result"].get("execution_state") == "indeterminate" for item in items)
            status = "failed" if failed or indeterminate else "completed"
            error = {"type": "TaskExecutionError", "message": "One or more local actions failed"} if failed else None
            if indeterminate:
                error = {"type": "RunnerExecutionIndeterminate", "message": "Inspect the original Runner result; no replay"}
            elif context.cancelled.is_set() and not (not is_batch and isinstance(value, dict)
                    and isinstance(value.get("production"), dict) and value["production"].get("status") == "runner"):
                status = "cancelled"
                error = {"type": "TaskCancelled", "message": "Cancellation requested; inspect prior side effects"}
            try:
                with self._lock:
                    saved, meta = self._finish(task_id, status, result, error)
            except Exception:
                # Outcome exists but the terminal commit did not succeed.
                # The committed receipt/checkpoints still prohibit blind replay.
                summary = json.loads(prepare_result(result)[0])
                return SynchronousResult({**summary, "action_status": value.get("status", status),
                    "status": "partial", "result_paging_unavailable": True, "retry_safe": False,
                    "task_id": task_id, "error": {"type": "TaskResultRetentionError",
                    "message": "Action already ran; terminal receipt write failed. Query task_result; do not resubmit."}}, task_id, "running")
            if is_batch and meta is not None:
                value = {**json.loads(saved), "task_id": task_id, "task_status": status,
                         "execution_complete": not indeterminate, "retry_safe": False, "result_paging": meta,
                         "next": {"capability_id": "runtime.task_result", "arguments": {"task_id": task_id, "result_offset": 0}},
                         "message": "Batch already executed. Result retained for paging; do not resubmit."}
            return SynchronousResult(value, task_id, status)
        except Exception as exc:
            error = {"type": type(exc).__name__, "message": str(exc)[:20_000]}
            receipt_status = "running"
            with self._lock:
                try:
                    if is_batch:
                        self._finish_checkpoint_batch(task_id, request, error)
                    else:
                        stored_error = ({**error, "message": "Workspace registry operation failed; inspect retained phases."}
                                        if _confirmed_workspace else error)
                        if _confirmed_artifact:
                            stored_error = {**error, "message": "Artifact mutation failed; inspect retained target evidence."}
                        if _file_publication:
                            stored_error = {**error, "message": "File publication failed; inspect retained destination evidence."}
                        if _confirmed_maintenance:
                            stored_error={**error,"message":"Maintenance failed; inspect retained phase evidence."}
                        self._finish(task_id, "failed", None, stored_error)
                    receipt_status = self._db.execute("SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()["status"]
                except Exception:
                    pass  # Existing durable intent remains available after restart.
            if is_batch:
                return SynchronousResult({"status": "error", "task_id": task_id, "retry_safe": False,
                    "error": error, "message": "Batch interrupted; query task_result before considering further actions."},
                    task_id, receipt_status)
            if _confirmed_release:
                return SynchronousResult({"status": "error", "task_id": task_id, "retry_safe": False,
                    "error": error, "message": "Release failed or interrupted; inspect task_result and observed refs, never replay."},
                    task_id, receipt_status)
            if _confirmed_workspace:
                return SynchronousResult({"status": "error", "task_id": task_id, "retry_safe": False,
                    "error": error, "message": "Workspace change failed or interrupted; inspect task_result and registry evidence, never replay."},
                    task_id, receipt_status)
            if _confirmed_artifact:
                return SynchronousResult({"status": "error", "task_id": task_id, "retry_safe": False,
                    "error": error, "message": "Artifact mutation failed or interrupted; inspect task_result and current target evidence, never replay."},
                    task_id, receipt_status)
            if _file_publication:
                return SynchronousResult({"status": "error", "task_id": task_id, "retry_safe": False,
                    "error": error, "message": "File publication failed or interrupted; inspect task_result and destination evidence, never replay."},
                    task_id, receipt_status)
            if _confirmed_maintenance:
                return SynchronousResult({"status":"error","task_id":task_id,"retry_safe":False,
                    "error":error,"message":"Maintenance failed or interrupted; inspect task_result and maintenance receipt, never replay."},
                    task_id,receipt_status)
            raise
        finally:
            CURRENT.reset(token)
            with self._lock:
                self._contexts.pop(task_id, None)
                self._condition.notify_all()

    def _recover_production_task(
        self,
        task_id: str,
        request: dict[str, Any],
        execution_request_id: str,
        conversation_number: int | None = None,
        action_index: int | None = None,
    ) -> None:
        token = None
        owner_token = CURRENT_EXECUTION_OWNER.set(conversation_number)
        conversation_token = CURRENT_CONVERSATION_NUMBER.set(
            conversation_number if type(conversation_number) is int and conversation_number > 0 else None
        )
        try:
            context = self._contexts[task_id]
            token = CURRENT.set(context)
            action = request if action_index is None else request["actions"][action_index]
            arguments = action["arguments"]
            requested_timeout = arguments.get("timeout", 120)
            if isinstance(requested_timeout, bool) or not isinstance(requested_timeout, int):
                requested_timeout = 120
            requested_timeout = max(1, min(requested_timeout, 300))
            deadline = monotonic() + requested_timeout + 30
            from execution.execution_runner_runtime import (
                cancel_execution_runner_request, execution_runner_result, cancelled_runner_result,
            )
            from tooling.local_tools import recover_run_process_result

            self._observe(
                task_id,
                "task_recovery_started",
                {"execution_request_id": execution_request_id},
            )
            # A crash can occur after persisting cancellation intent but before
            # contacting Runner. Forward the same exact request id idempotently;
            # never resubmit the command.
            with self._lock:
                cancel_requested = bool(self._db.execute(
                    "SELECT cancel_requested FROM tasks WHERE task_id=?", (task_id,),
                ).fetchone()["cancel_requested"])
            if cancel_requested:
                try:
                    forwarded = cancel_execution_runner_request(execution_request_id)
                    if forwarded.get("status") not in {"cancellation_requested", "already_terminal"}:
                        raise RuntimeError("Runner did not acknowledge recovered cancellation")
                    self._observe(task_id, "execution_cancellation_forwarded", {
                        "execution_request_id": execution_request_id,
                        "runner_status": forwarded.get("status"),
                        "recovered": True,
                    })
                except Exception as exc:
                    self._observe(task_id, "execution_cancellation_forward_failed", {
                        "execution_request_id": execution_request_id,
                        "error_type": type(exc).__name__,
                        "recovered": True,
                    })
                    raise

            # Cancellation is a Runner terminal outcome, not a local polling
            # exception. Wait for the original execution result, even when the
            # cancellation request was made concurrently after this restart.
            while monotonic() < deadline:
                response = execution_runner_result(execution_request_id)
                status = response.get("status")
                if status == "running":
                    sleep(0.05)
                    continue
                if status in {"completed", "cancelled"}:
                    if status == "completed":
                        run_result = recover_run_process_result(
                            arguments,
                            response,
                            task_id=task_id,
                            execution_request_id=execution_request_id,
                        )
                        outcome = classify_process_outcome("run_process", run_result)
                    else:
                        cancelled_result = cancelled_runner_result(execution_request_id, response)
                        outcome = LocalToolResult("run_process", False, cancelled_result, cancelled_result["error"])
                    with self._lock:
                        self._event(
                            task_id,
                            "execution_recovered_after_restart",
                            {
                                "execution_request_id": execution_request_id,
                                "runner": response.get("runner", {}),
                            },
                        )
                        if action_index is not None:
                            item = {"index": action_index, "arguments": arguments, **outcome.to_dict()}
                            with self._db:
                                checkpoints.return_action(self._db, task_id, action_index, item, _now())
                                self._event(task_id, "action_checkpoint_returned", {
                                    "index": action_index, "ok": outcome.ok, "recovered": True,
                                })
                            self._finish_checkpoint_batch(task_id, request, {
                                "type": "TaskInterruptedByRestart",
                                "message": "Original Runner action recovered; remaining actions were not replayed",
                            }, recovered_cancel=status == "cancelled")
                            return
                        # Runner's observed terminal outcome wins over a late
                        # cancellation intent; already_terminal is not cancelled.
                        if status == "cancelled":
                            final_status = "cancelled"
                            error = {
                                "type": "TaskCancelled",
                                "message": "Cancellation acknowledged; inspect result for prior side effects",
                            }
                        elif outcome.ok:
                            final_status, error = "completed", None
                        else:
                            final_status = "failed"
                            error = {"type": "TaskExecutionError", "message": "One or more local actions failed"}
                        self._finish(task_id, final_status, outcome.to_dict(), error)
                    return
                if status == "error":
                    raise RuntimeError(
                        "production Runner recovery failed: "
                        + str(response.get("message") or response.get("error_type") or "unknown error")
                    )
                raise RuntimeError("production Runner recovery returned an invalid status")
            raise TimeoutError(
                "Timed out recovering production execution result; "
                f"execution_request_id={execution_request_id}"
            )
        except Exception as exc:
            with self._lock:
                # An unreachable/unknown Runner cannot prove that a requested
                # cancellation took effect. Do not claim successful cancellation.
                error = {"type": type(exc).__name__, "message": str(exc)[:20_000]}
                try:
                    if action_index is not None:
                        self._finish_checkpoint_batch(task_id, request, error)
                    else:
                        self._finish(task_id, "failed", None, error)
                except Exception:
                    pass
        finally:
            if token is not None:
                CURRENT.reset(token)
            CURRENT_CONVERSATION_NUMBER.reset(conversation_token)
            CURRENT_EXECUTION_OWNER.reset(owner_token)
            with self._lock:
                self._contexts.pop(task_id, None)

    def _run(self, task_id: str) -> None:
        token = None
        conversation_token = None
        owner_token = None
        try:
            with self._lock:
                db = self._ensure()
                row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if row["status"] != "queued":
                    return
                context = self._contexts[task_id]
                with db:
                    db.execute("UPDATE tasks SET status='running',started_at=? WHERE task_id=?", (_now(), task_id))
                    self._event(task_id, "task_started", {})
                request = json.loads(row["request"])
                number = row["conversation_number"]
            # Worker threads do not inherit ContextVar state; restore only the
            # numeric identity, not MCP request objects or other contexts.
            owner_token = CURRENT_EXECUTION_OWNER.set(number)
            require_execution_owner()
            conversation_token = CURRENT_CONVERSATION_NUMBER.set(
                number if type(number) is int and number > 0 else None
            )
            token = CURRENT.set(context)
            context.check()
            if "actions" in request:
                result = execute_actions_request(
                    request["actions"], request.get("stop_on_error", True),
                    before_action=lambda index: self._before_action(task_id, index),
                    after_action=lambda index, item: self._after_action(task_id, index, item),
                )
                failed = result["status"] != "completed"
            else:
                outcome = execute_local_tool(request["tool"], request["arguments"])
                result = outcome.to_dict()
                failed = not outcome.ok
            error = {"type": "TaskExecutionError", "message": "One or more local actions failed"} if failed else None
            with self._lock:
                action_results = result.get("results", []) if "actions" in request else [result]
                indeterminate = next((
                    item["result"] for item in action_results
                    if isinstance(item, dict) and isinstance(item.get("result"), dict)
                    and item["result"].get("execution_state") == "indeterminate"
                ), None)
                if indeterminate is not None:
                    # A local cancellation flag cannot prove what happened in
                    # the Runner. Preserve the P1 recovery ID and do not replay.
                    status = "failed"
                    error = {"type": "RunnerExecutionIndeterminate",
                             "message": "Execution or cancellation unconfirmed; inspect original Runner result"}
                elif ("actions" not in request and request.get("tool") == "run_process"
                        and isinstance(result.get("result"), dict)
                        and isinstance(result["result"].get("production"), dict)
                        and result["result"]["production"].get("status") == "runner"):
                    # This is a verified terminal Runner result. A late cancel
                    # flag cannot turn completed work into cancelled work.
                    status = "failed" if failed else "completed"
                else:
                    status = "cancelled" if context.cancelled.is_set() else "failed" if failed else "completed"
                    if status == "cancelled":
                        error = {"type": "TaskCancelled", "message": "Cancellation acknowledged; inspect result for prior side effects"}
                self._finish(task_id, status, result, error)
        except Exception as exc:
            with self._lock:
                context = self._contexts.get(task_id)
                status = "cancelled" if context and context.cancelled.is_set() else "failed"
                try:
                    error = {"type": type(exc).__name__, "message": str(exc)[:20_000]}
                    if checkpoints.requested_count(self._db, task_id) is not None:
                        original = self._db.execute("SELECT request FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                        self._finish_checkpoint_batch(task_id, json.loads(original["request"]), error)
                    else:
                        self._finish(task_id, status, None, error)
                except Exception:
                    # Reads expose storage errors; the next owner recovers without replay.
                    pass
        finally:
            if token is not None:
                CURRENT.reset(token)
            if conversation_token is not None:
                CURRENT_CONVERSATION_NUMBER.reset(conversation_token)
            if owner_token is not None:
                CURRENT_EXECUTION_OWNER.reset(owner_token)
            with self._lock:
                self._contexts.pop(task_id, None)

    def _paged_row(self, row: sqlite3.Row) -> dict:
        return {
            "item_index": row["item_index"], "payload": row["payload"],
            "summary": json.loads(row["summary"]), "original_length": row["original_length"],
            "payload_truncated": bool(row["payload_truncated"]),
            "omitted_fields": json.loads(row["omitted_fields"]),
        }

    def _result_view(self, record: dict, task_id: str, row: sqlite3.Row,
                     result_offset: int | None, result_limit: int,
                     result_item: int | None, result_chunk_offset: int) -> dict:
        explicit = result_offset is not None or result_item is not None
        meta_row = self._db.execute(
            "SELECT metadata FROM task_result_pages WHERE task_id=?", (task_id,),
        ).fetchone()
        meta = json.loads(meta_row["metadata"]) if meta_row else None
        inline_result = record["result"]
        legacy_tail = (meta is None and isinstance(inline_result, dict)
                       and inline_result.get("encoding") == "json_tail"
                       and inline_result.get("truncated") is True)
        inline_items = None
        if legacy_tail:
            record["result_paging"] = {"mode": "legacy_truncated", "recoverable": False,
                                       "message": "Original result was discarded by an older runtime; do not replay."}
        elif meta is None and inline_result is not None and (
                explicit or len(row["result"] or "") > INLINE_RESULT_CHARS):
            # Intact legacy inline records can be paged without rewriting them.
            kind, inline_items = split_items(inline_result)
            if len(row["result"] or "") > INLINE_RESULT_CHARS:
                meta = {"mode": "inline_legacy_paged", "kind": kind,
                        "item_count": len(inline_items), "original_length": len(row["result"]),
                        "truncated_items": 0}
                from runtime.task_result_projection import summarize_item
                summaries = [summarize_item(item, i) for i, item in enumerate(inline_items)]
                if kind == "batch":
                    record["result"] = {
                        **{key: inline_result[key] for key in ("status", "actions_requested", "actions_executed")
                           if key in inline_result}, "results": summaries,
                    }
                else:
                    record["result"] = summaries[0] if summaries else None
        if meta is not None:
            record["result_paging"] = {
                **meta, "next": {"capability_id": "runtime.task_result",
                                 "arguments": {"task_id": task_id, "result_offset": 0,
                                               "result_limit": DEFAULT_PAGE_ITEMS}},
            }
        if not explicit:
            return record
        record["result_available"] = inline_result is not None
        record.pop("request", None)
        record.pop("result", None)
        key = "result_chunk" if result_item is not None else "result_page"
        if legacy_tail:
            record[key] = {"status": "unavailable", "reason": "legacy_json_tail"}
            return record
        if record["status"] not in TERMINAL:
            record[key] = {"status": "not_ready"}
            return record
        if inline_result is None:
            record[key] = {"status": "unavailable", "reason": "no_terminal_result"}
            return record
        paged = meta_row is not None
        if paged:
            total = meta["item_count"]
        else:
            if inline_items is None:
                _, inline_items = split_items(inline_result)
            total = len(inline_items)
        if result_item is not None:
            if result_item >= total:
                return _error("ValidationError", "result_item outside retained result", task_id)
            if paged:
                stored = self._db.execute(
                    "SELECT * FROM task_result_items WHERE task_id=? AND item_index=?",
                    (task_id, result_item),
                ).fetchone()
                if stored is None:
                    return _error("TaskStoreError", "Retained result item missing; no replay", task_id)
                item = self._paged_row(stored)
            else:
                item = item_record(inline_items[result_item], result_item)
            if result_chunk_offset > len(item["payload"]):
                return _error("ValidationError", "result_chunk_offset outside retained payload", task_id)
            record[key] = result_chunk(item, result_chunk_offset)
        else:
            if result_offset > total:
                return _error("ValidationError", "result_offset outside retained result", task_id)
            if paged:
                stored = self._db.execute(
                    "SELECT * FROM task_result_items WHERE task_id=? AND item_index>=? ORDER BY item_index LIMIT ?",
                    (task_id, result_offset, result_limit),
                ).fetchall()
                items = [self._paged_row(item) for item in stored]
                if [item["item_index"] for item in items] != list(
                        range(result_offset, min(total, result_offset + result_limit))):
                    return _error("TaskStoreError", "Retained result page missing items; no replay", task_id)
            else:
                items = [item_record(item, i) for i, item in enumerate(
                    inline_items[result_offset:result_offset+result_limit], result_offset)]
            record[key] = result_page(items, result_offset, result_limit, total)
        return record

    def _get_once(self, task_id: str, cursor: int | None = None, *,
                  result_offset: int | None = None, result_limit: int = DEFAULT_PAGE_ITEMS,
                  result_item: int | None = None, result_chunk_offset: int = 0) -> dict[str, Any]:
        with self._lock:
            try:
                if cursor is not None and (type(cursor) is not int or cursor < 0):
                    return _error("ValidationError", "cursor must be a non-negative integer", task_id)
                db = self._ensure()
                row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                if row is None or not owner_matches(row["conversation_number"], current_execution_owner()):
                    return _error("TaskNotFound", "Task unavailable", task_id)
                record = dict(row)
                for name in ("request", "result", "error"):
                    record[name] = json.loads(record[name]) if record[name] is not None else None
                if record["status"] not in TERMINAL | {"queued", "running"} or not isinstance(record["request"], dict):
                    raise ValueError("Malformed task record")
                is_receipt = db.execute("SELECT 1 FROM task_sync_receipts WHERE task_id=?", (task_id,)).fetchone() is not None
                if record["status"] in {"queued", "running"} and task_id not in self._contexts:
                    unavailable = _error("TaskStoreError", "Worker stopped without persisting a terminal record; restart recovery required; do not replay", task_id)
                    if is_receipt:
                        unavailable.update(synchronous_receipt=True, retry_safe=False)
                        if record["request"].get("tool") in RELEASE_RECEIPT_FIELDS:
                            unavailable["git_release_recovery"] = release_checkpoints.inspect(db, task_id)
                        if record["request"].get("tool") in WORKSPACE_RECEIPT_FIELDS:
                            unavailable["workspace_registry_recovery"] = registry_checkpoints.inspect(db, task_id)
                        if record["request"].get("tool") in ARTIFACT_RECEIPT_FIELDS:
                            unavailable["artifact_mutation_recovery"] = artifact_checkpoints.inspect(db, task_id)
                        if record["request"].get("tool") in FILE_PUBLICATION_FIELDS:
                            unavailable["file_publication_recovery"] = publication_checkpoints.inspect(db, task_id)
                        if record["request"].get("tool") in MAINTENANCE_RECEIPT_FIELDS:
                            unavailable["maintenance_recovery"]=maintenance.inspect(db,task_id)
                    if (record["request"].get("tool") == "project_verify_acceptance"
                            and isinstance(record["request"].get("arguments"), dict)):
                        from project.verification_promotion import inspect_receipt
                        unavailable["verification_recovery"] = inspect_receipt(task_id, record["request"]["arguments"])
                    progress = checkpoints.progress(db, task_id)
                    if progress is not None:
                        unavailable["batch_checkpoint"] = {**progress, "state": "owner_lost"}
                    else:
                        recovery_query = checkpoints.single_recovery_query(db, task_id, record["request"])
                        if recovery_query is not None:
                            unavailable["execution_recovery"] = recovery_query
                    return unavailable
                record["cancel_requested"] = bool(record["cancel_requested"])
                if is_receipt:
                    record.update(synchronous_receipt=True, retry_safe=False)
                    if record["request"].get("tool") in RELEASE_RECEIPT_FIELDS:
                        record["git_release_recovery"] = release_checkpoints.inspect(db, task_id)
                    if record["request"].get("tool") in WORKSPACE_RECEIPT_FIELDS:
                        record["workspace_registry_recovery"] = registry_checkpoints.inspect(db, task_id)
                    if record["request"].get("tool") in ARTIFACT_RECEIPT_FIELDS:
                        record["artifact_mutation_recovery"] = artifact_checkpoints.inspect(db, task_id)
                    if record["request"].get("tool") in FILE_PUBLICATION_FIELDS:
                        record["file_publication_recovery"] = publication_checkpoints.inspect(db, task_id)
                    if record["request"].get("tool") in MAINTENANCE_RECEIPT_FIELDS:
                        record["maintenance_recovery"]=maintenance.inspect(db,task_id)
                progress = checkpoints.progress(db, task_id)
                if progress is not None:
                    record["batch_checkpoint"] = {
                        **progress, "state": "terminal" if record["status"] in TERMINAL else "active",
                    }
                elif ("actions" in record["request"] and record["status"] == "failed"
                      and isinstance(record["error"], dict)
                      and record["error"].get("type") == "TaskInterruptedByRestart"):
                    record["batch_checkpoint"] = {
                        "state": "legacy_unavailable", "retry_safe": False,
                        "message": "No durable action checkpoints in this older record; prior effects are unknown",
                    }
                if progress is None and record["status"] in {"running", "failed"}:
                    recovery_query = checkpoints.single_recovery_query(db, task_id, record["request"])
                    if recovery_query is not None:
                        record["execution_recovery"] = recovery_query
                if (record["status"] in {"failed", "cancelled"}
                        and record["request"].get("tool") == "project_verify_acceptance"
                        and isinstance(record["request"].get("arguments"), dict)):
                    from project.verification_promotion import inspect_receipt
                    record["verification_recovery"] = inspect_receipt(task_id, record["request"]["arguments"])
                dropped = record.pop("dropped_cursor")
                if cursor is None:
                    record = self._result_view(record, task_id, row, result_offset, result_limit,
                                               result_item, result_chunk_offset)
                    if "request" in record:
                        record["request"], preview = compact_request(record["request"], len(row["request"]))
                        if preview is not None:
                            record["request_projection"] = preview
                if cursor is not None:
                    record["result_available"] = record["result"] is not None
                    record.pop("request")
                    record.pop("result")
                    first = db.execute("SELECT MIN(seq) FROM events WHERE task_id=?", (task_id,)).fetchone()[0]
                    rows = db.execute("SELECT * FROM events WHERE task_id=? AND seq>? ORDER BY seq LIMIT 64", (task_id, cursor)).fetchall()
                    events, size = [], 0
                    for event in rows:
                        item = {"cursor": event["seq"], "type": event["kind"],
                                "created_at": event["created_at"], "data": json.loads(event["data"])}
                        cost = len(dumps(item)) + 1
                        if events and size + cost > MAX_PAGE_CHARS:
                            break
                        events.append(item)
                        size += cost
                    record["events"] = events
                    record["next_cursor"] = events[-1]["cursor"] if events else cursor
                    record["events_truncated"] = cursor < dropped
                    record["dropped_through_cursor"] = dropped
                    record["oldest_cursor"] = first
                    record["has_more"] = bool(db.execute("SELECT 1 FROM events WHERE task_id=? AND seq>?", (task_id, record["next_cursor"])).fetchone())
                return record
            except Exception as exc:
                return _error("TaskStoreError", str(exc), task_id)

    def get(
        self, task_id: str, cursor: int | None = None, wait_seconds: float = 0.0, *,
        result_offset: int | None = None, result_limit: int = DEFAULT_PAGE_ITEMS,
        result_item: int | None = None, result_chunk_offset: int = 0,
    ) -> dict[str, Any]:
        if (
            isinstance(wait_seconds, bool)
            or not isinstance(wait_seconds, (int, float))
            or not 0 <= wait_seconds <= 60
        ):
            return _error(
                "ValidationError", "wait_seconds must be a number between 0 and 60", task_id,
            )
        if (type(result_limit) is not int or not 1 <= result_limit <= MAX_PAGE_ITEMS
                or any(value is not None and (type(value) is not int or value < 0)
                       for value in (result_offset, result_item))
                or type(result_chunk_offset) is not int or result_chunk_offset < 0
                or (result_chunk_offset != 0 and result_item is None)
                or (cursor is not None and (result_offset is not None or result_item is not None))
                or (result_offset is not None and result_item is not None)):
            return _error("ValidationError", "Invalid result paging; use one of cursor, result_offset or result_item", task_id)
        paging = dict(result_offset=result_offset, result_limit=result_limit,
                      result_item=result_item, result_chunk_offset=result_chunk_offset)
        if wait_seconds == 0:
            return self._get_once(task_id, cursor, **paging)

        deadline = monotonic() + wait_seconds
        with self._condition:
            while True:
                record = self._get_once(task_id, cursor, **paging)
                if record.get("status") == "error":
                    return record
                if record["status"] in TERMINAL or (
                    cursor is not None and (record.get("events") or record.get("has_more"))
                ):
                    record["wait_timed_out"] = False
                    return record
                remaining = deadline - monotonic()
                if remaining <= 0:
                    record["wait_timed_out"] = True
                    return record
                self._condition.wait(remaining)

    def cancel(self, task_id: str) -> dict:
        with self._lock:
            record = self.get(task_id)
            if record["status"] == "error" or record["status"] in TERMINAL:
                return record
            try:
                context = self._contexts.get(task_id)
                if context is None:
                    return _error("TaskStoreError", "Task has no active owner", task_id)
                execution_request_id = None
                with self._db:
                    self._db.execute("UPDATE tasks SET cancel_requested=1 WHERE task_id=?", (task_id,))
                    if not record["cancel_requested"]:
                        self._event(task_id, "cancellation_requested", {})
                    original = self._db.execute("SELECT request FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                    recovery = checkpoints.active_production_identity(
                        self._db, task_id, json.loads(original["request"]), _now(),
                    )
                    if recovery is not None:
                        _, execution_request_id = recovery
                if execution_request_id is not None:
                    try:
                        from execution.execution_runner_runtime import cancel_execution_runner_request

                        forwarded = cancel_execution_runner_request(execution_request_id)
                        self._event(
                            task_id,
                            "execution_cancellation_forwarded",
                            {
                                "execution_request_id": execution_request_id,
                                "runner_status": forwarded.get("status"),
                            },
                        )
                    except Exception as exc:
                        self._event(
                            task_id,
                            "execution_cancellation_forward_failed",
                            {
                                "execution_request_id": execution_request_id,
                                "error_type": type(exc).__name__,
                            },
                        )
                context.cancel()
                if record["status"] == "queued":
                    self._finish(task_id, "cancelled", None, {"type": "TaskCancelled", "message": "Cancelled before execution"})
                return self.get(task_id)
            except Exception as exc:
                return _error("TaskStoreError", str(exc), task_id)

    def close(self) -> None:
        self._workers.shutdown(wait=True)
        with self._lock:
            if self._db:
                self._db.close()
                self._db = None
            if self._owner_file:
                self._owner_file.close()
                self._owner_file = None
            self._closed = True

    def initialize(self) -> dict:
        with self._lock:
            try:
                self._ensure()
                return {"status": "ready"}
            except Exception as exc:
                return _error("TaskStoreError", str(exc))


TASK_STORE = TaskStore(db_path=os.environ.get("AGENT_TASK_DB", str(Path(__file__).resolve().parents[2] / "state" / "tasks.sqlite3")),
                       require_outside_workspace=True)
