# P25 — Global tool-call reliability audit and discovery/edit recovery

Date: 2026-11-28
Scope: read existing installed-runtime telemetry, change source only, run isolated source tests. No Desktop/package rebuild, live provider stop/reload, Browser Companion edit, Git push/tag, or production deployment.

## Observed telemetry
Queried the append-only event API after sequence 480000 for capability.failed, capability.policy_denied and capability.gate_denied. 142 terminal failure/denial events, from 2026-11-26T19:03:38Z to 2026-11-27T15:41:31Z (last sequence 507170).
- validation_error 52; process_exit 49; provider_error 17; policy_denied 12; timeout 4; missing_resource 3; execution_error 3; dependency_error 1; cancelled 1.
- All 31 core.component_expand failures had message_length=61 and SHA-256 29d77084c38362b2ad0e5283db57b72d8c6f3a544847ee4ba48b54428042328c, exactly matching the source error "Component registry changed; repeat discovery before expanding". They occurred between 12:05:09Z and 12:05:35Z on Nov 27. The hashed logs do not disclose exactly which revision or component IDs triggered each conflict. The failure mechanism was independently reproduced in the source registry/index test.
- core.apply_changeset 8 failures (4 previously generic provider errors, 2 text_not_found, 1 hash_conflict, 1 text_match_count). core.apply_patch 2 validation failures including one hash_conflict. Latest failures after P19 re-acceptance included text_not_found and text_match_count. Exact-match/sha guards are intentional; avoid automatic fuzzy edits. 
- core.artifact_materialize 6 hash conflicts and 1 execution_error; historical Office errors include known pre-P19 acceptance issues. Process nonzero exits may reflect test/command behavior, not PLA defects. Recorded failure count is not a global tool-failure rate.
- Installed routing audit: 476 registered capabilities, 16 providers, six executable/catalog rules aligned, no missing route target, 10 detected overlap candidates (7 covered, 3 reviewed parallel, 0 uncovered). This is conservative metadata/routing coverage, not live execution of every tool.

## Source changes
1. CapabilityRegistry.register_provider no longer increments revision for an identical catalog with unchanged availability; full canonical JSON descriptor comparison includes routing, risk, schemas and default materialization (boolean vs numeric schema values remain distinct).
2. ComponentIndex.expand safely rebases offset=0 exact component expansion onto current registry revision when it remains available (or include_unavailable was explicitly requested), returning revision_rebased and requested_registry_revision. Missing/disabled targets are not revived; stale nonzero-offset continuation is still rejected. Public and core discovery descriptions explain new behavior.
3. New fixed failure_detail categories discovery_revision_conflict and skill_catalog_revision_conflict. No raw private arguments or error text added to telemetry.
4. core.read_text: optional line_numbers=false returns exact decoded source slice, preserving original newline characters and UTF-8 BOM; the raw whole-file hash and truncation marker remain. Default numbered presentation is compatible. The same schema applies to internal action execution; mutation descriptors recommend raw source and fresh SHA-256.
5. Structured edits identify 1-based failing edit. Changeset reports failed_edit_index, matches_found and expected_matches along with failing path/phase. Single patch errors identify edit index. All hash/unique-match/transaction preflight/rollback protections remain unchanged. No fuzzy matching or unsafe replay.
6. Audited provider queue vs indeterminate transport outcomes: already distinguish request not submitted from unknown terminal outcome and prohibit automatic replay after uncertain submission. No change to safety policy.

## Source validation
- First discovery/registry/route regression: 148 passed in 20.46s across 10 modules.
- Exact-edit targeted regression: 8 passed in 3.97s.
- Combined regression: 20 modules, 384 passed, 1 skipped in 123.44s, exit 0. The skipped test was independently rerun with -rs: tests/test_agent_guide.py::test_unsafe_symlink_rejected, "Symlinks unavailable". No failed cases.
- 22 new cases: 14 discovery revision and telemetry; 8 raw read/exact edit recovery.
- AST for all 11 changed/new Python files passed; tracked git diff --check exit 0 (existing line-ending conversion notices only).
- Test runs used .test-venv source interpreter, isolated temporary workspace/data/database paths and disabled external-provider/observer startup. No installed runtime deployment; generic agent tests use synthetic fixtures/source process.

Modules: test_discovery_revision_reliability, test_capability_registry, test_component_index, test_skill_discovery, test_failure_diagnostics, test_mcp_client_manager, test_public_component_surface, test_tool_schema, test_declared_routing, test_routing_audit, test_exact_edit_recovery, test_changeset, test_foundation_tools, test_capability_broker, test_event_runtime, test_agent_guide, test_generic_agent_e2e, test_semantic_execution_policy, test_artifact_bridge, test_artifact_governance_tools.

## Boundaries and next step
- The repair specifically handles registry revision churn on initial component expansion. True pagination conflicts and Skill metadata revisions still require rediscovery; manifest-only group changes under the same registry revision are a separate consistency question.
- A source review also identifies an additional candidate check: descriptor/authorization freshness if a provider is rediscovered between broker preflight and acquiring its invocation lock. Verify with synthetic concurrency tests before changing the dispatch contract.
- Raw reads reduce copy/paste mismatches but do not eliminate wrong source selection, concurrent edits or intentional guard failures. They cannot bypass truncation or hash conflicts.
- No claim of reduced installed-runtime failure rate until rebuilt and representative real calls verified. Next: narrowly audit dispatch-time contract freshness and manifest-only pagination consistency, then prepare a consolidated source acceptance and manual build/E2E plan subject to user authorization.
