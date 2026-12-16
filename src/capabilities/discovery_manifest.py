"""Validated, versioned metadata for logical capability discovery.

Discovery manifests describe how registered capabilities are grouped and searched.
They are advisory metadata only: they never define executable tools or permissions.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from capabilities.capability_models import PROVIDER_ID_RE


SCHEMA_VERSION = 1
MAX_MANIFEST_BYTES = 256_000
MAX_COMPONENTS = 64
COMPONENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@dataclass(frozen=True)
class DiscoveryComponent:
    id: str
    provider_id: str
    title: str
    description: str
    aliases: tuple[str, ...] = ()
    capability_prefixes: tuple[str, ...] = ()
    use_cases: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    default: bool = False


@dataclass(frozen=True)
class DiscoveryProviderManifest:
    provider_id: str
    manifest_version: int
    components: tuple[DiscoveryComponent, ...]
    path: Path


@dataclass(frozen=True)
class DiscoveryManifestCatalog:
    manifests: dict[str, DiscoveryProviderManifest]
    errors: tuple[str, ...] = ()


def _require_object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def _require_string(value: Any, label: str, *, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    result = value.strip()
    if len(result) > maximum:
        raise ValueError(f"{label} exceeds {maximum} characters")
    return result


def _string_array(
    value: Any,
    label: str,
    *,
    maximum_items: int,
    maximum_length: int,
) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or len(value) > maximum_items:
        raise ValueError(
            f"{label} must be an array with at most {maximum_items} entries"
        )
    result = []
    seen = set()
    for index, item in enumerate(value):
        text = _require_string(
            item, f"{label}[{index}]", maximum=maximum_length
        )
        if text in seen:
            raise ValueError(f"{label} contains duplicate entry: {text!r}")
        seen.add(text)
        result.append(text)
    return tuple(result)


def _read_manifest_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Discovery manifest must be a regular file: {path.name}")
    # Bound the actual read, not just a size check that can race a file update.
    with path.open("rb") as stream:
        raw = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError(f"Discovery manifest is too large: {path.name}")
    return raw


def parse_discovery_manifest(path: Path) -> DiscoveryProviderManifest:
    """Parse one manifest strictly. Callers decide how to handle invalid files."""
    path = Path(path)
    return _parse_manifest_bytes(path, _read_manifest_bytes(path))


def _parse_manifest_bytes(path: Path, raw: bytes) -> DiscoveryProviderManifest:
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid discovery manifest JSON: {path.name}") from exc
    payload = _require_object(payload, f"Manifest {path.name}")

    unknown = set(payload) - {
        "schema_version", "manifest_version", "provider_id", "components"
    }
    if unknown:
        raise ValueError(
            f"Unknown discovery manifest fields in {path.name}: "
            + ", ".join(sorted(unknown))
        )

    schema_version = payload.get("schema_version")
    if type(schema_version) is not int or schema_version != SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported discovery manifest schema_version in {path.name}: "
            f"{schema_version!r}"
        )

    manifest_version = payload.get("manifest_version")
    if type(manifest_version) is not int or manifest_version < 1:
        raise ValueError(
            f"{path.name}.manifest_version must be a positive integer"
        )

    provider_id = _require_string(
        payload.get("provider_id"), f"{path.name}.provider_id", maximum=64
    )
    if not PROVIDER_ID_RE.fullmatch(provider_id):
        raise ValueError(f"Invalid provider_id in {path.name}: {provider_id!r}")
    if path.stem != provider_id:
        raise ValueError(
            f"Discovery manifest filename must match provider_id: {path.name}"
        )

    raw_components = payload.get("components")
    if (
        not isinstance(raw_components, list)
        or not raw_components
        or len(raw_components) > MAX_COMPONENTS
    ):
        raise ValueError(
            f"{path.name}.components must contain 1-{MAX_COMPONENTS} entries"
        )

    components = []
    component_ids = set()
    exact_prefixes = set()
    default_count = 0

    for index, raw in enumerate(raw_components):
        label = f"{path.name}.components[{index}]"
        item = _require_object(raw, label)
        unknown_component = set(item) - {
            "id", "title", "description", "aliases", "capability_prefixes",
            "use_cases", "examples", "tags", "default",
        }
        if unknown_component:
            raise ValueError(
                f"{label} has unknown fields: "
                + ", ".join(sorted(unknown_component))
            )

        component_id = _require_string(
            item.get("id"), f"{label}.id", maximum=64
        )
        if not COMPONENT_ID_RE.fullmatch(component_id):
            raise ValueError(f"Invalid component id in {label}: {component_id!r}")
        if component_id in component_ids:
            raise ValueError(
                f"Duplicate component id in {path.name}: {component_id}"
            )
        component_ids.add(component_id)

        title = _require_string(item.get("title"), f"{label}.title", maximum=120)
        description = _require_string(
            item.get("description"), f"{label}.description", maximum=600
        )
        aliases = _string_array(
            item.get("aliases", []), f"{label}.aliases",
            maximum_items=128, maximum_length=120,
        )
        prefixes = _string_array(
            item.get("capability_prefixes", []),
            f"{label}.capability_prefixes",
            maximum_items=128, maximum_length=120,
        )
        use_cases = _string_array(
            item.get("use_cases", []), f"{label}.use_cases",
            maximum_items=32, maximum_length=240,
        )
        examples = _string_array(
            item.get("examples", []), f"{label}.examples",
            maximum_items=32, maximum_length=240,
        )
        tags = _string_array(
            item.get("tags", []), f"{label}.tags",
            maximum_items=64, maximum_length=80,
        )

        is_default = item.get("default", False)
        if type(is_default) is not bool:
            raise ValueError(f"{label}.default must be boolean")
        if is_default:
            default_count += 1
        if not prefixes and not is_default:
            raise ValueError(
                f"{label} must define capability_prefixes or default=true"
            )

        for prefix in prefixes:
            if prefix in exact_prefixes:
                raise ValueError(
                    f"Duplicate capability prefix in {path.name}: {prefix!r}"
                )
            exact_prefixes.add(prefix)

        components.append(DiscoveryComponent(
            id=component_id,
            provider_id=provider_id,
            title=title,
            description=description,
            aliases=aliases,
            capability_prefixes=prefixes,
            use_cases=use_cases,
            examples=examples,
            tags=tags,
            default=is_default,
        ))

    if default_count > 1:
        raise ValueError(
            f"{path.name} may define at most one default component"
        )

    return DiscoveryProviderManifest(
        provider_id=provider_id,
        manifest_version=manifest_version,
        components=tuple(components),
        path=path.resolve(),
    )


@dataclass(frozen=True)
class DiscoveryManifestSnapshot:
    """One bounded read per file; parsing and the signature use identical bytes."""

    entries: tuple[tuple[Path, bytes | None, str | None], ...] = ()
    directory_error: str | None = None

    @property
    def signature(self) -> tuple:
        return (
            self.directory_error,
            tuple((path.name, hashlib.sha256(raw).hexdigest() if raw is not None else None, error)
                  for path, raw, error in self.entries),
        )


def capture_discovery_manifests(directory: Path) -> DiscoveryManifestSnapshot:
    directory = Path(directory)
    if not directory.exists():
        return DiscoveryManifestSnapshot()
    if directory.is_symlink() or not directory.is_dir():
        return DiscoveryManifestSnapshot(
            directory_error=f"Discovery manifest directory is not a regular directory: {directory}"
        )
    entries = []
    for path in sorted(directory.glob("*.json"), key=lambda item: (item.name.casefold(), item.name)):
        if path.is_symlink():
            entries.append((path, None, f"Skipped symlinked discovery manifest: {path.name}"))
            continue
        try:
            entries.append((path, _read_manifest_bytes(path), None))
        except (OSError, ValueError) as exc:
            entries.append((path, None, str(exc)))
    return DiscoveryManifestSnapshot(tuple(entries))


def load_discovery_manifests(directory: Path, *, snapshot: DiscoveryManifestSnapshot | None = None) -> DiscoveryManifestCatalog:
    """Load valid provider manifests; invalid optional metadata never blocks runtime."""
    captured = snapshot if snapshot is not None else capture_discovery_manifests(directory)
    if captured.directory_error:
        return DiscoveryManifestCatalog({}, (captured.directory_error,))

    manifests: dict[str, DiscoveryProviderManifest] = {}
    duplicates = set()
    errors = []

    for path, raw, error in captured.entries:
        if error is not None:
            errors.append(error)
            continue
        try:
            assert raw is not None
            manifest = _parse_manifest_bytes(path, raw)
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
            continue
        provider_id = manifest.provider_id
        if provider_id in manifests or provider_id in duplicates:
            manifests.pop(provider_id, None)
            duplicates.add(provider_id)
            errors.append(f"Duplicate discovery manifest for provider: {provider_id}")
            continue
        manifests[provider_id] = manifest

    return DiscoveryManifestCatalog(
        manifests=manifests,
        errors=tuple(errors),
    )
