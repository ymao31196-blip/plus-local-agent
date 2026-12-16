"""Bounded media transport over the existing immutable Artifact Bridge.

The Broker returns metadata/IDs only. The MCP adapter emits native blocks
after snapshot integrity verification, never stores base64 in TaskStore.
"""
from __future__ import annotations

import base64
import hashlib
import io
import wave

import mcp_types
from artifacts.artifact_bridge import _export_artifact, artifact_snapshot_path
from tooling.image_metadata import inspect_header

MAX_MEDIA_PREVIEW = 4 * 1024 * 1024
MAX_MEDIA_ARTIFACT = 64 * 1024 * 1024
MAX_MEDIA_FILES = 4
MAX_PREVIEW_PIXELS = 40_000_000


def snapshot_media(path, root, mode, max_bytes):
    metadata = _export_artifact(path, root, None, 900, max_bytes=max_bytes,
                                extra={"source_capability": "core.read_paths"})
    summary = {**metadata, "native_content": None}
    if mode != "content" or metadata["size"] > MAX_MEDIA_PREVIEW:
        return summary
    _, snapshot = artifact_snapshot_path(metadata["artifact_id"])
    raw = snapshot.read_bytes()
    if len(raw) != metadata["size"] or hashlib.sha256(raw).hexdigest() != metadata["sha256"]:
        raise ValueError("Media snapshot changed")
    image = inspect_header(raw)
    if image is not None:
        summary["image"] = image
        if image["header_valid"] and image["width"] * image["height"] <= MAX_PREVIEW_PIXELS:
            summary["native_content"] = "image"
            summary["preview_mime"] = "image/" + image["format"]
    elif raw.startswith(b"RIFF") and raw[8:12] == b"WAVE":
        try:
            with wave.open(io.BytesIO(raw), "rb") as audio:
                channels, rate, frames, width = audio.getnchannels(), audio.getframerate(), audio.getnframes(), audio.getsampwidth()
                if (1 <= channels <= 8 and 1 <= rate <= 192000 and 1 <= width <= 4
                        and frames * channels * width <= len(raw)
                        and len(audio.readframes(frames)) == frames * channels * width):
                    summary.update(native_content="audio", preview_mime="audio/wav",
                                   audio={"channels": channels, "sample_rate": rate, "frames": frames,
                                          "sample_width": width, "duration_seconds": frames / rate})
        except (wave.Error, EOFError):
            pass
    return summary


def media_blocks(envelope):
    """Only call for successful direct Broker read_paths results."""
    result = envelope.get("data")
    if not isinstance(result, dict):
        return []
    blocks = []
    for row in result.get("results", []):
        media = row.get("media")
        if not isinstance(media, dict):
            continue
        metadata, snapshot = artifact_snapshot_path(media["artifact_id"])
        if metadata["sha256"] != media["sha256"] or metadata["size"] != media["size"]:
            raise ValueError("Media artifact evidence changed")
        blocks.append(mcp_types.ResourceLink(
            uri="artifact://bridge/" + metadata["artifact_id"], name=metadata["name"],
            mimeType=metadata["mime_type"], size=metadata["size"]))
        native = media.get("native_content")
        if native not in ("image", "audio") or metadata["size"] > MAX_MEDIA_PREVIEW:
            continue
        raw = snapshot.read_bytes()
        if len(raw) > MAX_MEDIA_PREVIEW or hashlib.sha256(raw).hexdigest() != metadata["sha256"]:
            raise ValueError("Media artifact content changed")
        encoded = base64.b64encode(raw).decode("ascii")
        kind = mcp_types.ImageContent if native == "image" else mcp_types.AudioContent
        blocks.append(kind(type=native, data=encoded, mimeType=media["preview_mime"]))
    return blocks
