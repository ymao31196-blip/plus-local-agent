"""Only the supplied isolated Runtime endpoint is used; emit minimal receipts."""
import asyncio
import json
import re
import sys
from fastmcp import Client

def task_id(value):
    while isinstance(value, dict):
        candidate = value.get("task_id")
        if isinstance(candidate, str) and re.fullmatch(r"[0-9a-f]{32}", candidate):
            return candidate
        value = value.get("data", value.get("result"))
    raise RuntimeError("No task ID in receipt")

async def main():
    endpoint, operation = sys.argv[1:3]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/mcp", endpoint)
    async with Client(endpoint, timeout=10) as client:
        if operation == "ping":
            tools = await client.list_tools()
            assert any(t.name == "capability_invoke" for t in tools)
            print(json.dumps({"ready": True}))
            return
        if operation == "widget_html":
            resource=await client.read_resource("ui://pla/browser-pairing.html")
            print(json.dumps({"html":resource[0].text}))
            return
        if operation == "mode_report":
            session, turn, mode, decision, steps = sys.argv[3:8]
            result = await client.call_tool("capability_invoke", {
                "capability_id": "runtime.browser_mode_report",
                "arguments": {"turn": turn, "mode": mode, "decision": decision, "steps": json.loads(steps)},
            }, meta={"openai/session": session})
            assert not result.is_error and not result.data.get("is_error"), result.data
            assert result.data["data"]["recorded"] is True
            print(json.dumps({"recorded": True}))
            return
        actions = {
            "completed": ("list_directory", {"path": ".", "root": "workspace"}),
            "failed": ("read_text", {"path": "nonexistent-probe.txt", "root": "workspace"}),
            "running": ("run_process", {"program": "python", "args": ["wait.py"], "root": "workspace",
                                       "timeout": 55, "backend": "in_process"}),
        }
        tool, args = actions[operation]
        meta = {"openai/session": sys.argv[3]} if len(sys.argv) > 3 else None
        result = await client.call_tool("capability_invoke", {
            "capability_id": "runtime.submit_task",
            "arguments": {"tool": tool, "arguments": args},
            "confirmation": "INVOKE",
        }, meta=meta)
        assert not result.is_error
        print(json.dumps({"task_id": task_id(result.data), "browser_receipt":(result.meta or {}).get("io.pla.browser_receipt")}))

if __name__ == "__main__":
    asyncio.run(main())
