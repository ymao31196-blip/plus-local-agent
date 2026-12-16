import hashlib
from pathlib import Path

import pytest
from project import changeset_manager as manager
from tooling import local_tools
from tooling.internal_tool_executor import execute_local_tool


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    root.mkdir()
    monkeypatch.setattr(local_tools, "WORKSPACE", root.resolve())
    return root


def prepare(root, count=2):
    changes = []
    for i in range(count):
        name = f"file{i}.txt"
        (root / name).write_bytes(b"old\n")
        changes.append({"path": name, "expected_sha256": hashlib.sha256(b"old\n").hexdigest(),
                        "patch": "@@ -1 +1 @@\n-old\n+new\n"})
    return changes


@pytest.mark.parametrize("count", [2, 3])
def test_success_and_hashes(workspace, count):
    result = local_tools.apply_changeset(prepare(workspace, count))
    assert result["status"] == "completed"
    assert result["files_requested"] == result["files_applied"] == count
    assert not result["rolled_back"]
    for item in result["results"]:
        assert item["before_sha256"] == hashlib.sha256(b"old\n").hexdigest()
        assert item["after_sha256"] == hashlib.sha256(b"new\n").hexdigest()
        assert (workspace / item["path"]).read_bytes() == b"new\n"
    assert not list(workspace.glob(".changeset-*"))


@pytest.mark.parametrize("bad_patch", [
    "@@ -1 +1 @@\n-wrong\n+new\n",
    "@@ -1 +99 @@\n-old\n+new\n",
    "@@ -5 +1 @@\n-old\n+new\n",
    "--- a/file1.txt\n+++ b/file1.txt\n@@ -1 +1 @@\n-old\n+new\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-x\n+y\n",
    "GIT binary patch\nliteral 0\n",
    "@@ -1 +1 @@\n-old\n+\x00\n",
    "--- /dev/null\n+++ b/file1.txt\n@@ -0,0 +1 @@\n+new\n",
    "--- a/file1.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-old\n",
    "--- a/file1.txt\n+++ b/renamed.txt\n@@ -1 +1 @@\n-old\n+new\n",
    "x" * 1_000_001,
], ids=["context", "new-position", "old-position", "multi-diff", "binary", "nul", "create", "delete", "rename", "size"])
def test_second_patch_failure_changes_nothing(workspace, bad_patch):
    changes = prepare(workspace)
    changes[1]["patch"] = bad_patch
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "error"
    assert result["failed_phase"] == "preflight"
    assert result["files_applied"] == 0
    assert all((workspace / c["path"]).read_bytes() == b"old\n" for c in changes)


def test_hash_conflict_zero_writes(workspace):
    changes = prepare(workspace)
    changes[1]["expected_sha256"] = "0" * 64
    result = execute_local_tool("apply_changeset", {"changes": changes})
    assert not result.ok
    assert result.error["type"] == "FileChangedSinceRead"
    assert result.result["files_applied"] == 0
    assert (workspace / "file0.txt").read_bytes() == b"old\n"


@pytest.mark.parametrize("mode", ["missing", "null", "invalid"])
def test_hash_required(workspace, mode):
    changes = prepare(workspace)
    if mode == "missing":
        del changes[1]["expected_sha256"]
    else:
        changes[1]["expected_sha256"] = None if mode == "null" else "invalid"
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "error" and result["files_applied"] == 0


@pytest.mark.parametrize("rollback_fails", [False, True])
def test_commit_failure_and_rollback_report(workspace, monkeypatch, rollback_fails):
    changes = prepare(workspace, 3)
    replace = manager.os.replace
    calls = 0
    def fail(source, target):
        nonlocal calls
        calls += 1
        if calls == 2 or (calls == 3 and rollback_fails):
            raise OSError("injected replacement failure")
        return replace(source, target)
    monkeypatch.setattr(manager.os, "replace", fail)
    result = local_tools.apply_changeset(changes)
    assert result["failed_phase"] == "commit"
    assert result["rollback_attempted"]
    assert result["rolled_back"] is not rollback_fails
    assert result["files_replaced_before_rollback"] == 1
    assert result["files_applied"] == int(rollback_fails)
    if rollback_fails:
        assert (workspace / result["recovery_files"][0]["backup_path"]).read_bytes() == b"old\n"
        assert result["rollback_errors"][0]["path"] == "file0.txt"
        assert result["unrestored_paths"] == ["file0.txt"]
        assert (workspace / "file0.txt").read_bytes() == b"new\n"
    else:
        assert result["restored_paths"] == ["file0.txt"]
        assert (workspace / "file0.txt").read_bytes() == b"old\n"
    assert (workspace / "file1.txt").read_bytes() == b"old\n"


@pytest.mark.parametrize("external", ["../outside.txt", "absolute", "symlink"])
def test_escape_paths(workspace, external):
    outside = workspace.parent / "outside.txt"
    outside.write_bytes(b"old\n")
    changes = prepare(workspace)
    if external == "absolute":
        external = str(outside)
    elif external == "symlink":
        link = workspace / "link.txt"
        try:
            link.symlink_to(outside)
        except OSError as exc:
            import sys
            if sys.platform != "win32":
                raise
            # A Windows junction exercises the resolved reparse-point boundary
            # without requiring the symbolic-link privilege.
            import _winapi
            junction = workspace / "junction"
            _winapi.CreateJunction(str(outside.parent), str(junction))
            external = "junction/outside.txt"
        else:
            external = "link.txt"
    changes[1]["path"] = external
    result = local_tools.apply_changeset(changes)
    assert result["files_applied"] == 0
    assert result["error"]["type"] == "ValueError"
    assert outside.read_bytes() == b"old\n"


def test_invalid_utf8(workspace):
    changes = prepare(workspace)
    (workspace / "file1.txt").write_bytes(b"\xff")
    changes[1]["expected_sha256"] = hashlib.sha256(b"\xff").hexdigest()
    result = local_tools.apply_changeset(changes)
    assert result["error"]["type"] == "UnicodeDecodeError"
    assert (workspace / "file0.txt").read_bytes() == b"old\n"


def test_mixed_encoded_changeset_preserves_original_bytes(workspace, monkeypatch):
    fixtures = [("le.txt", "utf-16-le", b"\xff\xfe"), ("be.txt", "utf-16-be", b"\xfe\xff"),
                ("legacy.txt", "gb18030", b""), ("utf8.txt", "utf-8", b"\xef\xbb\xbf")]
    changes, originals, expected = [], {}, {}
    for name, codec, bom in fixtures:
        raw = bom + "中文\r\nold\r\n".encode(codec)
        (workspace / name).write_bytes(raw)
        originals[name] = raw
        expected[name] = bom + "中文\r\nnew\r\n".encode(codec)
        changes.append({"path": name, "encoding": codec, "expected_sha256": hashlib.sha256(raw).hexdigest(),
                        "edits": [{"old": "old", "new": "new"}]})
    original_replace = manager.os.replace
    def fail_second(src, dest):
        if Path(dest).name == "be.txt":
            raise OSError("fixture commit failure")
        return original_replace(src, dest)
    with monkeypatch.context() as m:
        m.setattr(manager.os, "replace", fail_second)
        result = local_tools.apply_changeset(changes)
    assert result["rolled_back"] and result["files_applied"] == 0, result
    assert all((workspace / name).read_bytes() == raw for name, raw in originals.items())
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "completed", result
    assert all((workspace / name).read_bytes() == raw for name, raw in expected.items())


@pytest.mark.parametrize("codec,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b""), ("gb18030", b"")])
def test_single_text_tools_preserve_encoding(workspace, codec, bom):
    path = workspace / "sample.txt"
    path.write_bytes(bom + "一\r\nold\r\n".encode(codec))
    read = local_tools.read_text("sample.txt", encoding=codec, line_numbers=False)
    assert read["content"] == "一\r\nold\r\n"
    with pytest.raises(ValueError, match="expected_sha256"):
        local_tools.replace_text("sample.txt", "old", "new", encoding=codec)
    result = local_tools.replace_text("sample.txt", "old", "new", expected_sha256=read["sha256"], encoding=codec)
    assert path.read_bytes() == bom + "一\r\nnew\r\n".encode(codec)
    result = local_tools.apply_patch("sample.txt", edits=[{"old": "new", "new": "二"}], expected_sha256=result["sha256"], encoding=codec)
    assert path.read_bytes() == bom + "一\r\n二\r\n".encode(codec)
    local_tools.write_text("sample.txt", "终\r\n", expected_sha256=result["sha256"], encoding=codec)
    assert path.read_bytes() == bom + "终\r\n".encode(codec)


@pytest.mark.parametrize("alias", ["file0.txt", "./file0.txt", "absolute"])
def test_duplicate_resolved_paths(workspace, alias):
    changes = prepare(workspace)
    changes[1]["path"] = str(workspace / "file0.txt") if alias == "absolute" else alias
    result = local_tools.apply_changeset(changes)
    assert result["files_applied"] == 0
    assert "Duplicate" in result["error"]["message"]


def test_staging_failure_zero_writes(workspace, monkeypatch):
    changes = prepare(workspace)
    stage = manager._stage
    calls = 0
    def fail(target, raw):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError("staging failed")
        return stage(target, raw)
    monkeypatch.setattr(manager, "_stage", fail)
    result = local_tools.apply_changeset(changes)
    assert result["failed_phase"] == "stage"
    assert result["files_applied"] == 0
    assert not list(workspace.glob(".changeset-*"))
    assert (workspace / "file0.txt").read_bytes() == b"old\n"


def test_hash_rechecked_after_staging_before_any_commit(workspace, monkeypatch):
    changes = prepare(workspace)
    stage = manager._stage
    def intervene(target, raw):
        result = stage(target, raw)
        if target.name == "file1.txt":
            (workspace / "file0.txt").write_bytes(b"external\n")
        return result
    monkeypatch.setattr(manager, "_stage", intervene)
    result = local_tools.apply_changeset(changes)
    assert result["error"]["type"] == "FileChangedSinceRead"
    assert result["files_applied"] == result["files_replaced_before_rollback"] == 0
    assert (workspace / "file0.txt").read_bytes() == b"external\n"
    assert (workspace / "file1.txt").read_bytes() == b"old\n"


def test_file_count_and_total_patch_limit(workspace):
    changes = prepare(workspace, 33)
    assert local_tools.apply_changeset(changes)["files_applied"] == 0
    changes = prepare(workspace)
    for change in changes:
        change["patch"] = "@@ -1 +1 @@\n-old\n+" + "x" * 600_000 + "\n"
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "error" and result["files_applied"] == 0


def test_missing_file_rejected(workspace):
    changes = prepare(workspace)
    changes[1]["path"] = "missing.txt"
    assert local_tools.apply_changeset(changes)["files_applied"] == 0
    assert not (workspace / "missing.txt").exists()


def test_create_modify_delete_in_one_changeset(workspace):
    changes = prepare(workspace, 2)
    changes[1] = {"path": "file1.txt", "operation": "delete", "expected_sha256": changes[1]["expected_sha256"]}
    changes.append({"path": "added.txt", "operation": "create", "content": "added\n", "expected_sha256": None})
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "completed", result
    assert result["files_applied"] == 3
    assert (workspace / "file0.txt").read_bytes() == b"new\n"
    assert not (workspace / "file1.txt").exists()
    assert (workspace / "added.txt").read_bytes() == b"added\n"
    assert result["results"][1]["after_sha256"] is None
    assert result["results"][2]["before_sha256"] is None
    assert not list(workspace.glob(".changeset-*"))


def test_create_cannot_overwrite_existing_file(workspace):
    (workspace / "existing.txt").write_bytes(b"existing")
    result = local_tools.apply_changeset([{"path": "existing.txt", "operation": "create", "content": "replacement", "expected_sha256": None}])
    assert result["status"] == "error" and result["files_applied"] == 0
    assert (workspace / "existing.txt").read_bytes() == b"existing"


def test_create_and_delete_rollback_after_later_failure(workspace, monkeypatch):
    changes = prepare(workspace, 2)
    delete = {"path": "file0.txt", "operation": "delete", "expected_sha256": changes[0]["expected_sha256"]}
    create = {"path": "added.txt", "operation": "create", "content": "new", "expected_sha256": None}
    def fail(source, target):
        raise OSError("injected update failure")
    monkeypatch.setattr(manager.os, "replace", fail)
    result = local_tools.apply_changeset([delete, create, changes[1]])
    assert result["status"] == "error" and result["rolled_back"], result
    assert result["files_applied"] == 0
    assert not (workspace / "added.txt").exists()
    assert (workspace / "file0.txt").read_bytes() == b"old\n"
    assert (workspace / "file1.txt").read_bytes() == b"old\n"


def test_new_changeset_operations_use_existing_broker_schema(workspace):
    import asyncio
    import server
    result = asyncio.run(server.capability_invoke("core.apply_changeset", {"changes": [
        {"path": "created.txt", "operation": "create", "expected_sha256": None, "content": "hello"}
    ]}))
    assert result["status"] == "completed", result
    assert (workspace / "created.txt").read_text(encoding="utf-8") == "hello"
    result = asyncio.run(server.capability_invoke("core.apply_changeset", {"changes": [
        {"path": "created.txt", "operation": "delete", "expected_sha256": hashlib.sha256(b"hello").hexdigest()}
    ]}))
    assert result["status"] == "completed", result
    assert not (workspace / "created.txt").exists()


@pytest.mark.parametrize("original,patch,expected", [
    (b"", "@@ -0,0 +1 @@\n+new\n", b"new\n"),
    (b"old\n", "@@ -1 +0,0 @@\n-old\n", b""),
    (b"old\n", "@@ -1,0 +2 @@\n+new\n", b"old\nnew\n"),
    (b"old", "@@ -1 +1 @@\n-old\n\\ No newline at end of file\n+new\n", b"new\n"),
    (b"old\n", "@@ -1 +1 @@\n-old\n+new\n\\ No newline at end of file\n", b"new"),
    (b"old\r\n", "@@ -1 +1 @@\n-old\n+new\n", b"new\r\n"),
])
def test_exact_newline_and_zero_count_hunks(workspace, original, patch, expected):
    (workspace / "a.txt").write_bytes(original)
    result = local_tools.apply_changeset([{"path": "a.txt", "expected_sha256": hashlib.sha256(original).hexdigest(), "patch": patch}])
    assert result["status"] == "completed", result
    assert (workspace / "a.txt").read_bytes() == expected


def test_hardlink_duplicate(workspace):
    import os
    changes = prepare(workspace, 1)
    os.link(workspace / "file0.txt", workspace / "alias.txt")
    changes.append({**changes[0], "path": "alias.txt"})
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "error"
    assert "Duplicate file" in result["error"]["message"]


def test_rollback_does_not_overwrite_external_edit(workspace, monkeypatch):
    changes = prepare(workspace)
    replace = manager.os.replace
    def intervene(source, target):
        if target.name == "file1.txt":
            (workspace / "file0.txt").write_bytes(b"external\n")
            raise OSError("commit failed")
        return replace(source, target)
    monkeypatch.setattr(manager.os, "replace", intervene)
    result = local_tools.apply_changeset(changes)
    assert result["rollback_errors"][0]["type"] == "FileChangedSinceRead"
    assert (workspace / "file0.txt").read_bytes() == b"external\n"
    assert result["recovery_files"]


def test_concurrent_changesets_serialize_hash_preconditions(workspace):
    from concurrent.futures import ThreadPoolExecutor
    changes = prepare(workspace)
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: local_tools.apply_changeset(changes), range(2)))
    assert sorted(result["status"] for result in results) == ["completed", "error"]
    failure = next(result for result in results if result["status"] == "error")
    assert failure["error"]["type"] == "FileChangedSinceRead"
    assert failure["files_applied"] == 0


def test_manual_two_file_fixture_through_mcp(workspace):
    import asyncio
    import shutil
    from fastmcp import Client
    from server import mcp
    fixture = Path(__file__).resolve().parents[1] / "docs" / "fixtures" / "changeset_demo"
    shutil.copytree(fixture, workspace / "changeset_demo", ignore=shutil.ignore_patterns("__pycache__"))

    async def run():
        async with Client(mcp) as client:
            async def call(name, arguments):
                provider = "runtime" if name == "run_process" else "core"
                result = (await client.call_tool_mcp("capability_invoke", {
                    "capability_id": f"{provider}.{name}", "arguments": arguments}, meta={"openai/session":"test_changeset-owner"})).structured_content
                return result["data"]
            before = await call("run_process", {"program": "pytest", "args": ["changeset_demo", "-q"], "backend": "in_process"})
            assert "returncode" in before, before
            assert before["returncode"] != 0 and "2 failed" in before["stdout"], before
            changes = []
            for path, old, new in [("math_a.py", "a - b", "a + b"), ("math_b.py", "value + 2", "value * 2")]:
                path = "changeset_demo/" + path
                read = await call("read_text", {"path": path})
                changes.append({"path": path, "expected_sha256": read["sha256"],
                                "patch": f"@@ -2 +2 @@\n-    return {old}\n+    return {new}\n"})
            transaction = await call("apply_changeset", {"changes": changes})
            assert transaction["status"] == "completed"
            assert transaction["files_applied"] == 2
            after = await call("run_process", {"program": "pytest", "args": ["changeset_demo", "-q"], "backend": "in_process"})
            assert after["returncode"] == 0 and "2 passed" in after["stdout"]
    asyncio.run(run())

def test_replace_text_preserves_crlf_and_mixed_endings(workspace):
    target = workspace / "a.txt"
    original = b"keep\nold\r\nnext\r\nend\n"
    target.write_bytes(original)
    result = local_tools.replace_text("a.txt", "old\nnext", "new\nsecond",
                                      expected_sha256=hashlib.sha256(original).hexdigest())
    assert result["replacements"] == 1
    assert target.read_bytes() == b"keep\nnew\r\nsecond\r\nend\n"


def test_replace_text_all_and_count_zero(workspace):
    target = workspace / "a.txt"
    target.write_bytes(b"a\r\na\r\n")
    result = local_tools.replace_text("a.txt", "a", "b", count=-1)
    assert result["replacements"] == 2 and target.read_bytes() == b"b\r\nb\r\n"
    result = local_tools.replace_text("a.txt", "b", "c", count=0)
    assert result["replacements"] == 0 and target.read_bytes() == b"b\r\nb\r\n"


def test_structured_single_file_preserves_crlf_and_final_newline(workspace):
    target = workspace / "a.txt"
    raw = b"start\r\nold\r\nend"
    target.write_bytes(raw)
    result = local_tools.apply_patch("a.txt", expected_sha256=hashlib.sha256(raw).hexdigest(),
                                     edits=[{"old": "old\nend", "new": "new\nlast"}])
    assert result["status"] == "completed"
    assert target.read_bytes() == b"start\r\nnew\r\nlast"


def test_structured_single_file_checks_exact_match_count(workspace):
    target = workspace / "a.txt"
    raw = b"x\r\nx\r\n"
    target.write_bytes(raw)
    expected = hashlib.sha256(raw).hexdigest()
    with pytest.raises(local_tools.TextMatchError):
        local_tools.apply_patch("a.txt", expected_sha256=expected,
                                edits=[{"old": "x", "new": "y"}])
    assert target.read_bytes() == raw
    result = local_tools.apply_patch("a.txt", expected_sha256=expected,
                                     edits=[{"old": "x", "new": "y", "expected_matches": 2}])
    assert result["status"] == "completed" and target.read_bytes() == b"y\r\ny\r\n"


@pytest.mark.parametrize("kwargs", [
    {"edits": [{"old": "old", "new": "new"}]},
    {"patch": "@@ -1 +1 @@\n-old\n+new\n", "edits": [{"old": "old", "new": "new"}]},
    {},
])
def test_structured_single_file_requires_hash_and_exclusive_input(workspace, kwargs):
    target = workspace / "a.txt"
    target.write_bytes(b"old\n")
    with pytest.raises(ValueError):
        local_tools.apply_patch("a.txt", **kwargs)
    assert target.read_bytes() == b"old\n"


def test_structured_changeset_can_mix_patch_and_edits(workspace):
    changes = prepare(workspace)
    changes[1].pop("patch")
    changes[1]["edits"] = [{"old": "old", "new": "first"}, {"old": "first", "new": "second"}]
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "completed"
    assert (workspace / "file0.txt").read_bytes() == b"new\n"
    assert (workspace / "file1.txt").read_bytes() == b"second\n"


def test_structured_changeset_failure_leaves_all_files_unchanged(workspace):
    changes = prepare(workspace)
    changes[1].pop("patch")
    changes[1]["edits"] = [{"old": "old", "new": "new"}, {"old": "absent", "new": "bad"}]
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "error" and result["failed_phase"] == "preflight"
    assert result["error"]["type"] == "TextMatchError" and result["files_applied"] == 0
    assert all((workspace / c["path"]).read_bytes() == b"old\n" for c in changes)


@pytest.mark.parametrize("edit", [
    {"old": "", "new": "bad"},
    {"old": "old", "new": "bad", "expected_matches": 0},
    {"old": "old", "new": "bad", "expected_matches": True},
    {"old": "old", "new": "\x00"},
    {"old": "old", "new": "bad", "extra": True},
])
def test_invalid_edit_zero_writes(workspace, edit):
    changes = prepare(workspace)
    changes[1].pop("patch")
    changes[1]["edits"] = [edit]
    result = local_tools.apply_changeset(changes)
    assert result["status"] == "error" and result["files_applied"] == 0
    assert all((workspace / c["path"]).read_bytes() == b"old\n" for c in changes)


@pytest.mark.parametrize("error_type,message,detail", [
    ("FileChangedSinceRead", "File hash precondition failed", "hash_conflict"),
    ("PatchApplyError", "patch target content does not match", "patch_context_mismatch"),
    ("PatchApplyError", "patch hunk line counts do not match its header", "patch_format"),
    ("TextMatchError", "Target text not found", "text_not_found"),
    ("TextMatchError", "Expected 1 exact matches, found 2", "text_match_count"),
    ("ValueError", "bad request", "edit_validation"),
])
def test_structured_file_failure_diagnostic_is_specific(error_type, message, detail):
    from runtime.failure_diagnostics import result_diagnostic, failure_projection
    error = {"type": error_type, "message": message}
    value = {"status": "failed", "is_error": True,
             "data": {"status": "error", "failed_phase": "preflight", "error": error}}
    result = result_diagnostic(value)
    assert result == {"failure_class": "validation_error", "failure_detail": detail,
                      "failed_phase": "preflight"}
    assert failure_projection({**result, "message": message}) == result


def test_failure_diagnostic_commit_io_and_path_denial():
    from runtime.failure_diagnostics import result_diagnostic
    assert result_diagnostic({"is_error": True, "data": {"status": "error",
        "failed_phase": "commit", "error": {"type": "OSError", "message": "write failed"}}}) == {
        "failure_class": "execution_error", "failure_detail": "write_failed", "failed_phase": "commit"}
    assert result_diagnostic({"is_error": True, "data": {"status": "error",
        "failed_phase": "preflight", "error": {"type": "ValueError", "message": "path outside root"}}}) == {
        "failure_class": "policy_denied", "policy_reason": "outside_root", "failed_phase": "preflight"}
