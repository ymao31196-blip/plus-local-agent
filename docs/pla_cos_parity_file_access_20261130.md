# CoS parity — bounded file inspection (source stage)

The project AppContainer stage has already been accepted against the installed
Desktop. Resume general execution parity without importing CoS's Runtime or
increasing PLA's ten top-level MCP tools.

## Reference and implementation

- Read-only reference: `chat-on-steroids-reference/src/main/mcp/tools-core.ts`
  (`hasGlob`, `expandGlob`, `splitLineRange`, `readOne`) and `src/main/fsops.ts`
  (BOM-aware UTF-16, binary detection, `statInfo`). CoS combines file discovery
  and inspection within its read operation. PLA previously required explicit
  paths and treated any non-UTF-8 file as metadata-only.
- Extend the existing `core.read_paths` capability, not a new file backend.
  Explicit path strings/objects and line ranges remain compatible. An explicit
  `{"glob":"src/**/*.py","start_line":1,"end_line":40}` object expands and
  reads matched files in a single routed invocation. `glob_expansions` reports
  match count, truncation and reason. Later explicit paths retain a result slot.
- With `metadata_only=true`, stream exact raw file SHA-256 and size without
  decoding or returning binary payloads. This also works for files larger than
  the normal 8 MiB source-text cap, subject to the shared 64 MiB input budget.
- Decode only UTF-8 and BOM-marked UTF-16 LE/BE. Preserve UTF-8 BOM and original
  line endings in unnumbered output; UTF-16 is inspection-only with
  `utf8_edit_compatible=false`. Existing UTF-8 mutation semantics are unchanged.
- Each traversed entry is checked by the existing named-root policy. Recursive
  glob traversal skips links/reparse points, protected paths and generated
  directories by default; `include_generated=true` cannot override root policy.
  Absolute and traversal glob patterns are rejected. No shell is executed.

## Limits and verification

At most 32 resolved result slots, 4,096 glob entries, 32 levels, a 15-second
cooperative scan deadline, 64 MiB aggregate source/hash reads, 256 KiB per-file
and 512 KiB aggregate returned text. Inaccessible scope and truncated coverage
are reported separately from a genuine no-match. Read-time size and mtime
checks detect ordinary concurrent file mutations; these checks are not an
OS-level file lock or a guarantee against adversarial concurrent replacement.
Large files exceeding the hash budget receive metadata without a digest.
Images, GBK/legacy encodings, arbitrary binary transfer, and general code-mode
orchestration are not implemented by this change.

Source verification on Windows: 135 passed, 2 skipped in the initial related
regression after correcting the Windows newline test fixture. After tightening
directory revalidation and exact aggregate hash budgeting, the affected
batch-read, core, discovery and release-contract suite returned 69 passed,
1 skipped; the symbolic-link test required an unavailable Windows privilege,
but the real directory-junction non-traversal test passed. Changed Python
sources and the frozen acceptance script passed py_compile.

The frozen acceptance script now exercises the actual routed glob/UTF-16/hash
contract when the next candidate is built. No Runtime rebuild, installer build,
installation, permission change or Git write was performed for this stage.

## Remaining general-execution parity

The CoS reference `src/main/mcp/code-mode-runtime.ts` and `code-mode-worker.ts`
compose tool calls in an isolated JavaScript worker. The next PLA stage should
reduce cross-capability orchestration round trips by extending the existing
Capability Broker and task path, with bounded result references and policy
checks on each actual invocation. Preserve professional components and
individual approval/transaction semantics; do not introduce an unrestricted
evaluation path or duplicate task store. CoS image and more permissive
encoding/editing support deserve separate compatibility work. The previously
observed default private-workspace sandbox rejection is a separate directory
planning issue, not a reason to relax the AppContainer boundary.
