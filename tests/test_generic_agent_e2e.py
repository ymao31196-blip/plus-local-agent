import asyncio
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from agent.agent_loop import run_agent
from reasoning.fake_model_backend import FakeModelBackend, FakeModelResponsesExhausted
from reasoning.generic_llm_reasoner import GenericLLMReasoner


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CALCULATOR = PROJECT_ROOT / "workspace" / "agent_test" / "calculator.py"
SERVER_PARAMS = StdioServerParameters(
    command=sys.executable,
    args=[str(PROJECT_ROOT / "src" / "server.py")],
    cwd=str(PROJECT_ROOT),
)


async def run_with_backend(backend, *, max_steps=10, workspace=None):
    SERVER_PARAMS.env = {"AGENT_TASK_DB": os.environ["AGENT_TASK_DB"],
                         "PLA_EVENT_DB": str(Path(os.environ["AGENT_TASK_DB"]).with_name("events.sqlite3"))}
    if workspace is not None:
        SERVER_PARAMS.env['AGENT_WORKSPACE'] = str(workspace)
        SERVER_PARAMS.env['PLA_DATA_ROOT'] = str(workspace / '.runtime-data')
    async with stdio_client(SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            try:
                return await run_agent(
                    session=session,
                    reasoner=GenericLLMReasoner(backend),
                    task="Fix the failing calculator test",
                    max_steps=max_steps,
                )
            finally:
                if workspace is not None:
                    await session.call_tool('capability_invoke', {'capability_id': 'runtime.execution_runner_stop',
                        'arguments': {}, 'confirmation': 'INVOKE'})


def test_fake_model_agent_completes_full_mcp_loop(tmp_path):
    # Automatic mutation must not race with packaging or modify the deliberately
    # broken manual acceptance fixture in the repository.
    # The new inline TaskStore receipt, like background tasks, requires its
    # state DB to be outside the workspace. conftest places that DB in the
    # sibling subprocess-state directory, not inside this workspace.
    workspace = tmp_path / 'workspace'
    fixture = workspace / 'agent_test'
    fixture.mkdir(parents=True)
    (fixture / 'test_calculator.py').write_bytes((CALCULATOR.parent / 'test_calculator.py').read_bytes())
    calculator = fixture / 'calculator.py'
    calculator.write_text(
        "def add(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
    backend = FakeModelBackend(
        responses=[
            '{"action":"capability_search","arguments":{"query":"local file and Python process"}}',
            '{"action":"component_expand","arguments":{"component_id":"core.files"}}',
            '{"action":"capability_describe","arguments":{"capability_id":"core.read_text"}}',
            '{"action":"capability_invoke","arguments":{"capability_id":"core.read_text","arguments":{"path":"agent_test/calculator.py"}}}',
            '{"action":"capability_invoke","arguments":{"capability_id":"runtime.run_process","arguments":{"program":"pytest","args":["agent_test"],"env":{"PYTHONDONTWRITEBYTECODE":"1"}}}}',
            '{"action":"capability_invoke","arguments":{"capability_id":"core.replace_text","arguments":{"path":"agent_test/calculator.py","old":"return a - b","new":"return a + b"}}}',
            '{"action":"capability_invoke","arguments":{"capability_id":"runtime.run_process","arguments":{"program":"pytest","args":["agent_test"],"env":{"PYTHONDONTWRITEBYTECODE":"1"}}}}',
            '{"action":"finish","arguments":{}}',
        ]
    )

    result = asyncio.run(run_with_backend(backend, workspace=workspace))
    final_code = calculator.read_text(encoding="utf-8")

    assert result.status == "completed"
    assert result.steps == 8
    assert [item["action"] for item in result.history] == [
        "capability_search", "component_expand", "capability_describe",
        "capability_invoke", "capability_invoke", "capability_invoke", "capability_invoke",
    ]
    first_pytest = result.history[4]["result"]["structured_content"]["data"]
    second_pytest = result.history[6]["result"]["structured_content"]["data"]
    assert first_pytest["returncode"] != 0
    assert second_pytest["returncode"] == 0, second_pytest
    receipts = [result.history[index]["result"]["structured_content"]["meta"]["execution_receipt"]
                for index in (4, 5, 6)]
    assert [r["task_status"] for r in receipts] == ["failed", "completed", "completed"]
    assert len({r["task_id"] for r in receipts}) == 3
    assert "return a + b" in final_code


def test_unknown_tool_is_rejected_before_execution():
    backend = FakeModelBackend(
        responses=['{"action":"delete_everything","arguments":{}}']
    )
    with pytest.raises(ValueError, match="Unknown action"):
        asyncio.run(run_with_fake_session(backend))


def test_step_limit_stops_model_that_never_finishes():
    backend = FakeModelBackend(
        responses=[
            '{"action":"capability_invoke","arguments":{"capability_id":"core.read_text","arguments":{"path":"agent_test/calculator.py"}}}',
            '{"action":"capability_invoke","arguments":{"capability_id":"core.read_text","arguments":{"path":"agent_test/calculator.py"}}}',
        ]
    )
    result = asyncio.run(run_with_backend(backend, max_steps=2))

    assert result.status == "step_limit"
    assert result.steps == 2
    assert len(result.history) == 2


def test_tool_failure_becomes_observation_and_loop_continues():
    backend = FakeModelBackend(
        responses=[
            '{"action":"capability_invoke","arguments":{"capability_id":"core.read_text","arguments":{"path":"missing.txt"}}}',
            '{"action":"finish","arguments":{}}',
        ]
    )
    result = asyncio.run(run_with_backend(backend))

    assert result.status == "completed"
    assert result.steps == 2
    assert result.history[0]["result"]["is_error"] is True
    assert "File does not exist" in str(result.history[0]["result"])
    assert "missing.txt" in backend.received_prompts[1]


def test_fake_response_exhaustion_is_explicit():
    backend = FakeModelBackend(
        responses=[
            '{"action":"read_text","arguments":{"path":"agent_test/calculator.py"}}'
        ]
    )
    with pytest.raises(
        FakeModelResponsesExhausted,
        match="response queue is exhausted",
    ):
        asyncio.run(run_with_fake_session(backend))


class FakeSession:
    async def call_tool(self, name, arguments):
        return SimpleNamespace(
            is_error=False,
            structured_content={"name": name, "arguments": arguments},
            content=[],
        )


async def run_with_fake_session(backend):
    tools = [
        {
            "name": "read_text",
            "description": "Read text",
            "input_schema": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        }
    ]
    return await run_agent(
        session=FakeSession(),
        reasoner=GenericLLMReasoner(backend),
        task="Test the loop",
        tools=tools,
    )
