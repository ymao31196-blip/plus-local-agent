"""Strict source-text codecs shared by read and mutation tools.

Never guess a legacy code page; never silently repair malformed source bytes.
UTF-8 BOM remains visible in source text for compatibility with exact patches.
"""
from __future__ import annotations

ENCODINGS = ("auto", "utf-8", "utf-16-le", "utf-16-be", "gb18030")
ENCODING_SCHEMA = {"type": "string", "enum": list(ENCODINGS), "default": "auto"}


def decode_source(raw: bytes, requested: str = "auto"):
    if requested not in ENCODINGS:
        raise ValueError("Unsupported explicit source encoding")
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        raise UnicodeError("UTF-32 is unsupported")
    if raw.startswith(b"\xff\xfe"):
        value, encoding, bom = raw[2:].decode("utf-16-le"), "utf-16-le", True
    elif raw.startswith(b"\xfe\xff"):
        value, encoding, bom = raw[2:].decode("utf-16-be"), "utf-16-be", True
    elif raw.startswith(b"\xef\xbb\xbf"):
        value, encoding, bom = raw.decode("utf-8"), "utf-8", True
    else:
        encoding = "utf-8" if requested == "auto" else requested
        value, bom = raw.decode(encoding), False
    if requested != "auto" and requested != encoding:
        raise UnicodeError("Requested encoding conflicts with BOM")
    if "\x00" in value:
        raise UnicodeError("Binary content")
    if encode_source(value, encoding, bom) != raw:
        raise UnicodeError("Source encoding does not round-trip exactly")
    return value, encoding, bom


def encode_source(value: str, encoding: str, bom: bool = False) -> bytes:
    if encoding not in ENCODINGS:
        raise ValueError("Unsupported explicit source encoding")
    if "\x00" in value:
        raise UnicodeError("Binary content")
    encoding = "utf-8" if encoding == "auto" else encoding
    if bom and encoding == "utf-8" and not value.startswith("\ufeff"):
        value = "\ufeff" + value
    prefix = {"utf-16-le": b"\xff\xfe", "utf-16-be": b"\xfe\xff"}.get(encoding, b"") if bom else b""
    return prefix + value.encode(encoding)
