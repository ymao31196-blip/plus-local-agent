# P3 Skill discovery handoff — 2026-11-24

## Implementation
- New providers/skill_metadata.py exposes bounded, versioned metadata from existing SkillManager.list_skills(), through the PLA adapter's new skill_metadata tool (public capability skill-library.metadata). Existing reviewed 0.5.0 package and independent repository unchanged. Manifest now allows 18 managed tools.
- Metadata is generated from current enabled source and individual Skill states; no per-Skill RPC or SKILL.md read; each call returns a fresh read-only snapshot with content-derived revision, source-qualified refs, bounded descriptions/tags, and pagination. No stale cache is returned after an error.
- New src/capabilities/skill_discovery.py wraps ComponentIndex discovery. Nonempty task search performs one optional bounded metadata RPC (8 results, 8s timeout); matching Skills can promote skill-library.library even if static aliases miss. Empty component browse does not fetch Skills until expansion. Skill expansion returns first 20 metadata rows; metadata endpoint provides independent pagination/revision. Other component expansions do not call the Skill provider.
- Component search carries independent skill_discovery status/revision. expected_skill_revision rejects stale search continuation. Skill descriptions are advisory external data; full content is loaded by explicit existing skill-library.load with source-qualified ref, subject to existing permission and lifecycle checks. No script execution or permissions added.
- Old providers without metadata endpoint and unavailable providers degrade gracefully; no new top-level MCP tools. Current installed PLA-test is unchanged. No desktop UI changes.

## Tests
- 7 new metadata/index tests and 2 optional real stdio lifecycle tests (both short-lived and persistent transport), using isolated temporary source and state; all passed.
- Final regression: 108 passed in 54.44s across 12 modules, including P1/P2, broker, hotplug, public install, bundled Skill packaging contracts, tool schema and routing audit.
- Actual local provider smoke: 18 managed tools; novel Raman spectroscopy Skill discovered without static aliases, body absent in search, explicit load works, individual disable hides metadata and denies load, enable restores, source disable hides metadata. No change to user's actual Skill sources.
- Full repo suite and packaged MCP acceptance not yet run. Production latency and actual fresh-conversation routing must be measured; optional metadata RPC can add discovery latency.

## P4 handoff
Expose the stable top-level search/describe/invoke route; route search and component expansion to the P1–P3 handlers, preserve compatibility/diagnosis/artifact ResourceLinks as appropriate. Retain independent Skill catalog revision and load semantics. Check all native aliases and CHAGENT/routing guidance for retired top-level names; align actual exposed surface, packaging acceptance, docs, and client tests. Do not change independent Skill Library wheel or private source data. Run full regression in isolated environment, then build and obtain fresh ChatGPT tool list after reconnect for P5. No release/push/reconnect during P3.
