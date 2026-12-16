"""Targeted NTFS publication/snapshot acceptance, exclusively private workspace."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch


def verify(root: Path):
    root = root.resolve(strict=True)
    record = json.loads((root / ".pla-r5-build-workspace.json").read_text(encoding="utf-8"))
    compat = record["r5_windows_identity"]
    assert os.name == "nt" and record["publishable"] is False
    assert compat["scope"] == "private-snapshot-only"
    assert root.parent.name == "r5-ws" and root.parent.parent.name == ".desktop-build"
    for name, digest in compat["resolved_sha256"].items():
        assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest == record["files"][name]
    assert compat["candidate_manifest_sha256"] in {
        "61e0d23fb48adee7a182e5290fe73ce385d53bff82fa236848bb3ae10f65864f",
        "385c9b669a4314bf786de4478b351bb4f69741850281e19774fc682a9df1bb62",
        "aa241fc645d39f0e63e5f80a8c98ae0ae4da1de18d97d666c4a136e4cba6fab6",
        "77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42",
        "e937d7fe92d5b5e2623c158110f5a279f82b484e5a35d1dd55b8d7187d9e76a9",
        "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228",
    }
    if compat["candidate_manifest_sha256"] in {
        "aa241fc645d39f0e63e5f80a8c98ae0ae4da1de18d97d666c4a136e4cba6fab6",
        "77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42",
        "e937d7fe92d5b5e2623c158110f5a279f82b484e5a35d1dd55b8d7187d9e76a9",
        "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228",
    }:
        assert compat["version"] == 2
        assert "src/runtime/windows_file_identity.py" in compat["resolved_sha256"]
    sys.path.insert(0, str(root / "src"))
    from execution import sandbox_project as sp
    from runtime import file_publication_checkpoints as fc
    for module in (sp, fc):
        assert root in Path(module.__file__).resolve().parents
    if compat["version"] == 2:
        from runtime import windows_file_identity as identity
        assert root in Path(identity.__file__).resolve().parents
        assert sp.handle_stat is identity.handle_stat and fc.handle_stat is identity.handle_stat
    with tempfile.TemporaryDirectory(prefix="pla-r5-identity-fixture-") as tmp:
        p = Path(tmp) / "project"
        p.mkdir()
        q = p / "source.txt"
        q.write_bytes(b"original")
        (p / "package.json").write_bytes(b"{}")
        (p / "nested").mkdir()
        (p / "nested" / "a.js").write_bytes(b"x")
        destination = Path(tmp) / "snapshot"
        entries, skipped = sp.snapshot_tree(p, destination, host=True)
        assert len(entries) == 3 and not skipped
        for name, entry in entries.items():
            assert hashlib.sha256((destination / name).read_bytes()).hexdigest() == entry["sha256"]
        assert fc.file_evidence(q) == {"sha256": hashlib.sha256(b"original").hexdigest(), "size": 8}
        assert fc.file_evidence(p / "missing") is None
        try:
            fc.file_evidence(p)
        except ValueError:
            pass
        else:
            raise AssertionError("Publication accepted a directory as a file")
        link = p / "hardlink.txt"
        os.link(q, link)
        try:
            sp._copy_file(q, None, 100)
        except ValueError as exc:
            assert "ordinary unlinked" in str(exc)
        else:
            raise AssertionError("Snapshot accepted a hardlink")
        finally:
            link.unlink()
        print("PASS ordinary nested snapshot SHA256 + publication SHA256 + missing/directory/hardlink safeguards", flush=True)

        def fail_on_mutation(module, call, replace):
            q.write_bytes(b"original")
            original = module._file_snapshot_stat
            calls = 0

            def mutate(*args, **kwargs):
                nonlocal calls
                result = original(*args, **kwargs)
                calls += 1
                if calls == 1:
                    time.sleep(0.05)
                    if replace:
                        other = q.with_name("replacement.txt")
                        other.write_bytes(b"changed!")
                        os.utime(other, ns=(result.st_atime_ns, result.st_mtime_ns))
                        os.replace(other, q)
                    else:
                        q.write_bytes(b"modified")
                        os.utime(q, ns=(result.st_atime_ns, result.st_mtime_ns))
                return result

            with patch.object(module, "_file_snapshot_stat", side_effect=mutate):
                try:
                    call(q)
                except (ValueError, RuntimeError) as exc:
                    assert "changed" in str(exc).lower(), str(exc)
                else:
                    raise AssertionError(f"{module.__name__} accepted a mutated or replaced file")

        for module, call in ((sp, lambda path: sp._copy_file(path, None, 100)), (fc, fc.file_evidence)):
            fail_on_mutation(module, call, False)
            fail_on_mutation(module, call, True)
            print(f"PASS {module.__name__}: same-size rewrite with restored mtime AND pathname replacement rejected", flush=True)
    print("R5_PRIVATE_WINDOWS_IDENTITY_PASS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    verify(parser.parse_args().workspace)
