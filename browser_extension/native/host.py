"""Read-only Native Messaging adapter for PLA's existing local state plane."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import ctypes
import hashlib
import hmac
import json
from pathlib import Path
import re
import socket
import sqlite3
import struct
import sys

from runtime.activity_runtime import recent_activity
from runtime.conversation_activity import automatic_conversation_summary
from runtime.failure_diagnostics import failure_projection
from runtime.browser_modes import mode_projection
from runtime.browser_finish import EVENT as FINISH_EVENT, SOURCE as FINISH_SOURCE, validate_notice

PROTOCOL = 1
ORIGIN = "chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea/"
MAX_REQUEST = 4096
MAX_RESPONSE = 256 * 1024
SAFE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,95}\Z")
HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
FINGERPRINT = re.compile(r"[0-9a-f]{64}\Z")
RECEIPT = re.compile(r"[0-9a-f]{10}\Z")


def read_message(stream):
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError("Truncated message header")
    size, = struct.unpack("<I", header)
    if not 1 <= size <= MAX_REQUEST:
        raise ValueError("Invalid message size")
    body = stream.read(size)
    if len(body) != size:
        raise ValueError("Truncated message")
    return json.loads(body)


def write_message(stream, payload):
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > MAX_RESPONSE:
        raise ValueError("Response too large")
    stream.write(struct.pack("<I", len(body)) + body)
    stream.flush()


def listener_owner(port):
    """Read the actual IPv4 listener PID via Windows IP Helper; no shell."""
    if sys.platform != "win32":
        return None
    api = ctypes.WinDLL("iphlpapi")
    size = ctypes.c_ulong(0)
    table = api.GetExtendedTcpTable
    result = table(None, ctypes.byref(size), False, socket.AF_INET, 3, 0)
    if result != 122 or not 4 <= size.value <= 16 * 1024 * 1024:
        return None
    data = ctypes.create_string_buffer(size.value)
    if table(data, ctypes.byref(size), False, socket.AF_INET, 3, 0) != 0:
        return None
    count, = struct.unpack_from("<I", data)
    if count > (size.value - 4) // 24:
        return None
    loopback = int.from_bytes(socket.inet_aton("127.0.0.1"), "little")
    owners = {
        row[5] for row in struct.iter_unpack("<6I", data.raw[4:4 + count * 24])
        if row[0] == 2 and row[1] == loopback and socket.ntohs(row[2] & 0xffff) == port
    }
    return next(iter(owners)) if len(owners) == 1 else None


def process_identity(pid):
    if not pid or sys.platform != "win32":
        return None
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return None
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        started = datetime.fromtimestamp(ticks / 10_000_000 - 11644473600, timezone.utc)
        return Path(buf.value).resolve(), started.isoformat()
    finally:
        kernel.CloseHandle(handle)


def runtime_identity(config):
    port = config["port"]
    owner = listener_owner(port)
    info = process_identity(owner)
    if not info or info[0] != Path(config["runtime_exe"]).resolve():
        return None
    # Recheck the listener after inspecting the process, then confirm TCP readiness.
    if listener_owner(port) != owner:
        return None
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            pass
    except OSError:
        return None
    return {"pid": owner, "started_at": info[1]}


def tasks_snapshot(path, conversation_number=None, conversation_since=None):
    if not path.is_file():
        return {"available": False, "tasks": [], "counts": {}}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            # One read transaction keeps the counters and rows on the same snapshot.
            db.execute("BEGIN")
            columns = {row[1] for row in db.execute("PRAGMA table_info(tasks)")}
            conversation = "conversation_number" if "conversation_number" in columns else "NULL"
            where = " WHERE conversation_number = ?" if conversation_number is not None else ""
            args = (conversation_number,) if conversation_number is not None else ()
            if conversation_number is not None and conversation_since is not None:
                where += " AND julianday(created_at) >= julianday(?)"
                args += (conversation_since,)
            if conversation_number is not None and conversation == "NULL":
                return {"available": False, "tasks": [], "counts": {}}
            counts = dict(db.execute("SELECT status, count(*) FROM tasks" + where + " GROUP BY status", args).fetchall())
            failure = ("CASE WHEN json_valid(error) THEN "
                       "CASE json_extract(error,'$.type') WHEN 'TaskInterruptedByRestart' "
                       "THEN 'interrupted_by_restart' ELSE NULL END END"
                       if "error" in columns else "NULL")
            rows = db.execute(
                "SELECT task_id,status,created_at,started_at,finished_at,cancel_requested,"
                + conversation + " AS conversation_number," + failure + " AS failure_kind FROM tasks" + where + " "
                "ORDER BY CASE WHEN status IN ('queued','running') THEN 0 ELSE 1 END, "
                "created_at DESC LIMIT 30", args
            ).fetchall()
        statuses = {"queued", "running", "completed", "failed", "cancelled"}
        tasks = [dict(row) for row in rows if row["status"] in statuses
                 and isinstance(row["task_id"], str) and HEX_ID.fullmatch(row["task_id"])]
        for task in tasks:
            number = task["conversation_number"]
            task["conversation_number"] = number if type(number) is int and number > 0 else None
            task["cancel_requested"] = task["cancel_requested"] == 1
        return {"available": True, "tasks": tasks,
                "counts": {key: int(value) for key, value in counts.items() if key in statuses}}
    except (sqlite3.DatabaseError, OSError):
        return {"available": False, "tasks": [], "counts": {}}


def clean_activities(items):
    clean = []
    for item in items:
        tool = item.get("tool")
        if not isinstance(tool, str) or not SAFE_NAME.fullmatch(tool):
            continue
        outcome = item.get("outcome")
        if outcome not in {"success", "failed", "unknown"}:
            continue
        number = item.get("conversation_number")
        clean.append({
            "tool": tool, "started_at": item.get("started_at"),
            "finished_at": item.get("finished_at"), "outcome": outcome,
            "conversation_number": number if type(number) is int and number > 0 else None,
            **failure_projection(item),
        })
    return clean


def binding_proof(fingerprint, device_id, first_seen):
    # Separate local binding token; never export the stored session fingerprint.
    return hashlib.sha256(f"pla-browser-binding-v2:{device_id}:{fingerprint}:{first_seen}".encode()).hexdigest()


def challenge_ready(path, started_at):
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            db.execute("PRAGMA query_only=ON")
            return db.execute("SELECT 1 FROM runtime_events WHERE event_type='browser.mode_ready' AND source='browser_mode' AND julianday(timestamp)>=julianday(?) LIMIT 1",
                              (started_at,)).fetchone() is not None
    except (sqlite3.DatabaseError, OSError):
        return False


def verified_widget_call(db, payload, row, receipt_sequence, receipt_time, started_at):
    """Optional exact terminal call evidence, not an identity or idle proof."""
    call_id = payload.get("call_id")
    if not started_at or not isinstance(call_id, str) or not HEX_ID.fullmatch(call_id):
        return None
    try:
        cutoff = max(datetime.fromisoformat(started_at.replace("Z", "+00:00")),
                     datetime.fromisoformat(row[2].replace("Z", "+00:00")))
        events = db.execute(
            "SELECT sequence,timestamp,event_type,subject,payload FROM runtime_events "
            "WHERE source=? AND correlation_id=? AND event_type IN (?,?,?) "
            "ORDER BY sequence LIMIT 3",
            ("conversation_transport", call_id, "conversation.tool_started",
             "conversation.tool_finished", "conversation.tool_failed"),
        ).fetchall()
        if len(events) != 2:
            return None
        start, finish = events
        if (start[2] != "conversation.tool_started" or finish[2] != "conversation.tool_finished"
                or start[3] != finish[3] or start[3] not in {"capability_invoke", "diagnose_client"}
                or not start[0] < finish[0] < receipt_sequence):
            return None
        start_time = datetime.fromisoformat(start[1].replace("Z", "+00:00"))
        end_time = datetime.fromisoformat(finish[1].replace("Z", "+00:00"))
        if not cutoff <= start_time <= end_time <= receipt_time:
            return None
        for event in events:
            data = json.loads(event[4])
            if (not isinstance(data, dict) or data.get("identity") != "openai_session"
                    or type(data.get("conversation_number")) is not int
                    or data["conversation_number"] != row[0] or data.get("fingerprint") != row[1]):
                return None
        result = {"call_id": call_id, "tool": start[3]}
        if start[3] == "capability_invoke":
            # Notice must occur inside the one verified start/finish pair.
            # Its content is model-reported counts, not verified check results.
            notices = db.execute(
                "SELECT sequence,timestamp,subject,payload FROM runtime_events WHERE source=? AND event_type=? AND correlation_id=? ORDER BY sequence LIMIT 2",
                (FINISH_SOURCE, FINISH_EVENT, call_id),
            ).fetchall()
            if len(notices) == 1:
                seq, stamp, subject, raw = notices[0]
                try:
                    data = json.loads(raw)
                    notice_time = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                    if (subject == "notice" and start[0] < seq < finish[0] and start_time <= notice_time <= end_time
                            and isinstance(data, dict) and set(data) == {"status", "checks", "remaining", "conversation_number"}
                            and type(data["conversation_number"]) is int and data["conversation_number"] == row[0]):
                        result["finish"] = validate_notice(data["status"], data["checks"], data["remaining"])
                except (ValueError, TypeError, AttributeError, KeyError):
                    pass
        return result
    except (sqlite3.DatabaseError, TypeError, ValueError, AttributeError, IndexError):
        return None


def resolve_conversation(path, selector, device_id, started_at=None):
    if not selector or not path.is_file():
        return None
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            exact = db.execute("SELECT conversation_number, fingerprint, first_seen FROM conversation_registry WHERE fingerprint = ?",
                               (selector["route"],)).fetchone()
            method = "exact"
            row = exact
            call_receipt = None
            if "receipt" in selector:
                # Random token from hidden app UI metadata, resolved exactly.
                digest = hashlib.sha256(selector["receipt"].encode("ascii")).hexdigest()
                receipts = db.execute(
                    "SELECT timestamp,payload,sequence FROM runtime_events WHERE event_type=? AND source=? AND correlation_id=? LIMIT 2",
                    ("browser.pairing_receipt", "browser_pairing", digest),
                ).fetchall()
                if len(receipts) != 1:
                    return None
                stamp, raw, receipt_sequence = receipts[0]
                time = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if time.tzinfo is None or not 0 <= (datetime.now(timezone.utc) - time).total_seconds() <= 600:
                    return None
                payload = json.loads(raw)
                if not isinstance(payload, dict) or type(payload.get("conversation_number")) is not int:
                    return None
                row = db.execute(
                    "SELECT conversation_number,fingerprint,first_seen FROM conversation_registry WHERE conversation_number=? AND fingerprint=?",
                    (payload["conversation_number"], payload.get("fingerprint")),
                ).fetchone()
                if not row or (exact and exact != row):
                    return None
                if time < datetime.fromisoformat(row[2].replace("Z", "+00:00")):
                    return None
                method = "widget"
                call_receipt = verified_widget_call(db, payload, row, receipt_sequence, time, started_at)
            elif "challenge" in selector:
                # A user-initiated, one-shot identity check uses the existing
                # empty Goal completion report only as an opaque pairing proof.
                # No mode lease or continuation is authorized by this selector.
                if not started_at:
                    return None
                ready = db.execute("SELECT 1 FROM runtime_events WHERE event_type='browser.mode_ready' AND source='browser_mode' AND julianday(timestamp)>=julianday(?) LIMIT 1",
                                   (started_at,)).fetchone()
                reports = db.execute("SELECT timestamp,payload,subject FROM runtime_events WHERE event_type='browser.mode_report' AND source='browser_mode' AND correlation_id=? LIMIT 2",
                                     (selector["challenge"],)).fetchall()
                if not ready or len(reports) != 1:
                    return None
                stamp, raw, subject = reports[0]
                payload = json.loads(raw)
                number = payload.get("conversation_number") if isinstance(payload, dict) else None
                if type(number) is not int or number < 1 or subject != "report" or payload != {
                    "conversation_number": number, "mode": "goal", "decision": "complete", "steps": []
                }:
                    return None
                row = db.execute("SELECT conversation_number,fingerprint,first_seen FROM conversation_registry WHERE conversation_number=?",
                                 (number,)).fetchone()
                if not row or (exact and exact != row):
                    return None
                seen = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                cutoff = max(datetime.fromisoformat(started_at.replace("Z", "+00:00")),
                             datetime.fromisoformat(row[2].replace("Z", "+00:00")))
                if seen.tzinfo is None or seen < cutoff or not 0 <= (datetime.now(timezone.utc) - seen).total_seconds() <= 180:
                    return None
                method = "challenge"
            elif "code" in selector:
                rows = db.execute("SELECT conversation_number, fingerprint, first_seen FROM conversation_registry WHERE fingerprint LIKE ? LIMIT 2",
                                  (selector["code"] + "%",)).fetchall()
                if len(rows) != 1 or (exact and exact != rows[0]):
                    return None
                row, method = rows[0], "confirmed"
            elif "binding" in selector:
                binding = selector["binding"]
                row = db.execute("SELECT conversation_number, fingerprint, first_seen FROM conversation_registry WHERE conversation_number = ?",
                                 (binding["number"],)).fetchone()
                if not row or not hmac.compare_digest(binding["proof"], binding_proof(row[1], device_id, row[2])):
                    return None
                if exact and exact != row:
                    return None
                method = "confirmed"
            if not row or type(row[0]) is not int or row[0] < 1 or not FINGERPRINT.fullmatch(row[1]):
                return None
            if not isinstance(row[2], str) or datetime.fromisoformat(row[2].replace("Z","+00:00")).tzinfo is None:
                return None
            result = {"number": row[0], "proof": binding_proof(row[1], device_id, row[2]), "method": method, "first_seen":row[2]}
            if call_receipt:
                result["call_receipt"] = call_receipt
            return result
    except (sqlite3.DatabaseError, OSError, TypeError, ValueError, AttributeError):
        return None


def snapshot(config, *, verify=runtime_identity, selector=None):
    result = {"protocol": PROTOCOL, "scope": "local_global",
              "device": config["device"], "device_id": config["device_id"],
              "observed_at": datetime.now(timezone.utc).isoformat()}
    identity = verify(config)
    if not identity:
        return {**result, "state": "runtime_unavailable"}
    state = Path(config["data_root"]) / "state"
    events = state / "events.sqlite3"
    if selector and "challenge" in selector:
        result["challenge_supported"] = challenge_ready(events, identity["started_at"])
    match = resolve_conversation(events, selector, config["device_id"], identity["started_at"])
    # An existing chat without a proven match gets no other chat's records.
    if selector and not match:
        if verify(config) != identity:
            return {**result, "state": "runtime_unavailable"}
        return {**result, "state": "connected", "scope": "unmatched", "runtime_started_at": identity["started_at"],
                "activity_available": False, "activities": [], "tasks_available": False, "tasks": [], "counts": {}, "conversations": {}}
    number = match["number"] if match else None
    first_seen = match["first_seen"] if match else None
    activity = recent_activity(events, limit=30, conversation_number=number, conversation_since=first_seen)
    conversations = ({} if match else automatic_conversation_summary(
        state / "events.sqlite3", runtime_started_at=identity["started_at"]))
    tasks = tasks_snapshot(state / "tasks.sqlite3", number, first_seen)
    if match and selector and "turn" in selector:
        result["mode"] = mode_projection(events, match, identity["started_at"], selector["turn"])
    # Do not return raw payload, arguments, paths, stdout or session fingerprints.
    # If the process restarted mid-read, discard the snapshot.
    if verify(config) != identity:
        return {**result, "state": "runtime_unavailable"}
    if match and resolve_conversation(events, selector, config["device_id"], identity["started_at"]) != match:
        return {**result, "state": "runtime_unavailable"}
    if match:
        result.update(scope="conversation", match={k:match[k] for k in ("number","proof","method")})
        if "call_receipt" in match:
            result["call_receipt"] = match["call_receipt"]
    return {**result, "state": "connected", "runtime_started_at": identity["started_at"],
            "activity_available": activity["available"] and (state / "events.sqlite3").is_file(),
            "activities": clean_activities(activity["activities"]),
            "tasks_available": tasks["available"], "tasks": tasks["tasks"], "counts": tasks["counts"],
            "conversations": {k: conversations[k] for k in (
                "available", "identified_count", "recently_stopped_count", "unattributed_calls", "observed_calls") if k in conversations}}
 

def validate_config(config):
    if not isinstance(config, dict) or set(config) != {
        "data_root", "runtime_exe", "port", "device", "device_id"
    }:
        raise ValueError("Invalid config")
    if type(config["port"]) is not int or not 1024 <= config["port"] <= 65535:
        raise ValueError("Invalid port")
    for key in ("data_root", "runtime_exe"):
        if not isinstance(config[key], str) or not Path(config[key]).is_absolute():
            raise ValueError("Invalid path")
    if not isinstance(config["device"], str) or not 1 <= len(config["device"]) <= 64:
        raise ValueError("Invalid device")
    if not isinstance(config["device_id"], str) or not HEX_ID.fullmatch(config["device_id"]):
        raise ValueError("Invalid device ID")
    return config


def valid_selector(selector):
    if not isinstance(selector, dict):
        return False
    if "turn" in selector:
        if set(selector) not in ({"route", "turn"}, {"route", "binding", "turn"}) or not isinstance(selector["turn"], str) or not FINGERPRINT.fullmatch(selector["turn"]):
            return False
        selector = {key: value for key, value in selector.items() if key != "turn"}
    if set(selector) not in ({"route"}, {"route", "binding"}, {"route", "code"}, {"route", "receipt"}, {"route", "challenge"}):
        return False
    if not isinstance(selector["route"], str) or not FINGERPRINT.fullmatch(selector["route"]):
        return False
    if "code" in selector:
        return isinstance(selector["code"], str) and bool(RECEIPT.fullmatch(selector["code"]))
    if "receipt" in selector:
        return isinstance(selector["receipt"], str) and bool(FINGERPRINT.fullmatch(selector["receipt"]))
    if "challenge" in selector:
        return isinstance(selector["challenge"], str) and bool(FINGERPRINT.fullmatch(selector["challenge"]))
    if "binding" in selector:
        b = selector["binding"]
        return (isinstance(b, dict) and set(b) == {"number", "proof"} and type(b["number"]) is int
                and 0 < b["number"] <= 2**53-1 and isinstance(b["proof"], str) and bool(FINGERPRINT.fullmatch(b["proof"])))
    return True


def serve(config, input_stream, output_stream, *, get_snapshot=snapshot):
    while True:
        try:
            request = read_message(input_stream)
            if request is None:
                return
            if (not isinstance(request, dict) or type(request.get("protocol")) is not int
                    or request.get("protocol") != PROTOCOL or request.get("op") != "snapshot"
                    or set(request) not in ({"protocol", "op"}, {"protocol", "op", "conversation"})
                    or ("conversation" in request and not valid_selector(request["conversation"]))):
                write_message(output_stream, {"protocol": PROTOCOL, "state": "invalid_request"})
                continue
            write_message(output_stream, get_snapshot(config, selector=request["conversation"]) if "conversation" in request else get_snapshot(config))
        except (ValueError, OSError, TypeError, UnicodeError):
            # Native protocol stdout must never contain logs, paths or exceptions.
            return


def main():
    if len(sys.argv) < 2 or sys.argv[1] != ORIGIN:
        return 2
    base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
    try:
        config = validate_config(json.loads((base / "host-config.json").read_text(encoding="utf-8-sig")))
    except (ValueError, OSError, TypeError):
        return 3
    serve(config, sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
