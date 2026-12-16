"""Offline audit-shape replay for the exact R5 native host verifier.
Only event order, tool subjects and measured durations are retained. Identifiers,
clock cutoff and invalid variants are synthetic. Not a live Native Host test.
"""
import ast
import json
import sqlite3
import re
from pathlib import Path
from datetime import datetime, timezone, timedelta
from hashlib import sha256

HEX_ID = re.compile(r"[0-9a-f]{32}\Z")
FINISH_SOURCE = "browser_finish"
FINISH_EVENT = "browser.finish_notice"
def validate_notice(*_):
    raise AssertionError("No Finish notices in this bounded sample")

host = Path(__file__).resolve().parents[1] / "native" / "host.py"
data = host.read_bytes()
assert sha256(data).hexdigest() == "c951c2dddba4b669cc78c1ee5b36e50abbed5dd4bb61b42fc4d0f6ffe4a50465", "Review host source drift"
node = next(n for n in ast.parse(data).body if isinstance(n, ast.FunctionDef) and n.name == "verified_widget_call")
exec(compile(ast.Module(body=[node], type_ignores=[]), str(host), "exec"), globals())
# Rows derived from genuine Runtime event sequence 609295–609787; no raw fingerprints or receipt tokens.
rows = [
    dict(start=609295, finish=609298, receipt=609299, subject="capability_invoke", duration_ms=90, receipt_delay_ms=1, matching=True),
    dict(start=609300, finish=609301, receipt=609302, subject="capability_invoke", duration_ms=3, receipt_delay_ms=1, matching=True),
    dict(start=609311, finish=609314, receipt=609315, subject="capability_invoke", duration_ms=79, receipt_delay_ms=1, matching=True),
    dict(start=609320, finish=609323, receipt=609324, subject="capability_invoke", duration_ms=64, receipt_delay_ms=1, matching=True),
    dict(start=609329, finish=609332, receipt=609333, subject="capability_invoke", duration_ms=125, receipt_delay_ms=1, matching=True),
    dict(start=609346, finish=609349, receipt=609350, subject="capability_invoke", duration_ms=53, receipt_delay_ms=1, matching=True),
    dict(start=609355, finish=609358, receipt=None, subject="capability_describe", duration_ms=5, receipt_delay_ms=None, matching=True),
    dict(start=609359, finish=609362, receipt=609363, subject="capability_invoke", duration_ms=29, receipt_delay_ms=2, matching=True),
    dict(start=609384, finish=609387, receipt=609388, subject="capability_invoke", duration_ms=12, receipt_delay_ms=1, matching=True),
    dict(start=609413, finish=609416, receipt=None, subject="capability_describe", duration_ms=4, receipt_delay_ms=None, matching=True),
    dict(start=609433, finish=609436, receipt=609437, subject="capability_invoke", duration_ms=74, receipt_delay_ms=1, matching=True),
    dict(start=609442, finish=609446, receipt=609447, subject="capability_invoke", duration_ms=14, receipt_delay_ms=2, matching=True),
    dict(start=609452, finish=609457, receipt=None, subject="task_result", duration_ms=15014, receipt_delay_ms=None, matching=True),
    dict(start=609462, finish=609463, receipt=None, subject="task_result", duration_ms=3, receipt_delay_ms=None, matching=True),
    dict(start=609468, finish=609477, receipt=None, subject="task_result", duration_ms=15011, receipt_delay_ms=None, matching=True),
    dict(start=609482, finish=609485, receipt=609486, subject="capability_invoke", duration_ms=83, receipt_delay_ms=4, matching=True),
    dict(start=609491, finish=609492, receipt=None, subject="task_result", duration_ms=3, receipt_delay_ms=None, matching=True),
    dict(start=609497, finish=609498, receipt=609499, subject="capability_invoke", duration_ms=5, receipt_delay_ms=1, matching=True),
    dict(start=609500, finish=609501, receipt=None, subject="task_result", duration_ms=2, receipt_delay_ms=None, matching=True),
    dict(start=609506, finish=609516, receipt=None, subject="task_result", duration_ms=17944, receipt_delay_ms=None, matching=True),
    dict(start=609525, finish=609528, receipt=609529, subject="capability_invoke", duration_ms=25, receipt_delay_ms=2, matching=True),
    dict(start=609590, finish=609593, receipt=609594, subject="capability_invoke", duration_ms=61, receipt_delay_ms=1, matching=True),
    dict(start=609595, finish=609598, receipt=None, subject="capability_describe", duration_ms=4, receipt_delay_ms=None, matching=True),
    dict(start=609599, finish=609602, receipt=None, subject="capability_describe", duration_ms=6, receipt_delay_ms=None, matching=True),
    dict(start=609607, finish=609611, receipt=609612, subject="capability_invoke", duration_ms=11, receipt_delay_ms=1, matching=True),
    dict(start=609618, finish=609621, receipt=609622, subject="capability_invoke", duration_ms=10, receipt_delay_ms=2, matching=True),
    dict(start=609623, finish=609626, receipt=None, subject="capability_describe", duration_ms=8, receipt_delay_ms=None, matching=True),
    dict(start=609631, finish=609634, receipt=609635, subject="capability_invoke", duration_ms=26, receipt_delay_ms=2, matching=True),
    dict(start=609640, finish=609643, receipt=609644, subject="capability_invoke", duration_ms=670, receipt_delay_ms=2, matching=True),
    dict(start=609649, finish=609652, receipt=609653, subject="capability_invoke", duration_ms=107, receipt_delay_ms=2, matching=True),
    dict(start=609658, finish=609661, receipt=609662, subject="capability_invoke", duration_ms=34, receipt_delay_ms=1, matching=True),
    dict(start=609667, finish=609670, receipt=609671, subject="capability_invoke", duration_ms=129, receipt_delay_ms=2, matching=True),
    dict(start=609680, finish=609683, receipt=609684, subject="capability_invoke", duration_ms=105, receipt_delay_ms=1, matching=True),
    dict(start=609697, finish=609700, receipt=609701, subject="capability_invoke", duration_ms=37, receipt_delay_ms=1, matching=True),
    dict(start=609702, finish=609705, receipt=None, subject="capability_describe", duration_ms=4, receipt_delay_ms=None, matching=True),
    dict(start=609706, finish=609709, receipt=609710, subject="capability_invoke", duration_ms=11, receipt_delay_ms=1, matching=True),
    dict(start=609735, finish=609738, receipt=None, subject="capability_describe", duration_ms=5, receipt_delay_ms=None, matching=True),
    dict(start=609739, finish=609742, receipt=609743, subject="capability_invoke", duration_ms=14, receipt_delay_ms=1, matching=True),
    dict(start=609748, finish=609753, receipt=None, subject="capability_search", duration_ms=39, receipt_delay_ms=None, matching=True),
    dict(start=609758, finish=609761, receipt=None, subject="capability_describe", duration_ms=5, receipt_delay_ms=None, matching=True),
    dict(start=609762, finish=609765, receipt=None, subject="capability_describe", duration_ms=5, receipt_delay_ms=None, matching=True),
    dict(start=609766, finish=609769, receipt=None, subject="capability_describe", duration_ms=5, receipt_delay_ms=None, matching=True),
    dict(start=609770, finish=609771, receipt=609772, subject="capability_invoke", duration_ms=4, receipt_delay_ms=1, matching=True),
    dict(start=609777, finish=609778, receipt=609779, subject="capability_invoke", duration_ms=10, receipt_delay_ms=1, matching=True),
    dict(start=609784, finish=609785, receipt=609786, subject="capability_invoke", duration_ms=11, receipt_delay_ms=2, matching=True),
]
base=datetime(2026,12,1,tzinfo=timezone.utc)
fp="f"*64
row=(39,fp,base.isoformat())
def replay(p,variant=None):
 db=sqlite3.connect(":memory:")
 db.execute("create table runtime_events(sequence,timestamp,event_type,subject,payload,source,correlation_id)")
 call=sha256(str(p["start"]).encode()).hexdigest()[:32]
 start=base+timedelta(seconds=1)
 end=start+timedelta(milliseconds=p["duration_ms"])
 receipt_time=end+timedelta(milliseconds=p["receipt_delay_ms"] or 1)
 stamp=p["receipt"] or p["finish"]+1
 payload={"conversation_number":39,"fingerprint":fp,"identity":"openai_session"}
 events=[(p["start"],start,"conversation.tool_started",p["subject"],payload),
         (p["finish"],end,"conversation.tool_finished",p["subject"],payload)]
 if variant=="failed":events[1]=(p["finish"],end,"conversation.tool_failed",p["subject"],payload)
 if variant=="wrong_conversation":events[1]=(p["finish"],end,"conversation.tool_finished",p["subject"],{**payload,"conversation_number":40})
 if variant=="duplicate":events.append(events[1])
 if variant=="wrong_order":stamp=p["finish"]
 for sequence,t,event_type,subject,body in events:
  db.execute("insert into runtime_events values (?,?,?,?,?,?,?)",(sequence,t.isoformat(),event_type,subject,json.dumps(body),"conversation_transport",call))
 out=verified_widget_call(db,{"call_id":call if variant!="wrong_id" else "a"*32},row,stamp,receipt_time,(end+timedelta(seconds=1)).isoformat() if variant=="stale" else base.isoformat())
 db.close()
 return out
widget=[p for p in rows if p["receipt"] is not None]
nonwidget=[p for p in rows if p["receipt"] is None]
assert len(widget)==28 and len(nonwidget)==17 and all(p["matching"] for p in widget)
for p in widget:
 assert replay(p)["tool"]=="capability_invoke"
for p in nonwidget:
 assert replay(p) is None
for v in ["failed","wrong_conversation","duplicate","wrong_order","wrong_id","stale"]:
 assert replay(widget[0],v) is None,v
print("PASS: 28 audited widget transport shapes; 17 nonwidget types denied even with synthetic receipt; 6 altered negative cases rejected.")
print("Offline SQLite replay; pseudonymized identifiers/cutoff; not a Native Host connection and not real UI confirmation.")

