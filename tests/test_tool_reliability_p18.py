"""P18 regressions for public default semantics and WPS pivot creation."""
import asyncio
import json
from pathlib import Path

import pytest
from fastmcp import FastMCP

from artifacts import artifact_bridge
from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from mcp_runtime.mcp_client_manager import MCPClientManager
from tooling import local_tools
from test_wps_windows_bridge_contract import stack, powershell, _run, mock_script, invoke
from runtime.failure_diagnostics import result_diagnostic, failure_projection
from test_wps_windows_batch_contract import batch_script

ROOT = Path(__file__).resolve().parents[1]


def test_pdf_default_reaches_provider_and_preserves_explicit_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "source.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    source = artifact_bridge.export_artifact("source.pdf")
    override = json.loads((ROOT / "provider_manifests/pdf.json").read_text(encoding="utf-8"))["tool_overrides"]["add_text_watermark_direct"]
    received = []
    server = FastMCP("p18-default")

    @server.tool
    def add_text_watermark_direct(input_path: str, watermark_text: str, output_path: str,
                                  layout: str = "tile", opacity: float = 0.7):
        received.append((layout, opacity, watermark_text))
        Path(output_path).write_bytes(Path(input_path).read_bytes())
        return {"output_path": output_path}

    async def scenario():
        registry = CapabilityRegistry()
        manager = MCPClientManager(registry)
        manager.add_provider("pdf", server, tool_overrides={"add_text_watermark_direct": override})
        state = await manager.discover_provider("pdf")
        assert state["state"] == "ready", state
        broker = CapabilityBroker(registry, manager)
        cid = "pdf.add_text_watermark_direct"
        assert registry.describe(cid)["materialize_defaults"] == ["layout"]
        args = {"input_path": source["artifact_id"], "watermark_text": "P18"}
        for extra in ({}, {"layout": "tile"}, {"layout": "corners"}):
            result = await broker.invoke(cid, {**args, **extra}, confirmation="INVOKE")
            assert result["status"] == "completed", result
            assert len(result["artifacts"]) == 1
        with pytest.raises(ValueError, match="Invalid arguments"):
            broker.validate_invocation(cid, {**args, "layout": "invalid"}, confirmation="INVOKE")
        assert "layout" not in args

    asyncio.run(scenario())
    # Opacity is intentionally not auto-filled: other schema defaults retain old semantics.
    assert received == [("single", 0.7, "P18"), ("tile", 0.7, "P18"), ("corners", 0.7, "P18")]


@pytest.mark.parametrize("field,schema,contract", [
    ("missing", {"properties": {}}, {}),
    ("x", {"properties": {"x": {"type": "string", "default": "a"}}, "required": ["x"]}, {}),
    ("x", {"properties": {"x": {"type": "string", "default": "a"}}}, {"output_paths": {"x": {}}}),
    ("x", {"properties": {"x": {"type": "string", "default": "a"}}}, {"input_arrays": ["x"]}),
    ("x", {"properties": {"x": {"type": "string", "enum": ["b"], "default": "a"}}}, {}),
    ("x", {"properties": {"x": {"type": "object", "default": {}}}}, {}),
])
def test_default_opt_in_is_rejected_for_unsafe_contracts(field, schema, contract):
    with pytest.raises(ValueError, match="Invalid materialized default"):
        CapabilityDescriptor(id="test.cap", provider_id="test", remote_name="cap",
                             title="cap", description="cap", input_schema=schema,
                             artifact_contract=contract, materialize_defaults=(field,))


def test_materialized_default_incompatible_with_remote_schema():
    from types import SimpleNamespace
    remote = SimpleNamespace(name="cap", title="cap", description="cap",
                             input_schema={"type": "object", "properties": {"x": {"type": "integer"}}},
                             output_schema={}, meta={})
    with pytest.raises(ValueError, match="Default incompatible with remote field"):
        MCPClientManager._map_tools("test", [remote], {"cap": {
            "input_schema": {"type": "object", "properties": {"x": {"type": "string", "default": "a"}}},
            "materialize_defaults": ["x"],
        }})


@pytest.fixture(scope="module")
def pivot_create_script(batch_script, tmp_path_factory):
    ps = batch_script.read_text(encoding="utf-8-sig")
    setup = r'''
    $script:createCalls=0
    $script:cacheCalls=0
    $script:values.Items=@()
    $source=[pscustomobject]@{Parent=$sheet;Areas=@{Count=1};Rows=@{Count=5};Columns=@{Count=3};Row=1;Column=1;Cells=$null}
    $cells=[pscustomobject]@{Headers=@("Region","Month","Sales")}
    $cells|Add-Member ScriptMethod Item {param($r,$c);return @{Value2=$this.Headers[$c-1]}}
    $source.Cells=$cells
    $dest=[pscustomobject]@{Parent=$sheet;Areas=@{Count=1};Row=1;Column=10;Value2=$null}
    $sheet|Add-Member -Force ScriptMethod Range {
        param($address);if($address -eq "A1:C5"){return ,$source};if($address -eq "J1"){return ,$dest};if($address -eq "A2"){return ,$source};throw "Bad mock range"
    }
    $tableRange=[pscustomobject]@{Parent=$sheet;Rows=@{Count=4};Columns=@{Count=2}}
    $tableRange|Add-Member ScriptMethod Address {return '$J$1:$K$4'}
    $pivot|Add-Member NoteProperty TableRange1 $tableRange
    $cache=[pscustomobject]@{}
    $cache|Add-Member ScriptMethod CreatePivotTable {
        param($cell,$name)
        $script:createCalls++
        if($script:mode -eq "create_fail"){throw "Injected table creation failure"}
        $pivot.Name=$name
        return ,$pivot
    }
    $caches=[pscustomobject]@{}
    $caches|Add-Member ScriptMethod Create {
        param($kind,$r)
        $script:cacheCalls++
        if(-not [object]::ReferenceEquals($r,$source)){throw "Source was enumerated"}
        return ,$cache
    }
    $book|Add-Member ScriptMethod PivotCaches {return ,$caches}
'''
    marker = "    & {\nswitch ($Action)"
    assert ps.count(marker) == 1
    ps = ps.replace(marker, setup + marker)
    marker = "    try {\n        $json = ConvertTo-Json"
    assert ps.count(marker) == 1
    ps = ps.replace(marker, '    $script:BridgeResponse.mock.cacheCalls=$script:cacheCalls\n    $script:BridgeResponse.mock.createCalls=$script:createCalls\n' + marker)
    path = tmp_path_factory.mktemp("p18-pivot") / "bridge.ps1"
    path.write_text(ps, encoding="utf-8-sig")
    return path


@pytest.fixture
def create_pivot(powershell, pivot_create_script):
    def invoke(**extra):
        args = {"sourceRange": "Sheet!A1:C5", "destinationSheet": "Sheet",
                "destinationCell": "J1", "rowFields": ["Region"],
                "valueFields": [{"field": "Sales", "aggregation": "SUM"}],
                "tableName": "P18", **extra}
        return _run(powershell, pivot_create_script, "createPivotTable", args, stdin=True)
    return invoke


def test_create_pivot_reads_back_full_table_range_and_fields(create_pivot):
    result = create_pivot()
    assert result["success"], result
    assert result["data"] == {"pivotTableName": "P18", "location": "$J$1:$K$4",
                              "rowCount": 4, "columnCount": 2, "readbackVerified": True}
    assert result["mock"]["valueFields"] == [{"name": "SUM of Sales", "source": "Sales", "func": -4157}]
    assert result["mock"]["cacheCalls"] == result["mock"]["createCalls"] == 1


@pytest.mark.parametrize("extra", [
    {"rowFields": ["Missing"]}, {"rowFields": ["Region"], "columnFields": ["Region"]},
    {"valueFields": [{"field": "Sales", "aggregation": "BAD"}]},
    {"sourceRange": "[other.xlsx]Sheet!A1:C5"}, {"destinationCell": "A2"},
])
def test_create_pivot_invalid_inputs_before_writes(create_pivot, extra):
    result = create_pivot(**extra)
    assert not result["success"], result
    assert result["mock"]["cacheCalls"] == result["mock"]["createCalls"] == 0


@pytest.mark.parametrize("mode,completed", [("create_fail", 1), ("pivot_add_noop", 3)])
def test_create_pivot_partial_failure_is_not_success_or_retried(create_pivot, mode, completed):
    result = create_pivot(testMode=mode)
    assert not result["success"], result
    assert result["data"]["batch"]["completedCount"] == completed
    assert "inspect before retry" in result["error"]
    assert result["mock"]["cacheCalls"] == result["mock"]["createCalls"] == 1


@pytest.mark.parametrize("params,expected", [
    ({"row": 2, "column": 2}, (1, 1)),
    ({"row": 3, "column": 1}, (2, 0)),
    ({"freeze": False}, (0, 0)),
])
def test_freeze_panes_actual_counts(invoke, params, expected):
    result = invoke("freezePanes", params)
    assert result["success"], result
    assert (result["data"]["frozenRows"], result["data"]["frozenColumns"]) == expected


@pytest.mark.parametrize("params", [{"row": 1, "column": 1}, {"row": True}, {"row": 1.5}])
def test_freeze_invalid_anchors_fail_before_mutation(invoke, params):
    result = invoke("freezePanes", params)
    assert not result["success"], result
    assert "data" not in result


@pytest.mark.parametrize("name,classification,message", [
    ("worksheet_not_found", "missing_resource", "Worksheet not found or no active worksheet in target workbook"),
    ("document_ambiguous", "validation_error", "Ambiguous Excel target: multiple documents are open. Specify targetDocument using exact name or full path."),
    ("document_missing_or_ambiguous", "validation_error", "Office target missing or ambiguous. Use the open-document list and an exact full path."),
    ("selector_conflict", "validation_error", "Conflicting document selectors: targetDocument and legacy name"),
    ("invalid_layout", "validation_error", "Blank layout cannot receive title/content placeholders"),
])
def test_office_input_diagnostics_are_bounded_and_provider_specific(name, classification, message):
    error = f"Office input [{name}]: {message}"
    payload = {"provider_id": "office", "capability_id": "office.wps_excel_set_cell_value",
               "is_error": True, "content": [{"type": "text", "text": "Failed: " + error}]}
    expected = {"failure_class": classification, "failure_detail": "office_" + name}
    assert result_diagnostic(payload) == expected
    assert failure_projection(expected) == expected
    assert result_diagnostic({**payload, "provider_id": "another"}) == {"failure_class": "provider_error"}
    assert result_diagnostic({**payload, "data": {"status": "partial"}}) == {"failure_class": "provider_error"}
    assert result_diagnostic({**payload, "content": [{"type": "text", "text": "Batch failed at [write]; " + error}]}) == {"failure_class": "provider_error"}
    assert result_diagnostic({**payload, "content": [{"type": "text", "text": "Invalid index"}]}) == {"failure_class": "provider_error"}


def test_real_bridge_mock_missing_sheet_classification(invoke):
    r = invoke("setCellValue", {"sheet": "Missing", "row": 1, "col": 1, "value": 812})
    assert not r["success"] and r["mock"]["firstValue"] == 11
    assert r["error"].startswith("Office input [worksheet_not_found]:")
