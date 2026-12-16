"""P9 provider outcome/ownership reliability; no real user desktop or providers."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
import subprocess

import pytest
from fastmcp import FastMCP

from capabilities.capability_broker import CapabilityBroker, _semantic_result_status
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from mcp_runtime.mcp_client_manager import MCPClientManager, ProviderBusyError
from runtime.event_runtime import EventStore
from runtime.failure_diagnostics import failure_projection
from providers import computer_winapp_server as computer
from test_computer_winapp_server import _prepare_backend


def _fixture():
    mcp=FastMCP("p9-fixture")
    @mcp.tool
    def mutate() -> dict:
        return {"success": True}
    return mcp


@pytest.mark.parametrize("persistent",[False,True])
def test_discovery_queue_timeout_does_not_interrupt_active_call(monkeypatch,persistent):
    async def scenario():
        reg=CapabilityRegistry(); mgr=MCPClientManager(reg,discovery_timeout=5,invoke_timeout=5)
        mgr.add_provider("fixture",_fixture(),persistent_session=persistent)
        await mgr.discover_provider("fixture")
        mgr._discovery_timeouts["fixture"]=.02
        called=asyncio.Event(); release=asyncio.Event(); dropped=[]
        original=mgr._drop_persistent_client
        async def active(*args):
            called.set(); await release.wait()
            return SimpleNamespace(is_error=False)
        async def drop(pid):
            dropped.append(pid)
        monkeypatch.setattr(mgr,"_call_tool_for_provider",active)
        monkeypatch.setattr(mgr,"_drop_persistent_client",drop)
        task=asyncio.create_task(mgr.call_tool("fixture","mutate",{}))
        await called.wait()
        try:
            with pytest.raises(ProviderBusyError,match="discovery was not submitted"):
                await mgr.discover_provider("fixture",force=True)
            assert not dropped and mgr.provider_status("fixture")["state"]=="ready"
            assert reg.describe("fixture.mutate")["available"]
        finally:
            release.set(); await task
            monkeypatch.setattr(mgr,"_drop_persistent_client",original)
            await mgr.close_provider_session("fixture")
    asyncio.run(scenario())


@pytest.mark.parametrize("persistent",[False,True])
def test_same_provider_queue_busy_before_dispatch(monkeypatch,tmp_path,persistent):
    async def scenario(store):
        reg=CapabilityRegistry(); mgr=MCPClientManager(reg,invoke_timeout=5)
        mgr.add_provider("fixture",_fixture(),persistent_session=persistent)
        await mgr.discover_provider("fixture")
        mgr._invoke_timeouts["fixture"]=.03
        calls=[]
        async def forbidden(*args):
            calls.append(args)
            raise AssertionError("must not dispatch")
        monkeypatch.setattr(mgr,"_call_tool_for_provider",forbidden)
        broker=CapabilityBroker(reg,mgr,event_store=store)
        async with mgr._persistent_locks["fixture"]:
            r=await broker.invoke("fixture.mutate",{},confirmation="INVOKE")
        assert r["status"]=="failed" and r["is_error"]
        assert r["data"]["request_submitted"] is False
        assert r["data"]["retry_safe"] is True
        assert not calls
        e=store.query(capability_id="fixture.mutate")["events"][-1]
        assert e["event_type"]=="capability.failed"
        assert failure_projection(e["payload"])["failure_detail"]=="provider_queue_timeout"
        assert mgr.provider_status("fixture")["state"]=="ready"
        await mgr.close_provider_session("fixture")
    store=EventStore(tmp_path/"event.db")
    try: asyncio.run(scenario(store))
    finally: store.close()


@pytest.mark.parametrize("err",[ConnectionError("local secret not for audit"),TimeoutError("timed out")])
def test_outcome_unknown_never_replays_or_claims_success(monkeypatch,tmp_path,err):
    async def scenario(store):
        reg=CapabilityRegistry(); mgr=MCPClientManager(reg)
        mgr.add_provider("fixture",_fixture())
        await mgr.discover_provider("fixture")
        calls=[]
        async def broken(*args):
            calls.append(args)
            raise err
        monkeypatch.setattr(mgr,"_call_tool_for_provider",broken)
        r=await CapabilityBroker(reg,mgr,event_store=store).invoke("fixture.mutate",{},confirmation="INVOKE")
        assert r["status"]=="failed" and r["is_error"] and r["data"]["status"]=="indeterminate"
        assert r["data"]["request_submitted"] is None and r["data"]["execution_complete"] is None
        assert r["data"]["retry_safe"] is False and len(calls)==1
        assert mgr.provider_status("fixture")["state"]=="degraded"
        assert not reg.describe("fixture.mutate")["available"]
        e=store.query(capability_id="fixture.mutate")["events"][-1]
        assert e["event_type"]=="capability.failed"
        assert e["payload"]["semantic_status"]=="indeterminate"
        assert failure_projection(e["payload"])["failure_detail"]=="provider_indeterminate"
        assert e["payload"]["failure_class"]==("timeout" if isinstance(err,TimeoutError) else "provider_error")
        assert "local secret" not in str(e)
    store=EventStore(tmp_path/"event.db")
    try: asyncio.run(scenario(store))
    finally: store.close()


@pytest.mark.parametrize("payload,cap,want",[
    ({"status":"failed","data":{"status":"completed"}},"fixture.action","failed"),
    ({"status":"completed","data":{"success":False}},"fixture.action","failed"),
    ({"status":"completed","data":{"status":"indeterminate"}},"fixture.action","indeterminate"),
    ({"status":"completed","data":{"status":"not_matched","returncode":1}},"computer.click","failed"),
    ({"status":"completed","data":{"status":"not_matched","returncode":1}},"computer.search","not_matched"),
    ({"status":"completed","data":{"status":"failed","success":False}},"computer.status","completed"),
    ({"status":"failed","data":{"status":"ready"}},"computer.status","failed"),
])
def test_semantic_status_has_failure_precedence_except_observation(payload,cap,want):
    assert _semantic_result_status(payload,cap)==want


@pytest.mark.parametrize("cmd,rc,stdout,stderr,expected",[
    ("click",1,'{"matchCount":0}',"","failed"),
    ("search",1,'{"matchCount":0}',"","not_matched"),
    ("search",2,'{"matchCount":0}',"","failed"),
    ("search",1,'{"matchCount":0}',"error","failed"),
    ("invoke",0,'{"success":false}',"","failed"),
    ("get-value",0,'{"ok":false}',"","failed"),
    ("set-value",0,"","", "indeterminate"),
    ("focus",0,"not JSON","","indeterminate"),
    ("wait-for",1,'{"matchCount":0}',"","failed"),
    ("inspect",0,'{"elements":[]}',"","completed"),
])
def test_winapp_cli_outcomes(tmp_path,monkeypatch,cmd,rc,stdout,stderr,expected):
    _prepare_backend(tmp_path,monkeypatch)
    monkeypatch.setattr(computer.subprocess,"run",lambda *a,**kw:SimpleNamespace(returncode=rc,stdout=stdout,stderr=stderr))
    r=computer._run_ui([cmd,"example"])
    assert r["status"]==expected
    if expected in {"failed","indeterminate"}: assert r["retry_safe"] is False


def test_winapp_timeout_reports_uncertain(tmp_path,monkeypatch):
    _prepare_backend(tmp_path,monkeypatch)
    def fail(*a,**kw): raise subprocess.TimeoutExpired("winapp",30)
    monkeypatch.setattr(computer.subprocess,"run",fail)
    r=computer._run_ui(["click","X"])
    assert r["status"]=="indeterminate" and r["retry_safe"] is False and r["timeout"]


@pytest.mark.parametrize("mode",["failure","timeout","exception"])
def test_type_partial_does_not_replay_confirmed_chunks(monkeypatch,mode):
    calls=[]
    def run(args):
        calls.append(args)
        if len(calls)==2:
            if mode=="exception":raise OSError("lost")
            return {"status":"indeterminate" if mode=="timeout" else "failed",
                    "returncode":None if mode=="timeout" else 1}
        return {"status":"completed","returncode":0,
                "backend":"microsoft-winapp-cli","backend_version":"0.5.0"}
    monkeypatch.setattr(computer,"_run_ui",run)
    monkeypatch.setattr(computer.time,"sleep",lambda _:None)
    r=computer.type_text("Editor","x"*(computer._TYPE_CHUNK_CHARS*3),hwnd=42)
    assert r["status"]=="partial" and r["acknowledged_chunks"]==1
    assert r["acknowledged_characters"]==computer._TYPE_CHUNK_CHARS
    assert r["retry_safe"] is False and r["readback_verified"] is False and len(calls)==2


def test_type_binds_unique_app_window_before_first_chunk(monkeypatch):
    calls=[]
    def run(args):
        calls.append(args)
        if args[0]=="list-windows":return {"status":"completed","result":[{"hwnd":123}]}
        return {"status":"completed","returncode":0,"backend":"microsoft-winapp-cli","backend_version":"0.5.0"}
    monkeypatch.setattr(computer,"_run_ui",run)
    monkeypatch.setattr(computer.time,"sleep",lambda _:None)
    r=computer.type_text("Editor","x"*(computer._TYPE_CHUNK_CHARS+1),app="demo")
    assert r["status"]=="completed" and r["result"]["hwnd"]==123
    assert calls[0][0]=="list-windows" and all(args[-2:]==["-w","123"] for args in calls[1:])
    assert r["result"]["readback_verified"] is False


def test_type_rejects_ambiguous_or_failed_enumeration(monkeypatch):
    calls=[]
    def run(args):
        calls.append(args)
        return {"status":"completed","result":[{"hwnd":123},{"hwnd":124}]}
    monkeypatch.setattr(computer,"_run_ui",run)
    with pytest.raises(RuntimeError,match="ambiguous"): computer.type_text("Editor","abc",app="demo")
    assert len(calls)==1


@pytest.mark.parametrize("kind",["missing","invalid","valid","failed"])
def test_screenshot_only_returns_verified_image_header(tmp_path,monkeypatch,kind):
    monkeypatch.setenv("AGENT_WORKSPACE",str(tmp_path))
    path=tmp_path/".capability_io"/"test"/"out.png"
    def run(args,**kw):
        if kind=="invalid":path.write_bytes(b"junk")
        elif kind in {"valid","failed"}:path.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
        return {"status":"failed" if kind=="failed" else "completed","returncode":1 if kind=="failed" else 0}
    monkeypatch.setattr(computer,"_run_ui",run)
    r=computer.screenshot(str(path),hwnd=42)
    assert (r["status"]=="completed")== (kind=="valid")
    assert ("managed_output" in r)==(kind=="valid")


@pytest.mark.parametrize("cap,reply,args,expected",[
    ("windows-management.get_process_details","Error: No process found with PID 42.",{},"failed"),
    ("windows-management.get_process_tree","Error building process tree: sample.",{},"failed"),
    ("windows-management.list_env_vars","Error reading environment variables: sample.",{},"failed"),
    ("windows-management.get_gpu_details","Error retrieving GPU details: sample.",{},"failed"),
    ("windows-management.get_gpu_usage","Error fetching GPU usage: sample.",{},"failed"),
    ("windows-management.list_services","Error: psutil.win_service_iter is only available on Windows.",{},"failed"),
    ("windows-management.analyze_directory_space","Error: Directory 'x' does not exist.",{},"failed"),
    ("windows-management.get_smart_disk_health","No disk health data returned.",{},"partial"),
    ("windows-management.get_volume_health","No volume health data returned.",{},"partial"),
    ("windows-management.get_windows_update_status","No Windows Update status returned.",{},"partial"),
    ("windows-management.get_security_status","No security status returned.",{},"partial"),
    ("windows-management.find_process_locking_file","No visible process handles found for 'x'.",{},"completed"),
    ("windows-management.list_env_vars","PATH=Error: ordinary text",{},"completed"),
    ("windows-management.uninstall_software","Dry run. Would uninstall 'test'.",{"dry_run":True},"completed"),
    ("windows-management.uninstall_software","No uninstall entry found matching 'test'.",{"dry_run":True},"failed"),
    ("windows-management.uninstall_software","Uninstaller launched for 'test'.",{"dry_run":False},"indeterminate"),
    ("windows-management.uninstall_software","opaque command output",{"dry_run":False},"indeterminate"),
    ("windows-management.uninstall_software","opaque command output",{"dry_run":True},"failed"),
    ("markitdown.convert_to_markdown","Error: No process found with PID 42.",{},"completed"),
])
@pytest.mark.parametrize("shape",["text","structured"])
def test_reviewed_legacy_text_result_is_not_mistaken_for_success(tmp_path,cap,reply,args,expected,shape):
    provider,remote=cap.split(".",1)
    registry=CapabilityRegistry()
    registry.register_provider(provider,[CapabilityDescriptor(
        id=cap,provider_id=provider,remote_name=remote,title=remote,description=remote,
        input_schema={"type":"object"},risk_level="read")])
    class Manager:
        async def call_tool(self,*a):
            return SimpleNamespace(data=reply if shape=="structured" else None,
                    structured_content=None,content=[{"type":"text","text":reply}],is_error=False,meta={})
    store=EventStore(tmp_path/"events.db")
    try:
        r=asyncio.run(CapabilityBroker(registry,Manager(),event_store=store).invoke(cap,args))
        assert r["content"][0]["text"]==reply
        assert r["status"]==("completed" if expected=="completed" else "failed")
        assert r["is_error"]==(expected!="completed")
        if expected!="completed":
            assert r["data"]["status"]==expected
            e=store.query(capability_id=cap)["events"][-1]
            assert e["payload"]["failure_detail"]=="legacy_provider_reply"
            assert e["payload"]["failure_class"]=="provider_error"
        if expected=="indeterminate":assert r["data"]["retry_safe"] is False
    finally:store.close()
