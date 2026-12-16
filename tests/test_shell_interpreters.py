"""Shared interpreter discovery and one-shot launch tests."""
from pathlib import Path
import os
import subprocess
from unittest.mock import Mock
import asyncio

import pytest

from execution import shell_interpreters as shells


def _items(catalog):
    return {item["id"]: item for item in catalog["shells"]}


def test_catalog_reports_real_interpreters_and_admin_boundary():
    catalog = shells.discover_shells()
    assert catalog["platform"] == "windows"
    assert catalog["elevation"] in {"standard", "elevated", "unknown"}
    assert catalog["admin_shell_supported"] is False
    items = _items(catalog)
    assert set(items) == set(shells.SHELLS)
    assert items["powershell"]["available"] is True
    assert items["cmd"]["available"] is True
    assert items["pwsh"]["available"] is False or Path(items["pwsh"]["executable"]).is_file()
    if items["git-bash"]["available"]:
        assert Path(items["git-bash"]["executable"]).is_file()
    if not items["wsl"]["distributions"]:
        assert items["wsl"]["available"] is False
        assert "no Linux distribution" in items["wsl"]["diagnostic"]


def test_wsl_output_decoder_handles_utf16_and_empty_lists():
    assert shells._wsl_text("Ubuntu\r\nDebian\r\n".encode("utf-16-le")) == "Ubuntu\r\nDebian\r\n"
    assert shells._wsl_text(b"") == ""


def test_resolve_wsl_requires_an_exact_registered_distribution(monkeypatch):
    monkeypatch.setattr(shells, "discover_shells", lambda: {
        "platform": "windows", "elevation": "standard", "shells": [
            {"id": name, "display_name": name, "available": name == "wsl",
             "executable": r"C:\\Windows\\System32\\wsl.exe" if name == "wsl" else None,
             "distributions": ["Ubuntu", "Debian"] if name == "wsl" else None,
             "install_source": "fixture"}
            for name in shells.SHELLS
        ]
    })
    with pytest.raises(shells.ShellUnavailable, match="Multiple WSL distributions"):
        shells.resolve_interpreter("wsl")
    assert shells.resolve_interpreter("wsl", "Debian").distribution == "Debian"
    with pytest.raises(shells.ShellUnavailable, match="not registered"):
        shells.resolve_interpreter("wsl", "Arch")


def _mock_wsl_registry(monkeypatch):
    def catalog():
        return {
            "platform": "windows", "elevation": "standard", "shells": [
                {"id": name, "display_name": name, "available": name == "wsl",
                 "executable": r"C:\\Windows\\System32\\wsl.exe" if name == "wsl" else None,
                 "distributions": ["Ubuntu"] if name == "wsl" else None,
                 "install_source": "fixture"}
                for name in shells.SHELLS
            ]
        }
    monkeypatch.setattr(shells, "discover_shells", catalog)
    monkeypatch.setattr(shells, "_verify_wsl_runtime", lambda _interpreter: None)


def test_wsl_interactive_and_oneshot_launches_use_fixed_bootstraps(tmp_path, monkeypatch):
    _mock_wsl_registry(monkeypatch)
    paths = iter(("/mnt/c/work", "/mnt/c/private-temp"))
    monkeypatch.setattr(shells, "_wsl_path", lambda *_: next(paths))
    interactive = shells.build_interactive_launch("wsl", tmp_path, distribution="Ubuntu")
    assert interactive.argv[0].endswith("wsl.exe")
    assert "--distribution" in interactive.argv and "Ubuntu" in interactive.argv
    assert "/usr/bin/setsid" in interactive.argv
    assert 'cd "$1"' in interactive.argv[7]
    assert interactive.argv[-1] == "/mnt/c/work"

    paths = iter(("/mnt/c/work", "/mnt/c/private-temp"))
    monkeypatch.setattr(shells, "_wsl_path", lambda *_: next(paths))
    launch = shells.build_oneshot_launch("wsl", "printf 'PLA_WSL_FIXTURE'", tmp_path,
                                         distribution="Ubuntu", temp_dir=tmp_path, timeout=30)
    assert launch.argv[0].endswith("wsl.exe")
    assert launch.argv[-4] == "PLA_ONESHOT"
    assert launch.argv[-3].startswith("printf")
    assert launch.argv[-1] == "/mnt/c/work"
    assert "setsid" in launch.argv[6] and '"$1"' in launch.argv[6]
    launch.cleanup()


def test_wsl_process_group_termination_verifies_group_absence(monkeypatch):
    interpreter = shells.ShellInterpreter(
        "wsl", "WSL", Path(r"C:\\Windows\\System32\\wsl.exe"), True,
        distribution="Ubuntu", distributions=("Ubuntu",),
    )
    calls = []

    def fake_run(resolved, args, *, timeout=10):
        calls.append((resolved, args, timeout))
        return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(shells, "_wsl_run", fake_run)
    shells.terminate_wsl_process_group(interpreter, 12345)
    assert len(calls) == 1
    assert calls[0][1][:2] == ["/bin/bash", "-c"]
    assert "/bin/kill -TERM -- -12345" in calls[0][1][2]
    assert "/bin/kill -KILL -- -12345" in calls[0][1][2]
    with pytest.raises(RuntimeError, match="process group is not known"):
        shells.terminate_wsl_process_group(interpreter, None)


def test_cmd_oneshot_script_executes_and_cleans_private_script(tmp_path):
    scripts_before = set(tmp_path.glob("pla-shell-*.cmd"))
    launch = shells.build_oneshot_launch("cmd", "echo PLA_CMD_ONESHOT_OK", tmp_path,
                                        temp_dir=tmp_path, timeout=10)
    try:
        script_path = Path(launch.argv[-1])
        script_bytes = script_path.read_bytes()
        assert not script_bytes.startswith(b"\xef\xbb\xbf")
        assert script_bytes.startswith(b"@echo off\r\n")
        result = subprocess.run(launch.argv, cwd=launch.cwd, env=launch.env,
                                capture_output=True, text=True, timeout=15, check=False)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "PLA_CMD_ONESHOT_OK" in result.stdout, (result.stdout, result.stderr)
    finally:
        if launch.cleanup:
            launch.cleanup()
    assert set(tmp_path.glob("pla-shell-*.cmd")) == scripts_before


@pytest.mark.skipif(not _items(shells.discover_shells())["git-bash"]["available"], reason="Git Bash not installed")
def test_git_bash_oneshot_script_executes(tmp_path):
    launch = shells.build_oneshot_launch("git-bash", "printf 'PLA_GIT_BASH_ONESHOT_OK\\n'", tmp_path,
                                        temp_dir=tmp_path, timeout=10)
    result = subprocess.run(launch.argv, cwd=launch.cwd, env=launch.env,
                            capture_output=True, text=True, timeout=15, check=False)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "PLA_GIT_BASH_ONESHOT_OK" in result.stdout, (result.stdout, result.stderr)


def test_powershell_oneshot_is_encoded_and_shell_false():
    launch = shells.build_oneshot_launch("powershell", "Write-Output 'PLA_PS_ONESHOT_OK'", Path.cwd(), timeout=10)
    assert launch.argv[1:4] == ("-NoLogo", "-NoProfile", "-NonInteractive")
    assert launch.argv[4] == "-EncodedCommand"
    assert "PLA_PS_ONESHOT_OK" in __import__("base64").b64decode(launch.argv[5]).decode("utf-16-le")


def test_interactive_launch_vectors_are_fixed_and_do_not_use_shell_true(tmp_path):
    catalog = _items(shells.discover_shells())
    for shell in ("powershell", "cmd", "git-bash"):
        if not catalog[shell]["available"]:
            continue
        launch = shells.build_interactive_launch(shell, tmp_path)
        assert launch.argv[0] == catalog[shell]["executable"]
        assert launch.interpreter.shell == shell
        assert launch.metadata["elevation"] == "standard"
        if shell == "cmd":
            assert launch.argv[1:] == ("/Q", "/D")
        if shell == "git-bash":
            assert "--noprofile" in launch.argv and "--norc" in launch.argv


def test_unavailable_pwsh_and_unconfigured_wsl_have_truthful_diagnostics():
    catalog = _items(shells.discover_shells())
    if not catalog["pwsh"]["available"]:
        with pytest.raises(shells.ShellUnavailable, match="PowerShell 7"):
            shells.resolve_interpreter("pwsh")
    if not catalog["wsl"]["distributions"]:
        with pytest.raises(shells.ShellUnavailable, match="no Linux distribution"):
            shells.resolve_interpreter("wsl")


def test_shell_catalog_is_registered_and_invokable_through_runtime_provider():
    from capabilities.capability_broker import CapabilityBroker
    from capabilities.capability_registry import CapabilityRegistry
    from capabilities.provider_runtime_capabilities import register_provider_runtime_capabilities
    from mcp_runtime.mcp_client_manager import MCPClientManager

    registry = CapabilityRegistry()
    broker = CapabilityBroker(registry, MCPClientManager(registry))
    register_provider_runtime_capabilities(registry, broker, Mock())
    descriptors = registry.catalog("runtime")["capabilities"]
    assert "runtime.shell_catalog" in {item["id"] for item in descriptors}
    result = asyncio.run(broker.invoke("runtime.shell_catalog", {}))
    assert result["is_error"] is False, result
    assert {item["id"] for item in result["data"]["shells"]} == set(shells.SHELLS)
