# Tool reliability P3 — installed runtime acceptance (2026-11-27)

## Scope and deployment identity
- Installed Desktop runtime: `D:\PLA Desktop\resources\runtime\pla-runtime.exe`; Runner PID 8904, instance `e7e7c4730b3c4d6c8d8dcfa6618d81c0`.
- At first check HTTP PID 21292, port 18766, Tunnel health port 18082 healthy, broker PID 15172 ready.
- Registry revision 16: 476/476 advertised capabilities discovered in 30 components, 16 provider IDs including internal providers; routing audit healthy with 0 uncovered.
- All 952 installed input/output JSON schemas individually passed Draft 2020-12 check_schema (6 batches: 146+184+204+202+186+30).
- 13/13 external provider lifecycle states ready at start and after deliberate failures, consecutive failures 0 and no provider error type.
- No reinstall, restart, permission change, service/tunnel modification, Git commit/push or business-file modifications. Only synthetic fixtures under `.test-venv/_p3_acceptance_20261127` and this documentation; reused P2 synthetic PPTX.

## Installed execution evidence
| Probe | Actual result |
| --- | --- |
| apply_changeset structured edits | completed, 2/2 applied |
| apply_patch, Chinese replacement | completed, correct SHA-256 |
| Byte-level verification | CRLF retained in a.txt, LF in b.txt, UTF-8 intact |
| Wrong second-file hash | error at preflight, FileChangedSinceRead, 0/2 applied; both hashes unchanged |
| Invalid patch argument envelope | INVALID_ARGUMENT; preflight capability.failed logged |
| Search fallback (rg absent), default / opt-in / explicit generated directory | 2 / 3 / 1 matches; default excluded one generated directory |
| Search 1,050,014-byte single-line synthetic file | partial, truncated=true, file_limit, line_size_limit; audit failure_detail=search_budget |
| Production runner Python empty argv element | repr=[''], returncode 0 |
| Intentional exit 7 and timeout | returncode=7 and timeout=true, respectively; audit categories process_exit and timeout |
| Runner result lookup for exit 7 | result completed/returncode 7; lookup itself logged succeeded |
| PowerShell Get-Content -Raw large fixture | completed, returncode 0, data_truncated=true, stdout_truncated=true, original length 21018 |
| Background task exit 7 | failed, ProcessExitError; task_result itself succeeded |
| Running task cancellation | running -> cancel_requested -> cancelled with acknowledged cancellation; task_result succeeded |
| Office PPTX inspection (known one-slide P2 fixture) | completed, 1 slide, correct preview |
| Office PPTX inspection on TXT | remote status failed, is_error=true, protocol-error text retained; provider_error audit; Office provider remains ready |
| Computer status | ready, winapp CLI 0.5.0 (expected 0.5.0) |
| Windows management memory read | returned memory information |
| Skill library sources | returned sources and cached skill counts |
| QMD native index status | returned empty index (0 documents), not a failed call |

## Audit evidence / open findings
- Deliberate validation and execution controls: 498061 timeout; 498069 process_exit (7); 498072 validation_error/preflight; 498076 validation_error/hash_conflict; 498132 Office provider_error; 498334 execution_error/search_budget (partial, explicitly bounded fixture).
- Runner result succeeded at 498136; task_result queries succeeded at 498153/498162/498166, cancel request succeeded at 498157.
- Office unified status: degraded, WPS discovery is OK; enhancement discovery is OK but `artifact_build_overlay` unavailable. Source `providers/office_server.py` lines 114–120 deliberately hides this adapter on Desktop when `@oai/artifact-tool/package.json` absent. It is not one of the 476 registered capabilities; status query itself succeeded (498288). Keep dependency gap visible; do not advertise broken tool or install dependency without authorization.
- **New diagnostic issue:** `software-migration.elevation_broker_status` correctly returned `status=not_ready,state=missing` (no elevation broker running), but the read-only status query was recorded as `capability.failed`, `failure_class=dependency_error`, sequence 498268. The observed resource state and tool invocation outcome should be separated; verify P4 observation exemption and tests, keeping actual dependency-dependent action failures visible. Do not start/enable elevation broker merely to make status green.
- QMD own index empty, not a missing project index or provider failure. No provider degradation from deliberate failures.
- Not an end-to-end execution certificate for all 476 tools: catalog and schema covered all, actual probes selected high-risk core lifecycle/invocation paths and safe provider reads. Historical baseline had 330 tools without visible call history (225 Office). Remains to create isolated representative fixtures and risk-ranked tool-by-tool coverage; privileged/external/destructive operations need suitable test authorization/environment.

## Suggested P4
1. Fix observation-versus-dependency error classification for software-migration elevation broker query, inventory other read-only status calls and add targeted regression tests without watering down true action errors.
2. Inventory optional missing adapter dependencies and do not conflate them with Provider transport health.
3. Build a per-tool executable smoke matrix for unexercised capabilities: start Office read-only/fixture transformations, then other reversible local actions and explicit guarded actions; keep no-op/skip reason and test evidence.
4. Compare expected vs unexpected failures over a real usage window; do not report a rate reduction before comparable samples.

P3 verdict: deployment and principal regression gates passed; complete action-level coverage and the newly identified status-event classification remain open.
