# CoS general execution parity — composition, toolchain, file compatibility

## Scope

This candidate extends PLA's existing Capability Broker, Execution Runner,
TaskStore and registered components. It does not add a public top-level MCP
tool or embed CoS's Runtime. The existing ten-tool surface is retained.

### Capability composition

`core.compose` exposes `core.capability_batch`. Up to 16 explicit steps can
pass a prior result's field (including artifact ID or source SHA-256) into a
later top-level argument, conditionally skip a step, and select result fields.
The capability ID itself cannot be computed from a result. Before dispatch,
the existing Broker validates every resolved child request, including current
contract fingerprint, Gate Hooks, availability, artifact contracts and normal
program/file policy. Confirmation-required, transaction-required, privileged,
destructive, external write and control-plane operations require separate calls.
Native receipt-backed mutations require unique caller-known receipt IDs. Short
native process steps need an explicit 1–15 second timeout. Professional provider
reads and ordinary local writes can use their existing broker contracts.

No eval/JavaScript worker, implicit loop, automatic retry, or parallel dispatch
is added. A missing reference, failed child, changed contract, pending task or
retention exhaustion stops subsequent steps. Already-completed child effects
are not rolled back. Return projection can omit large observations while
retaining bounded references internally; retained results are request-local,
not a second TaskStore. Individual write receipts and returned task/artifact
handles are preserved. If the entire response is lost, do not rerun the batch;
recover known child receipts and inspect the target state. The 45-second
dispatch budget is cooperative between calls, not a cancellation deadline for
a child operation already running.

### Toolchains and file compatibility

`runtime.toolchain_inspect` reports bounded candidate paths for known development
tools, including Node/npm, Java, Go, .NET, Rust and compilers, and the existing
host/session program permission result. No discovery action runs a binary,
changes PATH, installs software, or grants a new permission. An available
candidate is not proof of successful execution. Sandbox availability remains
subject to real contained launch.

Inside a project AppContainer with the Node toolchain selected, PowerShell
`npm`/`npx` invoke the staged CLI using the staged Node executable. Each run has
its own offline npm defaults, cache and separate empty user/global configs.
The OS AppContainer network boundary and job ownership are unchanged.

`core.read_paths` additionally supports explicit GB18030 and BOM-less UTF-16
inspection and reports PNG/JPEG/GIF/WebP header dimensions plus whole-file hash.
Image header checks are not full image validation or visual decoding. Existing
`export_artifact` remains the file-delivery path. Non-UTF-8 editing is not
introduced; raw byte hashes identify the original bytes, and
`utf8_edit_compatible=false` flags incompatibility with existing UTF-8 editing
tools. Encoding-preserving writes are not supported.

## Verification gates

The first composition regression had 125 passing tests and two obsolete
catalog-count assertions; both expected counts were updated for the intentional
new capability/component and their targeted reruns passed. The native npm
source acceptance exposed duplicate user/global config loading; separate empty
files fixed it. The subsequent targeted selection passed 124 tests, with one
Windows symlink privilege skip (actual junction coverage remains). Full source
regression is a separate gate. The packaged acceptance script includes routed
read-to-CAS-edit composition with the original receipt ID, toolchain discovery,
glob/UTF-16/hash inspection and actual contained npm/npx build.

Full source run: 2481 passed, 1 failed, 5 skipped, 5 subtests passed in
816.54 seconds. The single failure was the maintenance receipt inventory's
unclassified new composition container. The test now explicitly recognizes
its child-receipt ownership, with four additional tests covering every
composable native write's receipt contract and missing/duplicate/bound receipts
rejected before any mutation. The affected two files passed all 38 tests in
28.72 seconds; no implementation code changed after the full source run.

No changes to live user permissions; no installation, publication or Git write.
