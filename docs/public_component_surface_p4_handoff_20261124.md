# P4 public MCP surface handoff — 2026-11-24

## Scope
Component-first public interface is implemented in the development checkout. Installed PLA-test runtime, user configuration, Tunnel, credentials and Skill source data were not changed. No build, install, restart, reconnect, commit or push in this stage.

## Public interface
Exactly ten source-declared MCP tools: capability_search, component_expand, capability_describe, capability_invoke, provider_doctor, diagnose_client, export_artifact, export_artifact_chunks, task_result, cancel_task. Former 25 source declarations reduced by 60%; previous installed ChatGPT-visible list was 23. Native wrappers remain internal Python functions; all migrated capabilities remain registered. No full-catalog top-level tool. Complete catalog remains runtime.capability_catalog for explicit management; desktop details uses that path. Web API local action allowlists/contracts unchanged.
- capability_search now returns component summaries and matched enabled Skill metadata, uses revision-aware paging and optional hot CHAGENT provider hints (no flat tool suggestions).
- component_expand returns summaries; exact schema and invocation separate. Task polling/cancellation and typed ResourceLinks remain native.
- CHAGENT default and README updated; existing private user override untouched. No need to overwrite a valid user override; adjust it manually if outdated.
- Desktop and Agent Pet projection now retains migrated runtime action events and sanitized executable basename for runtime.run_process. Original privacy, program/path allowlists and steering preserved.
- Updated source/stdio/HTTP tests, fake model E2E, desktop catalog details, frozen packaging MCP verification script and source structure contract. QMD unit tests now mock optional engine lookup where executor already mocked; production optional engine checks unchanged. Fixed stale release-doc assertion (published v1.3.0, historical v1.2.0 evidence unchanged).

## Verification
Existing complete Python 3.11 developer environment C:\Users\<user>\miniconda3\envs\plus-local-agent\python.exe used with isolated state and stripped inherited desktop env. Three disjoint groups covered 126 test modules, 1309 collected cases: group 0..42: 386 passed, 1 skipped; group 42..84: 569 passed, 2 skipped, 2 failed; group 84..126: 344 passed, 1 skipped, 4 failed, 5 subtests passed. Six initial failures were test contract updates: old git_status recommendation, stale release-doc v1.2 reference, package module list, 3 optional QMD engine fixture omissions. All six subsequently passed in targeted regressions (103 passed/2 skipped and 12 passed). Thus 1305 cases passed across initial and repair runs, 4 skipped, no remaining known failing cases; not a single fresh full-suite run after the test fixes. Real stdio/HTTP exact 10-tool checks, fake model read-test-edit-test chain, ResourceLink contract, process activity projection all passed. Python AST/JS node syntax passed; git diff --check passes with CRLF-aware whitespace config (Windows line endings).
- Packaged acceptance script migrated to new surface but actual frozen build/installer acceptance still pending.
- Actual ChatGPT autonomous selection, live Skill matching, latency and context cost still pending P5.

## Build and next stage
Run from development checkout in PowerShell:
Set-Location "D:\AI_Tools\plus-local-agent"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\desktop\packaging\build.ps1" -Python "C:\Users\<user>\miniconda3\envs\plus-local-agent\python.exe"
Do not use -SkipRuntime or -SkipAcceptance. Stop active work, install local candidate and start runtime, then refresh ChatGPT MCP connection once. Keep previous installer for rollback. No release publication until real P5 acceptance; installed connector currently still advertises old tools. Version remains 1.3.0 until release decision.
