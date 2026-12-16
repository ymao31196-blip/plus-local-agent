from pathlib import Path
import asyncio
import os

import pytest

from execution import toolchain_inspection as toolchains


def test_inspection_is_discovery_not_execution_or_privilege(tmp_path, monkeypatch):
    from execution import sandbox_project
    monkeypatch.setattr(sandbox_project, "sdk_home", lambda name: None)
    path = tmp_path / "tools"
    path.mkdir()
    suffix = ".exe" if os.name == "nt" else ""
    (path / ("python" + suffix)).write_bytes(b"not executed")
    (path / ("node" + suffix)).write_bytes(b"not executed")
    monkeypatch.setenv("PATH", str(path))
    monkeypatch.delenv("PLA_EXECUTION_PYTHON", raising=False)
    monkeypatch.delenv("PLA_EXECUTION_NODE", raising=False)
    monkeypatch.setattr(toolchains, "_fixed_locations", lambda name: [])
    value = toolchains.inspect_toolchains(["python", "node", "go"])
    python, node, go = value["programs"]
    assert python["candidates"][0]["host_program_permitted"] is True
    assert not node["candidates"][0]["host_program_permitted"] and not node["candidates"][0]["session_program_permitted"]
    assert not go["found"] and not value["executed"] and not value["permissions_changed"]


def test_java_home_and_relative_path_filter(tmp_path, monkeypatch):
    from execution import sandbox_project
    monkeypatch.setattr(sandbox_project, "sdk_home", lambda name: None)
    home = tmp_path / "jdk"
    (home / "bin").mkdir(parents=True)
    suffix = ".exe" if os.name == "nt" else ""
    (home / "bin" / ("java" + suffix)).write_bytes(b"fake")
    monkeypatch.setenv("PATH", os.pathsep.join([".", "relative", ""]))
    monkeypatch.setenv("JAVA_HOME", str(home))
    result = toolchains.inspect_toolchains(["java"])
    assert result["path_directories_inspected"] == 0
    assert result["programs"][0]["candidates"][0]["source"] == "tool_home"


def test_explicit_sandbox_sdk_is_discovered_but_not_executed(tmp_path, monkeypatch):
    from execution import sandbox_project
    home = tmp_path / "go-sdk"
    for relative in ("bin/go.exe", "pkg/tool/windows_amd64/compile.exe", "src/runtime/fixture.go"):
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture, never execute")
    monkeypatch.setenv("PLA_SANDBOX_GO_HOME", str(home))
    monkeypatch.setattr(toolchains, "_fixed_locations", lambda name: [])
    monkeypatch.setenv("PATH", "")
    result = toolchains.inspect_toolchains(["go"])
    go = result["programs"][0]
    assert go["sandbox_sdk_provisioned"] and go["candidates"][0]["source"] == "sandbox_sdk"
    assert not result["executed"] and not result["permissions_changed"]


@pytest.mark.parametrize("names", [["../evil"], ["java", "java"], [], ["arbitrary.exe"]])
def test_only_fixed_catalog(names):
    with pytest.raises(ValueError):
        toolchains.inspect_toolchains(names)


def test_routed_toolchain_inspection():
    import server
    detail = server.CAPABILITY_REGISTRY.describe("runtime.toolchain_inspect")
    assert detail["risk_level"] == "read"
    result = asyncio.run(server.capability_invoke("runtime.toolchain_inspect", {"programs": ["python"]}))
    assert result["data"]["programs"][0]["program"] == "python"
    assert result["data"]["permissions_changed"] is False
