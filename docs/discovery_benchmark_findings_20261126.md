# PLA Discovery Benchmark — P0 Findings

Date: 2026-11-26

## Scope

P0 established a 100-query, relevance-labelled benchmark and captured the installed PLA Desktop discovery output. The run used read-only component search and Skill search. No business capability was executed.

## Main measurements

- Component discovery: Precision@1 76.5%, Recall@1 65.8%, Recall@3 81.6%, MRR@5 0.810.
- Skill metadata discovery: Precision@1 69.6%, Recall@1 61.5%, Recall@3 73.1%, MRR@5 0.717.
- Multi-intent component coverage@5: 56.3% across 16 multi-label queries.
- Negative component query false-positive rate: 50% (1 of 2); the false positive was an RRF explanation request that explicitly said no local search was needed, but contained negated file-search terms.
- Negative Skill query false-positive rate: 15.6% (12 of 77).

Precision@5 is low partly because the current benchmark often has one or two relevant components while search returns five candidates. Top-1 precision and top-3 recall are more useful initial indicators.

## Findings that affect the architecture

### 1. Candidate quality saturates at top-3

Under the current relevance labels, top-3 and top-5/top-10 have identical component and Skill recall. The extra candidates do not recover additional expected labels. This suggests that ranking precision and candidate filtering deserve attention before increasing top-K.

This is not yet a reason to change the public default: some borderline labels need adjudication.

### 2. Skill metadata discovery is weaker than direct Skill search

Six cases were probed through both `capability_search` metadata and `skill-library.find`.

- Metadata returned no Skill for five queries.
- Direct `skill-library.find` returned a relevant Skill for all five.
- One further query returned `humanize-writing` through metadata; direct find also returned it, but did not return the benchmark's initially expected `academic-writing`, indicating a relevance-label issue.

Examples include academic writing, reference formatting, document image retrieval, and Skill-authoring review.

The installed runtime returned no `skill_discovery.fallback` pointer in the empty-metadata cases. The development checkout contains fallback logic in `src/capabilities/skill_discovery.py`, so installed/runtime source alignment should be checked before relying on that code path.

### 3. Negation is not understood by alias matching

The request “请解释RRF是什么，不需要搜索文件或运行本地工具” returned `core.files`. The query contains file-search terms, but they are explicitly negated. Current alias matching does not model negation or task intent.

### 4. Several natural task descriptions miss their component

Examples from the current baseline:

- English academic prose requests may find a Skill but no Word component.
- English PDF figure extraction using plural “PDFs” can miss the PDF visual-assets component.
- “在指定Conda环境中运行pytest” misses the process component.
- “搜索最新的BGE-M3资料” misses Browser.
- Natural-language software migration requests can miss the migration component.
- MCP ResourceLink export can return local files but miss the Artifacts component.
- README formula editing can retrieve Excel due the generic “公式” alias.
- File operations mentioning “桌面目录” can also retrieve Desktop UI.

These are useful examples for the BM25/semantic stage and for negative examples in Component Manifest metadata.

### 5. Some labels need review before the benchmark becomes a release gate

The current set deliberately measures real task wording, but a few expected labels are ambiguous because they do not explicitly state whether a local file is involved or which application should own the operation. Examples include inline thesis rewriting, generic data analysis, and chart generation.

Do not tune the search engine to maximize the current raw precision number until these labels are reviewed. Preserve the initial v1 dataset and baseline as an immutable reference; use a versioned v1.1 or v2 for any adjudicated labels.

## P1 implementation status

### 1. Discovery Manifest migration

- Added schema v1 and 13 provider-scoped JSON manifests.
- Migrated 27 curated logical component definitions out of the Python GROUPS table.
- Added strict validation for provider IDs, component IDs, schema versions, prefixes, defaults, array bounds, unknown fields and symlinks.
- Invalid optional manifests are ignored and their Provider remains discoverable through a generated .other component.
- Added a normalized, field-separated search document for each populated component.

### 2. Automatic Provider discovery

A Provider without a curated manifest is grouped automatically from its registered capability titles, descriptions and tags. A partial manifest also leaves unmatched capabilities in a generated .other group.

The installed catalog snapshot contained 30 logical components and 476 capabilities. Reconstructed source-index membership matched all 30 component groups and all 476 capability assignments exactly.

### 3. BM25 retrieval

The component index now uses field-weighted BM25 with Chinese character bigrams, English tokenization, configurable k1/b parameters, a minimum candidate score and a secondary exact-alias boost. Search responses expose retrieval_method, bm25_score and matched_fields for inspection.

Intent filters keep text-only transformations and explicit no-local-tool informational requests out of the local component lane. A negative desktop-UI instruction suppresses computer.desktop without suppressing file operations.

### 4. Skill lane

Skill results remain independent of component slots. The existing metadata-unavailable/no-match fallback pointer to skill-library.find is preserved. The direct find endpoint was probed separately with include_best_content=false and returned relevant Skills for the metadata-miss examples. No automatic Skill content loading was introduced.

### 5. Benchmark replay

The source ComponentIndex was replayed against the 100-query v1 dataset using a synthetic registry reconstructed from the installed capability metadata snapshot.

- Recall@1: 78.9% (P0: 65.8%)
- Recall@3: 96.5% (P0: 81.6%)
- Recall@5: 100.0% (P0: 81.6%)
- Precision@1 on positive queries: 91.8% (P0: 76.5%)
- Precision@5 on positive queries: 23.3% (P0: 19.0%)
- MRR@5: 0.955 (P0: 0.810)
- Multi-intent exact coverage@5: 100.0% (P0: 56.3%)
- Negative-query false-positive rate: 0/2 (P0: 1/2)

The negative set has only two cases, so its zero false-positive result is not a production guarantee. Benchmark labels also need review for a few multi-application and document-extraction cases.

### 6. Verification

- 30/30 logical component groups matched the installed snapshot.
- 476/476 capability memberships matched the installed snapshot.
- 100/100 old alias-search query rankings, scores and match terms matched before enabling BM25.
- 76 focused discovery, manifest, Skill, public component-surface and core capability tests passed.
- The complete repository suite passed: 1,342 passed, 4 skipped and 5 subtests passed in 180.12 seconds. Tests ran in an isolated Python 3.11.16 `.test-venv` with Desktop runtime and machine-specific AGENT paths redirected to test state. An initial run without environment isolation produced 44 environment-dependent failures; the isolated rerun passed without source changes.

### 7. Component-internal query retrieval

- Added an optional query to `core.component_expand` and the public `component_expand` tool.
- Query-aware expansion uses field-weighted BM25 over capability ID, title, remote name, tags and description, with a minimum relevance threshold.
- Results expose matched terms, matched fields and relevance scores. Filtering occurs before pagination, and stale registry revisions remain rejected.
- Empty-query expansion preserves the existing browse order, result shape and pagination behavior.
- Skill component expansion forwards the query to the independent Skill metadata lane; Skill content is not loaded automatically.
- Syntax compilation, ranking, filtering, pagination, stale-revision rejection, broker schema propagation and Skill query forwarding passed.
- Replayed all 100 benchmark queries against the source ComponentIndex and the captured installed catalog (16 Providers, 476 capabilities, 30 logical groups). Recall@1/3/5 was 78.9%/96.5%/100.0%; positive-query Precision@1 was 91.8%; MRR@5 was 0.955; multi-intent exact coverage@5 was 100%; neither of the two negative cases returned a component. All 100 expected component sets were recovered by top-5.
- Measured the installed component-size distribution across 30 groups (minimum 1, median 9, maximum 85 tools). Across 1,500 warm query expansions, latency was P50 1.780 ms, P95 5.299 ms and P99 6.623 ms. The slowest measured group was `office.ppt-content` (73 tools; P95 7.146 ms); `office.excel` contained the most tools (85; P95 5.669 ms).
- A 50-sample cold manifest/catalog rebuild plus first search measured P50 30.251 ms, P95 39.190 ms and P99 40.431 ms.
- A separate synthetic 476-capability single-component stress check (250 measured iterations after warmup) returned 28 matches with P50 12.702 ms, P95 14.873 ms and P99 22.228 ms. This remains a deliberately concentrated stress case, not the installed component-size distribution.

## P1 remaining work

1. Rebuild the Desktop package and verify that all Discovery Manifests are present in the frozen resources.
2. Verify the packaged `component_expand` schema exposes `query`, then run real ChatGPT/PLA E2E for component search → query-filtered expansion → describe → invoke, plus empty-query browse compatibility and Skill discovery.
3. Expand and adjudicate the benchmark, especially negative/no-local cases and multi-application tasks. The current two negative cases are insufficient to establish a production false-positive rate.

## Artifacts

- discovery_manifests/*.json
- docs/discovery_manifest_schema_v1.md
- docs/discovery_benchmark_v1.json
- docs/discovery_baseline_20261126.json
- docs/discovery_baseline_20261126_batch_01.json through _batch_10.json
- docs/installed_component_membership_batch_01.json through _batch_06.json
- docs/installed_component_tags_batch_01.json and _batch_02.json
- docs/discovery_benchmark_report_20261126.md
- docs/discovery_benchmark_findings_20261126.md
- docs/discovery_bm25_baseline_20261126.json
- docs/discovery_bm25_report_20261126.md
- docs/discovery_ranking_metrics_20261126.json
- docs/discovery_skill_fallback_probe_20261126.json

## Repository safety

The development checkout had 51 pre-existing modified or untracked files before P0. Those changes were preserved. P1 adds the Discovery Manifest directory, the manifest loader and BM25 index, Desktop resource-path wiring, packaging copy logic, focused tests and documentation. No commit, push, rebuild, install or runtime restart has been performed. The installed Desktop runtime therefore remains on the P0 version until a separate packaging and E2E acceptance step.
