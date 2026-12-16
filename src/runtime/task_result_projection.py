"""Bounded, structured durable task results. No execution or replay in this layer."""
from __future__ import annotations

import json
from itertools import islice
from typing import Any

INLINE_RESULT_CHARS = 64_000
INLINE_REQUEST_CHARS = 16_000
MAX_ITEM_CHARS = 160_000
MAX_TASK_ITEM_CHARS = 6_000_000
MAX_PAGE_CHARS = 64_000
MAX_CHUNK_CHARS = 16_000
MAX_EVENT_CHARS = 24_000
MAX_PAGE_ITEMS = 20
DEFAULT_PAGE_ITEMS = 10

# These fields are diagnostics, not authorization. Preserve them before bulky
# content. The exact result is retained whenever it fits the per-item quota.
_DIAGNOSTICS = (
    "status", "returncode", "timeout", "execution_state", "execution_request_id",
    "retry_safe", "recovery", "output_capture", "failed_phase", "runner_phase",
    "stdout_truncated", "stderr_truncated", "stdout_original_length", "stderr_original_length",
)
_EVENT_PRIORITY = (
    "execution_request_id", "backend_preference", "runner_status", "runner",
    "tool", "ok", "error", "stream", "final", "truncated", "original_length",
    "permissions", "trace", "submission_trace", "content",
)


def dumps(value: Any) -> str:
    # Compact JSON; backslashreplace escapes lone surrogates for SQLite UTF-8.
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8", errors="backslashreplace"
    ).decode("utf-8")


def _text(value: Any, budget: int) -> str:
    """Bound JSON-encoded string length, including escape expansion."""
    if not isinstance(value, str):
        return ""
    if len(value) <= budget and len(dumps(value)) <= budget:
        return value
    low, high = 0, min(len(value), budget)
    while low < high:
        middle = (low + high + 1) // 2
        if len(dumps(value[:middle] + "…")) <= budget:
            low = middle
        else:
            high = middle - 1
    return value[:low] + "…"


def _error(value: Any, message_budget: int = 120) -> dict | None:
    if not isinstance(value, dict):
        return None
    result = {}
    if isinstance(value.get("type"), str):
        result["type"] = _text(value["type"], 64)
    if isinstance(value.get("message"), str):
        result["message"] = _text(value["message"], message_budget)
    return result or None


def _diagnostic(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    result = {}
    # Retain the exact small recovery invocation, or do not advertise it as a
    # callable recovery. Credentials or arbitrary large arguments are not copied.
    for key in _DIAGNOSTICS:
        field = value.get(key)
        if key == "recovery":
            if isinstance(field, dict) and len(dumps(field)) <= 220:
                result[key] = field
        elif key == "output_capture":
            if isinstance(field, dict) and len(dumps(field)) <= 180:
                result[key] = field
        elif type(field) is bool or (type(field) is int and -(2**63) <= field < 2**63):
            result[key] = field
        elif isinstance(field, str):
            if key == "execution_request_id":
                # A recovery identity must not be shortened into a false ID.
                if len(dumps(field)) <= 66:
                    result[key] = field
            else:
                result[key] = _text(field, 48)
    error = _error(value.get("error"))
    if error:
        result["error"] = error
    return result


def summarize_item(item: Any, index: int) -> dict:
    """A compact action identity/outcome; absent payload fields are deferred."""
    summary: dict[str, Any] = {"index": index, "payload_deferred": True}
    if not isinstance(item, dict):
        return summary
    if isinstance(item.get("tool"), str):
        summary["tool"] = _text(item["tool"], 80)
    if type(item.get("ok")) is bool:
        summary["ok"] = item["ok"]
    error = _error(item.get("error"))
    if "error" in item:
        summary["error"] = ({"type": error["type"]} if error and "type" in error else None)
    summary["result"] = {}
    diagnostic = _diagnostic(item.get("result", item))
    # Reserve room for 100 action summaries plus the per-item truncation
    # marker. Recovery identities and outcome precede verbose metadata.
    budget = 590
    priority = ("execution_request_id", "execution_state", "retry_safe", "returncode",
                "timeout", "recovery", "status")
    for field in priority:
        if field in diagnostic:
            _fit(summary["result"], field, diagnostic[field], budget, summary)
    if error and "message" in error:
        if summary["error"] is None:
            summary["error"] = {}
        _fit(summary["error"], "message", error["message"], budget, summary)
    for field in diagnostic:
        if field not in priority:
            _fit(summary["result"], field, diagnostic[field], budget, summary)
    return summary


def split_items(result: Any) -> tuple[str, list]:
    if isinstance(result, dict) and isinstance(result.get("results"), list):
        return "batch", result["results"]
    return "single", [result] if result is not None else []


def _keys(value: dict, priority=()) -> list[str]:
    # Limit projection work even if an external result is an extremely wide
    # object. Entire in-quota payloads are not subject to this preview limit.
    return list(dict.fromkeys([
        *(key for key in priority if key in value),
        *islice((key for key in value if isinstance(key, str) and len(key) <= 128), 128),
    ]))


def _fit(target: dict, key: str, value: Any, budget: int, root: dict) -> bool:
    present = key in target
    previous = target.get(key)
    # Skip oversized individual values without serializing the full current
    # projection repeatedly. Preserve only whole fields, never misleading
    # half-JSON arrays or partial objects.
    if len(dumps(value)) > budget:
        return False
    target[key] = value
    if len(dumps(root)) <= budget:
        return True
    if present:
        target[key] = previous
    else:
        del target[key]
    return False


def project_item(item: Any, index: int, budget: int) -> tuple[str, dict, bool, list[str]]:
    raw = dumps(item)
    summary = summarize_item(item, index)
    if len(raw) <= budget:
        return raw, summary, False, []
    # Retain as many complete, meaningful fields as fit, with diagnostic
    # fields and process output ahead of arguments which can be very large.
    projected = dict(summary)
    projected.pop("payload_deferred", None)
    omitted: list[str] = []
    if not isinstance(item, dict):
        return dumps(projected), summary, True, ["payload"]
    inner = item.get("result")
    if isinstance(inner, dict):
        projected["result"] = dict(summary["result"])
        for key in _keys(inner, (*_DIAGNOSTICS, "error", "stdout", "stderr", "content", "data", "matches")):
            if not _fit(projected["result"], key, inner[key], budget, projected):
                omitted.append("result." + key)
        if len(inner) > len(_keys(inner, (*_DIAGNOSTICS, "error", "stdout", "stderr", "content", "data", "matches"))):
            omitted.append("result.<additional fields>")
    elif "result" in item:
        if not _fit(projected, "result", inner, budget, projected):
            omitted.append("result")
    else:
        projected.pop("result", None)
    for key in _keys(item, ("index", "tool", "ok", "error", "arguments")):
        if key == "result":
            continue
        if not _fit(projected, key, item[key], budget, projected):
            omitted.append(key)
    if len(item) > len(_keys(item, ("index", "tool", "ok", "error", "arguments"))):
        omitted.append("<additional fields>")
    return dumps(projected), summary, True, omitted[:32]


def prepare_result(result: Any) -> tuple[str, dict | None, list[dict]]:
    """Return terminal summary JSON, optional paging metadata and item rows.

    The task request remains unchanged for deduplication/recovery. For large
    results the prior 2M-char all-or-nothing tail is replaced by bounded
    per-item retention with a fair quota so early failures cannot be evicted
    by a large final action.
    """
    original = dumps(result)
    if len(original) <= INLINE_RESULT_CHARS:
        return original, None, []
    kind, items = split_items(result)
    budget = min(MAX_ITEM_CHARS, MAX_TASK_ITEM_CHARS // max(1, len(items)))
    rows = []
    for index, item in enumerate(items):
        payload, summary, truncated, omitted = project_item(item, index, budget)
        summary["payload_truncated"] = truncated
        rows.append({
            "item_index": index, "payload": payload, "summary": summary,
            "original_length": len(dumps(item)), "payload_truncated": truncated,
            "omitted_fields": omitted,
        })
    if kind == "batch":
        # These counts refer to all requested/executed actions, not to the
        # number returned on a result page.
        summary_result = {
            key: result[key] for key in ("status", "actions_requested", "actions_executed")
            if key in result
        }
        summary_result["results"] = [row["summary"] for row in rows]
    else:
        summary_result = rows[0]["summary"] if rows else None
    meta = {
        "mode": "paged", "kind": kind, "item_count": len(rows),
        "original_length": len(original),
        "retained_length": sum(len(row["payload"]) for row in rows),
        "truncated_items": sum(row["payload_truncated"] for row in rows),
    }
    return dumps(summary_result), meta, rows


def compact_request(request: dict, original_length: int) -> tuple[dict, dict | None]:
    if original_length <= INLINE_REQUEST_CHARS:
        return request, None
    preview = {"arguments_omitted": True}
    if "actions" in request and isinstance(request["actions"], list):
        preview.update(actions_requested=len(request["actions"]),
                       stop_on_error=request.get("stop_on_error", True))
    elif isinstance(request.get("tool"), str):
        preview["tool"] = _text(request["tool"], 80)
    return preview, {"original_length": original_length, "truncated": True}


def project_event(data: dict) -> str:
    raw = dumps(data)
    if len(raw) <= MAX_EVENT_CHARS:
        return raw
    out: dict[str, Any] = {"payload_projection": {
        "truncated": True, "original_length": len(raw),
    }}
    # An execution_started event must retain its recovery identity even if
    # large optional evidence would otherwise displace it.
    for key in _keys(data, _EVENT_PRIORITY):
        if key == "payload_projection":
            continue
        field = data[key]
        if _fit(out, key, field, MAX_EVENT_CHARS, out):
            continue
        if key == "error":
            _fit(out, key, _error(field, 512), MAX_EVENT_CHARS, out)
        elif key == "content" and isinstance(field, str):
            remaining = MAX_EVENT_CHARS - len(dumps(out)) - 256
            if remaining > 32:
                out["content"] = _text(field, remaining)
                out["payload_projection"]["content_truncated"] = True
                out["payload_projection"]["content_original_length"] = len(field)
                if len(dumps(out)) > MAX_EVENT_CHARS:
                    out.pop("content")
    return dumps(out)


def item_record(item: Any, index: int) -> dict:
    """Inline small results support the same paging API without extra rows."""
    raw = dumps(item)
    return {"item_index": index, "payload": raw, "summary": summarize_item(item, index),
            "original_length": len(raw), "payload_truncated": False, "omitted_fields": []}


def public_item(row: dict, defer=False) -> dict:
    result = {key: row[key] for key in (
        "item_index", "original_length", "payload_truncated", "omitted_fields",
    )}
    result["retained_length"] = len(row["payload"])
    result["payload_deferred"] = defer
    result["payload"] = row["summary"] if defer else json.loads(row["payload"])
    return result


def result_page(rows: list[dict], offset: int, limit: int, total: int) -> dict:
    items = []
    size = 0
    for row in rows[:limit]:
        # The retained JSON alone can exceed the page; avoid decoding it
        # merely to discard it in favor of a summary.
        item = public_item(row, defer=len(row["payload"]) > MAX_PAGE_CHARS - 512)
        item_size = len(dumps(item)) + 1
        if size + item_size > MAX_PAGE_CHARS - 512:
            if items:
                break
            # A single item can exceed a page; make progress and expose a
            # separate explicit chunk read rather than discarding it.
            item = public_item(row, defer=True)
            item_size = len(dumps(item)) + 1
        items.append(item)
        size += item_size
    next_offset = offset + len(items)
    return {
        "status": "ready", "items": items, "offset": offset, "total_count": total,
        "returned_count": len(items),
        "next_offset": next_offset if next_offset < total else None,
    }


def result_chunk(row: dict, offset: int) -> dict:
    raw = row["payload"]
    part = raw[offset:offset + MAX_CHUNK_CHARS]
    next_offset = offset + len(part)
    return {
        "status": "ready", "item_index": row["item_index"], "offset": offset,
        "content": part, "encoding": "json", "retained_length": len(raw),
        "original_length": row["original_length"], "payload_truncated": row["payload_truncated"],
        "omitted_fields": row["omitted_fields"],
        "next_offset": next_offset if next_offset < len(raw) else None,
    }
