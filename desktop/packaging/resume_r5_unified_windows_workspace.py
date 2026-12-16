"""Continue the private unified R5 build after a verified license download failure.

Preserve completed gates and artifact identity; the continuation executes the
unchanged license checks and every following packaged gate/NSIS step. Never
resume by pretending an unexecuted gate passed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from prepare_r5_build_workspace import ROOT, MARKER, sha, safe_read
from prepare_r5_unified_windows_workspace import PIN, REPAIR_PIN, DISPLAY_PIN, PAGE_ISOLATION_PIN, OBSERVER_LIFECYCLE_PIN, RECEIPT_ISOLATION_PIN, GUARD_ROOT

LICENSES = {
    "NODE-LICENSE.txt": "1ae62e2015784ba438db7b04ebd33f3c4ff3efdb824c111c4ececd99945fd52d",
    "UV-MIT-LICENSE.txt": "860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c",
    "UV-APACHE-LICENSE.txt": "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
    "WEBVIEW2-RUST-MIT-LICENSE.txt": "0dcf41516e608bbcb6cdc5229feb7b86fe4a643b85e7df251133c93408fdac73",
}
ARCHIVES = {
    "python-embed.zip": "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b",
    "tunnel16.zip": "02346814ccd0a9a7a4e6d3d494e225c2befb095ede0c46cbe8d71a8d952acfcc",
    "node-22.16.0.zip": "21c2d9735c80b8f86dab19305aa6a9f6f59bbc808f68de3eef09d5832e3bfbbd",
    "webview2.zip": "56c9f26bdd07916a2d1949fb58a5c7e434dfa1173577dca879206050c4e718db",
}
GATES = {
    "r5-windows-identity.log": "R5_PRIVATE_WINDOWS_IDENTITY_PASS",
    "browser-component.log": "added 3 packages",
    "components-ux-smoke.log": "PASS:",
    "skill-quick-source-smoke.log": "PASS:",
    "activity-toast-smoke.cjs.log": "PASS:",
    "verification-status-smoke.cjs.log": "PASS:",
    "wide-layout-smoke.cjs.log": "PASS:",
    "mode-engine-resource.log": "resources\\mode-engine",
    "dependencies.log": "Successfully installed",
    "skill-library-wheel.log": "Reviewed bundled Skill Library Wheel:",
    "runtime-build.log": "Build complete! The results are available in:",
}


def digest(path: Path) -> str:
    if not path.is_file() or path.resolve() != path:
        raise ValueError(f"Missing or unsafe build input: {path}")
    return sha(path.read_bytes())


def require(path: Path, expected: str):
    if digest(path) != expected:
        raise ValueError(f"Build input changed: {path}")


def inventory(directory: Path) -> dict[str, str]:
    return {p.relative_to(directory).as_posix(): digest(p) for p in directory.rglob("*") if p.is_file()}


def prepare_resume(workspace: Path) -> Path:
    workspace = workspace.resolve(strict=True)
    if workspace.parent != (ROOT / ".desktop-build/r5-ws").resolve():
        raise ValueError("Resume must be within a private R5 workspace")
    marker = workspace / MARKER
    record = json.loads(marker.read_text(encoding="utf-8"))
    compat = record["r5_windows_identity"]
    allowed_candidates = {
        "mode-r5-human-pause-delivery-v2": PIN,
        "r5-receipt-repair-v2-20261202": REPAIR_PIN,
        "r5-display-ownership-v4-20261203": DISPLAY_PIN,
        "r5-page-isolation-v5-20261203": PAGE_ISOLATION_PIN,
        "r5-observer-v7-20261205": OBSERVER_LIFECYCLE_PIN,
        "r5-receipt-isolation-v8-20261205": RECEIPT_ISOLATION_PIN,
    }
    candidate_pin = allowed_candidates.get(record.get("label"))
    if (record["publishable"] is not False or candidate_pin is None
            or compat["candidate_manifest_sha256"] != candidate_pin):
        raise ValueError("Unexpected private source snapshot")
    logs = workspace / ".desktop-build"
    resources = workspace / "desktop/src-tauri/resources"
    continuation = workspace / "desktop/packaging/build-resume-r5-license.ps1"
    proof_file = logs / "r5-license-resume-proof.json"
    if continuation.exists() or proof_file.exists() or (logs / "packaged-mcp-report.json").exists():
        raise ValueError("Resume already prepared or packaged gate already started; inspect actual state")
    if (workspace / "dist").exists():
        raise ValueError("Existing release output; refuse duplicate build")
    for name, expected in record["files"].items():
        if sha(safe_read(workspace, name)) != expected:
            raise ValueError(f"Private snapshot source drift: {name}")
    gate_hashes = {}
    for name, needle in GATES.items():
        path = logs / name
        raw = path.read_bytes()
        string = raw.decode("utf-16") if raw.startswith(b"\xff\xfe") else raw.decode("utf-8-sig")
        if needle not in string:
            raise ValueError(f"Missing completed gate evidence: {name}")
        gate_hashes[name] = sha(raw)
    for name, expected in ARCHIVES.items():
        require(logs / name, expected)
    require(resources / "node.exe", "c5ff4c736112dd483c750fd4149d30c8a116db1a49b8b3ec88be4b65e6c86c19")
    require(resources / "mode-engine/PLA_COS_BACKEND_STAGE.json", candidate_pin)
    wheel_name = "chatgpt_skill_library-0.5.1-py3-none-any.whl"
    require(resources / "provider-assets/packages" / wheel_name, record["wheel_sha256"])
    require(workspace / "desktop/packaging/reviewed" / wheel_name, record["wheel_sha256"])
    frozen = inventory(logs / "frozen/pla-runtime")
    if not frozen or frozen != inventory(resources / "runtime") or "pla-runtime.exe" not in frozen:
        raise ValueError("Frozen Runtime and staged Runtime are not the same artifact")
    for required in ("licenses/python-distributions.json", "python/python.exe", "tunnel/tunnel-client.exe",
                     "browser-playwright.json", "provider-assets/config/skill-library.json"):
        digest(resources / required)
    # Reuse only public exact-pinned license bytes. The original build still
    # executes every checksum check and all gates after the failed download.
    for name, expected in LICENSES.items():
        prior = ROOT / GUARD_ROOT / "desktop/src-tauri/resources/licenses" / name
        require(prior, expected)
        target = resources / "licenses" / name
        if target.exists():
            require(target, expected)
        else:
            target.write_bytes(prior.read_bytes())
            require(target, expected)

    original = (workspace / "desktop/packaging/build.ps1").read_text(encoding="utf-8-sig")
    # Exact anchors lock the skipped region to the completed phase, before
    # Packaged MCP acceptance. The rest of the original script is unchanged.
    start = original.index("    # Install locked Playwright dependencies before the real-Edge Skill UI")
    end = original.index('    Get-VerifiedTextAsset "https://raw.githubusercontent.com/nodejs/node/v22.16.0/LICENSE"')
    if not start < end or "Packaged MCP acceptance" in original[start:end]:
        raise ValueError("Unexpected build resume boundaries")
    resumed = original[:start] + '''    # Earlier build phases verified by r5-license-resume-proof.json.
    if (-not (Test-Path -LiteralPath (Join-Path $buildRoot "r5-license-resume-proof.json"))) {
        throw "Missing checked continuation evidence."
    }
    $packPython = Join-Path $buildRoot "venv\\Scripts\\python.exe"
    $tunnelDirectory = Join-Path $resources "tunnel"
    Write-Output "Resuming after verified completed Runtime/resource phases; all remaining gates are mandatory."
''' + original[end:]
    # Preserve the successful Windows identity evidence rather than rerunning
    # that gate. The exact working file hashes and log have been verified.
    start = resumed.index("    if ($isolatedSnapshot -and $isolatedSnapshot.r5_windows_identity) {")
    end = resumed.index("    # Signing is opt-in and fails closed.", start)
    resumed = resumed[:start] + '''    if (-not $isolatedSnapshot.r5_windows_identity -or
        $isolatedSnapshot.r5_windows_identity.candidate_manifest_sha256 -ne $ExpectedModeManifestSha256) {
        throw "Private Windows identity overlay and candidate must match."
    }
''' + resumed[end:]
    continuation.write_text(resumed, encoding="utf-8")
    proof = {
        "schema": 1, "workspace": str(workspace), "candidate_manifest_sha256": candidate_pin,
        "resume_at": "pinned license verification, before Packaged MCP",
        "failure": "Invoke-WebRequest connection closed for first pinned license (original session exit 1)",
        "source_snapshot_sha256": digest(marker),
        "original_entry_sha256": record["files"]["desktop/packaging/build.ps1"],
        "completed_gate_sha256": gate_hashes, "cached_license_sha256": LICENSES,
        "frozen_runtime_files": len(frozen), "frozen_runtime_sha256": frozen,
        "continuation_sha256": digest(continuation),
    }
    proof_file.write_text(json.dumps(proof, indent=2), encoding="utf-8")
    print(f"Resume proof: {proof_file}", flush=True)
    return continuation


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", type=Path, required=True)
    a = p.parse_args()
    print(prepare_resume(a.workspace))
