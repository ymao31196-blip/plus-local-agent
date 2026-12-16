"""Read related source files in one bounded call, using the same named-root policy."""
from __future__ import annotations

import hashlib
import os
import stat as stat_module
import time
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from itertools import islice
from pathlib import Path

from runtime.runtime_context import checkpoint
from tooling.image_metadata import inspect_header
from tooling.local_tools import root_policy
from tooling.text_encoding import decode_source as _decode_source

MAX_PATHS = 32
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_FILE_OUTPUT = 256 * 1024
MAX_TOTAL_OUTPUT = 512 * 1024
MAX_DIRECTORY_ITEMS = 256
MAX_GLOB_SCAN = 4096
MAX_GLOB_DEPTH = 32
MAX_GLOB_SECONDS = 15
MAX_INPUT_BYTES = 64 * 1024 * 1024
_GENERATED_DIRS = frozenset({".git", "node_modules", "__pycache__", "site-packages", ".venv", ".pytest_cache"})


def _pattern_parts(pattern):
    if not isinstance(pattern, str) or not pattern or len(pattern) > 512:
        raise ValueError("glob must contain 1 to 512 characters")
    normal = pattern.replace("\\", "/")
    parts = normal.split("/")
    if any(not p or p in {".", ".."} or ":" in p or "\x00" in p for p in parts):
        raise ValueError("glob must be a relative path without traversal or device names")
    if len(parts) > MAX_GLOB_DEPTH or any("**" in p and p != "**" for p in parts):
        raise ValueError("glob depth exceeded or ** is not a standalone segment")
    return parts


def _is_link(info):
    return (stat_module.S_ISLNK(info.st_mode) or
            bool(getattr(info, "st_file_attributes", 0) & stat_module.FILE_ATTRIBUTE_REPARSE_POINT))


def _expand_glob(policy, root, pattern, limit, include_generated, scan):
    """Traverse only approved regular entries; never use recursive Path.glob on links."""
    parts = _pattern_parts(pattern)
    base = policy.resolve(root, ".", "read").target
    found, seen = [], set()
    incomplete = None

    def stop():
        nonlocal incomplete
        checkpoint()
        if len(found) >= limit + 1:
            incomplete = "match_limit"
        elif scan[0] >= MAX_GLOB_SCAN:
            incomplete = "scan_limit"
        elif time.monotonic() >= scan[1]:
            incomplete = "deadline"
        return incomplete is not None and incomplete != "unreadable_scope"

    def walk(folder, index, depth):
        nonlocal incomplete
        if stop():
            return
        if depth > MAX_GLOB_DEPTH:
            incomplete = incomplete or "depth_limit"
            return
        marker = (folder, index)
        if marker in seen:
            return
        seen.add(marker)
        # Recheck before enumerating a previously discovered directory; do not
        # trust a stale resolution if it was replaced by a link in the meantime.
        if folder != base:
            try:
                if _is_link(folder.lstat()) or policy.resolve(root, folder.relative_to(base).as_posix(), "read").target != folder:
                    return
            except (OSError, ValueError):
                incomplete = incomplete or "unreadable_scope"
                return
        if index == len(parts):
            if folder != base:
                found.append(folder.relative_to(base).as_posix())
            return
        if not folder.is_dir():
            return
        segment = parts[index]
        recursive = segment == "**"
        if recursive:
            walk(folder, index + 1, depth)
        try:
            with os.scandir(folder) as children:
                for child in children:
                    if stop():
                        break
                    scan[0] += 1
                    name = child.name
                    if not recursive and not fnmatchcase(os.path.normcase(name), os.path.normcase(segment)):
                        continue
                    try:
                        info = child.stat(follow_symlinks=False)
                        if _is_link(info):
                            continue
                        is_dir = stat_module.S_ISDIR(info.st_mode)
                        if not is_dir and not stat_module.S_ISREG(info.st_mode):
                            continue
                        if is_dir and not include_generated and name.casefold() in _GENERATED_DIRS:
                            continue
                        path = Path(child.path)
                        checked = policy.resolve(root, path.relative_to(base).as_posix(), "read")
                        if checked.target != path:
                            continue
                    except OSError:
                        incomplete = incomplete or "unreadable_scope"
                        continue
                    except ValueError:
                        continue
                    if recursive:
                        # A terminal ** matches all ordinary descendants as well as directories.
                        if is_dir or index + 1 == len(parts):
                            walk(path, index if is_dir else index + 1, depth + 1)
                    else:
                        walk(path, index + 1, depth + 1)
        except OSError:
            incomplete = incomplete or "unreadable_scope"

    walk(base, 0, 0)
    return sorted(found[:limit], key=lambda p: (os.path.normcase(p), p)), incomplete or ("match_limit" if len(found) > limit else None)


def _read_evidence(target, max_bytes, *, retain):
    digest = hashlib.sha256()
    chunks = []
    consumed = 0
    with target.open("rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat_module.S_ISREG(before.st_mode) or before.st_size > max_bytes:
            raise ValueError("File exceeds source read budget or is not regular")
        while consumed < max_bytes:
            checkpoint()
            chunk = handle.read(min(256 * 1024, max_bytes - consumed))
            if not chunk:
                break
            consumed += len(chunk)
            digest.update(chunk)
            if retain:
                chunks.append(chunk)
        after = os.fstat(handle.fileno())
        if (before.st_size != consumed or after.st_size != consumed or
                before.st_mtime_ns != after.st_mtime_ns):
            raise ValueError("File changed during read; retry after inspecting it")
    return digest.hexdigest(), b"".join(chunks) if retain else None, consumed, after


def _bounded_text(value, budget):
    raw = value.encode("utf-8")
    kept = raw[:budget].decode("utf-8", errors="ignore")
    return kept, len(raw), len(kept.encode("utf-8"))


def read_paths(paths, root="workspace", max_file_bytes=64 * 1024,
               max_total_bytes=256 * 1024, line_numbers=True,
               metadata_only=False, include_generated=False, encoding="auto", media_mode="metadata"):
    """Preserve per-path results, offsets and truncation; never read outside a named root."""
    if not isinstance(paths, list) or not 1 <= len(paths) <= MAX_PATHS:
        raise ValueError(f"paths must contain 1 to {MAX_PATHS} entries")
    if type(max_file_bytes) is not int or not 1 <= max_file_bytes <= MAX_FILE_OUTPUT:
        raise ValueError("Invalid per-file output budget")
    if type(max_total_bytes) is not int or not 1 <= max_total_bytes <= MAX_TOTAL_OUTPUT:
        raise ValueError("Invalid combined output budget")
    if type(line_numbers) is not bool:
        raise ValueError("line_numbers must be boolean")
    if type(metadata_only) is not bool or type(include_generated) is not bool:
        raise ValueError("metadata_only and include_generated must be booleans")
    if not isinstance(encoding, str) or encoding not in {"auto", "utf-8", "utf-16-le", "utf-16-be", "gb18030"}:
        raise ValueError("Unsupported explicit source encoding")
    requested_encoding = encoding
    if media_mode not in ("metadata", "content", "artifact"):
        raise ValueError("Unsupported media_mode")
    if media_mode != "metadata":
        from tooling.media_read import MAX_MEDIA_FILES, MAX_MEDIA_ARTIFACT
        if metadata_only or len(paths) > MAX_MEDIA_FILES or any(isinstance(item, dict) and "glob" in item for item in paths):
            raise ValueError("Media export needs 1–4 explicit paths, no glob or metadata_only")
    policy = root_policy(root)
    remaining = max_total_bytes
    input_remaining = MAX_INPUT_BYTES
    results = []
    requests = []
    # Validate the complete request before starting filesystem enumeration.
    for item in paths:
        if isinstance(item, str):
            item = {"path": item}
        if (not isinstance(item, dict) or set(item) - {"path", "glob", "start_line", "end_line"}
                or ("path" in item) == ("glob" in item)):
            raise ValueError("Each item must specify exactly one path or glob")
        path = item.get("path", item.get("glob"))
        start = item.get("start_line", 1)
        end = item.get("end_line")
        if not isinstance(path, str) or not path or type(start) is not int or start < 1 or (end is not None and (type(end) is not int or end < start)):
            raise ValueError("Invalid path or line range")
        if "glob" in item:
            _pattern_parts(path)
        requests.append((path, start, end, "glob" in item))
    expansions = []
    resolved_requests = []
    scan = [0, time.monotonic() + MAX_GLOB_SECONDS]
    for index, (path, start, end, is_glob) in enumerate(requests):
        if not is_glob:
            resolved_requests.append((path, start, end, None))
            continue
        limit = MAX_PATHS - len(resolved_requests) - (len(requests) - index - 1)
        try:
            matches, reason = _expand_glob(policy, root, path, limit, include_generated, scan)
            expansions.append({"glob": path, "matched": len(matches), "truncated": bool(reason), "reason": reason})
            if not matches:
                resolved_requests.append((path, start, end, {"status": "no_matches" if not reason else "partial", "glob": path}))
            else:
                resolved_requests.extend((match, start, end, None) for match in matches)
        except (OSError, ValueError) as exc:
            expansions.append({"glob": path, "matched": 0, "truncated": True, "reason": "error"})
            resolved_requests.append((path, start, end, {"status": "error", "glob": path, "error_type": type(exc).__name__, "message": str(exc)[:500]}))
    for path, start, end, synthetic in resolved_requests:
        checkpoint()
        if synthetic is not None:
            results.append({"path": path, **synthetic})
            continue
        try:
            resolved = policy.resolve(root, path, "read")
            target = resolved.target
            stat = target.stat()
            meta = {"path": resolved.relative, "size": stat.st_size,
                    "mtime": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()}
            budget = min(max_file_bytes, remaining)
            if target.is_dir():
                if metadata_only:
                    results.append({**meta, "kind": "directory", "status": "metadata_only", "reason": "requested"})
                    continue
                # Bound enumeration and check each child against root policy, so
                # directories do not reveal protected or external link entries.
                entries = []
                truncated = False
                base = policy.resolve(root, ".").target
                for index, child in enumerate(islice(target.iterdir(), MAX_DIRECTORY_ITEMS + 1)):
                    if index >= MAX_DIRECTORY_ITEMS:
                        truncated = True
                        break
                    try:
                        if _is_link(child.lstat()):
                            continue
                        policy.resolve(root, str(child.relative_to(base)), "read")
                    except (ValueError, OSError):
                        continue
                    entries.append(child.name + ("/" if child.is_dir() else ""))
                rendered = "\n".join(sorted(entries))
                kept, original, returned = _bounded_text(rendered, budget)
                results.append({**meta, "kind": "directory", "status": "ok", "content": kept,
                                "truncated": truncated or returned < original, "returned_bytes": returned})
                remaining -= returned
                continue
            if not target.is_file():
                raise ValueError("Unsupported file type")
            if media_mode != "metadata":
                from tooling.media_read import snapshot_media, MAX_MEDIA_PREVIEW
                limit = min(input_remaining, MAX_MEDIA_ARTIFACT)
                if media_mode == "content":
                    limit = min(limit, MAX_MEDIA_PREVIEW)
                if not 0 < stat.st_size <= limit:
                    results.append({**meta, "kind": "file", "status": "metadata_only", "reason": "media_size_limit"})
                    continue
                input_remaining -= stat.st_size
                media = snapshot_media(resolved.relative, root, media_mode, stat.st_size)
                results.append({**meta, "size": media["size"], "kind": "media", "status": "ok",
                                "sha256": media["sha256"], "media": media})
                continue
            if not metadata_only and stat.st_size > MAX_SOURCE_BYTES:
                results.append({**meta, "kind": "file", "status": "metadata_only", "reason": "source_size_limit"})
                continue
            if not metadata_only and budget == 0:
                results.append({**meta, "kind": "file", "status": "metadata_only", "reason": "output_budget_exhausted"})
                continue
            if stat.st_size > input_remaining:
                results.append({**meta, "kind": "file", "status": "metadata_only", "reason": "input_budget_exhausted"})
                continue
            read_limit = min(input_remaining, MAX_SOURCE_BYTES) if not metadata_only else input_remaining
            # Charge the reserved read before IO, including failed/racing reads.
            input_remaining -= stat.st_size
            digest, raw, consumed, verified = _read_evidence(target, min(read_limit, stat.st_size), retain=not metadata_only)
            meta.update(size=consumed, mtime=datetime.fromtimestamp(verified.st_mtime, timezone.utc).isoformat())
            if metadata_only:
                results.append({**meta, "kind": "file", "status": "metadata_only", "sha256": digest, "reason": "requested"})
                continue
            image = inspect_header(raw)
            if image is not None:
                results.append({**meta, "kind": "image", "status": "metadata_only", "sha256": digest,
                                "reason": "image_header_only" if image["header_valid"] else "invalid_image_header", "image": image})
                continue
            try:
                value, encoding, bom = _decode_source(raw, requested_encoding)
            except UnicodeError:
                results.append({**meta, "kind": "file", "status": "metadata_only", "sha256": digest, "reason": "non_utf8_or_binary"})
                continue
            lines = value.splitlines(keepends=not line_numbers)
            selected_end = min(len(lines), end if end is not None else len(lines))
            selected = lines[start - 1:selected_end]
            rendered = ("\n".join(f"{number}: {line}" for number, line in enumerate(selected, start))
                        if line_numbers else "".join(selected))
            kept, original, returned = _bounded_text(rendered, budget)
            results.append({**meta, "kind": "file", "status": "ok", "sha256": digest,
                            "encoding": encoding, "bom": bom, "utf8_edit_compatible": encoding == "utf-8",
                            "preserving_edit_supported": True,
                            "content": kept, "line_numbers": line_numbers, "total_lines": len(lines),
                            "start_line": start if selected else None, "selected_end_line": selected_end if selected else None,
                            "returned_bytes": returned, "original_bytes": original, "truncated": returned < original})
            remaining -= returned
        except (OSError, ValueError) as exc:
            results.append({"path": path, "status": "error", "error_type": type(exc).__name__, "message": str(exc)[:500]})
    return {"root": root, "results": results, "returned_bytes": max_total_bytes - remaining,
            "max_total_bytes": max_total_bytes, "max_file_bytes": max_file_bytes,
            "glob_expansions": expansions, "glob_entries_scanned": scan[0],
            "input_bytes_reserved": MAX_INPUT_BYTES - input_remaining}
