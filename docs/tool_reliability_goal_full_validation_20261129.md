# Goal — Complete source-suite verification and repair

Date: 2026-11-29. Repository: `D:\AI_Tools\plus-local-agent`; base HEAD `a5c70a6`. This closes the user-requested whole-source-suite verification/repair Goal, not a claim of production deployment acceptance.

## Results and evidence

The project-root `pytest.ini` selects `tests`. All 165 `test_*.py` source files were considered (164 collected test modules); no `-k`, module selector, other exclusion or altered skip condition was used for either full run.

| Run | Collected cases | Passed | Failed | Skipped | Passed subtests | Exit | Duration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Initial full | 2355 | 2348 | 3 | 4 | 5 | 1 | 807.30 s |
| Final full | 2356 | 2352 | 0 | 4 | 5 | 0 | 818.82 s |

Commands from the project root:

```powershell
& .\.test-venv\Scripts\python.exe -m pytest -q -ra --tb=short --junitxml=.test-venv/goal-full-1.xml
& .\.test-venv\Scripts\python.exe -m pytest -q -ra --tb=short --junitxml=.test-venv/goal-full-2.xml
```

Raw logs: `.test-venv/goal-full-1.log`, `.test-venv/goal-full-2.log`; corresponding XML above. XML test identities were compared: zero original test cases removed, exactly one real subprocess regression added (`tests.test_execution_runner_runtime::test_desktop_owned_runner_pid_including_windows_venv_redirector`). All 180 dedicated P31–P38 cases passed in the final run, without skips. 448 repository source/test/config inputs fingerprinted at the start and end of the final run: zero changes. All 346 Python inputs AST-parsed; scoped tracked diff whitespace check returned 0 with existing CRLF handling. These checks do not claim coverage of separately developed Browser Companion tests.

## P37/P38 reliability work

See `tool_reliability_p37_p38_publication_maintenance_source_20261129.md` for the implementation, targeted logs and safety boundaries. P37 adds independently admitted file-publication receipts and read-only probes, including atomic fail-if-exists on newly admitted destinations, byte/identity verification and write-only output locator handling. P38 adds independent Git index refresh and QMD maintenance receipts, read-only probes, shadow Git tree verification and safe lock ownership. Crash fixtures verify observation without replay. Dynamic Core capability inventory is 69; the remaining independent non-read adapters have explicit receipt admission, while five transaction entry points retain their existing transaction identity.

## Initial failures and repairs

1. `tests/test_desktop_agent_pet.py::test_pet_starts_when_runtime_ready_and_stops_on_runtime_stop` — the old fake subprocess fixture did not simulate the now-required Execution Runner readiness handshake; it timed out after 10 seconds.
2. `tests/test_desktop_agent_pet.py::test_invalid_pet_preference_does_not_break_runtime_start` — same obsolete fixture; cleanup then encountered a dummy process without `kill`. Stub the independent Runner boundary in the two pet-focused unit tests (also suppress the unused lifecycle supervisor in the test that does not stop a real runtime). Existing pet lifecycle, repeated-start and invalid-configuration assertions remain intact.
3. `tests/test_desktop_component_management.py::test_real_mcp_plugin_import_enable_reload_disable_without_runtime_restart` — actual Windows source-mode venv redirector PID differs from base Python Runner PID. Confirmed by real isolated subprocess and the Runner's ready-state identity. `src/execution/runner_process_identity.py` and `src/desktop_runtime/manager.py` now retain direct-PID validation for normal/frozen launches and admit a venv redirector's actual interpreter only in non-frozen Windows venv mode. Exact launcher and child executable images, creation-time identity, immediate parent relationship, live process and repeated OS identity checks must all match. Authenticated Runner ping and its identity verification remain required. No general ancestor/foreign process acceptance or arbitrary PID termination. The actual hotplug integration test is unchanged.

After repair, the three failed tests and new real child identity test passed together (4 passed in 23.00 s). The additional same-interpreter, different-parent rejection was added and the expanded test passed (1 passed in 3.35 s). Final whole-suite run included every original test and this added regression. New test verifies correct spawned interpreter, rejects unrelated/foreign processes, fabricated/missing identity, invalid PID type and exited process; cleanup owns only the test child trees.

## Remaining skips, scope and operational boundaries

The same four tests were conditionally skipped in both runs because this Windows test environment cannot create symbolic links:

- `tests/test_agent_guide.py::test_unsafe_symlink_rejected`
- `tests/test_desktop_routing_guide.py::test_routing_editor_rejects_symlink_and_bad_args`
- `tests/test_file_operations.py::test_reject_symlink_in_directory_before_copy`
- `tests/test_workspace_index.py::test_symlink_inside_workspace_denied`

No OS permission changes, administrator elevation or skip/assertion weakening were used. These four tests still require a symlink-capable Windows environment to execute. The separate Browser Companion WIP under `browser_extension/` was not modified or included in the project-root `tests` suite. Real external network/download, actual QMD engine, real WPS/third-party UI, installed runtime, actual ChatGPT Tunnel and production packaging/deployment acceptance are not certified by these source tests. No production runtime restart, build/install, real-user artifact/workspace mutations, Git commit or push was performed. Git changes remain in the working tree at the above base HEAD; `.test-venv/` contains local test evidence and must not be committed with the source.

**Acceptance:** complete collected project source-suite regression: PASS (0 failed, 4 environmental skips); all observed initial failures repaired and verified. Production and separate integration surfaces remain explicitly outside this source-only acceptance.
