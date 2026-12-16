# P1 component-level discovery handoff — 2026-11-24

## Scope
Implemented in the development checkout, not deployed to the installed PLA-test runtime. No MCP top-level tool schema changes, rebuild, restart, reconnect, commit or push.

## Implementation
- src/capabilities/component_index.py: logical component descriptors, deterministic domain aliases, disjoint grouping over existing Capability IDs, bounded search and unfiltered component expansion. Search/expansion use revision-aware pagination. Unknown providers have discoverable fallback groups.
- src/capabilities/capability_registry.py: synchronized registry reads/writes, monotonically increasing revision, atomic snapshot with revision. Component index refreshes only when registry revision changes.
- src/capabilities/core_capabilities.py: read-only core.component_search and core.component_expand via existing capability broker, preserving physical provider lifecycle and original Capability IDs.
- tests/test_component_index.py: multilingual recall, cross-component discovery, exact partition, state changes, unknown provider discovery, stale pagination, 10,000-tool synthetic registry and broker smoke.

## Verification
- Isolated pytest without server conftest, Python 3.13 with -E: 26 passed, 1 deselected (15 new index tests + 11 existing registry tests).
- Broker integration independently exercised in existing desktop build Python 3.11 venv: PASS, including search, expand, original search and describe.
- Live Office catalog IDs replayed into new index: 260 tools, exactly once each; Excel 85, PPT content/design 73, PPT management 48, Word 33, shared 19, PDF assets 2. Excel-to-PPT query returns both spreadsheet and presentation groups.
- Synthetic test: 100 providers x 100 tools; bounded first-stage results, full group expansion via pagination, revision invalidation, no rebuild per repeated search.
- Full repository pytest not run: conda environment lacks runtime MCP dependencies; existing desktop build venv lacks pytest. The isolated index regression does not substitute for the entire suite. Retest in complete development environment before public interface switch.
- Production runner stdin has encoding/size limits; replay used compact real capability IDs, not full live schemas.

## P2 handoff
Add adapters for native tools not currently mirrored in Capability Registry. Preserve native security, audit, task persistence/cancellation and artifact ResourceLink contracts. Assign adapters to logical domains, update steering mappings, test policy parity and avoid changing the public MCP interface until P4. Skill metadata catalog integration remains P3. No live ChatGPT routing accuracy claim yet.
