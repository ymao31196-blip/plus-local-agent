# PLA Desktop — project-level AppContainer sandbox candidate

This development stage extends the existing Execution Runner, Capability Router,
workspace policy and changeset transaction. The ten public MCP tools are
unchanged; the project operations are discoverable Runtime capabilities.

## Lifecycle

1. The user enables sandbox execution in Desktop and authorizes a workspace
   root with read and execute rights (write rights are separately required for
   publication). Host shell permissions and reviewed command rules are unchanged.
2. `runtime.sandbox_project_open` selects `root` and optional relative `cwd`.
   Poll the returned execution ID; the completed open returns a project ID and
   immutable generation ID. No root or policy modification is exposed to the
   model. Snapshot files have SHA-256 and byte size evidence.
3. `runtime.sandbox_project_run` submits a PowerShell script against that
   project ID. It runs in a new AppContainer SID with no network capabilities,
   verified process token, explicit inherited handles and a kill-on-close Job.
   Only the disposable copy gets the AppContainer ACL. On verified process-tree
   termination, ordinary files are copied back to a new private generation.
   The live project remains unchanged. Nonzero exits may preserve edits in the
   private snapshot, whereas timeout, cancellation and budget violations do not.
4. `runtime.sandbox_project_poll` observes the original request. The independent
   stdout/stderr cursors retrieve bounded incremental output. Interactive jobs
   accept bounded UTF-8 input and EOF via `runtime.sandbox_project_input`;
   `runtime.sandbox_cancel` targets the original execution ID exclusively.
5. `runtime.sandbox_project_status` compares the current generation with its
   authorized host baseline. `runtime.sandbox_project_publish` requires the
   exact generation and selected relative paths, and revalidates live read,
   execute and write authorization and original file hashes. The existing
   `changeset_manager` stages and commits the files, with rollback on failure;
   `file_publication_checkpoints.file_evidence` verifies destination bytes.
   A binary artifact is data, never implicitly executed. A successful verified
   publication advances the baseline for those paths only.
6. `runtime.sandbox_project_recover` resolves an exact interrupted execution
   after Runner loss by keeping the last verified snapshot and discarding its
   interrupted copy. This does not replay the command, resume a dead process,
   or retry an uncertain publication. `sandbox_project_close` discards an idle
   private snapshot. An uncertain publication requires manual host inspection.

## Toolchains and limits

- PowerShell 5.1, including multi-statement scripts, functions and control flow;
  scripts over the encoded command-line limit are staged as UTF-8 script text
  and evaluated inside the same AppContainer. Subject to Windows language mode
  and provider restrictions, some commands do not behave like an unrestricted
  desktop PowerShell session. Maximum script length: 65,536 characters.
- Desktop-bundled Python and Node.js; offline Python `vendor` and ordinary
  Node `node_modules` files are supported. npm can run offline local builds.
  No inherited host venv, credentials, online package download, or general compiler
  discovery. Git for Windows is available from its fixed Program Files location.
- Git receives a separate sandbox-created repository because native initial
  creation can fail while probing inaccessible ancestor metadata. This permits
  local `init` (reinitialization), `status`, `add`, `commit`, `log` and `diff`.
  Existing host `.git`, history, remotes, hooks and credentials are not imported;
  sandbox `.git` is not publishable. Sandbox fixture commits never commit the host.
- 8 concurrent stored project handles; 256 MiB and 16,000 entries per generation;
  one active operation per project; 1-hour execution timeout; 24 processes and
  1.5 GiB Job memory; 512 MiB/32,000 entries monitored disposable-workspace
  limits; 8 MiB output monitor. Disk/output limits are soft polled budgets, not
  a kernel disk quota. Incremental output retains 256 KiB per stream in the
  existing Runner ledger, with 32 KiB pages and explicit truncation markers.
- The existing changeset limit is 32 files, 16 MB original bytes and 20 MB
  resulting bytes per transaction. No directory-only publication, permissions
  or timestamp preservation. The multi-file transaction is rollback-capable,
  not OS-atomic against arbitrary simultaneous external writers.
- Interactive input/output uses pipes, not ConPTY. It supports prompt/response,
  not console screen buffers, terminal resize, or full-screen terminal programs.
  After Runner loss, process state itself cannot be restored; manifest recovery
  returns the last verified generation only. Volatile output is lost on restart.
- Protected names, credentials, reparse points, hardlinks, alternate data streams
  and path traversal are excluded or refused. This is defense in depth, not a
  comprehensive secret scanner. AppContainer's normal OS/public-resource
  read permissions remain. Opaque project IDs are Runtime-owned handles, not a
  per-chat authentication boundary. Unique native SIDs isolate concurrent copies.
- No fallback to Host Runner. Real host execution, network privileges or expanded
  host access require the existing independent authorized path, not a change to
  the project sandbox policy from an MCP command.

Project execution records are durable in the private generation manifest;
Control Plane observations link request IDs and publication evidence to the
existing EventStore, without opening that database from the separate Runner.
Original user permissions, project roots, and host review pathways are retained.

## Verification

The source tests are in `tests/test_sandbox_project.py` and
`tests/test_sandbox_execution.py`. `desktop/verification/packaged_mcp.py` includes
the frozen Runtime routed project/publish/interactive-output acceptance case.
Build output is a local test candidate only, with no automatic installation,
distribution, updater signing, or source repository commit.
