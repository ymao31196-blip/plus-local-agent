"""Durable identity and terminal receipt journal for the existing Runner ledger.

Reservation precedes dispatch. Lost/expired results are never permission to
re-execute; only the private, authenticated Runner transport can access this.
"""
from datetime import datetime, timezone
import json
import sqlite3
from threading import RLock

from runtime.ownership import owner_matches

MAX_RESULTS = 256
MAX_IDENTITIES = 100_000


class RunnerReceipts:
    def __init__(self, path):
        self.lock = RLock()
        self.db = sqlite3.connect(path, timeout=5, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS receipts (
            request_id TEXT PRIMARY KEY, owner INTEGER NOT NULL, fingerprint TEXT NOT NULL,
            operation TEXT NOT NULL, origin TEXT NOT NULL, phase TEXT NOT NULL,
            created TEXT NOT NULL, result TEXT, terminal_status TEXT)""")
        self.db.commit()

    def _row(self, request_id, owner):
        row = self.db.execute("SELECT * FROM receipts WHERE request_id=?", (request_id,)).fetchone()
        if row is not None and not owner_matches(row["owner"], owner):
            raise PermissionError("Execution unavailable")
        return row

    def reserve(self, request_id, owner, fingerprint, operation, runner):
        with self.lock, self.db:
            row = self._row(request_id, owner)
            if row is not None:
                if row["fingerprint"] != fingerprint or row["operation"] != operation:
                    raise ValueError("execution_request_id was already used for a different request")
                return self._response(row, runner)
            if self.db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0] >= MAX_IDENTITIES:
                raise RuntimeError("Runner identity journal full; local maintenance required; no dispatch")
            self.db.execute("INSERT INTO receipts VALUES (?,?,?,?,?,'reserved',?,NULL,NULL)",
                            (request_id, owner, fingerprint, operation, json.dumps(runner),
                             datetime.now(timezone.utc).isoformat()))
            return None

    def finish(self, request_id, response):
        raw = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
        with self.lock, self.db:
            self.db.execute("UPDATE receipts SET phase='terminal', result=?, terminal_status=? WHERE request_id=? AND phase='reserved'",
                            (raw, response["status"], request_id))
            # Retain bounded payloads, but keep ID/owner/fingerprint tombstones.
            self.db.execute("""UPDATE receipts SET result=NULL WHERE result IS NOT NULL AND request_id IN
                (SELECT request_id FROM receipts WHERE result IS NOT NULL ORDER BY created DESC LIMIT -1 OFFSET ?)""",
                            (MAX_RESULTS,))

    def _response(self, row, runner):
        common = {"execution_request_id": row["request_id"], "runner": runner,
                  "execution_origin_runner": json.loads(row["origin"]), "retry_safe": False,
                  "durable_receipt": True}
        if row["result"] is not None:
            return {**json.loads(row["result"]), **common}
        if row["phase"] == "terminal":
            return {**common, "status": "error", "error_type": "RunnerResultExpired",
                    "terminal_status": row["terminal_status"],
                    "message": "Execution completed earlier; retained output expired; do not replay"}
        return {**common, "status": "error", "error_type": "RunnerExecutionIndeterminate",
                "message": "Submission was durably reserved; terminal outcome unavailable; do not replay"}

    def result(self, request_id, owner, runner, *, sandbox_only=False):
        with self.lock:
            row = self._row(request_id, owner)
            if row is None or (sandbox_only and row["operation"] not in {"submit_sandbox", "submit_sandbox_project"}):
                raise PermissionError("Execution unavailable")
            return self._response(row, runner)

    def close(self):
        with self.lock:
            self.db.close()
