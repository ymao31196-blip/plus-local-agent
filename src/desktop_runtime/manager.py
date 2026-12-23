"""Private stdio management RPC. No Shell, tool invocation or public listener."""
from __future__ import annotations

import argparse
import asyncio
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import secrets
import subprocess
import sys
from threading import Lock, RLock, Thread
import time
import urllib.error
import urllib.request

from desktop_runtime.config import DesktopConfig, atomic_write, redact
from desktop_runtime.health import TunnelReadiness
from desktop_runtime.lifecycle_supervisor import DesktopLifecycleSupervisor
from desktop_runtime.mode_engine import ModeEngineProcess
from desktop_runtime.components import ComponentProject
from desktop_runtime.pet_companion import PetCompanion
from desktop_runtime.routing_guide import read_guide, save_guide
from desktop_runtime.updates import check_stable_release
from desktop_runtime.update_safety import unfinished_tasks
from desktop_runtime.capability_bridge import checked_provider_action, checked_skill_action
from host.workspace_manager import workspace_registry_status, workspace_registry_upsert, workspace_registry_remove
from execution.user_program_permissions import snapshot as program_permissions_snapshot, change_permission
from execution.reviewed_shell import list_pending as shell_review_pending, receipt_errors as shell_review_receipt_errors, desktop_decide as shell_review_decide, cancel_active as shell_review_cancel_active
from execution.reviewed_shell import rule_snapshot as shell_review_rules, grant_exact_rule, revoke_exact_rule, dispatch_exact_rules
from runtime.runtime_context import terminate_owned_process_tree
from runtime.activity_runtime import recent_activity
from runtime.conversation_activity import automatic_conversation_summary, DESKTOP_MANAGEMENT_META


class Manager:
    def __init__(self, data: Path, resources: Path, *, mode_engine_artifact: Path | None = None,
                 isolated_mode_engine: bool = False):
        data = data.resolve()
        resources = resources.resolve()
        if data == resources or resources in data.parents or data in resources.parents:
            raise ValueError("Private data must not overlap application resources")
        self.config = DesktopConfig(data)
        self.resources = resources.resolve()
        self.components = ComponentProject(data, resources)
        self.pet = PetCompanion(data)
        self.children = {}
        self._installer_locks = {}
        self._installer_gate_mutex = Lock()
        self.logs = deque(maxlen=500)
        self.log_lock = Lock()
        self.local_verified = False
        self.runtime_started_at = None  # This manager's current owned Runtime session.
        self.last_error = ""
        self._secret = ""
        self._web_api_token = ""
        self.readers = {}
        self.tunnel_readiness = TunnelReadiness()
        self._runtime_control_lock = RLock()
        # A packaged resource is selected only when an explicit candidate
        # installer build included it. Otherwise keep the development opt-in.
        bundled_mode_engine = resources / "mode-engine"
        packaged_mode_engine = mode_engine_artifact is None and bundled_mode_engine.exists()
        if packaged_mode_engine:
            mode_engine_artifact = bundled_mode_engine
        self.mode_engine = (
            ModeEngineProcess(mode_engine_artifact, data / "mode-engine", port=0 if isolated_mode_engine else 48765,
                              require_portable=packaged_mode_engine)
            if mode_engine_artifact is not None else None
        )
        self._mode_engine_error = ""
        self._shell_rule_last_tick = 0.0
        self._lifecycle_supervisor = DesktopLifecycleSupervisor(
            self.config.root,
            self._restart_runtime_for_lifecycle_request,
            idle_callback=self._dispatch_shell_rules,
        )

    def _dispatch_shell_rules(self):
        now = time.monotonic()
        if now - self._shell_rule_last_tick < 1.0:
            return
        self._shell_rule_last_tick = now
        # Avoid blocking Runtime stop/restart or joining a worker waiting for this lock.
        if not self._runtime_control_lock.acquire(blocking=False):
            return
        try:
            if not self._alive("runtime"):
                return
            result = dispatch_exact_rules(self.config.root, self.resources, self.config.workspace_path)
            if result is None:
                from execution.reviewed_shell import dispatch_policy_authorized
                result = dispatch_policy_authorized(self.config.root, self.resources, self.config.workspace_path)
            if result is None:
                from execution.host_shell_session import dispatch_policy_authorized as dispatch_host_policy
                result = dispatch_host_policy(self.config.root, self.resources, self.config.workspace_path)
            if result is not None:
                self._record("Local Shell authorization: " + result["status"] + " " + result["request_id"])
        except Exception:
            # A shell rule/storage failure must not take down lifecycle supervision.
            return
        finally:
            self._runtime_control_lock.release()

    def _revoke_policy_authorized_shells(self):
        """Stop active auto-authorized work when the user changes local policy."""
        from execution.reviewed_shell import cancel_policy_authorized_active
        from execution.host_shell_session import desktop_list, desktop_terminate
        errors = []
        try:
            cancelled_one_shot = cancel_policy_authorized_active(self.config.root)
        except Exception as exc:
            cancelled_one_shot = None
            errors.append("one-shot cancellation: " + str(exc)[:500])
        terminated_interactive = 0
        try:
            state = desktop_list(self.config.root)
        except Exception as exc:
            state = {"active": []}
            errors.append("interactive session inventory: " + str(exc)[:500])
        if state.get("errors"):
            errors.append("one or more Host Shell receipts are unreadable")
        for item in state.get("active", []):
            if item.get("approval_source") not in {"desktop_trusted_policy", "desktop_unrestricted_policy"}:
                continue
            try:
                desktop_terminate(item["request_id"], storage=self.config.root)
                terminated_interactive += 1
            except (ValueError, OSError, KeyError) as exc:
                errors.append("terminate " + str(item.get("request_id", "unknown")) + ": " + str(exc)[:300])
                continue
        return {"one_shot_cancelled": cancelled_one_shot,
                "interactive_termination_requested": terminated_interactive,
                "complete": not errors, "errors": errors}

    def _redact_secrets(self, value):
        return redact(redact(value, self._secret), self._web_api_token)

    def _record(self, text):
        clean = self._redact_secrets(text)[:4000]
        with self.log_lock:
            self.logs.append(clean)
            path = self.config.root / "logs" / "desktop.log"
            if path.exists() and path.stat().st_size > 2_000_000:
                os.replace(path, path.with_suffix(".previous.log"))
            with path.open("a", encoding="utf-8") as stream:
                stream.write(clean + "\n")

    @contextmanager
    def _startup_phase(self, name):
        # Keep diagnostics useful even when the bridge stops receiving stdout.
        # Only fixed stage labels, durations, and exception classes are logged.
        started = time.monotonic()
        def report(outcome):
            try:
                self._record(f"[startup] {name} {outcome} ({time.monotonic() - started:.2f}s)")
            except OSError:
                pass  # Diagnostic storage must not decide Runtime availability.
        report("begin")
        try:
            yield
        except BaseException as exc:
            report("failed: " + type(exc).__name__)
            raise
        else:
            report("complete")

    def _spawn(self, role, command, env):
        process = subprocess.Popen(command, cwd=self.config.root, env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.children[role] = process
        def collect():
            for line in iter(process.stdout.readline, b""):
                self._record(f"[{role}] " + line.decode("utf-8", errors="replace").rstrip())
            process.stdout.close()
        reader = Thread(target=collect, daemon=True)
        self.readers[role] = reader
        reader.start()
        return process

    def _component_operation_gate(self):
        from desktop_runtime.component_lock import ComponentInstallLock
        # Do not require the UI to poll installation_status before another
        # operation can run; finished children no longer own the environment.
        with self._installer_gate_mutex:
            names = list(self._installer_locks)
        for name in names:
            child = self.children.get(name)
            if child is not None and child.poll() is not None:
                self._release_finished_installer(name, child)
        return ComponentInstallLock(self.config.root)

    def _release_finished_installer(self, role, child):
        with self._installer_gate_mutex:
            if self.children.get(role) is not child or child.poll() is None:
                return
            ownership = self._installer_locks.pop(role, None)
            if ownership is not None:
                ownership.release()

    def _watch_installer(self, role, child):
        try:
            child.wait()
        except Exception:
            return  # Status polling remains a fallback.
        self._release_finished_installer(role, child)

    def _spawn_installer(self, role, command):
        from desktop_runtime.installer import installation_conflict_ids
        ownership = self._component_operation_gate()
        ownership.acquire()
        try:
            item = role.partition(':')[2]
            provider_id = item.removeprefix('repository-')
            if self._alive('runtime'):
                actual = self._invoke_management_capability('runtime.provider_catalog', {})['data']['providers']
                if any(row['provider_id'] in installation_conflict_ids(provider_id)
                       and row.get('lifecycle', {}).get('enabled')
                       for row in actual if row.get('lifecycle')):
                    raise ValueError('Disable this provider before updating its environment')
            if item.startswith('repository-'):
                receipt = self.components.root / 'receipts' / (item + '.json')
                if receipt.exists():
                    if not receipt.resolve().is_relative_to(self.components.root):
                        raise ValueError('Receipt escapes private components')
                    receipt.unlink()
            ticket = ownership.prepare_worker()
            process = self._spawn(role, [*command, '--installer-handoff', ticket], self._environment())
        except BaseException:
            ownership.release()
            raise
        with self._installer_gate_mutex:
            self._installer_locks[role] = ownership
        if callable(getattr(process, 'wait', None)):
            Thread(target=self._watch_installer, args=(role, process), daemon=True).start()
        return process

    def _reconcile_skill_permissions(self):
        """Revoke stale Skill grants when a workspace root is removed or restricted.

        Never infer replacement roots from matching paths: re-authorization is
        always an explicit user decision. Preserve malformed files for review.
        """
        path = self.components.root / "config/skill-library.desktop.json"
        if not path.is_file():
            return {"revoked_read": [], "revoked_write": []}
        value = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(value, dict)
                or set(value) != {"local_roots", "writable_roots"}
                or any(not isinstance(value[key], list)
                       or any(not isinstance(item, str) or not item
                              for item in value[key])
                       for key in ("local_roots", "writable_roots"))):
            raise ValueError("Invalid desktop Skill permissions; file preserved")
        roots = workspace_registry_status(self.config.workspace_path, self.resources)["roots"]
        roots["workspace"] = {"path": str(self.config.root / "workspace"),
                              "read": True, "write": True, "execute": True}
        readable = {name for name, root in roots.items() if root.get("read") is True}
        writable = {name for name, root in roots.items()
                    if root.get("read") is True and root.get("write") is True}
        old_read, old_write = set(value["local_roots"]), set(value["writable_roots"])
        new_read = old_read & readable
        new_write = old_write & new_read & writable
        revoked_read = sorted(old_read - new_read)
        revoked_write = sorted(old_write - new_write)
        if revoked_read or revoked_write:
            atomic_write(path, json.dumps({
                "local_roots": sorted(new_read),
                "writable_roots": sorted(new_write),
            }).encode("utf-8"))
            self._record("Revoked stale Skill Library workspace grants: "
                         f"read={revoked_read}, write={revoked_write}. "
                         "No new grants were added.")
        return {"revoked_read": revoked_read, "revoked_write": revoked_write}

    def _reconcile_web_api_roots(self):
        available = {"workspace", *workspace_registry_status(
            self.config.workspace_path, self.resources
        )["roots"]}
        previous = list(self.config.value["web_api_allowed_roots"])
        retained = [root for root in previous if root in available]
        if retained != previous:
            changes = {"web_api_allowed_roots": retained}
            if not retained:
                changes["web_api_enabled"] = False
            self.config.save(changes)
            self._record(
                "Revoked Web API access to removed workspace roots: "
                + ", ".join(sorted(set(previous) - set(retained)))
            )
        return {"retained_roots": retained, "revoked_roots": sorted(set(previous) - set(retained))}

    def _environment(self):
        # Never inherit developer provider/Tunnel overrides or unrelated credentials.
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PLA_", "AGENT_", "CONTROL_PLANE_", "CLOUDFLARED_", "MCP_", "SKILL_LIBRARY_"))
               and k not in {"OPENAI_API_KEY", "PYTHONPATH", "PYTHONHOME"}}
        # Exactly four operator-provisioned SDK paths. The Runner validates
        # installation layout and copies the SDK to each disposable workspace;
        # these are not MCP arguments or expanded program/root permissions.
        for sdk in ("JAVA", "GO", "DOTNET", "RUST"):
            key = "PLA_SANDBOX_" + sdk + "_HOME"
            configured = self.config.value.get("sandbox_sdk_homes", {}).get(sdk.lower())
            if configured:
                env[key] = configured
            elif key in os.environ:
                env[key] = os.environ[key]
        root = self.config.root
        self.components.stage(self.config.value["browser_port"])
        # The provider rejects removed workspace names during startup.
        self._reconcile_skill_permissions()
        selected = set(self.components.preferences()["enabled"])
        if self.config.value["browser_enabled"]:
            selected.add("browser")
        env.update(PLA_DATA_ROOT=str(root), AGENT_PLA_ROOT=str(self.resources),
                   PLA_DESKTOP_RUNTIME="1",
                    PLA_PROGRAM_PERMISSIONS_FILE=str(root / "config" / "program_permissions.json"),
                   PLA_RUNTIME_PORT=str(self.config.value["runtime_port"]), PLA_TUNNEL_HEALTH_PORT=str(self.config.value["health_port"]),
                   PLA_RESOURCE_ROOT=str(self.components.root), PLA_INSTALL_RESOURCES=str(self.resources),
                   PLA_BROWSER_PORT=str(self.config.value["browser_port"]),
                   AGENT_WORKSPACE=str(root / "workspace"),
                   AGENT_WORKSPACES_CONFIG=str(self.config.workspace_path),
                   PLA_DESKTOP_MANIFEST_DIR=str(self.components.manifest_dir),
                    PLA_DISCOVERY_MANIFEST_DIR=str(self.resources / "provider-assets" / "discovery_manifests"),
                   PLA_EXTERNAL_PROVIDERS=",".join(sorted(selected)), PLA_EXTERNAL_OBSERVERS="")
        for key, filename in (("AGENT_TASK_DB", "tasks"), ("AGENT_TRANSACTION_DB", "transactions"),
                              ("PLA_EVENT_DB", "events"), ("PLA_GATE_DB", "gates"), ("PLA_HOOK_DB", "hooks")):
            env[key] = str(root / "state" / (filename + ".sqlite3"))
        if not getattr(sys, "frozen", False):
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        python_dir = self.resources / "python"
        if (python_dir / "python.exe").exists():
            env["PATH"] = str(python_dir) + os.pathsep + env.get("PATH", "")
            env["PLA_EXECUTION_PYTHON"] = str(python_dir / "python.exe")
        if (self.resources / "node.exe").is_file():
            env["PLA_EXECUTION_NODE"] = str(self.resources / "node.exe")
        return env

    def _ensure_execution_runner(self, runtime_env):
        """Own Runner as a sibling of HTTP, never as an HTTP descendant."""
        from execution.execution_runner_runtime import _validate_ready_identity
        from execution.runner_process_identity import identity_matches, matches_spawned_runner, query_process_identity
        from execution.runner_transport import (
            RunnerSpikeClient, make_pipe_address, read_auth_file,
            wait_for_runner_state, write_auth_file,
        )

        directory = self.config.root / "state" / "execution_runner"
        state_path = directory / "runtime.json"
        auth_path = directory / "runner.auth"

        def validate(process, state):
            if state.get("status") != "ready" or not matches_spawned_runner(process, state):
                raise RuntimeError("Execution Runner state does not belong to the Desktop-owned process")
            response = RunnerSpikeClient(state["address"], read_auth_file(auth_path)).ping()
            _validate_ready_identity(state, response)

        if self._alive("runner"):
            validate(self.children["runner"], json.loads(state_path.read_text(encoding="utf-8")))
            return

        # Never replace authentication/state for a foreign live Runner. A stale
        # PID alone is not ownership; the creation time and image must also match.
        try:
            previous = json.loads(state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            previous = {}
        if not isinstance(previous, dict):
            raise RuntimeError("Invalid Execution Runner ownership state")
        if identity_matches(previous, query_process_identity(previous.get("process_id"))):
            raise RuntimeError("A live Execution Runner is not owned by this Desktop Manager")

        directory.mkdir(parents=True, exist_ok=True)
        state_path.unlink(missing_ok=True)
        auth_path.unlink(missing_ok=True)
        write_auth_file(auth_path)
        try:
            os.chmod(auth_path, 0o600)
        except OSError:
            pass
        address = make_pipe_address()
        # Do not pass HTTP-only Web API credentials to the long-lived Runner.
        env = {key: value for key, value in runtime_env.items()
               if not key.startswith("PLA_WEB_")}
        process = self._spawn("runner", self._command("runner") + [
            "--address", address, "--auth-file", str(auth_path),
            "--state-file", str(state_path),
        ], env)
        validate(process, wait_for_runner_state(state_path, timeout=10))

    def _runtime_launch(self):
        env = self._environment()
        command = self._command("runtime") + [
            "--http", "--host", "127.0.0.1", "--port", str(self.config.value["runtime_port"])
        ]
        self._web_api_token = ""
        if self.config.value["web_api_enabled"]:
            available = {"workspace", *workspace_registry_status(
                self.config.workspace_path, self.resources
            )["roots"]}
            selected = set(self.config.value["web_api_allowed_roots"])
            missing = sorted(selected - available)
            if missing:
                raise ValueError("Web API workspace roots no longer exist: " + ", ".join(missing))
            self._web_api_token = secrets.token_urlsafe(32)
            env.update({
                "PLA_WEB_API_TOKEN": self._web_api_token,
                "PLA_WEB_ALLOWED_TOOLS": ",".join(self.config.value["web_api_allowed_tools"]),
                "PLA_WEB_ALLOWED_ORIGINS": ",".join(self.config.value["web_api_allowed_origins"]),
                "PLA_WEB_ALLOWED_ROOTS": ",".join(self.config.value["web_api_allowed_roots"]),
            })
            command.append("--web-api")
        return command, env

    def _command(self, role):
        if getattr(sys, "frozen", False):
            return [sys.executable, role]
        return [sys.executable, str(Path(__file__).with_name("entry.py")), role]

    def _tunnel_environment(self):
        # The vendor honors many config/profile/log environment variables. Pass
        # only OS/network prerequisites, never a developer profile or raw-log flag.
        allowed = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
                   "HOMEDRIVE", "HOMEPATH", "PATH", "PATHEXT", "COMSPEC", "USERNAME", "USERDOMAIN",
                   "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "NUMBER_OF_PROCESSORS",
                   "PROCESSOR_ARCHITECTURE", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                   "SSL_CERT_FILE", "SSL_CERT_DIR", "LANG", "LC_ALL"}
        return {key: value for key, value in os.environ.items() if key.upper() in allowed}

    def _alive(self, role):
        child = self.children.get(role)
        return child is not None and child.poll() is None

    def _stop_pet(self):
        # Terminate only the exact child owned by this manager, never arbitrary
        # python/pythonw processes belonging to the user.
        process = self.children.pop("agent-pet", None)
        if process is not None:
            terminate_owned_process_tree(process)
        reader = self.readers.pop("agent-pet", None)
        if reader is not None:
            reader.join(timeout=5)

    def _start_pet_if_selected(self):
        if not self._alive("runtime") or not self.pet.enabled() or not self.pet.installed():
            return False
        if self._alive("agent-pet"):
            return True
        # If the user closed the pet manually this session, leave it closed.
        if "agent-pet" in self.children:
            return False
        env = self._environment()
        env["PLA_PET_FRAMES_DIR"] = str(self.pet.frames)
        env["PLA_PET_EVENT_DB"] = str(self.config.root / "state" / "events.sqlite3")
        env["PLA_PET_RUNTIME_STARTED_AT"] = self.runtime_started_at or ""
        process = self._spawn("agent-pet", self._command("pet"), env)
        time.sleep(0.2)
        if process.poll() is not None:
            self._stop_pet()
            raise RuntimeError("Agent Pet GUI exited during startup; see Desktop logs")
        return True

    @staticmethod
    def _free_port(port):
        with socket.socket() as connection:
            connection.bind(("127.0.0.1", port))

    @staticmethod
    def _port_listening(port):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            return False

    async def _probe(self, verify=False):
        from fastmcp import Client
        port = self.config.value["runtime_port"]
        async with Client(f"http://127.0.0.1:{port}/mcp", timeout=4) as client:
            tools = await client.list_tools()
            if "diagnose_client" not in {tool.name for tool in tools}:
                raise RuntimeError("Unexpected MCP Runtime tool catalog")
            if verify:
                result = await client.call_tool("diagnose_client", {}, meta=DESKTOP_MANAGEMENT_META)
                if result.is_error:
                    raise RuntimeError("Runtime diagnostic tool failed")
                return result.data
        return True

    def start(self):
        with self._runtime_control_lock:
            if self._alive('runtime'):
                return self._start_locked()
            with self._component_operation_gate():
                return self._start_locked()

    def _start_locked(self):
        if self._alive("runtime"):
            self._start_mode_engine_if_selected()
            self._lifecycle_supervisor.start()
            return self.status()
        port = self.config.value["runtime_port"]
        self._free_port(port)  # Refuse any existing listener; never reuse or kill it.
        if getattr(sys, "frozen", False):
            for relative in ("runtime/pla-runtime.exe", "python/python.exe", "python/python311.dll"):
                if not (self.resources / relative).is_file():
                    raise RuntimeError(f"Required bundled component is missing: {relative}; repair the installation")
        if self.config.value["browser_enabled"] and not self._alive("browser"):
            self._free_port(self.config.value["browser_port"])
            self._spawn("browser", self._command("browser"), self._environment())
        # Record a session boundary *before* spawning: older SQLite events cannot
        # certify a newly launched Runtime, and an exited Runtime never counts.
        started_at = datetime.now(timezone.utc).isoformat()
        try:
            with self._startup_phase("prepare-runtime"):
                runtime_command, runtime_env = self._runtime_launch()
            with self._startup_phase("runner-ready"):
                self._ensure_execution_runner(runtime_env)
            with self._startup_phase("spawn-runtime"):
                process = self._spawn("runtime", runtime_command, runtime_env)
        except BaseException:
            self._stop_locked()
            raise
        self.runtime_started_at = started_at
        with self._startup_phase("mcp-ready"):
            deadline = time.monotonic() + 35
            mcp_ready = False
            while process.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    asyncio.run(asyncio.wait_for(self._probe(), timeout=min(remaining, 5)))
                except Exception:
                    time.sleep(0.3)
                    continue
                mcp_ready = True
                break
            if not mcp_ready:
                self.stop()
                raise RuntimeError("Runtime failed to become MCP-ready; see logs")

        # The MCP is already ready. A later status/optional-component failure
        # is not evidence that MCP failed to start: never rerun the MCP wait or
        # tear down a healthy process when reporting a different phase.
        self.last_error = ""
        try:
            self._start_pet_if_selected()
        except Exception as exc:
            self._record(f"[agent-pet] start failed: {type(exc).__name__}")
        self._start_mode_engine_if_selected()
        self._lifecycle_supervisor.start()
        with self._startup_phase("startup-status"):
            return self.status()

    def _start_mode_engine_if_selected(self):
        engine = self.mode_engine
        if engine is None or (engine.child is not None and engine.child.poll() is None):
            return
        try:
            with self._startup_phase("mode-engine-verify-and-start"):
                engine.start()
            self._mode_engine_error = ""
        except Exception as exc:
            # Mode engine failure must not take down the unrelated MCP runtime.
            self._mode_engine_error = type(exc).__name__
            self._record(f"[mode-engine] start failed: {self._mode_engine_error}")

    def _stop_mode_engine(self):
        if self.mode_engine is None:
            return
        try:
            if not self.mode_engine.stop():
                self._mode_engine_error = "unclean_shutdown"
                self._record("[mode-engine] did not exit gracefully")
        except Exception as exc:
            self._mode_engine_error = type(exc).__name__
            self._record(f"[mode-engine] stop failed: {self._mode_engine_error}")

    def _mode_engine_status(self):
        engine = self.mode_engine
        if engine is None:
            return {"state": "disabled"}
        if engine.child is not None and engine.child.poll() is None and engine.ready:
            return {"state": "ready", "port": engine.ready["port"]}
        if self._mode_engine_error:
            return {"state": "failed", "error": self._mode_engine_error}
        return {"state": "exited" if engine.child is not None else "stopped"}

    def _restart_runtime_for_lifecycle_request(self, request, heartbeat):
        """Restart only the HTTP child currently owned by this Desktop Manager."""
        expected_pid = request.get("expected_http_pid")
        with self._runtime_control_lock, self._component_operation_gate():
            old_process = self.children.get("runtime")
            if old_process is None or old_process.poll() is not None:
                raise RuntimeError("Desktop Manager does not own a running HTTP Runtime")
            if old_process.pid != expected_pid:
                raise RuntimeError(
                    "Expected HTTP PID does not match the Desktop-owned Runtime; refusing restart"
                )

            if not self._alive("runner"):
                raise RuntimeError("Desktop-owned Execution Runner is not running; restart Desktop Runtime from the app")
            old_pid = old_process.pid
            self._stop_pet()
            self.children.pop("runtime", None)
            terminate_owned_process_tree(old_process)
            old_reader = self.readers.pop("runtime", None)
            if old_reader is not None:
                old_reader.join(timeout=5)

            self._web_api_token = ""
            self.local_verified = False
            started_at = datetime.now(timezone.utc).isoformat()
            try:
                runtime_command, runtime_env = self._runtime_launch()
                process = self._spawn("runtime", runtime_command, runtime_env)
            except BaseException:
                self._web_api_token = ""
                self.runtime_started_at = None
                raise
            self.runtime_started_at = started_at

            deadline = time.monotonic() + 35
            while process.poll() is None and time.monotonic() < deadline:
                heartbeat()
                try:
                    asyncio.run(self._probe())
                except Exception as exc:
                    self.last_error = self._redact_secrets(str(exc))
                    time.sleep(0.3)
                    continue

                self.last_error = ""
                try:
                    self._start_pet_if_selected()
                except Exception as exc:
                    self._record(
                        f"[agent-pet] restart after HTTP restart failed: {type(exc).__name__}"
                    )

                tunnel = self.children.get("tunnel")
                tunnel_alive = tunnel is not None and tunnel.poll() is None
                return {
                    "old_pid": old_pid,
                    "new_pid": process.pid,
                    "tunnel_pid": tunnel.pid if tunnel_alive else None,
                    "tunnel_listening": self._port_listening(
                        self.config.value["health_port"]
                    ),
                }

            exit_code = process.poll()
            if process.poll() is None:
                terminate_owned_process_tree(process)
            self.children.pop("runtime", None)
            new_reader = self.readers.pop("runtime", None)
            if new_reader is not None:
                new_reader.join(timeout=5)
            self.runtime_started_at = None
            self._web_api_token = ""
            self.last_error = (
                "Desktop Runtime failed to become MCP-ready after HTTP restart "
                f"(exit code {exit_code})"
            )
            raise RuntimeError(self.last_error)

    def start_tunnel(self):
        if self.config.connection_pending():
            raise ValueError("Remote connection settings are incomplete; save them again")
        if self._alive("tunnel"):
            return self.status()
        if not self._alive("runtime"):
            raise ValueError("Start Runtime before connecting Tunnel")
        cfg = self.config.value
        if not cfg["tunnel_id"] or not self.config.secret_path.exists():
            raise ValueError("Configure this machine's Tunnel ID and runtime API key")
        tunnel = self.resources / "tunnel" / "tunnel-client.exe"
        if not tunnel.is_file():
            raise RuntimeError("Bundled Tunnel component is missing")
        self._free_port(cfg["health_port"])
        self._secret = self.config.secret()
        env = self._tunnel_environment()
        env["CONTROL_PLANE_API_KEY"] = self._secret
        self.tunnel_readiness = TunnelReadiness()
        self._spawn("tunnel", [str(tunnel), "run", "--control-plane.api-key", "env:CONTROL_PLANE_API_KEY",
                              "--control-plane.tunnel-id", cfg["tunnel_id"],
                              "--mcp.server-url", f"http://127.0.0.1:{cfg['runtime_port']}/mcp",
                              "--health.listen-addr", f"127.0.0.1:{cfg['health_port']}", "--log.format", "json"], env)
        return self.status()

    def stop(self):
        self._lifecycle_supervisor.stop()
        with self._runtime_control_lock:
            return self._stop_locked()

    def _stop_locked(self):
        shell_review_cancel_active(self.config.root)
        self._stop_mode_engine()
        self._stop_pet()
        for role in (*[name for name in self.children if name.startswith('installer:')], "tunnel", "runtime", "runner", "browser"):
            process = self.children.pop(role, None)
            if process is not None:
                terminate_owned_process_tree(process)
            reader = self.readers.pop(role, None)
            if reader is not None:
                reader.join(timeout=5)
        with self._installer_gate_mutex:
            for ownership in self._installer_locks.values():
                ownership.release()
            self._installer_locks.clear()
        self.local_verified = False
        self.runtime_started_at = None
        self._secret = ""
        self._web_api_token = ""
        return self.config.public()

    def status(self):
        alive = self._alive("runtime")
        if not alive:
            with self._runtime_control_lock:
                if not self._alive("runtime"):
                    self._stop_mode_engine()
            self._web_api_token = ""
            self._stop_pet()
            self.local_verified = False
            if "runtime" in self.children:
                self.last_error = f"Runtime exited with code {self.children['runtime'].returncode}; restart it to recover"
        ready = False
        if alive:
            try:
                ready = bool(asyncio.run(self._probe()))
            except Exception as exc:
                self.last_error = self._redact_secrets(str(exc))
        tunnel = "stopped"
        if self._alive("tunnel"):
            tunnel = "starting_or_disconnected"
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                with opener.open(f"http://127.0.0.1:{self.config.value['health_port']}/readyz", timeout=2) as response:
                    local_ready = response.status == 200
                with opener.open(f"http://127.0.0.1:{self.config.value['health_port']}/metrics", timeout=2) as response:
                    metrics = response.read(2_000_000).decode("utf-8", errors="replace")
                tunnel = self.tunnel_readiness.observe(local_ready, metrics, time.time())
            except Exception:
                pass
        elif "tunnel" in self.children:
            tunnel = "exited"
        # These are optional, read-only observations. A slow provider should not
        # hold the launch response for a management mutation's 90-second budget.
        observations = {"browser": "not_observed", "providers": "not_observed"}
        browser = "disabled" if (self.resources / "node.exe").exists() else "component_missing"
        if self.config.value["browser_enabled"]:
            browser = "starting_or_unavailable"
            if ready:
                try:
                    browser = self._status_observation(self._browser_probe())
                    observations["browser"] = "observed"
                except TimeoutError:
                    observations["browser"] = "timed_out"
                except Exception:
                    observations["browser"] = "failed"
                    browser = "unavailable"
        observed_providers = {}
        if ready:
            try:
                inventory = self._status_observation(self._management_mcp("capability_invoke", {
                    "capability_id": "runtime.provider_catalog", "arguments": {}, "confirmation": None,
                }))["data"]["providers"]
                observed_providers = {row['provider_id']: row.get('lifecycle') for row in inventory}
                observations["providers"] = "observed"
            except TimeoutError:
                observations["providers"] = "timed_out"
            except Exception:
                observations["providers"] = "failed"
        skill_state = observed_providers.get('skill-library')
        office_states = {name: observed_providers.get(name) for name in ('office', 'pdf')}
        web_api_active = bool(ready and self.config.value["web_api_enabled"] and self._web_api_token)
        return {"config": self.config.public(), "runtime": "ready" if ready else "starting" if alive else "exited" if "runtime" in self.children else "stopped",
                "web_api": {
                    "enabled": self.config.value["web_api_enabled"],
                    "active": web_api_active,
                    "endpoint": f"http://127.0.0.1:{self.config.value['runtime_port']}/web/v1" if web_api_active else None,
                    "allowed_origins": list(self.config.value["web_api_allowed_origins"]),
                    "allowed_tools": list(self.config.value["web_api_allowed_tools"]),
                    "allowed_roots": list(self.config.value["web_api_allowed_roots"]),
                },
                "owned_processes": {role: {"pid": process.pid, "exit_code": process.poll()} for role, process in self.children.items()},
                "tunnel": tunnel, "chatgpt_authorization": "not_observable_locally",
                "tunnel_last_successful_poll": self.tunnel_readiness.last_success,
                "chatgpt_e2e": "not_verified", "local_mcp_verified": self.local_verified,
                "browser": browser, "office": office_states,
                "mode_engine": self._mode_engine_status(),
                "agent_pet": self.pet.status(runtime_alive=alive, process=self.children.get("agent-pet")),
                "skills": skill_state or {'state': 'not_connected' if observations['providers'] == 'observed' else 'not_observed'},
                "component_observations": observations, "last_error": self.last_error,
                "workspaces": workspace_registry_status(self.config.workspace_path, self.resources)}

    @staticmethod
    def _status_observation(probe, timeout=5):
        # Bound the whole read, including connection, discovery and teardown.
        return asyncio.run(asyncio.wait_for(probe, timeout=timeout))

    async def _browser_probe(self):
        from fastmcp import Client
        async with Client(f"http://127.0.0.1:{self.config.value['runtime_port']}/mcp", timeout=5) as client:
            result = await client.call_tool("capability_describe", {"capability_id": "browser.inspect"},
                                            raise_on_error=False, meta=DESKTOP_MANAGEMENT_META)
            if result.is_error:
                return "unavailable"
            # Availability comes from actual provider discovery, not Node PID.
            available = result.data.get("available", False)
            if not available:
                return "unavailable"
        async with Client(f"http://localhost:{self.config.value['browser_port']}/mcp", timeout=5) as browser:
            tools = await browser.list_tools()
            if "browser_snapshot" not in {tool.name for tool in tools}:
                return "unavailable"
        edge_locations = [Path(os.environ.get(name, "C:/missing")) / "Microsoft/Edge/Application/msedge.exe"
                          for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        return "provider_ready" if any(path.is_file() for path in edge_locations) else "edge_missing"

    async def _management_mcp(self, tool, arguments):
        from fastmcp import Client
        if not self._alive("runtime"):
            raise ValueError("Runtime is stopped")
        async with Client(f"http://127.0.0.1:{self.config.value['runtime_port']}/mcp", timeout=90) as client:
            result = await client.call_tool(tool, arguments, meta=DESKTOP_MANAGEMENT_META)
            if result.is_error:
                raise RuntimeError("Runtime rejected the management operation")
            data = result.data
            if isinstance(data, dict) and (data.get('status') in {'failed', 'blocked', 'precondition_failed'} or data.get('is_error') is True):
                raise RuntimeError(self._redact_secrets(json.dumps(data, ensure_ascii=False)))
            return data

    def _invoke_management_capability(self, capability_id, arguments, confirmed=False):
        return asyncio.run(self._management_mcp('capability_invoke', {
            'capability_id': capability_id, 'arguments': arguments,
            'confirmation': 'INVOKE' if confirmed else None}))

    async def _probe_browser_component(self):
        from fastmcp import Client
        async with Client(f"http://localhost:{self.config.value['browser_port']}/mcp", timeout=3) as client:
            tools = await client.list_tools()
            if 'browser_snapshot' not in {tool.name for tool in tools}:
                raise RuntimeError('Unexpected Browser MCP component')

    def _save_provider_selection(self, provider_id, enabled):
        self.components.select(provider_id, enabled)
        if provider_id == 'browser':
            self.config.save({'browser_enabled': enabled})

    def dispatch(self, command, args):
        if not isinstance(args, dict):
            raise ValueError("Arguments must be an object")
        if command == "status":
            return self.status()
        if command == "web_api_token":
            if args:
                raise ValueError("Web API token request takes no arguments")
            if not self.config.value["web_api_enabled"]:
                raise ValueError("Enable the Web API in Settings first")
            if not self._alive("runtime") or not self._web_api_token:
                raise ValueError("Start Runtime to create a fresh Web API token")
            return {
                "endpoint": f"http://127.0.0.1:{self.config.value['runtime_port']}/web/v1",
                "token": self._web_api_token,
                "expires": "when Runtime stops or restarts",
            }
        if command == "web_api_test":
            if args:
                raise ValueError("Web API connection test takes no arguments")
            if not self.config.value["web_api_enabled"] or not self._alive("runtime") or not self._web_api_token:
                raise ValueError("Enable and start Runtime Web API before testing")
            endpoint = f"http://127.0.0.1:{self.config.value['runtime_port']}/web/v1"
            request = urllib.request.Request(
                endpoint + "/tools", method="GET",
                headers={
                    "Authorization": "Bearer " + self._web_api_token,
                    "Origin": self.config.value["web_api_allowed_origins"][0],
                },
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            try:
                with opener.open(request, timeout=4) as response:
                    payload = json.load(response)
                if not isinstance(payload, dict):
                    raise ValueError("Unexpected Web API response format")
                found_tools = {item.get("name") for item in payload.get("tools", [])
                               if isinstance(item, dict) and isinstance(item.get("name"), str)}
                found_roots = set(payload.get("allowed_roots", []))
                ok = (found_tools == set(self.config.value["web_api_allowed_tools"])
                      and found_roots == set(self.config.value["web_api_allowed_roots"]))
                return {
                    "ok": ok, "status": "ready" if ok else "configuration_mismatch",
                    "endpoint": endpoint, "tool_count": len(found_tools),
                    "root_count": len(found_roots),
                }
            except urllib.error.HTTPError as exc:
                return {"ok": False, "status": "http_error", "http_status": exc.code}
            except (OSError, ValueError, TypeError) as exc:
                return {"ok": False, "status": "unreachable", "error_type": type(exc).__name__}
        if command == "update_check":
            if args:
                raise ValueError("Update check takes no arguments")
            return check_stable_release(self.config.public()["version"])
        if command == "autostart_preference":
            if args:
                raise ValueError("Autostart preference takes no arguments")
            return {"enabled": self.config.value["autostart"]}
        if command == "update_preflight":
            if args:
                raise ValueError("Update preflight takes no arguments")
            active = sorted(role for role in self.children if self._alive(role))
            if self._installer_locks:
                active.append("component_installation_lock")
            # The runner may have outlived a crashed Runtime. The durable task
            # ledger must also show no queued/running jobs before installation.
            count, task_error = unfinished_tasks(self.config.root / "state" / "tasks.sqlite3")
            if task_error:
                active.append(task_error)
            elif count:
                active.append("unfinished_background_tasks")
            return {"ready": not active, "active_roles": active,
                    "unfinished_tasks": count}
        if command == "activity_recent":
            if args:
                raise ValueError("Recent activity takes no arguments")
            event_db = self.config.root / "state" / "events.sqlite3"
            activity = recent_activity(event_db, limit=18)
            component_activity = recent_activity(event_db, limit=12, only_components=True)
            alive = self._alive("runtime")
            conversations = automatic_conversation_summary(
                event_db, runtime_started_at=self.runtime_started_at if alive else None)
            return {**activity,
                    "available": activity["available"] and component_activity["available"],
                    "component_activities": component_activity["activities"],
                    "conversations": conversations,
                    "runtime_alive": alive,
                    "runtime_started_at": self.runtime_started_at if alive else None}
        if command == "routing_guide_read":
            if args:
                raise ValueError("Routing read takes no arguments")
            return read_guide(self.config.root, self.resources)
        if command == "routing_guide_save":
            return save_guide(self.config.root, self.resources, args)
        if command == "pet_status":
            if args:
                raise ValueError("Pet status takes no arguments")
            if not self._alive("runtime"):
                self._stop_pet()
            return self.pet.status(runtime_alive=self._alive("runtime"),
                                   process=self.children.get("agent-pet"))
        if command == "pet_action":
            if set(args) != {"enabled", "confirmed"} or type(args["enabled"]) is not bool or args["confirmed"] is not True:
                raise ValueError("Pet toggle needs explicit user confirmation and an enabled boolean")
            selected = self.pet.set_enabled(args["enabled"])
            if selected:
                if not self._alive("agent-pet"):
                    self._stop_pet()
                self._start_pet_if_selected()
            else:
                self._stop_pet()
            return self.pet.status(runtime_alive=self._alive("runtime"),
                                   process=self.children.get("agent-pet"))
        if command == "provider_catalog":
            if args:
                raise ValueError("Provider catalog takes no arguments")
            catalog = self.components.stage(self.config.value["browser_port"])
            catalog['runtime_observed'] = False
            if self._alive('runtime'):
                result = self._invoke_management_capability('runtime.provider_catalog', {})
                actual = {row['provider_id']: row for row in result['data']['providers']}
                catalog['providers'] = [{**row, **actual.get(row['provider_id'], {})} for row in catalog['providers']]
                catalog['runtime_observed'] = True
            repository_installs = {row['provider_id']: row for row in self.components.list_installed_providers()['providers']}
            known = {row['provider_id'] for row in catalog['providers']}
            for provider_id in sorted(repository_installs.keys() - known):
                # Retired bundled Office entries are internal backend receipts,
                # not missing user-facing providers.
                if provider_id in {'wps-office', 'office-enhancement'} and 'office' in known:
                    continue
                catalog['providers'].append({'provider_id': provider_id, 'runtime_kind': 'missing_manifest',
                    'manifest_missing': True, 'requested_enabled': False, 'python_exists': False})
            from desktop_runtime.installer import ComponentInstaller
            version_installer = ComponentInstaller(self.config.root, self.resources)
            for row in catalog['providers']:
                row['repository_installation'] = repository_installs.get(row['provider_id'])
                if row['provider_id'] == 'browser':
                    row['requested_enabled'] = self.config.value['browser_enabled']
                provider_id = row['provider_id']
                specs = self.resources / 'provider-assets/provider_specs'
                from desktop_runtime.custom_packages import get_spec_paths
                spec_paths = get_spec_paths(self.components, provider_id)
                row['install_supported'] = provider_id == 'browser' or bool(spec_paths)
                row['install_source'] = ('bundled' if spec_paths[0].is_relative_to(self.resources)
                                         else 'user_custom') if spec_paths else None
                cwd = row.get('cwd')
                row['directory_exists'] = not cwd or Path(cwd).is_dir()
                receipt = self.components.root / 'receipts' / f'{provider_id}.json'
                row['installation_recorded'] = receipt.is_file() or row['repository_installation'] is not None
                if 'installation_version' not in row:
                    row['installation_version'] = version_installer.receipt_status(provider_id)
                row['execution_files_present'] = (
                    row.get('python_exists') is not False
                    and row.get('command_exists') is not False
                    and row['directory_exists']
                )
                if provider_id == 'wps-office':
                    # A Node binary and an existing source directory alone do
                    # not constitute an installed WPS MCP. Half-completed npm
                    # setup otherwise looks enableable but instantly disconnects.
                    source_dir = Path(cwd)
                    entry = source_dir / 'dist/index.js'
                    dependencies = source_dir / 'node_modules'
                    row['wps_entrypoint_exists'] = entry.is_file()
                    row['wps_dependencies_exist'] = dependencies.is_dir()
                    row['execution_files_present'] = (
                        row['execution_files_present']
                        and row['wps_entrypoint_exists']
                        and row['wps_dependencies_exist']
                    )
            return catalog
        if command == 'provider_package':
            from desktop_runtime.custom_packages import package_spec
            if set(args) != {'provider_id', 'package_kind', 'packages', 'confirmed', 'expected_sha256'} or type(args['confirmed']) is not bool:
                raise ValueError('Preview the exact custom package pins before confirmation')
            if args['confirmed'] and self._alive('runtime'):
                actual = self._invoke_management_capability('runtime.provider_catalog', {})['data']['providers']
                if any(row['provider_id'] == args['provider_id'] and row.get('lifecycle', {}).get('enabled')
                       for row in actual if row.get('lifecycle')):
                    raise ValueError('Disable the custom provider before updating its packages')
            return package_spec(self.components, **args)
        if command == 'provider_import':
            if set(args) != {'content', 'confirmed', 'expected_sha256'} or type(args['confirmed']) is not bool:
                raise ValueError('Expected bounded manifest and review confirmation')
            self.components.stage(self.config.value['browser_port'])
            return self.components.import_manifest(args['content'], confirm=args['confirmed'], expected_sha256=args['expected_sha256'])
        if command == 'provider_configuration':
            if set(args) != {'provider_id', 'content', 'confirmed', 'expected_sha256', 'expected_content_sha256'}:
                raise ValueError('Expected provider configuration and exact review hashes')
            self.components.stage(self.config.value['browser_port'])
            return self.components.configure_manifest(args['provider_id'], args['content'], confirm=args['confirmed'],
                expected_sha256=args['expected_sha256'], expected_content_sha256=args['expected_content_sha256'])
        if command == 'provider_details':
            if set(args) != {'provider_id'} or args['provider_id'] not in {row['provider_id'] for row in self.components.catalog()['providers']}:
                raise ValueError('Select a known provider')
            details = self._invoke_management_capability('runtime.capability_catalog', args)['data']
            details['diagnostic'] = asyncio.run(self._management_mcp('provider_doctor', {**args, 'live_probe': False, 'force': False}))
            return details
        if command == 'provider_action':
            capability_id, arguments = checked_provider_action(args)
            provider_id = args['provider_id']
            if args['action'] in {'enable','reload'} and self._alive('installer:repository-' + str(provider_id)):
                raise ValueError('Wait for the repository operation to finish before connecting this provider')
            if args['action'] == 'enable' and provider_id != 'browser':
                catalog = self.components.catalog()['providers']
                row = next((item for item in catalog if item['provider_id'] == provider_id), None)
                if row is None:
                    raise ValueError('Unknown provider; refresh the catalog')
                if row.get('python_exists') is False or row.get('command_exists') is False:
                    raise ValueError(f'{provider_id} is not installed: executable missing; install the reviewed component first')
                if row.get('cwd') and not Path(row['cwd']).is_dir():
                    raise ValueError(f'{provider_id} is not installed: working directory missing; install the reviewed component first')
                if provider_id == 'wps-office':
                    source_dir = Path(row['cwd'])
                    if not (source_dir / 'dist/index.js').is_file() or not (source_dir / 'node_modules').is_dir():
                        raise ValueError('wps-office is not fully installed: missing dist/index.js or node_modules; repair the reviewed dependencies first')
            if not self._alive('runtime') and args['action'] in {'enable', 'disable'}:
                self._save_provider_selection(provider_id, args['action'] == 'enable')
                return {'status': 'selection_saved', 'provider_id': provider_id, 'connected': False, 'applies_on_runtime_start': True}
            if provider_id == 'browser' and args['action'] == 'enable' and not self._alive('browser'):
                self._free_port(self.config.value['browser_port'])
                self._spawn('browser', self._command('browser'), self._environment())
                deadline = time.monotonic() + 60
                while self._alive('browser') and time.monotonic() < deadline:
                    try:
                        asyncio.run(self._probe_browser_component())
                        break
                    except Exception:
                        time.sleep(0.3)
                else:
                    process = self.children.pop('browser', None)
                    if process is not None:
                        terminate_owned_process_tree(process)
                    raise RuntimeError('Browser component failed to become MCP-ready; see logs')
            result = self._invoke_management_capability(capability_id, arguments, True)
            if args['action'] in {'enable', 'disable'}:
                enabled = args['action'] == 'enable'
                self._save_provider_selection(provider_id, enabled)
                if provider_id == 'browser':
                    if not enabled:
                        process = self.children.pop('browser', None)
                        if process is not None:
                            terminate_owned_process_tree(process)
            return result
        if command == 'skill_action':
            capability_id, arguments = checked_skill_action(args)
            return self._invoke_management_capability(capability_id, arguments, args['confirmed'])
        if command == 'provider_bundle':
            from desktop_runtime.installer import ComponentInstaller, core_bundle_plan, installation_conflict_ids
            import hashlib
            if set(args) != {'confirmed', 'expected_sha256'} or type(args['confirmed']) is not bool:
                raise ValueError('Review and confirm the exact starter bundle')
            plan = core_bundle_plan(ComponentInstaller(self.config.root, self.resources))
            digest = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
            if not args['confirmed']:
                return {**plan, 'sha256': digest, 'started': False}
            if digest != args['expected_sha256']:
                raise ValueError('Starter bundle changed; preview its exact dependency plans again')
            if self._alive('runtime'):
                actual = self._invoke_management_capability('runtime.provider_catalog', {})['data']['providers']
                if any(row['provider_id'] in installation_conflict_ids('starter-pack') and row.get('lifecycle', {}).get('enabled')
                       for row in actual if row.get('lifecycle')):
                    raise ValueError('Disable starter-pack providers before updating their environments')
            if any(self._alive(name) for name in self.children if name.startswith('installer:')):
                raise ValueError('A component installation is already running')
            role = 'installer:starter-pack'
            command_line = self._command('component_install') + [
                '--data-dir', str(self.config.root), '--resources', str(self.resources),
                '--bundle', '--expected-plan-sha256', digest]
            self._spawn_installer(role, command_line)
            return {**plan, 'sha256': digest, 'started': True, 'job': role}
        if command == 'provider_install':
            from desktop_runtime.installer import ComponentInstaller, installation_conflict_ids
            import hashlib
            if set(args) != {'provider_id', 'skill_package', 'confirmed', 'expected_sha256'} or type(args['confirmed']) is not bool:
                raise ValueError('Expected provider installation preview and confirmation')
            plan = ComponentInstaller(self.config.root, self.resources).plan(args['provider_id'], args['skill_package'])
            digest = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
            if not args['confirmed']:
                return {**plan, 'sha256': digest, 'started': False}
            if digest != args['expected_sha256']:
                raise ValueError('Review the exact dependency installation plan')
            if self._alive('runtime'):
                actual = self._invoke_management_capability('runtime.provider_catalog', {})['data']['providers']
                if any(row['provider_id'] in installation_conflict_ids(args['provider_id']) and row.get('lifecycle', {}).get('enabled') for row in actual if row.get('lifecycle')):
                    raise ValueError('Disable this provider before updating its environment')
            role = 'installer:' + args['provider_id']
            if any(self._alive(name) for name in self.children if name.startswith('installer:')):
                raise ValueError('A component installation is already running')
            command_line = self._command('component_install') + ['--data-dir', str(self.config.root), '--resources', str(self.resources), '--provider-id', args['provider_id'], '--expected-plan-sha256', digest]
            if args['skill_package']:
                command_line += ['--skill-package', str(args['skill_package'])]
            self._spawn_installer(role, command_line)
            return {**plan, 'sha256': digest, 'started': True, 'job': role}
        if command == 'installation_status':
            if args:
                raise ValueError('Installation status takes no arguments')
            jobs = []
            for name, child in self.children.items():
                if not name.startswith('installer:'):
                    continue
                code = child.poll()
                if code is not None:
                    self._release_finished_installer(name, child)
                provider_id = name.partition(':')[2]
                receipt = self.components.root / 'receipts' / f'{provider_id}.json'
                if provider_id == 'starter-pack':
                    from desktop_runtime.installer import CORE_BUNDLE_IDS
                    installed = code == 0 and all((self.components.root / 'receipts' / (item + '.json')).is_file()
                                                     for item in CORE_BUNDLE_IDS)
                else:
                    installed = code == 0 and (receipt.is_file() or provider_id == 'browser')
                with self.log_lock:
                    log_lines = [line for line in self.logs if line.startswith(f'[{name}]')][-30:]
                jobs.append({'job': name, 'provider_id': provider_id, 'pid': child.pid,
                             'exit_code': code, 'state': 'running' if code is None else ('completed' if provider_id.startswith('repository-') else 'installed') if installed else 'failed',
                             'logs': log_lines})
            receipts = self.components.root / 'receipts'
            records = []
            if receipts.is_dir():
                for path in sorted(receipts.glob('*.json')):
                    if not path.stem.startswith('repository-') and path.stem.isascii() and path.stem.replace('-', '').replace('_', '').isalnum():
                        records.append(path.stem)
            # The two engines are internal Office dependencies, not separate
            # installed components in the Desktop UI.
            if 'office' in {row['provider_id'] for row in self.components.catalog()['providers']}:
                records = [name for name in records
                           if name not in {'wps-office', 'office-enhancement'}]
            return {'jobs': jobs, 'installed_receipts': records}
        if command == 'skill_permissions':
            reconciliation = self._reconcile_skill_permissions()
            path = self.components.root / 'config/skill-library.desktop.json'
            roots = workspace_registry_status(self.config.workspace_path, self.resources)['roots']
            roots['workspace'] = {'path': str(self.config.root / 'workspace'), 'read': True, 'write': True, 'execute': True}
            if args:
                if set(args) != {'local_roots', 'writable_roots', 'confirmed'} or args['confirmed'] is not True:
                    raise ValueError('Review Skill root permissions before saving')
                read, write = args['local_roots'], args['writable_roots']
                if not isinstance(read, list) or not isinstance(write, list) or any(not isinstance(item, str) for item in read + write):
                    raise ValueError('Skill root permissions must be root name lists')
                if any(name not in roots or roots[name]['read'] is not True for name in read) or any(name not in read or roots[name]['write'] is not True for name in write):
                    raise ValueError('Skill permissions cannot exceed current workspace permissions')
                if self._alive('runtime'):
                    actual = self._invoke_management_capability('runtime.provider_catalog', {})['data']['providers']
                    if any(row['provider_id'] == 'skill-library' and row.get('lifecycle', {}).get('enabled') for row in actual if row.get('lifecycle')):
                        raise ValueError('Disable Skill Library before changing its permissions')
                atomic_write(path, json.dumps({'local_roots': sorted(set(read)), 'writable_roots': sorted(set(write))}).encode())
            value = json.loads(path.read_text()) if path.exists() else {'local_roots': [], 'writable_roots': []}
            return {**value, 'available_roots': roots,
                    'revoked_stale_roots': reconciliation}
        # Component repository management
        if command == 'repository_list':
            if args:
                raise ValueError('Repository list takes no arguments')
            return self.components.list_repositories()

        if command == 'repository_add':
            if set(args) != {'url', 'name', 'enabled'} or type(args['enabled']) is not bool:
                raise ValueError('Expected repository URL, name, and enabled flag')
            return self.components.add_repository(args['url'], args['name'], args['enabled'])

        if command == 'repository_remove':
            if set(args) != {'url'}:
                raise ValueError('Expected repository URL')
            return self.components.remove_repository(args['url'])

        if command == 'provider_discover':
            if set(args) - {'repository_url'} != set():
                raise ValueError('Expected optional repository_url')
            return self.components.discover_providers(args.get('repository_url'))

        if command == 'provider_details_remote':
            if set(args) != {'provider_id', 'repository_url'}:
                raise ValueError('Expected provider_id and repository_url')
            return self.components.get_provider_details(args['provider_id'], args['repository_url'])

        if command in {'provider_install_remote', 'provider_upgrade_remote', 'provider_uninstall_remote'}:
            from desktop_runtime.repository_jobs import prepare, load
            operation = {'provider_install_remote':'install', 'provider_upgrade_remote':'upgrade',
                         'provider_uninstall_remote':'uninstall'}[command]
            fields = {'provider_id','confirmed','expected_sha256'}
            version_key = 'to_version' if operation == 'upgrade' else 'version'
            if operation != 'uninstall':
                fields |= {'repository_url',version_key}
            if set(args) != fields or type(args['confirmed']) is not bool:
                raise ValueError('Expected a reviewed repository operation and SHA-256 confirmation')
            provider_id = args['provider_id']
            repository_url = args.get('repository_url')
            version = args.get(version_key)
            if not args['confirmed']:
                return prepare(self.components,operation,provider_id,repository_url,version)
            digest = args['expected_sha256']
            plan = load(self.components,digest,operation,provider_id,repository_url,version)
            if self._alive('runtime'):
                actual = self._invoke_management_capability('runtime.provider_catalog', {})['data']['providers']
                if any(row['provider_id'] == provider_id and row.get('lifecycle',{}).get('enabled') for row in actual if row.get('lifecycle')):
                    raise ValueError('Provider is currently enabled; disable it first')
            role = 'installer:repository-' + provider_id
            if self._alive(role):
                raise ValueError('Repository operation is already running')
            command_line = self._command('repository_job') + ['--data-dir',str(self.config.root),
                '--resources',str(self.resources),'--expected-plan-sha256',digest]
            self.dispatch('installation_status', {})
            self._spawn_installer(role,command_line)
            return {'provider_id':provider_id,'operation':operation,'sha256':digest,'started':True,'job':role}

        if command == 'provider_health_check':
            if set(args) != {'provider_id'}:
                raise ValueError('Expected provider_id')
            return self.components.check_provider_health(args['provider_id'])

        if command == 'provider_installed_list':
            if args:
                raise ValueError('Installed provider list takes no arguments')
            return self.components.list_installed_providers()

        if command == "detect_legacy":
            if set(args) != {"path"} or not isinstance(args["path"], str):
                raise ValueError("Provide the existing installation directory")
            raw = args["path"]
            path = Path(raw)
            if not path.is_absolute() or raw.startswith(("\\\\", "//")):
                raise ValueError("Select an absolute local installation directory")
            path = path.resolve()
            if not path.is_dir():
                raise ValueError("Installation directory does not exist")
            recognized = all((path / item).is_file() for item in ("src/server.py", "start_all.ps1", "stop_all.ps1"))
            return {"recognized_source_install": recognized,
                    "tunnel_config_present": recognized and (path / "config/tunnel.local.yaml").is_file(),
                    "workspace_config_present": recognized and (path / "config/workspaces.local.yaml").is_file(),
                    "imported": False, "processes_adopted": False}
        if command == "start":
            return self.start()
        if command == "connect":
            return self.start_tunnel()
        if command == "stop":
            return self.stop()
        if command == "restart":
            self.stop()
            return self.start()
        if command == "connection_save":
            if set(args) != {"tunnel_id", "runtime_port", "health_port", "secret"}:
                raise ValueError("Expected connection fields")
            if any(self._alive(role) for role in self.children):
                raise ValueError("Stop services before changing configuration")
            return self.config.save_connection({key: value for key, value in args.items() if key != "secret"}, args["secret"])
        if command == "configure":
            if set(args) - {"autostart", "onboarding_complete"} and any(self._alive(role) for role in self.children):
                raise ValueError("Stop services before changing configuration")
            if ("tunnel_id" in args and args["tunnel_id"] != self.config.value["tunnel_id"]
                    and (self.config.secret_path.exists() or self.config.connection_pending())):
                raise ValueError("Save the Tunnel ID and runtime API key together")
            if "web_api_allowed_roots" in args:
                available = {"workspace", *workspace_registry_status(
                    self.config.workspace_path, self.resources
                )["roots"]}
                missing = sorted(set(args["web_api_allowed_roots"]) - available)
                if missing:
                    raise ValueError("Web API roots must already exist in Workspaces: " + ", ".join(missing))
            return self.config.save(args)
        if command == "credential":
            if set(args) != {"secret"}:
                raise ValueError("Expected secret field")
            if self._alive("tunnel"):
                raise ValueError("Stop Tunnel before replacing its credential")
            if self.config.connection_pending():
                raise ValueError("Remote connection settings are incomplete; save them again")
            self.config.set_secret(args["secret"])
            return {"credential_saved": True}
        if command in {"workspace_save", "workspace_remove"}:
            if self._alive("runtime"):
                raise ValueError("Stop Runtime before changing workspace permissions")
            if command == "workspace_save":
                fields = dict(args)
                mode = fields.pop("mode", "upsert")
                if mode not in {"create", "update", "upsert"}:
                    raise ValueError("Invalid workspace save mode")
                existing = workspace_registry_status(self.config.workspace_path, self.resources)["roots"]
                name = fields.get("name")
                if mode == "create" and name in existing:
                    raise ValueError("Root name already exists; choose a different name or edit the existing root")
                if mode == "update" and name not in existing:
                    raise ValueError("Root no longer exists; refresh the workspace list")
                target = Path(args.get("path", "")).resolve()
                if not target.is_dir():
                    raise ValueError("Select an existing directory")
                if target == self.config.root or target in self.config.root.parents or self.config.root in target.parents:
                    raise ValueError("Workspace must not overlap private application data")
                result = workspace_registry_upsert(self.config.workspace_path, self.resources, **fields)
            else:
                result = workspace_registry_remove(self.config.workspace_path, self.resources, **args)
                self._reconcile_web_api_roots()
            # Workspace removal or narrowing also revokes its Skill permissions.
            self._reconcile_skill_permissions()
            return result
        if command == "reviewed_shell":
            operation = args.get("operation")
            if operation == "sandbox_policy" and set(args) == {"operation"}:
                from execution.sandbox_execution import sandbox_policy
                return sandbox_policy(self.config.root)
            if operation == "sandbox_set_enabled" and set(args) == {"operation", "enabled", "expected_sha256"}:
                from execution.sandbox_execution import set_sandbox_policy
                result = set_sandbox_policy(self.config.root, enabled=args["enabled"], expected_sha256=args["expected_sha256"])
                self._record("Local sandbox authorization: " + str(result["enabled"]))
                return result
            if operation == "list" and set(args) == {"operation"}:
                from execution.reviewed_shell import REQUEST_TTL
                return {"pending": shell_review_pending(self.config.root),
                        "review_ttl_seconds": REQUEST_TTL,
                        "errors": shell_review_receipt_errors(self.config.root)}
            if operation == "rules" and set(args) == {"operation"}:
                return shell_review_rules(self.config.root)
            if operation == "grant_exact" and set(args) == {"operation", "request_id", "expected_sha256", "config_sha256"}:
                result = grant_exact_rule(self.config.root, self.resources, self.config.workspace_path,
                    request_id=args["request_id"], expected_sha256=args["expected_sha256"], config_sha256=args["config_sha256"])
                self._record("Local exact shell rule granted: " + args["expected_sha256"])
                return result
            if operation == "revoke_exact" and set(args) == {"operation", "rule_id", "config_sha256"}:
                result = revoke_exact_rule(self.config.root, rule_id=args["rule_id"], config_sha256=args["config_sha256"])
                self._record("Local exact shell rule revoked: " + args["rule_id"])
                return result
            if operation == "decide" and set(args) == {"operation", "request_id", "expected_sha256", "approve"}:
                result = shell_review_decide(
                    self.config.root, self.resources, self.config.workspace_path,
                    request_id=args["request_id"], expected_sha256=args["expected_sha256"],
                    approve=args["approve"],
                )
                self._record("Local reviewed shell decision: " + result["status"] + " " + result["request_id"])
                return result
            raise ValueError("Unsupported reviewed shell management request")
        if command == "host_shell_session":
            from execution import host_shell_session as host_shell
            operation = args.get("operation")
            if operation == "list" and set(args) == {"operation"}:
                return {**host_shell.desktop_list(self.config.root),
                        "review_ttl_seconds": host_shell.REQUEST_TTL}
            if operation == "decide" and set(args) == {"operation", "request_id", "expected_sha256", "approve"}:
                result = host_shell.desktop_decide(
                    self.config.root, self.resources, self.config.workspace_path,
                    request_id=args["request_id"], expected_sha256=args["expected_sha256"],
                    approve=args["approve"],
                )
                self._record("Local Host Shell session decision: " + result["status"] + " " + result["request_id"])
                return result
            if operation == "terminate" and set(args) == {"operation", "request_id"}:
                result = host_shell.desktop_terminate(args["request_id"], storage=self.config.root)
                self._record("Local Host Shell session termination requested: " + args["request_id"])
                return result
            raise ValueError("Unsupported Host Shell session management request")
        if command == "host_shell_authorization":
            from execution import shell_authorization
            operation = args.get("operation")
            if operation == "get" and set(args) == {"operation"}:
                return shell_authorization.snapshot(self.config.root)
            if operation == "repair_reviewed" and set(args) == {"operation"}:
                result = shell_authorization.repair_to_reviewed(self.config.root)
                revoked = self._revoke_policy_authorized_shells()
                self._record("Local Host Shell authorization policy repaired to Reviewed; revoked " + str(revoked))
                result["revoked_active_work"] = revoked
                return result
            if operation != "set" or "mode" not in args or "expected_sha256" not in args:
                raise ValueError("Expected Host Shell authorization get or set operation")
            mode = args["mode"]
            if mode == "reviewed" and set(args) == {"operation", "mode", "expected_sha256"}:
                result = shell_authorization.set_policy(
                    self.config.root, mode=mode, expected_sha256=args["expected_sha256"],
                )
            elif mode == "trusted" and set(args) == {"operation", "mode", "duration_seconds", "expected_sha256"}:
                configured_roots = workspace_registry_status(self.config.workspace_path, self.resources)["roots"]
                result = shell_authorization.set_policy(
                    self.config.root, mode=mode, expected_sha256=args["expected_sha256"],
                    duration_seconds=args["duration_seconds"],
                    allowed_roots=["workspace", *configured_roots],
                )
            elif mode == "unrestricted" and set(args) == {"operation", "mode", "confirm_unrestricted", "expected_sha256"}:
                result = shell_authorization.set_policy(
                    self.config.root, mode=mode, expected_sha256=args["expected_sha256"],
                    confirm_unrestricted=args["confirm_unrestricted"],
                )
            else:
                raise ValueError("Host Shell authorization arguments do not match the selected mode")
            revoked = self._revoke_policy_authorized_shells()
            self._record("Local Host Shell authorization mode changed to " + result["mode"] + "; revoked " + str(revoked))
            result["revoked_active_work"] = revoked
            return result
        if command == "program_permissions":
            operation = args.get("operation")
            path = self.config.root / "config" / "program_permissions.json"
            if operation == "list":
                if set(args) != {"operation"}:
                    raise ValueError("Unexpected executable permission arguments")
                return program_permissions_snapshot(path)
            if operation not in {"grant", "disable", "revoke"} or set(args) != {"operation", "path", "expected_sha256"}:
                raise ValueError("Expected executable permission operation, path and current SHA-256")
            result = change_permission(
                operation, executable=args["path"], expected_sha256=args["expected_sha256"], path=path
            )
            self._record(f"Executable permission {operation}: {Path(args['path']).name}")
            return result
        if command == "verify":
            if not self._alive("runtime"):
                raise ValueError("Runtime is stopped")
            result = asyncio.run(self._probe(verify=True))
            self.local_verified = True
            return {"local_mcp": "PASS", "diagnostic": result, "tunnel_e2e": "NOT TESTED", "chatgpt_e2e": "NOT TESTED"}
        if command == "diagnose":
            result = self.status()
            report = self.config.root / "logs" / "diagnostics.json"
            atomic_write(report, json.dumps(result, indent=2, ensure_ascii=False).encode("utf-8"))
            return {**result, "report_path": str(report)}
        if command == "logs":
            with self.log_lock:
                return {"lines": list(self.logs)}
        raise ValueError("Unsupported management command")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--mode-engine-artifact", type=Path, help="Opt-in development mode engine build")
    parser.add_argument("--isolated-mode-engine", action="store_true", help="Use a temporary mode engine port for isolated acceptance")
    args = parser.parse_args()
    if args.mode_engine_artifact is not None and getattr(sys, "frozen", False):
        parser.error("Source-build mode engine is not supported by installed desktop")
    manager = Manager(args.data_dir, args.resources, mode_engine_artifact=args.mode_engine_artifact,
                      isolated_mode_engine=args.isolated_mode_engine)
    try:
        for raw in sys.stdin.buffer:
            try:
                if len(raw) > 512000:
                    raise ValueError("Management request exceeds limit")
                request = json.loads(raw)
                if not isinstance(request, dict) or set(request) != {"command", "args"}:
                    raise ValueError("Invalid management envelope")
                result = {"ok": True, "result": manager.dispatch(request["command"], request["args"])}
            except Exception as exc:
                error = manager._redact_secrets(str(exc))
                manager.last_error = error
                result = {"ok": False, "error": error, "error_type": type(exc).__name__}
            print(json.dumps(result, ensure_ascii=False), flush=True)
    finally:
        manager.stop()
