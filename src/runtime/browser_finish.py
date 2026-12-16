"""Explicit model Finish notice, bound to an actual trusted MCP invocation.

Only bounded model-reported counts are retained. Neither the notice nor its
receipt establishes task success, grants permission, or ends a browser turn.
"""
from __future__ import annotations

from contextvars import ContextVar
import re

CAPABILITY_ID = "runtime.browser_finish"
EVENT = "browser.finish_notice"
SOURCE = "browser_finish"
MAX_COUNT = 64
CALL_ID = re.compile(r"[0-9a-f]{32}\Z")
CURRENT_CALL: ContextVar[tuple[str, int] | None] = ContextVar("pla_browser_finish_call", default=None)
_COUNT = {"type": "integer", "minimum": 0, "maximum": MAX_COUNT}
FINISH_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "status": {"enum": ["review", "blocked"]},
        "checks": {"type": "object", "additionalProperties": False,
                   "properties": {key: dict(_COUNT) for key in ("passed", "failed", "unverified")},
                   "required": ["passed", "failed", "unverified"]},
        "remaining": dict(_COUNT),
    },
    "required": ["status", "checks", "remaining"],
}


def validate_notice(status, checks, remaining):
    def count(value):
        return type(value) is int and 0 <= value <= MAX_COUNT

    if (status not in ("review", "blocked") or not isinstance(checks, dict)
            or set(checks) != {"passed", "failed", "unverified"}
            or not all(count(v) for v in checks.values()) or sum(checks.values()) > MAX_COUNT
            or not count(remaining)):
        raise ValueError("Invalid bounded Finish notice")
    return {"status": status, "checks": {k: checks[k] for k in ("passed", "failed", "unverified")},
            "remaining": remaining}


def report_finish(status, checks, remaining):
    from runtime import conversation_activity as conversation

    current = CURRENT_CALL.get()
    if (not current or not CALL_ID.fullmatch(current[0])
            or current[1] != conversation.current_conversation_number()):
        raise ValueError("Finish requires the current trusted capability_invoke MCP call")
    notice = validate_notice(status, checks, remaining)
    conversation.EVENT_STORE.emit(EVENT, source=SOURCE, subject="notice",
                                  correlation_id=current[0],
                                  payload={**notice, "conversation_number": current[1]})
    return {"recorded": True, **notice,
            "note": "Model declaration only. Continue any remaining verification and report actual evidence in your reply. No completion or send permission is granted."}
