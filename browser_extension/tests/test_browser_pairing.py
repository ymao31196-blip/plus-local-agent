"""Real FastMCP result envelope and read-only Native Host verification."""
from __future__ import annotations
import asyncio
import hashlib
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"src"))
sys.path.insert(0,str(ROOT/"browser_extension"/"native"))

from fastmcp import Client, FastMCP
from runtime import conversation_activity as conv
from runtime.browser_pairing import RECEIPT_EVENT, RECEIPT_KEY, TOOL_META, WIDGET_HTML, WIDGET_URI
from runtime.conversation_middleware import AutoConversationMiddleware
from runtime.event_runtime import EventStore
import host


class BrowserPairingTests(unittest.TestCase):
    def test_tool_metadata_and_native_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"state"/"events.sqlite3"
            path.parent.mkdir()
            started=datetime.now(timezone.utc).isoformat()
            store=EventStore(path)
            previous=conv.EVENT_STORE
            conv.EVENT_STORE=store
            server=FastMCP("pairing-test")
            server.add_middleware(AutoConversationMiddleware(browser_receipts=True))
            @server.tool(meta=TOOL_META)
            def capability_invoke()->dict:
                return {"value":"unchanged"}
            @server.resource(WIDGET_URI,mime_type="text/html;profile=mcp-app")
            def widget()->str:
                return WIDGET_HTML

            async def scenario():
                async with Client(server) as client:
                    tool=next(t for t in await client.list_tools() if t.name=="capability_invoke")
                    self.assertEqual(tool.meta["ui"]["resourceUri"], WIDGET_URI)
                    data=await client.call_tool("capability_invoke",meta={"openai/session":"opaque-mcp-A"})
                    self.assertEqual(data.data,{"value":"unchanged"})
                    self.assertNotIn(RECEIPT_KEY,str(data.content))
                    self.assertRegex(data.meta[RECEIPT_KEY],r"^[0-9a-f]{64}$")
                    no_meta=await client.call_tool("capability_invoke")
                    self.assertNotIn(RECEIPT_KEY,no_meta.meta or {})
                    resource=await client.read_resource(WIDGET_URI)
                    self.assertIn("pla-browser-receipt-challenge",resource[0].text)
                    second=await client.call_tool("capability_invoke",meta={"openai/session":"opaque-mcp-B"})
                    return data.meta[RECEIPT_KEY],second.meta[RECEIPT_KEY]
            try:
                a,b=asyncio.run(scenario())
                first=host.resolve_conversation(path,{"route":"a"*64,"receipt":a},"1"*32)
                second=host.resolve_conversation(path,{"route":"b"*64,"receipt":b},"1"*32)
                self.assertEqual(first["method"],"widget")
                self.assertNotEqual(first["number"],second["number"])
                self.assertNotIn("call_receipt",first)  # no runtime start proof
                select_a={"route":"a"*64,"receipt":a}
                select_b={"route":"b"*64,"receipt":b}
                exact_a=host.resolve_conversation(path,select_a,"1"*32,started)
                exact_b=host.resolve_conversation(path,select_b,"1"*32,started)
                call_a=exact_a["call_receipt"]
                call_b=exact_b["call_receipt"]
                self.assertRegex(call_a["call_id"],r"^[0-9a-f]{32}$")
                self.assertEqual(call_a["tool"],"capability_invoke")
                self.assertNotEqual(call_a["call_id"],call_b["call_id"])
                cfg={"device":"fixture","device_id":"1"*32,"data_root":folder}
                snap=lambda sel:host.snapshot(cfg,selector=sel,verify=lambda _:{"started_at":started})
                self.assertEqual(snap(select_a)["call_receipt"],call_a)
                self.assertNotIn("call_receipt",snap({"route":conv._digest("openai-session-v1","opaque-mcp-A")}))
                # A newly started Runtime cannot vouch for old call IDs.
                self.assertNotIn("call_receipt",host.resolve_conversation(path,select_a,"1"*32,datetime.now(timezone.utc).isoformat()))
                self.assertIsNone(host.resolve_conversation(path,{"route":"a"*64,"receipt":"0"*64},"1"*32))
                self.assertIsNone(host.resolve_conversation(path,{"route":conv._digest("openai-session-v1","opaque-mcp-B"),"receipt":a},"1"*32))
                binding={"number":first["number"],"proof":first["proof"]}
                self.assertEqual(host.resolve_conversation(path,{"route":"a"*64,"binding":binding},"1"*32)["number"],first["number"])
                events=store.query(event_types=[RECEIPT_EVENT])["events"]
                self.assertEqual(len(events),2)
                self.assertNotIn(a,str(events))
                self.assertNotIn(b,str(events))
                self.assertEqual(events[0]["correlation_id"],hashlib.sha256(a.encode()).hexdigest())
                self.assertEqual(events[0]["payload"]["call_id"],call_a["call_id"])
                # Even with a valid conversation receipt, missing, duplicate,
                # cross-conversation or failed terminal ledger evidence is not a call proof.
                with closing(sqlite3.connect(path)) as db, db:
                    import json
                    receipt_a=hashlib.sha256(a.encode()).hexdigest()
                    original=events[0]["payload"]
                    for altered in ({k:v for k,v in original.items() if k!="call_id"},
                                    {**original,"call_id":call_b["call_id"]},
                                    {**original,"call_id":"0"*32}):
                        db.execute("UPDATE runtime_events SET payload=? WHERE correlation_id=?",(json.dumps(altered),receipt_a))
                        db.commit()
                        self.assertNotIn("call_receipt",host.resolve_conversation(path,select_a,"1"*32,started))
                    db.execute("UPDATE runtime_events SET payload=? WHERE correlation_id=?",(json.dumps(original),receipt_a))
                    db.execute("UPDATE runtime_events SET event_type='conversation.tool_failed' WHERE correlation_id=? AND event_type='conversation.tool_finished'",(call_a["call_id"],))
                self.assertNotIn("call_receipt",host.resolve_conversation(path,select_a,"1"*32,started))
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("UPDATE runtime_events SET event_type='conversation.tool_finished' WHERE correlation_id=? AND event_type='conversation.tool_failed'",(call_a["call_id"],))
                self.assertEqual(host.resolve_conversation(path,select_a,"1"*32,started)["call_receipt"],call_a)
                store.emit("conversation.tool_finished",source="conversation_transport",subject="capability_invoke",correlation_id=call_a["call_id"],
                           payload={"identity":"openai_session","conversation_number":first["number"],"fingerprint":original["fingerprint"]})
                self.assertNotIn("call_receipt",host.resolve_conversation(path,select_a,"1"*32,started))
                # Expiry is enforced by the reader, not by deleting ledger data.
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("UPDATE runtime_events SET timestamp=? WHERE correlation_id=? AND event_type=?",
                               ((datetime.now(timezone.utc)-timedelta(minutes=11)).isoformat(),
                                hashlib.sha256(a.encode()).hexdigest(), RECEIPT_EVENT))
                self.assertIsNone(host.resolve_conversation(path,{"route":"a"*64,"receipt":a},"1"*32))
                self.assertEqual(host.resolve_conversation(path,{"route":"a"*64,"binding":binding},"1"*32)["number"],first["number"])
            finally:
                conv.EVENT_STORE=previous
                store.close()

if __name__=="__main__":
    unittest.main()
