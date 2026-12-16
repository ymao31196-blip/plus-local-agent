"""Durable maintenance evidence; no automatic index rebuild or lock removal."""
from __future__ import annotations

import hashlib
import json
import os
import stat

from runtime.runtime_context import CURRENT
from runtime.file_publication_checkpoints import file_evidence

SEQUENCES = {
    "git_refresh_index": ("preflight", "staged", "dispatch", "returned", "verified"),
    "workspace_index_init": ("preflight", "config_dispatch", "config_verified", "update_dispatch", "update_returned", "verified"),
    "workspace_index_refresh": ("preflight", "update_dispatch", "update_returned", "verified"),
}


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS task_maintenance_phases (task_id TEXT NOT NULL, phase TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(task_id,phase))")


def record(db, task_id, data, now):
    phase = data["phase"]
    rows = {r[0]: json.loads(r[1]) for r in db.execute("SELECT phase,data FROM task_maintenance_phases WHERE task_id=?", (task_id,))}
    operation = data["operation"] if phase == "preflight" else rows["preflight"]["operation"]
    sequence = SEQUENCES[operation]
    if phase not in sequence or set(rows) != set(sequence[:sequence.index(phase)]):
        raise ValueError("Invalid maintenance phase transition")
    db.execute("INSERT INTO task_maintenance_phases VALUES (?,?,?,?)", (task_id, phase, now, json.dumps(data,sort_keys=True)))


def inspect(db, task_id):
    rows = {r[0]: {**json.loads(r[2]), "recorded_at": r[1]} for r in db.execute("SELECT phase,created_at,data FROM task_maintenance_phases WHERE task_id=?", (task_id,))}
    if not rows:
        return {"state":"not_dispatched","phases":[],"retry_safe":False}
    operation = rows["preflight"]["operation"]
    seq = SEQUENCES[operation]
    states = {"preflight":"not_dispatched","staged":"not_dispatched",
              "dispatch":"index_swap_uncertain","returned":"index_returned_unverified",
              "config_dispatch":"configuration_uncertain","config_verified":"config_created_update_not_dispatched",
              "update_dispatch":"update_uncertain","update_returned":"update_returned_unverified",
              "verified":"index_bytes_verified" if operation=="git_refresh_index" else "engine_returned_config_verified"}
    phases = [rows[p] for p in seq if p in rows]
    return {"state":states[phases[-1]["phase"]],"phases":phases,"retry_safe":False,
            "message":"Historical evidence only; no automatic rebuild, replay or lock removal."}


def phase(name, **data):
    context = CURRENT.get()
    if context is None:
        raise RuntimeError("Maintenance receipt context missing")
    context.check()
    context.observer("maintenance_checkpoint", {"phase":name,**data})


def directory_identity(path):
    resolved = path.resolve(strict=True)
    st = resolved.lstat()
    if not stat.S_ISDIR(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
        raise ValueError("Maintenance directory unavailable")
    return hashlib.sha256(json.dumps([os.path.normcase(str(resolved)),st.st_dev,st.st_ino]).encode("utf8")).hexdigest()


def observe(recovery):
    phases = {p["phase"]:p for p in recovery["phases"]}
    pre = phases["preflight"]
    try:
        if pre["operation"] == "git_refresh_index":
            from tooling import local_tools as lt
            from pathlib import Path
            directory, repo = lt._git_repo_context(pre["relative"], "pla")
            if lt._release_repo_identity(repo) != pre["identity"]:
                raise ValueError("Repository changed")
            md = Path(lt._git_run(directory,["rev-parse","--absolute-git-dir"],private_output=True).stdout.strip()).resolve()
            observed = file_evidence(md/"index")
            head = lt._git_resolve_commit(directory,"HEAD")
            if lt._release_repo_identity(repo) != pre["identity"]:
                raise ValueError("Repository changed during observation")
            return {"status":"completed","observed_index":observed,
                    "matches_original":observed==pre["original_index"],
                    "matches_staged":observed==phases["staged"]["index"] if "staged" in phases else None,
                    "head_matches":head==pre["expected_head"],"index_lock_present":os.path.lexists(md/"index.lock"),
                    "retry_safe":False,"message":"Current index bytes and lock presence; not attribution or permission to remove a lock."}
        from tooling import workspace_index as idx
        target = idx._workdir(pre["root"],pre["relative"],write=False)
        if directory_identity(target)!=pre["identity"]:
            raise ValueError("Workspace changed")
        config = idx._config_path(target)
        evidence = file_evidence(config)
        valid = False
        if evidence is not None:
            try:
                idx._verified_config(target)
                valid = file_evidence(config)==evidence
            except (OSError,ValueError,PermissionError):
                pass
        if directory_identity(target)!=pre["identity"]:
            raise ValueError("Workspace changed during observation")
        return {"status":"completed","config":evidence,"config_valid":valid,
                "matches_preflight_config":evidence==pre["original_config"],
                "matches_expected_config":evidence==pre["expected_config"],
                "retry_safe":False,"message":"Configuration only; QMD index contents/freshness are not certified."}
    except Exception:
        return {"status":"blocked","reason":"maintenance_target_unavailable_or_changed","retry_safe":False}
