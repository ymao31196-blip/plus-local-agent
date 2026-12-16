"""One focused capability, not a new top-level MCP tool."""
import asyncio
from capabilities.capability_models import CapabilityDescriptor
from tooling.batch_read import MAX_PATHS, MAX_FILE_OUTPUT, MAX_TOTAL_OUTPUT, read_paths


def batch_read_descriptor():
    return CapabilityDescriptor(
        id="core.read_paths", provider_id="core", remote_name="read_paths", title="Read Multiple Local Paths",
        description="Read multiple local source files or directories, including relative glob expansion. Auto detects UTF-8 and BOM UTF-16; explicit encoding supports GB18030 and BOM-less UTF-16 for encoding-preserving edits with SHA-256. Per-file ranges, bounded output and independent errors. media_mode=content exports up to four explicit files (4 MiB each) and returns native image or PCM WAV content when recognized; artifact exports immutable ResourceLinks, including video/binaries (64 MiB combined). Default metadata mode inspects image headers without decoding. metadata_only=true streams hashes. Media preview is header-validated, not full image decoding. All operations retain named-root read policy.",
        input_schema={"type": "object", "properties": {
            "paths": {"type": "array", "minItems": 1, "maxItems": MAX_PATHS, "items": {"oneOf": [
                {"type": "string", "minLength": 1},
                {"type": "object", "properties": {"path": {"type": "string", "minLength": 1},
                    "start_line": {"type": "integer", "minimum": 1}, "end_line": {"type": "integer", "minimum": 1}},
                 "required": ["path"], "additionalProperties": False},
                {"type": "object", "properties": {"glob": {"type": "string", "minLength": 1, "maxLength": 512},
                    "start_line": {"type": "integer", "minimum": 1}, "end_line": {"type": "integer", "minimum": 1}},
                 "required": ["glob"], "additionalProperties": False}]}},
            "root": {"type": "string", "default": "workspace"},
            "max_file_bytes": {"type": "integer", "minimum": 1, "maximum": MAX_FILE_OUTPUT, "default": 65536},
            "max_total_bytes": {"type": "integer", "minimum": 1, "maximum": MAX_TOTAL_OUTPUT, "default": 262144},
            "line_numbers": {"type": "boolean", "default": True},
            "metadata_only": {"type": "boolean", "default": False},
            "include_generated": {"type": "boolean", "default": False},
            "encoding": {"type": "string", "enum": ["auto", "utf-8", "utf-16-le", "utf-16-be", "gb18030"], "default": "auto"},
            "media_mode": {"type": "string", "enum": ["metadata", "content", "artifact"], "default": "metadata"},
        }, "required": ["paths"], "additionalProperties": False},
        output_schema={"type": "object"}, risk_level="read", tags=("file", "directory", "source", "batch-read", "glob", "file-hash", "binary", "UTF-16", "源码", "批量读取", "通配符", "文件哈希"),
    )


def register_batch_read_handler(broker):
    async def handler(args):
        return await asyncio.to_thread(read_paths, **args)
    broker.register_internal_handler("core.read_paths", handler)
