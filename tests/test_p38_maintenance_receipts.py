"""Confirmed derived-index maintenance; no actual user index or QMD engine."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from runtime import maintenance_checkpoints as maintenance
from runtime.task_store import TaskStore
from tooling import local_tools, workspace_index as idx
from tooling.internal_tool_executor import ACTION_LOCAL_TOOLS, EXECUTABLE_LOCAL_TOOLS

RID="8"*32


@pytest.fixture
def fixture(tmp_path,monkeypatch):
    import server
    work=tmp_path/"work"
    work.mkdir()
    pla=tmp_path/"repo"
    pla.mkdir()
    monkeypatch.setattr(local_tools,"WORKSPACE",work)
    monkeypatch.setattr(local_tools,"PLA_ROOT",pla)
    monkeypatch.setenv("AGENT_WORKSPACES_CONFIG",str(tmp_path/"roots.yaml"))
    store=TaskStore(db_path=tmp_path/"tasks.sqlite3")
    monkeypatch.setattr(server,"TASK_STORE",store)
    calls=[]
    monkeypatch.setattr(idx,"_engine",lambda:(Path("fixture-node"),Path("fixture-qmd")))
    monkeypatch.setattr(idx,"_execute",lambda *a,**kw:calls.append(a) or "fixture update")
    yield work,pla,store,calls
    store.close()


def git(repo,*args):
    exe=shutil.which("git")
    if exe is None:
        pytest.skip("Git unavailable")
    return subprocess.check_output([exe,*args],cwd=repo,text=True,stderr=subprocess.STDOUT).strip()


def init_repo(pla):
    git(pla,"init")
    git(pla,"config","user.name","PLA isolated fixture")
    git(pla,"config","user.email","fixture@example.invalid")
    path=pla/"tracked.txt"
    path.write_bytes(b"fixture\n")
    git(pla,"add","tracked.txt")
    git(pla,"commit","-m","fixture")
    head=git(pla,"rev-parse","HEAD")
    tree=git(pla,"rev-parse","HEAD^{tree}")
    replacement=pla/"replacement.tmp"
    replacement.write_bytes(path.read_bytes())
    os.replace(replacement,path)
    return {"changes":[{"path":"tracked.txt","expected_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}],
            "expected_head":head},tree


def make_project(work):
    directory=work/"project"
    directory.mkdir()
    (directory/"a.md").write_text("# fixture",encoding="utf8")
    return directory


def invoke(tool,args,receipt=RID,confirm="INVOKE"):
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core."+tool,{**args,"receipt_id":receipt},confirmation=confirm))


def probe():
    import server
    return asyncio.run(server.CAPABILITY_BROKER.invoke("core.maintenance_receipt_probe",{"task_id":RID}))["data"]


def recovery(store):
    return store.get(RID)["maintenance_recovery"]


def test_actual_git_refresh_and_next_owners_lock(fixture,monkeypatch):
    _,pla,store,_=fixture
    args,tree=init_repo(pla)
    target=pla/".git"/"index"
    lock=target.with_name("index.lock")
    replace_real=os.replace
    def replace(src,dst,*a,**kw):
        result=replace_real(src,dst,*a,**kw)
        if Path(dst)==target:
            lock.write_bytes(b"new writer")
        return result
    monkeypatch.setattr(os,"replace",replace)
    out=invoke("git_refresh_index",args)
    assert not out["is_error"],out
    assert lock.read_bytes()==b"new writer"
    evidence=recovery(store)
    assert evidence["state"]=="index_bytes_verified"
    assert evidence["phases"][-1]["tree"]==tree
    observed=probe()
    assert observed["matches_staged"] and observed["head_matches"] and observed["index_lock_present"]
    assert invoke("git_refresh_index",args)["data"]["deduplicated"]
    assert lock.read_bytes()==b"new writer"
    assert git(pla,"rev-parse","HEAD")==args["expected_head"]


def test_qmd_init_refresh_and_read_only_probe(fixture):
    work,_,store,calls=fixture
    directory=make_project(work)
    assert not invoke("workspace_index_init",{"directory":str(directory)})["is_error"]
    assert (directory/".qmd/index.yml").exists()
    assert recovery(store)["state"]=="engine_returned_config_verified"
    assert probe()["matches_expected_config"] and probe()["config_valid"]
    assert len(calls)==1
    assert invoke("workspace_index_init",{"directory":str(directory)})["data"]["deduplicated"]
    assert len(calls)==1
    refresh=invoke("workspace_index_refresh",{"directory":"project"},receipt="9"*32)
    assert not refresh["is_error"] and len(calls)==2
    assert store.get("9"*32)["maintenance_recovery"]["state"]=="engine_returned_config_verified"
    assert "summary" not in json.dumps(store.get(RID)["result"])


@pytest.mark.parametrize("name",["git_refresh_index","workspace_index_init","workspace_index_refresh"])
def test_confirmation_and_generic_admission(fixture,name):
    _,_,store,_=fixture
    args={"changes":[{"path":"x","expected_sha256":"a"*64}],"expected_head":"a"*40} if name=="git_refresh_index" else {"directory":"project"}
    with pytest.raises(PermissionError,match="confirmation"):
        invoke(name,args,confirm=None)
    assert name not in ACTION_LOCAL_TOOLS and name not in EXECUTABLE_LOCAL_TOOLS
    assert store.execute_synchronous({"tool":name,"arguments":args},RID)["status"]=="error"


@pytest.mark.parametrize("point",["config_dispatch","update_dispatch"])
def test_qmd_checkpoint_failure_stops_mutation(fixture,monkeypatch,point):
    work,_,store,calls=fixture
    directory=make_project(work)
    real=maintenance.phase
    def phase(name,**data):
        if name==point:
            raise OSError("checkpoint failure")
        return real(name,**data)
    monkeypatch.setattr(maintenance,"phase",phase)
    assert invoke("workspace_index_init",{"directory":"project"})["is_error"]
    assert (directory/".qmd/index.yml").exists() is (point=="update_dispatch")
    assert not calls
    assert recovery(store)["state"]==("not_dispatched" if point=="config_dispatch" else "config_created_update_not_dispatched")


def test_qmd_invalid_after_engine_return(fixture,monkeypatch):
    work,_,store,_=fixture
    directory=make_project(work)
    def update(*a,**kw):
        (directory/".qmd/index.yml").write_text("collections: {}",encoding="utf8")
        return "engine returned"
    monkeypatch.setattr(idx,"_execute",update)
    assert invoke("workspace_index_init",{"directory":"project"})["is_error"]
    assert recovery(store)["state"]=="update_returned_unverified"
    assert not probe()["config_valid"]


CHILD=r'''
import asyncio, json, os, sqlite3, sys
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path.cwd()/"src"))
work,pla,db=map(Path,sys.argv[1:4])
os.environ["AGENT_WORKSPACES_CONFIG"]=str(work.parent/"roots.yaml")
import server
from tooling import local_tools,workspace_index as idx
from runtime import maintenance_checkpoints as maintenance
from runtime.task_store import TaskStore
local_tools.WORKSPACE=work
local_tools.PLA_ROOT=pla
server.TASK_STORE=TaskStore(db_path=db)
tool,args,point=sys.argv[4],json.loads(sys.argv[5]),sys.argv[6]
def committed(phase):
    with closing(sqlite3.connect(db)) as c:
        assert c.execute("SELECT count(*) FROM task_sync_receipts WHERE task_id=?",("8"*32,)).fetchone()[0]==1
        assert c.execute("SELECT count(*) FROM task_maintenance_phases WHERE task_id=? AND phase=?",("8"*32,phase)).fetchone()[0]==1
real_phase=maintenance.phase
def phase(name,**data):
    if point=="before_dispatch" and name=="dispatch": os._exit(37)
    if point=="before_update" and name=="update_dispatch": os._exit(37)
    real_phase(name,**data)
    if point=="after_verified" and name=="verified": os._exit(37)
maintenance.phase=phase
real_replace=os.replace
def replace(src,dst,*a,**kw):
    if Path(dst)==pla/".git"/"index":
        committed("dispatch")
        result=real_replace(src,dst,*a,**kw)
        if point=="after_swap": os._exit(37)
        return result
    return real_replace(src,dst,*a,**kw)
os.replace=replace
idx._engine=lambda:(Path("fake-node"),Path("fake-qmd"))
def engine(directory,action,*a,**kw):
    committed("update_dispatch")
    assert directory.is_relative_to(work)
    (directory/".qmd"/"fixture-index").write_bytes(b"fake update")
    if point=="during_update": os._exit(37)
    return "fake engine returned"
idx._execute=engine
asyncio.run(server.CAPABILITY_BROKER.invoke("core."+tool,{**args,"receipt_id":"8"*32},confirmation="INVOKE"))
'''


@pytest.mark.parametrize("point,state",[("before_dispatch","not_dispatched"),("after_swap","index_swap_uncertain"),("after_verified","index_bytes_verified")])
def test_real_git_index_crash(fixture,monkeypatch,point,state):
    import server
    work,pla,_,_=fixture
    args,tree=init_repo(pla)
    db=work.parent/"crash.sqlite3"
    out=subprocess.run([sys.executable,"-c",CHILD,str(work),str(pla),str(db),"git_refresh_index",json.dumps(args),point],timeout=75)
    assert out.returncode==37
    store=TaskStore(db_path=db)
    monkeypatch.setattr(server,"TASK_STORE",store)
    try:
        assert store.get(RID)["status"]=="failed"
        assert recovery(store)["state"]==state
        evidence=probe()
        assert evidence["head_matches"]
        assert evidence["index_lock_present"] is (point=="before_dispatch")
        assert evidence["matches_original"] if point=="before_dispatch" else evidence["matches_staged"]
        assert invoke("git_refresh_index",args)["data"]["deduplicated"]
        assert git(pla,"rev-parse","HEAD^{tree}")==tree
    finally:
        store.close()


@pytest.mark.parametrize("tool,point,state",[
    ("workspace_index_init","before_update","config_created_update_not_dispatched"),
    ("workspace_index_init","during_update","update_uncertain"),
    ("workspace_index_refresh","during_update","update_uncertain"),
    ("workspace_index_refresh","after_verified","engine_returned_config_verified"),
])
def test_qmd_isolated_fake_engine_crash(fixture,monkeypatch,tool,point,state):
    import server
    work,pla,_,calls=fixture
    project=make_project(work)
    if tool=="workspace_index_refresh":
        idx.index_init(directory="project")
        calls.clear()
    args={"directory":"project"}
    db=work.parent/"crash.sqlite3"
    out=subprocess.run([sys.executable,"-c",CHILD,str(work),str(pla),str(db),tool,json.dumps(args),point],timeout=60)
    assert out.returncode==37
    assert (project/".qmd/index.yml").exists()
    assert (project/".qmd/fixture-index").exists() is (point!="before_update")
    store=TaskStore(db_path=db)
    monkeypatch.setattr(server,"TASK_STORE",store)
    try:
        assert store.get(RID)["status"]=="failed"
        assert recovery(store)["state"]==state
        assert probe()["config_valid"]
        assert invoke(tool,args)["data"]["deduplicated"]
        assert not calls
    finally:
        store.close()


def test_all_core_mutations_have_specialized_receipt_or_transaction_identity():
    import server
    result=server.CAPABILITY_REGISTRY.search("",provider_id="core",include_unavailable=True,limit=100)
    exempt={"core.transaction_create","core.transaction_checkpoint","core.transaction_finalize",
            "core.transaction_invoke","core.transaction_complete_external"}
    missing={x["id"] for x in result["capabilities"] if x["risk_level"]!="read"
             and "receipt_id" not in server.CAPABILITY_REGISTRY.describe(x["id"])["input_schema"].get("properties",{})}
    assert missing==exempt
