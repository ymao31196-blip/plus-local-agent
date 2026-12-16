"""Submit a harmless real TaskStore job through the installed MCP broker."""
import asyncio
import sys
import re
from fastmcp import Client

async def main():
    async with Client(sys.argv[1], timeout=10) as client:
        result = await client.call_tool("capability_invoke", {
            "capability_id": "runtime.submit_task",
            "arguments": {"tool": "list_directory", "arguments": {"path": ".", "root": "workspace"}},
            "confirmation": "INVOKE",
        })
        assert not result.is_error, "Task submission failed"
        # The native bridge reads the authoritative ledger; the browser checks completion.
        value = result.data
        while isinstance(value, dict):
            task_id = value.get("task_id")
            if isinstance(task_id, str) and re.fullmatch(r"[0-9a-f]{32}", task_id):
                print(task_id)
                return
            value = value.get("data", value.get("result"))
        raise RuntimeError("No task ID returned")

asyncio.run(main())
