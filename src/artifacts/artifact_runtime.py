"""Per-invocation artifact staging for capability providers."""

from __future__ import annotations

import mimetypes
import secrets
import shutil
from pathlib import Path
from typing import Any

from tooling import local_tools
from artifacts.artifact_bridge import (
    ArtifactRollbackError,
    _atomic_copy,
    artifact_snapshot_path,
    revoke_artifact,
    import_internal_artifact,
    normalize_artifact_id,
)
from artifacts.recovery_journal import InvocationJournal
from artifacts.artifact_policy import (
    mime_matches,
    normalize_artifact_policy,
    normalize_mime_type,
    validate_artifact_content,
)


class ArtifactInvocation:
    def __init__(
        self,
        provider_id: str,
        capability_id: str,
        *,
        policy: dict[str, Any] | None = None,
    ) -> None:
        token = secrets.token_urlsafe(18)
        self.provider_id = provider_id
        self.capability_id = capability_id
        self.policy = normalize_artifact_policy(policy)
        self.root = (local_tools.WORKSPACE / ".capability_io" / token).resolve()
        self._journal = InvocationJournal(local_tools.WORKSPACE, token)
        try:
            self.root.mkdir(parents=True, exist_ok=False)
        except BaseException:
            self._journal.release(discard=True)
            raise
        self._closed = False
        self._rollback_started = False
        self._parents: list[str] = []
        self._replacements: dict[str, str] = {}
        self._output_count = 0
        self._output_bytes = 0
        self._imported_ids: list[str] = []
        self._unreverted_ids: list[str] = []
        self._rolled_back_count = 0
        self._input_paths: set[Path] = set()
        self._output_paths: set[Path] = set()
        self.cleanup_incomplete = False

    def _register_replacement_variants(
        self,
        temporary: str,
        artifact_id: str,
    ) -> None:
        variants = {temporary}
        if "\\" in temporary:
            current = temporary
            for _ in range(5):
                current = current.replace("\\", "\\\\")
                variants.add(current)
            variants.add(temporary.replace("\\", "/"))
        for variant in variants:
            if variant:
                self._replacements[variant] = artifact_id

    def _register_path_replacements(
        self,
        path: Path,
        artifact_id: str,
    ) -> None:
        resolved = path.resolve()
        self._register_replacement_variants(str(resolved), artifact_id)
        self._register_replacement_variants(resolved.as_posix(), artifact_id)
        try:
            self._register_replacement_variants(resolved.as_uri(), artifact_id)
        except ValueError:
            pass

    def _check_input_policy(
        self,
        metadata: dict[str, Any],
        argument_name: str,
    ) -> None:
        size = metadata.get("size")
        if type(size) is not int or size < 0:
            raise ValueError("Artifact input size metadata is invalid")
        if size > self.policy["max_input_bytes"]:
            raise ValueError(
                f"Artifact input {argument_name!r} exceeds max_input_bytes "
                f"({size} > {self.policy['max_input_bytes']})"
            )
        allowed = self.policy["allowed_input_mime_types"]
        if allowed:
            mime_type = metadata.get("mime_type")
            if not isinstance(mime_type, str) or not mime_matches(mime_type, allowed):
                raise ValueError(
                    f"Artifact input {argument_name!r} MIME type "
                    f"{mime_type!r} is not allowed"
                )

    def stage_input(
        self,
        reference: str,
        argument_name: str,
        *,
        transport: str = "local_path",
    ) -> str:
        artifact_id = normalize_artifact_id(reference)
        metadata, snapshot = artifact_snapshot_path(artifact_id)
        self._check_input_policy(metadata, argument_name)
        validate_artifact_content(snapshot, metadata["mime_type"])
        safe_arg = "".join(
            ch if ch.isalnum() or ch in "_-" else "_"
            for ch in argument_name
        )
        filename = Path(metadata["name"]).name or f"{safe_arg}.bin"
        destination = self.root / "inputs" / safe_arg / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snapshot, destination)
        resolved_path = destination.resolve()
        resolved = str(resolved_path)
        self._parents.append(artifact_id)
        self._input_paths.add(resolved_path)
        self._register_path_replacements(resolved_path, artifact_id)
        if transport == "local_path":
            return resolved
        if transport == "file_uri":
            uri = resolved_path.as_uri()
            self._register_replacement_variants(uri, artifact_id)
            return uri
        raise ValueError(f"Unsupported artifact input transport: {transport}")

    def allocate_output(self, argument_name: str, filename: str) -> str:
        if (
            not isinstance(filename, str)
            or not filename
            or Path(filename).name != filename
        ):
            raise ValueError("Managed output filename must be a plain file name")
        safe_arg = "".join(
            ch if ch.isalnum() or ch in "_-" else "_"
            for ch in argument_name
        )
        destination = self.root / "outputs" / safe_arg / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        return str(destination.resolve())

    def _check_output_policy(
        self,
        path: Path,
        mime_type: str,
    ) -> None:
        size = path.stat().st_size
        if size > self.policy["max_output_bytes"]:
            raise ValueError(
                f"Provider output exceeds max_output_bytes "
                f"({size} > {self.policy['max_output_bytes']})"
            )
        if self._output_count + 1 > self.policy["max_output_artifacts"]:
            raise ValueError(
                "Provider output exceeds max_output_artifacts "
                f"({self._output_count + 1} > "
                f"{self.policy['max_output_artifacts']})"
            )
        if (
            self._output_bytes + size
            > self.policy["max_total_output_bytes"]
        ):
            raise ValueError(
                "Provider output exceeds max_total_output_bytes "
                f"({self._output_bytes + size} > "
                f"{self.policy['max_total_output_bytes']})"
            )
        allowed = self.policy["allowed_output_mime_types"]
        if allowed and not mime_matches(mime_type, allowed):
            raise ValueError(
                f"Provider output MIME type {mime_type!r} is not allowed"
            )

    @staticmethod
    def _fingerprint(path: Path) -> tuple[int, ...]:
        st = path.stat()
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    def _remaining_bytes(self) -> int:
        return min(self.policy["max_output_bytes"],
                   self.policy["max_total_output_bytes"] - self._output_bytes)

    def import_output(
        self,
        path_value: str,
        *,
        name: str | None = None,
        mime_type: str | None = None,
        ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        path = Path(path_value).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise ValueError(
                "Provider output path escapes invocation workspace"
            ) from exc
        if not path.is_file():
            raise ValueError(
                f"Provider output file does not exist: {path.name}"
            )

        resolved_mime = normalize_mime_type(
            mime_type
            or mimetypes.guess_type(name or path.name)[0]
            or "application/octet-stream"
        )
        if path in self._input_paths or path in self._output_paths:
            raise ValueError("Provider output duplicates a staged input or another output")
        fingerprint = self._fingerprint(path)
        self._check_output_policy(path, resolved_mime)
        validate_artifact_content(path, resolved_mime, complete_output=True)
        effective_ttl = (
            self.policy["output_ttl_seconds"]
            if ttl_seconds is None
            else ttl_seconds
        )
        if effective_ttl > self.policy["output_ttl_seconds"]:
            raise ValueError(
                "Provider output TTL exceeds capability artifact policy"
            )

        try:
            metadata = import_internal_artifact(
                path,
                name=name or path.name,
                mime_type=resolved_mime,
                ttl_seconds=effective_ttl,
                source_provider=self.provider_id,
                source_capability=self.capability_id,
                parent_artifacts=list(dict.fromkeys(self._parents)),
                max_bytes=self._remaining_bytes(),
                journal=self._journal,
            )
        except ArtifactRollbackError as exc:
            self._imported_ids.append(exc.artifact_id)
            raise
        self._imported_ids.append(metadata["artifact_id"])
        try:
            if self._fingerprint(path) != fingerprint or metadata["size"] != fingerprint[2]:
                raise ValueError("Provider output changed during publication")
            _, snapshot = artifact_snapshot_path(metadata["artifact_id"])
            validate_artifact_content(snapshot, resolved_mime, complete_output=True)
            self._check_output_policy(snapshot, resolved_mime)
        except BaseException:
            self.rollback_outputs()
            raise
        self._output_paths.add(path)
        self._output_count += 1
        self._output_bytes += metadata["size"]
        self._register_path_replacements(path, metadata["artifact_id"])
        return metadata

    def import_discovered_output(
        self,
        source_path: Path,
        allowed_root: Path,
        *,
        raw_alias: str | None = None,
        name: str | None = None,
        mime_type: str | None = None,
        remove_source: bool = False,
    ) -> dict[str, Any]:
        """Import a provider-created file from one explicitly approved root."""
        if remove_source:
            raise ValueError("Discovered output source ownership is not established")
        source = source_path.resolve()
        root = allowed_root.resolve()
        try:
            source.relative_to(root)
        except ValueError as exc:
            raise ValueError(
                "Discovered provider output escapes approved output root"
            ) from exc
        if not source.is_file():
            raise ValueError(
                f"Discovered provider output file does not exist: {source.name}"
            )

        public_name = Path(name or source.name).name
        destination = (
            self.root
            / "outputs"
            / "discovered"
            / f"{self._output_count + 1}_{public_name}"
        )
        destination.parent.mkdir(parents=True, exist_ok=True)
        fingerprint = self._fingerprint(source)
        resolved_mime = normalize_mime_type(mime_type or mimetypes.guess_type(public_name)[0] or "application/octet-stream")
        self._check_output_policy(source, resolved_mime)
        _atomic_copy(source, destination, self._remaining_bytes())
        if self._fingerprint(source) != fingerprint or destination.stat().st_size != fingerprint[2]:
            raise ValueError("Discovered output changed during copy")

        metadata = self.import_output(
            str(destination),
            name=public_name,
            mime_type=mime_type,
        )
        artifact_id = metadata["artifact_id"]
        self._register_path_replacements(source, artifact_id)
        if raw_alias:
            self._register_replacement_variants(raw_alias, artifact_id)

        return metadata

    def sanitize(self, value: Any) -> Any:
        if isinstance(value, str):
            sanitized = value
            for temporary, artifact_id in sorted(
                self._replacements.items(),
                key=lambda item: len(item[0]),
                reverse=True,
            ):
                sanitized = sanitized.replace(temporary, artifact_id)
            # Unknown staging paths must not escape as reusable paths.
            for root_variant in (str(self.root), self.root.as_posix(), self.root.as_uri()):
                sanitized = sanitized.replace(root_variant, "[invocation workspace]")
                for _ in range(5):
                    root_variant = root_variant.replace("\\", "\\\\")
                    sanitized = sanitized.replace(root_variant, "[invocation workspace]")
            return sanitized
        if isinstance(value, dict):
            return {
                str(k): self.sanitize(v)
                for k, v in value.items()
            }
        if isinstance(value, list):
            return [self.sanitize(item) for item in value]
        if isinstance(value, tuple):
            return [self.sanitize(item) for item in value]
        return value

    def rollback_outputs(self) -> tuple[int, list[str]]:
        self._rollback_started = True
        if not self._closed:
            try:
                self._journal.phase("rollback_pending")
            except OSError:
                self.cleanup_incomplete = True
        unreverted = []
        for artifact_id in reversed(self._imported_ids):
            try:
                revoke_artifact(artifact_id)
                self._rolled_back_count += 1
            except Exception:
                unreverted.append(artifact_id)
        self._imported_ids = list(reversed(unreverted))
        self._unreverted_ids = self._imported_ids.copy()
        return self._rolled_back_count, self._unreverted_ids.copy()

    def close(self) -> None:
        if self._closed:
            return
        if self._rollback_started:
            # Keep a record for every surviving reserved ID, even if import
            # failed before it returned the metadata to this process.
            outstanding = any(
                (local_tools.WORKSPACE / ".artifact_bridge" / artifact_id).exists()
                for artifact_id in self._journal.record["artifact_ids"]
            )
            try:
                self._journal.phase("rollback_pending" if outstanding else "aborted")
            except OSError:
                self.cleanup_incomplete = True
            discard = not outstanding
        else:
            # A successful response may already have reached its caller after
            # this boundary. Recovery must never revoke these committed IDs.
            self._journal.phase("committed")
            discard = True
        try:
            shutil.rmtree(self.root)
        except FileNotFoundError:
            pass
        except OSError:
            self.cleanup_incomplete = True
        finally:
            self._journal.release(discard=discard and not self.cleanup_incomplete)
            self._closed = True

    def __enter__(self) -> "ArtifactInvocation":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.rollback_outputs()
        try:
            self.close()
        except BaseException:
            if not self._closed:
                self.rollback_outputs()
                self.close()
            raise
