"""Stage or verify an explicitly pinned Mode Engine backend, excluding extensions.

This is the Desktop-only packaging path. It never calls the browser extension
build, installs a native host, or changes an existing extension directory.
Both staging and verification require an exact reviewed full-pair manifest pin.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat


MANIFEST = "PLA_COS_BACKEND_STAGE.json"
PACKAGING = "separate_external_artifact_not_in_desktop_bundle"
FORBIDDEN_NAMES = {"pla-browser-host.exe", "native-host.json", "host-config.json"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ordinary(path: Path, *, directory: bool = False) -> None:
    st = path.lstat()
    if (path.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))):
        raise ValueError(f"Non-ordinary resource: {path}")


def safe_name(value: str) -> PurePosixPath:
    name = PurePosixPath(value)
    if (not value or name.is_absolute() or name.as_posix() != value
            or any(part in ("", ".", "..") for part in name.parts)
            or "\\" in value or ":" in value or "\x00" in value):
        raise ValueError(f"Unsafe manifest path: {value!r}")
    return name


def expected_metadata(source: Path, pin: str) -> dict:
    if source.resolve(strict=True) != source.absolute():
        raise ValueError("Full-pair source must not traverse a link")
    ordinary(source, directory=True)
    manifest = source / MANIFEST
    ordinary(manifest)
    raw = manifest.read_bytes()
    if not re.fullmatch("[0-9a-f]{64}", pin) or sha(raw) != pin:
        raise ValueError("Full-pair manifest does not match the explicit SHA-256 pin")
    metadata = json.loads(raw.decode("utf-8-sig"))
    if (metadata.get("ui_revision") != "pla-ui-5"
            or metadata.get("r5_pair_protocol") != 16
            or metadata.get("r5_finish_receipt_gate") != 1):
        raise ValueError("Expected the reviewed receipt-gated R5 pair")
    full = metadata["packaged_files_sha256"]
    included = {}
    seen = set()
    for value, digest in full.items():
        name = safe_name(value)
        folded = value.casefold()
        if folded in seen or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError(f"Ambiguous or invalid manifest entry: {value}")
        seen.add(folded)
        if name.parts[0].casefold() == "extension":
            continue
        if name.name.casefold() in FORBIDDEN_NAMES or name.name == MANIFEST:
            raise ValueError(f"Unexpected integration file: {value}")
        included[value] = digest
    removed = len(full) - len(included)
    if not included or not removed:
        raise ValueError("Expected a full pair with separately removable extension files")
    metadata["packaged_files_sha256"] = included
    metadata["extension_count"] = 0
    metadata["extension_sha256"] = {}
    metadata["extension_packaging"] = PACKAGING
    metadata["extension_bundle_removed_file_count"] = removed
    return metadata


def verify(source: Path, pin: str, destination: Path) -> dict:
    expected = expected_metadata(source, pin)
    if destination.resolve(strict=True) != destination.absolute():
        raise ValueError("Backend destination must not traverse a link")
    ordinary(destination, directory=True)
    actual = {}
    for p in destination.rglob("*"):
        ordinary(p, directory=p.is_dir())
        relative = p.relative_to(destination).as_posix()
        if relative.split("/")[0].casefold() == "extension":
            raise ValueError("Browser extension must not be carried in Desktop resources")
        if p.is_file() and relative != MANIFEST:
            actual[relative] = sha(p.read_bytes())
    ordinary(destination / MANIFEST)
    if json.loads((destination / MANIFEST).read_text(encoding="utf-8-sig")) != expected:
        raise ValueError("Backend-only metadata is not the exact detached projection")
    if actual != expected["packaged_files_sha256"]:
        missing = sorted(expected["packaged_files_sha256"].keys() - actual.keys())
        extra = sorted(actual.keys() - expected["packaged_files_sha256"].keys())
        mismatch = sorted(k for k in actual.keys() & expected["packaged_files_sha256"].keys()
                          if actual[k] != expected["packaged_files_sha256"][k])
        raise ValueError(f"Backend inventory mismatch: missing={missing}, extra={extra}, changed={mismatch}")
    return {"backend_files": len(actual), "extension_files": 0,
            "omitted_extension_files": expected["extension_bundle_removed_file_count"],
            "source_manifest_sha256": pin}


def stage(source: Path, pin: str, destination: Path) -> dict:
    expected = expected_metadata(source, pin)
    src = source.resolve(strict=True)
    dst = destination.resolve()
    if (destination.exists() or destination.is_symlink()
            or destination.parent.resolve(strict=True) != destination.parent.absolute()
            or src == dst or src in dst.parents or dst in src.parents):
        raise ValueError("Destination must be a new, separate backend-only directory")
    # Only the listed backend bytes are read. Never copy the extension tree,
    # even temporarily, and never mutate the full-pair source.
    destination.mkdir(exist_ok=False)
    for value, digest in expected["packaged_files_sha256"].items():
        name = safe_name(value)
        path = source.joinpath(*name.parts)
        for parent in path.parents:
            if parent == source:
                break
            ordinary(parent, directory=True)
        ordinary(path)
        raw = path.read_bytes()
        if sha(raw) != digest:
            raise ValueError(f"Reviewed backend file changed: {value}")
        target = destination.joinpath(*name.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as f:
            f.write(raw)
    (destination / MANIFEST).write_text(json.dumps(expected, indent=2) + "\n", encoding="utf-8")
    return verify(source, pin, destination)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "verify"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--expected-manifest-sha256", required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    operation = stage if args.action == "stage" else verify
    result = operation(args.source.absolute(), args.expected_manifest_sha256.lower(),
                       args.destination.absolute())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
