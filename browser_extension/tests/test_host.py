import io
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "browser_extension" / "native"))
import host


class HostTests(unittest.TestCase):
    def test_protocol_and_rejection(self):
        incoming = io.BytesIO()
        host.write_message(incoming, {"protocol": 1, "op": "run", "path": "secret"})
        host.write_message(incoming, {"protocol": True, "op": "snapshot"})
        host.write_message(incoming, {"protocol": 1, "op": "snapshot"})
        incoming.seek(0)
        outgoing = io.BytesIO()
        host.serve({}, incoming, outgoing, get_snapshot=lambda _: {"protocol": 1, "state": "connected"})
        outgoing.seek(0)
        self.assertEqual(host.read_message(outgoing)["state"], "invalid_request")
        self.assertEqual(host.read_message(outgoing)["state"], "invalid_request")
        self.assertEqual(host.read_message(outgoing)["state"], "connected")
        self.assertIsNone(host.read_message(outgoing))
        with self.assertRaises(ValueError):
            host.read_message(io.BytesIO(struct.pack("<I", 5000)))

    def test_task_projection(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "tasks.sqlite3"
            with closing(sqlite3.connect(db)) as connection, connection:
                connection.execute("CREATE TABLE tasks(task_id,status,created_at,started_at,finished_at,cancel_requested,conversation_number,request,result,error)")
                connection.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)",
                    ("a"*32, "running", "2026-01-01", None, None, 0, 7, "private", "secret", "secret"))
                connection.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)",
                    ("b"*32, "failed", "2026-01-02", None, None, 0, -1, "private", "secret",
                     json.dumps({"type":"TaskInterruptedByRestart","message":"secret"})))
            result = host.tasks_snapshot(db)
            self.assertTrue(result["available"])
            self.assertEqual(result["counts"], {"running": 1, "failed": 1})
            self.assertEqual(result["tasks"][0]["conversation_number"], 7)
            self.assertEqual(result["tasks"][1]["failure_kind"], "interrupted_by_restart")
            self.assertIsNone(result["tasks"][1]["conversation_number"])
            self.assertNotIn("secret", json.dumps(result))
            self.assertNotIn("private", json.dumps(result))
            self.assertFalse(host.tasks_snapshot(db.with_name("missing")).get("available"))
            scoped = host.tasks_snapshot(db, 7)
            self.assertEqual(scoped["counts"], {"running": 1})
            self.assertEqual([r["conversation_number"] for r in scoped["tasks"]], [7])
            self.assertEqual(host.tasks_snapshot(db, 8)["tasks"], [])

    def test_conversation_registry_and_filter_before_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state"
            state.mkdir()
            events = state / "events.sqlite3"
            a, b = "a"*64, "b"*64
            with closing(sqlite3.connect(events)) as db, db:
                db.execute("CREATE TABLE conversation_registry(conversation_number INTEGER PRIMARY KEY, fingerprint TEXT UNIQUE, first_seen TEXT)")
                db.executemany("INSERT INTO conversation_registry VALUES (?,?,?)", [(1,a,"2025-12-31T23:59:00Z"),(2,b,"2025-12-31T23:59:00Z")])
                db.execute("CREATE TABLE runtime_events(sequence INTEGER PRIMARY KEY, timestamp TEXT, event_type TEXT, source TEXT, subject TEXT, correlation_id TEXT, provider_id TEXT, capability_id TEXT, payload TEXT)")
                for i, number in enumerate([1]+[2]*35+[None,"1",True]):
                    db.execute("INSERT INTO runtime_events VALUES (?,?,?,?,?,?,?,?,?)",
                               (i+1,"2026-01-01T00:00:00Z","native_tool.started","test","read_text" if i==0 else "other_tool",str(i),None,None,json.dumps({"conversation_number":number})))
                db.execute("INSERT INTO runtime_events VALUES (?,?,?,?,?,?,?,?,?)",
                           (100,"2026-01-01T00:00:01Z","native_tool.succeeded","test","read_text","0",None,None,"{}"))
                db.execute("INSERT INTO runtime_events VALUES (?,?,?,?,?,?,?,?,?)",
                           (101,"2026-01-01T00:00:01Z","native_tool.started","test","invalid","101",None,None,"malformed"))
                db.execute("INSERT INTO runtime_events VALUES (?,?,?,?,?,?,?,?,?)",
                           (102,"2025-12-31T23:00:00Z","native_tool.started","test","old_registry","102",None,None,'{"conversation_number":1}'))
            config = {"device":"local","device_id":"1"*32,"data_root":directory}
            verify = lambda _: {"pid":1,"started_at":"2026-01-01T00:00:00Z"}
            first = host.snapshot(config,verify=verify,selector={"route":a})
            self.assertEqual(first["scope"], "conversation")
            self.assertEqual(first["match"]["number"], 1)
            self.assertEqual([(r["tool"],r["outcome"]) for r in first["activities"]],[("read_text","success")])
            self.assertEqual(first["conversations"], {})
            unmatched = host.snapshot(config,verify=verify,selector={"route":"c"*64})
            self.assertEqual(unmatched["scope"],"unmatched")
            self.assertEqual(unmatched["activities"],[])
            receipt = host.resolve_conversation(events,{"route":"c"*64,"code":a[:10]},config["device_id"])
            self.assertEqual(receipt["method"],"confirmed")
            binding = {"number":receipt["number"],"proof":receipt["proof"]}
            self.assertEqual(host.resolve_conversation(events,{"route":"c"*64,"binding":binding},config["device_id"]),receipt)
            self.assertIsNone(host.resolve_conversation(events,{"route":b,"binding":binding},config["device_id"]))
            self.assertIsNone(host.resolve_conversation(events,{"route":"c"*64,"binding":binding},"2"*32))
            with closing(sqlite3.connect(events)) as db, db:
                db.execute("INSERT INTO conversation_registry VALUES (3,?,?)",(a[:10]+"c"*54,"2026-01-01T00:00:00Z"))
            self.assertIsNone(host.resolve_conversation(events,{"route":"c"*64,"code":a[:10]},config["device_id"]))
            with closing(sqlite3.connect(events)) as db, db:
                db.execute("UPDATE conversation_registry SET fingerprint=? WHERE conversation_number=1",("d"*64,))
            self.assertIsNone(host.resolve_conversation(events,{"route":"c"*64,"binding":binding},config["device_id"]))
            with closing(sqlite3.connect(events)) as db, db:
                db.execute("UPDATE conversation_registry SET fingerprint=?, first_seen=? WHERE conversation_number=1",(a,"2026-01-02T00:00:00Z"))
            self.assertIsNone(host.resolve_conversation(events,{"route":"c"*64,"binding":binding},config["device_id"]))
            self.assertEqual(host.snapshot(config,verify=verify,selector={"route":a})["activities"],[])

    def test_selector_validation(self):
        self.assertTrue(host.valid_selector({"route":"a"*64}))
        self.assertTrue(host.valid_selector({"route":"a"*64,"code":"b"*10}))
        self.assertTrue(host.valid_selector({"route":"a"*64,"receipt":"b"*64}))
        self.assertFalse(host.valid_selector({"route":"a"*64,"receipt":"b"*10}))
        self.assertFalse(host.valid_selector({"route":"a"*64,"raw":"private"}))
        self.assertFalse(host.valid_selector({"route":"a"*64,"binding":{"number":True,"proof":"b"*64}}))
        self.assertFalse(host.valid_selector({"route":"a"*64,"binding":{"number":2**53,"proof":"b"*64}}))

    def test_activity_projection(self):
        data = host.clean_activities([{"tool": "core.read_text", "outcome": "failed",
            "conversation_number": 12, "failure_class": "validation_error",
            "arguments": "private", "raw_error": "private"},
            {"tool": "C:/private", "outcome": "success"}])
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["failure_class"], "validation_error")
        self.assertNotIn("private", json.dumps(data))

    def test_offline_does_not_return_old_records(self):
        result = host.snapshot({"device": "local", "device_id": "a"*32}, verify=lambda _: None)
        self.assertEqual(result["state"], "runtime_unavailable")
        self.assertNotIn("activities", result)
        self.assertNotIn("tasks", result)

    def test_restart_mid_read_discard(self):
        with tempfile.TemporaryDirectory() as directory:
            results = iter([{"started_at": "2026-01-01T00:00:00+00:00","pid":1}, None])
            result = host.snapshot({"device": "local", "device_id": "a"*32, "data_root": directory},
                                   verify=lambda _: next(results))
            self.assertEqual(result["state"], "runtime_unavailable")
            self.assertNotIn("activities", result)


if __name__ == "__main__":
    unittest.main()
