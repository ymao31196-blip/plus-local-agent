"""Finish notice must be attributable to a real current MCP call and UI receipt."""
from __future__ import annotations

import asyncio
from contextlib import closing, nullcontext
from datetime import datetime, timezone
import json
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
from runtime import browser_finish as finish, conversation_activity as conv
from runtime.browser_pairing import RECEIPT_KEY, TOOL_META
from runtime.conversation_middleware import AutoConversationMiddleware
from runtime.event_runtime import EventStore
import host


class FinishTests(unittest.TestCase):
    def test_real_invocation_and_exact_native_projection(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with nullcontext(temp.name) as folder:
            root = Path(folder); state = root / "state"; state.mkdir()
            path = state / "events.sqlite3"
            started = datetime.now(timezone.utc).isoformat()
            store = EventStore(path); self.addCleanup(store.close)
            server = FastMCP("finish-test")
            server.add_middleware(AutoConversationMiddleware(browser_receipts=True))

            @server.tool(meta=TOOL_META)
            def capability_invoke(capability_id: str, arguments: dict) -> dict:
                # A different declared capability cannot impersonate Finish.
                return finish.report_finish(**arguments)

            @server.tool
            def diagnose_client(arguments: dict) -> dict:
                return finish.report_finish(**arguments)

            args = {"status": "review", "checks": {"passed": 2, "failed": 0, "unverified": 1}, "remaining": 1}
            request = {"capability_id": finish.CAPABILITY_ID, "arguments": args}
            meta = {"openai/session": "finish-opaque-A"}

            async def exercise():
                async with Client(server) as client:
                    for name, payload, metadata in [
                        ("capability_invoke", request, None),
                        ("capability_invoke", {**request, "capability_id": "runtime.other"}, meta),
                        ("diagnose_client", {"arguments": args}, meta),
                        ("capability_invoke", {**request, "arguments": {**args, "remaining": -1}}, meta),
                    ]:
                        r = await client.call_tool(name, payload, meta=metadata, raise_on_error=False)
                        self.assertTrue(r.is_error)
                    r = await client.call_tool("capability_invoke", request, meta=meta)
                    self.assertTrue(r.data["recorded"])
                    self.assertNotIn(RECEIPT_KEY, str(r.content))
                    return r.meta[RECEIPT_KEY]

            with patch.object(conv, "EVENT_STORE", store):
                receipt = asyncio.run(exercise())
            selector = {"route": conv._digest("openai-session-v1", "finish-opaque-A"), "receipt": receipt}
            cfg = {"data_root": folder, "device": "fixture", "device_id": "1" * 32}
            snap = lambda sel=selector, before=started: host.snapshot(cfg, selector=sel, verify=lambda _: {"started_at": before})
            proof = snap()["call_receipt"]
            self.assertEqual(proof["finish"], args)
            self.assertEqual(proof["tool"], "capability_invoke")
            events = store.query(event_types=[finish.EVENT])["events"]
            self.assertEqual(len(events), 1)
            event = events[0]
            self.assertEqual(event["correlation_id"], proof["call_id"])
            self.assertNotIn("finish-opaque-A", json.dumps(event))
            self.assertNotIn("call_receipt", snap({"route": selector["route"]}))
            self.assertNotIn("call_receipt", snap(before=datetime.now(timezone.utc).isoformat()))
            wrong = conv._digest("openai-session-v1", "finish-opaque-B")
            store.register_conversation(wrong)
            self.assertEqual(snap({**selector, "route": wrong})["scope"], "unmatched")
            with closing(sqlite3.connect(path)) as db, db:
                for bad in [dict(event["payload"], conversation_number=999), dict(event["payload"], remaining=True), dict(event["payload"], extra="raw")]:
                    db.execute("UPDATE runtime_events SET payload=? WHERE event_type=?", (json.dumps(bad), finish.EVENT)); db.commit()
                    self.assertNotIn("finish", snap()["call_receipt"])
                db.execute("UPDATE runtime_events SET payload=? WHERE event_type=?", (json.dumps(event["payload"]), finish.EVENT)); db.commit()
            self.assertEqual(snap()["call_receipt"]["finish"], args)
            store.emit(finish.EVENT, source=finish.SOURCE, subject="notice", correlation_id=proof["call_id"], payload=event["payload"])
            self.assertNotIn("finish", snap()["call_receipt"], "duplicate notice is not evidence")

    def test_counts_are_bounded_and_no_direct_handler_authority(self):
        for status, checks, remaining in [
            ("complete", {"passed": 1, "failed": 0, "unverified": 0}, 0),
            ("review", {"passed": True, "failed": 0, "unverified": 0}, 0),
            ("review", {"passed": 64, "failed": 1, "unverified": 0}, 0),
            ("blocked", {"passed": 1, "failed": 0, "unverified": 0}, 65),
        ]:
            with self.assertRaises(ValueError):
                finish.validate_notice(status, checks, remaining)
        with self.assertRaises(ValueError):
            finish.report_finish("review", {"passed": 0, "failed": 0, "unverified": 0}, 0)


if __name__ == "__main__":
    unittest.main()
