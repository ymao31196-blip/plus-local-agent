"""Local capabilities shared by MCP tool wrappers and the in-server agent."""

from __future__ import annotations

import base64
import hashlib
import json
import locale
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from threading import Timer, RLock
from functools import wraps
from xml.etree import ElementTree as ET

from runtime.runtime_context import CURRENT, checkpoint, current_trace, observe
from execution.process_controller import controlled_run, output_capture_info
from execution.execution_backend import (
    execution_result_canary_metadata,
    execution_result_production_metadata,
    execution_result_runner_metadata,
    execution_result_shadow_metadata,
    runner_metadata,
    runner_output_text,
)
from execution.execution_runtime import ExecutionPermissionEnvelope, ExecutionRequest, run_oneshot
from runtime.session_runtime import SESSION_MANAGER
from routing.capability_steering import steer_run_powershell, steer_run_process
from execution.command_semantics import classify_command
from execution.semantic_execution_policy import evaluate_semantic_execution
from execution.execution_program_policy import (
    ALLOWED_PROGRAMS,
    SESSION_ALLOWED_PROGRAMS,
    require_allowed_program,
    validate_env_overrides,
)
from typing import Any, Callable, Literal
from typing_extensions import TypedDict
from host.workspace_manager import (
    RootPolicy,
    build_root_policy,
    load_workspace_roots,
    workspace_registry_remove,
    workspace_registry_status,
    workspace_registry_upsert,
)


PLA_ROOT = Path(
    os.environ.get("AGENT_PLA_ROOT", Path(__file__).resolve().parents[2])
).resolve()
WORKSPACE = Path(
    os.environ.get("AGENT_WORKSPACE", str(PLA_ROOT / "workspace"))
).resolve()
WORKSPACES_CONFIG_ENV = "AGENT_WORKSPACES_CONFIG"

def workspace_config_path() -> Path:
    configured = os.environ.get(WORKSPACES_CONFIG_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    return (PLA_ROOT / "config" / "workspaces.local.yaml").resolve()


MAX_TEXT_CHARACTERS = 20_000
MAX_DOCUMENT_CHARACTERS = 100_000
DOCUMENT_TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".py", ".json", ".csv", ".tsv",
    ".yaml", ".yml", ".toml", ".ini", ".cfg", ".tex", ".rst", ".log",
}
MAX_SEARCH_RESULTS = 1_000
SEARCH_TIMEOUT_SECONDS = 30
MAX_SEARCH_FILES = 10_000
MAX_SEARCH_TOTAL_BYTES = 128 * 1024 * 1024
MAX_SEARCH_FILE_BYTES = 16 * 1024 * 1024
MAX_SEARCH_LINE_BYTES = 1024 * 1024
MAX_SEARCH_MATCH_TEXT = 2_000
MAX_SEARCH_OUTPUT_CHARS = 100_000
_SEARCH_GENERATED_DIRS = frozenset({"node_modules", "__pycache__", "site-packages"})
MAX_PATCH_CHARACTERS = 1_000_000
SHA256_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")
HUNK_HEADER_PATTERN = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$"
)


class FileChangedSinceRead(RuntimeError):
    """Raised when an optional mutation precondition no longer matches."""


class PatchApplyError(ValueError):
    """Raised when a text patch cannot be applied exactly and safely."""


class TextMatchError(ValueError):
    """Raised when exact text replacement cannot satisfy its match contract."""

    def __init__(self, message: str, *, matches_found: int | None = None,
                 expected_matches: int | None = None, edit_index: int | None = None):
        super().__init__(message)
        self.matches_found = matches_found
        self.expected_matches = expected_matches
        self.edit_index = edit_index

class PowerShellValidationError(ValueError):
    """Raised when a structured PowerShell request violates its policy."""


class PowerShellUnavailable(RuntimeError):
    """Raised when Windows PowerShell is not present at its system location."""


class SearchToolUnavailable(RuntimeError):
    """Raised when ripgrep is unavailable for search_text."""


def truncate_text(value: str, limit: int = MAX_TEXT_CHARACTERS) -> dict[str, Any]:
    """Return bounded text without hiding whether content was discarded."""
    original_length = getattr(value, "original_length", len(value))
    truncated = original_length > min(len(value), limit)
    return {
        "content": str(value[-limit:] if truncated else value),
        "truncated": truncated,
        "original_length": original_length,
    }


def root_policy(root_hint: str | None = None) -> RootPolicy:
    """Build built-ins directly; load machine-local roots only when needed."""
    configured_roots = {}
    if not isinstance(root_hint, str) or root_hint.casefold() not in {"workspace", "pla"}:
        configured_roots = load_workspace_roots(workspace_config_path(), PLA_ROOT)
    return build_root_policy(WORKSPACE, PLA_ROOT, configured_roots)


def available_roots() -> dict[str, dict[str, bool]]:
    return root_policy().capabilities()


def safe_path(path: str, root: str = "workspace", access: str = "read") -> Path:
    return root_policy(root).resolve(root, path, access).target


def _relative_path(target: Path, root: str = "workspace") -> str:
    policy = root_policy(root)
    # Windows can preserve the local extended-length drive prefix on an
    # internally resolved Path (notably on the packaged Desktop root).
    # Resolve only its contained relative path, never accept a caller-supplied
    # device/UNC path or strip a prefix before the public root-policy check.
    if os.name == "nt" and re.fullmatch(r"\\\\\?\\[A-Za-z]:", target.drive):
        base = policy.resolve(root, ".").target
        try:
            relative = target.relative_to(base).as_posix()
        except ValueError:
            raise ValueError(f"Internal target outside root {root!r}") from None
        checked = policy.resolve(root, relative)
        if checked.target != target:
            raise ValueError("Internal target changed during path validation")
        return checked.relative
    return policy.resolve(root, str(target)).relative


def _file_sha256(target: Path) -> str:
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate_expected_sha256(
    target: Path, expected_sha256: str | None, root: str = "workspace",
) -> None:
    if expected_sha256 is None:
        return
    if not isinstance(expected_sha256, str) or not SHA256_PATTERN.fullmatch(
        expected_sha256
    ):
        raise ValueError("expected_sha256 must be a 64-character hexadecimal string")
    actual = _file_sha256(target) if target.is_file() else None
    if actual != expected_sha256.lower():
        raise FileChangedSinceRead(
            f"File hash precondition failed for {_relative_path(target, root)}"
        )


def _decode_process_output(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _process_capture_fields(stdout, stderr, *, failed: bool = False) -> dict[str, Any]:
    info = output_capture_info(stdout, stderr)
    incomplete = info["status"] == "incomplete"
    return {
        "output_capture": info,
        **({"retry_safe": False} if failed or incomplete else {}),
        **({"status": "partial", "error": {"type": "ProcessOutputIncomplete",
            "message": "Process output capture incomplete; inspect partial output before retry"}}
           if incomplete else {}),
    }


def _decode_powershell_output(value: str | bytes | None) -> str:
    if not isinstance(value, bytes):
        return value or ""
    for encoding in ("utf-8", locale.getpreferredencoding(False)):
        try:
            return value.decode(encoding)
        except UnicodeDecodeError:
            continue
    return value.decode("utf-8", errors="replace")


POWERSHELL_XML_ESCAPE = re.compile(r"_x([0-9A-Fa-f]{4})_")


def _normalize_powershell_stderr(value: str) -> str:
    """Extract readable PowerShell error-stream text from CLIXML when possible."""
    if not value.startswith("#< CLIXML"):
        return value
    _, separator, payload = value.partition("\n")
    if not separator:
        return value
    try:
        root = ET.fromstring(payload.strip())
    except ET.ParseError:
        return value
    messages: list[str] = []
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1]
        if tag != "S" or element.attrib.get("S") != "Error" or not element.text:
            continue
        decoded = POWERSHELL_XML_ESCAPE.sub(
            lambda match: chr(int(match.group(1), 16)),
            element.text,
        ).rstrip()
        if decoded:
            messages.append(decoded)
    return "\n".join(messages)


def _remove_cached_bytecode(target: Path) -> None:
    """Avoid stale pyc files after rapid same-size Python source edits."""
    if target.suffix != ".py":
        return
    cache_dir = target.parent / "__pycache__"
    if not cache_dir.is_dir():
        return
    for cached in cache_dir.glob(f"{target.stem}.*.pyc"):
        cached.unlink(missing_ok=True)


def _atomic_write_text(target: Path, content: str) -> None:
    _atomic_write_bytes(target, content.encode("utf-8"))


def _atomic_write_bytes(target: Path, content: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", delete=False,
            dir=target.parent, prefix=f".{target.name}.", suffix=".tmp",
        ) as temporary:
            temporary.write(content)
            temporary_name = temporary.name
        os.replace(temporary_name, target)
    finally:
        if temporary_name is not None:
            Path(temporary_name).unlink(missing_ok=True)


def list_directory(path: str = ".", root: str = "workspace") -> list[str]:
    target = safe_path(path, root)
    if not target.exists():
        raise ValueError(f"Path does not exist: {path}")
    if not target.is_dir():
        raise ValueError(f"Not a directory: {path}")
    return [item.name + ("/" if item.is_dir() else "") for item in target.iterdir()]


def read_text(
    path: str, start_line: int = 1, end_line: int = 400,
    root: str = "workspace", line_numbers: bool = True, encoding: str = "auto",
) -> dict[str, Any]:
    if type(line_numbers) is not bool:
        raise ValueError("line_numbers must be a boolean")
    target = safe_path(path, root)
    if not target.exists():
        raise ValueError(f"File does not exist: {path}")
    if not target.is_file():
        raise ValueError(f"Not a file: {path}")
    raw = target.read_bytes()
    from tooling.text_encoding import decode_source
    text, detected, bom = decode_source(raw, encoding)
    lines = text.splitlines(keepends=not line_numbers)
    start = max(start_line - 1, 0)
    end = min(end_line, len(lines))
    if line_numbers:
        rendered = "\n".join(
            f"{line_number}: {line}"
            for line_number, line in enumerate(lines[start:end], start=start + 1)
        )
    else:
        # Patch inputs need the actual source, not display line prefixes or
        # normalized newline characters. Truncation remains explicitly marked.
        rendered = "".join(lines[start:end])
    stat = target.stat()
    return {
        "path": _relative_path(target, root),
        **truncate_text(rendered),
        "line_numbers": line_numbers,
        "encoding": detected,
        "bom": bom,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "mtime": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        "size": stat.st_size,
    }


def extract_document_text(
    path: str,
    start: int = 1,
    end: int | None = None,
    max_chars: int = MAX_TEXT_CHARACTERS,
    root: str = "workspace",
) -> dict[str, Any]:
    """Extract bounded text from supported local documents.

    Unit semantics depend on the file type: PDF pages, DOCX paragraphs, and
    plain-text lines. PDF extraction requires the optional pypdf package.
    """
    if not isinstance(start, int) or isinstance(start, bool) or start < 1:
        raise ValueError("start must be an integer >= 1")
    if end is not None and (
        not isinstance(end, int) or isinstance(end, bool) or end < start
    ):
        raise ValueError("end must be null or an integer >= start")
    if (
        not isinstance(max_chars, int)
        or isinstance(max_chars, bool)
        or not 1 <= max_chars <= MAX_DOCUMENT_CHARACTERS
    ):
        raise ValueError(
            f"max_chars must be between 1 and {MAX_DOCUMENT_CHARACTERS}"
        )

    target = safe_path(path, root)
    if not target.exists():
        raise ValueError(f"File does not exist: {path}")
    if not target.is_file():
        raise ValueError(f"Not a file: {path}")

    suffix = target.suffix.lower()
    unit_name: str
    unit_count: int
    selected_start: int | None
    selected_end: int | None
    rendered: str

    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError(
                "PDF extraction requires pypdf in the plus-local-agent environment"
            ) from exc

        reader = PdfReader(str(target))
        if reader.is_encrypted:
            try:
                unlocked = reader.decrypt("")
            except Exception as exc:
                raise ValueError("Encrypted PDF could not be opened") from exc
            if not unlocked:
                raise ValueError("Encrypted PDF requires a password")

        unit_name = "page"
        unit_count = len(reader.pages)
        if unit_count == 0:
            selected_start = selected_end = None
            rendered = ""
        else:
            if start > unit_count:
                raise ValueError(
                    f"start exceeds document page count ({unit_count})"
                )
            selected_start = start
            selected_end = min(end if end is not None else unit_count, unit_count)
            parts = []
            for page_number in range(selected_start, selected_end + 1):
                page_text = reader.pages[page_number - 1].extract_text() or ""
                parts.append(f"[Page {page_number}]\n{page_text.strip()}")
            rendered = "\n\n".join(parts)

        format_name = "pdf"

    elif suffix == ".docx":
        try:
            with zipfile.ZipFile(target) as archive:
                document_xml = archive.read("word/document.xml")
        except KeyError as exc:
            raise ValueError("DOCX is missing word/document.xml") from exc
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid DOCX container") from exc

        namespace = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        try:
            xml_root = ET.fromstring(document_xml)
        except ET.ParseError as exc:
            raise ValueError("DOCX document.xml is not valid XML") from exc

        paragraphs = []
        paragraph_tag = f"{{{namespace}}}p"
        text_tag = f"{{{namespace}}}t"
        for paragraph in xml_root.iter(paragraph_tag):
            value = "".join(node.text or "" for node in paragraph.iter(text_tag))
            if value.strip():
                paragraphs.append(value)

        unit_name = "paragraph"
        unit_count = len(paragraphs)
        if unit_count == 0:
            selected_start = selected_end = None
            rendered = ""
        else:
            if start > unit_count:
                raise ValueError(
                    f"start exceeds document paragraph count ({unit_count})"
                )
            selected_start = start
            selected_end = min(end if end is not None else unit_count, unit_count)
            rendered = "\n".join(paragraphs[selected_start - 1:selected_end])

        format_name = "docx"

    elif suffix in DOCUMENT_TEXT_EXTENSIONS:
        try:
            text_value = target.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Plain-text document is not valid UTF-8") from exc

        lines = text_value.splitlines()
        unit_name = "line"
        unit_count = len(lines)
        if unit_count == 0:
            selected_start = selected_end = None
            rendered = ""
        else:
            if start > unit_count:
                raise ValueError(f"start exceeds document line count ({unit_count})")
            selected_start = start
            selected_end = min(end if end is not None else unit_count, unit_count)
            rendered = "\n".join(lines[selected_start - 1:selected_end])

        format_name = "text"

    else:
        raise ValueError(
            "Unsupported document type. Supported: PDF, DOCX, and UTF-8 text formats"
        )

    original_length = len(rendered)
    content = rendered[:max_chars]
    stat = target.stat()
    return {
        "path": _relative_path(target, root),
        "format": format_name,
        "unit": unit_name,
        "unit_count": unit_count,
        "selected_start": selected_start,
        "selected_end": selected_end,
        "has_more_units": bool(
            selected_end is not None and selected_end < unit_count
        ),
        "content": content,
        "truncated": original_length > max_chars,
        "original_length": original_length,
        "sha256": _file_sha256(target),
        "mtime": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        "size": stat.st_size,
    }


WORKSPACE_MUTATION_LOCK = RLock()


def workspace_mutation(function):
    @wraps(function)
    def locked(*args, **kwargs):
        with WORKSPACE_MUTATION_LOCK:
            checkpoint()
            return function(*args, **kwargs)
    return locked


def workspace_roots_get() -> dict[str, Any]:
    return workspace_registry_status(workspace_config_path(), PLA_ROOT)


@workspace_mutation
def workspace_root_upsert(
    name: str,
    path: str,
    read: bool,
    write: bool,
    execute: bool,
    expected_sha256: str | None,
) -> dict[str, Any]:
    return workspace_registry_upsert(
        workspace_config_path(),
        PLA_ROOT,
        name=name,
        path=path,
        read=read,
        write=write,
        execute=execute,
        expected_sha256=expected_sha256,
    )


@workspace_mutation
def workspace_root_remove(
    name: str,
    expected_sha256: str | None,
) -> dict[str, Any]:
    return workspace_registry_remove(
        workspace_config_path(),
        PLA_ROOT,
        name=name,
        expected_sha256=expected_sha256,
    )


@workspace_mutation
def write_text(
    path: str, content: str, expected_sha256: str | None = None,
    root: str = "workspace", encoding: str = "auto",
) -> dict[str, Any]:
    target = safe_path(path, root, "write")
    _validate_expected_sha256(target, expected_sha256, root)
    from tooling.text_encoding import decode_source, encode_source
    if target.exists():
        _, detected, bom = decode_source(target.read_bytes(), encoding)
        if detected != "utf-8" and expected_sha256 is None:
            raise ValueError("expected_sha256 is required for non-UTF-8 edits")
    else:
        detected, bom = encoding, False
    raw = encode_source(content, detected, bom)
    _validate_expected_sha256(target, expected_sha256, root)
    _atomic_write_bytes(target, raw)
    _remove_cached_bytecode(target)
    return {
        "path": _relative_path(target, root),
        "characters_written": len(content),
        "sha256": _file_sha256(target),
    }


_NEWLINE_PATTERN = re.compile(r"\r\n|\r|\n")
MAX_STRUCTURED_EDITS = 128
MAX_EDIT_OUTPUT_CHARACTERS = 16_000_000


def _exact_replace(text: str, old: str, new: str, count: int = 1,
                   *, expected_matches: int | None = None) -> tuple[str, int, int]:
    """Match logical newlines while preserving the original bytes outside edits."""
    if not isinstance(old, str) or not old or not isinstance(new, str):
        raise ValueError("old must be a non-empty string and new must be a string")
    if type(count) is not int:
        raise ValueError("count must be an integer")
    pattern = re.compile(r"(?:\r\n|\r|\n)".join(
        re.escape(part) for part in _NEWLINE_PATTERN.split(old)
    ))
    matches = sum(1 for _ in pattern.finditer(text))
    if not matches:
        raise TextMatchError("Target text not found", matches_found=0,
                             expected_matches=expected_matches)
    if expected_matches is not None and matches != expected_matches:
        raise TextMatchError(
            f"Expected {expected_matches} exact matches, found {matches}",
            matches_found=matches, expected_matches=expected_matches,
        )
    replacements = matches if count < 0 else min(matches, count)
    if not replacements:
        return text, matches, 0
    default_newline = _NEWLINE_PATTERN.search(text)
    fallback = default_newline.group() if default_newline else "\n"

    def replacement(match):
        endings = iter(m.group() for m in _NEWLINE_PATTERN.finditer(match.group()))
        # Reuse the matched region's line endings, then its first style.
        first = _NEWLINE_PATTERN.search(match.group())
        local_newline = first.group() if first else fallback
        return _NEWLINE_PATTERN.sub(lambda _: next(endings, local_newline), new)

    updated = pattern.sub(replacement, text, count=replacements)
    return updated, matches, replacements


def _structured_edit_size(edits: list[dict[str, Any]]) -> int:
    if not isinstance(edits, list) or not 1 <= len(edits) <= MAX_STRUCTURED_EDITS:
        raise ValueError("edits must contain 1–128 replacements")
    size = 0
    for edit in edits:
        if not isinstance(edit, dict) or not {"old", "new"} <= set(edit) or set(edit) - {"old", "new", "expected_matches"}:
            raise ValueError("Each edit requires old, new and optional expected_matches")
        old, new = edit["old"], edit["new"]
        expected = edit.get("expected_matches", 1)
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise ValueError("old must be a non-empty string and new must be a string")
        if type(expected) is not int or not 1 <= expected <= MAX_STRUCTURED_EDITS:
            raise ValueError("expected_matches must be an integer from 1 to 128")
        if "\x00" in old or "\x00" in new:
            raise ValueError("Binary edits are not supported")
        size += len(old) + len(new)
        if size > MAX_PATCH_CHARACTERS:
            raise ValueError("Total edit size exceeds 1,000,000 characters")
    return size


def _apply_structured_edits(original: str, edits: list[dict[str, Any]]) -> str:
    _structured_edit_size(edits)
    if "\x00" in original:
        raise ValueError("Binary edits are not supported")
    updated = original
    for index, edit in enumerate(edits, 1):
        expected = edit.get("expected_matches", 1)
        # Conservative expansion bound before allocating the changed text.
        if len(updated) + 2 * expected * len(edit["new"]) > MAX_EDIT_OUTPUT_CHARACTERS:
            raise ValueError("Edited file exceeds size limit")
        try:
            updated, _, _ = _exact_replace(
                updated, edit["old"], edit["new"], expected, expected_matches=expected,
            )
        except TextMatchError as exc:
            raise TextMatchError(
                f"Edit {index}: {exc}", matches_found=exc.matches_found,
                expected_matches=expected, edit_index=index,
            ) from exc
    return updated


@workspace_mutation
def replace_text(
    path: str,
    old: str,
    new: str,
    count: int = 1,
    expected_sha256: str | None = None,
    root: str = "workspace",
    encoding: str = "auto",
) -> dict[str, Any]:
    target = safe_path(path, root, "write")
    if not target.exists():
        raise ValueError(f"File does not exist: {path}")
    if not target.is_file():
        raise ValueError(f"Not a file: {path}")
    _validate_expected_sha256(target, expected_sha256, root)
    from tooling.text_encoding import decode_source, encode_source
    original, detected, bom = decode_source(target.read_bytes(), encoding)
    if detected != "utf-8" and expected_sha256 is None:
        raise ValueError("expected_sha256 is required for non-UTF-8 edits")
    updated, matches, replacements = _exact_replace(original, old, new, count)
    _validate_expected_sha256(target, expected_sha256, root)
    if updated != original:
        _atomic_write_bytes(target, encode_source(updated, detected, bom))
        _remove_cached_bytecode(target)
    return {
        "path": _relative_path(target, root),
        "matches_found": matches,
        "replacements": replacements,
        "sha256": _file_sha256(target),
    }


def _search_match(path: str, line_number: int, line: str, needle: str,
                  case_sensitive: bool) -> dict[str, Any]:
    text = line.rstrip("\r\n")
    row = {"path": path, "line": line_number, "text": text}
    if len(text) > MAX_SEARCH_MATCH_TEXT:
        offset = (text if case_sensitive else text.casefold()).find(needle)
        start = max(0, min(max(0, offset - MAX_SEARCH_MATCH_TEXT // 4),
                           len(text) - MAX_SEARCH_MATCH_TEXT))
        row["text"] = text[start:start + MAX_SEARCH_MATCH_TEXT]
        row["text_truncated"] = True
    return row


def search_text(
    query: str,
    path: str = ".",
    glob: str | None = None,
    case_sensitive: bool = False,
    max_results: int = 100,
    root: str = "workspace",
    include_generated: bool = False,
) -> dict[str, Any]:
    """Bounded literal text search, with explicit incomplete results."""
    if not isinstance(query, str) or not query:
        raise ValueError("query must be a non-empty string")
    if type(max_results) is not int:
        raise TypeError("max_results must be an integer")
    if not 1 <= max_results <= MAX_SEARCH_RESULTS:
        raise ValueError(f"max_results must be between 1 and {MAX_SEARCH_RESULTS}")
    if glob is not None and (not isinstance(glob, str) or not glob):
        raise ValueError("glob must be a non-empty string when provided")
    if not isinstance(case_sensitive, bool) or not isinstance(include_generated, bool):
        raise TypeError("case_sensitive and include_generated must be booleans")

    # One immutable policy snapshot per read-only operation; every returned
    # file still undergoes resolved-path containment and protected-path checks.
    policy = root_policy(root)
    selected = policy.resolve(root, path)
    target = selected.target
    if not target.exists():
        raise ValueError(f"Path does not exist: {path}")
    if not target.is_file() and not target.is_dir():
        raise ValueError(f"Not a file or directory: {path}")
    deadline = time.monotonic() + SEARCH_TIMEOUT_SECONDS
    needle = query if case_sensitive else query.casefold()
    matches: list[dict[str, Any]] = []
    truncated = False
    incomplete = None
    skipped_count = 0
    skipped_examples: list[dict[str, str]] = []
    excluded_dirs = 0
    excluded = set() if include_generated else _SEARCH_GENERATED_DIRS - {
        part.casefold() for part in target.parts
    }
    output_chars = 0

    def expired() -> bool:
        checkpoint()
        return time.monotonic() >= deadline

    def skip(relative: str, reason: str) -> None:
        nonlocal skipped_count
        skipped_count += 1
        if len(skipped_examples) < 10:
            skipped_examples.append({"path": relative, "reason": reason})

    def add_matches(rows: list[dict[str, Any]]) -> None:
        nonlocal truncated, output_chars
        for row in rows:
            size = len(row["text"]) + len(row["path"])
            if len(matches) >= max_results or output_chars + size > MAX_SEARCH_OUTPUT_CHARS:
                truncated = True
                break
            matches.append(row)
            output_chars += size

    def finish() -> dict[str, Any]:
        result = {
            "status": "partial" if incomplete else "completed",
            "query": query, "path": selected.relative, "matches": matches,
            "match_count": len(matches), "truncated": truncated or bool(incomplete),
        }
        if incomplete:
            result.update(incomplete_reason=incomplete,
                          suggestion="Narrow path/glob or search a smaller file set.")
            if incomplete == "deadline":
                result["timeout"] = True
        if skipped_count:
            result["skipped_files"] = {"count": skipped_count, "examples": skipped_examples}
        if excluded_dirs:
            result["excluded_generated_directories"] = excluded_dirs
        return result

    executable = shutil.which("rg")
    if executable is None:
        files_scanned = 0
        bytes_scanned = 0

        def walk_error(exc):
            nonlocal incomplete
            incomplete = incomplete or "unreadable_scope"

        def fallback_files():
            nonlocal excluded_dirs, incomplete
            if target.is_file():
                yield target
                return
            for directory, dirnames, filenames in os.walk(
                    target, followlinks=False, onerror=walk_error):
                if expired():
                    incomplete = "deadline"
                    return
                kept = []
                for name in dirnames:
                    if expired():
                        incomplete = "deadline"
                        return
                    if name.startswith("."):
                        continue
                    if name.casefold() in excluded:
                        excluded_dirs += 1
                        continue
                    child = Path(directory) / name
                    if child.is_symlink():
                        continue
                    try:
                        policy.resolve(root, str(child))
                    except (ValueError, OSError, RuntimeError):
                        continue
                    kept.append(name)
                dirnames[:] = kept
                for filename in filenames:
                    if expired():
                        incomplete = "deadline"
                        return
                    if not filename.startswith("."):
                        yield Path(directory) / filename

        for candidate in fallback_files():
            if expired():
                incomplete = "deadline"
                break
            if candidate.is_symlink():
                continue
            try:
                resolved = policy.resolve(root, str(candidate))
            except (ValueError, OSError, RuntimeError):
                continue
            relative = resolved.relative
            if glob is not None and not Path(relative).match(glob):
                continue
            if files_scanned >= MAX_SEARCH_FILES or bytes_scanned >= MAX_SEARCH_TOTAL_BYTES:
                incomplete = "scan_budget"
                break
            files_scanned += 1
            pending_matches = []
            skip_reason = None
            file_bytes = 0
            pending_overflow = False
            pending_chars = 0
            try:
                with resolved.target.open("rb") as handle:
                    line_number = 0
                    while True:
                        if expired():
                            incomplete = "deadline"
                            skip_reason = "deadline"
                            break
                        raw_line = handle.readline(MAX_SEARCH_LINE_BYTES + 1)
                        if not raw_line:
                            break
                        line_number += 1
                        file_bytes += len(raw_line)
                        bytes_scanned += len(raw_line)
                        if bytes_scanned > MAX_SEARCH_TOTAL_BYTES:
                            incomplete = "scan_budget"
                            skip_reason = "scan_budget"
                            break
                        if len(raw_line) > MAX_SEARCH_LINE_BYTES:
                            skip_reason = "line_size_limit"
                            incomplete = incomplete or "file_limit"
                            break
                        if file_bytes > MAX_SEARCH_FILE_BYTES:
                            skip_reason = "file_size_limit"
                            incomplete = incomplete or "file_limit"
                            break
                        if b"\x00" in raw_line:
                            skip_reason = "binary_content"
                            break
                        try:
                            line = raw_line.decode("utf-8")
                        except UnicodeError:
                            skip_reason = "invalid_utf8"
                            break
                        haystack = line if case_sensitive else line.casefold()
                        if needle not in haystack:
                            continue
                        # Validate the entire bounded file before exposing any
                        # matches, including when the result cap is reached.
                        if len(matches) + len(pending_matches) >= max_results:
                            pending_overflow = True
                            continue
                        row = _search_match(relative, line_number, line, needle, case_sensitive)
                        size = len(row["text"]) + len(row["path"])
                        if output_chars + pending_chars + size > MAX_SEARCH_OUTPUT_CHARS:
                            pending_overflow = True
                            continue
                        pending_matches.append(row)
                        pending_chars += size
            except OSError:
                skip_reason = "unreadable"
                incomplete = incomplete or "unreadable_scope"
            if skip_reason:
                skip(relative, skip_reason)
                if incomplete in {"deadline", "scan_budget"}:
                    break
                continue
            add_matches(pending_matches)
            truncated = truncated or pending_overflow
            if truncated:
                break
        return finish()

    command = [executable, "--json", "--color", "never", "--fixed-strings"]
    if not case_sensitive:
        command.append("--ignore-case")
    if glob is not None:
        command.extend(["--glob", glob])
    if target.is_dir():
        for name in sorted(excluded):
            command.extend(["--glob", f"!**/{name}/**"])
    command.extend(["--", query, str(target)])

    # Drain stderr into a temporary file rather than leaving an unread PIPE
    # that can block ripgrep before it closes stdout.
    with tempfile.TemporaryFile() as error_log:
        process = subprocess.Popen(
            command, cwd=policy.resolve(root, ".").target,
            stdout=subprocess.PIPE, stderr=error_log,
            text=True, encoding="utf-8", errors="replace", shell=False,
        )
        context = CURRENT.get()
        if context:
            context.register(process)
        timed_out = [False]

        def kill_process() -> None:
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass

        def kill_on_timeout() -> None:
            timed_out[0] = True
            kill_process()

        timer = Timer(max(0, deadline - time.monotonic()), kill_on_timeout)
        timer.start()
        try:
            assert process.stdout is not None
            while True:
                if expired():
                    incomplete = "deadline"
                    kill_process()
                    break
                line = process.stdout.readline(4 * MAX_SEARCH_LINE_BYTES + 1)
                if not line:
                    break
                if len(line) > 4 * MAX_SEARCH_LINE_BYTES:
                    incomplete = "backend_output_limit"
                    kill_process()
                    break
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError("invalid ripgrep event")
                    if event.get("type") != "match":
                        continue
                    data = event["data"]
                    raw_path = data["path"].get("text")
                    line_number = data["line_number"]
                    line_text = data["lines"].get("text")
                    if raw_path is None or line_text is None:
                        incomplete = incomplete or "backend_error"
                        continue
                    if not isinstance(raw_path, str) or type(line_number) is not int or not isinstance(line_text, str):
                        raise ValueError("invalid ripgrep match")
                except (ValueError, KeyError, TypeError, AttributeError):
                    incomplete = "deadline" if timed_out[0] else "backend_error"
                    kill_process()
                    break
                try:
                    matched = policy.resolve(root, str(Path(raw_path).resolve()))
                except ValueError:
                    kill_process()
                    raise ValueError(f"ripgrep returned a path outside root {root!r}")
                add_matches([_search_match(matched.relative, line_number,
                                            line_text, needle, case_sensitive)])
                if truncated:
                    kill_process()
                    break
            process.wait(timeout=5)
        finally:
            timer.cancel()
            if context:
                context.unregister(process)
            kill_process()
            process.wait(timeout=5)
            if process.stdout is not None:
                process.stdout.close()
        if timed_out[0]:
            incomplete = "deadline"
        if not truncated and not incomplete and process.returncode not in {0, 1}:
            # Retain verified matches, but explicitly signal incomplete coverage.
            incomplete = "backend_error"
        result = finish()
        if target.is_dir() and excluded:
            result["generated_scope_exclusions"] = sorted(excluded)
        return result


def _validate_process_env(env: dict[str, str] | None) -> dict[str, str]:
    overrides = validate_env_overrides(env)
    result = os.environ.copy()
    result.update(overrides)
    return result


def run_process(
    program: str,
    args: list[str] | None = None,
    cwd: str = ".",
    timeout: int = 120,
    workdir: str | None = None,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    root: str = "workspace",
    backend: Literal[
        "default",
        "in_process",
        "candidate_runner",
        "shadow_candidate",
        "canary_candidate",
    ] = "default",
) -> dict[str, Any]:
    args = [] if args is None else args
    if not isinstance(args, list) or any(not isinstance(item, str) for item in args):
        raise TypeError("args must be an array of strings")
    if stdin is not None and not isinstance(stdin, str):
        raise TypeError("stdin must be null or a string")
    if backend not in {
        "default",
        "in_process",
        "candidate_runner",
        "shadow_candidate",
        "canary_candidate",
    }:
        raise ValueError(
            "backend must be 'default', 'in_process', 'candidate_runner', "
            "'shadow_candidate', or 'canary_candidate'"
        )
    if workdir is not None:
        if cwd != "." and cwd != workdir:
            raise ValueError("Provide either cwd or workdir, not conflicting values")
        cwd = workdir
    program_name = Path(program).name.lower()
    require_allowed_program(program)
    semantic = classify_command(program, args)
    steering = steer_run_process(program, args, root)
    if steering is not None:
        steering.setdefault("command_semantic", semantic.to_dict())
        return steering
    working_directory = safe_path(cwd, root, "execute")
    if not working_directory.exists():
        raise ValueError(f"Working directory does not exist: {cwd}")
    if not working_directory.is_dir():
        raise ValueError(f"Not a directory: {cwd}")
    timeout = max(1, min(timeout, 300))
    command = [program, *args]
    if program_name in {"pytest", "pytest.exe"} and Path(program).name == program:
        # A frozen Desktop's sys.executable is pla-runtime.exe, not Python.
        # Explicit pytest executable paths are respected rather than rewritten.
        interpreter = "python" if getattr(sys, "frozen", False) else sys.executable
        command = [interpreter, "-m", "pytest", *args]
    relative_cwd = _relative_path(working_directory, root)
    resolved_backend = (
        "production_runner"
        if backend == "default"
        else "default"
        if backend == "in_process"
        else backend
    )
    permissions = ExecutionPermissionEnvelope(
        selected_root=root,
        cwd=relative_cwd,
        route="generic_process",
        program_policy="allowlisted_program",
        semantic_domain=semantic.domain,
        semantic_action=semantic.action,
        semantic_risk_level=semantic.risk_level,
        semantic_effect_class=semantic.effect_class,
        network_intent=semantic.network_intent,
        semantic_confidence=semantic.confidence,
        execution_policy_id="generic_allowed",
        execution_policy_version="1",
    )
    try:
        result = run_oneshot(ExecutionRequest(
            command=tuple(command),
            cwd=working_directory,
            timeout=timeout,
            env=_validate_process_env(env),
            env_overrides=validate_env_overrides(env),
            stdin=stdin,
            text=True,
            backend_preference=resolved_backend,
            permissions=permissions,
        ))
        stdout = truncate_text(result.stdout)
        stderr = truncate_text(result.stderr)
        response = {
            "output_capture": output_capture_info(result.stdout, result.stderr),
            "program": program,
            "args": args,
            "cwd": relative_cwd,
            "returncode": result.returncode,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
            "command_semantic": semantic.to_dict(),
            "execution_trace": current_trace(),
            "execution_request_id": getattr(result, "_pla_execution_request_id", None),
            "backend_preference": backend,
            "resolved_backend_preference": resolved_backend,
            "runner": execution_result_runner_metadata(result),
        }
        shadow = execution_result_shadow_metadata(result)
        if shadow is not None:
            response["shadow"] = shadow
        canary = execution_result_canary_metadata(result)
        if canary is not None:
            response["canary"] = canary
        production = execution_result_production_metadata(result)
        if production is not None:
            response["production"] = production
        if result.returncode != 0 or response["output_capture"]["status"] == "incomplete":
            response["retry_safe"] = False
        return response
    except subprocess.TimeoutExpired as exc:
        stdout = truncate_text(_decode_process_output(exc.stdout))
        stderr = truncate_text(_decode_process_output(exc.stderr))
        response = {
            "output_capture": output_capture_info(exc.stdout, exc.stderr),
            "retry_safe": False,
            "program": program,
            "args": args,
            "cwd": _relative_path(working_directory, root),
            "timeout": True,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
            "command_semantic": semantic.to_dict(),
            "execution_trace": current_trace(),
            "execution_request_id": getattr(exc, "_pla_execution_request_id", None),
            "backend_preference": backend,
            "resolved_backend_preference": resolved_backend,
            "runner": execution_result_runner_metadata(exc),
        }
        shadow = execution_result_shadow_metadata(exc)
        if shadow is not None:
            response["shadow"] = shadow
        canary = execution_result_canary_metadata(exc)
        if canary is not None:
            response["canary"] = canary
        production = execution_result_production_metadata(exc)
        if production is not None:
            response["production"] = production
        return response


def recover_run_process_result(
    arguments: dict[str, Any],
    runner_response: dict[str, Any],
    *,
    task_id: str,
    execution_request_id: str,
) -> dict[str, Any]:
    """Rebuild one run_process result from a completed production Runner record.

    This is used only by TaskStore restart recovery. It never submits or replays a
    command; it formats an already-completed Runner response using the same public
    shape as run_process.
    """

    if not isinstance(arguments, dict):
        raise TypeError("arguments must be an object")
    program = arguments.get("program")
    args = arguments.get("args") or []
    if not isinstance(program, str) or not program:
        raise ValueError("recovered run_process request has no program")
    if not isinstance(args, list) or any(not isinstance(item, str) for item in args):
        raise ValueError("recovered run_process request has invalid args")
    root = arguments.get("root", "workspace")
    cwd = arguments.get("cwd", ".")
    workdir = arguments.get("workdir")
    if workdir is not None:
        cwd = workdir
    working_directory = safe_path(cwd, root, "execute")
    relative_cwd = _relative_path(working_directory, root)
    semantic = classify_command(program, args)
    runner = runner_response.get("runner")
    if not isinstance(runner, dict):
        raise ValueError("recovered Runner response omitted runner metadata")
    raw_stdout = runner_output_text(runner_response.get("stdout"))
    raw_stderr = runner_output_text(runner_response.get("stderr"))
    stdout = truncate_text(raw_stdout)
    stderr = truncate_text(raw_stderr)
    response: dict[str, Any] = {
        "output_capture": output_capture_info(raw_stdout, raw_stderr),
        "program": program,
        "args": args,
        "cwd": relative_cwd,
        "stdout": stdout["content"],
        "stderr": stderr["content"],
        "stdout_truncated": stdout["truncated"],
        "stderr_truncated": stderr["truncated"],
        "stdout_original_length": stdout["original_length"],
        "stderr_original_length": stderr["original_length"],
        "command_semantic": semantic.to_dict(),
        "execution_trace": {"task_id": task_id},
        "execution_request_id": execution_request_id,
        "backend_preference": arguments.get("backend", "default"),
        "resolved_backend_preference": "production_runner",
        "runner": dict(runner),
        "production": {
            "status": "recovered_after_http_restart",
            "execution_request_id": execution_request_id,
            "runner": dict(runner),
        },
    }
    if runner_response.get("timeout") is True:
        response["timeout"] = True
    else:
        returncode = runner_response.get("returncode")
        if isinstance(returncode, bool) or not isinstance(returncode, int):
            raise ValueError("recovered Runner response omitted returncode")
        response["returncode"] = returncode
    if response.get("timeout") or response.get("returncode", 0) != 0 or response["output_capture"]["status"] == "incomplete":
        response["retry_safe"] = False
    return response


def run_confirmed_external_process(
    program: str,
    args: list[str] | None = None,
    cwd: str = ".",
    timeout: int = 120,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    """Execute one confirmed semantic external-write without generic steering."""

    args = [] if args is None else args
    if not isinstance(args, list) or any(not isinstance(item, str) for item in args):
        raise TypeError("args must be an array of strings")
    if stdin is not None and not isinstance(stdin, str):
        raise TypeError("stdin must be null or a string")
    program_name = Path(program).name.lower()
    require_allowed_program(program)
    semantic = classify_command(program, args)
    execution_policy = evaluate_semantic_execution(semantic)
    if execution_policy is None or execution_policy.policy_id != "semantic_external_write":
        raise ValueError(
            "runtime.external_process only accepts commands classified by semantic_external_write policy"
        )
    working_directory = safe_path(cwd, root, "execute")
    if not working_directory.exists() or not working_directory.is_dir():
        raise ValueError(f"Working directory does not exist or is not a directory: {cwd}")
    timeout = max(1, min(timeout, 300))
    command = [program, *args]
    relative_cwd = _relative_path(working_directory, root)
    permissions = ExecutionPermissionEnvelope(
        selected_root=root,
        cwd=relative_cwd,
        route="generic_process",
        program_policy="allowlisted_program",
        confirmation_required=True,
        confirmation_supplied=True,
        semantic_domain=semantic.domain,
        semantic_action=semantic.action,
        semantic_risk_level=semantic.risk_level,
        semantic_effect_class=semantic.effect_class,
        network_intent=semantic.network_intent,
        semantic_confidence=semantic.confidence,
        execution_policy_id=execution_policy.policy_id,
        execution_policy_version=execution_policy.policy_version,
    )
    try:
        result = run_oneshot(ExecutionRequest(
            command=tuple(command),
            cwd=working_directory,
            timeout=timeout,
            env=_validate_process_env(env),
            stdin=stdin,
            text=True,
            permissions=permissions,
        ))
        stdout = truncate_text(result.stdout)
        stderr = truncate_text(result.stderr)
        return {
            **_process_capture_fields(result.stdout, result.stderr, failed=result.returncode != 0),
            "program": program,
            "args": args,
            "cwd": relative_cwd,
            "returncode": result.returncode,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
            "command_semantic": semantic.to_dict(),
            "execution_policy": execution_policy.to_dict(),
            "execution_trace": current_trace(),
            "runner": runner_metadata(),
            "confirmation_required": True,
            "confirmation_supplied": True,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = truncate_text(_decode_process_output(exc.stdout))
        stderr = truncate_text(_decode_process_output(exc.stderr))
        return {
            **_process_capture_fields(exc.stdout, exc.stderr, failed=True),
            "program": program,
            "args": args,
            "cwd": relative_cwd,
            "timeout": True,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
            "command_semantic": semantic.to_dict(),
            "execution_policy": execution_policy.to_dict(),
            "execution_trace": current_trace(),
            "runner": runner_metadata(),
            "confirmation_required": True,
            "confirmation_supplied": True,
        }

def _run_confirmed_local_semantic_process(
    *,
    capability_name: str,
    program: str,
    args: list[str] | None,
    cwd: str,
    timeout: int,
    env: dict[str, str] | None,
    stdin: str | None,
    root: str,
    semantic_kind: str,
) -> dict[str, Any]:
    """Execute one confirmed local mutation after a second semantic check."""

    args = [] if args is None else args
    if not isinstance(args, list) or any(not isinstance(item, str) for item in args):
        raise TypeError("args must be an array of strings")
    if stdin is not None and not isinstance(stdin, str):
        raise TypeError("stdin must be null or a string")
    program_name = Path(program).name.lower()
    require_allowed_program(program)

    semantic = classify_command(program, args)
    expected_policy_id = {
        "environment_change": "environment_change",
        "high_risk_git_local": "high_risk_local_git",
    }.get(semantic_kind)
    if expected_policy_id is None:
        raise ValueError(f"Unsupported confirmed local semantic kind: {semantic_kind}")
    execution_policy = evaluate_semantic_execution(semantic)
    if execution_policy is None or execution_policy.policy_id != expected_policy_id:
        raise ValueError(
            f"{capability_name} does not accept command semantic "
            f"{semantic.domain}:{semantic.action}:{semantic.effect_class}:{semantic.risk_level}"
        )

    working_directory = safe_path(cwd, root, "execute")
    if not working_directory.exists() or not working_directory.is_dir():
        raise ValueError(f"Working directory does not exist or is not a directory: {cwd}")
    timeout = max(1, min(timeout, 300))
    command = [program, *args]
    relative_cwd = _relative_path(working_directory, root)
    permissions = ExecutionPermissionEnvelope(
        selected_root=root,
        cwd=relative_cwd,
        route="generic_process",
        program_policy="allowlisted_program",
        confirmation_required=True,
        confirmation_supplied=True,
        semantic_domain=semantic.domain,
        semantic_action=semantic.action,
        semantic_risk_level=semantic.risk_level,
        semantic_effect_class=semantic.effect_class,
        network_intent=semantic.network_intent,
        semantic_confidence=semantic.confidence,
        execution_policy_id=execution_policy.policy_id,
        execution_policy_version=execution_policy.policy_version,
    )
    try:
        result = run_oneshot(ExecutionRequest(
            command=tuple(command),
            cwd=working_directory,
            timeout=timeout,
            env=_validate_process_env(env),
            stdin=stdin,
            text=True,
            permissions=permissions,
        ))
        stdout = truncate_text(result.stdout)
        stderr = truncate_text(result.stderr)
        return {
            **_process_capture_fields(result.stdout, result.stderr, failed=result.returncode != 0),
            "program": program,
            "args": args,
            "cwd": relative_cwd,
            "returncode": result.returncode,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
            "command_semantic": semantic.to_dict(),
            "execution_policy": execution_policy.to_dict(),
            "execution_trace": current_trace(),
            "runner": runner_metadata(),
            "confirmation_required": True,
            "confirmation_supplied": True,
            "confirmation_capability": capability_name,
        }
    except subprocess.TimeoutExpired as exc:
        stdout = truncate_text(_decode_process_output(exc.stdout))
        stderr = truncate_text(_decode_process_output(exc.stderr))
        return {
            **_process_capture_fields(exc.stdout, exc.stderr, failed=True),
            "program": program,
            "args": args,
            "cwd": relative_cwd,
            "timeout": True,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
            "command_semantic": semantic.to_dict(),
            "execution_policy": execution_policy.to_dict(),
            "execution_trace": current_trace(),
            "runner": runner_metadata(),
            "confirmation_required": True,
            "confirmation_supplied": True,
            "confirmation_capability": capability_name,
        }


def run_confirmed_environment_process(
    program: str,
    args: list[str] | None = None,
    cwd: str = ".",
    timeout: int = 120,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    return _run_confirmed_local_semantic_process(
        capability_name="runtime.environment_process",
        program=program,
        args=args,
        cwd=cwd,
        timeout=timeout,
        env=env,
        stdin=stdin,
        root=root,
        semantic_kind="environment_change",
    )


def run_confirmed_local_mutation_process(
    program: str,
    args: list[str] | None = None,
    cwd: str = ".",
    timeout: int = 120,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    return _run_confirmed_local_semantic_process(
        capability_name="runtime.local_mutation_process",
        program=program,
        args=args,
        cwd=cwd,
        timeout=timeout,
        env=env,
        stdin=stdin,
        root=root,
        semantic_kind="high_risk_git_local",
    )


def session_open(
    program: str,
    args: list[str] | None = None,
    cwd: str = ".",
    workdir: str | None = None,
    env: dict[str, str] | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    """Compatibility wrapper around the stable persistent-session store."""

    if workdir is not None:
        if cwd != "." and cwd != workdir:
            raise ValueError("Provide either cwd or workdir, not conflicting values")
        cwd = workdir
    return SESSION_MANAGER.open(
        program=program,
        args=args,
        cwd=cwd,
        env=env,
        root=root,
    )


def session_read(
    session_id: str,
    cursor: int = 0,
    wait_seconds: float = 0,
) -> dict[str, Any]:
    """Read incremental output and state from one PLA-owned session."""

    return SESSION_MANAGER.read(
        session_id,
        cursor=cursor,
        wait_seconds=wait_seconds,
    )


def session_write(
    session_id: str,
    input_text: str,
    append_newline: bool = False,
) -> dict[str, Any]:
    """Write UTF-8 input to one PLA-owned persistent session."""

    if not isinstance(append_newline, bool):
        raise TypeError("append_newline must be a boolean")
    payload = input_text + ("\n" if append_newline else "")
    return SESSION_MANAGER.write(session_id, payload)


def session_close(session_id: str) -> dict[str, Any]:
    """Close one PLA-owned session and terminate its contained process tree."""

    return SESSION_MANAGER.close(session_id)


def _git_run(
    working_directory: Path,
    args: list[str],
    *,
    timeout: int = 30,
    allow_failure: bool = False,
    env: dict[str, str] | None = None,
    private_output: bool = False,
) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("git")
    if executable is None:
        raise RuntimeError("Git executable is unavailable")
    command = [
        executable,
        "-c", "core.fsmonitor=false",
        "-c", "core.quotepath=false",
        *args,
    ]
    common = {
        "cwd": working_directory,
        "capture_output": True,
        "text": True,
        "timeout": max(1, min(timeout, 60)),
        "shell": False,
        "env": env,
    }
    if CURRENT.get():
        if private_output:
            common["observe_output"] = False
        result = controlled_run(command, **common)
    else:
        result = subprocess.run(
            command, **common, encoding="utf-8", errors="replace"
        )
    if result.returncode != 0 and not allow_failure:
        message = (result.stderr or result.stdout).strip()
        if not message:
            message = f"git exited with code {result.returncode}"
        raise ValueError(message[:MAX_TEXT_CHARACTERS])
    return result


def _git_repo_context(cwd: str, root: str) -> tuple[Path, Path]:
    working_directory = safe_path(cwd, root, "execute")
    if not working_directory.exists():
        raise ValueError(f"Working directory does not exist: {cwd}")
    if not working_directory.is_dir():
        raise ValueError(f"Not a directory: {cwd}")
    probe = _git_run(
        working_directory,
        ["rev-parse", "--show-toplevel"],
        allow_failure=True,
    )
    if probe.returncode != 0:
        raise ValueError("Working directory is not inside a Git repository")
    repo_root = Path(probe.stdout.strip()).resolve()
    try:
        root_policy(root).resolve(root, str(repo_root), "read")
    except ValueError as exc:
        raise ValueError("Git repository root is outside the selected root") from exc
    return working_directory, repo_root


def _git_resolve_commit(working_directory: Path, revision: str) -> str:
    if not isinstance(revision, str) or not revision:
        raise ValueError("revision must be a non-empty string")
    if len(revision) > 256:
        raise ValueError("revision cannot exceed 256 characters")
    if revision.startswith("-") or "\x00" in revision or "\n" in revision or "\r" in revision:
        raise ValueError("revision is not allowed")
    result = _git_run(
        working_directory,
        ["rev-parse", "--verify", f"{revision}^{{commit}}"],
        allow_failure=True,
    )
    if result.returncode != 0:
        raise ValueError(f"Revision does not resolve to a commit: {revision}")
    resolved = result.stdout.strip()
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", resolved):
        raise ValueError("Git returned an invalid commit id")
    return resolved.lower()


def git_status(cwd: str = ".", root: str = "workspace") -> dict[str, Any]:
    """Return structured read-only Git status for a repository inside an allowed root."""
    working_directory, repo_root = _git_repo_context(cwd, root)

    branch_result = _git_run(
        working_directory,
        ["symbolic-ref", "--quiet", "--short", "HEAD"],
        allow_failure=True,
    )
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else None

    head_result = _git_run(
        working_directory,
        ["rev-parse", "--verify", "HEAD"],
        allow_failure=True,
    )
    head = head_result.stdout.strip() if head_result.returncode == 0 else None

    upstream_result = _git_run(
        working_directory,
        ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
        allow_failure=True,
    )
    upstream = upstream_result.stdout.strip() if upstream_result.returncode == 0 else None
    ahead = behind = None
    if upstream:
        counts = _git_run(
            working_directory,
            ["rev-list", "--left-right", "--count", f"HEAD...{upstream}"],
        ).stdout.strip().split()
        if len(counts) == 2:
            ahead, behind = int(counts[0]), int(counts[1])

    porcelain_result = _git_run(
        working_directory,
        [
            "-c", "status.relativePaths=false",
            "status", "--porcelain=v1", "-z", "--untracked-files=normal",
        ],
    )
    porcelain = porcelain_result.stdout
    if getattr(porcelain, "original_length", len(porcelain)) > len(porcelain):
        raise ValueError("Git status output exceeds the bounded process capture limit")

    records = porcelain.split("\0")
    files: list[dict[str, Any]] = []
    total_files = 0
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        if not record:
            continue
        if len(record) < 4 or record[2] != " ":
            raise ValueError("Unexpected git status porcelain record")
        code = record[:2]
        path = record[3:]
        item: dict[str, Any] = {
            "path": path,
            "code": code,
            "index_status": code[0],
            "worktree_status": code[1],
        }
        if code[0] in {"R", "C"} or code[1] in {"R", "C"}:
            if index >= len(records) or not records[index]:
                raise ValueError("Malformed rename/copy status record")
            item["original_path"] = records[index]
            index += 1
        total_files += 1
        if len(files) < MAX_SEARCH_RESULTS:
            files.append(item)

    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "branch": branch,
        "detached": branch is None,
        "head": head,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "clean": total_files == 0,
        "file_count": total_files,
        "files": files,
        "truncated": total_files > len(files),
    }


def git_diff(
    cwd: str = ".",
    staged: bool = False,
    path: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    """Return bounded read-only Git diff without external diff or textconv execution."""
    if not isinstance(staged, bool):
        raise TypeError("staged must be a boolean")
    if path is not None and (not isinstance(path, str) or not path):
        raise ValueError("path must be a non-empty string when provided")

    working_directory, repo_root = _git_repo_context(cwd, root)
    args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
    if staged:
        args.append("--cached")

    rendered_path = None
    if path is not None:
        target = safe_path(path, root, "read")
        try:
            repo_relative = target.relative_to(repo_root)
        except ValueError as exc:
            raise ValueError("Diff path is outside the selected Git repository") from exc
        rendered_path = _relative_path(target, root)
        args.extend(["--", repo_relative.as_posix()])

    result = _git_run(working_directory, args)
    diff = truncate_text(result.stdout)
    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "staged": staged,
        "path": rendered_path,
        "diff": diff["content"],
        "truncated": diff["truncated"],
        "original_length": diff["original_length"],
    }


def git_log(
    cwd: str = ".",
    limit: int = 20,
    path: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    """Return structured recent commit history without executing repository helpers."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100")
    if path is not None and (not isinstance(path, str) or not path):
        raise ValueError("path must be a non-empty string when provided")

    working_directory, repo_root = _git_repo_context(cwd, root)
    rendered_path = None
    args = [
        "log",
        f"--max-count={limit + 1}",
        "--date=iso-strict",
        "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%cI%x1f%s%x1e",
    ]
    if path is not None:
        target = safe_path(path, root, "read")
        try:
            repo_relative = target.relative_to(repo_root)
        except ValueError as exc:
            raise ValueError("Log path is outside the selected Git repository") from exc
        rendered_path = _relative_path(target, root)
        args.extend(["--", repo_relative.as_posix()])

    result = _git_run(working_directory, args)
    entries: list[dict[str, Any]] = []
    for raw_record in result.stdout.split("\x1e"):
        record = raw_record.strip("\r\n")
        if not record:
            continue
        fields = record.split("\x1f")
        if len(fields) != 7:
            raise ValueError("Unexpected git log record")
        commit, parents, author_name, author_email, authored_at, committed_at, subject = fields
        entries.append({
            "commit": commit,
            "parents": parents.split() if parents else [],
            "author_name": author_name,
            "author_email": author_email,
            "authored_at": authored_at,
            "committed_at": committed_at,
            "subject": subject,
        })

    truncated = len(entries) > limit
    entries = entries[:limit]
    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "path": rendered_path,
        "limit": limit,
        "entry_count": len(entries),
        "entries": entries,
        "truncated": truncated,
    }


def git_show(
    revision: str = "HEAD",
    cwd: str = ".",
    path: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    """Return commit metadata and a bounded patch for one verified commit."""
    if path is not None and (not isinstance(path, str) or not path):
        raise ValueError("path must be a non-empty string when provided")
    working_directory, repo_root = _git_repo_context(cwd, root)
    commit = _git_resolve_commit(working_directory, revision)

    metadata_result = _git_run(
        working_directory,
        [
            "show", "-s", "--date=iso-strict",
            "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%cI%x1f%s",
            commit,
        ],
    )
    fields = metadata_result.stdout.rstrip("\r\n").split("\x1f")
    if len(fields) != 7:
        raise ValueError("Unexpected git show metadata")
    shown_commit, parents, author_name, author_email, authored_at, committed_at, subject = fields

    args = [
        "show", "--format=", "--no-ext-diff", "--no-textconv", "--no-color",
        commit,
    ]
    rendered_path = None
    if path is not None:
        target = safe_path(path, root, "read")
        try:
            repo_relative = target.relative_to(repo_root)
        except ValueError as exc:
            raise ValueError("Show path is outside the selected Git repository") from exc
        rendered_path = _relative_path(target, root)
        args.extend(["--", repo_relative.as_posix()])

    patch_result = _git_run(working_directory, args)
    patch = truncate_text(patch_result.stdout)
    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "revision": revision,
        "commit": shown_commit,
        "parents": parents.split() if parents else [],
        "author_name": author_name,
        "author_email": author_email,
        "authored_at": authored_at,
        "committed_at": committed_at,
        "subject": subject,
        "path": rendered_path,
        "patch": patch["content"],
        "truncated": patch["truncated"],
        "original_length": patch["original_length"],
    }


class GitStageRequest(TypedDict):
    path: str
    expected_sha256: str


class AcceptanceCheckRequest(TypedDict):
    id: str
    description: str
    evidence_kinds: list[str]


class AcceptanceBindingRequest(TypedDict):
    check_id: str
    evidence_ids: list[str]


class FileSha256Verification(TypedDict):
    type: Literal["file_sha256"]
    path: str


class PytestVerification(TypedDict):
    type: Literal["pytest"]
    args: list[str]
    cwd: str
    timeout: int


VerificationSpec = FileSha256Verification | PytestVerification


@workspace_mutation
def git_stage(
    changes: list[GitStageRequest],
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    """Stage exact current bytes for explicit tracked or new regular files without clean filters."""
    if not isinstance(changes, list) or not 1 <= len(changes) <= 64:
        raise ValueError("changes must contain 1–64 explicit files")
    if not isinstance(expected_head, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", expected_head):
        raise ValueError("expected_head must be a full 40–64 character hexadecimal commit id")
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"path", "expected_sha256"}:
            raise ValueError("Each stage change requires exactly path and expected_sha256")
        if not isinstance(change["path"], str) or not change["path"]:
            raise ValueError("each stage path must be a non-empty string")
        expected = change["expected_sha256"]
        if not isinstance(expected, str) or not SHA256_PATTERN.fullmatch(expected):
            raise ValueError("expected_sha256 is required and must be 64 hexadecimal characters")

    working_directory, repo_root = _git_repo_context(cwd, root)
    root_base = root_policy(root).resolve(root, ".", "write").target.resolve()
    git_dir = Path(
        _git_run(working_directory, ["rev-parse", "--absolute-git-dir"]).stdout.strip()
    ).resolve()
    try:
        common = os.path.commonpath(
            (os.path.normcase(str(root_base)), os.path.normcase(str(git_dir)))
        )
    except ValueError as exc:
        raise ValueError("Git metadata directory is outside the selected root") from exc
    if common != os.path.normcase(str(root_base)):
        raise ValueError("Git metadata directory is outside the selected root")

    current_head = _git_resolve_commit(working_directory, "HEAD")
    if current_head != expected_head.lower():
        raise ValueError(
            f"HEAD changed since inspection: expected {expected_head.lower()}, current {current_head}"
        )
    for marker in (
        "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
        "rebase-merge", "rebase-apply", "sequencer",
    ):
        if (git_dir / marker).exists():
            raise ValueError(f"Structured stage is disabled while repository state {marker} exists")

    index_path = git_dir / "index"
    if not index_path.is_file():
        raise ValueError("Structured stage requires an existing Git index")
    lock_path = git_dir / "index.lock"
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError("Git index is locked by another operation") from exc

    candidate_path: Path | None = None
    lock_open = True
    try:
        snapshot = index_path.read_bytes()
        snapshot_sha = hashlib.sha256(snapshot).hexdigest()
        if _git_resolve_commit(working_directory, "HEAD") != current_head:
            raise ValueError("HEAD changed while acquiring the Git index lock")

        already_staged = [
            item
            for item in _git_run(
                working_directory,
                ["diff", "--cached", "--name-only", "-z", current_head],
            ).stdout.split("\x00")
            if item
        ]
        if already_staged:
            raise ValueError(
                "Git index already contains staged changes; commit or clear them before structured staging"
            )

        prepared: list[tuple[str, str, str, Path, str]] = []
        seen: set[str] = set()
        for change in changes:
            path = change["path"]
            target = safe_path(path, root, "read")
            if not target.exists() or not target.is_file():
                raise ValueError(f"Structured stage v1 requires an existing regular file: {path}")
            try:
                repo_relative = target.relative_to(repo_root)
            except ValueError as exc:
                raise ValueError(f"Stage path is outside the selected Git repository: {path}") from exc
            repo_path = repo_relative.as_posix()
            if repo_path in {"", "."}:
                raise ValueError("Stage paths must name explicit files, not the repository root")
            if repo_path in seen:
                raise ValueError(f"Duplicate stage path: {path}")
            seen.add(repo_path)
            _validate_expected_sha256(target, change["expected_sha256"], root)

            entry_result = _git_run(
                working_directory,
                ["ls-files", "--stage", "-z", "--", repo_path],
            )
            entries = [item for item in entry_result.stdout.split("\x00") if item]
            if entries:
                if len(entries) != 1 or "\t" not in entries[0]:
                    raise ValueError(
                        f"Structured stage supports only non-conflicted regular files: {path}"
                    )
                metadata, listed_path = entries[0].split("\t", 1)
                fields = metadata.split()
                if len(fields) != 3 or fields[2] != "0" or listed_path != repo_path:
                    raise ValueError(
                        f"Structured stage supports only non-conflicted regular files: {path}"
                    )
                mode, _old_oid, _stage = fields
                if mode not in {"100644", "100755"}:
                    raise ValueError(
                        f"Structured stage supports only regular files: {path}"
                    )
            else:
                ignored = _git_run(
                    working_directory,
                    ["check-ignore", "--quiet", "--", repo_path],
                    allow_failure=True,
                )
                if ignored.returncode == 0:
                    raise ValueError(
                        f"Structured stage refuses ignored untracked files: {path}"
                    )
                mode = (
                    "100644"
                    if os.name == "nt" or not (target.stat().st_mode & 0o111)
                    else "100755"
                )
            prepared.append(
                (repo_path, mode, change["expected_sha256"].lower(), target, _relative_path(target, root))
            )

        with tempfile.NamedTemporaryFile(
            dir=git_dir, prefix=".pla-stage-index-", suffix=".tmp", delete=False
        ) as candidate:
            candidate.write(snapshot)
            candidate.flush()
            os.fsync(candidate.fileno())
            candidate_path = Path(candidate.name)

        candidate_env = os.environ.copy()
        candidate_env["GIT_INDEX_FILE"] = str(candidate_path)
        update_args = ["update-index", "--add"]
        object_ids: dict[str, str] = {}
        for repo_path, mode, _expected, _target, _rendered in prepared:
            oid = _git_run(
                working_directory,
                ["hash-object", "-w", "--no-filters", "--", repo_path],
            ).stdout.strip().lower()
            if not re.fullmatch(r"[0-9a-f]{40,64}", oid):
                raise ValueError("Git returned an invalid blob id")
            object_ids[repo_path] = oid
            update_args.extend(["--cacheinfo", f"{mode},{oid},{repo_path}"])

        _git_run(working_directory, update_args, env=candidate_env)
        staged_paths = [
            item
            for item in _git_run(
                working_directory,
                ["diff", "--cached", "--name-only", "-z", current_head],
                env=candidate_env,
            ).stdout.split("\x00")
            if item
        ]
        expected_paths = [item[0] for item in prepared]
        if set(staged_paths) != set(expected_paths) or len(staged_paths) != len(expected_paths):
            raise ValueError(
                "Structured stage requires every selected file to differ from HEAD and no other staged paths"
            )

        tree = _git_run(working_directory, ["write-tree"], env=candidate_env).stdout.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
            raise ValueError("Git returned an invalid tree id")

        for _repo_path, _mode, expected, target, _rendered in prepared:
            _validate_expected_sha256(target, expected, root)
        if _git_resolve_commit(working_directory, "HEAD") != current_head:
            raise ValueError("HEAD changed during structured stage; Git index was not replaced")
        if hashlib.sha256(index_path.read_bytes()).hexdigest() != snapshot_sha:
            raise ValueError("Git index changed outside its lock; refusing to replace it")

        candidate_bytes = candidate_path.read_bytes()
        with os.fdopen(lock_fd, "wb", closefd=False) as lock_handle:
            lock_handle.write(candidate_bytes)
            lock_handle.flush()
            os.fsync(lock_handle.fileno())
        os.close(lock_fd)
        lock_open = False
        os.replace(lock_path, index_path)

        actual_staged = [
            item
            for item in _git_run(
                working_directory,
                ["diff", "--cached", "--name-only", "-z", current_head],
            ).stdout.split("\x00")
            if item
        ]
        if set(actual_staged) != set(expected_paths) or len(actual_staged) != len(expected_paths):
            raise RuntimeError("Structured stage could not verify the installed Git index")

        return {
            "status": "completed",
            "repo_root": _relative_path(repo_root, root),
            "cwd": _relative_path(working_directory, root),
            "head": current_head,
            "tree": tree,
            "paths": [item[4] for item in prepared],
            "file_count": len(prepared),
            "blobs": {
                item[4]: object_ids[item[0]]
                for item in prepared
            },
            "preflight": {
                "expected_head_matched": True,
                "expected_sha256_matched": True,
                "index_initially_clean": True,
                "regular_files_only": True,
                "new_files_allowed": True,
                "clean_filters_disabled": True,
                "index_lock_acquired": True,
                "mode": "raw_bytes_explicit_files",
            },
        }
    finally:
        if lock_open:
            os.close(lock_fd)
        lock_path.unlink(missing_ok=True)
        if candidate_path is not None:
            candidate_path.unlink(missing_ok=True)

@workspace_mutation
def git_remove(
    paths: list[str],
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    """Stage explicit tracked files that have already been removed from the worktree."""

    if not isinstance(paths, list) or not 1 <= len(paths) <= 64:
        raise ValueError("paths must contain 1–64 explicit files")
    if (
        not isinstance(expected_head, str)
        or not re.fullmatch(r"[0-9a-fA-F]{40,64}", expected_head)
    ):
        raise ValueError(
            "expected_head must be a full 40–64 character hexadecimal commit id"
        )
    if any(not isinstance(path, str) or not path for path in paths):
        raise ValueError("each remove path must be a non-empty string")
    if len(paths) != len(set(paths)):
        raise ValueError("remove paths must be unique")

    working_directory, repo_root = _git_repo_context(cwd, root)
    root_base = root_policy(root).resolve(root, ".", "write").target.resolve()
    git_dir = Path(
        _git_run(working_directory, ["rev-parse", "--absolute-git-dir"]).stdout.strip()
    ).resolve()
    try:
        common = os.path.commonpath(
            (os.path.normcase(str(root_base)), os.path.normcase(str(git_dir)))
        )
    except ValueError as exc:
        raise ValueError("Git metadata directory is outside the selected root") from exc
    if common != os.path.normcase(str(root_base)):
        raise ValueError("Git metadata directory is outside the selected root")

    current_head = _git_resolve_commit(working_directory, "HEAD")
    if current_head != expected_head.lower():
        raise ValueError(
            f"HEAD changed since inspection: expected {expected_head.lower()}, "
            f"current {current_head}"
        )
    for marker in (
        "MERGE_HEAD",
        "CHERRY_PICK_HEAD",
        "REVERT_HEAD",
        "BISECT_LOG",
        "rebase-merge",
        "rebase-apply",
        "sequencer",
    ):
        if (git_dir / marker).exists():
            raise ValueError(
                f"Structured remove is disabled while repository state {marker} exists"
            )

    index_path = git_dir / "index"
    if not index_path.is_file():
        raise ValueError("Structured remove requires an existing Git index")
    lock_path = git_dir / "index.lock"
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError("Git index is locked by another operation") from exc

    candidate_path: Path | None = None
    lock_open = True
    try:
        snapshot = index_path.read_bytes()
        snapshot_sha = hashlib.sha256(snapshot).hexdigest()
        if _git_resolve_commit(working_directory, "HEAD") != current_head:
            raise ValueError("HEAD changed while acquiring the Git index lock")

        already_staged = [
            item
            for item in _git_run(
                working_directory,
                ["diff", "--cached", "--name-only", "-z", current_head],
            ).stdout.split("\x00")
            if item
        ]
        if already_staged:
            raise ValueError(
                "Git index already contains staged changes; commit or clear them "
                "before structured remove"
            )

        prepared: list[tuple[str, str]] = []
        for path in paths:
            target = safe_path(path, root, "read")
            if target.exists():
                raise ValueError(
                    f"Structured remove requires the worktree file to be absent: {path}"
                )
            try:
                repo_relative = target.relative_to(repo_root)
            except ValueError as exc:
                raise ValueError(
                    f"Remove path is outside the selected Git repository: {path}"
                ) from exc
            repo_path = repo_relative.as_posix()
            if repo_path in {"", "."}:
                raise ValueError(
                    "Remove paths must name explicit files, not the repository root"
                )

            entry_result = _git_run(
                working_directory,
                ["ls-files", "--stage", "-z", "--", repo_path],
            )
            entries = [item for item in entry_result.stdout.split("\x00") if item]
            if len(entries) != 1 or "\t" not in entries[0]:
                raise ValueError(
                    f"Structured remove requires one tracked regular file: {path}"
                )
            metadata, listed_path = entries[0].split("\t", 1)
            fields = metadata.split()
            if (
                len(fields) != 3
                or fields[2] != "0"
                or listed_path != repo_path
                or fields[0] not in {"100644", "100755"}
            ):
                raise ValueError(
                    f"Structured remove supports only tracked regular files: {path}"
                )
            prepared.append((repo_path, _relative_path(target, root)))

        with tempfile.NamedTemporaryFile(
            dir=git_dir, prefix=".pla-remove-index-", suffix=".tmp", delete=False
        ) as candidate:
            candidate.write(snapshot)
            candidate.flush()
            os.fsync(candidate.fileno())
            candidate_path = Path(candidate.name)

        candidate_env = os.environ.copy()
        candidate_env["GIT_INDEX_FILE"] = str(candidate_path)
        expected_paths = [item[0] for item in prepared]
        _git_run(
            working_directory,
            ["update-index", "--remove", "--", *expected_paths],
            env=candidate_env,
        )

        staged_paths = [
            item
            for item in _git_run(
                working_directory,
                ["diff", "--cached", "--name-only", "-z", current_head],
                env=candidate_env,
            ).stdout.split("\x00")
            if item
        ]
        if set(staged_paths) != set(expected_paths) or len(staged_paths) != len(
            expected_paths
        ):
            raise ValueError(
                "Structured remove requires every selected file to be staged as "
                "deleted and no other staged paths"
            )

        status_output = _git_run(
            working_directory,
            ["diff", "--cached", "--name-status", "-z", current_head],
            env=candidate_env,
        ).stdout.split("\x00")
        pairs = [item for item in status_output if item]
        for index in range(0, len(pairs), 2):
            if index + 1 >= len(pairs):
                raise ValueError("Git returned malformed staged deletion metadata")
            if pairs[index] != "D" or pairs[index + 1] not in expected_paths:
                raise ValueError("Structured remove staged a non-deletion change")

        tree = _git_run(
            working_directory, ["write-tree"], env=candidate_env
        ).stdout.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
            raise ValueError("Git returned an invalid tree id")

        if _git_resolve_commit(working_directory, "HEAD") != current_head:
            raise ValueError(
                "HEAD changed during structured remove; Git index was not replaced"
            )
        if hashlib.sha256(index_path.read_bytes()).hexdigest() != snapshot_sha:
            raise ValueError(
                "Git index changed outside its lock; refusing to replace it"
            )

        candidate_bytes = candidate_path.read_bytes()
        with os.fdopen(lock_fd, "wb", closefd=False) as lock_handle:
            lock_handle.write(candidate_bytes)
            lock_handle.flush()
            os.fsync(lock_handle.fileno())
        os.close(lock_fd)
        lock_open = False
        os.replace(lock_path, index_path)

        actual_staged = [
            item
            for item in _git_run(
                working_directory,
                ["diff", "--cached", "--name-only", "-z", current_head],
            ).stdout.split("\x00")
            if item
        ]
        if set(actual_staged) != set(expected_paths) or len(actual_staged) != len(
            expected_paths
        ):
            raise RuntimeError(
                "Structured remove could not verify the installed Git index"
            )

        return {
            "status": "completed",
            "repo_root": _relative_path(repo_root, root),
            "cwd": _relative_path(working_directory, root),
            "head": current_head,
            "tree": tree,
            "paths": [item[1] for item in prepared],
            "file_count": len(prepared),
            "preflight": {
                "expected_head_matched": True,
                "index_initially_clean": True,
                "tracked_files_only": True,
                "worktree_files_absent": True,
                "index_lock_acquired": True,
                "mode": "explicit_tracked_deletions",
            },
        }
    finally:
        if lock_open:
            os.close(lock_fd)
        lock_path.unlink(missing_ok=True)
        if candidate_path is not None:
            candidate_path.unlink(missing_ok=True)


@workspace_mutation
def git_commit(
    message: str,
    paths: list[str],
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    """Commit an exact already-staged explicit-file set with an atomic HEAD compare-and-swap."""
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message must be a non-empty string")
    if len(message) > MAX_TEXT_CHARACTERS or "\x00" in message:
        raise ValueError(f"message must be at most {MAX_TEXT_CHARACTERS} characters and contain no NUL")
    if not isinstance(paths, list) or not 1 <= len(paths) <= 64:
        raise ValueError("paths must contain 1–64 explicit file paths")
    if any(not isinstance(path, str) or not path for path in paths):
        raise ValueError("each commit path must be a non-empty string")
    if not isinstance(expected_head, str) or not re.fullmatch(r"[0-9a-fA-F]{40,64}", expected_head):
        raise ValueError("expected_head must be a full 40–64 character hexadecimal commit id")

    working_directory, repo_root = _git_repo_context(cwd, root)
    root_base = root_policy(root).resolve(root, ".", "write").target.resolve()
    git_dir_result = _git_run(working_directory, ["rev-parse", "--absolute-git-dir"])
    git_dir = Path(git_dir_result.stdout.strip()).resolve()
    try:
        common = os.path.commonpath((os.path.normcase(str(root_base)), os.path.normcase(str(git_dir))))
    except ValueError as exc:
        raise ValueError("Git metadata directory is outside the selected root") from exc
    if common != os.path.normcase(str(root_base)):
        raise ValueError("Git metadata directory is outside the selected root")

    branch_result = _git_run(
        working_directory, ["symbolic-ref", "--quiet", "HEAD"], allow_failure=True,
    )
    if branch_result.returncode != 0:
        raise ValueError("Structured commit requires a named branch; detached HEAD is not allowed")
    branch_ref = branch_result.stdout.strip()
    if not branch_ref.startswith("refs/heads/"):
        raise ValueError("HEAD does not point to a local branch")
    branch = branch_ref.removeprefix("refs/heads/")

    current_head = _git_resolve_commit(working_directory, "HEAD")
    if current_head != expected_head.lower():
        raise ValueError(
            f"HEAD changed since inspection: expected {expected_head.lower()}, current {current_head}"
        )

    for marker in (
        "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
        "rebase-merge", "rebase-apply", "sequencer",
    ):
        if (git_dir / marker).exists():
            raise ValueError(f"Structured commit is disabled while repository state {marker} exists")

    repo_paths: list[str] = []
    rendered_paths: list[str] = []
    seen: set[str] = set()
    for path in paths:
        target = safe_path(path, root, "read")
        try:
            repo_relative = target.relative_to(repo_root)
        except ValueError as exc:
            raise ValueError(f"Commit path is outside the selected Git repository: {path}") from exc
        repo_path = repo_relative.as_posix()
        if repo_path in {"", "."}:
            raise ValueError("Commit paths must name explicit files, not the repository root")
        if repo_path in seen:
            raise ValueError(f"Duplicate commit path: {path}")
        seen.add(repo_path)
        repo_paths.append(repo_path)
        rendered_paths.append(_relative_path(target, root))

    staged_result = _git_run(
        working_directory,
        ["diff", "--cached", "--name-only", "-z", current_head],
    )
    staged_paths = [item for item in staged_result.stdout.split("\x00") if item]
    if set(staged_paths) != set(repo_paths) or len(staged_paths) != len(repo_paths):
        raise ValueError(
            "Staged paths must exactly match paths; stage only the intended explicit files before committing"
        )

    disallowed_result = _git_run(
        working_directory,
        ["diff", "--cached", "--name-only", "-z", "--diff-filter=CRTUXB", current_head],
    )
    disallowed = [item for item in disallowed_result.stdout.split("\x00") if item]
    if disallowed:
        raise ValueError(
            "Structured commit supports only explicit regular-file additions, modifications, or deletions; "
            f"unsupported staged paths: {', '.join(disallowed[:10])}"
        )

    unstaged_result = _git_run(
        working_directory,
        ["diff", "--name-only", "-z", "--", *repo_paths],
    )
    unstaged = [item for item in unstaged_result.stdout.split("\x00") if item]
    if unstaged:
        raise ValueError(
            "Selected paths still have unstaged changes; stage the exact intended content before committing"
        )

    tree = _git_run(working_directory, ["write-tree"]).stdout.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{40,64}", tree):
        raise ValueError("Git returned an invalid tree id")
    tree_paths_result = _git_run(
        working_directory,
        ["diff", "--name-only", "-z", current_head, tree],
    )
    tree_paths = [item for item in tree_paths_result.stdout.split("\x00") if item]
    if set(tree_paths) != set(repo_paths) or len(tree_paths) != len(repo_paths):
        raise RuntimeError("Git index changed during commit preflight; no branch ref was updated")

    commit = _git_run(
        working_directory,
        ["commit-tree", tree, "-p", current_head, "-m", message],
    ).stdout.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
        raise ValueError("Git returned an invalid commit id")

    update = _git_run(
        working_directory,
        ["update-ref", "-m", "PLA structured commit", branch_ref, commit, current_head],
        allow_failure=True,
    )
    if update.returncode != 0:
        raise ValueError(
            "HEAD changed while committing; branch ref was not updated. "
            "An unreachable commit object may remain and can be garbage-collected by Git."
        )
    if _git_resolve_commit(working_directory, "HEAD") != commit:
        raise RuntimeError("Structured commit could not verify the updated HEAD")

    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "branch": branch,
        "previous_head": current_head,
        "commit": commit,
        "tree": tree,
        "subject": message.splitlines()[0],
        "paths": rendered_paths,
        "file_count": len(rendered_paths),
        "preflight": {
            "expected_head_matched": True,
            "staged_paths_exact": True,
            "selected_worktree_clean": True,
            "repository_state": "normal",
            "mode": "staged_explicit_files",
        },
    }



def _validate_git_ref_component(value: str, label: str, prefix: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError(f"{label} must be a non-empty string up to 128 characters")
    if value.startswith("-") or any(ch in value for ch in ("\x00", "\n", "\r")):
        raise ValueError(f"{label} is not allowed")
    probe = f"{prefix}/{value}"
    return probe


def _git_release_preflight(
    working_directory: Path,
    expected_head: str,
) -> tuple[str, str]:
    if not isinstance(expected_head, str) or not re.fullmatch(
        r"[0-9a-fA-F]{40,64}", expected_head
    ):
        raise ValueError(
            "expected_head must be a full 40–64 character hexadecimal commit id"
        )

    branch_result = _git_run(
        working_directory,
        ["symbolic-ref", "--quiet", "HEAD"],
        allow_failure=True,
    )
    if branch_result.returncode != 0:
        raise ValueError("Release Git operations require a named branch")
    branch_ref = branch_result.stdout.strip()
    if not branch_ref.startswith("refs/heads/"):
        raise ValueError("HEAD does not point to a local branch")
    branch = branch_ref.removeprefix("refs/heads/")

    current_head = _git_resolve_commit(working_directory, "HEAD")
    if current_head != expected_head.lower():
        raise ValueError(
            f"HEAD changed since inspection: expected {expected_head.lower()}, current {current_head}"
        )

    status = _git_run(
        working_directory,
        ["status", "--porcelain=v1", "-z", "--untracked-files=normal"],
    )
    if status.stdout:
        raise ValueError(
            "Release Git operations require a clean worktree and clean index"
        )

    git_dir = Path(
        _git_run(
            working_directory,
            ["rev-parse", "--absolute-git-dir"],
        ).stdout.strip()
    ).resolve()
    for marker in (
        "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
        "rebase-merge", "rebase-apply", "sequencer",
    ):
        if (git_dir / marker).exists():
            raise ValueError(
                f"Release Git operations are disabled while repository state {marker} exists"
            )

    return current_head, branch


def _release_phase(phase, **data):
    # A durable TaskStore observer must commit before the mutation proceeds.
    checkpoint()
    observe("git_release_checkpoint", phase=phase, **data)


def _release_repo_identity(repo_root):
    git_dir = Path(_git_run(repo_root, ["rev-parse", "--absolute-git-dir"]).stdout.strip()).resolve()
    st = git_dir.stat()
    identity = [os.path.normcase(str(repo_root.resolve())), os.path.normcase(str(git_dir)),
                st.st_dev, st.st_ino]
    return hashlib.sha256(json.dumps(identity).encode("utf8")).hexdigest()


def _release_ref_oid(directory, ref):
    result = _git_run(directory, ["show-ref", "--verify", "--hash", ref], allow_failure=True)
    if result.returncode or output_capture_info(result.stdout, result.stderr)["status"] != "complete":
        return None
    oid = result.stdout.strip().lower()
    return oid if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid) else None


def _release_push_endpoint(directory, remote):
    # Resolve the push URL, not the fetch URL. Reject fan-out: Git atomicity
    # is per remote endpoint, not a transaction across multiple servers.
    result = _git_run(directory, ["remote", "get-url", "--push", "--all", remote],
                      allow_failure=True, private_output=True)
    urls = result.stdout.splitlines()
    if (result.returncode or output_capture_info(result.stdout, result.stderr)["status"] != "complete"
            or getattr(result.stdout, "original_length", len(result.stdout)) != len(result.stdout)
            or len(urls) != 1 or not urls[0] or urls[0].startswith("-")):
        raise ValueError("Release push requires exactly one configured push endpoint")
    endpoint = urls[0]
    mirror = _git_run(directory, ["config", "--bool", "--get", f"remote.{remote}.mirror"],
                      allow_failure=True, private_output=True)
    if mirror.returncode not in (0, 1) or (mirror.returncode == 0 and mirror.stdout.strip() != "false"):
        raise ValueError("Release push refuses mirror remotes")
    # ls-remote with a URL may itself apply insteadOf rewriting. Refuse
    # ambiguous targets instead of verifying a potentially different server.
    try:
        resolved = _git_run(directory, ["ls-remote", "--get-url", "--", endpoint],
                            allow_failure=True, private_output=True)
    except Exception:
        raise RuntimeError("Push endpoint identity could not be checked") from None
    if (resolved.returncode or resolved.stdout.strip() != endpoint
            or output_capture_info(resolved.stdout, resolved.stderr)["status"] != "complete"
            or getattr(resolved.stdout, "original_length", len(resolved.stdout)) != len(resolved.stdout)):
        raise ValueError("Push endpoint cannot be verified without URL rewriting")
    return endpoint


def _release_endpoint_identity(endpoint):
    return hashlib.sha256(endpoint.encode("utf8")).hexdigest()


def _release_remote_refs(directory, endpoint, refs, env):
    try:
        result = _git_run(directory, ["ls-remote", "--refs", "--", endpoint, *refs],
                          timeout=60, env=env, private_output=True, allow_failure=True)
    except Exception:
        raise RuntimeError("Remote reference observation interrupted; no replay") from None
    if (result.returncode != 0 or
            output_capture_info(result.stdout, result.stderr)["status"] != "complete" or
            getattr(result.stdout, "original_length", len(result.stdout)) != len(result.stdout)):
        raise RuntimeError("Remote reference observation unavailable; no replay")
    observed = {}
    for line in result.stdout.splitlines():
        oid, sep, ref = line.partition("\t")
        if sep and ref in refs and re.fullmatch(r"[0-9a-fA-F]{40}|[0-9a-fA-F]{64}", oid):
            if ref in observed:
                raise RuntimeError("Duplicate remote ref observation")
            observed[ref] = oid.lower()
    return {ref: observed.get(ref) for ref in refs}


def inspect_git_release(request, preflight):
    """Observe only the recorded target; matching refs prove current state, not authorship."""
    try:
        args = request["arguments"]
        directory, repo_root = _git_repo_context(args["cwd"], "pla")
        if _release_repo_identity(repo_root) != preflight["repo_identity"]:
            raise ValueError("Repository identity changed")
        refs = preflight["refs"]
        expected = preflight["expected_head"]
        if request["tool"] == "git_tag":
            observed = {ref: _release_ref_oid(directory, ref) for ref in refs}
        elif request["tool"] == "git_push":
            endpoint = _release_push_endpoint(directory, args["remote"])
            if _release_endpoint_identity(endpoint) != preflight["endpoint_sha256"]:
                raise ValueError("Configured push endpoint identity changed")
            env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never")
            observed = _release_remote_refs(directory, endpoint, refs, env)
        else:
            raise ValueError("Unsupported release operation")
        return {"status": "completed", "expected_head": expected, "observed_refs": observed,
                "matches_expected": all(oid == expected for oid in observed.values()),
                "retry_safe": False, "message": "Current ref observation only; no claim about who changed refs or whether replay is safe."}
    except Exception:
        return {"status": "blocked", "reason": "release_target_unavailable_or_changed",
                "retry_safe": False, "message": "Could not observe original target safely; no replay."}


@workspace_mutation
def git_refresh_index(
    changes: list[GitStageRequest],
    expected_head: str,
    cwd: str = ".",
    root: str = "pla",
    *,
    _receipt: bool = False,
) -> dict[str, Any]:
    """Clear stale Git index metadata without accepting any content changes.

    Refreshes explicit tracked regular files in a shadow index, verifies its
    tree is identical to the original tree, then atomically swaps the index.
    It never stages content changes or executes Git hooks.
    """
    if not isinstance(changes, list) or not 1 <= len(changes) <= 32:
        raise ValueError("changes must contain 1–32 explicit tracked files")
    if not isinstance(expected_head, str) or not re.fullmatch(
        r"[0-9a-fA-F]{40,64}", expected_head
    ):
        raise ValueError("expected_head must be a full commit id")

    read_env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    working_directory, repo_root = _git_repo_context(cwd, root)
    if _git_resolve_commit(working_directory, "HEAD") != expected_head.lower():
        raise ValueError("HEAD changed before index refresh")
    git_dir = Path(_git_run(
        working_directory, ["rev-parse", "--absolute-git-dir"]
    ).stdout.strip()).resolve()
    root_base = root_policy(root).resolve(root, ".", "write").target.resolve()
    if os.path.commonpath((os.path.normcase(str(root_base)),
                           os.path.normcase(str(git_dir)))) != os.path.normcase(str(root_base)):
        raise ValueError("Git metadata directory is outside the selected root")
    index_path = git_dir / "index"
    if not index_path.is_file():
        raise ValueError("Git index is missing")

    names: list[str] = []
    fingerprints: list[tuple[Path, str]] = []
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"path", "expected_sha256"}:
            raise ValueError("Each change requires path and expected_sha256")
        if not isinstance(change["path"], str) or not change["path"]:
            raise ValueError("Path must be a non-empty string")
        target = safe_path(change["path"], root, "read")
        if not target.is_file() or target.is_symlink():
            raise ValueError("Only existing regular tracked files may be refreshed")
        try:
            repo_path = target.relative_to(repo_root).as_posix()
        except ValueError as exc:
            raise ValueError("Refresh path outside selected repository") from exc
        if repo_path in names:
            raise ValueError("Duplicate refresh path")
        _validate_expected_sha256(target, change["expected_sha256"], root)
        stage = _git_run(working_directory, ["ls-files", "--stage", "--", repo_path], env=read_env).stdout
        entries = [line for line in stage.splitlines() if line.strip()]
        if len(entries) != 1 or not entries[0].startswith(("100644 ", "100755 ")):
            raise ValueError("Refresh requires an unconflicted tracked regular file")
        if _git_run(
            working_directory,
            ["diff", "--no-ext-diff", "--no-textconv", "--quiet", "--", repo_path],
            allow_failure=True,
            env=read_env,
        ).returncode != 0:
            raise ValueError("Refresh refuses actual worktree content changes")
        attr = _git_run(
            working_directory, ["check-attr", "filter", "--", repo_path], env=read_env
        ).stdout.strip()
        if not attr.endswith(": unspecified"):
            raise ValueError("Refresh refuses files with custom Git clean filters")
        names.append(repo_path)
        fingerprints.append((target, change["expected_sha256"]))

    staged = _git_run(
        working_directory, ["diff", "--cached", "--name-only", "-z", expected_head], env=read_env
    ).stdout
    if staged:
        raise ValueError("Refresh requires a clean index")
    # Never run write-tree on the live index: Git may persist cache-tree
    # metadata before the guarded replacement. Compute the tree in the shadow.
    from runtime import maintenance_checkpoints as maintenance
    from runtime.file_publication_checkpoints import file_evidence
    original_index = file_evidence(index_path)
    if original_index is None:
        raise ValueError("Git index is missing")
    repository_identity = _release_repo_identity(repo_root)
    if _receipt:
        relative = root_policy(root).resolve(root, str(repo_root), "read").relative
        maintenance.phase("preflight", operation="git_refresh_index", relative=relative,
                          identity=repository_identity, expected_head=expected_head.lower(),
                          original_index=original_index)
    lock_path = git_dir / "index.lock"
    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ValueError("Git index is locked") from exc
    lock_open = True
    lock_st = os.fstat(lock_fd)
    lock_identity = (lock_st.st_dev, lock_st.st_ino)
    published = False
    candidate_path: Path | None = None
    try:
        snapshot = index_path.read_bytes()
        snapshot_sha = hashlib.sha256(snapshot).hexdigest()
        if {"sha256": snapshot_sha, "size": len(snapshot)} != original_index:
            raise ValueError("Git index changed before refresh lock acquired")
        with tempfile.NamedTemporaryFile(
            dir=git_dir, prefix=".pla-index-refresh-", suffix=".tmp", delete=False
        ) as candidate:
            candidate.write(snapshot)
            candidate.flush()
            os.fsync(candidate.fileno())
            candidate_path = Path(candidate.name)

        shadow_env = read_env.copy()
        shadow_env["GIT_INDEX_FILE"] = str(candidate_path)
        if _git_run(working_directory, ["diff", "--cached", "--name-only", "-z", expected_head],
                    env=shadow_env).stdout:
            raise ValueError("Refresh requires a clean shadow index")
        original_tree = _git_run(working_directory, ["write-tree"], env=shadow_env).stdout.strip()
        head_tree = _git_run(working_directory, ["rev-parse", expected_head.lower()+"^{tree}"],
                             env=read_env).stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", original_tree) or original_tree != head_tree:
            raise ValueError("Shadow index tree does not match HEAD")
        # Git add refreshes stat metadata in the shadow index. A changed blob
        # is rejected by the exact tree equality check below.
        _git_run(working_directory, ["add", "--", *names], env=shadow_env)
        if _git_run(
            working_directory, ["write-tree"], env=shadow_env
        ).stdout.strip() != original_tree:
            raise ValueError("Shadow index differs from original tree; aborting refresh")
        if _git_run(
            working_directory, ["status", "--porcelain=v1", "--", *names],
            env=shadow_env,
        ).stdout:
            raise ValueError("Shadow index did not resolve the stale status")
        for path, digest in fingerprints:
            _validate_expected_sha256(path, digest, root)
        if _git_resolve_commit(working_directory, "HEAD") != expected_head.lower():
            raise ValueError("HEAD changed during index refresh")
        if hashlib.sha256(index_path.read_bytes()).hexdigest() != snapshot_sha:
            raise ValueError("Git index changed during index refresh")

        updated = candidate_path.read_bytes()
        expected_index = {"sha256": hashlib.sha256(updated).hexdigest(), "size": len(updated)}
        with os.fdopen(lock_fd, "wb", closefd=False) as handle:
            handle.write(updated)
            handle.flush()
            os.fsync(handle.fileno())
        os.close(lock_fd)
        lock_open = False
        if _receipt:
            maintenance.phase("staged", index=expected_index, tree=original_tree)
            maintenance.phase("dispatch")
        if (file_evidence(index_path) != original_index or file_evidence(lock_path) != expected_index
                or _release_repo_identity(repo_root) != repository_identity
                or _git_resolve_commit(working_directory, "HEAD") != expected_head.lower()):
            raise ValueError("Git index refresh target changed before replacement")
        for path, digest in fingerprints:
            _validate_expected_sha256(path, digest, root)
        os.replace(lock_path, index_path)
        published = True
        if _receipt:
            maintenance.phase("returned")
        if (file_evidence(index_path) != expected_index or _release_repo_identity(repo_root) != repository_identity
                or _git_resolve_commit(working_directory, "HEAD") != expected_head.lower()):
            raise RuntimeError("Git index postcondition not confirmed")
        if _receipt:
            maintenance.phase("verified", index=expected_index, tree=original_tree)
    finally:
        if lock_open:
            os.close(lock_fd)
        # A different Git writer may acquire index.lock immediately after
        # our atomic swap. Never remove that subsequent owner's lock.
        if not published:
            try:
                current_lock = lock_path.lstat()
                if (current_lock.st_dev, current_lock.st_ino) == lock_identity:
                    lock_path.unlink()
            except FileNotFoundError:
                pass
        if candidate_path is not None:
            candidate_path.unlink(missing_ok=True)

    return {
        "status": "completed",
        "head": expected_head.lower(),
        "paths": names,
        "tree_unchanged": True,
        "index_only": True,
    }


@workspace_mutation
def git_tag(
    tag: str,
    expected_head: str,
    cwd: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    """Atomically create one lightweight tag at the exact clean expected HEAD."""
    working_directory, repo_root = _git_repo_context(cwd, root)
    current_head, branch = _git_release_preflight(
        working_directory,
        expected_head,
    )

    tag_ref = _validate_git_ref_component(tag, "tag", "refs/tags")
    check = _git_run(
        working_directory,
        ["check-ref-format", tag_ref],
        allow_failure=True,
    )
    if check.returncode != 0:
        raise ValueError(f"Invalid Git tag name: {tag}")

    exists = _git_run(
        working_directory,
        ["show-ref", "--verify", "--quiet", tag_ref],
        allow_failure=True,
    )
    if exists.returncode == 0:
        raise ValueError(f"Git tag already exists: {tag}")

    _release_phase("preflight", operation="git_tag", repo_identity=_release_repo_identity(repo_root),
                   expected_head=current_head, refs=[tag_ref])
    if _git_release_preflight(working_directory, expected_head) != (current_head, branch):
        raise ValueError("Release branch changed before tag dispatch")
    zero_oid = "0" * len(current_head)
    _release_phase("dispatch")
    update = _git_run(
        working_directory,
        ["update-ref", "-m", "PLA controlled release tag", tag_ref, current_head, zero_oid],
        allow_failure=True,
    )
    _release_phase("command_returned", returncode=update.returncode)
    if update.returncode != 0:
        message = (update.stderr or update.stdout).strip()
        raise ValueError(
            (message or f"Failed to create Git tag: {tag}")[:MAX_TEXT_CHARACTERS]
        )

    resolved = _release_ref_oid(working_directory, tag_ref)
    if resolved != current_head:
        raise RuntimeError("Controlled Git tag verification failed")
    _release_phase("verified", refs={tag_ref: resolved})

    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "branch": branch,
        "head": current_head,
        "tag": tag,
        "tag_ref": tag_ref,
        "tag_commit": resolved,
        "preflight": {
            "expected_head_matched": True,
            "worktree_clean": True,
            "index_clean": True,
            "repository_state": "normal",
            "existing_tag_rejected": True,
            "mode": "lightweight_atomic_ref",
        },
    }


@workspace_mutation
def git_push(
    remote: str,
    branch: str,
    expected_head: str,
    tags: list[str] | None = None,
    confirmation: str | None = None,
    cwd: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    """Atomically push the exact current branch and explicit lightweight tags."""
    if confirmation != "PUSH":
        raise PermissionError("git_push requires confirmation='PUSH'")
    if (
        not isinstance(remote, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", remote)
    ):
        raise ValueError("remote must be an existing simple Git remote name")
    if not isinstance(tags, list):
        tags = [] if tags is None else tags
    if len(tags) > 8 or any(not isinstance(tag, str) or not tag for tag in tags):
        raise ValueError("tags must contain at most 8 explicit non-empty tag names")
    if len(tags) != len(set(tags)):
        raise ValueError("tags must not contain duplicates")

    working_directory, repo_root = _git_repo_context(cwd, root)
    current_head, current_branch = _git_release_preflight(
        working_directory,
        expected_head,
    )
    if branch != current_branch:
        raise ValueError(
            f"branch must equal the current named branch: {current_branch}"
        )

    branch_ref = _validate_git_ref_component(
        branch, "branch", "refs/heads"
    )
    branch_check = _git_run(
        working_directory,
        ["check-ref-format", branch_ref],
        allow_failure=True,
    )
    if branch_check.returncode != 0:
        raise ValueError(f"Invalid Git branch name: {branch}")

    endpoint = _release_push_endpoint(working_directory, remote)

    tag_refs: list[str] = []
    for tag in tags:
        tag_ref = _validate_git_ref_component(tag, "tag", "refs/tags")
        check = _git_run(
            working_directory,
            ["check-ref-format", tag_ref],
            allow_failure=True,
        )
        if check.returncode != 0:
            raise ValueError(f"Invalid Git tag name: {tag}")
        resolved = _release_ref_oid(working_directory, tag_ref)
        if resolved != current_head:
            raise ValueError(
                f"Release tag {tag} does not point to expected HEAD {current_head}"
            )
        tag_refs.append(tag_ref)

    verify_refs = [branch_ref, *tag_refs]
    # Push the immutable checked commit ID, not mutable local ref sources.
    refspecs = [f"{current_head}:{ref}" for ref in verify_refs]
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GCM_INTERACTIVE"] = "Never"
    _release_phase("preflight", operation="git_push", repo_identity=_release_repo_identity(repo_root),
                   expected_head=current_head, remote=remote, refs=verify_refs,
                   endpoint_sha256=_release_endpoint_identity(endpoint))
    if _git_release_preflight(working_directory, expected_head) != (current_head, current_branch):
        raise ValueError("Release branch changed before dispatch")
    if any(_release_ref_oid(working_directory, ref) != current_head for ref in verify_refs):
        raise ValueError("Release refs changed before dispatch")
    if _release_push_endpoint(working_directory, remote) != endpoint:
        raise ValueError("Configured push endpoint changed before dispatch")
    _release_phase("dispatch")
    try:
        push = _git_run(
            working_directory,
            ["push", "--porcelain", "--atomic", "--no-verify", "--no-follow-tags",
             "--no-force", "--no-force-with-lease", "--no-force-if-includes",
             "--recurse-submodules=no", remote, *refspecs],
            timeout=60, allow_failure=True, env=env, private_output=True,
        )
    except Exception:
        raise RuntimeError("Git push interrupted; remote effect is uncertain; no replay") from None
    _release_phase("command_returned", returncode=push.returncode)
    if push.returncode != 0:
        raise ValueError(f"Git push returned code {push.returncode}; inspect remote refs before any new attempt")

    remote_refs = _release_remote_refs(working_directory, endpoint, verify_refs, env)

    missing_or_wrong = [
        ref for ref in verify_refs
        if remote_refs.get(ref) != current_head
    ]
    if missing_or_wrong:
        raise RuntimeError(
            "Remote verification failed for refs: "
            + ", ".join(missing_or_wrong)
        )

    _release_phase("verified", refs=remote_refs)
    # Don't retain arbitrary remote output or credentials in durable receipts.
    private = CURRENT.get() is not None
    stdout = truncate_text("[remote output withheld]" if private and push.stdout else push.stdout.replace(endpoint, "[configured-push-endpoint]"))
    stderr = truncate_text("[remote output withheld]" if private and push.stderr else push.stderr.replace(endpoint, "[configured-push-endpoint]"))
    return {
        "status": "completed",
        "repo_root": _relative_path(repo_root, root),
        "cwd": _relative_path(working_directory, root),
        "remote": remote,
        "branch": branch,
        "head": current_head,
        "tags": list(tags),
        "verified_remote_refs": {
            ref: remote_refs[ref] for ref in verify_refs
        },
        "remote_output_withheld": private,
        "stdout": stdout["content"],
        "stderr": stderr["content"],
        "stdout_truncated": stdout["truncated"],
        "stderr_truncated": stderr["truncated"],
        "preflight": {
            "confirmation": "PUSH",
            "expected_head_matched": True,
            "current_branch_matched": True,
            "worktree_clean": True,
            "index_clean": True,
            "repository_state": "normal",
            "configured_remote_only": True,
            "force_disabled": True,
            "hooks_disabled": True,
            "atomic_push": True,
            "remote_refs_verified": True,
        },
    }


POWERSHELL_PARAMETER_POLICY: dict[str, dict[str, str]] = {
    "Get-ChildItem": {
        "LiteralPath": "path", "Recurse": "bool", "File": "bool",
        "Directory": "bool", "Force": "bool", "Name": "bool", "Depth": "int",
    },
    "Get-Item": {"LiteralPath": "path", "Force": "bool"},
    "Test-Path": {"LiteralPath": "path", "PathType": "path_type"},
    "Get-Content": {
        "LiteralPath": "path", "Raw": "bool", "TotalCount": "int",
        "Tail": "int", "Encoding": "encoding",
    },
    "Select-String": {
        "LiteralPath": "path", "Pattern": "str", "SimpleMatch": "bool",
        "CaseSensitive": "bool", "AllMatches": "bool", "List": "bool",
        "NotMatch": "bool",
    },
    "Get-FileHash": {"LiteralPath": "path", "Algorithm": "hash_algorithm"},
    "Get-Process": {"Name": "str", "Id": "pid"},
    "Get-Command": {"Name": "str"},
    "Get-Location": {},
    "Resolve-Path": {"LiteralPath": "path"},
    "Get-Date": {"Date": "str", "Format": "str"},
    "Get-NetTCPConnection": {
        "LocalPort": "port", "RemotePort": "port", "OwningProcess": "pid",
        "State": "tcp_state",
    },
    "Get-Service": {"Name": "str"},
    "Get-NetUDPEndpoint": {"LocalPort": "port", "OwningProcess": "pid"},
    "Get-NetAdapter": {"Name": "str"},
    "Get-NetIPConfiguration": {
        "InterfaceAlias": "str", "InterfaceIndex": "positive_int",
    },
    "Get-DnsClientServerAddress": {
        "InterfaceAlias": "str", "InterfaceIndex": "positive_int",
        "AddressFamily": "address_family",
    },
    "Get-NetRoute": {
        "InterfaceIndex": "positive_int", "AddressFamily": "address_family",
    },
    "Get-NetIPInterface": {
        "InterfaceAlias": "str", "InterfaceIndex": "positive_int",
        "AddressFamily": "address_family",
    },
    "Get-WinEvent": {"LogName": "event_log", "MaxEvents": "event_count"},
    "Get-ScheduledTask": {"TaskName": "str", "TaskPath": "str"},
    "Get-AuthenticodeSignature": {"FilePath": "path"},
    "Get-Acl": {"LiteralPath": "path"},
}

POWERSHELL_TCP_STATES = {
    "Bound", "Closed", "CloseWait", "Closing", "DeleteTCB", "Established",
    "FinWait1", "FinWait2", "LastAck", "Listen", "SynReceived", "SynSent", "TimeWait",
}

POWERSHELL_SCRIPT = """$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$VerbosePreference = 'SilentlyContinue'
$InformationPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding $false
[Console]::InputEncoding = New-Object Text.UTF8Encoding $false
$json = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:PLUS_LOCAL_AGENT_PS_PAYLOAD))
$payload = $json | ConvertFrom-Json
$parameters = @{}
$payload.parameters.psobject.Properties | ForEach-Object { $parameters[$_.Name] = $_.Value }
$result = switch ($payload.command) {
    'Get-ChildItem' {
        Get-ChildItem @parameters | ForEach-Object {
            [pscustomobject]@{
                Name = $_.Name
                FullName = $_.FullName
                Length = if ($_.PSIsContainer) { $null } else { $_.Length }
                LastWriteTimeUtc = $_.LastWriteTimeUtc.ToString('o')
                IsContainer = [bool]$_.PSIsContainer
            }
        }
    }
    'Get-Item' {
        Get-Item @parameters | ForEach-Object {
            [pscustomobject]@{
                Name = $_.Name
                FullName = $_.FullName
                Length = if ($_.PSIsContainer) { $null } else { $_.Length }
                LastWriteTimeUtc = $_.LastWriteTimeUtc.ToString('o')
                IsContainer = [bool]$_.PSIsContainer
            }
        }
    }
    'Test-Path' { [pscustomobject]@{ Exists = [bool](Test-Path @parameters) } }
    'Get-Content' {
        $value = Get-Content @parameters
        if ($parameters.ContainsKey('Raw') -and $parameters['Raw']) {
            [pscustomobject]@{ Content = [string]$value }
        } else {
            [pscustomobject]@{ Content = @($value) }
        }
    }
    'Select-String' {
        Select-String @parameters | ForEach-Object {
            [pscustomobject]@{ Path = $_.Path; LineNumber = $_.LineNumber; Line = $_.Line }
        }
    }
    'Get-FileHash' {
        Get-FileHash @parameters | ForEach-Object {
            [pscustomobject]@{ Path = $_.Path; Algorithm = $_.Algorithm; Hash = $_.Hash }
        }
    }
    'Get-Process' {
        Get-Process @parameters | ForEach-Object {
            [pscustomobject]@{
                Id = $_.Id
                ProcessName = $_.ProcessName
                CPU = $_.CPU
                WorkingSet64 = $_.WorkingSet64
            }
        }
    }
    'Get-Command' {
        Get-Command @parameters | ForEach-Object {
            [pscustomobject]@{
                Name = $_.Name
                CommandType = [string]$_.CommandType
                Source = $_.Source
                Version = [string]$_.Version
            }
        }
    }
    'Get-Location' { [pscustomobject]@{ Path = [string](Get-Location).Path } }
    'Resolve-Path' {
        Resolve-Path @parameters | ForEach-Object {
            [pscustomobject]@{ Path = $_.Path; ProviderPath = $_.ProviderPath }
        }
    }
    'Get-Date' { [pscustomobject]@{ Value = [string](Get-Date @parameters) } }
    'Get-NetTCPConnection' {
        Get-NetTCPConnection @parameters | ForEach-Object {
            [pscustomobject]@{
                LocalAddress = $_.LocalAddress
                LocalPort = $_.LocalPort
                RemoteAddress = $_.RemoteAddress
                RemotePort = $_.RemotePort
                State = [string]$_.State
                OwningProcess = $_.OwningProcess
            }
        }
    }
    'Get-Service' {
        Get-Service @parameters | ForEach-Object {
            [pscustomobject]@{
                Name = $_.Name
                DisplayName = $_.DisplayName
                Status = [string]$_.Status
                StartType = [string]$_.StartType
            }
        }
    }
    'Get-NetUDPEndpoint' {
        Get-NetUDPEndpoint @parameters | ForEach-Object {
            [pscustomobject]@{
                LocalAddress = $_.LocalAddress
                LocalPort = $_.LocalPort
                OwningProcess = $_.OwningProcess
            }
        }
    }
    'Get-NetAdapter' {
        Get-NetAdapter @parameters | ForEach-Object {
            [pscustomobject]@{
                Name = $_.Name
                InterfaceDescription = $_.InterfaceDescription
                InterfaceIndex = $_.ifIndex
                Status = [string]$_.Status
                MacAddress = $_.MacAddress
                LinkSpeed = [string]$_.LinkSpeed
            }
        }
    }
    'Get-NetIPConfiguration' {
        Get-NetIPConfiguration @parameters | ForEach-Object {
            [pscustomobject]@{
                InterfaceAlias = $_.InterfaceAlias
                InterfaceIndex = $_.InterfaceIndex
                IPv4Address = @($_.IPv4Address | ForEach-Object {
                    if ($_.IPAddress) { $_.IPAddress }
                })
                IPv6Address = @($_.IPv6Address | ForEach-Object {
                    if ($_.IPAddress) { $_.IPAddress }
                })
                IPv4DefaultGateway = @($_.IPv4DefaultGateway | ForEach-Object {
                    if ($_.NextHop) { $_.NextHop }
                })
                IPv6DefaultGateway = @($_.IPv6DefaultGateway | ForEach-Object {
                    if ($_.NextHop) { $_.NextHop }
                })
            }
        }
    }
    'Get-DnsClientServerAddress' {
        Get-DnsClientServerAddress @parameters | ForEach-Object {
            [pscustomobject]@{
                InterfaceAlias = $_.InterfaceAlias
                InterfaceIndex = $_.InterfaceIndex
                AddressFamily = if ([int]$_.AddressFamily -eq 2) {
                    'IPv4'
                } elseif ([int]$_.AddressFamily -eq 23) {
                    'IPv6'
                } else {
                    [string]$_.AddressFamily
                }
                ServerAddresses = @($_.ServerAddresses)
            }
        }
    }
    'Get-NetRoute' {
        Get-NetRoute @parameters | ForEach-Object {
            [pscustomobject]@{
                InterfaceIndex = $_.InterfaceIndex
                AddressFamily = if ([int]$_.AddressFamily -eq 2) {
                    'IPv4'
                } elseif ([int]$_.AddressFamily -eq 23) {
                    'IPv6'
                } else {
                    [string]$_.AddressFamily
                }
                DestinationPrefix = $_.DestinationPrefix
                NextHop = $_.NextHop
                RouteMetric = $_.RouteMetric
                State = [string]$_.State
            }
        }
    }
    'Get-NetIPInterface' {
        Get-NetIPInterface @parameters | ForEach-Object {
            [pscustomobject]@{
                InterfaceAlias = $_.InterfaceAlias
                InterfaceIndex = $_.InterfaceIndex
                AddressFamily = if ([int]$_.AddressFamily -eq 2) {
                    'IPv4'
                } elseif ([int]$_.AddressFamily -eq 23) {
                    'IPv6'
                } else {
                    [string]$_.AddressFamily
                }
                ConnectionState = [string]$_.ConnectionState
                Dhcp = [string]$_.Dhcp
                AutomaticMetric = [string]$_.AutomaticMetric
                InterfaceMetric = $_.InterfaceMetric
                NlMtu = $_.NlMtu
            }
        }
    }
    'Get-WinEvent' {
        Get-WinEvent @parameters | ForEach-Object {
            $message = [string]$_.Message
            if ($message.Length -gt 1000) {
                $message = $message.Substring(0, 1000)
            }
            [pscustomobject]@{
                Id = $_.Id
                ProviderName = $_.ProviderName
                LevelDisplayName = $_.LevelDisplayName
                TimeCreated = if ($_.TimeCreated) {
                    $_.TimeCreated.ToUniversalTime().ToString('o')
                } else {
                    $null
                }
                Message = $message
            }
        }
    }
    'Get-ScheduledTask' {
        Get-ScheduledTask @parameters | ForEach-Object {
            [pscustomobject]@{
                TaskName = $_.TaskName
                TaskPath = $_.TaskPath
                State = [string]$_.State
            }
        }
    }
    'Get-AuthenticodeSignature' {
        Get-AuthenticodeSignature @parameters | ForEach-Object {
            [pscustomobject]@{
                Path = $_.Path
                Status = [string]$_.Status
                StatusMessage = $_.StatusMessage
                SignerSubject = if ($_.SignerCertificate) {
                    $_.SignerCertificate.Subject
                } else {
                    $null
                }
                SignerIssuer = if ($_.SignerCertificate) {
                    $_.SignerCertificate.Issuer
                } else {
                    $null
                }
                SignerThumbprint = if ($_.SignerCertificate) {
                    $_.SignerCertificate.Thumbprint
                } else {
                    $null
                }
            }
        }
    }
    'Get-Acl' {
        Get-Acl @parameters | ForEach-Object {
            [pscustomobject]@{
                Path = $_.Path
                Owner = $_.Owner
                Access = @($_.Access | ForEach-Object {
                    [pscustomobject]@{
                        IdentityReference = [string]$_.IdentityReference
                        AccessControlType = [string]$_.AccessControlType
                        FileSystemRights = [string]$_.FileSystemRights
                        IsInherited = [bool]$_.IsInherited
                    }
                })
            }
        }
    }
    default { throw 'Command rejected by runtime allowlist' }
}
ConvertTo-Json -InputObject @($result) -Depth 4 -Compress
"""


def _validate_powershell_parameters(
    command: str, parameters: dict[str, Any], root: str,
) -> dict[str, Any]:
    policy = POWERSHELL_PARAMETER_POLICY[command]
    result: dict[str, Any] = {}
    for name, value in parameters.items():
        kind = policy.get(name)
        if kind is None:
            raise PowerShellValidationError(
                f"Parameter not allowed for {command}: {name}"
            )
        if kind == "path":
            if not isinstance(value, str):
                raise PowerShellValidationError(f"{name} must be a string path")
            result[name] = str(safe_path(value, root))
        elif kind == "bool":
            if not isinstance(value, bool):
                raise PowerShellValidationError(f"{name} must be a boolean")
            result[name] = value
        elif kind == "int":
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise PowerShellValidationError(
                    f"{name} must be a non-negative integer"
                )
            result[name] = value
        elif kind == "positive_int":
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise PowerShellValidationError(f"{name} must be a positive integer")
            result[name] = value
        elif kind == "pid":
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise PowerShellValidationError(f"{name} must be a positive process id")
            result[name] = value
        elif kind == "port":
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 0
                or value > 65535
            ):
                raise PowerShellValidationError(f"{name} must be an integer from 0 to 65535")
            result[name] = value
        elif kind == "str":
            if not isinstance(value, str):
                raise PowerShellValidationError(f"{name} must be a string")
            result[name] = value
        elif kind == "path_type":
            if value not in {"Any", "Container", "Leaf"}:
                raise PowerShellValidationError("PathType must be Any, Container, or Leaf")
            result[name] = value
        elif kind == "encoding":
            if value not in {"utf8", "utf8BOM", "unicode", "ascii", "default"}:
                raise PowerShellValidationError("Encoding is not allowed")
            result[name] = value
        elif kind == "hash_algorithm":
            if value not in {"SHA256", "SHA384", "SHA512"}:
                raise PowerShellValidationError("Algorithm is not allowed")
            result[name] = value
        elif kind == "tcp_state":
            if value not in POWERSHELL_TCP_STATES:
                raise PowerShellValidationError(
                    "State must be one of: " + ", ".join(sorted(POWERSHELL_TCP_STATES))
                )
            result[name] = value
        elif kind == "address_family":
            if value not in {"IPv4", "IPv6"}:
                raise PowerShellValidationError("AddressFamily must be IPv4 or IPv6")
            result[name] = value
        elif kind == "event_log":
            if value not in {"Application", "System"}:
                raise PowerShellValidationError(
                    "LogName must be Application or System"
                )
            result[name] = value
        elif kind == "event_count":
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value <= 0
                or value > 50
            ):
                raise PowerShellValidationError(
                    "MaxEvents must be an integer from 1 to 50"
                )
            result[name] = value
    return result


def _powershell_executable() -> Path:
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    executable = system_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not executable.is_file():
        raise PowerShellUnavailable("Windows PowerShell 5.1 is unavailable")
    return executable


def run_powershell(
    command: str,
    parameters: dict[str, Any] | None = None,
    workdir: str = ".",
    timeout: int = 30,
    root: str = "workspace",
) -> dict[str, Any]:
    """Run one allow-listed cmdlet from validated structured parameters."""
    steering = steer_run_powershell(command, parameters, root)
    if steering is not None:
        return steering
    if command not in POWERSHELL_PARAMETER_POLICY:
        raise PowerShellValidationError(f"PowerShell command not allowed: {command}")
    if parameters is None:
        parameters = {}
    if not isinstance(parameters, dict):
        raise TypeError("parameters must be an object")
    working_directory = safe_path(workdir, root, "execute")
    if not working_directory.exists() or not working_directory.is_dir():
        raise ValueError(f"Working directory does not exist or is not a directory: {workdir}")
    validated = _validate_powershell_parameters(command, parameters, root)
    payload = base64.b64encode(json.dumps(
        {"command": command, "parameters": validated}, ensure_ascii=False,
    ).encode("utf-8")).decode("ascii")
    child_env = os.environ.copy()
    # PowerShell 7 hosts can inject their incompatible module directories into
    # Windows PowerShell 5.1. Let the fixed system executable build its own path.
    child_env = {key: value for key, value in child_env.items()
                 if key.casefold() != "psmodulepath"}
    child_env["PLUS_LOCAL_AGENT_PS_PAYLOAD"] = payload
    encoded_script = base64.b64encode(POWERSHELL_SCRIPT.encode("utf-16-le")).decode("ascii")
    timeout = max(1, min(timeout, 300))
    process_args = [
        str(_powershell_executable()), "-NoLogo", "-NoProfile", "-NonInteractive",
        "-ExecutionPolicy", "Restricted", "-EncodedCommand", encoded_script,
    ]
    relative_cwd = _relative_path(working_directory, root)
    permissions = ExecutionPermissionEnvelope(
        selected_root=root,
        cwd=relative_cwd,
        route="structured_powershell",
        program_policy="fixed_system_program",
    )
    try:
        completed = run_oneshot(ExecutionRequest(
            command=tuple(process_args),
            cwd=working_directory,
            timeout=timeout,
            env=child_env,
            text=False,
            permissions=permissions,
        ))
        raw_stdout = _decode_powershell_output(completed.stdout)
        raw_stderr = _normalize_powershell_stderr(
            _decode_powershell_output(completed.stderr)
        )
        data = None
        decode_error = None
        data_truncated = False
        capture_truncated = getattr(raw_stdout, "original_length", len(raw_stdout)) > len(raw_stdout)
        capture = _process_capture_fields(completed.stdout, completed.stderr, failed=completed.returncode != 0)
        if capture["output_capture"]["status"] == "incomplete":
            # A truncated/missing stream is not a valid complete structured result.
            data_truncated = True
            decode_error = capture["error"]
        elif completed.returncode == 0 and capture_truncated:
            # Bounded capture returned a tail, not a complete JSON document.
            # A successful process is not a decoder failure in this case.
            data_truncated = True
        elif completed.returncode == 0:
            try:
                parsed = json.loads(raw_stdout) if raw_stdout.strip() else []
                encoded = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
                if len(encoded) <= MAX_TEXT_CHARACTERS:
                    data = parsed
                else:
                    data_truncated = True
            except json.JSONDecodeError as exc:
                decode_error = {"type": "PowerShellOutputDecodeError",
                                "message": "Structured PowerShell output is not valid JSON"}
                raw_stderr = (raw_stderr + "\n" if raw_stderr else "") + (
                    f"Structured PowerShell output decode failed: {exc}"
                )
        stdout = truncate_text(raw_stdout)
        stderr = truncate_text(raw_stderr)
        return {
            **capture,
            "status": "completed" if completed.returncode == 0 and decode_error is None else "error",
            **({"error": decode_error, "retry_safe": False} if decode_error else {}),
            "command": command,
            "returncode": completed.returncode,
            "data": data,
            "data_truncated": data_truncated,
            "stdout": stdout["content"],
            "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
        }
    except subprocess.TimeoutExpired as exc:
        stdout = truncate_text(_decode_powershell_output(exc.stdout))
        stderr = truncate_text(_normalize_powershell_stderr(
            _decode_powershell_output(exc.stderr)
        ))
        return {
            **_process_capture_fields(exc.stdout, exc.stderr, failed=True),
            "status": "error", "command": command, "timeout": True,
            "stdout": stdout["content"], "stderr": stderr["content"],
            "stdout_truncated": stdout["truncated"],
            "stderr_truncated": stderr["truncated"],
            "stdout_original_length": stdout["original_length"],
            "stderr_original_length": stderr["original_length"],
        }


def _patch_header_path(line: str) -> str:
    value = line[4:].split("\t", 1)[0]
    if value.startswith(("a/", "b/")):
        value = value[2:]
    return value


def _apply_unified_hunks(original: str, patch: str, expected_path: str) -> str:
    if not patch or len(patch) > MAX_PATCH_CHARACTERS:
        raise PatchApplyError("patch must be non-empty and at most 1,000,000 characters")
    if "\x00" in original or "\x00" in patch:
        raise PatchApplyError("binary file patches are not supported")
    patch_lines = patch.splitlines()
    index = 0
    if len(patch_lines) >= 2 and patch_lines[0].startswith("--- "):
        if not patch_lines[1].startswith("+++ "):
            raise PatchApplyError("unified diff is missing the +++ header")
        old_name = _patch_header_path(patch_lines[0])
        new_name = _patch_header_path(patch_lines[1])
        normalized = Path(expected_path).as_posix()
        if old_name != normalized or new_name != normalized:
            raise PatchApplyError("patch header path does not match the requested path")
        index = 2
    original_lines = original.splitlines()
    original_raw_lines = original.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in original else "\n"
    output: list[str] = []
    source_index = 0
    saw_hunk = False
    while index < len(patch_lines):
        header = HUNK_HEADER_PATTERN.match(patch_lines[index])
        if header is None:
            raise PatchApplyError(f"invalid patch hunk header: {patch_lines[index]!r}")
        saw_hunk = True
        old_start, old_count, new_start, new_count = header.groups()
        expected_old = int(old_count) if old_count is not None else 1
        expected_new = int(new_count) if new_count is not None else 1
        old_position = int(old_start) if expected_old == 0 else int(old_start) - 1
        if old_position < source_index or old_position > len(original_lines):
            raise PatchApplyError("patch hunk position is invalid or overlaps a prior hunk")
        output.extend(original_raw_lines[source_index:old_position])
        source_index = old_position
        expected_position = int(new_start) if expected_new == 0 else int(new_start) - 1
        if expected_position != len(output):
            raise PatchApplyError("patch new hunk position is invalid")
        consumed_old = 0
        produced_new = 0
        previous_marker = None
        index += 1
        while index < len(patch_lines) and not patch_lines[index].startswith("@@ "):
            line = patch_lines[index]
            if line == r"\ No newline at end of file":
                if previous_marker is None:
                    raise PatchApplyError("newline marker must follow a patch content line")
                if previous_marker in {"-", " "}:
                    if source_index != len(original_lines) or original_raw_lines[source_index - 1].endswith(("\n", "\r")):
                        raise PatchApplyError("old newline marker does not match the source")
                if previous_marker in {"+", " "}:
                    output[-1] = output[-1].removesuffix(newline)
                previous_marker = None
                index += 1
                continue
            if not line or line[0] not in {" ", "+", "-"}:
                raise PatchApplyError(f"invalid patch line: {line!r}")
            marker, content = line[0], line[1:]
            previous_marker = marker
            if marker in {" ", "-"}:
                if source_index >= len(original_lines) or original_lines[source_index] != content:
                    raise PatchApplyError("patch target content does not match")
                if marker == " ":
                    output.append(original_raw_lines[source_index])
                    produced_new += 1
                source_index += 1
                consumed_old += 1
            else:
                output.append(content + newline)
                produced_new += 1
            index += 1
        if consumed_old != expected_old or produced_new != expected_new:
            raise PatchApplyError("patch hunk line counts do not match its header")
    if not saw_hunk:
        raise PatchApplyError("patch contains no hunks")
    output.extend(original_raw_lines[source_index:])
    if any(not line.endswith(("\n", "\r")) for line in output[:-1]):
        raise PatchApplyError("no-newline marker is only valid at the end of the result")
    return "".join(output)


@workspace_mutation
def apply_patch(
    path: str, patch: str | None = None, expected_sha256: str | None = None,
    root: str = "workspace", edits: list[dict[str, Any]] | None = None, encoding: str = "auto",
) -> dict[str, Any]:
    """Atomically apply one unified diff or a sequence of exact replacements."""
    if (patch is None) == (edits is None):
        raise ValueError("Provide exactly one of patch or edits")
    if edits is not None and expected_sha256 is None:
        raise ValueError("expected_sha256 is required for structured edits")
    target = safe_path(path, root, "write")
    if not target.exists():
        raise ValueError(f"File does not exist: {path}")
    if not target.is_file():
        raise ValueError(f"Not a file: {path}")
    _validate_expected_sha256(target, expected_sha256, root)
    from tooling.text_encoding import decode_source, encode_source
    original, detected, bom = decode_source(target.read_bytes(), encoding)
    if detected != "utf-8" and expected_sha256 is None:
        raise ValueError("expected_sha256 is required for non-UTF-8 edits")
    updated = (
        _apply_structured_edits(original, edits) if edits is not None
        else _apply_unified_hunks(original, patch, _relative_path(target, root))
    )
    _validate_expected_sha256(target, expected_sha256, root)
    if updated != original:
        _atomic_write_bytes(target, encode_source(updated, detected, bom))
        _remove_cached_bytecode(target)
    return {
        "status": "completed",
        "path": _relative_path(target, root),
        "sha256": _file_sha256(target),
        "characters_before": len(original),
        "characters_after": len(updated),
        "changed": original != updated,
    }


def apply_changeset(
    changes: list[dict[str, Any]], root: str = "workspace",
) -> dict[str, Any]:
    from project.changeset_manager import apply_changeset as execute
    return execute(changes, root)


def project_state_init(
    project_path: str = ".",
    project_name: str | None = None,
    objective: str = "",
    root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import init_project_state
    return init_project_state(project_path, project_name, objective, root)


def project_state_get(
    project_path: str = ".", root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import get_project_state
    return get_project_state(project_path, root)


def project_state_update(
    expected_revision: int,
    project_path: str = ".",
    objective: str | None = None,
    lifecycle: str | None = None,
    current_phase: str | None = None,
    next_action: str | None = None,
    blockers: list[str] | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import update_project_state
    return update_project_state(
        expected_revision, project_path, objective, lifecycle,
        current_phase, next_action, blockers, root,
    )


def project_checkpoint(
    label: str, summary: str, expected_revision: int,
    project_path: str = ".", checks: list[str] | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import create_checkpoint
    return create_checkpoint(label, summary, expected_revision, project_path, checks, root)


def project_decision_record(
    title: str, decision: str, rationale: str, expected_revision: int,
    project_path: str = ".", root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import record_decision
    return record_decision(title, decision, rationale, expected_revision, project_path, root)


def project_decisions_get(
    project_path: str = ".", max_chars: int = 20000, root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import get_decisions
    return get_decisions(project_path, max_chars, root)


def project_evidence_record(
    kind: str, status: str, summary: str, source: str, expected_revision: int,
    project_path: str = ".", details: str = "", artifact_sha256: str | None = None,
    verification: VerificationSpec | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import record_evidence
    return record_evidence(
        kind, status, summary, source, expected_revision,
        project_path, details, artifact_sha256, verification, root,
    )


def project_evidence_get(
    project_path: str = ".", limit: int = 20,
    kind: str | None = None, status: str | None = None,
    root: str = "workspace",
) -> dict[str, Any]:
    from project.project_state import get_evidence
    return get_evidence(project_path, limit, kind, status, root)


def project_acceptance_set(
    title: str,
    checks: list[AcceptanceCheckRequest],
    expected_state_revision: int,
    expected_contract_revision: int = 0,
    project_path: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    from project.acceptance_contract import set_contract
    return set_contract(
        title, checks, expected_state_revision, expected_contract_revision,
        project_path, root,
    )


def project_acceptance_get(
    project_path: str = ".", root: str = "workspace",
) -> dict[str, Any]:
    from project.acceptance_contract import get_contract
    return get_contract(project_path, root)


def project_acceptance_evaluate(
    bindings: list[AcceptanceBindingRequest],
    expected_state_revision: int,
    expected_contract_revision: int,
    project_path: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    from project.acceptance_contract import evaluate_contract
    return evaluate_contract(
        bindings, expected_state_revision, expected_contract_revision,
        project_path, root,
    )


def project_acceptance_evaluations_get(
    project_path: str = ".", limit: int = 20, root: str = "workspace",
) -> dict[str, Any]:
    from project.acceptance_contract import get_evaluations
    return get_evaluations(project_path, limit, root)


def project_verify_acceptance(
    evaluation_id: str,
    expected_evaluation_sha256: str,
    expected_state_revision: int,
    expected_contract_revision: int,
    project_path: str = ".",
    root: str = "workspace",
) -> dict[str, Any]:
    from project.independent_verifier import verify_acceptance
    return verify_acceptance(
        evaluation_id, expected_evaluation_sha256,
        expected_state_revision, expected_contract_revision,
        project_path, root,
    )


def project_verifications_get(
    project_path: str = ".", limit: int = 20, root: str = "workspace",
) -> dict[str, Any]:
    from project.independent_verifier import get_verifications
    return get_verifications(project_path, limit, root)


@workspace_mutation
def file_operation(
    operation: str, destination: str,
    source: str | None = None, sources: list[str] | None = None,
    root: str = "workspace", destination_root: str | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    from tooling.file_operations import file_operation as perform
    return perform(operation, destination, source, sources, root, destination_root, overwrite)


LOCAL_TOOL_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "file_operation": file_operation,
    "list_directory": list_directory,
    "read_text": read_text,
    "extract_document_text": extract_document_text,
    "write_text": write_text,
    "replace_text": replace_text,
    "search_text": search_text,
    "git_status": git_status,
    "git_diff": git_diff,
    "git_log": git_log,
    "git_show": git_show,
    "git_stage": git_stage,
    "git_remove": git_remove,
    "git_commit": git_commit,
    "git_tag": git_tag,
    "git_push": git_push,
    "project_state_init": project_state_init,
    "project_state_get": project_state_get,
    "project_state_update": project_state_update,
    "project_checkpoint": project_checkpoint,
    "project_decision_record": project_decision_record,
    "project_decisions_get": project_decisions_get,
    "project_evidence_record": project_evidence_record,
    "project_evidence_get": project_evidence_get,
    "project_acceptance_set": project_acceptance_set,
    "project_acceptance_get": project_acceptance_get,
    "project_acceptance_evaluate": project_acceptance_evaluate,
    "project_acceptance_evaluations_get": project_acceptance_evaluations_get,
    "project_verify_acceptance": project_verify_acceptance,
    "project_verifications_get": project_verifications_get,
    "run_process": run_process,
    "run_powershell": run_powershell,
    "apply_patch": apply_patch,
    "apply_changeset": apply_changeset,
}
