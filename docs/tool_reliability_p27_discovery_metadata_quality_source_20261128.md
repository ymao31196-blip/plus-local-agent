# P27 — Compact discovery metadata and provider-neutral recall (source validation)

Date: 2026-11-28

## Scope and problem

The installed runtime returned QMD ahead of Core Audit for "event query failure telemetry". QMD's generated component metadata repeated its long provider-authored usage guide, and the guide was indexed as primary evidence. Discovery summaries also duplicated generated aliases/tags/examples. This made discovery payloads unnecessarily large and could select a wrong provider. The full catalog and tool authorization remain separate from discovery.

## Source changes

- `src/capabilities/component_index.py`: bounded, deduplicated generated summaries; primary prose indexed separately from bounded later prose; fenced code and leading-pipe Markdown table rows excluded from discovery evidence. Detail-only matches are fallback when primary search has no result, rather than a boost above purpose/identity matches. Generated tags/examples/use cases are not duplicate BM25 evidence. Same-tool identity coverage, exact identifier matches, primary lexical recall in sparse domains, and shared action/object semantic features support unseen provider/tool names. "运行时" is not misclassified as the action "运行". Available and all-tool views use separate eligible corpora so disabled tools do not drive active summaries or matching. Exact unavailable labels cannot drift into unrelated results. Registry generation and paging rules retained.
- Compact expansion limits: titles 120 characters, description previews 320, generated use cases 180, generated examples 96. Description purpose 512, scan 4096. Search and expansion query limit 4096. Truncation is explicit when a preview differs; the original registry descriptor and schemas remain intact.
- `src/capabilities/skill_discovery.py`: validate query and paging before contacting a Skill provider.
- `src/capabilities/core_capabilities.py`: document preview semantics and full describe path.
- `tests/test_discovery_metadata_quality.py`: 12 new cases, including dynamic registration/replacement, disabled exact labels, guide contamination, sparse-domain recall, multilingual disambiguation, payload bounds, and pre-I/O validation.

## Evidence

Live installed-runtime reproduction: Core Audit scored 31.6917, QMD 35.6651 for "event query failure telemetry"; QMD expansion component summary serialized at roughly 3350 characters and QMD query description at 2430 characters.

Isolated source replay of the 13 actual tool ID/title/description rows from the two live groups (a sample, not a full-catalog production benchmark; not all live tags or provider configuration are reproduced):
- "event query failure telemetry": Core Audit 6.9821, QMD 0.5426.
- "query runtime events": Core Audit 34.5834, QMD 0.5426.
- "search knowledge base": QMD first.
- "retrieve documents by path": QMD first.
- "查阅运行时事件日志": Core Audit first.
- "BM25 keyword search": QMD first.
- QMD component summary 956 serialized characters; QMD query preview 106 characters. Approximately 71.5% and 95.6% lower character counts respectively compared with the live sample, not token or latency guarantees.

Final source regression: **571 passed, 1 skipped, 0 failed**, 29 modules, 127.07 seconds. Isolated temporary source configuration with existing .test-venv Python. AST parsing passed for all four affected Python files; git diff --check exited 0 for the selected paths (untracked files are not covered by git diff). Existing 10,000-tool catalog test is included. Browser extension files were not edited.

Logs:
- `.test-venv/p27-core-20261128.log`
- `.test-venv/p27-benchmark-20261128.log`
- `.test-venv/p27-static-20261128.log`

## Limits / next phase

Discovery ranking is heuristic and not invocation authority. Detail prose past the bounded scan is available only through full description; detail-only fallback is intentionally suppressed when primary results exist. The payload limits are per preview and not a strict aggregate token cap. Further semantic recall and full live catalog benchmarking remain appropriate.

During P27, an installed-runtime durable process returned exit code 1 with both stdout and stderr empty (task 063f50a0c2094c5886fe71ba60199ebd; execution request 1d5eb606fc274579bc88e3e5d7edf5a5). A separate repeat with an explicit UTF-8 file captured actual test failures and allowed diagnosis. This is an observed diagnostics failure, not a proven stream-loss root cause. Candidate P28: inspect output capture and persistence across runner/IPC/task result boundaries, nested subprocesses, UTF-8 text, cancellation/timeout/truncation, and ensure nonzero exit results have actionable diagnostic evidence without replaying uncertain mutations.

No full build, package, installation, service restart, Git commit/push/tag, or Browser Companion changes. Installed-runtime behavior is not yet changed by these source edits. Source verification only.
