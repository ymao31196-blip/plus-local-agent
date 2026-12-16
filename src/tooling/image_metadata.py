"""Header-only inspection of common image containers, no decoder or execution."""
import struct
import zlib


def inspect_header(raw):
    """Return metadata for recognized bounded bytes, or None for non-images.

    This does not validate compressed pixels or claim a renderable image.
    """
    format_ = None
    width = height = 0
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        format_ = "png"
        if len(raw) >= 33 and raw[8:16] == b"\x00\x00\x00\rIHDR" and zlib.crc32(raw[12:29]) == int.from_bytes(raw[29:33], "big"):
            width, height = struct.unpack_from(">II", raw, 16)
    elif raw.startswith((b"GIF87a", b"GIF89a")):
        format_ = "gif"
        if len(raw) >= 13:
            width, height = struct.unpack_from("<HH", raw, 6)
    elif raw.startswith(b"\xff\xd8\xff"):
        format_ = "jpeg"
        index = 2
        for _ in range(4096):
            if index + 4 > len(raw) or raw[index] != 255:
                break
            while index < len(raw) and raw[index] == 255:
                index += 1
            if index + 3 > len(raw):
                break
            marker = raw[index]
            index += 1
            if marker in {0xDA, 0xD9}:
                break
            length = int.from_bytes(raw[index:index+2], "big")
            if length < 2 or index + length > len(raw):
                break
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF} and length >= 8:
                height, width = struct.unpack_from(">HH", raw, index+3)
                break
            index += length
    elif len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        format_ = "webp"
        if len(raw) >= 25 and int.from_bytes(raw[4:8], "little") + 8 <= len(raw):
            chunk = raw[12:16]
            length = int.from_bytes(raw[16:20], "little")
            if length + 20 <= len(raw):
                if chunk == b"VP8X" and length >= 10:
                    width = int.from_bytes(raw[24:27], "little") + 1
                    height = int.from_bytes(raw[27:30], "little") + 1
                elif chunk == b"VP8L" and length >= 5 and raw[20] == 0x2f:
                    bits = int.from_bytes(raw[21:25], "little")
                    width, height = (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
                elif chunk == b"VP8 " and length >= 10 and raw[23:26] == b"\x9d\x01\x2a":
                    width, height = (int.from_bytes(raw[26:28], "little") & 0x3fff), (int.from_bytes(raw[28:30], "little") & 0x3fff)
    if format_ is None:
        return None
    valid = 0 < width <= 1000000 and 0 < height <= 1000000
    return {"format": format_, "header_valid": valid, "width": width if valid else None,
            "height": height if valid else None, "pixel_data_validated": False}
