from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from uuid import uuid4
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse


FULL_GIT_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
SOURCE_SPEC_SCHEMA_VERSION = 1
SOURCE_KIND_GIT_NPM = "git_npm"


def _run_checked(
    argv: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    failure_message: str,
) -> tuple[subprocess.CompletedProcess[str], str, str]:
    from desktop_runtime.installer_process_guard import run_install_command
    completed = run_install_command(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        shell=False,
        check=False,
    )
    stdout = completed.stdout[-20000:]
    stderr = completed.stderr[-20000:]
    if completed.returncode != 0:
        raise RuntimeError(
            stderr.strip()
            or stdout.strip()
            or f"{failure_message} (exit code {completed.returncode})"
        )
    return completed, stdout, stderr


def _safe_relative(base: Path, raw_value: Any, label: str) -> Path:
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise ValueError(f"{label} must be a non-empty relative path")
    raw = Path(raw_value)
    if raw.is_absolute() or ".." in raw.parts:
        raise ValueError(f"{label} must stay inside the provider source directory")
    resolved = (base / raw).resolve()
    try:
        resolved.relative_to(base.resolve())
    except ValueError as exc:
        raise ValueError(f"{label} escapes the provider source directory") from exc
    return resolved


def load_source_spec(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid source provider spec JSON: {path.name}") from exc
    if not isinstance(payload, dict):
        raise ValueError(f"Source provider spec must be an object: {path.name}")

    allowed = {
        "schema_version",
        "kind",
        "repository_url",
        "revision",
        "package_subdir",
        "entrypoint",
        "node_min_major",
        "patches",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(
            f"Unknown source provider spec fields in {path.name}: "
            + ", ".join(sorted(unknown))
        )
    if payload.get("schema_version") != SOURCE_SPEC_SCHEMA_VERSION:
        raise ValueError(f"Unsupported source provider spec schema: {path.name}")
    if payload.get("kind") != SOURCE_KIND_GIT_NPM:
        raise ValueError(f"Unsupported source provider kind: {payload.get('kind')!r}")

    repository_url = payload.get("repository_url")
    if not isinstance(repository_url, str) or not repository_url.strip():
        raise ValueError("repository_url must be a non-empty HTTPS GitHub URL")
    parsed = urlparse(repository_url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or len([part for part in parsed.path.split("/") if part]) != 2
    ):
        raise ValueError("repository_url must be an HTTPS github.com owner/repo URL")

    revision = payload.get("revision")
    if not isinstance(revision, str) or not FULL_GIT_SHA.fullmatch(revision):
        raise ValueError("revision must be a pinned 40-character Git commit SHA")

    package_subdir = payload.get("package_subdir", ".")
    entrypoint = payload.get("entrypoint")
    if not isinstance(package_subdir, str) or not package_subdir.strip():
        raise ValueError("package_subdir must be a non-empty relative path")
    if not isinstance(entrypoint, str) or not entrypoint.strip():
        raise ValueError("entrypoint must be a non-empty relative path")

    node_min_major = payload.get("node_min_major", 18)
    if (
        isinstance(node_min_major, bool)
        or not isinstance(node_min_major, int)
        or not 18 <= node_min_major <= 100
    ):
        raise ValueError("node_min_major must be an integer between 18 and 100")

    patches = payload.get("patches", [])
    if (
        not isinstance(patches, list)
        or not all(isinstance(item, str) and item.strip() for item in patches)
        or len(patches) != len(set(patches))
    ):
        raise ValueError("patches must be a unique array of non-empty relative paths")

    return {
        "repository_url": repository_url.rstrip("/"),
        "revision": revision.lower(),
        "package_subdir": package_subdir,
        "entrypoint": entrypoint,
        "node_min_major": node_min_major,
        "patches": patches,
    }


def _canonical_git_url(value: str) -> str:
    normalized = value.strip().rstrip("/")
    if normalized.endswith(".git"):
        normalized = normalized[:-4]
    return normalized.casefold()


def setup_git_npm_source(
    root: Path,
    provider: str,
    spec_path: Path,
    *,
    timeout_seconds: int,
    managed_node: Path | None = None,
    managed_npm_cli: Path | None = None,
    expected_patches: list[dict[str, str]] | None = None,
    receipt_factory: Callable[[dict[str, Any]], bytes] | None = None,
    receipt_writer: Callable[[Path, bytes], None] | None = None,
) -> dict[str, Any]:
    if (receipt_factory is None) != (receipt_writer is None):
        raise ValueError('Receipt factory and atomic writer must be supplied together')
    spec = load_source_spec(spec_path)
    git = shutil.which("git.exe") or shutil.which("git")
    if not git:
        raise RuntimeError("git executable was not found")
    if (managed_node is None) != (managed_npm_cli is None):
        raise ValueError("Managed Node and npm CLI must be supplied together")
    if managed_node is not None:
        # Desktop ships a vetted Node/npm pair. npm.cmd on Windows may resolve
        # a separate installation or fail under the sanitized frozen runtime.
        if not managed_node.is_file() or not managed_npm_cli.is_file():
            raise RuntimeError("Bundled Node or npm CLI is missing")
        node = str(managed_node.resolve())
        npm_command = [node, str(managed_npm_cli.resolve())]
    else:
        node = shutil.which("node.exe") or shutil.which("node")
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not node:
            raise RuntimeError("node executable was not found")
        if not npm:
            raise RuntimeError("npm executable was not found")
        npm_command = [npm]

    sources_dir = (root / ".provider_sources").resolve()
    sources_dir.relative_to(root.resolve())
    sources_dir.mkdir(parents=True, exist_ok=True)
    source_root = _safe_relative(sources_dir, provider, "provider")
    if source_root.parent != sources_dir or source_root.name.casefold() != provider.casefold():
        raise ValueError("Provider source must be a direct private cache directory")

    _recover_pending_promotion(source_root)
    repository_url = spec["repository_url"]
    if source_root.exists():
        if not (source_root / ".git").is_dir():
            raise RuntimeError(
                f"Provider source directory exists but is not a Git repository: {source_root}"
            )
        _, remote_stdout, _ = _run_checked(
            [git, "-C", str(source_root), "remote", "get-url", "origin"],
            cwd=root,
            timeout_seconds=timeout_seconds,
            failure_message="Failed to inspect provider source remote",
        )
        if _canonical_git_url(remote_stdout) != _canonical_git_url(repository_url):
            raise RuntimeError(
                "Provider source remote does not match reviewed repository_url"
            )

    # Build in an empty sibling directory. A legacy untracked patch-created file
    # must never participate in a new patch application, and build/patch errors
    # must leave the previous working checkout and entrypoint intact.
    patches = reviewed_source_patches(root, provider, spec)
    if expected_patches is not None and patches != expected_patches:
        raise ValueError("Provider patch content changed after installation review")
    stage = Path(tempfile.mkdtemp(prefix=f".{provider}.stage-", dir=sources_dir))
    backup = sources_dir / f".{provider}.backup-{uuid4().hex}"
    try:
        # Apply private byte-for-byte snapshots so the reviewed content cannot
        # change between git apply --check and git apply.
        with tempfile.TemporaryDirectory(prefix=f".{provider}.patches-", dir=sources_dir) as folder:
            snapshot_root = Path(folder)
            for index, record in enumerate(patches):
                original = _safe_relative(root, record["path"], "patch path")
                content = original.read_bytes()
                if hashlib.sha256(content).hexdigest() != record["sha256"]:
                    raise ValueError("Provider patch content changed during installation")
                snapshot = snapshot_root / str(index) / Path(record["path"]).name
                snapshot.parent.mkdir()
                snapshot.write_bytes(content)
            result = _build_git_npm_source(
                root, stage, spec, git, node, npm_command, patches, snapshot_root,
                timeout_seconds=timeout_seconds,
            )
        # The staged paths have already been validated. Translate them to the
        # future target without resolving paths against the previous checkout.
        for key in ("source_root", "package_root", "entrypoint"):
            result[key] = str(source_root / Path(result[key]).relative_to(stage))
        receipt_content = receipt_factory(result) if receipt_factory is not None else None
        _promote_source(stage, source_root, backup, spec,
                        journal=_source_promotion_journal(source_root),
                        receipt_content=receipt_content, receipt_writer=receipt_writer)
        return result
    finally:
        # Preserve all recovery evidence if rollback itself failed.
        journal = _source_promotion_journal(source_root)
        if stage.is_dir() and not journal.exists() and not journal.is_symlink():
            _remove_private_checkout(stage)


def _remove_private_checkout(tree: Path) -> None:
    """Remove only a disposable managed tree, including Windows read-only Git objects."""
    base = tree.resolve()

    def retry_readonly(function, raw, exc_info):
        path = Path(raw)
        try:
            if (not isinstance(exc_info[1], PermissionError) or path.is_symlink()
                    or not path.resolve().is_relative_to(base)):
                return
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
            function(raw)
        except OSError:
            # Leave any locked files / recovery backup for supervised cleanup.
            pass

    try:
        shutil.rmtree(tree, onerror=retry_readonly)
    except OSError:
        pass


def _source_promotion_journal(target: Path) -> Path:
    return target.parent / f".{target.name}.promotion.json"


def _source_receipt_path(target: Path) -> Path:
    root = target.parent.parent
    path = root / "receipts" / (target.name + ".json")
    if path.is_symlink() or path.resolve() != path:
        raise ValueError("Unsafe provider receipt path")
    if path.exists() and not path.is_file():
        raise ValueError("Provider receipt is not a file")
    return path


def _source_receipt_digest(target: Path) -> str | None:
    path = _source_receipt_path(target)
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def _write_promotion_journal(journal: Path, stage: Path, target: Path, backup: Path,
                             *, receipt_content: bytes | None = None) -> None:
    if journal.exists() or journal.is_symlink():
        raise RuntimeError("Pending provider source recovery must be completed first")
    record = {"version": 1, "stage": stage.name, "backup": backup.name,
              "had_previous": target.exists()}
    if receipt_content is not None:
        record.update(version=2, receipt_before=_source_receipt_digest(target),
                      receipt_after=hashlib.sha256(receipt_content).hexdigest())
    # Publish only a complete journal before the first directory rename.
    fd, temporary = tempfile.mkstemp(prefix=journal.name + ".", dir=journal.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, journal)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _recover_pending_promotion(target: Path) -> None:
    """Restore the previous checkout after an interrupted directory swap.

    Only journal-named, direct private siblings may be moved or discarded.
    Leave ambiguous state untouched and fail closed rather than guessing.
    """
    journal = _source_promotion_journal(target)
    if not journal.exists() and not journal.is_symlink():
        return
    try:
        if journal.is_symlink() or not journal.is_file():
            raise ValueError("Invalid promotion journal")
        record = json.loads(journal.read_text(encoding="utf-8"))
        fields = {"version", "stage", "backup", "had_previous"}
        version = record["version"]
        if version == 2:
            fields |= {"receipt_before", "receipt_after"}
        if (version not in (1, 2) or set(record) != fields
                or type(record["had_previous"]) is not bool):
            raise ValueError("Invalid promotion record")
        if version == 2:
            before, after = record["receipt_before"], record["receipt_after"]
            if (before is not None and (not isinstance(before, str) or not re.fullmatch("[0-9a-f]{64}", before))
                    or not isinstance(after, str) or not re.fullmatch("[0-9a-f]{64}", after)):
                raise ValueError("Invalid receipt evidence")

        def sibling(key, kind, suffix):
            name = record[key]
            if not isinstance(name, str) or not re.fullmatch(
                    re.escape(f".{target.name}.{kind}-") + suffix, name):
                raise ValueError("Invalid journal path")
            path = target.parent / name
            if path.is_symlink() or path.resolve() != path or (path.exists() and not path.is_dir()):
                raise ValueError("Unsafe journal directory")
            return path

        stage = sibling("stage", "stage", r"[a-zA-Z0-9_-]+")
        backup = sibling("backup", "backup", r"[0-9a-f]{32}")
        if target.is_symlink() or target.resolve() != target or (target.exists() and not target.is_dir()):
            raise ValueError("Unsafe provider target")
        if version == 2:
            actual = _source_receipt_digest(target)
            promoted = (target.is_dir() and not stage.exists()
                        and backup.exists() == record["had_previous"])
            if actual == after and promoted and before != after:
                # Atomic receipt publication is the commit point. Identical
                # receipts cannot prove publication; conservatively restore the
                # previous state in that case (the receipt remains consistent).
                journal.unlink()
                if backup.is_dir():
                    _remove_private_checkout(backup)
                return
            if actual != before:
                raise ValueError("Receipt differs from both recoverable transaction states")
        if record["had_previous"]:
            if backup.exists():
                if target.exists():
                    if stage.exists():
                        raise ValueError("Ambiguous interrupted source promotion")
                    os.replace(target, stage)
                os.replace(backup, target)
            elif not target.exists():
                raise ValueError("Previous provider checkout is missing")
        else:
            if backup.exists() or (target.exists() and stage.exists()):
                raise ValueError("Ambiguous interrupted first installation")
            if target.exists():
                os.replace(target, stage)
        journal.unlink()
        if stage.is_dir():
            _remove_private_checkout(stage)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise RuntimeError(f"Interrupted provider source promotion needs recovery: {journal}") from exc


def _promote_source(stage: Path, target: Path, backup: Path, spec: dict[str, Any],
                    *, journal: Path | None = None,
                    receipt_content: bytes | None = None,
                    receipt_writer: Callable[[Path, bytes], None] | None = None) -> None:
    """Replace a fully built checkout and optionally commit its receipt atomically."""
    if (receipt_content is None) != (receipt_writer is None) or (receipt_content is not None and journal is None):
        raise ValueError("Receipt transaction requires journal and atomic writer")
    if journal is not None:
        _write_promotion_journal(journal, stage, target, backup, receipt_content=receipt_content)
    old_moved = new_moved = False
    try:
        if target.exists():
            os.replace(target, backup)
            old_moved = True
        os.replace(stage, target)
        new_moved = True
        package = _safe_relative(target, spec["package_subdir"], "package_subdir")
        entrypoint = _safe_relative(package, spec["entrypoint"], "entrypoint")
        if not entrypoint.is_file():
            raise RuntimeError("Promoted provider entrypoint is missing")
        if receipt_content is not None:
            receipt_writer(_source_receipt_path(target), receipt_content)
            if _source_receipt_digest(target) != hashlib.sha256(receipt_content).hexdigest():
                raise RuntimeError("Provider receipt publication was not verified")
    except BaseException:
        if receipt_content is not None:
            # Verify durable state, not exception timing. A writer could fail
            # after replacement; in that case the new checkout must remain.
            _recover_pending_promotion(target)
            raise
        try:
            if new_moved:
                os.replace(target, stage)
            if old_moved:
                os.replace(backup, target)
        except OSError as rollback_error:
            raise RuntimeError(
                f"Provider source promotion rollback failed; previous checkout preserved at {backup}"
            ) from rollback_error
        if journal is not None:
            journal.unlink()
        raise
    # The source-only commit point is journal removal; a managed receipt
    # transaction commits at atomic receipt publication. Cleanup is last.
    if journal is not None:
        journal.unlink()
    if old_moved:
        # The previous cache is no longer active. Cleanup failure leaves a private
        # backup for supervised recovery; it cannot invalidate the new checkout.
        _remove_private_checkout(backup)


def reviewed_source_patches(root: Path, provider: str, spec: dict[str, Any]) -> list[dict[str, str]]:
    """Review the precise ordered patch contents, not just their file names."""
    patch_root = (root / "provider_patches" / provider).resolve()
    records = []
    for relative in spec["patches"]:
        path = _safe_relative(root, relative, "patch path")
        try:
            path.relative_to(patch_root)
        except ValueError as exc:
            raise ValueError(f"patch path must stay inside provider_patches/{provider}") from exc
        if not path.is_file():
            raise RuntimeError(f"Provider patch is missing: {path}")
        records.append({"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    return records


def _build_git_npm_source(
    root: Path, source_root: Path, spec: dict[str, Any],
    git: str, node: str, npm_command: list[str], patches: list[dict[str, str]],
    snapshot_root: Path, *, timeout_seconds: int,
) -> dict[str, Any]:
    repository_url = spec["repository_url"]
    revision = spec["revision"]
    _run_checked(
        [git, "clone", "--filter=blob:none", "--no-checkout", repository_url, str(source_root)],
        cwd=root,
        timeout_seconds=timeout_seconds,
        failure_message="Failed to clone provider source into staging",
    )

    _run_checked(
        [git, "-C", str(source_root), "fetch", "--depth", "1", "origin", revision],
        cwd=root,
        timeout_seconds=timeout_seconds,
        failure_message="Failed to fetch pinned provider revision",
    )
    _run_checked(
        [git, "-C", str(source_root), "checkout", "--detach", revision],
        cwd=root,
        timeout_seconds=timeout_seconds,
        failure_message="Failed to checkout pinned provider revision",
    )
    _run_checked(
        [git, "-C", str(source_root), "reset", "--hard", revision],
        cwd=root,
        timeout_seconds=timeout_seconds,
        failure_message="Failed to reset provider source to pinned revision",
    )
    _, head_stdout, _ = _run_checked(
        [git, "-C", str(source_root), "rev-parse", "HEAD"],
        cwd=root,
        timeout_seconds=timeout_seconds,
        failure_message="Failed to verify provider revision",
    )
    actual_revision = head_stdout.strip().casefold()
    if actual_revision != revision:
        raise RuntimeError(
            f"Provider revision mismatch: expected {revision}, got {actual_revision}"
        )

    for index, record in enumerate(patches):
        patch_path = snapshot_root / str(index) / Path(record["path"]).name
        _run_checked(
            [git, "-C", str(source_root), "apply", "--check", str(patch_path)],
            cwd=root,
            timeout_seconds=timeout_seconds,
            failure_message=f"Provider patch preflight failed: {patch_path.name}",
        )
        _run_checked(
            [
                git,
                "-C",
                str(source_root),
                "apply",
                "--whitespace=nowarn",
                str(patch_path),
            ],
            cwd=root,
            timeout_seconds=timeout_seconds,
            failure_message=f"Provider patch apply failed: {patch_path.name}",
        )

    # Collect patch-touched paths before npm creates build artifacts. Include
    # untracked additions (the legacy reinstall failure) as well as tracked edits.
    touched = set()
    for args in (["diff", "--name-only", "--no-renames", "-z", "HEAD"],
                 ["ls-files", "--others", "--exclude-standard", "-z"]):
        completed, _, _ = _run_checked(
            [git, "-C", str(source_root), *args], cwd=root,
            timeout_seconds=timeout_seconds, failure_message="Failed to inspect patched provider files",
        )
        if len(completed.stdout) > 200_000:
            raise RuntimeError("Provider patch file inventory is unexpectedly large")
        touched.update(name for name in completed.stdout.split("\0") if name)

    package_root = _safe_relative(
        source_root,
        spec["package_subdir"],
        "package_subdir",
    )
    if not (package_root / "package.json").is_file():
        raise RuntimeError(f"Provider package.json is missing: {package_root}")
    if not (package_root / "package-lock.json").is_file():
        raise RuntimeError(f"Provider package-lock.json is missing: {package_root}")

    _, node_stdout, _ = _run_checked(
        [node, "--version"],
        cwd=package_root,
        timeout_seconds=timeout_seconds,
        failure_message="Failed to inspect Node.js version",
    )
    node_version = node_stdout.strip().lstrip("v")
    try:
        node_major = int(node_version.split(".", 1)[0])
    except (TypeError, ValueError) as exc:
        raise RuntimeError(
            f"Unable to parse Node.js version: {node_stdout.strip()!r}"
        ) from exc
    if node_major < spec["node_min_major"]:
        raise RuntimeError(
            f"Node.js {spec['node_min_major']}+ is required; found {node_stdout.strip()}"
        )

    _run_checked(
        [*npm_command, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
        cwd=package_root,
        timeout_seconds=timeout_seconds,
        failure_message="Provider npm ci failed",
    )
    _run_checked(
        [*npm_command, "run", "build", "--ignore-scripts"],
        cwd=package_root,
        timeout_seconds=timeout_seconds,
        failure_message="Provider npm build failed",
    )

    entrypoint = _safe_relative(package_root, spec["entrypoint"], "entrypoint")
    if not entrypoint.is_file():
        raise RuntimeError(f"Provider entrypoint was not built: {entrypoint}")

    touched.add(entrypoint.relative_to(source_root).as_posix())
    integrity = []
    for relative in sorted(touched):
        path = _safe_relative(source_root, relative, "patched file")
        if path.exists() and not path.is_file():
            raise RuntimeError("Patched provider path is not a regular file")
        integrity.append({
            "path": relative,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        })

    return {
        "kind": SOURCE_KIND_GIT_NPM,
        "repository_url": repository_url,
        "revision": revision,
        "source_root": str(source_root),
        "package_root": str(package_root),
        "entrypoint": str(entrypoint),
        "node_version": node_stdout.strip(),
        "patches": list(spec["patches"]),
        "patch_hashes": patches,
        "source_integrity": integrity,
    }
