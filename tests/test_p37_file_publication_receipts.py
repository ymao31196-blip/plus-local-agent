"""Actual isolated file publication, deterministic network transport and recovery."""
import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from artifacts import artifact_bridge as bridge
from runtime.file_publication_checkpoints import FilePublicationReceipt
from runtime.task_store import TaskStore
from runtime.conversation_activity import CURRENT_CONVERSATION_NUMBER
from tooling import local_tools, network_operations as net
from tooling.internal_tool_executor import ACTION_LOCAL_TOOLS, EXECUTABLE_LOCAL_TOOLS

RID = "7" * 32
BODY = b"new publication fixture"
OLD = b"old contents"
SECRET_URL = "https://example.org/file?secret=fixture_token_12345"


class Response:
    status = 200
    reason = "OK"
    def __init__(self, length=None):
        self.body = io.BytesIO(BODY)
        self.length = str(len(BODY) if length is None else length)
    def getheader(self, name):
        return self.length if name == "Content-Length" else None
    def read(self, size):
        return self.body.read(size)
    def close(self):
        self.body.close()


class Connection:
    def close(self):
        pass


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    import server
    work = tmp_path / "work"
    work.mkdir()
    pla = tmp_path / "pla"
    pla.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", work)
    monkeypatch.setattr(local_tools, "PLA_ROOT", pla)
    monkeypatch.setenv("AGENT_WORKSPACES_CONFIG", str(tmp_path / "roots.yaml"))
    store = TaskStore(db_path=tmp_path / "tasks.sqlite3")
    monkeypatch.setattr(server, "TASK_STORE", store)
    calls = []
    def send(*a, **kw):
        calls.append(a)
        return Connection(), Response(), "example.org", 0, time.monotonic()+30, {"total_before_body": 0}
    monkeypatch.setattr(net, "_send", send)
    yield work, store, calls
    store.close()


def setup_args(work, tool, overwrite):
    target = work / "destination.txt"
    if overwrite:
        target.write_bytes(OLD)
    if tool == "artifact_materialize":
        (work / "source.txt").write_bytes(BODY)
        aid = bridge.export_artifact("source.txt")["artifact_id"]
        args = {"artifact_id": aid, "destination_path": str(target), "overwrite": overwrite}
        if overwrite:
            args["expected_sha256"] = hashlib.sha256(OLD).hexdigest()
    else:
        args = {"url": SECRET_URL, "destination": str(target), "overwrite": overwrite}
    return target, args


def invoke(tool, args, receipt=RID, confirm="INVOKE"):
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core."+tool, {**args, "receipt_id": receipt},
        confirmation=confirm))


def probe():
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core.file_publication_receipt_probe",
        {"task_id": RID}))["data"]


def recovery(store):
    return store.get(RID)["file_publication_recovery"]


@pytest.mark.parametrize("tool", ["artifact_materialize", "http_download"])
@pytest.mark.parametrize("overwrite", [False, True])
def test_normal_and_privacy(fixture, tool, overwrite):
    work, store, calls = fixture
    target, args = setup_args(work, tool, overwrite)
    result = invoke(tool, args, confirm="INVOKE" if tool == "http_download" else None)
    assert not result["is_error"], result
    assert target.read_bytes() == BODY
    assert recovery(store)["state"] == "destination_verified"
    assert probe()["matches_target"] and not probe()["matches_original"]
    assert invoke(tool, args)["data"]["deduplicated"]
    assert len(calls) == (1 if tool == "http_download" else 0)
    retained = json.dumps([store.get(RID), store.get(RID,cursor=0)])
    assert "fixture_token_12345" not in retained
    assert json.dumps(str(target))[1:-1] not in retained
    assert "destination.txt" in retained  # retained relative locator only
    target.write_bytes(b"later")
    assert not probe()["matches_target"]
    assert store.get(RID)["status"] == "completed"


def test_confirmation_and_generic_admission(fixture):
    work, store, calls = fixture
    target, args = setup_args(work, "http_download", False)
    with pytest.raises(PermissionError, match="confirmation"):
        invoke("http_download", args, confirm=None)
    assert not calls and not target.exists() and store.get(RID)["status"] == "error"
    for tool in ("http_download", "artifact_materialize"):
        assert tool not in ACTION_LOCAL_TOOLS and tool not in EXECUTABLE_LOCAL_TOOLS
        assert store.execute_synchronous({"tool":tool, "arguments":args}, RID)["status"] == "error"


CHILD = r'''
import sys, asyncio, json, os, sqlite3, io, time
from contextlib import closing
from pathlib import Path
sys.path.insert(0, str(Path.cwd()/"src"))
work, db = map(Path, sys.argv[1:3])
os.environ["AGENT_WORKSPACES_CONFIG"] = str(work.parent/"roots.yaml")
import server
from tooling import local_tools, network_operations as net
from runtime.task_store import TaskStore
from runtime.file_publication_checkpoints import FilePublicationReceipt
local_tools.WORKSPACE=work
local_tools.PLA_ROOT=work.parent
server.TASK_STORE=TaskStore(db_path=db)
tool,args,point=sys.argv[3],json.loads(sys.argv[4]),sys.argv[5]
target=work/"destination.txt"
class Fake:
    status=200
    reason="OK"
    body=io.BytesIO(b"new publication fixture")
    def read(self, n): return self.body.read(n)
    def getheader(self, key): return str(len(b"new publication fixture")) if key=="Content-Length" else None
    def close(self): pass
net._send=lambda *a,**kw:(Fake(),Fake(),"example.org",0,time.monotonic()+30,{"total_before_body":0})
phase_real=FilePublicationReceipt.phase
def phase(self,name,**data):
    if point=="before_dispatch" and name=="dispatch": os._exit(37)
    phase_real(self,name,**data)
    if (point=="after_published" and name=="published") or (point=="after_verified" and name=="verified"):
        os._exit(37)
FilePublicationReceipt.phase=phase
def wrap(real):
    def publish(src,dst,*a,**kw):
        if Path(dst).resolve()!=target.resolve():
            return real(src,dst,*a,**kw)
        assert target.is_relative_to(work)
        with closing(sqlite3.connect(db)) as c:
            assert c.execute("SELECT count(*) FROM task_sync_receipts WHERE task_id=?",("7"*32,)).fetchone()[0]==1
            assert c.execute("SELECT count(*) FROM task_file_publication_phases WHERE task_id=? AND phase='dispatch'",("7"*32,)).fetchone()[0]==1
        out=real(src,dst,*a,**kw)
        if point=="after_publish": os._exit(37)
        return out
    return publish
os.replace=wrap(os.replace)
os.link=wrap(os.link)
asyncio.run(server.CAPABILITY_BROKER.invoke("core."+tool,{**args,"receipt_id":"7"*32},confirmation="INVOKE"))
'''


@pytest.mark.parametrize("tool,overwrite", [("artifact_materialize",True),("http_download",False)])
@pytest.mark.parametrize("point,state,changed", [
    ("before_dispatch","not_dispatched",False),
    ("after_publish","dispatch_uncertain",True),
    ("after_published","publication_returned_unverified",True),
    ("after_verified","destination_verified",True),
])
def test_real_crash(fixture, monkeypatch, tool, overwrite, point, state, changed):
    import server
    work, _, calls = fixture
    target, args = setup_args(work, tool, overwrite)
    db = work.parent / "crash.sqlite3"
    out = subprocess.run([sys.executable,"-c",CHILD,str(work),str(db),tool,json.dumps(args),point],timeout=60)
    assert out.returncode == 37
    original = OLD if overwrite else None
    assert (target.read_bytes() if target.exists() else None) == (BODY if changed else original)
    store = TaskStore(db_path=db)
    monkeypatch.setattr(server,"TASK_STORE",store)
    try:
        assert store.get(RID)["status"] == "failed"
        assert recovery(store)["state"] == state
        observed = probe()
        assert observed["matches_original"] is (not changed)
        assert observed["matches_target"] is changed
        assert invoke(tool,args)["data"]["deduplicated"]
        assert not calls
        assert (target.read_bytes() if target.exists() else None) == (BODY if changed else original)
        assert store.get(RID)["status"] == "failed"
    finally:
        store.close()


@pytest.mark.parametrize("tool", ["artifact_materialize","http_download"])
def test_intervening_file_after_dispatch_is_preserved(fixture, monkeypatch, tool):
    work, store, _ = fixture
    target, args = setup_args(work, tool, False)
    real = FilePublicationReceipt.phase
    def phase(self,name,**data):
        real(self,name,**data)
        if name=="dispatch":
            target.write_bytes(b"intervening writer")
    monkeypatch.setattr(FilePublicationReceipt,"phase",phase)
    assert invoke(tool,args)["is_error"]
    assert target.read_bytes() == b"intervening writer"
    assert recovery(store)["state"] == "dispatch_uncertain"
    assert not probe()["matches_target"]


def test_staged_file_tamper_blocks_publication(fixture,monkeypatch):
    work,store,_=fixture
    target,args=setup_args(work,"artifact_materialize",False)
    real=FilePublicationReceipt.phase
    def phase(self,name,**data):
        real(self,name,**data)
        if name=="dispatch":
            self.temporary.write_bytes(b"tampered")
    monkeypatch.setattr(FilePublicationReceipt,"phase",phase)
    assert invoke("artifact_materialize",args)["is_error"]
    assert not target.exists()
    assert recovery(store)["state"]=="dispatch_uncertain"


def test_post_publication_drift_not_success(fixture,monkeypatch):
    work,store,_=fixture
    target,args=setup_args(work,"artifact_materialize",True)
    real=os.replace
    def replace(src,dst,*a,**kw):
        out=real(src,dst,*a,**kw)
        if Path(dst)==target:
            target.write_bytes(b"external drift")
        return out
    monkeypatch.setattr(os,"replace",replace)
    assert invoke("artifact_materialize",args)["is_error"]
    assert recovery(store)["state"]=="publication_returned_unverified"
    assert not probe()["matches_target"]


def test_incomplete_network_download_never_publishes(fixture,monkeypatch):
    work,store,calls=fixture
    target,args=setup_args(work,"http_download",False)
    def send(*a,**kw):
        calls.append(a)
        return Connection(),Response(length=999),"example.org",0,time.monotonic()+30,{"total_before_body":0}
    monkeypatch.setattr(net,"_send",send)
    assert invoke("http_download",args)["is_error"]
    assert not target.exists()
    assert recovery(store)["state"]=="not_dispatched"
    assert probe()["matches_target"] is None
    assert invoke("http_download",args)["data"]["deduplicated"] and len(calls)==1


@pytest.mark.parametrize("phase_name", ["preflight","staged","dispatch"])
def test_durable_phase_failure_blocks_mutation(fixture,monkeypatch,phase_name):
    work,store,_=fixture
    target,args=setup_args(work,"artifact_materialize",True)
    real=FilePublicationReceipt.phase
    def phase(self,name,**data):
        if name==phase_name:
            raise OSError("storage failure")
        return real(self,name,**data)
    monkeypatch.setattr(FilePublicationReceipt,"phase",phase)
    assert invoke("artifact_materialize",args)["is_error"]
    assert target.read_bytes()==OLD
    assert recovery(store)["state"]=="not_dispatched"


def test_probe_rejects_new_conversation_and_replaced_root(fixture):
    work,store,_=fixture
    target,args=setup_args(work,"artifact_materialize",False)
    assert not invoke("artifact_materialize",args)["is_error"]
    token=CURRENT_CONVERSATION_NUMBER.set(987654)
    try:
        assert probe()["status"]=="error"
    finally:
        CURRENT_CONVERSATION_NUMBER.reset(token)
    work.rename(work.parent/"old")
    work.mkdir()
    assert probe()["status"]=="blocked" and not target.exists()


def test_direct_materialize_cannot_clobber_new_file(fixture,monkeypatch):
    work,_,_=fixture
    target,args=setup_args(work,"artifact_materialize",False)
    original=bridge.shutil.copyfileobj
    def copy(src,dst,*a,**kw):
        original(src,dst,*a,**kw)
        target.write_bytes(b"concurrent content")
    monkeypatch.setattr(bridge.shutil,"copyfileobj",copy)
    with pytest.raises(FileExistsError):
        bridge.materialize_artifact(**args)
    assert target.read_bytes()==b"concurrent content"


def test_write_only_destination_succeeds_but_probe_cannot_read(fixture):
    from host.workspace_manager import workspace_registry_upsert
    work,store,_=fixture
    target=work.parent/"write_only"
    target.mkdir()
    workspace_registry_upsert(local_tools.workspace_config_path(), local_tools.PLA_ROOT,
        name="write_only",path=str(target),read=False,write=True,execute=False,expected_sha256=None)
    (work/"source.txt").write_bytes(BODY)
    aid=bridge.export_artifact("source.txt")["artifact_id"]
    result=invoke("artifact_materialize",{"artifact_id":aid,"root":"write_only","destination_path":"out.txt"})
    assert not result["is_error"],result
    assert (target/"out.txt").read_bytes()==BODY
    assert recovery(store)["state"]=="destination_verified"
    assert probe()["status"]=="blocked"
