"""Durable release phases: evidence, never authorization or replay."""
from __future__ import annotations

import json

PHASES = ("preflight", "dispatch", "command_returned", "verified")


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS task_git_release_phases (task_id TEXT NOT NULL, phase TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(task_id,phase))")


def record(db, task_id, data, now):
    phase = data["phase"]
    rows = db.execute("SELECT phase FROM task_git_release_phases WHERE task_id=?", (task_id,)).fetchall()
    previous = {row[0] for row in rows}
    if phase not in PHASES or previous != set(PHASES[:PHASES.index(phase)]):
        raise ValueError("Invalid release phase transition")
    db.execute("INSERT INTO task_git_release_phases VALUES (?,?,?,?)",
               (task_id, phase, now, json.dumps(data, sort_keys=True)))


def inspect(db, task_id):
    rows = db.execute("SELECT phase,created_at,data FROM task_git_release_phases WHERE task_id=?", (task_id,)).fetchall()
    phases = {row[0]: {**json.loads(row[2]), "recorded_at": row[1]} for row in rows}
    outcome = ("refs_verified" if "verified" in phases else
               "command_returned_unverified" if "command_returned" in phases else
               "dispatch_uncertain" if "dispatch" in phases else "not_dispatched")
    return {"state": outcome, "phases": [phases[p] for p in PHASES if p in phases],
            "retry_safe": False, "message": "Historical evidence only; a failed receipt does not prove refs were unchanged. Do not replay."}
