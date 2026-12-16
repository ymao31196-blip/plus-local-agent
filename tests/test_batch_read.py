import asyncio
import hashlib
import os
import subprocess

import pytest

from tooling import local_tools
from tooling import batch_read
import server


def test_multiple_paths_with_independent_ranges_and_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    raw = "first\r\n第二行\r\nlast\r\n".encode("utf-8")
    (tmp_path / "a.py").write_bytes(raw)
    (tmp_path / "b.bin").write_bytes(b"\x00\xff")
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "file.txt").write_text("hello", encoding="utf-8")
    result = batch_read.read_paths([{"path": "a.py", "start_line": 2, "end_line": 2}, "b.bin", "folder", "missing", "../outside"], line_numbers=False)
    a, b, folder, missing, outside = result["results"]
    assert a["content"] == "第二行\r\n"
    assert a["sha256"] == hashlib.sha256(raw).hexdigest()
    assert a["total_lines"] == 3
    assert b["status"] == "metadata_only" and b["reason"] == "non_utf8_or_binary"
    assert folder["kind"] == "directory" and folder["content"] == "file.txt"
    assert missing["status"] == outside["status"] == "error"


def test_utf8_output_budget_and_truncation(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "a.txt").write_text("汉字测试", encoding="utf-8")
    (tmp_path / "b.txt").write_text("abcdef", encoding="utf-8")
    result = batch_read.read_paths(["a.txt", "b.txt"], line_numbers=False, max_file_bytes=7, max_total_bytes=8)
    a, b = result["results"]
    assert a["content"] == "汉字" and a["truncated"]
    assert b["content"] == "ab" and b["truncated"]
    assert result["returned_bytes"] == 8


def test_oversize_metadata_and_directory_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(batch_read, "MAX_SOURCE_BYTES", 4)
    monkeypatch.setattr(batch_read, "MAX_DIRECTORY_ITEMS", 1)
    (tmp_path / "a.txt").write_text("oversize", encoding="utf-8")
    (tmp_path / "b.txt").write_text("other", encoding="utf-8")
    a, folder = batch_read.read_paths(["a.txt", "."])["results"]
    assert a["reason"] == "source_size_limit"
    assert folder["truncated"] is True


def test_broker_capability_is_read_only_and_has_same_root_policy(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "read.txt").write_text("hello", encoding="utf-8")
    detail = server.CAPABILITY_REGISTRY.describe("core.read_paths")
    assert detail["risk_level"] == "read"
    result = asyncio.run(server.capability_invoke("core.read_paths", {"paths": ["read.txt"], "line_numbers": False}))
    assert result["status"] == "completed"
    assert result["data"]["results"][0]["content"] == "hello"


def test_native_media_wire_and_immutable_artifact(tmp_path, monkeypatch):
    import base64
    import wave
    from fastmcp import Client
    from artifacts.artifact_bridge import read_artifact_bytes
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j+9sAAAAASUVORK5CYII=")
    (tmp_path / "one.png").write_bytes(png)
    with wave.open(str(tmp_path / "one.wav"), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        w.writeframes(b"\x00\x00" * 80)
    wav = (tmp_path / "one.wav").read_bytes()
    async def run():
        async with Client(server.mcp) as client:
            response = await client.call_tool("capability_invoke", {"capability_id": "core.read_paths",
                "arguments": {"paths": ["one.png", "one.wav"], "media_mode": "content"}})
            assert not response.is_error, response
            assert [b.type for b in response.content] == ["text", "resource_link", "image", "resource_link", "audio"]
            assert base64.b64decode(response.content[2].data) == png
            assert base64.b64decode(response.content[4].data) == wav
            row = response.structured_content["data"]["results"][0]
            (tmp_path / "one.png").write_bytes(b"changed")
            assert read_artifact_bytes(row["media"]["artifact_id"]) == png
            denied = await client.call_tool("capability_invoke", {"capability_id": "core.read_paths",
                "arguments": {"paths": ["../outside.png"], "media_mode": "artifact"}})
            assert all(b.type == "text" for b in denied.content)
            assert denied.structured_content["data"]["results"][0]["status"] == "error"
    asyncio.run(run())


def test_media_limits_and_binary_delivery(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "output.mp4").write_bytes(b"\x00" * 20)
    result = batch_read.read_paths(["output.mp4"], media_mode="artifact")["results"][0]
    assert result["media"]["native_content"] is None
    assert result["media"]["size"] == 20
    with pytest.raises(ValueError, match="explicit paths"):
        batch_read.read_paths([{"glob": "*.mp4"}], media_mode="artifact")


@pytest.mark.parametrize("encoding,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")])
def test_bom_marked_utf16_retains_original_hash_and_line_endings(tmp_path, monkeypatch, encoding, bom):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    raw = bom + "first\r\n中文\r\nlast".encode(encoding)
    (tmp_path / "source.ps1").write_bytes(raw)
    result = batch_read.read_paths([{"path": "source.ps1", "start_line": 2, "end_line": 2}], line_numbers=False)["results"][0]
    assert result["content"] == "中文\r\n"
    assert result["sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["encoding"] == encoding and result["bom"]
    assert result["utf8_edit_compatible"] is False


def test_utf8_bom_remains_exact_and_invalid_utf16_is_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    (tmp_path / "ok.txt").write_bytes(b"\xef\xbb\xbfline\r\n")
    (tmp_path / "bad.bin").write_bytes(b"\xff\xfex")
    a, b = batch_read.read_paths(["ok.txt", "bad.bin"], line_numbers=False)["results"]
    assert a["content"] == "\ufeffline\r\n" and a["utf8_edit_compatible"]
    assert b["status"] == "metadata_only" and "content" not in b


def test_bounded_globs_respect_generated_dirs_and_explicit_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    for name in ("src/a.py", "src/nested/b.py", "src/node_modules/c.py", "src/nested/x.txt", "explicit.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"one\ntwo\n")
    result = batch_read.read_paths([{"glob": "src/**/*.py", "start_line": 2, "end_line": 2}, "explicit.txt"], line_numbers=False)
    assert [r["path"] for r in result["results"]] == ["src/a.py", "src/nested/b.py", "explicit.txt"]
    assert result["results"][0]["content"] == "two\n"
    assert result["glob_expansions"] == [{"glob": "src/**/*.py", "matched": 2, "truncated": False, "reason": None}]
    included = batch_read.read_paths([{"glob": "src/**/*.py"}], include_generated=True)
    assert any(r["path"] == "src/node_modules/c.py" for r in included["results"])
    no_matches = batch_read.read_paths([{"glob": "src/*.js"}])
    assert no_matches["results"][0]["status"] == "no_matches"


def test_glob_match_limit_reserves_explicit_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(batch_read, "MAX_PATHS", 3)
    for name in ("a.py", "b.py", "c.py", "d.py", "explicit.txt"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    result = batch_read.read_paths([{"glob": "*.py"}, "explicit.txt"])
    assert len(result["results"]) == 3 and result["results"][-1]["path"] == "explicit.txt"
    assert result["glob_expansions"][0]["reason"] == "match_limit"


def test_glob_scan_limit_is_explicit_and_never_reports_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(batch_read, "MAX_GLOB_SCAN", 2)
    for idx in range(4):
        (tmp_path / f"no-match-{idx}.txt").write_text("x", encoding="utf-8")
    result = batch_read.read_paths([{"glob": "*.py"}])
    assert result["results"][0]["status"] == "partial"
    assert result["glob_entries_scanned"] == 2
    assert result["glob_expansions"][0]["reason"] == "scan_limit"


@pytest.mark.parametrize("pattern", ["../*.py", "src/../*.py", "C:/a/*", "//server/share/*", r"\\server\share\*", "a:stream", "src/**a", "/abs/*", "a//b"])
def test_glob_rejects_unsafe_or_ambiguous_patterns(tmp_path, monkeypatch, pattern):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    with pytest.raises(ValueError):
        batch_read.read_paths([{"glob": pattern}])


def test_glob_does_not_report_protected_pla_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "PLA_ROOT", tmp_path.resolve())
    for name in ("ordinary.py", "state/private.py", "config/program_permissions.local.json", "secret.txt"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
    result = batch_read.read_paths([{"glob": "**"}], root="pla", metadata_only=True, include_generated=True)
    actual = {r["path"] for r in result["results"]}
    assert actual == {"ordinary.py", "config"}


def test_glob_never_follows_link(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "outside.py").write_text("outside", encoding="utf-8")
    (root / "local.py").write_text("local", encoding="utf-8")
    try:
        os.symlink(outside, root / "link", target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Creating symlinks requires local platform permission: {exc}")
    monkeypatch.setattr(local_tools, "WORKSPACE", root.resolve())
    result = batch_read.read_paths([{"glob": "**/*.py"}, "."])
    assert [r["path"] for r in result["results"]] == ["local.py", "."]
    assert result["results"][1]["content"] == "local.py"


@pytest.mark.skipif(os.name != "nt", reason="Windows junction test")
def test_glob_never_follows_windows_directory_junction(tmp_path, monkeypatch):
    root, external = tmp_path / "root", tmp_path / "external"
    root.mkdir()
    external.mkdir()
    (external / "private.py").write_bytes(b"private")
    (root / "local.py").write_bytes(b"local")
    link = root / "junction"
    command = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(external)], capture_output=True)
    assert command.returncode == 0, command.stderr
    try:
        monkeypatch.setattr(local_tools, "WORKSPACE", root.resolve())
        result = batch_read.read_paths([{"glob": "**/*.py"}, "."])
        assert [r["path"] for r in result["results"]] == ["local.py", "."]
        assert result["results"][1]["content"] == "local.py"
    finally:
        os.rmdir(link)


def test_binary_metadata_hashes_and_total_input_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(batch_read, "MAX_SOURCE_BYTES", 2)
    monkeypatch.setattr(batch_read, "MAX_INPUT_BYTES", 5)
    raw = b"\x00\xff\x11\x02"
    (tmp_path / "artifact.bin").write_bytes(raw)
    (tmp_path / "another.bin").write_bytes(raw)
    result = batch_read.read_paths(["artifact.bin", "another.bin"], metadata_only=True)
    a, b = result["results"]
    assert a["sha256"] == hashlib.sha256(raw).hexdigest() and a["size"] == 4
    assert "content" not in a and a["status"] == "metadata_only"
    assert b["reason"] == "input_budget_exhausted" and "sha256" not in b
    assert result["returned_bytes"] == 0 and result["input_bytes_reserved"] == 4


def test_metadata_exact_hash_budget_and_empty_file(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(batch_read, "MAX_INPUT_BYTES", 3)
    (tmp_path / "bytes.bin").write_bytes(b"abc")
    (tmp_path / "empty.bin").write_bytes(b"")
    result = batch_read.read_paths(["bytes.bin", "empty.bin"], metadata_only=True)
    assert result["input_bytes_reserved"] == 3
    assert [entry["sha256"] for entry in result["results"]] == [hashlib.sha256(b"abc").hexdigest(), hashlib.sha256(b"").hexdigest()]


def test_broker_glob_and_metadata_schema(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    raw = b"\x00\xfe\xff"
    (tmp_path / "prod.bin").write_bytes(raw)
    response = asyncio.run(server.capability_invoke("core.read_paths", {"paths": [{"glob": "*.bin"}], "metadata_only": True}))
    assert response["status"] == "completed"
    assert response["data"]["results"][0]["sha256"] == hashlib.sha256(raw).hexdigest()


def test_explicit_gb18030_and_bomless_utf16_are_inspection_only(tmp_path, monkeypatch):
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    for encoding in ("gb18030", "utf-16-be", "utf-16-le"):
        raw = "中文\r\n".encode(encoding)
        (tmp_path / "legacy.txt").write_bytes(raw)
        result = batch_read.read_paths(["legacy.txt"], encoding=encoding, line_numbers=False)["results"][0]
        assert result["content"] == "中文\r\n" and not result["utf8_edit_compatible"]
        assert result["sha256"] == hashlib.sha256(raw).hexdigest()


def test_image_header_metadata_never_returns_pixel_payload(tmp_path, monkeypatch):
    import struct, zlib
    monkeypatch.setattr(local_tools, "WORKSPACE", tmp_path.resolve())
    ihdr = b"IHDR" + struct.pack(">IIBBBBB", 320, 240, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + ihdr + struct.pack(">I", zlib.crc32(ihdr))
    (tmp_path / "image.png").write_bytes(png)
    (tmp_path / "broken.png").write_bytes(png[:20])
    a, b = batch_read.read_paths(["image.png", "broken.png"])["results"]
    assert a["image"] == {"format": "png", "header_valid": True, "width": 320, "height": 240, "pixel_data_validated": False}
    assert a["sha256"] == hashlib.sha256(png).hexdigest() and "content" not in a
    assert b["reason"] == "invalid_image_header" and b["image"]["header_valid"] is False


def test_jpeg_gif_webp_headers():
    from tooling.image_metadata import inspect_header
    jpeg = b"\xff\xd8\xff\xc0\x00\x08\x08\x00\x03\x00\x05\x01\xff\xd9"
    gif = b"GIF89a\x05\x00\x03\x00\x00\x00\x00"
    webp_payload = b"VP8X\x0a\x00\x00\x00\x00\x00\x00\x00\x04\x00\x00\x02\x00\x00"
    webp = b"RIFF" + (4 + len(webp_payload)).to_bytes(4, "little") + b"WEBP" + webp_payload
    for raw, fmt in [(jpeg, "jpeg"), (gif, "gif"), (webp, "webp")]:
        info = inspect_header(raw)
        assert info["format"] == fmt and info["header_valid"] and (info["width"], info["height"]) == (5, 3)
