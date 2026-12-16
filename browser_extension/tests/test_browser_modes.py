"""Real middleware attribution and Native Host projections, with isolated DBs."""
import asyncio
from contextlib import closing
from datetime import datetime, timezone, timedelta
import hashlib
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "browser_extension" / "native"))
from fastmcp import Client, FastMCP
from runtime import browser_modes as modes
from runtime import conversation_activity as conv
from runtime.conversation_middleware import AutoConversationMiddleware
from runtime.event_runtime import EventStore
import host


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


class ModeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        state = self.root / "state"
        state.mkdir()
        self.path = state / "events.sqlite3"
        self.store = EventStore(self.path)
        self.addCleanup(self.store.close)
        self.config = {"device": "fixture", "device_id": "a"*32, "data_root": str(self.root)}
        self.started = (datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()
        self.verify = lambda _: {"pid": 1, "started_at": self.started}
        self.store.emit(modes.READY_EVENT, source=modes.SOURCE, subject="protocol_v1")
        self.a, self.b = "a"*64, "b"*64
        self.an = self.store.register_conversation(self.a)
        self.bn = self.store.register_conversation(self.b)
        self.turn = "c"*64
        self.steps = [{"title": "Check evidence", "status": "in_progress"}]

    def report(self, number, decision="continue", mode="goal", steps=None, turn=None):
        self.store.emit(modes.REPORT_EVENT, source=modes.SOURCE, subject="report", correlation_id=digest(turn or self.turn),
                        payload={"conversation_number":number, "mode":mode, "decision":decision, "steps":self.steps if steps is None else steps})

    def projection(self, route=None, turn=None):
        return host.snapshot(self.config, verify=self.verify, selector={"route":route or self.a, "turn":digest(turn or self.turn)})

    def test_scoped_projection_and_pending_tool(self):
        self.report(self.an, "progress")
        result = self.projection()
        self.assertEqual(result["mode"]["report"]["decision"], "progress")
        self.assertTrue(result["mode"]["available"])
        self.assertNotIn(self.turn, str(result))
        self.assertFalse(self.projection(self.b)["mode"]["available"])
        self.assertIsNone(self.projection(turn="d"*64)["mode"]["report"])
        self.assertNotIn("mode", host.snapshot(self.config, verify=self.verify))
        self.assertNotIn("mode", self.projection("e"*64))
        self.report(self.an)
        self.store.emit("conversation.tool_started",source="conversation_transport",subject="test",correlation_id="pending",payload={"conversation_number":self.an})
        self.assertTrue(self.projection()["mode"]["pending_tools"])
        self.store.emit("conversation.tool_finished",source="conversation_transport",subject="test",correlation_id="pending",payload={"conversation_number":self.an})
        self.assertFalse(self.projection()["mode"]["pending_tools"])
        self.assertEqual(self.projection()["mode"]["report"]["decision"], "continue")
        self.report(self.an, "blocked")
        self.assertFalse(self.projection()["mode"]["available"], "duplicate terminal must fail closed")

    def test_old_runtime_and_malformed_reports(self):
        self.report(self.an, steps=[{"title":"unfinished", "status":"pending"}])
        self.assertTrue(self.projection()["mode"]["available"])
        self.started=(datetime.now(timezone.utc)+timedelta(seconds=5)).isoformat()
        self.assertFalse(self.projection()["mode"]["available"])
        self.started=(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()
        self.report(self.an, mode="plan", turn="f"*64)
        self.assertFalse(self.projection(turn="f"*64)["mode"]["available"])
        self.assertFalse(host.valid_selector({"route":self.a,"turn":"bad"}))
        self.assertFalse(host.valid_selector({"route":self.a,"turn":self.turn,"code":"a"*10}))
        self.assertTrue(host.valid_selector({"route":self.a,"turn":self.turn,"binding":{"number":self.an,"proof":self.b}}))

    def test_report_validation(self):
        for mode, decision, steps in [("plan","continue",self.steps), ("loop","complete",[]), ("goal","complete",self.steps), ("goal","progress",self.steps*2), ("plan","progress",[]), ("goal","continue",[{"title":"bad\ntext","status":"pending"}])]:
            with self.subTest(mode=mode, decision=decision, steps=steps), self.assertRaises(ValueError):
                modes.validate_report(mode, decision, steps)
        self.assertEqual(modes.validate_report("plan","blocked",[])["decision"],"blocked")

    def test_pairing_challenge_is_exact_current_unique_and_read_only(self):
        route = "e"*64
        selector = {"route":route, "challenge":digest(self.turn)}
        def snap(s=selector):
            return host.snapshot(self.config, verify=self.verify, selector=s)
        self.assertTrue(host.valid_selector(selector))
        self.assertFalse(host.valid_selector({**selector,"turn":self.turn}))
        self.assertTrue(snap()["challenge_supported"])
        self.assertEqual(snap()["scope"],"unmatched")
        self.report(self.bn, "complete", steps=[], turn="d"*64)
        self.assertEqual(snap()["scope"],"unmatched")
        self.report(self.an, "complete", steps=[])
        matched=snap()
        self.assertEqual(matched["match"]["method"],"challenge")
        self.assertEqual(matched["match"]["number"],self.an)
        self.assertNotIn("mode",matched)
        self.assertEqual(snap({"route":self.b,"challenge":digest(self.turn)})["scope"],"unmatched")
        binding={k:matched["match"][k] for k in ("number","proof")}
        self.assertEqual(snap({"route":route,"binding":binding})["scope"],"conversation")
        self.report(self.bn,"complete",steps=[])
        self.assertEqual(snap()["scope"],"unmatched")

    def test_pairing_challenge_rejects_wrong_report_expiry_and_restart(self):
        selector={"route":"e"*64,"challenge":digest(self.turn)}
        self.report(self.an,"complete",steps=[{"title":"Task","status":"completed"}])
        self.assertEqual(host.snapshot(self.config,verify=self.verify,selector=selector)["scope"],"unmatched")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM runtime_events WHERE event_type=?", (modes.REPORT_EVENT,))
        self.report(self.an,"complete",steps=[])
        self.started=(datetime.now(timezone.utc)+timedelta(seconds=1)).isoformat()
        result=host.snapshot(self.config,verify=self.verify,selector=selector)
        self.assertFalse(result["challenge_supported"])
        self.assertEqual(result["scope"],"unmatched")
        self.started=(datetime.now(timezone.utc)-timedelta(minutes=5)).isoformat()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE runtime_events SET timestamp=? WHERE event_type=?",((datetime.now(timezone.utc)-timedelta(minutes=4)).isoformat(),modes.REPORT_EVENT))
        self.assertEqual(host.snapshot(self.config,verify=self.verify,selector=selector)["scope"],"unmatched")

    def test_real_mcp_middleware_requires_trusted_session(self):
        server=FastMCP("mode-test")
        server.add_middleware(AutoConversationMiddleware())
        @server.tool
        def report(turn:str, mode:str, decision:str, steps:list[dict])->dict:
            return modes.report_mode(turn,mode,decision,steps)
        args={"turn":self.turn,"mode":"goal","decision":"complete","steps":[{"title":"Checked","status":"completed"}]}
        async def scenario():
            async with Client(server) as client:
                missing=await client.call_tool("report",args,raise_on_error=False)
                self.assertTrue(missing.is_error)
                result=await client.call_tool("report",args,meta={"openai/session":"opaque-mode-A"})
                self.assertTrue(result.data["recorded"])
                self.assertNotIn(self.turn,str(result.data))
        with patch.object(conv,"EVENT_STORE",self.store), patch("runtime.event_runtime.EVENT_STORE",self.store):
            asyncio.run(scenario())
        route=conv._digest("openai-session-v1","opaque-mode-A")
        projected=self.projection(route)["mode"]
        self.assertEqual(projected["report"]["decision"],"complete")
        self.assertFalse(projected["pending_tools"])
        self.assertFalse(self.projection(self.b)["mode"]["available"])


if __name__ == "__main__":
    unittest.main()
