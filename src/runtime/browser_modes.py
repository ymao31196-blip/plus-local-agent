"""Bounded, opt-in Browser Companion reports; never a tool execution grant.

The model gets a fresh opaque turn challenge only when the user starts a mode.
Reports are scoped by the existing trusted MCP middleware, not by arguments.
The Native Host reads this projection; it never writes runtime state.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3

REPORT_EVENT = "browser.mode_report"
READY_EVENT = "browser.mode_ready"
SOURCE = "browser_mode"
TOKEN = re.compile(r"[0-9a-f]{64}\Z")
MODES = ("plan", "goal", "loop")
DECISIONS = ("progress", "continue", "complete", "blocked")
STEP_STATES = ("pending", "in_progress", "completed")
REPORT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "turn": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "mode": {"enum": list(MODES)},
        "decision": {"enum": list(DECISIONS)},
        "steps": {"type": "array", "maxItems": 12, "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"title": {"type": "string", "minLength": 1, "maxLength": 100},
                           "status": {"enum": list(STEP_STATES)}},
            "required": ["title", "status"]}},
    },
    "required": ["turn", "mode", "decision", "steps"],
}


def validate_report(mode, decision, steps):
    if mode not in MODES or decision not in DECISIONS or not isinstance(steps, list) or len(steps) > 12:
        raise ValueError("Invalid mode report")
    if mode == "plan" and ((not steps and decision != "blocked") or decision == "continue"):
        raise ValueError("Plan requires steps and does not auto-continue")
    if mode == "loop" and decision == "complete":
        raise ValueError("Loop can continue or block, not declare completion")
    clean = []
    for step in steps:
        if not isinstance(step, dict) or set(step) != {"title", "status"}:
            raise ValueError("Invalid plan step")
        title, status = step["title"], step["status"]
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 100 or status not in STEP_STATES or any(ord(c) < 32 for c in title):
            raise ValueError("Invalid plan step")
        clean.append({"title": title.strip(), "status": status})
    if sum(s["status"] == "in_progress" for s in clean) > 1:
        raise ValueError("Only one plan step may be in progress")
    if decision == "complete" and any(s["status"] != "completed" for s in clean):
        raise ValueError("Incomplete plan cannot be reported complete")
    return {"mode": mode, "decision": decision, "steps": clean}


def report_mode(turn, mode, decision, steps):
    from runtime.conversation_activity import current_conversation_number
    from runtime.event_runtime import EVENT_STORE
    number = current_conversation_number()
    if not number:
        raise ValueError("A trusted MCP conversation is required")
    if not isinstance(turn, str) or not TOKEN.fullmatch(turn):
        raise ValueError("Invalid turn challenge")
    payload = validate_report(mode, decision, steps)
    EVENT_STORE.emit(REPORT_EVENT, source=SOURCE, subject="report",
                     correlation_id=hashlib.sha256(turn.encode("ascii")).hexdigest(),
                     payload={**payload, "conversation_number": number})
    return {"recorded": True, "decision": decision,
            "note": "Model-reported progress only. This report grants no execution or send permission."}


def mode_projection(path: Path, match, started_at, turn_digest):
    """Only exact, current-runtime reports for this already verified conversation.

    Multiple terminal reports (or progress after terminal) are ambiguous. An
    unresolved MCP start prevents continuation, independent of task counts.
    """
    unavailable = {"available": False, "report": None, "pending_tools": None}
    if not match or not isinstance(turn_digest, str) or not TOKEN.fullmatch(turn_digest):
        return unavailable
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            ready = db.execute("SELECT 1 FROM runtime_events WHERE event_type=? AND source=? AND julianday(timestamp)>=julianday(?) LIMIT 1",
                               (READY_EVENT, SOURCE, started_at)).fetchone()
            if not ready:
                return unavailable
            rows = db.execute("SELECT timestamp,payload FROM runtime_events WHERE event_type=? AND source=? AND correlation_id=? ORDER BY sequence LIMIT 129",
                              (REPORT_EVENT, SOURCE, turn_digest)).fetchall()
            if len(rows) > 128:
                return unavailable
            cutoff = max(datetime.fromisoformat(started_at.replace("Z", "+00:00")), datetime.fromisoformat(match["first_seen"].replace("Z", "+00:00")))
            last = None
            for timestamp, raw in rows:
                payload = json.loads(raw)
                if type(payload.get("conversation_number")) is not int or payload["conversation_number"] != match["number"]:
                    # A challenge used by another conversation is not authority.
                    return unavailable
                seen = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                if not cutoff <= seen <= datetime.now(timezone.utc) or (last and last["decision"] != "progress"):
                    return unavailable
                last = validate_report(payload.get("mode"), payload.get("decision"), payload.get("steps"))
            pending = db.execute("""SELECT 1 FROM runtime_events s
                WHERE s.event_type='conversation.tool_started' AND s.source='conversation_transport'
                AND julianday(s.timestamp)>=julianday(?)
                AND CASE WHEN json_valid(s.payload) THEN json_type(s.payload,'$.conversation_number')='integer'
                    AND json_extract(s.payload,'$.conversation_number')=? ELSE 0 END
                AND NOT EXISTS (SELECT 1 FROM runtime_events e WHERE e.correlation_id=s.correlation_id
                    AND e.source=s.source AND e.sequence>s.sequence
                    AND e.event_type IN ('conversation.tool_finished','conversation.tool_failed')) LIMIT 1""",
                (cutoff.isoformat(), match["number"])).fetchone()
        return {"available": True, "report": last, "pending_tools": bool(pending)}
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError):
        return unavailable
