# R5 V6 — Goal retry guard, local repair handoff

Date: 2026-12-05. Status: isolated portable resource verified; NOT installed, NOT packaged, NOT live-page accepted.

## Evidence and scope

- The original first-stage Python tool actually returned `sum(1..100) = 5050`, exit 0, and matching `capability.succeeded`, `conversation.tool_finished` and `browser.pairing_receipt` events (640118–640120). That proves the local tool/runner route, not the browser's displayed receipt or Goal continuation.
- The older failed conversation repeatedly showed `timeout_or_cancelled` and backoff. V5 had no limit on retryable draft failures. A separate current-session log reported the page-model observer as `empty` (present, no readable turns). The latter does not establish why no readable turn exists, nor prove what the decision helper actually answered.
- V6 reserves at most three automatic browser Goal *draft attempts* for an exact durable pending source turn, including across a normal restart. A slot is conservatively reserved before dispatch; an uncertain durable write or changed source can consume a slot without sending. This is not a cap on all protocol operations, independent Finish review calls, manual requests, Loop or API mode. Retryable failure on the third attempt becomes `goal_helper_retry_limit`, with no completion/receipt fabricated. The existing pending source is retained, subject to the original retention policy. A new genuine source turn gets a fresh row. Extra diagnostics record draft requests, missing terminal evidence, admission and budget exhaustion. No new page extraction or origin/ownership/Finish/approval bypass was added.

## Reproducible isolated artifacts

- `stage_goal_retry_guard_r5.py`
- `test_goal_retry_guard_r5.cjs` (actual function extraction, controlled store)
- `test_goal_retry_guard_sidecar_r5.py` (real isolated sidecar, synthetic protocol fixtures; no actual browser or approval)
- `browser_extension/build/cos-mode-r5-goal-retry-guard-v6/`
- Parent manifest SHA-256: `77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42`
- V6 manifest SHA-256: `0b7368f50066f3e1228fef1938fe90341bb483794e1cc3045585166852cfe7c1`
- V6 engine SHA-256: `8882f1a80034eef927ae3f4e6cf82902c56a630fc1cda3a1c8687a04f11954ca`
- 6,150 packaged files verified; only `app/engine.cjs` differs from V5 among the inventory. No production file, installed extension, shared packaging gate or shared generated resource was replaced.

## Actual test results

The final staging and both sidecar test commands exited 0. From the repository root (PowerShell), these commands recheck the existing V6. Use `--output` instead of `--verify-resource` only with a **fresh** directory if reproducing the build.

```powershell
python -B browser_extension/cos_mode/stage_goal_retry_guard_r5.py --verify-resource browser_extension/build/cos-mode-r5-goal-retry-guard-v6
node browser_extension/cos_mode/test_goal_retry_guard_r5.cjs browser_extension/build/cos-mode-r5-goal-retry-guard-v6
$env:PYTHONPATH=(Resolve-Path src).Path
python -B browser_extension/cos_mode/test_goal_retry_guard_sidecar_r5.py --candidate browser_extension/build/cos-mode-r5-goal-retry-guard-v6
python -B browser_extension/cos_mode/test_goal_human_pause_r5.py --candidate browser_extension/build/cos-mode-r5-goal-retry-guard-v6
```

The first two validations ran as part of the successful staging command (`--output`, not the standalone commands above). The VM checked duplicate admission, failed durable write, stale ownership, replacement by a new human turn during the write, priority/busy/mode fences, successful third draft, reload, provisional ID preservation, backend isolation and existing ambiguous-send hold. Real sidecar tests returned:

```text
PASS actual helper 1/3: invalid_goal_decision_json, retryable=True
PASS actual helper 2/3: invalid_goal_decision_json, retryable=True
PASS actual helper 3/3: goal_helper_retry_limit, retryable=False
PASS actual sidecar restart blocks fourth request; pending source retained
PASS independent conversation can still draft
PASS new human source resets only its own budget; no main send simulated
```

An initial sidecar run lacked PYTHONPATH; the following run used an exact English reply assertion incompatible with the pre-existing reply normalization. The corrected fixture used distinct Chinese test strings without changing production code; the final run passed. Existing human-pause suite also passed: hold retention and restart; no invented source resumes; genuine new fixture turn resumes; round receipt counts exactly once; independent Finish review and objective edit retain pause. These are isolated synthetic fixtures, not live authorization or a live browser delivery receipt.

## Remaining acceptance blocker

The installed page-model-empty observation and actual Goal/receipt UI are not resolved by this retry guard. Neither the original second nor third task stage has been run. Determine the exact failing observer/terminal association with permitted live diagnostics and validate a single-driver real page, then run the original three-stage test without manually triggering later rounds. The V5 packaging allowlist and private snapshot lineage only recognize the existing pinned candidate; integrate a reviewed V6 pin and exact lineage verifier before any build. Do not bypass those gates, replace shared resources, build an installer, install, or restart the user's running PLA as part of this isolated repair. No production claim until end-to-end acceptance.
