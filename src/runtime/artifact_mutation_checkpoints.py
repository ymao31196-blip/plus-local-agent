"""Durable per-target artifact deletion evidence, separate from bounded events."""
from __future__ import annotations

import json

RESOLVED = ("absence_verified", "already_absent")


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS task_artifact_mutations (task_id TEXT PRIMARY KEY, preflight TEXT NOT NULL, stage TEXT NOT NULL, scan_truncated INTEGER NOT NULL DEFAULT 0, scan_failures INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS task_artifact_targets (task_id TEXT NOT NULL, artifact_id TEXT NOT NULL, ordinal INTEGER NOT NULL, kind TEXT NOT NULL, initial_identity TEXT, stage TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(task_id,artifact_id), UNIQUE(task_id,ordinal))")


def _insert_target(db, task_id, target, now):
    db.execute("INSERT INTO task_artifact_targets VALUES (?,?,(SELECT coalesce(max(ordinal)+1,0) FROM task_artifact_targets WHERE task_id=?),?,?,?,?)",
               (task_id, target["artifact_id"], task_id, target["kind"],
                target["initial_identity"], "planned", now))


def record(db, task_id, data, now):
    phase = data["phase"]
    if phase == "preflight":
        manifest = {k: v for k, v in data.items() if k != "targets"}
        db.execute("INSERT INTO task_artifact_mutations VALUES (?,?,?,0,0,?)",
                   (task_id, json.dumps(manifest, sort_keys=True), "preflight", now))
        for target in data["targets"]:
            _insert_target(db, task_id, target, now)
        return
    row = db.execute("SELECT stage,preflight FROM task_artifact_mutations WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise ValueError("Artifact mutation preflight missing")
    stage, manifest = row[0], json.loads(row[1])
    if phase == "recovery_scan_started":
        if stage != "preflight" or not manifest["recover_interrupted"]:
            raise ValueError("Invalid artifact recovery scan transition")
        db.execute("UPDATE task_artifact_mutations SET stage=?,updated_at=? WHERE task_id=?", ("scanning", now, task_id))
    elif phase == "recovery_target":
        if stage != "scanning" or data["target"]["kind"] != "interrupted":
            raise ValueError("Invalid artifact recovery target transition")
        _insert_target(db, task_id, data["target"], now)
    elif phase == "recovery_scan_returned":
        if stage != "scanning":
            raise ValueError("Invalid artifact recovery scan transition")
        db.execute("UPDATE task_artifact_mutations SET stage=?,scan_truncated=?,scan_failures=?,updated_at=? WHERE task_id=?",
                   ("scan_returned", int(data["truncated"]), int(data["cleanup_failures"]), now, task_id))
    elif phase == "finished":
        expected = "scan_returned" if manifest["recover_interrupted"] else "preflight"
        if stage != expected:
            raise ValueError("Invalid artifact mutation completion transition")
        db.execute("UPDATE task_artifact_mutations SET stage=?,updated_at=? WHERE task_id=?", ("finished", now, task_id))
    else:
        transitions = {"dispatch": ("planned", "dispatch_uncertain"),
                       "returned": ("dispatch_uncertain", "deletion_returned_unverified"),
                       "verified": ("deletion_returned_unverified", "absence_verified"),
                       "already_absent": ("planned", "already_absent")}
        if phase not in transitions or stage not in {"preflight", "scanning"}:
            raise ValueError("Invalid artifact target phase")
        before, after = transitions[phase]
        target = db.execute("SELECT kind,initial_identity,stage FROM task_artifact_targets WHERE task_id=? AND artifact_id=?",
                            (task_id, data["artifact_id"])).fetchone()
        if (target is None or target[2] != before
                or (target[0] == "interrupted") != (stage == "scanning")
                or (phase == "already_absent" and (target[0] != "revoke" or target[1] is not None))
                or (phase == "dispatch" and target[1] is None)):
            raise ValueError("Invalid artifact target transition")
        db.execute("UPDATE task_artifact_targets SET stage=?,updated_at=? WHERE task_id=? AND artifact_id=?",
                   (after, now, task_id, data["artifact_id"]))


def inspect(db, task_id, offset=0, limit=100):
    row = db.execute("SELECT preflight,stage,scan_truncated,scan_failures,updated_at FROM task_artifact_mutations WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        return {"state": "not_dispatched", "preflight": None, "targets": [], "retry_safe": False}
    manifest = json.loads(row[0])
    counts = {r[0]: r[1] for r in db.execute("SELECT stage,count(*) FROM task_artifact_targets WHERE task_id=? GROUP BY stage", (task_id,))}
    total = sum(counts.values())
    unresolved = total - sum(counts.get(stage, 0) for stage in RESOLVED)
    stage = row[1]
    if stage == "finished":
        state = "partial_or_uncertain" if unresolved or row[3] else "scan_incomplete" if row[2] else "targets_verified"
    elif stage == "scanning":
        state = "recovery_scan_uncertain"
    elif unresolved == total and counts.get("planned", 0) == total and stage == "preflight":
        state = "not_dispatched"
    else:
        state = "partial_or_uncertain"
    targets = [dict(r) for r in db.execute("SELECT artifact_id,kind,initial_identity,stage,updated_at FROM task_artifact_targets WHERE task_id=? ORDER BY ordinal LIMIT ? OFFSET ?", (task_id, limit, offset))]
    return {"state": state, "preflight": manifest, "stage": stage,
            "recovery_scan_truncated": bool(row[2]), "recovery_cleanup_failures": row[3], "target_counts": counts,
            "total_targets": total, "unresolved_targets": unresolved, "targets": targets,
            "target_offset": offset, "next_target_offset": offset+len(targets) if offset+len(targets) < total else None,
            "retry_safe": False, "message": "Historical evidence only; no attribution or automatic replay."}
